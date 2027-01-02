#!/usr/bin/env python3
"""Keep the factory's path policies safe (YED-560 decision 4, YED-664 item 2).

Three checks over every tracked file:
  1. CODEOWNERS gives every path to Alex. The ruleset asks for no approval beyond the code owner's, so
     an unowned path is one that any account with write access could merge. The tiers in
     .github/factory-tiers.json only set how deeply the gate reviews a path, so they may differ.
     Exactly one owner: with two, GitHub accepts either one's approval.
  2. Every .claude/scripts file a Mac mini job runs (named in ops/mini-runner/) is T2. Those
     scripts run beside .env, so a change to one gets the full gate review.
  3. The guard, PII, writer, SQL, grading and policy paths in MUST_BE_T2 are T2, so an edit to the policy file can't
     quietly drop them to the lighter review.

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
MUST_BE_T2 = [
    ".claude/scripts/*pii*", ".claude/references/pii-*", ".claude/scripts/*gate*", ".claude/scripts/lint_*",
    ".claude/scripts/check_*", ".claude/scripts/spine_*", ".claude/scripts/*_write*.py", ".claude/scripts/notion_*",
    ".claude/scripts/inbox_boundary.py", ".claude/scripts/output_checks.py", ".claude/scripts/vault.py",
    ".claude/references/spine-boundary-allowlist.json", "supabase/**", "**/*.sql",
    # What grades an agent's work, and the policy docs agents follow.
    ".claude/scripts/test_*.py", ".claude/evals/**", ".claude/scripts/fixtures/**", ".claude/skills/*/fixtures/**",
    ".claude/references/*judge*.md", ".claude/commands/judge-build.md", ".claude/references/style/registry.yaml",
    ".claude/references/style/rank-rubric.md", ".claude/references/agent-routing.md",
    ".claude/references/factory-merge-tiers.md", ".claude/references/platform-constraints.md",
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


def unowned(paths, rules, owner):
    """Paths whose last matching CODEOWNERS line doesn't name the owner, and only the owner."""
    return [p for p in paths if owners_of(p, rules) != ["@" + owner]]


def below_t2(paths, policy):
    return [p for p in paths if matches(p, MUST_BE_T2) and gate_tier(p, policy) != 2]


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
    """The checks must catch a planted gap, or a pass means nothing."""
    paths = ["docs/a.md", "scripts/x.py", ".github/w.yml", "top.txt"]
    assert unowned(paths, codeowners_rules("* @me\n"), "me") == []
    # A later line with no owner takes the path away again; so does another owner.
    assert unowned(paths, codeowners_rules("* @me\n/scripts/\n"), "me") == ["scripts/x.py"]
    assert unowned(paths, codeowners_rules("* @me\n/docs/*.md @bot\n"), "me") == ["docs/a.md"]
    assert unowned(paths, codeowners_rules("* @me @bot\n"), "me") == paths
    assert unowned(paths, codeowners_rules(""), "me") == paths
    policy = {"tiers": {"t1": ["scripts/**"], "t2": ["scripts/guard_*.py"]}}
    assert [gate_tier(p, policy) for p in ("scripts/x.py", "scripts/guard_a.py", ".github/w.yml")] == [1, 2, 2]
    assert below_t2([".claude/scripts/pii_x.py", "a.txt"], {"tiers": {"t1": [".claude/**"]}}) == [".claude/scripts/pii_x.py"]


def main():
    selfcheck()
    policy = json.loads((ROOT / ".github" / "factory-tiers.json").read_text())
    rules = codeowners_rules((ROOT / ".github" / "CODEOWNERS").read_text())
    owner = policy["code_owners"][0]
    failed = False

    paths = tracked_files(ROOT)
    # The made-up paths catch a rule for files that don't exist yet.
    bad = unowned(paths + ["new.txt", "new/a/b.py"], rules, owner) + [
        f"(rule {n})" for n, (_, owners) in enumerate(rules, 1) if owners != ["@" + owner]]
    if bad:
        failed = True
        print(f"FAIL: {len(bad)} of {len(paths)} paths don't have @{owner} as their only owner in CODEOWNERS:")
        print("\n".join("  " + b for b in bad[:40]))
    else:
        print(f"pass: @{owner} owns all {len(paths)} tracked paths")

    low = below_t2(paths, policy)
    if low:
        failed = True
        print(f"FAIL: guard paths that are not T2: {', '.join(low)}")
    else:
        print("pass: every path in MUST_BE_T2 is T2")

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
