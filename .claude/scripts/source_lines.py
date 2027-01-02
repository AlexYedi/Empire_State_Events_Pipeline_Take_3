#!/usr/bin/env python3
"""Tie each first-hand claim in a post-event brief to the transcript line it came from (YED-653, YED-700 gap 2).

Why: on 2 Jan 2027, 12 of 42 checkable first-hand claims did not match their transcript (29%, range 17-44%), and no
first-hand claim stored the words it came from. An agent proposes the line; this code proves the line is in the
transcript. What code cannot prove (does the line support the claim?) stays the agent's verdict and is stored as such.

    source_lines.py list  --brief B.md --out CLAIMS.json
    source_lines.py check --brief B.md --lines LINES.json --transcript T.md [--transcript T2.md ...]
    source_lines.py --selftest

LINES.json is a list of {"key", "verdict", "lines": [exact words], "where", "speaker", "why"}; verdicts are in VERDICTS.
`check` exits 0 when nothing needs a fix, 1 when a claim's wording should be fixed in the brief, 2 on a bad file.
`substrate.py stage-claims --source-lines` runs the same check again before it writes. No network, no writes here."""
from __future__ import annotations

import argparse
import html
import json
import re
import sys

from output_checks import quoted_spans

VERDICTS = ("supported", "overstated", "reworded", "not_found", "not_checkable")
FIX = ("overstated", "reworded", "not_found")
MIN_WORDS, MAX_WORDS, MAX_LINES = 4, 60, 3
FILLER = {"uh", "um", "mm"}
# Cue and turn markup that sits between words: (04:19) · [00:59:44] · 00:01 --> 00:03 · **[speaker_0]** · [Speaker 2]
MARKUP = re.compile(r"\*\*\[[^\]\n]*\][^*\n]*\*\*|\\?\[(?:speaker[ _]?\w+|[\d:.,]+)\\?\]|\(\d{1,3}:\d{2}(?::\d{2})?\)"
                    r"|^\s*(?:\d+\s*$|[\d:.,]+\s*-->.*$)", re.I | re.M)


def norm(text: str) -> str:
    """Words only, single-spaced and padded, so a substring test can only match whole words."""
    t = MARKUP.sub(" ", html.unescape(text or "")).lower().replace("\u2019", "'").replace("\u2018", "'")
    return " " + " ".join(w for w in re.findall(r"[a-z0-9']+", t) if w not in FILLER) + " "


def located(line: str, transcripts: list[str]) -> bool:
    """Is this line, word for word, inside ONE transcript? A marked cut ('...' or '[...]') splits it into parts that
    must each be found, in order. `transcripts` are already norm()-ed."""
    parts = [norm(p) for p in re.split(r"\.\.\.|\u2026|\[[^\]]*\]", line)]
    parts = [p for p in parts if p.strip()]
    if sum(len(p.split()) for p in parts) < MIN_WORDS:
        return False
    for t in transcripts:
        at = 0
        for p in parts:
            at = t.find(p, at)
            if at < 0:
                break
            at += len(p) - 1
        else:
            return True
    return False


def check(items: list[dict], lines: list[dict], transcripts: list[str]) -> dict[str, dict]:
    """claim_key -> {verdict, lines, where, speaker, why}. A claim with no usable entry is absent, which readers treat
    as unchecked. Code only ever lowers a verdict, never raises one."""
    ts, by_key = [norm(t) for t in transcripts], {it["claim_key"]: it for it in items}
    out: dict[str, dict] = {}
    for e in lines:
        it, verdict = by_key.get(e.get("key")), e.get("verdict")
        if not it or verdict not in VERDICTS:
            continue
        given = [re.sub(r"\s+", " ", x).strip() for x in (e.get("lines") or []) if isinstance(x, str) and x.strip()]
        good = [x for x in given if len(x.split()) <= MAX_WORDS and located(x, ts)][:MAX_LINES]
        why = str(e.get("why") or "")
        if verdict in ("supported", "overstated", "reworded") and not good:
            verdict, why = "not_found", "no line given is in the transcript word for word"
        elif verdict == "supported":
            bad = [s for _, s in quoted_spans(it["text"]) if len(norm(s).split()) >= MIN_WORDS and not located(s, ts)]
            if bad:
                verdict, why = "reworded", f'in quotation marks but not said: "{bad[0][:100]}"'
        out[it["claim_key"]] = {"verdict": verdict, "lines": good, "where": str(e.get("where") or "")[:80] or None,
                                "speaker": (str(e.get("speaker") or "").strip() or None), "why": why}
    return out


def read_lines(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list) or not all(isinstance(e, dict) for e in data):
        raise ValueError("expected a JSON list of objects")
    return data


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
    fix = [(it, res[it["claim_key"]]) for it in items if res.get(it["claim_key"], {}).get("verdict") in FIX]
    for it, r in fix:
        print(f"  FIX {r['verdict']} · {it['section'][:30]} · {it['text'][:160]}\n      said: "
              + (" / ".join(r["lines"]) or "(nothing found)") + (f"\n      why: {r['why']}" if r["why"] else ""))
    return 1 if fix else 0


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
        {"key": "e", "verdict": "supported", "lines": ["these words were never said here"]},
        {"key": "zz", "verdict": "supported", "lines": [say]}, {"key": "f", "verdict": "great", "lines": [say]}], [t1, t2])
    ts = [norm(t1), norm(t2)]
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
        ("a marked cut is allowed in order, not reversed", located("we don't wanna just ... analysts anymore right", ts)
         and not located("analysts anymore right ... we don't wanna just", ts)),
        ("parts of two transcripts are not one line", not located("hire analysts anymore ... never do it again", ts)),
        ("a fragment under the minimum proves nothing", not located("most of the", ts)),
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
    ap.add_argument("--lines")
    ap.add_argument("--transcript", action="append", default=[])
    a = ap.parse_args(argv)
    items = first_hand(read_texts([a.brief])[0])
    if a.verb == "list":
        rows = [{"key": it["claim_key"], "section": it["section"], "claim": it["text"], "speaker": it["speaker"]}
                for it in items]
        body = json.dumps(rows, indent=1, ensure_ascii=False)
        if a.out:
            with open(a.out, "w", encoding="utf-8") as f:
                f.write(body + "\n")
        print(f"source lines: {len(rows)} first-hand claims to check" if a.out else body)
        return 0 if rows else 2
    if not a.lines or not a.transcript:
        ap.error("check needs --lines and at least one --transcript")
    try:
        lines = read_lines(a.lines)
    except ValueError as e:
        print(f"source lines: {a.lines} is not usable: {e}", file=sys.stderr)
        return 2
    return report(items, check(items, lines, read_texts(a.transcript)))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
