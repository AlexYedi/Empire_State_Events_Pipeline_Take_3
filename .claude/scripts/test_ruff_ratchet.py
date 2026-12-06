#!/usr/bin/env python3
"""Ruff ratchet (YED-563 step 3): no NEW lint violations or over-complex functions; existing debt never fails.

Runs ruff (pinned) over every tracked .py with a small, high-signal rule set:
  E4 E7 E9 (import placement, statement and syntax errors), F (pyflakes: unused/undefined names), and
  C901 (McCabe complexity > 15).
It compares per-file, per-code counts with .github/ruff-baseline.json (taken from main on 2026-12-06). Any count
above its baseline fails; a file absent from the baseline has a baseline of 0. A count BELOW baseline passes and is
reported, so whoever paid the debt down can lower the baseline in the same PR (--regen; the file is T2).

Limit, on purpose: a function made more complex while staying the only C901 in its file is not caught (counts,
not per-function scores). New complex functions are.

Ruff source, in order: `ruff` on PATH if its version matches; `uvx ruff@<pin>`; `pipx run ruff==<pin>`. If none
works the test FAILS (it never skips silently).

Run: python3 .claude/scripts/test_ruff_ratchet.py [--regen]
"""
import collections
import json
import os
import shutil
import subprocess
import sys

PIN = "0.17.6"
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
BASELINE = os.path.join(ROOT, ".github", "ruff-baseline.json")
ARGS = ["check", "--no-cache", "--select", "E4,E7,E9,F,C901", "--config", "lint.mccabe.max-complexity=15",
        "--output-format", "json", "--exit-zero"]


def ruff_cmd() -> list[str] | None:
    if shutil.which("ruff"):
        v = subprocess.run(["ruff", "--version"], capture_output=True, text=True).stdout.split()
        if v[-1:] == [PIN]:
            return ["ruff"]
    for cand in (["uvx", f"ruff@{PIN}"], ["pipx", "run", f"ruff=={PIN}"]):
        if shutil.which(cand[0]):
            r = subprocess.run(cand + ["--version"], capture_output=True, text=True)
            if r.returncode == 0 and PIN in r.stdout:
                return cand
    return None


def counts(cmd: list[str]) -> dict[str, dict[str, int]]:
    files = [p for p in subprocess.run(["git", "-C", ROOT, "ls-files", "-z", "*.py"], capture_output=True,
                                       text=True, check=True).stdout.split("\0") if p]
    out: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for i in range(0, len(files), 200):        # keep argv short
        r = subprocess.run(cmd + ARGS + files[i:i + 200], capture_output=True, text=True, cwd=ROOT)
        for v in json.loads(r.stdout or "[]"):
            out[os.path.relpath(v["filename"], ROOT)][v["code"]] += 1
    return {f: dict(sorted(c.items())) for f, c in sorted(out.items())}


def compare(now: dict, base: dict) -> tuple[list[str], list[str]]:
    worse, better = [], []
    for f in sorted(set(now) | set(base)):
        for code in sorted(set(now.get(f, {})) | set(base.get(f, {}))):
            n, b = now.get(f, {}).get(code, 0), base.get(f, {}).get(code, 0)
            if n > b:
                worse.append(f"{f}: {code} {b} -> {n}")
            elif n < b:
                better.append(f"{f}: {code} {b} -> {n}")
    return worse, better


def selftest() -> bool:
    base = {"a.py": {"E702": 3, "C901": 1}, "gone.py": {"F401": 2}}
    now = {"a.py": {"E702": 3, "C901": 2}, "new.py": {"F841": 1}}
    worse, better = compare(now, base)
    ok = worse == ["a.py: C901 1 -> 2", "new.py: F841 0 -> 1"] and better == ["gone.py: F401 2 -> 0"]
    print(f"  {'✓' if ok else '✗'} ratchet: a new complex function and a new file's violation fail; paid-down debt passes")
    return ok


def main(argv: list[str]) -> int:
    if not selftest():
        return 1
    cmd = ruff_cmd()
    if not cmd:
        print(f"FAIL: ruff {PIN} not available (no matching ruff on PATH, no uvx, no pipx)")
        return 1
    now = counts(cmd)
    if "--regen" in argv:
        json.dump(now, open(BASELINE, "w"), indent=1, sort_keys=True)
        open(BASELINE, "a").write("\n")
        print(f"ruff-ratchet: baseline rewritten ({sum(sum(c.values()) for c in now.values())} violations)")
        return 0
    base = json.load(open(BASELINE))
    worse, better = compare(now, base)
    for w in worse:
        print(f"  ✗ new violation: {w}")
    for b in better[:20]:
        print(f"  ↓ paid down (lower the baseline with --regen): {b}")
    total = sum(sum(c.values()) for c in now.values())
    print(f"ruff-ratchet: {total} violations, {len(worse)} increase(s), {len(better)} decrease(s) (ruff {PIN})")
    return 1 if worse else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
