#!/usr/bin/env python3
"""Keep the factory's two path policies in step (YED-560, decision 4).

Two checks over every tracked file:
  1. CODEOWNERS and .github/factory-tiers.json agree: a path is owned by Alex exactly when the
     gate puts it in T2. Without this, a path can be T2 for the gate but unowned for GitHub, or the
     reverse, and nobody notices until a merge goes the wrong way.
  2. Every .claude/scripts file a Mac mini job runs (named in ops/mini-runner/) is T2. Those
     scripts run beside .env, so a change to one needs Alex's approval.

The glob translation is copied from alex-factory's factory/risk_tier.py (pinned a86f07d) so the
gate and this test read the same globs the same way. Run: python3 test_factory_tiers.py
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# From risk_tier.py: the gate's own T2 paths, which a policy file can't remove.
HARD_T2 = [
    "**/.github/**", "**/CODEOWNERS", "**/CLAUDE.md", "**/AGENTS.md", "**/.claude/hooks/**",
    "**/.claude/settings*.json", "**/.claude/agents/**", "**/.gitignore", "**/.gitleaksignore",
    "**/.gitattributes", "**/.env*", "**/.mcp.json", "**/.husky/**", "**/.githooks/**",
]
SCRIPT_REF = re.compile(r"\.claude/scripts/([A-Za-z0-9_]+\.py)")


def glob_re(pattern, flags=0):
    """Translate a path glob: `*` stops at /, `**` crosses it (same as risk_tier.py)."""
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif pattern.startswith("**", i):
            out += ".*"
            i += 2
        elif pattern[i] == "*":
            out += "[^/]*"
            i += 1
        elif pattern[i] == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(pattern[i])
            i += 1
    return re.compile(rf"\A{out}\Z", flags)


def matches(path, globs, flags=0):
    return any(glob_re(g, flags).match(path) for g in globs)


def gate_tier(path, policy):
    """The tier the gate gives a single path (mirrors risk_tier.path_tier)."""
    if matches(path, HARD_T2, re.IGNORECASE):
        return 2
    tiers = policy["tiers"]
    if matches(path, tiers.get("t2", [])):
        return 2
    if matches(path, tiers.get("t1", [])):
        return 1
    if matches(path, tiers.get("t0", [])):
        return 0
    return 2


def codeowners_rules(text):
    """[(regexes, owners)] in file order. GitHub's rule: the last matching line wins."""
    rules = []
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        pattern, *owners = line.split()
        if pattern.startswith("/"):
            pattern = pattern[1:]
        elif "/" not in pattern.rstrip("/"):
            pattern = "**/" + pattern  # a bare name matches at any depth
        if pattern.endswith("/"):
            pattern += "**"
        # As in .gitignore, a pattern that names a directory also covers what's inside it.
        regexes = [glob_re(pattern)]
        if not pattern.endswith("**"):
            regexes.append(glob_re(pattern + "/**"))
        rules.append((regexes, owners))
    return rules


def owners_of(path, rules):
    found = []
    for regexes, owners in rules:
        if any(r.match(path) for r in regexes):
            found = owners
    return found


def disagreements(paths, policy, rules, owner):
    """Paths where 'T2 for the gate' and 'owned by the code owner' differ."""
    out = []
    for p in paths:
        t2 = gate_tier(p, policy) == 2
        owned = ("@" + owner) in owners_of(p, rules)
        if t2 != owned:
            out.append(f"{p}: gate T{gate_tier(p, policy)}, CODEOWNERS {'owned' if owned else 'unowned'}")
    return out


def mini_scripts(root):
    names = set()
    folder = root / "ops" / "mini-runner"
    for f in sorted(folder.iterdir()) if folder.is_dir() else []:
        if f.is_file():
            names.update(SCRIPT_REF.findall(f.read_text(errors="replace")))
    return sorted(names)


def tracked_files(root):
    try:
        out = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True, check=True)
        return [p for p in out.stdout.decode().split("\0") if p]
    except (OSError, subprocess.CalledProcessError):
        return [str(p.relative_to(root)) for p in root.rglob("*") if p.is_file() and ".git" not in p.parts]


def selfcheck():
    """The checks above must catch a planted disagreement, or a pass means nothing."""
    policy = {"tiers": {"t0": ["docs/*.md"], "t1": ["scripts/**"], "t2": ["scripts/guard_*.py"]}}
    rules = codeowners_rules("* @me\n/docs/*.md\n/scripts/\n/scripts/guard_*.py @me\n")
    good = ["docs/a.md", "scripts/x.py", "scripts/guard_a.py", "other.txt", ".github/w.yml"]
    assert disagreements(good, policy, rules, "me") == [], disagreements(good, policy, rules, "me")
    bad_rules = codeowners_rules("* @me\n/docs/*.md\n/scripts/\n")  # guard file left unowned
    assert disagreements(["scripts/guard_a.py"], policy, bad_rules, "me"), "planted gap not caught"
    assert codeowners_rules("/supabase/ @me\n")[0][0][0].match("supabase/m/1.sql")
    assert owners_of("a/b/CLAUDE.md", codeowners_rules("**/CLAUDE.md @me\n")) == ["@me"]


def main():
    selfcheck()
    policy = json.loads((ROOT / ".github" / "factory-tiers.json").read_text())
    rules = codeowners_rules((ROOT / ".github" / "CODEOWNERS").read_text())
    owner = policy["code_owners"][0]
    failed = False

    paths = tracked_files(ROOT)
    bad = disagreements(paths, policy, rules, owner)
    if bad:
        failed = True
        print(f"FAIL: CODEOWNERS and factory-tiers.json disagree on {len(bad)} of {len(paths)} paths:")
        print("\n".join("  " + b for b in bad[:40]))
    else:
        print(f"pass: CODEOWNERS and factory-tiers.json agree on all {len(paths)} tracked paths")

    scripts = mini_scripts(ROOT)
    loose = [s for s in scripts if gate_tier(f".claude/scripts/{s}", policy) != 2]
    if not scripts:
        failed = True
        print("FAIL: found no .claude/scripts references in ops/mini-runner/ (expected several)")
    elif loose:
        failed = True
        print(f"FAIL: mini jobs run scripts that are not T2: {', '.join(loose)}")
    else:
        print(f"pass: all {len(scripts)} scripts the mini runs are T2 ({', '.join(scripts)})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
