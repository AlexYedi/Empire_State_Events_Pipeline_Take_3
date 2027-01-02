#!/usr/bin/env python3
"""Runs the real run-job.sh in a throwaway home folder and checks the result it gives alert.py (YED-680).

Some runs exit 0 without doing their work. If run-job.sh reported those as successes, they would close the issue of an
earlier, real failure. The jobs' own scripts are stubs here; nothing touches the network, Linear or the real runner.
Needs zsh (the mini and Alex's laptop have it); without zsh it says so and passes. Run: test_run_job.py --selftest
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
# Stands in for .venv/bin/python: writes down alert.py's arguments; any other script exits with the code the case sets.
PY_STUB = '''#!/bin/sh
case "$1" in
  */alert.py) echo "$2 $3 $4" >> "$HOME/alerts" ;;
  */gate_watch.py) exit ${GATE_RC:-0} ;;
  */missed_runs.py) exit ${MISSED_RC:-0} ;;
  */inbox_refresh.py) [ "$2" = due ] && { printf "$DUE"; exit ${DUE_RC:-0}; }
    [ "$2" = box ] && [ -n "$PAYLOAD" ] && echo '{}' > "$4/payload.json"; [ "$2" = finish ] && [ -n "$CLAUDE_HANGS" ] && echo "job finish" >> "$HOME/alerts"
    exit ${INBOX_RC:-0} ;;
  */notion_readback.py) echo "job readback" >> "$HOME/alerts"; exit 1 ;;
  */email_channel.py) [ "$2" = fetch ] && { mkdir -p run; echo '{"mode":"catchup"}' > run/run.json; echo run; exit ${FETCH_RC:-0}; }
    [ "$2" = plan ] && { echo '{}' > run/prompt-0.json; echo run/prompt-0.json; exit ${PLAN_RC:-0}; }
    [ "$2" = revisit ] && exit ${REVISIT_RC:-0}; [ "$2" = route ] && exit ${ROUTE_RC:-0}
    [ "$2" = lane-run ] && exit ${LANE_RC:-0}; exit 0 ;;
  -c) echo ${MODE:-catchup} ;;
  */parity_check.py) echo "$PARITY_SAYS"; exit ${PARITY_RC:-0} ;;
esac
exit 0
'''


def write(path, text, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(mode)


def git_repo(path, branch):
    subprocess.run(["git", "init", "-q", "-b", branch, str(path)], check=True)
    subprocess.run(["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q",
                    "--allow-empty", "-m", "x"], check=True)


def run(job, env=None, lock=False, dispatch_rc=0, dispatch_says="", times=1):
    """Run a job in a new fake home; return (exit code of the last run, alert.py's job calls)."""
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        repo = home / "Developer/Empire_State_Events_Pipeline_Take_3"
        factory = home / "Developer/alex-factory"
        git_repo(repo, "main")
        git_repo(factory, "core-v0")
        for name in ("run-job.sh", "inbox-refresh.sh", "email-channel.sh", "run_limited.py"):
            write(repo / "ops/mini-runner" / name, (HERE / name).read_text())
        write(repo / ".venv/bin/python", PY_STUB, 0o755)
        write(factory / "factory/factory_dispatch.py", f"print({dispatch_says!r})\nraise SystemExit({dispatch_rc})\n")
        (home / "Developer/esep-private/factory").mkdir(parents=True)
        write(home / ".local/bin/sleep", "#!/bin/sh\n", 0o755)   # the lock wait, without waiting
        write(home / ".local/bin/claude", '#!/bin/sh\necho "$CLAUDE_SAYS"\ncase "$*" in *"${CLAUDE_HANGS:-none}"*) exec /bin/sleep 60 ;; esac\nexit ${CLAUDE_RC:-0}\n', 0o755)
        if lock:
            (home / "Developer/esep-private/.sync.lock").mkdir()
        full = dict(os.environ, HOME=tmp, ESEP_LAPTOP="laptop.invalid", **(env or {}))
        for name in ("ESEP_PRIVATE", "RUNJOB_LOG", "RUNJOB_REEXEC"):
            full.pop(name, None)
        for _ in range(times):
            done = subprocess.run(["zsh", str(repo / "ops/mini-runner/run-job.sh"), job], env=full, timeout=120)
        calls = (home / "alerts").read_text().splitlines() if (home / "alerts").exists() else []
        return done.returncode, [c.removeprefix("job ") for c in calls if c.startswith("job ")]


CASES = [
    ("a success is reported as 0", dict(job="email-heartbeat"), 0, ["email-heartbeat 0"]),
    ("sync that never got the lock: skip", dict(job="sync", lock=True), 0, ["sync skip"]),
    ("inbox with nothing due: skip", dict(job="inbox", env={"DUE": ""}), 0, ["inbox skip"]),
    ("inbox with a checkpoint that fails: its own code", dict(job="inbox", env={"DUE": "ev\\t11:00\\n", "INBOX_RC": "3"}), 5,
     ["inbox 5"]),
    ("dispatcher retries 1 and 2: skip; 3: 12", dict(job="build-dispatch", dispatch_rc=12, times=3), 12,
     ["build-dispatch skip", "build-dispatch skip", "build-dispatch 12"]),
    ("inbox whose due check crashes: 9", dict(job="inbox", env={"DUE": "", "DUE_RC": "1"}), 9, ["inbox 9"]),
    ("inbox with two checkpoints that pass: 0", dict(job="inbox", env={"DUE": "a\\t11:00\\nb\\t12:00\\n", "INBOX_WRITE": "0"}),
     0, ["inbox-steps 0", "inbox 0"]),
    # YED-700: a job that finished with a failed step alerts under its own name, apart from the job's real failures.
    ("inbox that finishes with failed steps: 14, as inbox-steps",
     dict(job="inbox", env={"DUE": "a\\t11:00\\n", "INBOX_WRITE": "0", "CLAUDE_RC": "1"}), 14, ["inbox-steps 14", "inbox skip"]),
    ("email poll that read mail: says nothing about the steps it skips", dict(job="email", env={"MODE": "poll"}), 0, ["email 0"]),
    ("email whose reader fails: 14, as email-steps", dict(job="email", env={"CLAUDE_RC": "1"}), 14,
     ["email-steps 14", "email skip"]),
    ("email whose reader hangs: stopped at the limit, 14", dict(job="email", env={"CLAUDE_HANGS": "-p", "EMAIL_LIMIT_S": "1"}), 14,
     ["email-steps 14", "email skip"]),
    ("inbox whose first step hangs: stopped, not finished, the next event left due", dict(job="inbox", env={
        "DUE": "ev\\tam\\nev2\\tam\\n", "CLAUDE_HANGS": "-p", "INBOX_LIMIT_S": "1"}), 14, ["inbox-steps 14", "inbox skip"]),
    ("inbox whose Notion writer hangs: stopped, read back, finished, 14", dict(job="inbox", env={
        "DUE": "ev\\tam\\n", "PAYLOAD": "1", "CLAUDE_HANGS": "--agent notion-writer", "INBOX_WRITE_LIMIT_S": "1"}), 14,
     ["readback", "finish", "inbox-steps 14", "inbox skip"]),
    ("email whose planning fails: 14", dict(job="email", env={"PLAN_RC": "1"}), 14, ["email-steps 14", "email skip"]),
    ("email whose revisit check fails: 14", dict(job="email", env={"REVISIT_RC": "1"}), 14, ["email-steps 14", "email skip"]),
    ("email whose run record fails: 14", dict(job="email", env={"LANE_RC": "1"}), 14, ["email-steps 14", "email skip"]),
    ("email with failed routing and a failed run record: 7 wins", dict(job="email", env={"LANE_RC": "1", "ROUTE_RC": "1"}), 7,
     ["email 7"]),
    ("email with a failed step and failed routing: 7 wins", dict(job="email", env={"CLAUDE_RC": "1", "ROUTE_RC": "1"}), 7,
     ["email 7"]),
    ("dispatcher stopped by the STOP file: skip",
     dict(job="build-dispatch", dispatch_says="factory-dispatch: STOP file present; doing nothing"), 0,
     ["build-dispatch skip"]),
    ("dispatcher already running: skip",
     dict(job="build-dispatch", dispatch_says="factory-dispatch: another tick is running"), 0, ["build-dispatch skip"]),
    ("smoke that says ALL PASS: 0", dict(job="smoke", env={"CLAUDE_SAYS": "SMOKE: ALL PASS"}), 0, ["smoke 0"]),
    ("smoke that says FAIL: 15, though claude exits 0", dict(job="smoke", env={"CLAUDE_SAYS": "SMOKE: FAIL (b)"}), 15,
     ["smoke 15"]),
    ("smoke that only mentions the pass phrase: 15",
     dict(job="smoke", env={"CLAUDE_SAYS": "I can't report SMOKE: ALL PASS because (b) failed"}), 15, ["smoke 15"]),
    ("email that read mail: 0", dict(job="email"), 0, ["email-steps 0", "email 0"]),
    ("email whose fetch fails, and its run record too: the fetch code", dict(job="email", env={"FETCH_RC": "3", "LANE_RC": "1"}), 3,
     ["email 3"]),
    ("email with nothing to read: skip", dict(job="email", env={"FETCH_RC": "10"}), 0, ["email skip"]),
    ("email whose routing fails: 7", dict(job="email", env={"ROUTE_RC": "1"}), 7, ["email 7"]),
    ("exit 14 from any other job is an ordinary failure", dict(job="parity", env={"PARITY_RC": "14"}), 14, ["parity 14"]),
    ("parity with the laptop asleep: skip",
     dict(job="parity", env={"PARITY_SAYS": "private              SKIP laptop unreachable"}), 0, ["parity skip"]),
    ("parity failure with the laptop asleep: 11", dict(job="parity", env={"PARITY_RC": "11",
        "PARITY_SAYS": "memory               SKIP laptop unreachable"}), 11, ["parity 11"]),
    ("dispatcher success: 0", dict(job="build-dispatch"), 0, ["build-dispatch 0"]),
    ("missed-runs reports a success too", dict(job="gate-watch"), 0, ["missed-runs 0", "gate-watch 0"]),
    ("missed-runs and the gate keep separate results", dict(job="gate-watch", env={"GATE_RC": "12", "MISSED_RC": "14"}),
     12, ["missed-runs 14", "gate-watch 12"]),
]


def selftest():
    if not shutil.which("zsh"):
        print("SKIPPED: no zsh here, so run-job.sh was not tested")
        return 0
    failed = 0
    for name, kwargs, want_rc, want_calls in CASES:
        got = run(**kwargs)
        ok = got == (want_rc, want_calls)
        print(f"{'PASS' if ok else 'FAIL'}  {name}" + ("" if ok else f": got {got}"))
        failed += not ok
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(selftest())
