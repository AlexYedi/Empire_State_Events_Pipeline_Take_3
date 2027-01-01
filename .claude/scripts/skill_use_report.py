#!/usr/bin/env python3
"""Which skills and agents did sessions actually use? (YED-357)

Reads Claude Code's own session transcripts (~/.claude/projects/*/*.jsonl), so no logging
hook is needed. Counts Skill calls, Agent dispatches and direct reads of a SKILL.md file.
Prints counts only, never prompt or tool text. Transcripts are pruned by Claude Code after
its retention period, so run this before that window closes if you want a longer record.

  skill_use_report.py [--days 30] [--root DIR] [--prefix alex:]
  skill_use_report.py --selftest
"""
import argparse
import collections
import glob
import json
import os
import sys
import time


def tool_uses(line):
    """Yield (name, input) for each tool call on one transcript line."""
    if '"tool_use"' not in line:
        return
    try:
        content = (json.loads(line).get("message") or {}).get("content")
    except ValueError:
        return
    for block in content if isinstance(content, list) else []:
        if isinstance(block, dict) and block.get("type") == "tool_use":
            yield block.get("name"), block.get("input") or {}


def tally(lines, counts):
    """Add one session's calls to counts. Returns True if it called any skill."""
    used = False
    for line in lines:
        for name, args in tool_uses(line):
            if name == "Skill":
                counts["skills"][args.get("skill", "?")] += 1
                used = True
            elif name in ("Agent", "Task"):
                counts["agents"][args.get("subagent_type") or "default"] += 1
            elif name == "Read" and str(args.get("file_path", "")).endswith("/SKILL.md"):
                counts["reads"][args["file_path"].split("/")[-2]] += 1
    return used


def new_counts():
    return {k: collections.Counter() for k in ("skills", "agents", "reads")}


def report(root, days, prefix):
    cutoff = time.time() - days * 86400
    counts, sessions, with_skill = new_counts(), 0, 0
    for path in glob.glob(os.path.join(root, "*", "*.jsonl")):
        if os.path.getmtime(path) < cutoff:
            continue
        sessions += 1
        with open(path, errors="ignore") as handle:
            with_skill += tally(handle, counts)
    skills = counts["skills"]
    ours = [s for s in skills if s.startswith(prefix)]
    print(f"sessions in the last {days} days: {sessions} ({with_skill} called at least one skill)")
    print(f"skill calls: {sum(skills.values())} across {len(skills)} skills; "
          f"{len(ours)} distinct `{prefix}` skills")
    for title, key in (("skills", "skills"), ("agents", "agents"), ("SKILL.md read directly", "reads")):
        print(f"\n{title}:")
        for name, n in counts[key].most_common(40):
            print(f"  {n:>4}  {name}")


def selftest():
    def row(*blocks):
        return json.dumps({"message": {"content": list(blocks)}})

    def use(name, **args):
        return {"type": "tool_use", "name": name, "input": args}

    counts = new_counts()
    used = tally([
        row(use("Skill", skill="alex:cto-architect"), {"type": "text", "text": "tool_use"}),
        row(use("Agent", subagent_type="alex:reviewer"), use("Agent")),
        row(use("Read", file_path="/x/skills/event-research/SKILL.md")),
        row(use("Read", file_path="/x/notes.md")),
        '{"tool_use" broken json',
        json.dumps({"message": {"content": "a string mentioning \"tool_use\""}}),
    ], counts)
    checks = [
        used is True,
        counts["skills"] == {"alex:cto-architect": 1},
        counts["agents"] == {"alex:reviewer": 1, "default": 1},
        counts["reads"] == {"event-research": 1},
        tally([row(use("Agent"))], new_counts()) is False,
    ]
    failed = [i for i, ok in enumerate(checks) if not ok]
    print(f"selftest: {len(checks) - len(failed)}/{len(checks)} passed" + (f", failed {failed}" if failed else ""))
    return 1 if failed else 0


def main():
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--root", default=os.path.expanduser("~/.claude/projects"))
    parser.add_argument("--prefix", default="alex:")
    args = parser.parse_args()
    report(args.root, args.days, args.prefix)


if __name__ == "__main__":
    main()
