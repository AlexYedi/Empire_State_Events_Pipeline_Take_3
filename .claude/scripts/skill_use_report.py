#!/usr/bin/env python3
"""Which skills and agents did sessions actually use? (YED-357)

Reads Claude Code's own session transcripts (~/.claude/projects/*/*.jsonl), so no logging
hook is needed. Counts Skill calls, Agent dispatches and direct reads of a SKILL.md file.
Calls are dated one by one, so a resumed old session adds only its recent calls. Covers every
project on this machine and main sessions only: work done inside subagents, headless runs that
save no transcript, and the mini are not in it. Prints counts only, never prompt or tool text. Transcripts are pruned by Claude Code after
its retention period, so run this before that window closes if you want a longer record.

  skill_use_report.py [--days 30] [--project TEXT] [--root DIR] [--prefix alex:]
  skill_use_report.py --selftest
"""
import argparse
import collections
import glob
import json
import os
import re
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


def too_old(line, since):
    """True if the line carries a timestamp before `since` (ISO, UTC). No timestamp: keep it."""
    found = re.search(r'"timestamp":\s*"([0-9T:.\-]+)', line)
    return bool(found) and found.group(1) < since


def tally(lines, counts, since=""):
    """Add one session's calls made at or after `since`. Returns True if it called any skill."""
    used = False
    for line in lines:
        if '"tool_use"' not in line or too_old(line, since):
            continue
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


def report(root, days, prefix, project=""):
    cutoff = time.time() - days * 86400
    since = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(cutoff))
    counts, sessions, with_skill = new_counts(), 0, 0
    for path in glob.glob(os.path.join(root, "*", "*.jsonl")):
        if project not in os.path.basename(os.path.dirname(path)) or os.path.getmtime(path) < cutoff:
            continue
        sessions += 1
        with open(path, errors="ignore") as handle:
            with_skill += tally(handle, counts, since)
    skills = counts["skills"]
    ours = [s for s in skills if s.startswith(prefix)]
    print(f"main sessions under {root}{f' matching {project}' if project else ''} active in the last {days} days: {sessions} "
          f"({with_skill} called at least one skill in that time)")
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

    def dated(stamp):
        return json.dumps({"timestamp": stamp, **json.loads(row(use("Skill", skill="alex:x")))})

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
        tally([dated("2026-12-01T00:00:00.000Z")], new_counts(), "2026-12-15T00:00:00") is False,
        tally([dated("2026-12-20T00:00:00.000Z")], new_counts(), "2026-12-15T00:00:00") is True,
    ]
    failed = [i for i, ok in enumerate(checks) if not ok]
    print(f"selftest: {len(checks) - len(failed)}/{len(checks)} passed" + (f", failed {failed}" if failed else ""))
    return 1 if failed else 0


def main():
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--project", default="", help="only project folders whose name contains this")
    parser.add_argument("--root", default=os.path.expanduser("~/.claude/projects"))
    parser.add_argument("--prefix", default="alex:")
    args = parser.parse_args()
    report(args.root, args.days, args.prefix, args.project)


if __name__ == "__main__":
    main()
