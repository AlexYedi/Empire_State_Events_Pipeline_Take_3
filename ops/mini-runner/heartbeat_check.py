#!/usr/bin/env python3
"""Cloud check on the Mac mini's heartbeat (YED-564, alex-factory design §4; armed and made fail-closed in YED-587).
Run hourly by .github/workflows/mini-heartbeat.yml, never on the mini: its whole point is to notice when the mini is gone.

The factory dispatcher on the mini rewrites the body of one GitHub issue (HEARTBEAT_ISSUE) about every 30 minutes
with a JSON block whose "at" is the time of the write. This script reads that issue. When the heartbeat is more than
2 hours old it posts to Slack (SLACK_WEBHOOK_URL) and exits 1.

Fail-closed: only a heartbeat it has read and found fresh is a pass. HEARTBEAT_ISSUE unset, the issue unreadable, no
heartbeat block, a heartbeat dated in the future, or no Slack webhook all mean nobody is watching the mini. Each one
alerts and exits non-zero, on every run until it is fixed, so a red run always means "broken now".

Alert state is one open GitHub issue per problem, opened by this workflow (the pattern of pii-guard-watch.yml).
Each Slack message that Slack accepted is recorded as a comment on it. Slack repeats once a day while the problem
lasts; a send that failed is retried on the next run. The issue is closed when the problem is gone, which re-arms the
alert. Only issues and comments written by github-actions[bot] count, so nobody else can silence it on a public repo.
It does not depend on when GitHub runs the schedule: the first run after the 2-hour mark alerts. GitHub promises no
timing (17-27 Dec 2026: the hourly cron fired about 4 times a day, up to 10 hours apart). When the alert state
can't be read, it alerts.

Usage:
  heartbeat_check.py check [--dry-run]     # --dry-run: reads only; no Slack, no issue writes
  heartbeat_check.py --selftest

Exit: 0 fresh, 1 mini silent, 2 the heartbeat issue couldn't be read, 3 not set up (HEARTBEAT_ISSUE unset, no
heartbeat block, or a heartbeat dated in the future), 4 no Slack webhook.
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

REPO = os.environ.get("GITHUB_REPOSITORY") or "AlexYedi/Empire_State_Events_Pipeline_Take_3"
WORKFLOW = "mini-heartbeat.yml"
BOT = "github-actions[bot]"
TITLE = "Mini heartbeat alert: "
STALE = timedelta(hours=2)
REPEAT = timedelta(hours=24)
SKEW = timedelta(minutes=10)           # a heartbeat further ahead of now than this is a broken clock, not a fresh mini
KINDS = {"silent": "the mini is silent", "unset": "HEARTBEAT_ISSUE is not set", "unreadable": "heartbeat issue unreadable",
         "no-heartbeat": "no usable heartbeat in the issue", "no-webhook": "no Slack webhook"}
SENT = re.compile(r"<!-- mini-heartbeat slack-sent key=(\S+) at=(\S+) -->")
KIND = re.compile(r"<!-- mini-heartbeat kind=(\S+) -->")
READ_ERRORS = (urllib.error.URLError, OSError, ValueError, KeyError, TypeError)


def parse_ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def heartbeat_at(body):
    try:
        blob = json.loads(body.split("```json\n", 1)[1].split("\n```", 1)[0])
        at = parse_ts(blob["at"])
        return (at, blob) if at.tzinfo else (None, None)   # no timezone: its age can't be computed
    except (IndexError, ValueError, KeyError, TypeError, AttributeError):
        return None, None


def due(key, now, sent):
    """Send Slack now? Yes, unless Slack accepted a message for this same problem (key) less than REPEAT ago.
    sent is [(key, time)] from the alert issue's comments, or None when that state couldn't be read: send."""
    if sent is None:
        return True
    return not any(k == key and timedelta(0) <= now - t < REPEAT for k, t in sent)


def human(td):
    h = int(td.total_seconds() // 3600)
    return f"{h // 24} days {h % 24} h" if h >= 48 else f"{h} h {int(td.total_seconds() // 60) % 60} min"


def message(age, blob):
    open_runs = ", ".join(f"{n} {s}" for s, n in sorted((blob.get("open") or {}).items())) or "none"
    return (f":red_circle: *Mac mini silent for {human(age)}.* Last factory heartbeat {blob.get('at')} "
            f"(open runs then: {open_runs}). Builds, the email channel and the sweeps are all stopped until it's back. "
            "Likely: powered off, asleep, or waiting at the FileVault password screen after a restart. "
            f"Heartbeat: https://github.com/{REPO}/issues/{os.environ.get('HEARTBEAT_ISSUE', '')}")


def fault_message(reason):
    return (f":warning: *Nothing is watching the Mac mini.* {reason} Until that's fixed, a mini outage would go "
            f"unreported. Check: https://github.com/{REPO}/actions/workflows/{WORKFLOW}")


def api(path, method="GET", data=None):
    """One GitHub call. A read that gets a 5xx is retried once (gate_watch.py does the same: one-off 502/503/504s,
    YED-645). Writes are never retried: a 5xx can still have created the issue or comment."""
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "mini-heartbeat"}
    if os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    body = json.dumps(data).encode() if data is not None else None
    for attempt in (1, 2):
        req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/{path}", data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code < 500 or attempt == 2 or method != "GET":
                raise
            time.sleep(5)


def read_issue(number):
    return api(f"issues/{number}")


class Alerts:
    """The open alert issues this workflow wrote, and the writes to them. All GitHub; faked in the selftest."""

    def open(self):
        """{kind: issue number} for open alert issues written by the workflow. None when unreadable."""
        try:
            issues = api("issues?state=open&per_page=100&creator=" + urllib.request.quote(BOT))
            found = {}
            for i in issues:
                m = KIND.search(i.get("body") or "")
                if m and (i.get("user") or {}).get("login") == BOT and "pull_request" not in i:
                    found.setdefault(m.group(1), i["number"])
            return found
        except READ_ERRORS:
            return None

    def sent(self, number, now):
        """[(key, time)] of Slack messages the workflow recorded on the issue in the last REPEAT (older ones can't
        hold a reminder back, and asking for one day keeps this to one page). None when unreadable."""
        try:
            out = []
            for c in api(f"issues/{number}/comments?per_page=100&since={iso(now - REPEAT)}"):
                if (c.get("user") or {}).get("login") == BOT:
                    out += [(k, parse_ts(t)) for k, t in SENT.findall(c.get("body") or "")]
            return out
        except READ_ERRORS:
            return None

    def create(self, kind, text):
        body = (f"{text}\n\nOpened by `.github/workflows/{WORKFLOW}`. It closes itself when the problem is gone; "
                f"please don't close or edit it by hand.\n\n<!-- mini-heartbeat kind={kind} -->")
        return api("issues", "POST", {"title": TITLE + KINDS[kind], "body": body})["number"]

    def comment(self, number, text):
        api(f"issues/{number}/comments", "POST", {"body": text})

    def close(self, number, text):
        self.comment(number, text)
        api(f"issues/{number}", "PATCH", {"state": "closed"})


def slack(text, dry):
    """(accepted by Slack?, what happened)."""
    url = os.environ.get("SLACK_WEBHOOK_URL")
    if dry:
        return False, "dry run; Slack skipped"
    if not url:
        return False, "no SLACK_WEBHOOK_URL; not sent"
    req = urllib.request.Request(url, data=json.dumps({"text": text}).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return 200 <= r.status < 300, f"Slack {r.status}"
    except Exception as e:
        return False, f"Slack send failed ({type(e).__name__})"


def write(what, fn, *args):
    """A state write that must not stop the alert: report a failure and carry on."""
    try:
        return fn(*args)
    except READ_ERRORS as e:
        print(f"heartbeat: could not {what} ({type(e).__name__})")
        return None


def settle(kind, key, text, code, now, dry, alerts, send):
    """Make the alert state match what this run found. kind None = healthy.
    Only a heartbeat that was read resolves other problems: fresh closes every alert issue, silent closes the
    ones about not being able to read it. A run that couldn't read the heartbeat closes nothing, so a passing
    GitHub error can't mark an outage resolved."""
    found = alerts.open()
    over = set(KINDS) if kind is None else {"unset", "unreadable", "no-heartbeat"} if kind == "silent" else set()
    for other, number in sorted((found or {}).items()):
        if other not in over:
            continue
        print(f"heartbeat: '{other}' is over; closing alert issue #{number}")
        if dry:
            continue
        write("close the alert issue", alerts.close, number, f"Resolved: not seen in the check at {iso(now)}.")
        if other == "silent" and kind is None:
            print(send(f":large_green_circle: *Mac mini is back.* {text}", dry)[1])
    if kind is None:
        return 0
    number = (found or {}).get(kind)
    sent = None if found is None else (alerts.sent(number, now) if number else [])
    print(text)
    if number is None and found is not None and not dry:
        number = write("open the alert issue", alerts.create, kind, text)
    if not due(key, now, sent):
        print(f"heartbeat: Slack already has this one (alert issue #{number}); next reminder 24 h after the last")
        return code
    ok, what = send(text, dry)
    print(what)
    if ok and number:
        write("record the Slack send", alerts.comment, number,
              f"Slack alert sent.\n\n> {text}\n\n<!-- mini-heartbeat slack-sent key={key} at={iso(now)} -->")
    return code


def check(dry=False, now=None, read=read_issue, alerts=None, send=slack):
    now = now or datetime.now(timezone.utc)
    alerts = alerts or Alerts()
    number = (os.environ.get("HEARTBEAT_ISSUE") or "").strip()

    def fault(kind, code, reason):
        return settle(kind, kind, fault_message(reason), code, now, dry, alerts, send)

    if not number:
        return fault("unset", 3, "The repo variable `HEARTBEAT_ISSUE` is not set, so the hourly check has no heartbeat to read.")
    try:
        issue = read(number)
    except (urllib.error.URLError, OSError, ValueError) as e:
        return fault("unreadable", 2, f"Heartbeat issue #{number} couldn't be read ({type(e).__name__}).")
    at, blob = heartbeat_at(issue.get("body") or "")
    if at is None:
        return fault("no-heartbeat", 3, f"Heartbeat issue #{number} has no heartbeat block; the mini's dispatcher has "
                                        "not written one, or the body was edited.")
    if at - now > SKEW:
        return fault("no-heartbeat", 3, f"Heartbeat issue #{number} is dated in the future ({blob.get('at')}), so its "
                                        "age can't be trusted.")
    age = now - at
    if age >= STALE:
        return settle("silent", "silent@" + iso(at), message(age, blob), 1, now, dry, alerts, send)
    if not dry and not os.environ.get("SLACK_WEBHOOK_URL"):
        return fault("no-webhook", 4, "The secret `SLACK_WEBHOOK_URL` is missing, so an outage could not reach Slack.")
    print(f"heartbeat: fresh, last {blob.get('at')}")
    return settle(None, None, f"Heartbeat fresh again at {blob.get('at')}.", 0, now, dry, alerts, send)


class FakeAlerts:
    """In-memory alert issues: {kind: [(key, time), ...]}; records writes."""
    def __init__(self, state=None, readable=True, writable=True):
        self.state, self.readable, self.writable, self.log = dict(state or {}), readable, writable, []

    def open(self):
        return {k: i for i, k in enumerate(self.state, 1)} if self.readable else None

    def sent(self, number, now):
        return list(list(self.state.values())[number - 1])

    def _w(self, entry):
        if not self.writable:
            raise urllib.error.URLError("no write")
        self.log.append(entry)

    def create(self, kind, text):
        self._w(("create", kind))
        self.state[kind] = []
        return len(self.state)

    def comment(self, number, text):
        self._w(("comment", list(self.state)[number - 1]))
        m = SENT.search(text)
        if m:
            self.state[list(self.state)[number - 1]].append((m.group(1), parse_ts(m.group(2))))

    def close(self, number, text):
        self._w(("close", list(self.state)[number - 1]))


def _pure_cases(ok):
    t = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
    h = lambda x: timedelta(hours=x)  # noqa: E731
    ok("nothing sent yet: send", due("a", t, []) is True)
    ok("sent 3 h ago for this problem: quiet", due("a", t, [("a", t - h(3))]) is False)
    ok("sent 3 h ago for another problem: send", due("a", t, [("b", t - h(3))]) is True)
    ok("sent 23 h ago: quiet", due("a", t, [("a", t - h(23))]) is False)
    ok("sent exactly 24 h ago: daily reminder", due("a", t, [("a", t - h(24))]) is True)
    ok("sent 25 h and 50 h ago: daily reminder", due("a", t, [("a", t - h(25)), ("a", t - h(50))]) is True)
    ok("state unreadable: send", due("a", t, None) is True)

    body = 'text\n\n```json\n{"at": "2026-12-28T09:00:00Z", "open": {"pr_open": 1}, "stopped": false}\n```\n'
    at, blob = heartbeat_at(body)
    ok("parse body", at == datetime(2026, 12, 28, 9, 0, tzinfo=timezone.utc) and blob["open"] == {"pr_open": 1})
    ok("garbage body", heartbeat_at("nope") == (None, None) and heartbeat_at('```json\n{"at": 3}\n```') == (None, None))
    ok("heartbeat time without a timezone: not usable", heartbeat_at('```json\n{"at": "2026-12-28T09:00:00"}\n```') == (None, None))
    msg = message(timedelta(hours=75), blob)
    ok("message says how long and what's stopped", "3 days 3 h" in msg and "1 pr_open" in msg and "FileVault" in msg, msg)
    ok("fault message says nothing is watching", "Nothing is watching" in fault_message("x") and WORKFLOW in fault_message("x"))
    ok("every exit kind has an issue title", set(KINDS) == {"silent", "unset", "unreadable", "no-heartbeat", "no-webhook"})


def _check_cases(ok):
    """check() end to end against FakeAlerts. Changes HEARTBEAT_ISSUE and SLACK_WEBHOOK_URL; selftest() restores them."""
    Fake = FakeAlerts
    t = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
    h = lambda x: timedelta(hours=x)  # noqa: E731
    body = 'text\n\n```json\n{"at": "2026-12-28T09:00:00Z", "open": {"pr_open": 1}, "stopped": false}\n```\n'
    posts = []

    def yes(text, dry):
        posts.append(text)
        return True, "Slack 200"

    def no(text, dry):
        posts.append(text)
        return False, "Slack send failed (HTTPError)"

    def run(now=t, read=lambda _: {"body": body}, fake=None, send=yes, dry=False):
        del posts[:]
        fake = fake if fake is not None else Fake()
        return check(dry, now, read, fake, send), fake, list(posts)

    def down(_):
        raise urllib.error.URLError("x")

    os.environ["SLACK_WEBHOOK_URL"] = "https://example.invalid/hook"
    os.environ.pop("HEARTBEAT_ISSUE", None)
    rc, f, p = run()
    ok("variable unset: exit 3, Slack, issue opened and send recorded",
       rc == 3 and len(p) == 1 and f.log == [("create", "unset"), ("comment", "unset")], f"{rc} {f.log}")
    rc, f, p = run(fake=Fake({"unset": [("unset", t - h(2))]}))
    ok("variable unset, Slack sent 2 h ago: still exit 3 (red), no second Slack", rc == 3 and p == [] and f.log == [])
    os.environ["HEARTBEAT_ISSUE"] = " "
    ok("variable blank: exit 3", run()[0] == 3)
    os.environ["HEARTBEAT_ISSUE"] = "5"

    rc, f, p = run()
    ok("stale: exit 1, Slack, issue opened and send recorded",
       rc == 1 and len(p) == 1 and "silent for 3 h" in p[0] and f.log == [("create", "silent"), ("comment", "silent")])
    ok("stale at any run time: exit 1 (no alert window to miss)", run(now=t + timedelta(hours=7, minutes=41))[0] == 1)
    key = "silent@2026-12-28T09:00:00Z"
    rc, f, p = run(fake=Fake({"silent": [(key, t - timedelta(minutes=30))]}))
    ok("stale, Slack sent 30 min ago: exit 1 (red), no second Slack", rc == 1 and p == [] and f.log == [])
    rc, f, p = run(now=t + h(72), fake=Fake({"silent": [(key, t + h(47))]}))
    ok("stale 3 days, last Slack 25 h ago: daily reminder", rc == 1 and len(p) == 1 and f.log == [("comment", "silent")])
    rc, f, p = run(fake=Fake({"silent": [("silent@2026-12-27T20:00:00Z", t - h(3))]}))
    ok("stale again after an unseen recovery (new heartbeat time): Slack", rc == 1 and len(p) == 1)

    rc, f, p = run(send=no)
    ok("Slack refused: exit 1, issue opened, send NOT recorded", rc == 1 and f.log == [("create", "silent")] and f.state["silent"] == [])
    rc, f2, p = run(fake=f)
    ok("next run after a refused Slack: sends again and records it", rc == 1 and len(p) == 1 and f2.state["silent"] != [])
    rc, f, p = run(fake=Fake({"unreadable": [("unreadable", t - h(1))]}))
    ok("unreadable alerted 1 h ago, now stale: a different problem, Slack; old issue closed",
       rc == 1 and len(p) == 1 and ("close", "unreadable") in f.log and ("create", "silent") in f.log, str(f.log))
    rc, f, p = run(fake=Fake(readable=False))
    ok("stale, alert state unreadable: Slack anyway, exit 1", rc == 1 and len(p) == 1 and f.log == [])
    rc, f, p = run(fake=Fake(writable=False))
    ok("stale, issue writes refused: Slack anyway, exit 1", rc == 1 and len(p) == 1)
    rc, f, p = run(dry=True)
    ok("dry run: exit 1, nothing written", rc == 1 and f.log == [])

    fresh = datetime(2026, 12, 28, 9, 30, tzinfo=timezone.utc)
    rc, f, p = run(now=fresh)
    ok("fresh: exit 0, no Slack, no writes", rc == 0 and p == [] and f.log == [])
    rc, f, p = run(now=fresh, fake=Fake({"silent": [(key, t - h(30))], "unset": []}))
    ok("fresh after an outage: closes both alert issues, says the mini is back once",
       rc == 0 and len(p) == 1 and "is back" in p[0] and f.log == [("close", "silent"), ("close", "unset")], str(f.log))
    rc, f, p = run(now=fresh, fake=Fake({"silent": []}), dry=True)
    ok("fresh, dry run: closes nothing", rc == 0 and f.log == [] and p == [])
    rc, f, p = run(now=fresh, fake=Fake(readable=False))
    ok("fresh, alert state unreadable: still exit 0", rc == 0 and p == [])

    rc, f, p = run(read=down)
    ok("unreadable: exit 2, Slack", rc == 2 and len(p) == 1 and f.log[0] == ("create", "unreadable"))
    rc, f, p = run(read=down, fake=Fake({"silent": [(key, t - h(1))]}))
    ok("unreadable during an outage: the silent alert issue stays open", rc == 2 and ("close", "silent") not in f.log, str(f.log))
    rc, f, p = run(fake=f)
    ok("readable again, still silent: no second Slack for the same outage; unreadable issue closed",
       rc == 1 and p == [] and ("close", "unreadable") in f.log, f"{p} {f.log}")
    rc, f, p = run(read=lambda _: {"body": '```json\n{"at": "2026-12-28T09:00:00"}\n```'})
    ok("heartbeat without a timezone: exit 3, Slack, no crash", rc == 3 and len(p) == 1)
    rc, f, p = run(read=down, fake=Fake({"unreadable": [("unreadable", t - h(1))]}))
    ok("unreadable, Slack sent 1 h ago: still exit 2 (red), no second Slack", rc == 2 and p == [])
    ok("no body: exit 3", run(read=lambda _: {"body": None})[0] == 3)
    rc, f, p = run(read=lambda _: {"body": "edited by hand"})
    ok("body without a heartbeat block: exit 3, Slack", rc == 3 and len(p) == 1 and f.log[0] == ("create", "no-heartbeat"))
    rc, f, p = run(now=t - h(27))
    ok("heartbeat a day in the future: exit 3, not a pass", rc == 3 and "future" in p[0])
    ok("heartbeat 5 min ahead (clock skew): fresh", run(now=datetime(2026, 12, 28, 8, 55, tzinfo=timezone.utc))[0] == 0)

    os.environ.pop("SLACK_WEBHOOK_URL")
    rc, f, p = run(now=fresh, send=slack)
    ok("fresh but no webhook: exit 4, alert issue opened", rc == 4 and f.log == [("create", "no-webhook")], f"{rc} {f.log}")
    ok("fresh, no webhook, dry run: exit 0", run(now=fresh, send=slack, dry=True)[0] == 0)


def selftest():
    failed, n = [0], [0]

    def ok(name, cond, detail=""):
        n[0] += 1
        if not cond:
            failed[0] += 1
            print(f"  FAIL {name} {detail}", file=sys.stderr)

    _pure_cases(ok)
    saved = {k: os.environ.get(k) for k in ("HEARTBEAT_ISSUE", "SLACK_WEBHOOK_URL")}
    out = sys.stdout
    sys.stdout = open(os.devnull, "w")
    try:
        _check_cases(ok)
    finally:
        sys.stdout.close()
        sys.stdout = out
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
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
