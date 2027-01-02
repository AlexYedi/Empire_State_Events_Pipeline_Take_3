#!/usr/bin/env python3
"""Tell Alex when a scheduled mini job did not run or never finished, or a macOS dialog is holding jobs up (YED-673).

  missed_runs.py check [--state PATH] [--dry-run] [--at ISO]
  missed_runs.py --selftest

Nothing else says so: alert.py only speaks when a job ends badly, and the cloud heartbeat only when the whole mini is
silent. On 25-29 Dec five daily jobs did not run, and on 11-18 Dec one sweep sat for 7.2 days; neither raised an alert.

Two checks from files that already exist (the schedules in ~/Library/LaunchAgents and the run-job.sh logs), and two of
the mini as it is now:
  missed   a job with one fixed time (daily or weekly) has no log that starts at or after its latest due time, GRACE_MIN
           later. Only the latest due time counts, and any later run clears it, by hand or not.
  stuck    a job's newest log has no end line STUCK_H after it started. Covers every run-job.sh job.
  remote   Remote Control is installed but holds no connection to port 443 (two looks, 20 s apart).
  dialog   a macOS dialog has been open for DIALOG_MIN. On 2 Jan a folder-permission prompt nobody saw stopped the sweep
           and then the email channel (YED-713). Alerts once a day per dialog, naming what it asks when the log says.
Jobs that run many times a day are not checked for "missed": email has its own heartbeat, and build-dispatch feeds the
cloud one. Runs every 15 min inside the gate-watch job. If that job stops too, this check is silent.

Sends new findings together as a Slack DM from the ESEP bot (alert.slack_dm: slack.json and slack-bot-token in
esep-private, not SLACK_WEBHOOK_URL). A missed run alerts once; a stuck one once a day. --state remembers what was sent,
and only after Slack took it. --at replays a past moment (always a dry run). It starts, stops and repairs nothing.
A schedule's file date is trusted as its install date only for a job that has never run, so copying a plist again hides
nothing; moving a job to a later time of day can cause one false "missed" that day.
Exit 0; 14 when the check itself could not work, which alert.py turns into a Linear issue. Stdlib only.
"""
import argparse
import json
import os
import plistlib
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import alert

AGENTS = Path.home() / "Library/LaunchAgents"
LOGS = Path.home() / "Library/Logs/esep-runner"
GRACE_MIN = 60
STUCK_H = 2
DIALOG_MIN = 10
DIALOG_APP = "UserNotificationCenter"   # the macOS process that draws permission prompts
# Window owner names need no permission of their own; window titles would.
WINDOWS_JS = ('ObjC.import("CoreGraphics"); var l = ObjC.castRefToObject($.CGWindowListCopyWindowInfo(1, 0)), o = []; '
              'for (var i = 0; i < l.count; i++) { var w = l.objectAtIndex(i); o.push([ObjC.unwrap(w.objectForKey('
              '"kCGWindowOwnerPID")), ObjC.unwrap(w.objectForKey("kCGWindowNumber")), ObjC.unwrap(w.objectForKey("kCGWindowOwnerName"))]'
              '.join(" ")) } o.join("\\n")')
SLACK_CHARS = 2800   # alert.slack_dm cuts a message at 3,000
EARLY = timedelta(minutes=2)   # a log may be stamped just before the due minute
KEYS = {"Hour", "Minute", "Weekday"}


def read_job(path):
    """{job, label, when, since} for a LaunchAgent that calls run-job.sh, else None. `when` is its one fixed time."""
    raw = re.sub(rb"<!--.*?-->", b"", path.read_bytes(), flags=re.S)   # launchd allows `--` in a comment; Python does not
    plist = plistlib.loads(raw)
    args = plist.get("ProgramArguments") or []
    job = next((b for a, b in zip(args, args[1:]) if a.endswith("/run-job.sh")), None)
    if not job:
        return None
    when = plist.get("StartCalendarInterval")
    fixed = isinstance(when, dict) and {"Hour", "Minute"} <= set(when) <= KEYS
    return {"job": job, "label": plist["Label"], "when": when if fixed else None,
            "since": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)}


def last_due(when, before):
    """The latest local time matching `when` at or before `before`."""
    local = before.astimezone()
    for back in range(9):
        day = (local - timedelta(days=back)).date()
        due = datetime(day.year, day.month, day.day, when["Hour"], when["Minute"]).astimezone()
        if due <= before and ("Weekday" not in when or day.isoweekday() % 7 == when["Weekday"] % 7):
            return due
    return None


def stamp(text, form):
    try:
        return datetime.strptime(text, form).replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def read_runs(logs, job):
    """[(start, log name)] for one job, oldest first, from the log file names."""
    found = ((stamp(p.name, f"{job}-%Y%m%dT%H%M%SZ.log"), p.name) for p in logs.glob(f"{job}-2*.log"))
    return sorted(x for x in found if x[0])


def ended(path, job):
    """When the run finished, or None if its log has no end line."""
    ends = re.findall(rf"^== {re.escape(job)} end (\S+)", path.read_text(errors="replace"), re.M)
    return stamp(ends[-1], "%Y-%m-%dT%H:%M:%SZ") if ends else None


def check_job(info, logs, now):
    """(key, sentence) for one job, or None if it is fine at `now`."""
    job, label = info["job"], info["label"]
    runs = [r for r in read_runs(logs, job) if r[0] <= now]
    if runs:
        start, name = runs[-1]
        end = ended(logs / name, job)
        age = now - start
        if age >= timedelta(hours=STUCK_H) and (end is None or end > now):
            return (f"{job}:stuck:{name}:{age.days}",
                    f"{job} started {say(start)} and its log has no end line. If it is still going, new runs wait behind it. "
                    f"Log: {logs / name}. Is it running? launchctl print gui/$(id -u)/{label} | grep state. If it is, and no "
                    f"newer log exists, stop it and start again: launchctl kickstart -k gui/$(id -u)/{label}")
    if not info["when"]:
        return None
    due = last_due(info["when"], now - timedelta(minutes=GRACE_MIN))
    if not due or (runs and runs[-1][0] >= due - EARLY) or (not runs and due < info["since"]):
        return None
    last = f"Last run: {say(runs[-1][0])}" if runs else "No run on record"
    return (f"{job}:missed:{due.astimezone(timezone.utc):%Y%m%dT%H%MZ}",
            f"{job} did not run at {say(due)}. {last}. To run it now, over ssh esep-mini: launchctl kickstart gui/$(id -u)/{label}")


def ask(*command, seconds=60):
    return subprocess.run(command, capture_output=True, text=True, timeout=seconds, check=True).stdout


def seconds_open(etime):
    """Seconds in `ps -o etime` form: [[dd-]hh:]mm:ss."""
    days, _, clock = etime.strip().rpartition("-")
    parts = [int(x) for x in clock.split(":")]
    hours = parts[-3] if len(parts) > 2 else 0
    return int(days or 0) * 86400 + hours * 3600 + parts[-2] * 60 + parts[-1]


def prompt_text(log):
    """What the first permission request in tccd's log asks, or ''. macOS starts the dialog's process for that request;
    later ones wait behind it."""
    asked = re.search(r"AUTHREQ_PROMPTING: .*?service=kTCCService(\w+), subject=(?:Sub:\{([^}]+)\}|([^\s,]+))", log)
    return f"{asked[2] or asked[3]} wants access to {asked[1]}" if asked else ""


def check_dialog(now, run=ask):
    """(key, sentence) when a macOS dialog has been open DIALOG_MIN, else None."""
    def dialogs():
        rows = [line.split(" ", 2) for line in run("/usr/bin/osascript", "-l", "JavaScript", "-e", WINDOWS_JS).splitlines()]
        return [row[:2] for row in rows if row[2:] == [DIALOG_APP]]
    pid, window = next(iter(dialogs()), (None, None))
    if not pid:
        return None
    try:   # its process starts with the dialog, so the process's age is the dialog's
        seconds = seconds_open(run("/bin/ps", "-o", "etime=", "-p", pid))
    except subprocess.CalledProcessError:
        return None   # answered between the two commands
    minutes = seconds // 60
    if minutes < DIALOG_MIN:
        return None
    opened = now.astimezone() - timedelta(seconds=seconds)   # only a request made as it opened can be the one it shows
    around = [f"{opened + timedelta(seconds=s):%Y-%m-%d %H:%M:%S}" for s in (-5, 5)]
    try:
        what = prompt_text(run("/usr/bin/log", "show", "--start", around[0], "--end", around[1], "--style", "compact", "--predicate",
                               'process == "tccd" AND eventMessage BEGINSWITH "AUTHREQ_PROMPTING"'))
    except (OSError, subprocess.SubprocessError):
        what = ""
    if [pid, window] not in dialogs():
        return None   # answered while the log was being read
    return (f"dialog:{pid}:{window}:{now.astimezone():%Y%m%d}",
            f"A macOS dialog has been open on the mini for about {minutes} min, and jobs can wait behind it. "
            f"{'It probably says: ' + what if what else 'The log does not say what it asks'}. "
            "Answer it on the mini's screen, or from a laptop terminal: open vnc://alexs-mac-mini. Click Allow only if you "
            "know the program. Don't Allow also closes it, but blocks that program until you change it in System Settings, "
            "Privacy & Security.")


def check_remote(now, run=ask, pause=time.sleep, agents=AGENTS):
    """(key, sentence) when Remote Control is installed but no process of it holds a connection to port 443. launchd
    restarts one that died, not one that is alive and cut off, as on 3 Dec (YED-550)."""
    if not (agents / "com.esep.remote-control.plist").exists():
        return None
    for attempt in range(2):   # a reconnect takes seconds: look twice before saying anything
        if attempt:
            pause(20)
        try:
            pids = run("/usr/bin/pgrep", "-f", "claude remote-control").split()
            if pids and run("/usr/sbin/lsof", "-a", "-nP", "-p", ",".join(pids), "-iTCP:443", "-sTCP:ESTABLISHED", "-t").strip():
                return None
        except subprocess.CalledProcessError as err:
            if err.returncode != 1:   # 1 = found nothing; anything else = the check itself failed
                raise
    return (f"remote-control:{now.astimezone():%Y%m%d}",
            "Remote Control on the mini has no connection, so sessions from the phone can't reach it. To restart it, over "
            "ssh esep-mini: launchctl kickstart -k gui/$(id -u)/com.esep.remote-control")


def say(moment):
    return f"{moment.astimezone():%a %d %b %H:%M}"


def survey(agents, logs, now):
    """(jobs read, findings, problems). A schedule that cannot be read is a problem, not a pass."""
    jobs, problems = [], []
    for path in sorted(agents.glob("com.esep.*.plist")):
        try:
            info = read_job(path)
        except Exception as err:
            problems.append(f"{path.name}: unreadable ({type(err).__name__})")
            continue
        if info:
            jobs.append(info)
    if not jobs:
        problems.append(f"no run-job.sh schedules in {agents}")
    found = []
    for info in jobs:
        try:
            found.append(check_job(info, logs, now))
        except OSError as err:   # one bad log must not hide the other jobs
            problems.append(f"{info['job']}: log unreadable ({type(err).__name__})")
    return jobs, [f for f in found if f], problems


def batches(found):
    """Split findings into messages Slack will not cut."""
    out, size = [[]], 0
    for item in found:
        if out[-1] and size + len(item[1]) + 4 > SLACK_CHARS:
            out.append([])
            size = 0
        out[-1].append(item)
        size += len(item[1]) + 4
    return out


def deliver(new, send):
    """(keys Slack accepted, what went wrong or None)."""
    accepted = []
    for batch in batches(new):
        title = f"Mini: {len(batch)} thing{'s' if len(batch) > 1 else ''} late, stuck or waiting for a click"
        try:
            result = send(title, "\n\n".join(f"• {text}" for _, text in batch))
        except Exception as err:
            result = f"Slack send failed ({type(err).__name__})"
        print(f"  alert: {result}")
        if result != "Slack DM":
            return accepted, result
        accepted += [key for key, _ in batch]
    return accepted, None


def load_state(path):
    try:
        return list(json.loads(Path(path).read_text()))
    except (OSError, ValueError, TypeError):
        return []


def check(args, send=alert.slack_dm, agents=AGENTS, logs=LOGS, dialog=check_dialog, remote=check_remote):
    now = datetime.fromisoformat(args.at.replace("Z", "+00:00")) if args.at else datetime.now(timezone.utc)
    jobs, found, problems = survey(agents, logs, now)
    if not args.at:   # the screen can only be read as it is now
        for look, name in ((remote, "Remote Control"), (dialog, "screen")):
            try:
                found = [f for f in [look(now)] if f] + found
            except Exception as err:   # never at the cost of the job checks
                problems.append(f"{name} not readable ({type(err).__name__})")
    sent = load_state(args.state) if args.state else []
    new = [f for f in found if f[0] not in sent]
    print(f"missed-runs: {len(jobs)} jobs, {len(found)} late, stuck or waiting, {len(new)} new")
    for text in [f[1] for f in new] + [f"PROBLEM {p}" for p in problems]:
        print(f"  {text}")
    if new and not (args.dry_run or args.at):
        accepted, failure = deliver(new, send)
        if failure:
            problems.append(failure)
        if accepted and args.state:
            Path(args.state).write_text(json.dumps((sent + accepted)[-500:]))
    return 14 if problems else 0


def remote_cases(expect, agents, now):
    def remote(pids, *connected):
        looks, waits = list(connected), []
        def run(program, *_args):
            if pids == "broken":
                raise subprocess.CalledProcessError(2, program)
            out = pids if program.endswith("pgrep") else looks.pop(0)
            if not out:
                raise subprocess.CalledProcessError(1, program)
            return out
        return check_remote(now, run, waits.append, agents), waits
    expect("Remote Control not installed: nothing to check", remote("", "")[0] is None)
    (agents / "com.esep.remote-control.plist").write_bytes(plistlib.dumps({"Label": "com.esep.remote-control"}))
    expect("Remote Control connected, or back within 20 s: fine", remote("36\n", "36")[0] is None and remote("36\n", "", "36") == (None, [20]))
    expect("Remote Control alive but cut off, or not running: reported", "kickstart -k" in remote("36\n", "", "")[0][1] and remote("")[0] is not None)
    try:
        remote("broken")
        expect("a check that fails is not taken for a lost connection", False)
    except subprocess.CalledProcessError:
        expect("a check that fails is not taken for a lost connection", True)
    (agents / "com.esep.remote-control.plist").unlink()


def selftest():
    os.environ["TZ"] = "America/New_York"
    time.tzset()

    def utc(text):
        return datetime.fromisoformat(text + "+00:00")

    daily, weekly = {"Hour": 5, "Minute": 30}, {"Weekday": 1, "Hour": 6, "Minute": 0}
    old = utc("2026-11-01T00:00")
    results = []

    def expect(name, passed):
        results.append(passed)
        print(("PASS " if passed else "FAIL ") + name)

    with tempfile.TemporaryDirectory() as tmp:
        logs, agents = Path(tmp) / "logs", Path(tmp) / "agents"
        logs.mkdir(), agents.mkdir()

        def log(job, start, end=None):
            text = f"== {job} start\n" + (f"== {job} end {end} exit=0\nlogin check: ok\n" if end else "")
            (logs / f"{job}-{start}.log").write_text(text)

        def finding(job, now, when=None, since=old):
            got = check_job({"job": job, "label": f"com.esep.{job}", "when": when, "since": since}, logs, utc(now))
            return got and got[0]

        log("sweep", "20261211T103001Z", "2026-12-18T15:52:00Z")
        log("sweep", "20261224T103004Z", "2026-12-24T10:40:00Z")
        log("brief", "20261221T110005Z", "2026-12-21T11:00:09Z")
        log("email", "20261224T120000Z")
        log("email-heartbeat", "20261224T124500Z", "2026-12-24T12:45:01Z")
        expect("ran today: fine", finding("sweep", "2026-12-24T12:00", daily) is None)
        expect("inside the grace hour: fine", finding("sweep", "2026-12-25T11:29", daily) is None)
        expect("25 Dec: missed once the hour is up", finding("sweep", "2026-12-25T11:30", daily) == "sweep:missed:20261225T1030Z")
        expect("29 Dec: one finding, for the latest due time", finding("sweep", "2026-12-29T13:00", daily) == "sweep:missed:20261229T1030Z")
        expect("weekly job missed on Mon 28 Dec", finding("brief", "2026-12-29T13:00", weekly) == "brief:missed:20261228T1100Z")
        expect("weekly job not due before Monday", finding("brief", "2026-12-27T13:00", weekly) is None)
        expect("never run, schedule installed after the due time: fine", finding("export", "2026-12-25T13:00", daily, utc("2026-12-25T12:00")) is None)
        expect("copying the schedule again hides nothing", finding("brief", "2026-12-29T13:00", weekly, utc("2026-12-29T12:00")) == "brief:missed:20261228T1100Z")
        expect("11 Dec hang: stuck after two hours", finding("sweep", "2026-12-11T12:31", daily) == "sweep:stuck:sweep-20261211T103001Z.log:0")
        expect("still stuck three days on: a new daily key", finding("sweep", "2026-12-14T12:31", daily) == "sweep:stuck:sweep-20261211T103001Z.log:3")
        expect("frequent job with no end line is stuck", str(finding("email", "2026-12-24T15:00")).startswith("email:stuck"))
        expect("frequent job is never 'missed'", finding("email-heartbeat", "2026-12-29T13:00") is None)
        expect("no log at all is missed", finding("export", "2026-12-25T13:00", daily) == "export:missed:20261225T1030Z")
        expect("daylight saving: due 05:30 local is 09:30Z in July", last_due(daily, utc("2026-07-02T12:00")) == utc("2026-07-02T09:30"))

        def plist(name, when, job="sweep"):
            body = plistlib.dumps({"Label": f"com.esep.{name}", "ProgramArguments": ["/bin/zsh", "/r/run-job.sh", job], "StartCalendarInterval": when})
            (agents / f"com.esep.{name}.plist").write_bytes(body.replace(b"<plist", b"<!-- a -- b -->\n<plist", 1))
            os.utime(agents / f"com.esep.{name}.plist", (old.timestamp(), old.timestamp()))

        plist("daily-sweep", daily)
        plist("email-channel", [daily, weekly], "email")
        state = Path(tmp) / "state.json"
        args = argparse.Namespace(state=str(state), dry_run=False, at=None)
        calls = []

        def run(answer):
            def send(title, body):
                calls.append(title + body)
                if answer == "raise":
                    raise OSError
                return answer
            return check(args, send, agents, logs, lambda _now: None, lambda _now: None)

        expect("Slack down: exit 14, nothing marked as sent", run("raise") == 14 and not state.exists())
        expect("sent once, then quiet", run("Slack DM") == 0 and run("Slack DM") == 0 and len(calls) == 2)
        expect("one message covers every finding", "2 things" in calls[1] and "email started" in calls[1])
        state.write_text("{broken")
        expect("a broken state file sends again instead of failing", run("Slack DM") == 0 and len(calls) == 3)
        long = [(f"k{n}", "x" * 1000) for n in range(5)]
        answers = iter(["Slack DM", "Slack error: x"])
        expect("long batches are split, and only accepted ones are remembered",
               [len(b) for b in batches(long)] == [2, 2, 1] and deliver(long, lambda *_: next(answers)) == (["k0", "k1"], "Slack error: x"))
        past = argparse.Namespace(state=None, dry_run=False, at="2026-12-29T13:00Z")
        expect("--at never sends", check(past, None, agents, logs) == 0)
        plist("export", daily, "export")
        (logs / "email-20261224T130000Z.log").mkdir()
        jobs, found, problems = survey(agents, logs, utc("2026-12-29T13:00"))
        expect("one unreadable log: named, and the other jobs still reported",
               problems == ["email: log unreadable (IsADirectoryError)"] and [f[0].split(":")[0] for f in found] == ["sweep", "export"])
        (logs / "email-20261224T130000Z.log").rmdir()
        (agents / "com.esep.bad.plist").write_text("not a plist")
        expect("an unreadable schedule is exit 14", run("Slack DM") == 14)
        expect("no schedules at all is exit 14", check(args, None, Path(tmp) / "none", logs, lambda _now: None, lambda _now: None) == 14)

        # The 2 Jan prompt, as the mini's own log recorded it.
        logged = ("2027-01-02 05:30:10.840 Df tccd[3445:27ec2a] [com.apple.TCC:access] AUTHREQ_PROMPTING: msgID=172.5455, "
                  "service=kTCCServiceSystemPolicyDocumentsFolder, subject=Sub:{/u/bin/python3.12}Resp:{TCCDProcess: pid=68723},")

        asked_for = []
        def screen(windows, etime="45:10", log=logged, then=None):
            looks = [windows, windows if then is None else then]
            def run(program, *args):
                if program.endswith("log"):
                    asked_for[:] = args
                if program.endswith("log") and log is None:
                    raise subprocess.TimeoutExpired("log", 60)
                if program.endswith("ps") and etime is None:
                    raise subprocess.CalledProcessError(1, "ps")
                return looks.pop(0) if program.endswith("osascript") else {"ps": etime, "log": log}[Path(program).name]
            return check_dialog(utc("2027-01-02T11:15"), run)

        shown = screen("180 7 loginwindow\n68728 912 UserNotificationCenter\n3461 5 Terminal")
        expect("an open dialog is reported with what it asks", shown[0] == "dialog:68728:912:20270102"
               and "/u/bin/python3.12 wants access to SystemPolicyDocumentsFolder" in shown[1] and "about 45 min" in shown[1])
        start, end = (datetime.fromisoformat(asked_for[asked_for.index(k) + 1]).astimezone() for k in ("--start", "--end"))
        expect("only requests from the seconds it opened in are read", (start, end) == (utc("2027-01-02T10:29:45"), utc("2027-01-02T10:29:55")))
        expect("a dialog answered while the log is read: fine", screen("68728 912 UserNotificationCenter", then="3461 5 Terminal") is None)
        expect("no dialog, or one just opened: fine", screen("3461 5 Terminal") is None and screen("68728 912 UserNotificationCenter", "09:59") is None)
        expect("a log that can't be read still reports the dialog", "does not say" in screen("68728 912 UserNotificationCenter", log=None)[1])
        expect("a dialog answered while it is being read: fine", screen("68728 912 UserNotificationCenter", None) is None)
        later = logged + "\n" + logged.replace("/u/bin/python3.12", "/Applications/Other App.app").replace("Documents", "Desktop")
        expect("a later request is not taken for the dialog", "python3.12" in screen("68728 912 UserNotificationCenter", log=later)[1])
        expect("a program path with spaces is kept whole", "Other App.app wants" in prompt_text(later.split("\n")[1]))
        expect("ps times", [seconds_open(t) for t in (" 00:05", "02:20:09", "04-00:47:54")] == [5, 8409, 348474])

        remote_cases(expect, agents, utc("2027-01-02T11:15"))

        def broken(_now):
            raise OSError
        os.remove(agents / "com.esep.bad.plist")
        calls.clear()
        state.unlink()
        args.state = str(state)
        code = check(args, lambda t, b: calls.append(b) or "Slack DM", agents, logs, broken, lambda _now: None)
        expect("an unreadable screen is exit 14, and the job findings still go out", code == 14 and len(calls) == 1)
    print(f"selftest: {sum(results)}/{len(results)} passed")
    return 0 if all(results) else 1


def main():
    if "--selftest" in sys.argv:
        return selftest()
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--state", help="file of findings already sent")
    c.add_argument("--dry-run", action="store_true", help="print findings, send nothing")
    c.add_argument("--at", help="judge a past moment, e.g. 2026-12-29T13:00Z (never sends)")
    return check(parser.parse_args())


if __name__ == "__main__":
    sys.exit(main())
