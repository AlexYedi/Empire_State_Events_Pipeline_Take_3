#!/usr/bin/python3
"""Run a command with a wall-clock limit, and stop everything it started (YED-673).

  /usr/bin/python3 run_limited.py SECONDS command [args ...]
  run_limited.py --selftest

macOS has no `timeout`. Exit code: the command's own; 124 if the limit was reached; 128 + signal if a
signal ended the command or this script. stdin, stdout and stderr pass straight through.

Start it with /usr/bin/python3, Apple's own. macOS charges file access to the program responsible for a process. Under
Apple's Python the command answers for itself, as it does under zsh. Under any other Python, that Python answers for it: on
2 Jan `claude`, which may read ~/Documents, was charged to the venv's Python, which may not, so a prompt opened at 05:30
with nobody there to click it and every theme timed out (YED-713). On a Mac any other Python is refused (exit 2).

The command gets its own process group, so the limit also stops its children. The clock is wall time,
not the monotonic clock, which stops while a Mac sleeps. Stdlib only.
"""
import os
import signal
import subprocess
import sys
import tempfile
import time

GRACE = 10   # seconds between asking the group to stop and killing it
POLL = 0.2
APPLE_PYTHON = ("/usr/bin/", "/Library/Developer/CommandLineTools/", "/Applications/Xcode")   # what /usr/bin/python3 runs
PYTHON = "/usr/bin/python3" if sys.platform == "darwin" else sys.executable   # the selftest starts itself with this


def wrong_python(platform=sys.platform, executable=sys.executable):
    return platform == "darwin" and not executable.startswith(APPLE_PYTHON)


def stop(pgid, sig):
    try:
        os.killpg(pgid, sig)
        return True
    except (ProcessLookupError, PermissionError):   # macOS says EPERM when only zombies are left
        return False


def end_group(child, grace):
    """TERM, wait up to `grace` for the command itself, then KILL whatever is left of its group."""
    stop(child.pid, signal.SIGTERM)
    try:
        child.wait(grace)
    except subprocess.TimeoutExpired:
        pass
    stop(child.pid, signal.SIGKILL)
    child.wait()


def run(seconds, command, grace=GRACE):
    # Signals are only noted here and acted on in the loop, so one that lands while the command is
    # starting cannot leave it running with nothing watching it.
    noted = []
    for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(number, lambda got, _frame: noted.append(got))
    try:
        child = subprocess.Popen(command, start_new_session=True)
    except OSError as err:
        print(f"run_limited: cannot start {command[0]}: {err.strerror}", file=sys.stderr)
        return 127
    deadline = time.time() + seconds
    while child.poll() is None:
        if noted:
            end_group(child, grace)
            return 128 + noted[0]
        if time.time() >= deadline:
            end_group(child, grace)
            print(f"run_limited: stopped after {seconds:g} s", file=sys.stderr)
            return 124
        time.sleep(POLL)
    return child.returncode if child.returncode >= 0 else 128 - child.returncode


def signal_while_starting(pid_file):
    """Deliver TERM after the command has started but before Popen has returned."""
    real = subprocess.Popen

    def popen(*args, **kwargs):
        child = real(*args, **kwargs)
        with open(pid_file, "w") as handle:
            handle.write(str(child.pid))
        os.kill(os.getpid(), signal.SIGTERM)
        return child

    before = {n: signal.getsignal(n) for n in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
    subprocess.Popen = popen
    try:
        return run(30, ["sleep", "60"], grace=1)
    finally:
        subprocess.Popen = real
        for number, handler in before.items():
            signal.signal(number, handler)


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


def gone(path, wait=3):
    """True once the process whose id is in `path` has ended."""
    until = time.time() + wait
    while time.time() < until:
        if os.path.exists(path) and open(path).read().strip() and not alive(int(open(path).read())):
            return True
        time.sleep(0.05)
    return False


def call(*args, **kwargs):
    started = time.time()
    done = subprocess.run([PYTHON, __file__, *args], capture_output=True, text=True, **kwargs)
    return done, time.time() - started


def selftest():
    with tempfile.TemporaryDirectory() as tmp:
        pid = os.path.join(tmp, "pid")
        ok, _ = call("5", "sh", "-c", "cat; echo err >&2; exit 7", input="in")
        late, took = call("1", "sh", "-c", f"sleep 60 & echo $! > {pid}; wait")
        late_child_gone = gone(pid)
        rude = subprocess.run([sys.executable, "-c", (
            f"import sys; sys.path.insert(0, {os.path.dirname(os.path.abspath(__file__))!r}); import run_limited as r; "
            "sys.exit(r.run(1, ['sh', '-c', 'trap \"\" TERM; while :; do sleep 1; done'], grace=0.5))")],
            capture_output=True, text=True, timeout=20)
        os.remove(pid)
        outer = subprocess.Popen([PYTHON, __file__, "60", "sh", "-c", f"echo $$ > {pid}; exec sleep 60"],
                                 stderr=subprocess.DEVNULL)
        until = time.time() + 5
        while time.time() < until and not (os.path.exists(pid) and open(pid).read().strip()):
            time.sleep(0.05)
        outer.terminate()
        outer_code = outer.wait(15)
        outer_gone = gone(pid)
        early_code = signal_while_starting(pid)
        here = os.path.dirname(os.path.abspath(__file__))
        uses = [line.strip() for name in sorted(os.listdir(here)) if name.endswith(".sh")
                for line in open(os.path.join(here, name), encoding="utf-8")
                if "run_limited.py " in line and not line.lstrip().startswith("#")]
        calls = [line.strip() for name in sorted(os.listdir(here)) if name.endswith(".sh")
                 for line in open(os.path.join(here, name), encoding="utf-8")
                 if "claude -p " in line and not line.lstrip().startswith("#")]
        checks = [
            ("every claude run in the scripts has a limit", len(calls) >= 8
             and all("run_limited.py" in c or 'LIMITED[@]}" claude -p' in c for c in calls)),
            ("on a Mac, only Apple's Python may start a command",
             not wrong_python("darwin", "/Library/Developer/CommandLineTools/usr/bin/python3") and not wrong_python("linux", "/opt/py")
             and wrong_python("darwin", "/repo/.venv/bin/python") and wrong_python("darwin", "/opt/homebrew/bin/python3")),
            ("every script starts it with /usr/bin/python3",
             bool(uses) and all("/usr/bin/python3 ops/mini-runner/run_limited.py" in use for use in uses)),
            ("exit code, stdin, stdout and stderr pass through",
             (ok.returncode, ok.stdout, ok.stderr) == (7, "in", "err\n")),
            ("limit reached: exit 124, promptly", late.returncode == 124 and took < 8 and "stopped after 1 s" in late.stderr),
            ("the command's children are stopped too", late_child_gone),
            ("a command that ignores TERM is killed", rude.returncode == 124),
            ("stopping this script stops the command", outer_code == 143 and outer_gone),
            ("a stop signal during startup is not lost", early_code == 143 and gone(pid)),
            ("a command ended by a signal reports 128 + signal", call("5", "sh", "-c", "kill -9 $$")[0].returncode == 137),
            ("a missing command is 127", call("5", "/no/such/command")[0].returncode == 127),
            ("a bad limit is refused", call("0", "true")[0].returncode == 2 and call("soon", "true")[0].returncode == 2),
        ]
    for name, passed in checks:
        print(("PASS " if passed else "FAIL ") + name)
    return 0 if all(passed for _, passed in checks) else 1


def main(argv):
    if argv == ["--selftest"]:
        return selftest()
    try:
        seconds = float(argv[0])
        if not 0 < seconds < float("inf") or len(argv) < 2:
            raise ValueError
    except (IndexError, ValueError):
        print("usage: run_limited.py SECONDS command [args ...]", file=sys.stderr)
        return 2
    if wrong_python():
        print(f"run_limited: start this with /usr/bin/python3, not {sys.executable} (YED-713)", file=sys.stderr)
        return 2
    return run(seconds, argv[1:])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
