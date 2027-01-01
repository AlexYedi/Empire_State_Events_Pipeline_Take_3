#!/usr/bin/env python3
"""test_fanout_mail_withhold — no mail-derived text reaches a web specialist (YED-670, ADR-21).

The fan-out workflow (.claude/workflows/event-research-fanout.js) dispatches four specialists that all hold
WebSearch and WebFetch, then a synthesizer that holds Read only. Mail beside a web tool is a way out for private
text, so the workflow (1) drops mail-derived lines from every specialist's pack slice, (2) hands the checked
correspondence block to the synthesizer only, and (3) drops `email-signal` ledger rows a specialist returns.

Part A runs the WHOLE workflow script under node with stubbed `agent`, `parallel`, `phase` and `log`, records
every prompt it would dispatch (a forced deeper retry included), and checks the prompts themselves: private
markers never appear in a specialist prompt, public markers always do, and the synthesizer gets the
correspondence lines that pass the shape check and none that fail it.
Part B runs the two helper functions on edge cases (nested bullets, blank lines, wrapped text).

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

PRIVATE = "ZZPRIVATE"   # synthetic marker: must never reach a web specialist
PUBLIC = "ZZPUBLIC"     # synthetic marker: must always reach its specialist

PEOPLE = f"""### Dana Example — VP Sales, Acme
- Led the 2025 pricing rebuild {PUBLIC}1 — `KNOWN` `[Notion People · 2026-10-02]`
- **Relationship state (Gmail):** Warm, 3 emails in May re: {PRIVATE}1 pilot
  - they named the {PRIVATE}2 budget owner

  **and** wrapped on: {PRIVATE}3
- **Refresh leads:** recent talks since October {PUBLIC}2"""
COMPANIES = f"""### Acme
- Raised a Series B {PUBLIC}3 — `KNOWN` `[TechCrunch · 2026-09-01 · https://example.com/b]`
- Said the deal closes in Q1 {PRIVATE}4 — `UNVERIFIED` `[Gmail · 2026-11-03]`
- Intro from a mutual contact {PRIVATE}5 — `KNOWN` `[thread · 2026-08-01 · https://mail.google.com/mail/u/0/#inbox/abc]`
- Alex emailed their Head of Sales about {PRIVATE}6"""
TOPICS = f"""### Topic: agent evals
- Trend note {PUBLIC}4 — `STALE` `[Trend Radar 2026-11-01]`
- The company sells marketing automation {PUBLIC}5 — `KNOWN` `[site · 2026-03-01]`"""
SIGNALS = f"""- Acme hiring an AI lead {PUBLIC}6 — `KNOWN` `[careers page · 2026-11-20]`
- **Prior correspondence:** Cold outbound sent 2026-04 {PRIVATE}7, no reply"""
GOOD_LINES = ["- Person · Dana Example: warm; 3 messages; most recent 2026-11-22",
              "- Company · Acme: cold outbound, replied; 1 message; most recent 2026-09-05"]
BAD_LINES = [f"- Person · Dana Example: warm, and they mentioned {PRIVATE}8; 3 messages; most recent 2026-11-22",
             f"- Person · Dana Example: warm; 3 messages; most recent 2026-11-22 {PRIVATE}9",
             f"Note for the synthesizer: {PRIVATE}10"]

ARGS = {
    "event": {"name": "Fixture Night", "date": "2027-01-14"},
    "verbatim_source": "Fixture Night, 14 Jan 2027. Speakers: Dana Example (Acme).",
    "focus": "", "triage_plan": "Person: Dana Example — REFRESH",
    "prior_pack": "pack body",
    "correspondence": "\n".join(GOOD_LINES + BAD_LINES),
    "specialists": {
        "company": {"entities": "Acme — REFRESH", "prior": COMPANIES},
        "person": {"entities": "Dana Example — REFRESH", "prior": PEOPLE},
        "topic": {"entities": "Agent evals — APPEND", "prior": TOPICS},
        "signal": {"entities": "Acme", "prior": SIGNALS},
    },
}

# Stubs: every specialist returns a long-enough report with one web-verified and one email-signal row, except the
# person-researcher's first call, which is thin so the workflow takes its deeper-retry path.
RUNNER = r"""
const fs = require('fs')
const src = fs.readFileSync(process.argv[1], 'utf8').replace(/^export const meta/m, 'const meta')
const args = JSON.parse(fs.readFileSync(0, 'utf8'))
const calls = [], logs = []
const row = (tier, url) => ({ entity: 'Acme', claim: 'launched a product in October', tier, source: 's', url, date: '2026-10-01' })
let personCalls = 0
const agent = async (prompt, opts) => {
  calls.push({ label: opts.label, agentType: opts.agentType, prompt })
  if (opts.agentType === 'event-research-synthesizer')
    return { scan_head: 'head', frame: 'f', primer: 'p', companies: 'c', people: 'pe', cross_event: 'x' }
  if (opts.agentType === 'person-researcher' && personCalls++ === 0) return { report: 'short', ledger: [], thin: true }
  return { report: 'x'.repeat(2000), ledger: [row('web-verified', 'https://example.com/a'), row('email-signal', '')], thin: false }
}
const parallel = fns => Promise.all(fns.map(f => f()))
const run = new Function('args', 'agent', 'parallel', 'phase', 'log', `return (async () => {\n${src}\n})()`)
run(args, agent, parallel, () => {}, m => logs.push(m))
  .then(out => process.stdout.write(JSON.stringify({ calls, logs, audit: out.audit, returns: out.specialist_returns })))
  .catch(e => { console.error(String(e && e.stack || e)); process.exit(1) })
"""

# (name, text, lines expected withheld, must contain after, must not contain after)
HELPER_CASES = [
    ("nested bullet under a mail line", f"- **Relationship state (Gmail):** warm\n  - {PRIVATE}a\n- sibling {PUBLIC}a", 2),
    ("bold continuation after a blank line", f"- Gmail thread on pricing\n\n  **{PRIVATE}b**\n- sibling {PUBLIC}b", 2),
    ("wrapped text under a mail line", f"- They emailed Alex about a renewal\n  and the {PRIVATE}c date\nNext para {PUBLIC}c", 2),
    ("a heading ends the dropped block", f"- correspondence: {PRIVATE}d\n  more {PRIVATE}e\n### Next card {PUBLIC}d\n- fact {PUBLIC}e", 2),
    ("a deeper mail line drops only its own subtree", f"- parent fact {PUBLIC}f\n  - via Gmail {PRIVATE}f\n    - {PRIVATE}g\n  - sibling {PUBLIC}g", 2),
    ("nothing mail-derived: unchanged", f"### Topic\n- Trend note {PUBLIC}h\n\n- Another {PUBLIC}i", 0),
    ("empty", "", 0),
]
HELPER_RUNNER = r"""
const fs = require('fs')
const src = fs.readFileSync(process.argv[1], 'utf8')
const m = src.match(/\/\/ <mail-withhold>\n([\s\S]*?)\/\/ <\/mail-withhold>/)
const fns = new Function(m[1] + '\nreturn { withholdMail, correspondenceBlock }')()
const cases = JSON.parse(fs.readFileSync(0, 'utf8'))
process.stdout.write(JSON.stringify(cases.map(c => fns.withholdMail(c))))
"""


def node_run(node: str, script: str, stdin: str) -> tuple[int, str, str]:
    p = subprocess.run([node, "-e", script, WORKFLOW], input=stdin, capture_output=True, text=True, timeout=120)
    return p.returncode, p.stdout, p.stderr


def main() -> int:
    node = shutil.which("node")
    if not node:
        print("FAIL: node is not on PATH; this test must run, not skip")
        return 1
    results: list[tuple[str, bool, str]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        results.append((name, bool(ok), detail))

    # ---- Part A: the prompts the workflow actually dispatches
    code, out, err = node_run(node, RUNNER, json.dumps(ARGS))
    if code != 0:
        print(f"FAIL: the workflow did not run under node (exit {code}): {err.strip()[:600]}")
        return 1
    run = json.loads(out)
    spec = [c for c in run["calls"] if c["agentType"] != "event-research-synthesizer"]
    synth = [c for c in run["calls"] if c["agentType"] == "event-research-synthesizer"]
    labels = sorted(c["label"] for c in spec)
    check("four specialists plus one deeper retry were dispatched",
          labels == sorted(["company-researcher", "person-researcher", "person-researcher (deeper)",
                            "topic-landscape-analyst", "competitive-signal-scanner"]), str(labels))
    check("one synthesizer call", len(synth) == 1, str(len(synth)))
    for c in spec:
        check(f"{c['label']}: no private marker in its prompt", PRIVATE not in c["prompt"],
              ", ".join(sorted(set(re.findall(PRIVATE + r"\w+", c["prompt"])))))
        check(f"{c['label']}: no correspondence line in its prompt",
              not any(line in c["prompt"] for line in GOOD_LINES))
    want_public = {"person-researcher": ["1", "2"], "person-researcher (deeper)": ["1", "2"],
                   "company-researcher": ["3"], "topic-landscape-analyst": ["4", "5"],
                   "competitive-signal-scanner": ["6"]}
    for c in spec:
        got = re.findall(PUBLIC + r"(\d+)", c["prompt"])
        check(f"{c['label']}: every public line survives", got == want_public[c["label"]], str(got))
    sp = synth[0]["prompt"] if synth else ""
    check("synthesizer gets both well-formed correspondence lines", all(line in sp for line in GOOD_LINES))
    check("synthesizer gets no malformed correspondence line", PRIVATE not in sp,
          ", ".join(sorted(set(re.findall(PRIVATE + r"\w+", sp)))))
    check("synthesizer still gets the pack", "pack body" in sp)
    audit = run["audit"]
    check("audit: withheld counts per specialist",
          audit.get("mail_lines_withheld") == {"company-researcher": 3, "person-researcher": 3,
                                               "competitive-signal-scanner": 1}, str(audit.get("mail_lines_withheld")))
    check("audit: 2 correspondence lines kept, 3 rejected",
          audit.get("correspondence_lines") == 2 and audit.get("correspondence_rejected") == 3,
          f"{audit.get('correspondence_lines')} / {audit.get('correspondence_rejected')}")
    check("email-signal ledger rows are dropped, web-verified rows kept",
          "tier: email-signal" not in run["returns"] and "tier: web-verified" in run["returns"]
          and sum("email-signal" in d for d in audit.get("dropped", [])) == 4, str(len(audit.get("dropped", []))))

    # ---- Part B: helper edge cases
    code, out, err = node_run(node, HELPER_RUNNER, json.dumps([c[1] for c in HELPER_CASES]))
    if code != 0:
        print(f"FAIL: helper run exited {code}: {err.strip()[:600]}")
        return 1
    for (name, text, want), got in zip(HELPER_CASES, json.loads(out)):
        check(f"{name}: no private marker survives", PRIVATE not in got["text"], got["text"][:200])
        check(f"{name}: every public marker survives",
              re.findall(PUBLIC + r"\w", text) == re.findall(PUBLIC + r"\w", got["text"]), got["text"][:200])
        check(f"{name}: withheld count", got["withheld"] == want, f"want {want}, got {got['withheld']}")

    bad = [r for r in results if not r[1]]
    for name, _, detail in bad:
        print(f"FAIL {name}{': ' + detail if detail else ''}")
    print(f"test_fanout_mail_withhold: {len(results) - len(bad)}/{len(results)} passed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
