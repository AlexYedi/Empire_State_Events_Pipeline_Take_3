#!/usr/bin/env python3
"""Deterministic pre-pass for the output-evaluator (YED-259): the checks a model shouldn't be trusted with.

  quotes   Every double-quoted span of 2+ words in a draft, matched against the transcript(s).
           Reports the best-matching transcript window, its score (0-1) and the speaker tag nearest it, then
           every word added, changed or dropped (YED-699). Filler (uh, um, er) is ignored on both sides, and a
           cut marked … or [brackets] splits the quote into parts that must follow one another; what [brackets] replaced is listed.
           verdict: match = every word is there · near = close, `differences` lists the words · no-match.
  sources  Every sentence carrying a figure (number, %, $, multiplier) or a funding/valuation verb,
           and whether the draft cites a URL anywhere. The evaluator judges each one; this only lists.
  x        An X (Twitter) draft, with an explicit --x-mode. thread: posts separated by lines of ---;
           per-post length (280), hook length (post 1 < 200), link placement (at most 1 link, in the
           last post) and hashtag count (at most 1 per post). standalone: the whole draft is one post;
           the same checks, but no hook rule (a 200-280 character standalone post is valid). Rules in
           .claude/references/x-content.md. Exit 4 when there is any finding.
  pronouns A draft (YED-596). Public copy names people and uses they/them: any he/him/his/she/her or
           Mr./Ms./Mrs./Miss + name outside quotation marks is a finding (exit 4), listed with its sentence.
           Inside quotation marks it is listed as `quoted` (the speaker's words; the quotes check covers them).
The output is JSON for the evaluator agent to read. It never edits the draft.

Usage:
  output_checks.py quotes  --draft DRAFT.md --transcript T1.md [--transcript T2.md ...] [--min 0.85]
  output_checks.py sources --draft DRAFT.md
  output_checks.py x       --draft DRAFT.md --x-mode standalone|thread
  output_checks.py pronouns --draft DRAFT.md
"""
import argparse
import difflib
import json
import re
import sys

QMARK = re.compile(r'["“”]')


def quoted_spans(text):
    """Pair double quotes in order within each line, so a short quote ("world model") can't
    swallow the text up to the next real quote. Yields (start, quote_text)."""
    offset = 0
    for line in text.split("\n"):
        marks = [m.start() for m in QMARK.finditer(line)]
        for a, b in zip(marks[0::2], marks[1::2]):
            yield offset + a, line[a + 1:b]
        offset += len(line) + 1
SPEAKER = re.compile(r"\[(speaker_\d+)\]")
FIGURE = re.compile(r"(\$\s?\d|\d[\d,.]*\s?(%|percent|x\b|k\b|m\b|bn\b|million|billion|thousand|tokens)|\b\d{2,}[\d,]*\b)", re.I)
MONEY_VERB = re.compile(r"\b(raised|valuation|valued|series [a-e]|acquired|acquisition|revenue|arr|funding|ipo)\b", re.I)
URL = re.compile(r"https?://\S+")
FILLER = {"uh", "uhh", "um", "umm", "mm", "hmm", "er", "erm", "ah"}
ELLIPSIS = re.compile(r"…|\.{3,}|(\[[^\]]*\])")   # a cut, or the editor's own words in [brackets]
TIMESTAMP = re.compile(r"\(\d+:\d\d(?::\d\d)?\)")      # (40:16) beside a speaker tag: not a spoken word
REACH = 400                                       # how far after one part of a cut quote the next part may sit, in words


def words(text):
    return [w for w in re.sub(r"[^\w\s']", " ", text.lower().replace("\u2019", "'")).split() if w not in FILLER]


def best_window(q_words, t_words):
    n = len(q_words)
    if n == 0 or len(t_words) < n:
        return 0.0, 0
    best, at = 0.0, 0
    sm = difflib.SequenceMatcher(autojunk=False)
    sm.set_seq2(q_words)
    # coarse pass on stride, then refine around the best hit
    stride = max(1, n // 4)
    for i in range(0, len(t_words) - n + 1, stride):
        sm.set_seq1(t_words[i:i + n])
        r = sm.ratio()
        if r > best:
            best, at = r, i
    for i in range(max(0, at - stride), min(len(t_words) - n, at + stride) + 1):
        for size in (n - 1, n, n + 1, n + 2):
            if size <= 0 or i + size > len(t_words):
                continue
            sm.set_seq1(t_words[i:i + size])
            r = sm.ratio()
            if r > best:
                best, at = r, i
    return round(best, 3), at


def differences(part, toks, at, floor=0):
    """Word by word, one unbroken part of a quote against the transcript near `at`: (differences, start, end).
    Words before `floor` belong to the part before this one and are never used again."""
    n = len(part)
    if toks[at:at + n] == part:
        return [], at, at + n
    lo = max(floor, at - 2)
    near = toks[lo:at + n + 6]
    ops = [o for o in difflib.SequenceMatcher(None, part, near, autojunk=False).get_opcodes() if o[0] != "equal"]
    out, start, end = [], lo, lo + len(near)
    for tag, i1, i2, j1, j2 in ops:
        if tag == "replace" and i1 == 0:                   # at an edge, only as many words as were swapped
            j1 = max(j1, j2 - (i2 - i1))
            start = lo + j1
        elif tag == "replace" and i2 == n:
            j2 = min(j2, j1 + i2 - i1)
            end = lo + j2
        said, quoted = " ".join(near[j1:j2]), " ".join(part[i1:i2])
        if tag == "insert" and i1 in (0, n):               # transcript words around the quote, not in it
            start, end = (lo + j2, end) if i1 == 0 else (start, lo + j1)
            continue
        repeat = tag == "insert" and near[j1:j2] in (near[j2:2 * j2 - j1], near[max(0, 2 * j1 - j2):j1])
        out.append({"insert": {"dropped repeat" if repeat else "dropped": said}, "delete": {"added": quoted},
                    "replace": {"changed": quoted, "said": said}}[tag])
    return out, start, end


def exact_chain(parts, toks):
    """Where every part is said word for word, in order, each within REACH of the one before: [(start, end)] or None."""
    def places(part):
        n = len(part)
        return [(i, i + n) for i in range(len(toks) - n + 1) if toks[i] == part[0] and toks[i:i + n] == part]

    chains = {end: [(start, end)] for start, end in places(parts[0])}      # by where the last part ended
    for part in parts[1:]:
        nxt = {}
        for start, end in places(part):
            before = [e for e in chains if e <= start <= e + REACH]
            if before:
                nxt[end] = [*chains[max(before)], (start, end)]            # the nearest earlier part: the smallest cut
        chains = nxt
    return min(chains.values(), key=lambda c: c[-1][1] - c[0][0]) if chains else None


def word_check(quote, toks):
    """Every word of the quote against the transcript, filler aside. Parts split by an ellipsis or [brackets] must
    follow one another. Returns {"differences", "skipped", "spans"}: skipped = words cut at each ellipsis, spans =
    where each part was found. Words an editor's [brackets] stand in for are listed, so a hidden "not" shows."""
    pieces = ELLIPSIS.split(quote)                         # text, bracket or None, text, bracket or None, text...
    parts, edits = [], []                                  # edits[i] = the bracket, if any, just before parts[i]
    bracket = None
    for k, piece in enumerate(pieces):
        if k % 2:
            bracket = piece or bracket
        elif words(piece):
            parts.append(words(piece))
            edits.append(bracket)
            bracket = None
    if not parts or not toks:
        return {"differences": [{"added": quote}], "skipped": [], "spans": []}
    diffs, spans = [], exact_chain(parts, toks)
    if spans is None:
        spans, pos = [], 0
        for part in parts:
            score, at = best_window(part, toks[pos:pos + REACH] if spans else toks)
            if not score:
                diffs.append({"added": " ".join(part)})
                spans.append(None)
                continue
            more, start, end = differences(part, toks, pos + at, pos)
            diffs += more
            spans.append((start, end))
            pos = end
    skipped, last = [], None
    for span, edit in zip(spans, edits):
        if span and last:
            skipped.append(max(0, span[0] - last[1]))
            if edit:
                said = " ".join(toks[last[1]:span[0]][:12])
                diffs.append({"bracketed": edit, "said": said or "(nothing)"})
        last = span or last
    return {"differences": diffs, "skipped": skipped, "spans": [s for s in spans if s]}


def cmd_quotes(args):
    draft = open(args.draft, errors="ignore").read()
    corpora = []
    for path in args.transcript:
        raw = TIMESTAMP.sub(" ", open(path, errors="ignore").read())
        # keep a per-word speaker tag and section heading, so a match can name who said it
        # (speaker ids restart per recording, so the section disambiguates them)
        toks, spk, cur, section = [], [], None, None
        for piece in re.split(r"(\[speaker_\d+\]|^## .*$)", raw, flags=re.M):
            stripped = piece.strip()
            if stripped.startswith("## "):
                section, cur = stripped[3:120], None
                continue
            m = SPEAKER.fullmatch(stripped) if stripped else None
            if m:
                cur = m.group(1)
                continue
            for w in words(piece):
                toks.append(w)
                spk.append((cur, section))
        corpora.append((path, toks, spk))
    results = []
    for start, q in quoted_spans(draft):
        q = q.strip()
        qw = words(q)
        if len(qw) < 2:  # 2-word phrases matter: "autonomous production" was a real misquote
            continue
        line_start = draft.rfind("\n", 0, start) + 1
        context = draft[line_start:start][-120:]
        best = {"score": 0.0, "differences": None}
        for path, toks, spk in corpora:
            score, at = best_window(qw, toks)
            check = word_check(q, toks)
            diffs, spans = check["differences"], check["spans"]
            if not diffs or all("bracketed" in d for d in diffs):
                score = 1.0
            at = spans[0][0] if spans else at
            voices = sorted({" · ".join(filter(None, v)) for a, b in spans for v in spk[a:b]})
            if len(voices) > 1:                            # one quote, two people: never a clean match
                diffs = [*diffs, {"several speakers": voices}]
            if score > best["score"]:
                best = {"score": score, "differences": diffs, "skipped_at_ellipsis": check["skipped"],
                        "transcript": path,
                        "speaker": spk[at][0] if spk else None, "section": spk[at][1] if spk else None,
                        "matched_text": " … ".join(" ".join(toks[a:b]) for a, b in spans)
                        or " ".join(toks[at:at + len(qw) + 2])}
        results.append({"quote": q, "lead_in": context.strip(), **best,
                        "verdict": "no-match" if best["score"] < args.min else "near" if best["differences"] else "match"})
    out = {"check": "quotes", "draft": args.draft, "threshold": args.min, "quotes": results,
           "summary": {"total": len(results), "no_match": sum(r["verdict"] == "no-match" for r in results),
                       "near": sum(r["verdict"] == "near" for r in results)}}
    print(json.dumps(out, indent=1))


def cmd_sources(args):
    draft = open(args.draft, errors="ignore").read()
    sentences = re.split(r"(?<=[.!?])\s+|\n+", draft)
    claims = []
    for s in sentences:
        s = s.strip()
        if len(s) < 12 or s.startswith(("#", "http", "- **", "**Source")):
            continue
        if FIGURE.search(s) or MONEY_VERB.search(s):
            claims.append({"sentence": s[:300], "has_url_inline": bool(URL.search(s))})
    out = {"check": "sources", "draft": args.draft, "urls_in_draft": len(set(URL.findall(draft))),
           "claims": claims, "summary": {"claim_candidates": len(claims)}}
    print(json.dumps(out, indent=1))


# ---------------------------------------------------------------------------
# x — X (Twitter) thread checks (E-05). Rules: .claude/references/x-content.md
# ---------------------------------------------------------------------------
X_POST_LIMIT = 280   # rule 1, X platform rule
X_HOOK_LIMIT = 200   # rule 3, house style: the hook must land UNDER 200
HASHTAG = re.compile(r"(?<!\w)#[A-Za-z0-9_]+")


def split_thread(text):
    """A thread draft is one or more posts separated by lines of ---."""
    return [p.strip() for p in re.split(r"^---+\s*$", text, flags=re.M) if p.strip()]


X_MODES = ("standalone", "thread")


def check_x_thread(text, mode="thread"):
    """Pure check of a draft file's text: a thread splits on lines of ---; a standalone post is the whole text."""
    if mode not in X_MODES:
        raise ValueError(f"x mode must be one of {X_MODES}")
    return check_x_posts(split_thread(text) if mode == "thread" else [text.strip()] if text.strip() else [], mode)


def check_x_posts(posts, mode):
    """Per-post length, hook length, link placement, hashtag count (x-content.md rules 1, 3, 5, 6). The hook rule
    (post 1 under 200) applies only to post 1 of a thread, never to a standalone post (review X4, 2 Dec: a valid
    200-280 character standalone post was flagged). Lists findings; never edits the draft."""
    findings = []
    if not posts:
        return {"check": "x", "posts": [], "findings": [{"check": "empty_draft"}],
                "summary": {"posts": 0, "findings": 1}}
    report = []
    for i, post in enumerate(posts):
        n = len(post)
        tags = HASHTAG.findall(post)
        report.append({"post": i + 1, "chars": n, "hashtags": len(tags),
                       "links": len(URL.findall(post))})
        if n > X_POST_LIMIT:
            findings.append({"post": i + 1, "check": "post_length",
                             "detail": f"{n} chars > {X_POST_LIMIT} (x-content.md rule 1)"})
        if mode == "thread" and i == 0 and n >= X_HOOK_LIMIT:
            findings.append({"post": 1, "check": "hook_length",
                             "detail": f"{n} chars, must be under {X_HOOK_LIMIT} (rule 3)"})
        if len(tags) > 1:
            findings.append({"post": i + 1, "check": "hashtag_count",
                             "detail": f"{len(tags)} hashtags, at most 1 (rule 6)"})
    links = [(i + 1, m.group()) for i, p in enumerate(posts) for m in URL.finditer(p)]
    if len(links) > 1:
        findings.append({"post": None, "check": "link_count",
                         "detail": f"{len(links)} links in thread, at most 1 (rule 5)"})
    if links and links[0][0] != len(posts):
        findings.append({"post": links[0][0], "check": "link_placement",
                         "detail": "link not in the last post (rule 5)"})
    return {"check": "x", "mode": mode, "posts": report, "findings": findings,
            "summary": {"posts": len(posts), "findings": len(findings)}}


def cmd_x(args):
    draft = open(args.draft, errors="ignore").read()
    out = check_x_thread(draft, args.x_mode)
    print(json.dumps(out | {"draft": args.draft}, indent=1))
    return 4 if out["findings"] else 0


# ---------------------------------------------------------------------------
# pronouns: YED-292, redesigned YED-596. Public copy names people and uses they/them. Any gendered third-person
# pronoun or honorific outside a quotation fails, sentence by sentence. The old check tried to work out who a
# "her" referred to (nearest name within 300 chars); code can't do coreference, and every miss was a real person
# misgendered in public. So it no longer attributes: it refuses. Pronouns INSIDE quotation marks are the
# speaker's own words; they are listed as `quoted` (not a failure) and the quote-fidelity check covers them.
# ---------------------------------------------------------------------------
GENDERED = re.compile(r"\b(he|him|his|himself|she|her|hers|herself)\b", re.I)
HONORIFIC = re.compile(r"\b(Mr|Mrs|Ms|Miss)\.?\s+[A-Z]")
QUOTED = re.compile(r'"[^"\n]*"|\u201c[^\u201d\n]*\u201d')


def _sentence(text, i):
    start = max(text.rfind(c, 0, i) for c in ".!?\n") + 1
    ends = [j for j in (text.find(c, i) for c in ".!?\n") if j != -1]
    return text[start:min(ends) + 1 if ends else len(text)].strip()


def check_pronouns(draft):
    """Every he/him/his/she/her (and Mr./Ms./Mrs./Miss + name) outside quotation marks is a finding; inside
    quotation marks it is listed as `quoted`. Never attributes, never edits the draft."""
    spans = [m.span() for m in QUOTED.finditer(draft)]
    inside = lambda i: any(a <= i < b for a, b in spans)      # noqa: E731
    findings, quoted = [], []
    for m in list(GENDERED.finditer(draft)) + list(HONORIFIC.finditer(draft)):
        item = {"word": m.group().strip(), "sentence": _sentence(draft, m.start())}
        (quoted if inside(m.start()) else findings).append(item)
    return {"check": "pronouns", "findings": findings, "quoted": quoted,
            "summary": {"findings": len(findings), "quoted": len(quoted),
                        "rule": "names and they/them only; gendered pronouns allowed only inside quotations"}}


def cmd_pronouns(args):
    out = check_pronouns(open(args.draft, errors="ignore").read())
    print(json.dumps(out | {"draft": args.draft}, indent=1))
    return 4 if out["findings"] else 0


def main():
    if "--selftest" in sys.argv:
        return selftest()
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    q = sub.add_parser("quotes")
    q.add_argument("--draft", required=True)
    q.add_argument("--transcript", action="append", required=True)
    q.add_argument("--min", type=float, default=0.85)
    s = sub.add_parser("sources")
    s.add_argument("--draft", required=True)
    x = sub.add_parser("x")
    x.add_argument("--draft", required=True)
    x.add_argument("--x-mode", required=True, choices=X_MODES,
                   help="standalone: one post, no hook rule; thread: posts split on lines of ---")
    pr = sub.add_parser("pronouns")
    pr.add_argument("--draft", required=True)
    a = p.parse_args()
    return {"quotes": cmd_quotes, "sources": cmd_sources, "x": cmd_x, "pronouns": cmd_pronouns}[a.cmd](a) or 0


# ---------------------------------------------------------------------------
# selftest — one passing and one failing input per check (E-07)
# ---------------------------------------------------------------------------
def selftest():
    """--selftest: run the quotes and sources checks on inline fixtures — one passing and
    one failing input per check. Temp files only; no network; no model; nothing edited."""
    import contextlib
    import io
    import json
    import os
    import shutil
    import tempfile

    checks = []

    def ck(name, cond):
        checks.append((name, bool(cond)))

    def run(argv):
        old_argv = sys.argv
        sys.argv = ["output_checks.py", *argv]
        try:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                main()
            return json.loads(buf.getvalue())
        finally:
            sys.argv = old_argv

    td = tempfile.mkdtemp(prefix="output_checks_selftest_")
    try:
        transcript = os.path.join(td, "transcript.md")
        with open(transcript, "w") as fh:
            fh.write("## Keynote\n"
                     "[speaker_0] We believe the world model is the next platform, and every "
                     "company will be rebuilt on top of it within five years.\n")

        # quotes — passing input: a quote lifted verbatim from the transcript
        passing = os.path.join(td, "pass.md")
        with open(passing, "w") as fh:
            fh.write('On stage, he argued that "the world model is the next platform" twice.\n')
        out = run(["quotes", "--draft", passing, "--transcript", transcript])
        ck("quotes: verbatim quote scores above the threshold and reports its speaker",
           out["summary"]["no_match"] == 0 and out["quotes"][0]["verdict"] == "match"
           and out["quotes"][0]["score"] >= out["threshold"]
           and out["quotes"][0]["speaker"] == "speaker_0")

        # quotes — failing input: a quote that appears in no transcript
        failing = os.path.join(td, "fail.md")
        with open(failing, "w") as fh:
            fh.write('He also claimed that "quantum synergy redefines everything" off stage.\n')
        out = run(["quotes", "--draft", failing, "--transcript", transcript])
        ck("quotes: fabricated quote is flagged no-match",
           out["summary"]["no_match"] == 1 and out["quotes"][0]["verdict"] == "no-match"
           and out["quotes"][0]["score"] < out["threshold"])

        # quotes — word by word (YED-699): each once passed as a match, at a score of 0.85 or more
        talk = ("we do not ship an agent until um three people have read every single trace it left and "
                "signed the page that is the rule and nobody gets to skip it so we so we wait not even me").split()
        for name, quote, want in (
                ("verbatim, filler aside", "We do not ship an agent until three people have read every single trace", []),
                ("a dropped word", "three people have read every trace it left and signed the page", [{"dropped": "single"}]),
                ("a changed word", "three people have read every single log it left and signed the page", [{"changed": "log", "said": "trace"}]),
                ("an added word", "three senior people have read every single trace it left", [{"added": "senior"}]),
                ("a lost not", "we do ship an agent until three people have read every single trace", [{"dropped": "not"}]),
                ("a changed first word", "four people have read every single trace it left", [{"changed": "four", "said": "three"}]),
                ("a changed last word", "three people have read every single trace it wrote", [{"changed": "wrote", "said": "left"}]),
                ("a stammer left out", "nobody gets to skip it so we wait", [{"dropped repeat": "so we"}]),
                ("a marked cut", "three people have read every single trace… nobody gets to skip it", []),
                ("the editor's own word in brackets", "three people have read every [agent] trace it left",
                 [{"bracketed": "[agent]", "said": "single"}]),
                ("parts out of order", "nobody gets to skip it… we do not ship an agent", None)):
            got = word_check(quote, words(" ".join(talk)))["differences"]
            ck(f"quotes: {name}", bool(got) if want is None else got == want)
        stamped = os.path.join(td, "stamped.md")
        many = ["go", "go"]
        ck("quotes: a word said twice cannot be quoted three times", bool(word_check("go… go… go", many)["differences"]))
        ck("quotes: a bracket hiding a 'not' is listed",
           word_check("we will [definitely] ship", "we will not ship".split())["differences"] == [{"bracketed": "[definitely]", "said": "not"}])
        far = ("we ship " * 60 + "x " * 500 + "we ship later but later we never stop").split()
        ck("quotes: the right place is found behind 60 earlier ones", word_check("we ship… never stop", far)["differences"] == [])
        ck("quotes: a later middle part is used when the first is too far from the end",
           word_check("start here… the middle… the end", ("start here the middle " + "x " * 390 + "the middle " + "y " * 20 + "the end").split())["differences"] == [])
        two = os.path.join(td, "two.md")
        with open(two, "w") as fh:
            fh.write("**[speaker_1]** We were three people at the start.\n**[speaker_2]** Then the whole budget went away.\n")
        with open(passing, "w") as fh:
            fh.write('"We were three people… the whole budget went away"\n')
        joined = run(["quotes", "--draft", passing, "--transcript", two])["quotes"][0]
        ck("quotes: one quote joined from two speakers is not a match",
           joined["verdict"] == "near" and joined["differences"] == [{"several speakers": ["speaker_1", "speaker_2"]}])
        ck("quotes: the whole cut passage is shown", joined["matched_text"] == "we were three people … the whole budget went away")
        with open(stamped, "w") as fh:
            fh.write("**[speaker_1]** (40:16)  Red flags, we are not\n**[speaker_1]** (40:19)  allowed to drop any.\n")
        with open(passing, "w") as fh:
            fh.write('"Red flags, we are not allowed to drop any"\n')
        ck("quotes: a timestamp inside the passage is not a word",
           run(["quotes", "--draft", passing, "--transcript", stamped])["quotes"][0]["verdict"] == "match")
        with open(passing, "w") as fh:
            fh.write('"The world model is the platform, and every company will be rebuilt on top of it"\n')
        out = run(["quotes", "--draft", passing, "--transcript", transcript])
        ck("quotes: a quote missing a word scores above the threshold and is near, not match",
           out["quotes"][0]["score"] >= out["threshold"] and out["quotes"][0]["verdict"] == "near"
           and out["quotes"][0]["differences"] == [{"dropped": "next"}] and out["summary"]["near"] == 1)

        sources_draft = os.path.join(td, "sources.md")
        with open(sources_draft, "w") as fh:
            fh.write("Acme raised $20M in Series A funding (https://acme.example/round).\n"
                     "Valuation tripled across the category last year.\n"
                     "A plain closing sentence with no figures at all.\n")
        out = run(["sources", "--draft", sources_draft])
        claims = out["claims"]
        # quotes — sources: passing input: the figure sentence is listed and its inline URL counted
        ck("sources: the funding sentence is a claim candidate with its inline URL counted",
           out["summary"]["claim_candidates"] == 2 and len(claims) == 2
           and claims[0]["has_url_inline"] is True and out["urls_in_draft"] == 1)
        # sources — failing input: the unattributed claim is listed without a URL; the plain sentence is not
        ck("sources: the unattributed valuation claim is listed with no URL, the plain sentence is not",
           claims[1]["has_url_inline"] is False and all("plain closing" not in c["sentence"] for c in claims))

        # ---- x (E-05): one passing thread, one failing input per check ----
        hook = "Last night a founder said the quiet part: their AI stack costs more than the team it replaced."
        good_thread = "\n---\n".join([
            hook,
            "Every vendor demo showed the same three slides. Nobody showed the invoice.",
            "The pattern to watch: budgets moving from seats to outcomes, with no baseline to compare against.",
            "More on what the room agreed and argued about: https://recap.example/room-12",
        ])
        ok_thread = os.path.join(td, "thread_ok.md")
        with open(ok_thread, "w") as fh:
            fh.write(good_thread)
        out = run(["x", "--x-mode", "thread", "--draft", ok_thread])
        ck("x: a 4-post thread with one last-post link and no hashtags reports zero findings",
           out["summary"]["posts"] == 4 and out["summary"]["findings"] == 0)

        long_post = os.path.join(td, "thread_long.md")
        with open(long_post, "w") as fh:
            fh.write(hook + "\n---\n" + "word " * 60)  # 300 chars > 280
        out = run(["x", "--x-mode", "thread", "--draft", long_post])
        ck("x: a post over 280 chars is flagged post_length",
           any(f["check"] == "post_length" and f["post"] == 2 for f in out["findings"]))

        long_hook = os.path.join(td, "thread_hook.md")
        with open(long_hook, "w") as fh:
            fh.write("Takeaway " * 25 + "\n---\nnext post")  # 225 chars, < 280 but >= 200
        out = run(["x", "--x-mode", "thread", "--draft", long_hook])
        ck("x: a hook of 200+ chars is flagged hook_length even under the 280 cap",
           any(f["check"] == "hook_length" and f["post"] == 1 for f in out["findings"]))

        early_link = os.path.join(td, "thread_link.md")
        with open(early_link, "w") as fh:
            fh.write("Hook with the link up front: https://recap.example/room-12\n---\npost two")
        out = run(["x", "--x-mode", "thread", "--draft", early_link])
        ck("x: a link in a non-last post is flagged link_placement",
           any(f["check"] == "link_placement" and f["post"] == 1 for f in out["findings"]))

        two_links = os.path.join(td, "thread_2links.md")
        with open(two_links, "w") as fh:
            fh.write("Hook post\n---\nmiddle post https://a.example/one\n---\nlast post https://b.example/two")
        out = run(["x", "--x-mode", "thread", "--draft", two_links])
        ck("x: two links in one thread are flagged link_count",
           any(f["check"] == "link_count" for f in out["findings"]))

        tag_wall = os.path.join(td, "thread_tags.md")
        with open(tag_wall, "w") as fh:
            fh.write(hook + "\n---\npost two #AgenticAI #MLOps")
        out = run(["x", "--x-mode", "thread", "--draft", tag_wall])
        ck("x: two hashtags on one post are flagged hashtag_count",
           any(f["check"] == "hashtag_count" and f["post"] == 2 for f in out["findings"]))
        round2_selftest(ck, td)
        pronouns_selftest(ck, td)
    finally:
        shutil.rmtree(td, ignore_errors=True)

    fails = [n for n, ok in checks if not ok]
    for n, ok in checks:
        print(f"  {'✓' if ok else '✗'} {n}")
    print(f"selftest: {len(checks) - len(fails)}/{len(checks)} output-checks cases pass")
    return 0 if not fails else 1


def round2_selftest(ck, td):
    """Review X4 (2 Dec): standalone vs thread, and a nonzero exit on findings. Each case is caught on its own."""
    import contextlib
    import io
    import os

    def cli(text, mode):
        p = os.path.join(td, f"r2-{mode}-{len(text)}.md")
        open(p, "w").write(text)
        old = sys.argv
        sys.argv = ["output_checks.py", "x", "--draft", p, "--x-mode", mode]
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                return main()
        finally:
            sys.argv = old

    def case(name, fn):
        try:
            ck(name, fn())
        except BaseException as e:  # noqa: BLE001  (an old API raising is a failing case, not a crash)
            ck(f"{name} (raised {type(e).__name__}: {str(e)[:60]})", False)
    s200, s280, s281 = "s" * 200, "s" * 280, "s" * 281
    case("X4 x: a 200-char standalone post passes (exit 0, no hook finding)", lambda: cli(s200, "standalone") == 0)
    case("X4 x: a 280-char standalone post passes", lambda: cli(s280, "standalone") == 0)
    case("X4 x: a 281-char standalone post fails, exit 4", lambda: cli(s281, "standalone") == 4)
    case("X4 x: a thread hook of 200 chars fails, exit 4", lambda: cli(s200 + "\n---\nnext post", "thread") == 4)
    case("X4 x: an oversized later thread post fails, exit 4",
         lambda: cli("short hook\n---\n" + s281, "thread") == 4)
    case("X4 x: a valid thread exits 0", lambda: cli("short hook\n---\nsecond post\n---\nthird post", "thread") == 0)


def pronouns_selftest(ck, td):
    """YED-596: no attribution. Every unquoted gendered pronoun or honorific fails; quoted ones are listed."""
    f = lambda t: [x["word"].lower() for x in check_pronouns(t)["findings"]]      # noqa: E731
    ck("pronouns: pronoun before the name fails ('In her keynote, Dessa...')", f("In her keynote, Dessa argued for evals.") == ["her"])
    ck("pronouns: a pronoun far from any name still fails", f("Dessa opened. " + "x " * 200 + "Then she left.") == ["she"])
    ck("pronouns: a role noun with no name fails ('The CTO of Acme argued her case')", f("The CTO of Acme argued her case.") == ["her"])
    ck("pronouns: a person in no brief fails", f("I met a founder; he builds evals.") == ["he"])
    ck("pronouns: 'his or her' fails twice", f("Every buyer wants his or her own data.") == ["his", "her"])
    ck("pronouns: an honorific fails ('Ms. Ferraine')", f("Ms. Ferraine closed the night.") == ["ms. f"])
    ck("pronouns: all caps fails", f("HER TEAM SHIPS WEEKLY.") == ["her"])
    ck("pronouns: they/them and names pass", f("Dessa said their team ships weekly; Raj said they did not.") == [])
    ck("pronouns: 'there', 'Hershey', 'the', 'other', 'heard' are not matched", f("There, the other Hershey team heard it.") == [])
    q = check_pronouns("Dessa put it plainly: \u201cshe who ships, wins.\u201d Raj said \"his team agreed\".")
    ck("pronouns: curly- and straight-quoted pronouns are listed as quoted, not failed",
       q["findings"] == [] and [x["word"] for x in q["quoted"]] == ["she", "his"])
    ck("pronouns: the sentence is reported with each finding",
       check_pronouns("Dessa opened. She argued for evals. Raj closed.")["findings"][0]["sentence"] == "She argued for evals.")

if __name__ == "__main__":
    sys.exit(main())
