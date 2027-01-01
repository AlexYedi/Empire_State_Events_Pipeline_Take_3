#!/usr/bin/env python3
"""test_fanout_mail_withhold — no mail-derived line reaches a web specialist (YED-670, ADR-21).

The fan-out workflow (.claude/workflows/event-research-fanout.js) passes each specialist a slice of the
Prior-Context Pack. Every specialist holds WebSearch and WebFetch, so a mail-derived line in a slice is
private text sitting beside an outbound channel. `withholdMail` in the workflow drops those lines. This test
runs the real function, cut from the workflow file between its `<mail-withhold>` markers, under node.

It needs node and fails without it: a skipped privacy test is a test that does not test.

Usage:  python3 .claude/scripts/test_fanout_mail_withhold.py
"""
from __future__ import annotations
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
WORKFLOW = os.path.join(HERE, "..", "workflows", "event-research-fanout.js")

PRIVATE = "ZZPRIVATE"   # synthetic marker: must never survive
PUBLIC = "ZZPUBLIC"     # synthetic marker: must always survive

# (name, slice text, lines expected withheld)
CASES = [
    ("relationship-state line", f"""### Dana Example — VP Sales, Acme
- Led the 2025 pricing rebuild {PUBLIC}1 — `KNOWN` `[Notion People · 2026-10-02]`
- **Relationship state (Gmail):** Warm, 3 emails in May re: {PRIVATE}1 pilot
- **Refresh leads:** recent talks since October {PUBLIC}2""", 1),
    ("gmail provenance tag", f"""- Said the deal closes in Q1 {PRIVATE}2 — `UNVERIFIED` `[Gmail · 2026-11-03]`
- Raised a Series B {PUBLIC}3 — `KNOWN` `[TechCrunch · 2026-09-01 · https://example.com/b]`""", 1),
    ("gmail permalink", f"""- Intro from a mutual contact {PRIVATE}3 — `KNOWN` `[thread · 2026-08-01 · https://mail.google.com/mail/u/0/#inbox/abc]`
- Spoke at the June summit {PUBLIC}4 — `KNOWN` `[event brief · 2026-06-12]`""", 1),
    ("email-signal tier and prior correspondence", f"""- claim: pilot under discussion {PRIVATE}4 | tier: email-signal | source: Gmail | url:  | date: 2026-10-01
- **Prior correspondence:** Cold outbound sent 2026-04 {PRIVATE}5, no reply
- claim: launched v2 {PUBLIC}5 | tier: web-verified | source: blog | url: https://example.com/v2 | date: 2026-10-01""", 2),
    ("wrapped continuation under a mail line", f"""- **Relationship state (Gmail):** Warm; they asked about
  the {PRIVATE}6 renewal and a January call
- Next public fact {PUBLIC}6 — `KNOWN` `[site · 2026-01-01]`""", 2),
    ("emailed / inbox wording", f"""- Alex emailed their Head of Sales about {PRIVATE}7
- Mentioned in Alex's inbox twice {PRIVATE}8
- Hiring an AI lead {PUBLIC}7 — `KNOWN` `[careers page · 2026-11-20]`""", 2),
    ("nothing mail-derived: unchanged", f"""### Topic: agent evals
- Trend note {PUBLIC}8 — `STALE` `[Trend Radar 2026-11-01]`
- The company sells marketing automation {PUBLIC}9 — `KNOWN` `[site · 2026-03-01]`""", 0),
    ("empty slice", "", 0),
]

HARNESS = """
%s
const cases = JSON.parse(process.argv[1] || require('fs').readFileSync(0, 'utf8'))
process.stdout.write(JSON.stringify(cases.map(c => withholdMail(c))))
"""


def main() -> int:
    node = shutil.which("node")
    if not node:
        print("FAIL: node is not on PATH; this test must run, not skip")
        return 1
    src = open(WORKFLOW, encoding="utf-8").read()
    m = re.search(r"// <mail-withhold>\n(.*?)// </mail-withhold>", src, re.S)
    if not m:
        print("FAIL: <mail-withhold> block not found in event-research-fanout.js")
        return 1
    bad = 0

    def check(name: str, ok: bool, detail: str = "") -> None:
        nonlocal bad
        if not ok:
            bad += 1
            print(f"FAIL {name}{': ' + detail if detail else ''}")

    # The function must actually be applied to every dispatched slice, not just defined.
    body = src.replace(m.group(0), "")
    check("workflow calls withholdMail on slices", "withholdMail(raw.prior)" in body)
    check("specialists get the withheld slice", "const slice = sliceFor(s)" in body and "A.specialists[s.key]\n  let r" not in body)
    check("synthesizer still gets the whole pack", "A.prior_pack" in body)

    p = subprocess.run([node, "-e", HARNESS % m.group(1)], input=json.dumps([c[1] for c in CASES]),
                       capture_output=True, text=True, timeout=60)
    if p.returncode != 0:
        print(f"FAIL: node exited {p.returncode}: {p.stderr.strip()[:400]}")
        return 1
    out = json.loads(p.stdout)
    total = 3
    for (name, text, want), got in zip(CASES, out):
        total += 3
        check(f"{name}: no private marker survives", PRIVATE not in got["text"], got["text"][:200])
        check(f"{name}: every public marker survives",
              re.findall(PUBLIC + r"\d", text) == re.findall(PUBLIC + r"\d", got["text"]), got["text"][:200])
        check(f"{name}: withheld count", got["withheld"] == want, f"want {want}, got {got['withheld']}")
    print(f"test_fanout_mail_withhold: {total - bad}/{total} passed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
