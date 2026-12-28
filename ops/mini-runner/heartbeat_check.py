#!/usr/bin/env python3
"""Cloud check on the Mac mini's heartbeat (YED-564, alex-factory design §4). Run hourly by
.github/workflows/mini-heartbeat.yml, never on the mini: its whole point is to notice when the mini is gone.

The factory dispatcher on the mini rewrites the body of one GitHub issue (HEARTBEAT_ISSUE) about every 30 minutes
with a JSON block whose "at" is the time of the write. This script reads that issue. When the heartbeat is more than
2 hours old it posts to Slack (SLACK_WEBHOOK_URL) and exits 1, so GitHub also emails Alex.

Stateless, like the cloud gate-watch: it alerts in the first run after the heartbeat passes 2 hours, then once a day
while the mini stays silent (ALERT_WINDOW wide, so a late scheduled run still lands in it).

Usage:
  heartbeat_check.py check [--dry-run]
  heartbeat_check.py --selftest

Exit: 0 fresh (or not set up yet), 1 alerted, 2 the issue couldn't be read.
"""
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

REPO = os.environ.get("GITHUB_REPOSITORY") or "AlexYedi/Empire_State_Events_Pipeline_Take_3"
STALE = timedelta(hours=2)
REPEAT = timedelta(hours=24)
ALERT_WINDOW = timedelta(minutes=70)   # the cron is hourly; GitHub often runs schedules 5-20 min late


def parse_ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def heartbeat_at(body):
    try:
        blob = json.loads(body.split("```json\n", 1)[1].split("\n```", 1)[0])
        return parse_ts(blob["at"]), blob
    except (IndexError, ValueError, KeyError, TypeError, AttributeError):
        return None, None


def decide(at, now):
    """(alert?, age). Alert in the first window after STALE, then once per REPEAT."""
    if at is None:
        return False, None
    age = now - at
    if age < STALE:
        return False, age
    over = (age - STALE) % REPEAT
    return over < ALERT_WINDOW, age


def human(td):
    h = int(td.total_seconds() // 3600)
    return f"{h // 24} days {h % 24} h" if h >= 48 else f"{h} h {int(td.total_seconds() // 60) % 60} min"


def message(age, blob):
    open_runs = ", ".join(f"{n} {s}" for s, n in sorted((blob.get("open") or {}).items())) or "none"
    return (f":red_circle: *Mac mini silent for {human(age)}.* Last factory heartbeat {blob.get('at')} "
            f"(open runs then: {open_runs}). Builds, the email channel and the sweeps are all stopped until it's back. "
            "Likely: powered off, asleep, or waiting at the FileVault password screen after a restart. "
            f"Heartbeat: https://github.com/{REPO}/issues/{os.environ.get('HEARTBEAT_ISSUE', '')}")


def read_issue(number):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "mini-heartbeat"}
    if os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/issues/{number}", headers=headers)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def slack(text, dry):
    url = os.environ.get("SLACK_WEBHOOK_URL")
    if dry:
        return "dry run; Slack skipped"
    if not url:
        return "no SLACK_WEBHOOK_URL; stdout only"
    req = urllib.request.Request(url, data=json.dumps({"text": text}).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return f"Slack {r.status}"
    except Exception as e:
        return f"Slack send failed ({type(e).__name__})"


def check(dry=False, now=None, read=read_issue):
    number = (os.environ.get("HEARTBEAT_ISSUE") or "").strip()
    if not number:
        print("heartbeat: HEARTBEAT_ISSUE not set yet; nothing to check")
        return 0
    try:
        issue = read(number)
    except (urllib.error.URLError, OSError, ValueError) as e:
        print(f"heartbeat: issue #{number} unreadable ({type(e).__name__})")
        return 2
    at, blob = heartbeat_at(issue.get("body") or "")
    if at is None:
        print(f"heartbeat: issue #{number} has no heartbeat yet")
        return 0
    alert, age = decide(at, now or datetime.now(timezone.utc))
    if not alert:
        print(f"heartbeat: {'fresh' if age < STALE else 'stale, already alerted'}, last {blob.get('at')}")
        return 0
    text = message(age, blob)
    print(text)
    print(slack(text, dry))
    return 1


def selftest():
    failed, n = [0], [0]

    def ok(name, cond, detail=""):
        n[0] += 1
        if not cond:
            failed[0] += 1
            print(f"  FAIL {name} {detail}")

    t = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
    ok("fresh: no alert", decide(t - timedelta(minutes=40), t) == (False, timedelta(minutes=40)))
    ok("just under 2 h: no alert", decide(t - timedelta(minutes=119), t)[0] is False)
    ok("2 h: alert", decide(t - timedelta(hours=2), t)[0] is True)
    ok("3 h 15: quiet (already alerted)", decide(t - timedelta(hours=3, minutes=15), t)[0] is False)
    ok("late run inside the window still alerts", decide(t - timedelta(hours=3, minutes=5), t)[0] is True)
    ok("26 h: daily repeat", decide(t - timedelta(hours=26, minutes=10), t)[0] is True)
    ok("30 h: quiet", decide(t - timedelta(hours=30), t)[0] is False)
    ok("no heartbeat: no alert", decide(None, t) == (False, None))

    body = 'text\n\n```json\n{"at": "2026-12-28T09:00:00Z", "open": {"pr_open": 1}, "stopped": false}\n```\n'
    at, blob = heartbeat_at(body)
    ok("parse body", at == datetime(2026, 12, 28, 9, 0, tzinfo=timezone.utc) and blob["open"] == {"pr_open": 1})
    ok("garbage body", heartbeat_at("nope") == (None, None) and heartbeat_at('```json\n{"at": 3}\n```') == (None, None))
    msg = message(timedelta(hours=75), blob)
    ok("message says how long and what's stopped", "3 days 3 h" in msg and "1 pr_open" in msg and "FileVault" in msg, msg)

    saved = os.environ.get("HEARTBEAT_ISSUE")
    try:
        os.environ.pop("HEARTBEAT_ISSUE", None)
        ok("not set up: exit 0", check(True, t, lambda _: {}) == 0)
        os.environ["HEARTBEAT_ISSUE"] = "5"
        ok("stale: exit 1", check(True, t, lambda _: {"body": body}) == 1)
        ok("fresh: exit 0", check(True, datetime(2026, 12, 28, 9, 30, tzinfo=timezone.utc), lambda _: {"body": body}) == 0)

        def down(_):
            raise urllib.error.URLError("x")
        ok("unreadable: exit 2", check(True, t, down) == 2)
        ok("empty body: exit 0", check(True, t, lambda _: {"body": None}) == 0)
    finally:
        if saved is None:
            os.environ.pop("HEARTBEAT_ISSUE", None)
        else:
            os.environ["HEARTBEAT_ISSUE"] = saved
    print(f"heartbeat_check selftest: {'FAILED ' + str(failed[0]) if failed[0] else 'passed'} ({n[0]} cases)")
    return 1 if failed[0] else 0


if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["--selftest"]:
        sys.exit(selftest())
    if a[:1] == ["check"]:
        sys.exit(check(dry="--dry-run" in a))
    print(__doc__.split("Usage:")[1].split("Exit:")[0].rstrip())
    sys.exit(64)
