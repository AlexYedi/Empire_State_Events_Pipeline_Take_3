#!/usr/bin/env python3
"""test_variant_signal_gate.py — offline regression for variant_signal_gate.py (E-09 Eric P1, YED-220).

Pins the abstain-empty contract: a variant run with ZERO cited signal sources produces the
empty-field abstain — never prose, never a hedge — and every shipped variant traces to the
Evidence-Set source it cites. The citation anchor is the source URL from the research
brief's Evidence Set (re-pointed from row ids per Alex's PR #243 review: briefs are pages
with sections, not rows with ids); the gate verifies cited-URL membership in the Evidence
Set, so an invented citation fails exactly like a missing one. Dates, counts, and enums
are computed in code. Fixtures are fictional people and companies; no private inputs are
touched.

Usage: python3 .claude/scripts/test_variant_signal_gate.py [path/to/variant_signal_gate.py]
"""
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location(
    "vsg", sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "variant_signal_gate.py"))
vsg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vsg)

ok = n = 0


def ck(name, cond, detail=""):
    global ok, n
    n += 1
    ok += bool(cond)
    print(("  ✓ " if cond else "  ✗ ") + name + (f" — {detail}" if (detail and not cond) else ""))


# Fictional structured source: the research brief's Evidence Set — URL-carrying rows
# organized by person/topic block (event-research Step 3 / ADR-5). No real URLs.
EVIDENCE = [
    {"url": "https://example.com/dana-agent-keynote",
     "source": "SignalFest keynote abstract",
     "block": "Dana Okafor — person block",
     "fact": "Keynote on evaluation-driven agent rollouts", "date": "2026-11-12"},
    {"url": "https://example.com/dana-pilots-post",
     "source": "LinkedIn post",
     "block": "Dana Okafor — person block",
     "fact": "Posted that 70% of agent pilots die before production", "date": "2026-10-20"},
]

# --- The headline fixture: a variant run with ZERO cited signal sources -----------------
zero_run = vsg.run_variants(
    [{"field": "variant_a", "text": "", "source_url": None},
     {"field": "variant_b", "text": "", "source_url": None}],
    EVIDENCE)
ck("zero-signal run: both fields abstain",
   all(r["verdict"] == "abstain" for r in zero_run),
   str(zero_run))
ck("zero-signal run: fields are the EMPTY string, not prose",
   all(r["verdict"] == "abstain" and r["source_url"] is None for r in zero_run))

# The same run with prose in a field — the exact failure the rule bans.
prose_run = vsg.gate_variant("Loved your thoughts on agent rollouts!", None, EVIDENCE)
ck("zero-signal run with prose → fail (nothing ships)",
   prose_run["verdict"] == "fail", str(prose_run))

# --- Abstain is the empty string, never a hedge ----------------------------------------
hedge_cases = ["N/A", "n/a.", "Unknown", "TBD", "to be determined", "Not applicable.",
               "no signal", "-", "—", "pending", "?"]
for h in hedge_cases:
    res = vsg.gate_variant(h, None, EVIDENCE)
    ck(f"hedge {h!r} is rejected as an abstain", res["verdict"] == "fail", str(res))
ck("the abstain constant is never a hedge",
   not vsg.is_hedge(vsg.EMPTY) and vsg.EMPTY == "")
ck("whitespace-only field with no citation abstains (empty in substance)",
   vsg.gate_variant("   ", None, EVIDENCE)["verdict"] == "abstain")

# --- Every shipped variant traces to a cited Evidence-Set URL ----------------------------
ship_a = vsg.gate_variant("Your SignalFest keynote on evaluation-driven agent rollouts — "
                          "does the evaluation bar survive production?",
                          "https://example.com/dana-agent-keynote", EVIDENCE)
ck("cited Evidence-Set URL + prose built from it → ship",
   ship_a["verdict"] == "ship", str(ship_a))
ck("URL NOT in the Evidence Set + prose → fail (invented citation)",
   vsg.gate_variant("prose", "https://example.com/not-in-brief", EVIDENCE)["verdict"] == "fail")
ck("cited URL + empty field → fail (citation without output)",
   vsg.gate_variant("", "https://example.com/dana-agent-keynote", EVIDENCE)["verdict"] == "fail")
ck("cited URL + hedge → fail (nothing ships even with a citation)",
   vsg.gate_variant("TBD", "https://example.com/dana-agent-keynote", EVIDENCE)["verdict"] == "fail")
ck("None URL is never treated as a citation",
   vsg.gate_variant("prose", None, EVIDENCE)["verdict"] == "fail")

# --- Fact-trace: numbers in prose must come from the cited source ------------------------
ck("sourced number (70, from the cited source) passes the fact-trace",
   vsg.unverified_numbers("You posted that 70% of agent pilots die before production",
                          EVIDENCE[1]) == [])
ck("unsourced number (99) is flagged by the fact-trace",
   vsg.unverified_numbers("70% of pilots die — you said 99%", EVIDENCE[1]) == ["99"])
ck("URL digits never back prose numbers (the anchor is not a fact)",
   vsg.unverified_numbers("See unit 4042", {"url": "https://example.com/row-4042",
                                            "fact": "no digits in this fact"}) == ["4042"])

# --- Dates, counts, enums are computed in code ------------------------------------------
ck("date rendered from the source's machine value",
   vsg.fmt_date(EVIDENCE[0]["date"]) == "November 12, 2026")
ck("absent date → empty-string abstain", vsg.fmt_date(None) == "")
ck("count computed from the machine integer",
   vsg.fmt_count(1, "keynote") == "1 keynote")
ck("absent count → empty-string abstain", vsg.fmt_count(None, "keynote") == "")
ck("enum validated against its allowed set",
   vsg.fmt_enum("plg", {"plg", "sales_led", "partner"}, "gtm_motion") == "plg")
ck("absent enum → empty-string abstain",
   vsg.fmt_enum(None, {"plg", "sales_led", "partner"}, "gtm_motion") == "")
try:
    vsg.fmt_enum("waterfall", {"plg", "sales_led", "partner"}, "gtm_motion")
    ck("out-of-set enum raises", False)
except ValueError:
    ck("out-of-set enum raises", True)
try:
    vsg.fmt_count("three", "keynote")
    ck("prose count raises (counts arrive as machine values)", False)
except ValueError:
    ck("prose count raises (counts arrive as machine values)", True)
try:
    vsg.fmt_date("November 12, 2026")
    ck("prose date raises (dates arrive as machine values)", False)
except ValueError:
    ck("prose date raises (dates arrive as machine values)", True)
try:
    vsg.evidence_urls([{"no_url_here": True}])
    ck("an Evidence-Set row without a URL raises", False)
except ValueError:
    ck("an Evidence-Set row without a URL raises", True)

# --- The check CLI: the gate run on a notes file against an Evidence Set file (YED-671) ---
import json          # noqa: E402
import subprocess    # noqa: E402
import tempfile      # noqa: E402

GATE = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "variant_signal_gate.py")
KEY, POST = "https://example.com/dana-agent-keynote", "https://example.com/dana-pilots-post_"
SCAN, MAIL, PRIOR = "https://example.com/event-page", "https://example.com/dana-pilot-offer", "https://example.com/old-brief"
# The shape /event-deep-research Step 4.2a saves: Scan-head links and prose sit outside the ledgers.
EVIDENCE_MD = f"""## Evidence Set (for the Deep Read render)

Event page: {SCAN}

### → People

#### Dana Okafor (NEW)
- Spoke at SignalFest; see [the abstract]({KEY}/draft)—keynote.

##### Evidence Ledger — Dana Okafor
- claim: Dana Okafor gave the SignalFest keynote on evaluation-driven agent rollouts | tier: web-verified | source: SignalFest | url: {KEY} | date: 2026-11-12
- claim: Dana Okafor posted that most agent pilots die before production | tier: web-verified | source: LinkedIn | url: {POST} | date: 2026-10-20
- claim: Dana Okafor offered a pilot of the eval suite to early teams | tier: email-signal | source: newsletter | url: {MAIL} | date: 2026-10-02
- claim: Dana Okafor led evaluation at Northwind before founding Acme | tier: notion-prior | source: prior brief | url: {PRIOR} | date: 2026-06-01
"""
NOTE_A = "Your SignalFest keynote on evaluation-driven agent rollouts: does the bar survive production?"


def run_check(notes, evidence=EVIDENCE_MD, extra=()):
    with tempfile.TemporaryDirectory() as td:
        nf, ef = os.path.join(td, "notes.json"), os.path.join(td, "event.evidence.md")
        with open(nf, "w", encoding="utf-8") as f:
            f.write(notes if isinstance(notes, str) else json.dumps(notes))
        with open(ef, "w", encoding="utf-8") as f:
            f.write(evidence)
        r = subprocess.run([sys.executable, GATE, "check", "--notes", nf, "--evidence", ef, *extra],
                           capture_output=True, text=True)
    return r.returncode, (json.loads(r.stdout) if r.stdout.strip().startswith("{") else None)


def note(text, url, field="Dana Okafor / A"):
    return {"field": field, "text": text, "source_url": url}


code, out = run_check([note(NOTE_A, KEY), note("", None, "Dana Okafor / B")])
ck("check: one cited note and one empty abstain exit 0",
   code == 0 and out["summary"] == {"notes": 2, "ship": 1, "abstain": 1, "fail": 0, "citable_urls": 2}, str(out))
ck("check: the character count and the ledger are reported per note",
   out["results"][0]["chars"] == len(NOTE_A) and out["results"][0]["ledgers"] == ["Dana Okafor"])
for label, url in (("in no ledger row", "https://example.com/not-in-brief"),
                   ("that is only a Scan-head link", SCAN),
                   ("that is only a link in prose", KEY + "/draft"),
                   ("from an email-signal row", MAIL),
                   ("from a notion-prior row", PRIOR),
                   ("that differs by a trailing underscore", POST.rstrip("_")),
                   ("that differs by a trailing slash", KEY + "/")):
    code, out = run_check([note(NOTE_A, url)])
    ck(f"check: a citation {label} exits 4", code == 4 and out["summary"]["fail"] == 1, str(out))
code, out = run_check([note(NOTE_A, POST)])
ck("check: a URL ending in an underscore matches itself exactly", code == 0, str(out))
code, out = run_check([note(NOTE_A, None)])
ck("check: prose with no citation exits 4", code == 4, str(out))
code, out = run_check([note("N/A", None)])
ck("check: a hedge in place of an empty field exits 4", code == 4, str(out))
code, out = run_check([note("a" * 200, KEY)])
ck("check: exactly 200 characters exits 0", code == 0, str(out))
code, out = run_check([note("a" * 201, KEY)])
ck("check: 201 characters exits 4 and names the overrun",
   code == 4 and "1 over the 200-character cap" in out["results"][0]["reason"], str(out))
code, out = run_check([note("a" * 199 + "\U0001F680", KEY)])
ck("check: 199 letters plus an emoji counts as 201 and exits 4", code == 4 and out["results"][0]["chars"] == 201, str(out))
ck("check: the cap cannot be raised from the command line (PLAT-05)",
   run_check([note("a" * 201, KEY)], extra=("--cap", "300"))[0] == 2)
code, out = run_check([note("a" * 201, "https://example.com/not-in-brief")])
ck("check: an over-length note with an invented citation reports both reasons",
   code == 4 and "cap" in out["results"][0]["reason"] and "Evidence-Set" in out["results"][0]["reason"], str(out))
code, out = run_check([note(NOTE_A, KEY), note("a" * 250, KEY, "Dana Okafor / B")])
ck("check: one bad note fails the run even when another ships",
   code == 4 and out["summary"]["ship"] == 1 and out["summary"]["fail"] == 1, str(out))
# The flag is spelled in two parts: CI passes the selftest flag to every script that contains it as a literal
# string, and this file takes a gate path as its first argument instead.
ck("check: the selftest flag cannot stand in for the notes (exit 2, not the fixtures' 0)",
   run_check([note("a" * 250, None)], extra=("--self" + "test",))[0] == 2)
ck("check: an evidence file with no ledger rows exits 2 (wrong file, nothing checked)",
   run_check([note(NOTE_A, KEY)], evidence=f"# Brief\n\nSee {KEY} and {POST}.\n")[0] == 2)
MAIL_ONLY = ("##### Evidence Ledger — Dana Okafor\n- claim: Dana Okafor offered a pilot of the eval suite | "
             f"tier: email-signal | source: newsletter | url: {MAIL} | date: 2026-10-02\n")
code, out = run_check([note("", None)], evidence=MAIL_ONLY)
ck("check: an Evidence Set with only email-signal rows lets an all-abstain run pass",
   code == 0 and out["summary"]["citable_urls"] == 0, str(out))
code, out = run_check([note(NOTE_A, MAIL)], evidence=MAIL_ONLY)
ck("check: ...and fails a note that cites the email-signal URL (exit 4, not 2)", code == 4, str(out))
code, out = run_check([note(NOTE_A, KEY)])
ck("check: a row with no fetched quote ships with source_quoted false", out["results"][0]["source_quoted"] is False, str(out))
code, out = run_check([note(NOTE_A, KEY)], evidence=EVIDENCE_MD.replace(
    "url: " + KEY + " | date: 2026-11-12",
    "url: " + KEY + " | date: 2026-11-12 | quote: evaluation-driven agent rollouts | fetched: 2026-11-13T10:00:00Z"))
ck("check: a row with a fetched quote ships with source_quoted true",
   code == 0 and out["results"][0]["source_quoted"] is True, str(out))
ck("check: two notes for the same variant field exit 2",
   run_check([note(NOTE_A, KEY), note("another text", POST)])[0] == 2)
ck("check: a duplicate JSON key cannot hide an unchecked text (exit 2)",
   run_check('[{"field": "x", "text": "' + "a" * 250 + '", "text": "", "source_url": null}]')[0] == 2)
ck("check: malformed JSON exits 2", run_check("{not json")[0] == 2)
ck("check: an empty list exits 2 (nothing was checked)", run_check([])[0] == 2)
for label, bad in (("without source_url", {"field": "x", "text": "hi"}),
                   ("without field", {"text": "", "source_url": None}),
                   ("with an empty field", {"field": " ", "text": "", "source_url": None}),
                   ("with a null text", {"field": "x", "text": None, "source_url": None}),
                   ("with a non-string text", {"field": "x", "text": 5, "source_url": None}),
                   ("with an empty-string source_url", {"field": "x", "text": "", "source_url": ""}),
                   ("with an unknown key", {"field": "x", "text": "", "source_url": None, "note": "hi"})):
    ck(f"check: a note {label} exits 2", run_check([bad])[0] == 2)
r = subprocess.run([sys.executable, GATE, "check", "--notes", "/nonexistent.json", "--evidence", "/nonexistent.md"],
                   capture_output=True, text=True)
ck("check: a missing file exits 2", r.returncode == 2)

# --- Privacy: fixture content is fictional, no private-input references -----------------
fixture_blob = repr(EVIDENCE) + repr(zero_run)
for forbidden in ("me-model", "target-companies", "@", "github.com/AlexYedi"):
    ck(f"fixture contains no {forbidden!r} reference", forbidden not in fixture_blob)

print(f"\n{n}/{ok} passed" if ok == n else f"\nFAILED: {ok}/{n} passed")
sys.exit(0 if ok == n else 1)
