#!/usr/bin/env python3
"""test_pii_corpus.py: runs the PII probe corpus in CI (YED-672). PRIVACY-LAYER TEST: changes need a human read.

check_pii_corpus.py runs fixtures/pii_probe_corpus.jsonl (invariant 1, ADR-9: no email or phone in the spine)
through spine_client.guard() and the Python model of the database backstop. It passed locally and ran in no
CI job. This file is named test_*.py so the existing loop in `tests_command` (.github/factory-tiers.json)
picks it up on every PR with no change to that command.

It checks three things:
  1. the corpus passes: every row's verdict matches, on this Python;
  2. the corpus is still the corpus: it has not shrunk, both verdicts are present, and rows were not
     skipped wholesale (a run that checks nothing also exits 0);
  3. the check can fail: a row with a flipped label, and a guard that refuses nothing, are both reported.

Prints counts only, never a probe's text. Stdlib only, offline, reads no private file.

Usage: python3 .claude/scripts/test_pii_corpus.py
"""
import contextlib
import importlib.util
import io
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CHECK = os.path.join(HERE, "check_pii_corpus.py")

# Floors: the counts on main when this test landed. Lower one only in the PR that removes those rows.
MIN_HAND_WRITTEN = 184
MIN_HAND_REFUSE = 109
MIN_HAND_ALLOW = 75
MIN_GENERATED = 8412

ok = n = 0


def ck(name, cond, detail=""):
    global ok, n
    n += 1
    ok += bool(cond)
    print(("  ✓ " if cond else "  ✗ ") + name + (f" — {detail}" if (detail and not cond) else ""))


def quiet(fn, *args):
    """Run fn with its report swallowed: a mismatch line names a clause, and this test prints counts only."""
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*args)


# --- 1. The corpus passes, run the way a person runs it ---------------------------------
run = subprocess.run([sys.executable, CHECK], capture_output=True, text=True)
# On failure, report numbers only: the checker's own output names rows, and CI publishes this log.
ck("the corpus check exits 0", run.returncode == 0,
   f"exit {run.returncode}, {run.stdout.count('MISMATCH')} mismatch line(s), {len(run.stderr.splitlines())} stderr line(s); "
   "run check_pii_corpus.py locally to see them")
ratios = [(int(a), int(b)) for a, b in re.findall(r"(\d+)/(\d+) match", run.stdout)]
ck("it reports both layers (guard and backstop model), every row matching",
   len(ratios) == 2 and all(a == b and b > 0 for a, b in ratios), str(ratios))

# --- 2. The corpus is still the corpus ---------------------------------------------------
spec = importlib.util.spec_from_file_location("check_pii_corpus", CHECK)
cpc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cpc)
rows = cpc.load()
hand = [r for r in rows if not r["clause"].startswith(cpc.GEN_PREFIX)]
gen = [r for r in rows if r["clause"].startswith(cpc.GEN_PREFIX)]
skipped = [r for r in gen if cpc._cp(r["clause"]) not in cpc.pn.IGNORABLE]
refuse = sum(r["expect_py"] == "refuse" for r in hand)
allow = sum(r["expect_py"] == "allow" for r in hand)
ck(f"hand-written rows: {len(hand)} (floor {MIN_HAND_WRITTEN})", len(hand) >= MIN_HAND_WRITTEN)
ck(f"hand-written rows the guard must refuse: {refuse} (floor {MIN_HAND_REFUSE})", refuse >= MIN_HAND_REFUSE)
ck(f"hand-written rows the guard must allow: {allow} (floor {MIN_HAND_ALLOW})", allow >= MIN_HAND_ALLOW)
ck(f"generated rows: {len(gen)} (floor {MIN_GENERATED})", len(gen) >= MIN_GENERATED)
ck(f"generated rows skipped on this Python (Unicode {__import__('unicodedata').unidata_version}): "
   f"{len(skipped)}, under 1 in 10", len(skipped) * 10 < max(len(gen), 1))
live = [r for r in rows if r not in skipped] if skipped else rows
in_contract = sum(r["expect_db"] != "out_of_contract" for r in live)
ck("the guard layer checked every row that was not skipped",
   len(ratios) == 2 and ratios[0][1] == len(live), f"{ratios[:1]} vs {len(live)}")
ck(f"the backstop model checked every in-contract row that was not skipped ({in_contract})",
   len(ratios) == 2 and ratios[1][1] == in_contract, f"{ratios[1:]} vs {in_contract}")
ck("every generated row is labelled refuse for both layers",
   all(r["expect_py"] == "refuse" and r["expect_db"] == "refuse" for r in gen))

# --- 3. The check can fail ---------------------------------------------------------------
ck("unchanged rows pass when checked in process", quiet(cpc.check, rows) == 0)
real_model = cpc.l3_model
cpc.l3_model = lambda text: "allow"                  # a backstop model that refuses nothing
ck("a backstop model that refuses nothing is reported", quiet(cpc.check, rows) == 1)
cpc.l3_model = real_model
for want in ("refuse", "allow"):
    i = next(i for i, r in enumerate(rows) if r["expect_py"] == want and r["expect_db"] == want)
    flipped = [dict(r) for r in rows]
    flipped[i]["expect_py"] = "allow" if want == "refuse" else "refuse"
    ck(f"a '{want}' row labelled the other way for the guard is reported", quiet(cpc.check, flipped) == 1)
    flipped = [dict(r) for r in rows]
    flipped[i]["expect_db"] = "allow" if want == "refuse" else "refuse"
    ck(f"a '{want}' row labelled the other way for the backstop is reported", quiet(cpc.check, flipped) == 1)

real_guard = cpc.sc.guard
try:
    cpc.sc.guard = lambda table, row: None           # a guard that refuses nothing
    ck("a guard that refuses nothing is reported", quiet(cpc.check, rows) == 1)

    def refuse_all(table, row):
        raise cpc.sc.PIIViolation("refuses everything")
    cpc.sc.guard = refuse_all                        # a guard that refuses everything
    ck("a guard that refuses everything is reported", quiet(cpc.check, rows) == 1)
finally:
    cpc.sc.guard = real_guard
ck("the real guard is back and the rows pass again", quiet(cpc.check, rows) == 0)

print(f"\n{ok}/{n} passed" if ok == n else f"\nFAILED: {ok}/{n} passed")
sys.exit(0 if ok == n else 1)
