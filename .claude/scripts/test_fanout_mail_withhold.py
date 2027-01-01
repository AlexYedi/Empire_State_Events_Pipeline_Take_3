#!/usr/bin/env python3
"""test_fanout_mail_withhold — mail stays out of every prompt but the mail agent's (YED-670, ADR-21).

The fan-out workflow (.claude/workflows/event-research-fanout.js) runs a mail-only contact lookup, then four
specialists that all hold WebSearch and WebFetch, then a synthesizer whose Evidence Set is staged to the graph.
Mail beside a web tool is a way out for private text.

Part A runs the WHOLE workflow under node with stubbed agents, records every prompt it would dispatch (a forced
retry included) and checks the prompts and the returned Scan head. Scenarios: a reply carrying planted private text,
a failed lookup, a dead reader, a clean empty lookup, and a stale session where the reader cannot start.
Part B runs withholdMail on edge cases (nested bullets, blank lines, sections).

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
- **Prior correspondence:** Cold outbound sent 2026-04 {PRIVATE}7, no reply
- Person · Dana Example: warm; at least 2 messages; most recent 2026-01-02 {PRIVATE}8
## Prior contact
- an older brief's section {PRIVATE}9"""
PACK = f"""## Continuity Ledger
- pack line {PUBLIC}7
- Dana emailed Alex about {PRIVATE}10"""
CONTACTS = [{"kind": "person", "name": "Dana Example"}, {"kind": "company", "name": "Acme"},
            {"kind": "person", "name": "Lee Sample"}]
ROW = {"entity": "dana example", "kind": "person", "state": "warm", "messages": 3, "last_date": "2026-11-22"}
GOOD_ROWS = [ROW, {"entity": "Acme", "kind": "company", "state": "cold outbound, replied", "messages": 1,
                   "last_date": "2026-09-05", "note": f"{PRIVATE}11"}]
LEE = dict(ROW, entity="Lee Sample")
BAD_ROWS = [dict(LEE, state=f"warm, {PRIVATE}12"), dict(LEE, entity=f"{PRIVATE}13"), dict(LEE, messages=f"3 {PRIVATE}14"),
            dict(LEE, last_date=f"2026-11-22 {PRIVATE}15"), dict(LEE, last_date="2027-03-01"), dict(LEE, kind="company"),
            dict(LEE, kind=["person"]), ROW, None, "text"]
LINES = ["- Person · Dana Example: warm; at least 3 messages; most recent 2026-11-22",
         "- Company · Acme: cold outbound, replied; at least 1 message; most recent 2026-09-05"]

ARGS = {
    "event": {"name": "Fixture Night", "date": "2027-01-14"},
    "verbatim_source": "Fixture Night, 14 Jan 2027. Speakers: Dana Example (Acme).",
    "focus": "", "triage_plan": "Person: Dana Example — REFRESH",
    "prior_pack": PACK,
    "contacts": CONTACTS,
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
const { args, reply, stale } = JSON.parse(fs.readFileSync(0, 'utf8'))
const calls = [], logs = []
const row = (tier, url) => ({ entity: 'Acme', claim: 'launched a product in October', tier, source: 's', url, date: '2026-10-01' })
let personCalls = 0
const agent = async (prompt, opts) => {
  calls.push({ label: opts.label, agentType: opts.agentType, prompt })
  if (opts.agentType === 'correspondence-reader') { if (stale) throw new Error('unknown agent type'); return reply }
  if (opts.agentType === 'event-research-synthesizer')
    return { scan_head: 'head', frame: 'f', primer: 'p', companies: 'c', people: 'pe', cross_event: 'x' }
  if (opts.agentType === 'person-researcher' && personCalls++ === 0) return { report: 'short', ledger: [], thin: true }
  return { report: 'x'.repeat(2000), ledger: [row('web-verified', 'https://example.com/a'), row('email-signal', '')], thin: false }
}
const parallel = fns => Promise.all(fns.map(f => f()))
const run = new Function('args', 'agent', 'parallel', 'phase', 'log', `return (async () => {\n${src}\n})()`)
run(args, agent, parallel, () => {}, m => logs.push(m))
  .then(out => process.stdout.write(JSON.stringify({ calls, logs, audit: out.audit, returns: out.specialist_returns, event: out.event,
    scan_head: out.scan_head, evidence: out.evidence_set })))
  .catch(e => process.stdout.write(JSON.stringify({ calls, logs, error: String(e && e.message || e) })))
"""

# (name, text, lines expected withheld, must contain after, must not contain after)
HELPER_CASES = [
    ("nested bullet under a mail line", f"- **Relationship state (Gmail):** warm\n  - {PRIVATE}a\n- sibling {PUBLIC}a", 2),
    ("bold continuation after a blank line", f"- Gmail thread on pricing\n\n  **{PRIVATE}b**\n- sibling {PUBLIC}b", 2),
    ("wrapped text under a mail line", f"- They emailed Alex about a renewal\n  and the {PRIVATE}c date\nNext para {PUBLIC}c", 2),
    ("a heading ends the dropped block", f"- correspondence: {PRIVATE}d\n  more {PRIVATE}e\n### Next card {PUBLIC}d\n- fact {PUBLIC}e", 2),
    ("a deeper mail line drops only its own subtree", f"- parent fact {PUBLIC}f\n  - via Gmail {PRIVATE}f\n    - {PRIVATE}g\n  - sibling {PUBLIC}g", 2),
    ("nothing mail-derived: unchanged", f"### Topic\n- Trend note {PUBLIC}h\n\n- Another {PUBLIC}i", 0),
    ("a mail heading drops its whole section", f"## Prior contact\n- x {PRIVATE}h\n### sub\ntext {PRIVATE}i\n## Next {PUBLIC}j\n- y {PUBLIC}k", 4),
    ("empty", "", 0),
]
HELPER_RUNNER = r"""
const fs = require('fs')
const src = fs.readFileSync(process.argv[1], 'utf8')
const m = src.match(/\/\/ <mail-withhold>\n([\s\S]*?)\/\/ <\/mail-withhold>/)
const fns = new Function(m[1] + '\nreturn { withholdMail }')()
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

    # ---- Part A: what the workflow dispatches and returns
    def scenario(reply, stale=False, args=ARGS) -> dict:
        code, out, err = node_run(node, RUNNER, json.dumps({"args": args, "reply": reply, "stale": stale}))
        if code != 0:
            raise SystemExit(f"FAIL: the workflow did not run under node (exit {code}): {err.strip()[:600]}")
        return json.loads(out)

    def marks(text: str) -> str:
        return ", ".join(sorted(set(re.findall(PRIVATE + r"\w+", text))))

    run = scenario({"gmail_ok": True, "complete": True, "lines": GOOD_ROWS + BAD_ROWS})
    if "error" in run:
        print(f"FAIL: the workflow threw: {run['error'][:600]}")
        return 1
    reader = [c for c in run["calls"] if c["agentType"] == "correspondence-reader"]
    others = [c for c in run["calls"] if c["agentType"] != "correspondence-reader"]
    spec = [c for c in others if c["agentType"] != "event-research-synthesizer"]
    synth = [c for c in others if c["agentType"] == "event-research-synthesizer"]
    labels = sorted(c["label"] for c in spec)
    check("the mail lookup runs once, before every other agent",
          len(reader) == 1 and run["calls"][0]["agentType"] == "correspondence-reader")
    check("four specialists plus one deeper retry, one synthesizer",
          labels == sorted(["company-researcher", "person-researcher", "person-researcher (deeper)",
                            "topic-landscape-analyst", "competitive-signal-scanner"]) and len(synth) == 1, str(labels))
    want_public = {"person-researcher": ["1", "2"], "person-researcher (deeper)": ["1", "2"],
                   "company-researcher": ["3"], "topic-landscape-analyst": ["4", "5"],
                   "competitive-signal-scanner": ["6"], "event-research-synthesizer": ["7"]}
    for c in others:
        check(f"{c['label']}: no private marker in its prompt", PRIVATE not in c["prompt"], marks(c["prompt"]))
        check(f"{c['label']}: no contact line in its prompt", not any(x in c["prompt"] for x in LINES))
        got = re.findall(PUBLIC + r"(\d+)", c["prompt"])
        check(f"{c['label']}: every public line survives", got == want_public[c["label"]], str(got))
    head, audit = run["scan_head"], run["audit"]
    check("Scan head carries both checked lines after the synthesizer's text",
          head.startswith("head\n\n## Prior contact\n") and all(x in head for x in LINES), head[:300])
    check("nothing else from the reply is in the output", PRIVATE not in json.dumps(run["audit"]) + head, marks(head))
    check("the result names its event, so a later session can find the saved run", run.get("event") == ARGS["event"],
          str(run.get("event")))
    check("the Evidence Set has no contact line", not any(x in run["evidence"] for x in LINES))
    check("rejected rows make the section say incomplete", "lookup was incomplete" in head and "Lee Sample" not in head)
    check("audit: lookup status", audit.get("contact_lookup") == {"status": "incomplete", "lines": 2, "rejected": 10},
          str(audit.get("contact_lookup")))
    check("audit: withheld counts per agent",
          audit.get("mail_lines_withheld") == {"company-researcher": 3, "person-researcher": 3,
                                               "competitive-signal-scanner": 4, "event-research-synthesizer": 1},
          str(audit.get("mail_lines_withheld")))
    check("email-signal ledger rows are dropped, web-verified rows kept",
          "tier: email-signal" not in run["returns"] and "tier: web-verified" in run["returns"]
          and sum("email-signal" in d for d in audit.get("dropped", [])) == 4, str(len(audit.get("dropped", []))))

    for name, reply in (("Gmail unavailable", {"gmail_ok": False, "complete": False, "lines": []}),
                        ("the reader died", None), ("an unusable reply", {"oops": 1})):
        r = scenario(reply)
        check(f"{name}: research still runs and the Scan head says UNKNOWN",
              "Prior contact is UNKNOWN" in r.get("scan_head", "") and len(r["calls"]) == 7, str(r.get("error")))
    r = scenario({"gmail_ok": True, "complete": True, "lines": GOOD_ROWS})
    check("a complete lookup carries no warning", "⚠️" not in r["scan_head"] and all(x in r["scan_head"] for x in LINES))
    r = scenario({"gmail_ok": True, "complete": True, "lines": []})
    check("a complete lookup that found nobody adds no section", r["scan_head"] == "head", r["scan_head"][:200])
    r = scenario({"gmail_ok": True, "complete": False, "lines": []})
    check("a cut-off lookup that found nobody is not silent", "incomplete" in r["scan_head"])
    r = scenario(None, stale=True)
    check("stale session: the run stops before any researcher is dispatched",
          "fresh session" in r.get("error", "") and len(r["calls"]) == 1, str(r.get("error")))
    r = scenario(None, args={k: v for k, v in ARGS.items() if k != "contacts"})
    check("missing contacts arg is refused, not read as none", "args.contacts" in r.get("error", "") and not r["calls"])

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
