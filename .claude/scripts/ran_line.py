#!/usr/bin/env python3
"""ran_line: one line for Alex saying which agents and council seats really ran (YED-681).

Called by the Stop hook (`.claude/hooks/build-session-emit.sh`), which shows it as a `systemMessage`. Built from the
session transcript and the council run folder; the model never writes it and it never blocks a turn.

  ran: reviewer 1 · general-purpose 2 · council 3/3 (after the draft, before you)

Council states: none · running · 2/3 or 3/3 (with the missing seat named) · on an earlier version of the draft ·
unknown. "After the draft" means the draft file is still byte for byte what the seats were sent. "Before you" means
Claude went on working after the council finished; it cannot show that nothing was said earlier. Anything that cannot be read is `unknown`, never a pass. With the recorder switched off in
settings.local.json the line is `ran: unknown (recorder switched off)`. Silent on a turn with no agent, no council
and none of the three commands.

What counts as "this turn": everything since Alex's last message. A council started before that message and finished
after it still counts, and so does the work around it, because its result is what is being presented now.

  python3 .claude/scripts/ran_line.py [--recorder-off]   < the Stop hook's JSON
"""
from __future__ import annotations
import collections
import glob
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import council  # noqa: E402
import dispatch_record  # noqa: E402

COMMANDS = ("audit", "plan", "backlog-review")
TYPED = re.compile(r"<command-name>/?([\w-]+)</command-name>")
FAILED_STATUS = ("error", "failed", "killed", "timeout", "timed_out", "stalled")
LAUNCH = re.compile(r"(?:^|[;&|\n(])\s*(?:\S*python[\d.]*\s+)?\S*council\.py\s+start\b")


class Work:
    """What the transcript shows: Alex's messages, commands, council launches, workflows, and when Claude last acted."""

    def __init__(self, rows: list[dict]):
        self.humans, self.commands, self.launches, self.workflows = [], [], [], []
        self.ended_tasks, self.last_action = set(), ""
        for r in rows:
            if r.get("type") == "user":
                self._user(r)
            elif r.get("type") == "assistant":
                self._assistant(r)
            elif r.get("type") == "queue-operation":
                self._note(r.get("content"))
            elif r.get("type") == "attachment":    # the same notice, in other harness versions
                self._note((r.get("attachment") or {}).get("prompt"))

    def _note(self, text):
        m = isinstance(text, str) and dispatch_record.TASK_ID.search(text)
        if m:
            self.ended_tasks.add(m.group(1))

    def _user(self, r: dict):
        content = (r.get("message") or {}).get("content")
        text = dispatch_record.text_of(content)
        self._note(text)
        origin = (r.get("origin") or {}).get("kind") if isinstance(r.get("origin"), dict) else None
        if r.get("isMeta") or r.get("isCompactSummary") or not text.strip() or origin not in (None, "human"):
            return
        if origin is None and "<task-notification>" in text:
            return
        self.humans.append(r.get("timestamp") or "")
        m = TYPED.search(text)
        if m and m.group(1) in COMMANDS:
            self.commands.append((r.get("timestamp") or "", m.group(1)))

    def _assistant(self, r: dict):
        ts = r.get("timestamp") or ""
        self.last_action = max(self.last_action, ts)
        content = (r.get("message") or {}).get("content")
        for b in content if isinstance(content, list) else []:
            if not isinstance(b, dict) or b.get("type") != "tool_use":
                continue
            inp = b.get("input") or {}
            skill = str(inp.get("skill") or "").lstrip("/")
            if b.get("name") == "Skill" and skill in COMMANDS:
                self.commands.append((ts, skill))
            elif b.get("name") == "Bash" and LAUNCH.search(inp.get("command") or ""):
                self.launches.append((ts, b.get("id") if inp.get("run_in_background") else None))
            elif b.get("name") == "Workflow":
                self.workflows.append(ts)


def alive(pid) -> bool:
    try:
        os.kill(int(pid), 0)
    except PermissionError:
        return True
    except (OSError, TypeError, ValueError):
        return False
    return True


def council_runs(session_id: str, alt_dir: str) -> list[dict]:
    """This session's council runs, oldest first."""
    out = []
    for path in glob.glob(os.path.join(alt_dir, "council-*", "state.json")):
        try:
            with open(path, encoding="utf-8") as fh:
                st = json.load(fh)
        except (OSError, ValueError):
            continue                               # an unreadable run leaves its launch unmatched: `unknown`
        if st.get("session_id") == session_id and st.get("started_utc"):
            out.append(st)
    return sorted(out, key=lambda s: s["started_utc"])


def running(st: dict) -> bool:
    return st.get("status") == "running" and alive(st.get("pid"))


def scope_start(work: Work, runs: list[dict]) -> str:
    start = work.humans[-1] if work.humans else ""
    moved = True
    while moved:
        moved = False
        for st in runs:
            end = "9" if running(st) else (st.get("finished_utc") or "")
            if st["started_utc"] < start < end:
                start = max([h for h in work.humans if h <= st["started_utc"]], default="")
                moved = True
    return start


def council_state(st: dict, last_action: str) -> str:
    if running(st):
        return "council running"
    if st.get("status") != "done":
        return "council unknown (it stopped before finishing)"
    ok, missing = council.tally(st)
    head = f"council {len(ok)}/{len(council.SEATS)}"
    notes = [f"{', '.join(missing)} missing"] if missing else []
    draft = st.get("draft")
    if not draft:
        return head + f" ({', '.join(notes + ['draft unknown'])})"
    try:
        with open(draft["path"], "rb") as fh:
            same = hashlib.sha256(fh.read()).hexdigest() == draft["sha256"]
    except (OSError, KeyError):
        return head + f" ({', '.join(notes + ['draft unknown'])})"
    notes.append("after the draft" if same else "on an earlier version of the draft")
    notes.append("before you" if last_action > (st.get("finished_utc") or "9") else "finished after this answer")
    return head + f" ({', '.join(notes)})"


def launch_state(work: Work, start: str, runs: list[dict]) -> str | None:
    """A launch no run folder answers for: still starting, or it never ran."""
    last_run = runs[-1]["started_utc"] if runs else ""
    loose = [x for x in work.launches if x[0] >= start and x[0] > last_run]
    if not loose:
        return None
    task = loose[-1][1]
    if task and task not in work.ended_tasks:      # in the background, and no completion notice yet
        return "council running"
    return "council unknown (started, but no run was found)"


def command_of(st: dict) -> str | None:
    """The command whose work folder holds this run's draft (`audit-…`, `plan-…`, `backlog-review-…`), if any."""
    folder = os.path.basename(os.path.dirname((st.get("draft") or {}).get("path") or ""))
    return next((c for c in COMMANDS if folder.startswith(c + "-")), None)


def councils(work: Work, start: str, runs: list[dict]) -> list[str]:
    """One entry per command and per draft, so one reviewed draft cannot stand in for another."""
    runs = [s for s in runs if s["started_utc"] >= start or (s.get("finished_utc") or "") > start]
    loose = launch_state(work, start, runs)
    asked = {name: ts for ts, name in work.commands if ts >= start}     # the latest call of each command
    latest = {}
    for st in runs:                                # oldest first, so the newest run of a draft wins
        latest[(st.get("draft") or {}).get("path")] = st
    used = False
    left, out = sorted(latest.values(), key=lambda s: s["started_utc"]), []
    for name, ts in asked.items():
        mine = [s for s in left if s["started_utc"] >= ts and command_of(s) == name]
        if not mine and len(asked) == 1 and len(left) == 1 and left[0]["started_utc"] >= ts and not command_of(left[0]):
            mine = left[:]                         # one command, one council: the draft just sits elsewhere
        left = [s for s in left if s not in mine]
        if mine and not (loose and len(asked) == 1):
            text = council_state(mine[-1], work.last_action)
        else:                                      # a newer launch replaces an older result: it is the one that counts
            text, used = loose or "council none", True
        out.append(f"{name}: {text}" if len(asked) > 1 else text)
    out += [council_state(s, work.last_action) for s in left]
    if loose and not used:
        out.append(loose)
    return out or ["council none"]


def agents(dispatches: list[dict], start: str) -> list[str]:
    total, bad, live = collections.Counter(), collections.Counter(), collections.Counter()
    for d in dispatches:
        if (d.get("dispatched_at") or "") < start:
            continue
        name = d["agent"].split(":")[-1]
        total[name] += 1
        # not error_class: it is a guess from words in the reply, and a finding can contain those words
        bad[name] += bool(d.get("is_error") or d.get("status") in FAILED_STATUS)
        live[name] += d.get("status") in ("async_launched", "dispatched")
    out = []
    for name, n in total.items():
        notes = [f"{bad[name]} failed"] * bool(bad[name]) + [f"{live[name]} running"] * bool(live[name])
        out.append(f"{name} {n}" + (f" ({', '.join(notes)})" if notes else ""))
    return out


def line(transcript: str, session_id: str, *, alt_dir: str = council.so.ALT_DIR, recorder_off: bool = False) -> str:
    rows = dispatch_record.load(transcript) if transcript else []
    if not rows:
        return "ran: unknown (no transcript)"
    work, runs = Work(rows), council_runs(session_id, alt_dir)
    start = scope_start(work, runs)
    parts = agents(dispatch_record.build(transcript, session_id, models={}), start)
    flows = sum(1 for ts in work.workflows if ts >= start)
    parts += [f"workflow {flows}"] * bool(flows)
    reviewed = councils(work, start, runs)
    if not parts and reviewed == ["council none"] and not any(ts >= start for ts, _ in work.commands):
        return ""
    if recorder_off:
        return "ran: unknown (recorder switched off)"
    return "ran: " + " · ".join(parts + reviewed)


def main(argv: list[str]) -> int:
    hook = json.load(sys.stdin)
    text = line(hook.get("transcript_path") or "", hook.get("session_id") or "", recorder_off="--recorder-off" in argv)
    if text:
        print(json.dumps({"systemMessage": text}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
