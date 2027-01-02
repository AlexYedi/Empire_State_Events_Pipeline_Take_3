#!/usr/bin/env python3
"""Tie each first-hand claim in a post-event brief to the transcript line it came from (YED-653, YED-700 gap 2).

Why: on 2 Jan 2027, 12 of 42 checkable first-hand claims did not match their transcript (29%, range 17-44%), and no
first-hand claim stored the words it came from. An agent proposes the line; this code proves the line is in the
transcript. What code cannot prove (does the line support the claim?) stays the agent's verdict and is stored as such.

    source_lines.py list  --brief B.md --out CLAIMS.json [--lines LINES.json ...]    (with --lines: only claims not in them)
    source_lines.py check --brief B.md --lines LINES.json --transcript T.md [--lines L2.json] [--transcript T2.md]
    source_lines.py --selftest

LINES.json is a list of {"key", "verdict", "lines": [exact words], "where", "speaker", "why"}; verdicts are in VERDICTS.
`check` exits 0 when every claim was checked and none needs a fix, 1 when one was missed or needs a fix, 2 on a bad file.
`substrate.py stage-claims --source-lines` runs the same check again before it writes. No network, no writes here."""
from __future__ import annotations

import argparse
import contextlib
import html
import io
import json
import re
import sys

from output_checks import quoted_spans

VERDICTS = ("supported", "not_checkable", "reworded", "overstated", "not_found")     # best to worst: duplicates keep the worst
FIX = ("overstated", "reworded", "not_found")
# A stored line is the speaker's own public words, so the 25-word licensing note on claim.quote (migration 0009, written
# for articles) is not applied: the hedge is often what 25 words would cut off.
MIN_WORDS, MAX_WORDS, MAX_LINES, MAX_GAP = 4, 60, 3, 80
FILLER = {"uh", "um", "mm"}
TURN = re.compile(r"\*\*\[[^\]\n]*\][^*\n]*\*\*|\\?\[speaker[ _]?\w+\\?\]", re.I)     # **[speaker_0]** · **[00:59:44] Ann:** · [Speaker 2]
CLOCK = re.compile(r"\\?\[[\d:.,]+\\?\]|\(\d{1,3}:\d{2}(?::\d{2})?\)|^\s*(?:\d+\s*$|[\d:.,]+\s*-->.*$)", re.M)
CUT = re.compile(r"\[\s*(?:\.\.\.|\u2026)\s*\]|\.\.\.|\u2026")


def _words(text: str) -> str:
    t = CLOCK.sub(" ", html.unescape(text or "")).lower().replace("\u2019", "'").replace("\u2018", "'")
    return " ".join(w for w in re.findall(r"[\w']+", t) if w not in FILLER)


def norm(text: str) -> str:
    """Words only, single-spaced and padded, so a substring test matches whole words. A change of speaker leaves a
    '|name' mark, so no match can run from one person into the next."""
    out, at, who = [], 0, None
    for m in TURN.finditer(text or ""):
        out.append(_words(text[at:m.start()]))
        label = "|" + re.sub(r"[^a-z0-9]", "", CLOCK.sub("", re.sub(r"\[[\d:.,]+\]", "", m.group(0))).lower())
        if label != who:
            out.append(label)
        at, who = m.end(), label
    return " " + " ".join(x for x in [*out, _words((text or "")[at:])] if x) + " "


def located(line: str, transcripts: list[str], *, least: int = MIN_WORDS, brackets: bool = False) -> bool:
    """Is this line, word for word, inside ONE person's words in ONE transcript? A marked cut ('...' or '[...]') splits
    it into parts of at least `least` words that must follow each other closely. `brackets`: an editor's [note] in a
    claim's quotation also counts as a cut. `transcripts` are already norm()-ed."""
    whole = f" {_words(line)} "                    # first as it stands: some transcripts contain '...' themselves
    if len(whole.split()) >= max(least, 1) and any(whole in t for t in transcripts):
        return True
    parts = CUT.split(re.sub(r"\[[^\]]*\]", "...", line) if brackets else line)
    parts = [f" {w} " for w in map(_words, parts) if w]
    if not parts or any(len(p.split()) < least for p in parts):
        return False

    def follow(t: str, i: int, end: int, turn: int) -> bool:
        if i == len(parts):
            return True
        if (i, end, turn) in dead:                 # without this, many one-word parts take exponential time
            return False
        dead.add((i, end, turn))
        at = t.find(parts[i], end)
        while at >= 0 and len(t[end:at].split()) <= MAX_GAP:
            now = t.rfind("|", 0, at)
            if now == turn or (now >= 0 and turn >= 0 and t[now:].split(" ", 1)[0] == t[turn:].split(" ", 1)[0]):
                if follow(t, i + 1, at + len(parts[i]) - 1, turn):
                    return True
            at = t.find(parts[i], at + 1)
        return False
    for t in transcripts:
        dead: set[tuple[int, int, int]] = set()
        at = t.find(parts[0])
        while at >= 0:
            if follow(t, 1, at + len(parts[0]) - 1, t.rfind("|", 0, at)):
                return True
            at = t.find(parts[0], at + 1)
    return False


def check(items: list[dict], lines: list[dict], transcripts: list[str]) -> dict[str, dict]:
    """claim_key -> {verdict, lines, where, speaker, why}. A claim with no usable entry is absent, which readers treat
    as unchecked. Code only ever lowers a verdict, never raises one; `where` and `speaker` need a line that was found."""
    ts, by_key = [norm(t) for t in transcripts], {it["claim_key"]: it for it in items}
    out: dict[str, dict] = {}
    for e in lines:
        it, verdict = by_key.get(e["key"]), e.get("verdict")
        if not it or verdict not in VERDICTS:
            continue
        given = [re.sub(r"\s+", " ", x).strip() for x in (e.get("lines") or []) if x.strip()]
        good = [x for x in given if len(x.split()) <= MAX_WORDS and located(x, ts)]
        why = str(e.get("why") or "")
        bad = [s for _, s in quoted_spans(it["text"]) if len(_words(s).split()) > 1
               and not located(s, ts, least=1, brackets=True)]
        if verdict in ("supported", "overstated", "reworded") and not good:
            verdict, why = "not_found", "no line given is in the transcript word for word"
        elif verdict == "supported" and len(good) < len(given):
            verdict, why = "reworded", "one of the lines given is not in the transcript word for word"
        elif verdict == "supported" and bad:
            verdict, why = "reworded", f'in quotation marks but not said: "{bad[0][:100]}"'
        old = out.get(e["key"])
        if old and VERDICTS.index(old["verdict"]) >= VERDICTS.index(verdict):
            continue
        out[e["key"]] = {"verdict": verdict, "lines": good[:MAX_LINES], "why": why,
                         "where": (str(e.get("where") or "")[:80] or None) if good else None,
                         "speaker": (str(e.get("speaker") or "").strip() or None) if good else None}
    return out


def read_lines(paths: list[str]) -> list[dict]:
    """Every file's entries in one list. Raises ValueError, naming the file, on anything that is not a clean list."""
    out: list[dict] = []
    for path in paths:
        with open(path, encoding="utf-8") as f:
            try:
                data = json.load(f)
            except json.JSONDecodeError as e:
                raise ValueError(f"{path}: {e}") from e
        for e in data if isinstance(data, list) else [None]:
            if not (isinstance(e, dict) and isinstance(e.get("key"), str) and isinstance(e.get("lines") or [], list)
                    and all(isinstance(x, str) for x in e.get("lines") or [])):
                raise ValueError(f'{path}: expected a JSON list of {{"key": text, "lines": [text], ...}}')
        out += data
    return out


def read_texts(paths: list[str]) -> list[str]:
    out = []
    for p in paths:
        with open(p, encoding="utf-8") as f:
            out.append(f.read())
    return out


def first_hand(md: str) -> list[dict]:
    from substrate import parse_brief
    return [it for it in parse_brief(md) if it["tier"] == "first_hand"]


def report(items: list[dict], res: dict[str, dict]) -> int:
    n = {v: sum(r["verdict"] == v for r in res.values()) for v in VERDICTS}
    print(f"source lines: {len(items)} first-hand claims · " + " · ".join(f"{k}={v}" for k, v in n.items())
          + f" · unchecked={len(items) - len(res)}")
    for it in items:
        if it["claim_key"] not in res:
            print(f"  UNCHECKED · {it['section'][:30]} · {it['text'][:160]}")
    fix = [(it, res[it["claim_key"]]) for it in items if res.get(it["claim_key"], {}).get("verdict") in FIX]
    for it, r in fix:
        print(f"  FIX {r['verdict']} · {it['section'][:30]} · {it['text'][:160]}\n      said: "
              + (" / ".join(r["lines"]) or "(nothing found)") + (f"\n      why: {r['why']}" if r["why"] else ""))
    return 1 if fix or len(res) < len(items) else 0


def selftest() -> int:
    t1 = ("**[speaker_1]** (01:04) we don't wanna just hire analysts anymore, right?\n(20:04) So if you have the right "
          "tool,\n(20:13) the model will, um, get it right most of the time.\n")
    t2 = "**[00:59:44] Ann Lee (Acme):** I\u2019ll never do it again, in general. We saw ninety percent.\n"

    def it(k: str, text: str) -> dict:
        return {"claim_key": k, "text": text, "section": "hot takes"}
    items = [it("a", "Stop hiring triage analysts."), it("b", '"I\'ll never do it again, in general" on scores'),
             it("c", '"I will never ever do that" on scores'), it("d", "Models are right most of the time."),
             it("e", "Made up."), it("f", "Nobody looked at this one.")]
    say = "we don't wanna just hire analysts anymore"
    res = check(items, [
        {"key": "a", "verdict": "overstated", "lines": [say], "speaker": "Jo Roe"},
        {"key": "b", "verdict": "supported", "lines": ["I'll never do it again, in general."]},
        {"key": "c", "verdict": "supported", "lines": ["I'll never do it again, in general."]},
        {"key": "d", "verdict": "supported", "lines": ["the right tool, the model will get it right most of the time"]},
        {"key": "e", "verdict": "supported", "lines": ["these words were never said here"], "speaker": "Jo Roe", "where": "1:00"},
        {"key": "zz", "verdict": "supported", "lines": [say]}, {"key": "f", "verdict": "great", "lines": [say]}], [t1, t2])
    ts = [norm(t1), norm(t2)]
    talk = "**[speaker_0]** should we fire the whole team?\n**[speaker_1]** No, hiring is the priority for us."
    run, cut = "the whole team no hiring is the priority", "should we fire the whole team ... hiring is the priority"

    def one(lines: list[str], text: str = "Stop hiring.") -> str:
        return check([it("q", text)], [{"key": "q", "verdict": "supported", "lines": lines}], [t1])["q"]["verdict"]

    def dup(*verdicts: str) -> str:
        return check([it("q", "x")], [{"key": "q", "verdict": v, "lines": [say]} for v in verdicts], [t1])["q"]["verdict"]

    def quiet(its: list[dict], r: dict) -> int:
        with contextlib.redirect_stdout(io.StringIO()):
            return report(its, r)
    checks = [
        ("the agent's overstated verdict is kept, with the real line and speaker",
         res["a"]["verdict"] == "overstated" and res["a"]["lines"] == [say] and res["a"]["speaker"] == "Jo Roe"),
        ("an exact quote passes, curly apostrophes and all", res["b"]["verdict"] == "supported"),
        ("supported, but the claim's own quotation was not said -> reworded", res["c"]["verdict"] == "reworded"),
        ("timestamps and fillers between words do not hide a real line", res["d"]["verdict"] == "supported"),
        ("an invented line -> not_found, and it is not stored",
         res["e"]["verdict"] == "not_found" and not res["e"]["lines"]),
        ("unknown key and unknown verdict are ignored, so the claim stays unchecked", "zz" not in res and "f" not in res),
        ("one changed word is not the same line", not located("we don't wanna ever hire analysts anymore", ts)),
        ("a marked cut is allowed in order, not reversed",
         located("don't wanna just hire ... So if you have the", ts) and not located("if you have the ... don't wanna just hire", ts)),
        ("random words joined by cuts are not a line", not located("we ... hire ... tool ... model", ts)),
        ("text in brackets is not a cut in a stored line", not located("we don't wanna just [fire the lazy] hire analysts", ts)),
        ("a cut cannot jump across the recording",
         not located("alpha beta gamma delta ... one two three four", [norm("alpha beta gamma delta " + "x " * 99 + "one two three four")])),
        ("a line cannot run from one speaker into the next", not located(run, [norm(talk)]) and not located(cut, [norm(talk)])),
        ("the same speaker's label between two cues does not hide a line",
         located("so if you have the right tool", [norm("[Speaker 1] so if you\n[Speaker 1] have the right tool")])),
        ("one invented line among real ones blocks supported", one([say, "these words were never said here"]) == "reworded"),
        ("a two-word quotation nobody said blocks supported", one([say], 'He called it "total fraud"') == "reworded"),
        ("duplicate entries keep the worst verdict, in either order", dup("supported", "overstated") == "overstated"
         == dup("overstated", "supported")),
        ("a claim nobody answered is reported and fails the check", quiet(items[:1], {}) == 1),
        ("speaker and place need a line that was found", res["e"]["speaker"] is None and res["e"]["where"] is None),
        ("parts of two transcripts are not one line", not located("hire analysts anymore ... never do it again", ts)),
        ("a fragment under the minimum proves nothing", not located("most of the", ts)),
        ("the transcript's own '...' does not hide a real line",
         located("so ... we never ship on a Friday", [norm("so ... we never ship on a Friday")])),
        ("text in another script is not ignored", not located("we don't wanna just \u043d\u0435\u0442 hire analysts", ts)),
        ("many one-word cuts stay fast", not located(" ... ".join(["the"] * 15 + ["zebra"]), [norm("the cat " * 600)], least=1)),
        ("whole words only", not located("on't wanna just hire analysts", ts)),
    ]
    for name, ok in checks:
        print(f"  {'✓' if ok else '✗'} {name}")
    print(f"selftest: {sum(ok for _, ok in checks)}/{len(checks)} pass")
    return 0 if all(ok for _, ok in checks) else 1


def main(argv: list[str]) -> int:
    if "--selftest" in argv:
        return selftest()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("verb", choices=["list", "check"])
    ap.add_argument("--brief", required=True)
    ap.add_argument("--out")
    ap.add_argument("--lines", action="append", default=[])
    ap.add_argument("--transcript", action="append", default=[])
    a = ap.parse_args(argv)
    items = first_hand(read_texts([a.brief])[0])
    try:
        lines = read_lines(a.lines)
    except ValueError as e:
        print(f"source lines: unusable file: {e}", file=sys.stderr)
        return 2
    if a.verb == "list":
        done = {e["key"] for e in lines}
        rows = [{"key": it["claim_key"], "section": it["section"], "claim": it["text"], "speaker": it["speaker"]}
                for it in items if it["claim_key"] not in done]
        body = json.dumps(rows, indent=1, ensure_ascii=False)
        if a.out:
            with open(a.out, "w", encoding="utf-8") as f:
                f.write(body + "\n")
        print(f"source lines: {len(rows)} of {len(items)} first-hand claims to check" if a.out else body)
        return 0 if items else 2
    if not a.lines or not a.transcript:
        ap.error("check needs --lines and at least one --transcript")
    return report(items, check(items, lines, read_texts(a.transcript)))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
