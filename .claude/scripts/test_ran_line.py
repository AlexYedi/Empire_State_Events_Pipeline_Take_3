#!/usr/bin/env python3
"""test_ran_line.py: offline regression for ran_line.py (YED-681). Synthetic transcripts and run folders only.

Run: python3 .claude/scripts/test_ran_line.py
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ran_line  # noqa: E402

FAILED = []
SID = "s1"


def ck(label, got, want):
    if got == want:
        print("ok  ", label)
    else:
        FAILED.append(label)
        print("FAIL", label, "\n  got ", repr(got), "\n  want", repr(want))


def t(m):
    return f"2027-01-01T10:{m:02d}:00.000Z"


def human(m, text="go", **kw):
    return {"type": "user", "timestamp": t(m), "message": {"role": "user", "content": text}, **kw}


def note(m, tool_id):
    return human(m, f"<task-notification><tool-use-id>{tool_id}</tool-use-id><status>completed</status>",
                 origin={"kind": "task-notification"})


def use(m, name, tool_id="x", **inp):
    return {"type": "assistant", "timestamp": t(m),
            "message": {"content": [{"type": "tool_use", "id": tool_id, "name": name, "input": inp}]}}


def done(m, tool_id, **kw):
    return {"type": "user", "timestamp": t(m), "toolUseResult": {"status": "completed"},
            "message": {"content": [{"type": "tool_result", "tool_use_id": tool_id, "content": "r", **kw}]}}


def say(m):
    return {"type": "assistant", "timestamp": t(m), "message": {"content": [{"type": "text", "text": "hi"}]}}


def launch(m, tool_id="c1"):
    return use(m, "Bash", tool_id, command="python3 .claude/scripts/council.py start B.md --draft D", run_in_background=True)


class Box:
    """A temp folder holding one transcript, the council run folders and the drafts."""

    def __init__(self, d):
        self.d, self.n = d, 0

    def draft(self, folder, text="v1"):
        os.makedirs(os.path.join(self.d, folder), exist_ok=True)
        path = os.path.join(self.d, folder, "draft.md")
        with open(path, "w") as fh:
            fh.write(text)
        return path

    def run(self, start, end, draft=None, failed=(), status="done", pid=0, sid=SID, text="v1"):
        self.n += 1
        folder = os.path.join(self.d, f"council-{self.n}")
        os.makedirs(folder)
        turns = [{"speaker": s, "label": f"round {k}"} for k in range(3) for s in ("gemini", "claude", "codex")
                 if s not in failed]
        state = {"session_id": sid, "status": status, "pid": pid, "started_utc": t(start), "turns": turns,
                 "finished_utc": t(end) if end else None, "rounds_planned": 2, "failed": {s: {} for s in failed},
                 "draft": {"path": draft, "sha256": hashlib.sha256(text.encode()).hexdigest()} if draft else None}
        with open(os.path.join(folder, "state.json"), "w") as fh:
            json.dump(state, fh)

    def line(self, *rows, **kw):
        path = os.path.join(self.d, "t.jsonl")
        with open(path, "w") as fh:
            fh.writelines(json.dumps(r) + "\n" for r in rows)
        return ran_line.line(path, SID, alt_dir=self.d, **kw)


def case(fn):
    with tempfile.TemporaryDirectory() as d:
        fn(Box(d))


def quiet(b):
    ck("silent: no agent, council or command", b.line(human(1), use(2, "Bash", command="ls"), say(3)), "")
    ck("silent: reading about council.py is not a launch",
       b.line(human(1), use(2, "Bash", command="grep 'council.py start' x; cat council.py"), say(3)), "")
    ck("silent: recorder off on a quiet turn", b.line(human(1), say(3), recorder_off=True), "")
    ck("silent: last turn's agents are not repeated",
       b.line(human(1), use(2, "Agent", "a"), done(3, "a"), human(4), say(5)), "")


def agents(b):
    rows = [human(1), use(2, "Agent", "a", subagent_type="alex:reviewer"), use(2, "Agent", "b"), use(2, "Agent", "c"),
            done(3, "a"), done(3, "b"), done(3, "c", is_error=True), say(4)]
    ck("agents counted, failure named, no council said",
       b.line(*rows), "ran: reviewer 1 · general-purpose 2 (1 failed) · council none")
    ck("recorder switched off", b.line(*rows, recorder_off=True), "ran: unknown (recorder switched off)")
    ck("command with no council", b.line(human(1), use(2, "Skill", skill="audit"), say(3)), "ran: council none")
    ck("typed command with no council", b.line(human(1, "<command-name>/plan</command-name>"), say(3)),
       "ran: council none")
    ck("other commands stay silent", b.line(human(1, "<command-name>/freshen</command-name>"), say(3)), "")


def council_ok(b):
    rows = [human(1), use(2, "Skill", skill="audit"), launch(3), done(3, "c1"), say(4), note(20, "c1"), say(21)]
    path = b.draft("audit-1")
    b.run(3, 19, path)
    ck("3/3 after the draft, before you", b.line(*rows), "ran: council 3/3 (after the draft, before you)")
    ck("a question asked while it ran does not hide it", b.line(*rows[:5], human(10, "how long?"), say(11), *rows[5:]),
       "ran: council 3/3 (after the draft, before you)")
    ck("finished after the answer", b.line(*rows[:5]), "ran: council 3/3 (after the draft, finished after this answer)")
    ck("the next turn is silent", b.line(*rows, human(30, "thanks"), say(31)), "")
    b.draft("audit-1", "v2")
    ck("earlier version", b.line(*rows), "ran: council 3/3 (on an earlier version of the draft, before you)")
    os.remove(path)
    ck("draft gone: unknown, not a pass", b.line(*rows), "ran: council 3/3 (draft unknown)")


def council_bad(b):
    rows = [human(1), use(2, "Skill", skill="plan"), launch(3), done(3, "c1"), say(4), note(20, "c1"), say(21)]
    ck("launched, no run folder", b.line(*rows), "ran: council unknown (started, but no run was found)")
    ck("launched seconds ago, no run folder yet", b.line(*rows[:5]), "ran: council running")
    b.run(3, 19, b.draft("plan-1"), sid="another-session")
    ck("another session's run does not count", b.line(*rows), "ran: council unknown (started, but no run was found)")
    b.run(3, 19, b.draft("plan-1"), failed=["codex"])
    ck("one seat missing", b.line(*rows), "ran: council 2/3 (codex missing, after the draft, before you)")


def council_live(b):
    rows = [human(1), use(2, "Skill", skill="plan"), launch(3), done(3, "c1"), say(4)]
    b.run(3, None, b.draft("plan-1"), status="running", pid=os.getpid())
    ck("running", b.line(*rows), "ran: council running")


def council_dead(b):
    gone = subprocess.Popen(["true"])
    gone.wait()
    b.run(3, None, b.draft("plan-1"), status="running", pid=gone.pid)
    ck("killed while running: unknown", b.line(human(1), launch(3), say(4)),
       "ran: council unknown (it stopped before finishing)")
    ck("a dead run does not follow later turns", b.line(human(1), launch(3), say(4), human(30), say(31)), "")


def several(b):
    rows = [human(1), use(2, "Skill", skill="audit"), launch(3), use(4, "Skill", skill="plan"), say(5), note(20, "c1"),
            say(21)]
    b.run(3, 19, b.draft("audit-1"))
    ck("one reviewed draft does not cover the other command", b.line(*rows),
       "ran: audit: council 3/3 (after the draft, before you) · plan: council none")
    b.run(22, 29, b.draft("audit-1"))
    ck("a rerun on the same draft replaces the first", b.line(*rows, launch(22), say(30)),
       "ran: audit: council 3/3 (after the draft, before you) · plan: council none")


def reviewed_defects(b):
    """Found by the seats on the PR: each of these used to print a pass or a false failure."""
    rows = [human(1), use(2, "Skill", skill="/audit"), launch(3), note(20, "c1"), say(21)]
    b.run(3, 19, b.draft("plan-1"))
    ck("another command's council does not count", b.line(*rows),
       "ran: council none · council 3/3 (after the draft, before you)")
    b.run(3, 19, b.draft("audit-1"))
    ck("a failed rerun is not hidden by the earlier pass",
       b.line(*rows, launch(25, "c2"), note(26, "c2"), say(27)).split(" · ")[0],
       "ran: council unknown (started, but no run was found)")
    ck("a rerun still starting says so", b.line(*rows, launch(25, "c2"), say(27)).split(" · ")[0],
       "ran: council running")


def notices(b):
    shaped = {"type": "attachment", "timestamp": t(5), "attachment": {
        "prompt": "<task-notification><tool-use-id>c1</tool-use-id><status>failed</status></task-notification>"}}
    ck("completion notice as an attachment", b.line(human(1), launch(3), say(4), shaped, say(6)),
       "ran: council unknown (started, but no run was found)")
    reply = done(3, "a")
    reply["message"]["content"][0]["content"] = "Finding: the spend alert has no limit."
    ck("words in a finding do not make the agent failed", b.line(human(1), use(2, "Agent", "a"), reply, say(4)),
       "ran: general-purpose 1 · council none")


def hook(b):
    """Through the real hook, so the switch and the fallback are tested where they live."""
    repo = os.path.join(b.d, "repo")
    os.makedirs(os.path.join(repo, ".claude"))
    os.symlink(HERE, os.path.join(repo, ".claude", "scripts"))
    path = os.path.join(b.d, "h.jsonl")
    with open(path, "w") as fh:
        fh.writelines(json.dumps(r) + "\n" for r in [human(1), use(2, "Agent", "a"), done(3, "a"), say(4)])
    env = {"PATH": os.environ["PATH"], "HOME": b.d, "CLAUDE_PROJECT_DIR": repo}

    def fire(transcript=path):
        p = subprocess.run(["bash", os.path.join(HERE, "..", "hooks", "build-session-emit.sh")], env=env, text=True,
                           input=json.dumps({"session_id": SID, "transcript_path": transcript}), capture_output=True)
        return json.loads(p.stdout)["systemMessage"] if p.stdout.strip() else ""

    ck("hook prints the line", fire(), "ran: general-purpose 1 · council none")
    ck("hook: unreadable transcript", fire("/nope"), "ran: unknown (no transcript)")
    with open(os.path.join(repo, ".claude", "settings.local.json"), "w") as fh:
        json.dump({"hooks": {"disable": ["build-session-emit"]}}, fh)
    ck("hook: recorder switched off", fire(), "ran: unknown (recorder switched off)")
    os.remove(os.path.join(repo, ".claude", "scripts"))
    os.remove(os.path.join(repo, ".claude", "settings.local.json"))
    ck("hook: the line cannot be built", fire(), "ran: unknown (the line could not be built)")


if __name__ == "__main__":
    for fn in (quiet, agents, council_ok, council_bad, council_live, council_dead, several, reviewed_defects, notices, hook):
        case(fn)
    print(f"{len(FAILED)} failed" if FAILED else "all passed")
    sys.exit(1 if FAILED else 0)
