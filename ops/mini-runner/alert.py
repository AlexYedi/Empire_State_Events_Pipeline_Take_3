#!/usr/bin/env python3
"""alert.py — tell Alex when a scheduled mini job fails or the mini's Claude login is about to expire.

Called by run-job.sh at the end of every job, whatever its result:
    alert.py job  <job> <exit-code|skip> <log-path>   (nonzero alerts; 0 closes the job's issue; skip = no result)
    alert.py login                       (checks `claude auth status`; alerts when the login expires within 5 days)
    alert.py --selftest                  (offline checks against a fake Linear)
Set ALERT_DRY_RUN=1 to test: no Linear, no Slack, no state written (the key may also be in the shell environment).

Channel: a Linear issue in EMPIRE-STATE (Linear keeps system alerts, YED-583) when LINEAR_API_KEY is in this
checkout's .env, a copy to Alex's Slack DM from the ESEP bot when ~/Developer/esep-private/slack.json and the bot token
exist (YED-584, ADR-19), plus a macOS notification and a line in ~/Library/Logs/esep-runner/ALERTS.txt either way.

One file per job, .alerts/job-<job>.json, means "this job is failing" and names its Linear issue (YED-680). A job that
keeps failing alerts once per local day, each later day as a comment on the same issue. The first success closes the
issue and removes the file, so a new failure alerts again, even on the same day. A success with no file costs nothing.

The issue body carries the last lines of the job's own log. Runner logs hold run metadata only (the sweep never
echoes page-derived text; see theme-sweep.sh), so nothing from the open web is forwarded. Stdlib only. Never prints
the key. Never fails the job: every error here is caught and logged.
"""
import json, os, subprocess, sys, urllib.parse, urllib.request
import contextlib
import fcntl
import functools
import io
import tempfile
import threading
from datetime import date, datetime, timezone
from unittest import mock

TEAM_ID = "816e0384-53f0-4159-a844-c8ee5d4b3067"   # Linear EMPIRE-STATE (YED)
STATE = os.path.expanduser("~/Library/Logs/esep-runner/.alerts")
LEDGER = os.path.expanduser("~/Library/Logs/esep-runner/ALERTS.txt")
LOGIN_WARN_DAYS = 5
OPEN_TYPES = ("triage", "backlog", "unstarted", "started")   # the rest (completed, canceled, duplicate) are closed


def env_key(name):
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".env")
    try:
        for line in open(path, encoding="utf-8"):
            k, _, v = line.strip().partition("=")
            if k == name:
                return v.strip().strip('"').strip("'") or None
    except OSError:
        pass
    return os.environ.get(name) or None


def once_today(tag):
    """True the first time `tag` is seen today; records it."""
    os.makedirs(STATE, exist_ok=True)
    marker = os.path.join(STATE, f"{date.today().isoformat()}-{tag}")
    if os.path.exists(marker):
        return False
    if not os.environ.get("ALERT_DRY_RUN"):
        open(marker, "w").close()
    return True


def gql(query, variables, key):
    """The one Linear transport. Returns `data`; raises RuntimeError when Linear answers with errors."""
    data = json.dumps({"query": query, "variables": variables}).encode()
    req = urllib.request.Request("https://api.linear.app/graphql", data=data,
                                 headers={"Content-Type": "application/json", "Authorization": key})
    with urllib.request.urlopen(req, timeout=20) as r:
        out = json.load(r)
    if out.get("errors") or not out.get("data"):
        raise RuntimeError(str(out.get("errors"))[:200])
    return out["data"]


def issue_is_open(issue_id, key):
    """False when the issue is closed in any way, including as a duplicate, or no longer exists."""
    q = "query($f: IssueFilter) { issues(filter: $f, first: 1) { nodes { state { type } } } }"
    nodes = gql(q, {"f": {"id": {"eq": issue_id}}}, key)["issues"]["nodes"]
    return bool(nodes) and nodes[0]["state"]["type"] in OPEN_TYPES


def add_comment(issue_id, body, key):
    q = "mutation($i: CommentCreateInput!) { commentCreate(input: $i) { success } }"
    if not gql(q, {"i": {"issueId": issue_id, "body": body}}, key)["commentCreate"]["success"]:
        raise RuntimeError("commentCreate failed")


def close_issue(issue_id, key):
    q = 'query($t: String!) { team(id: $t) { states(filter: {type: {eq: "completed"}}) { nodes { id position } } } }'
    states = gql(q, {"t": TEAM_ID}, key)["team"]["states"]["nodes"]
    done = min(states, key=lambda s: s["position"])
    q = "mutation($id: String!, $i: IssueUpdateInput!) { issueUpdate(id: $id, input: $i) { success } }"
    if not gql(q, {"id": issue_id, "i": {"stateId": done["id"]}}, key)["issueUpdate"]["success"]:
        raise RuntimeError("issueUpdate failed")


def linear_issue(title, body, rec=None, save=None):
    """Create an issue. With a job's record, comment on its issue while that is open; else create and save the new id."""
    if os.environ.get("ALERT_DRY_RUN"):
        return "dry run; Linear skipped"
    key = env_key("LINEAR_API_KEY")
    if not key:
        return "no LINEAR_API_KEY in .env; local alert only"
    try:
        if rec and rec.get("issue_id") and issue_is_open(rec["issue_id"], key):
            add_comment(rec["issue_id"], body, key)
            return f"Linear {rec['identifier']} (comment)"
        q = "mutation($i: IssueCreateInput!) { issueCreate(input: $i) { success issue { id identifier } } }"
        out = gql(q, {"i": {"teamId": TEAM_ID, "title": title, "description": body, "priority": 2}}, key)
    except RuntimeError as e:
        return f"Linear error: {e}"
    iss = ((out.get("issueCreate") or {}).get("issue") or {})
    if not iss.get("identifier"):
        return "Linear error: no issue returned"
    if save:
        save(dict(rec or {}, issue_id=iss["id"], identifier=iss["identifier"]))
    return f"Linear {iss['identifier']}"


def record_path(job):
    return os.path.join(STATE, f"job-{job}.json")


def load_record(job):
    """The job's open failure, or None. An unreadable file still means "failing", just with no issue known."""
    try:
        with open(record_path(job), encoding="utf-8") as f:
            rec = json.load(f)
        return rec if isinstance(rec, dict) else {}
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return {}


def save_record(job, rec):
    if os.environ.get("ALERT_DRY_RUN"):
        return
    tmp = record_path(job) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rec, f)
    os.replace(tmp, record_path(job))


@contextlib.contextmanager
def job_lock(job):
    """One alert at a time per job: /freshen and the hourly sync can end together."""
    os.makedirs(STATE, exist_ok=True)
    with open(os.path.join(STATE, f"job-{job}.lock"), "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def job_recovered(job, rec):
    """Close the failure's issue, then forget it. Any error keeps the record, so the next success tries again."""
    if os.environ.get("ALERT_DRY_RUN"):
        print(f"RECOVERED: {job} -> dry run; nothing changed")
        return
    where = "no Linear issue was opened"
    if rec.get("issue_id"):
        key = env_key("LINEAR_API_KEY")
        if not key:
            print(f"RECOVERED: {job} -> no LINEAR_API_KEY in .env; {rec['identifier']} left open")
            return
        where = f"Linear {rec['identifier']} was already closed"
        if issue_is_open(rec["issue_id"], key):
            close_issue(rec["issue_id"], key)
            where = f"Linear {rec['identifier']} closed"
            try:
                add_comment(rec["issue_id"], f"{job} succeeded at {datetime.now(timezone.utc):%Y-%m-%d %H:%MZ}", key)
            except Exception as e:   # closed is what matters; a retry would find it closed and never comment
                where += f" (comment failed: {type(e).__name__})"
    os.remove(record_path(job))
    print(f"RECOVERED: {job} -> {where}")


def slack_dm(title, body):
    """Copy the alert to the bot's DM with Alex. Text is escaped (& < >) so a log line can't ping or link."""
    if os.environ.get("ALERT_DRY_RUN"):
        return "dry run; Slack skipped"
    priv = os.path.expanduser(os.environ.get("ESEP_PRIVATE") or "~/Developer/esep-private")
    try:
        conf = json.load(open(os.path.join(priv, "slack.json"), encoding="utf-8"))
        tok = open(os.path.join(priv, "slack-bot-token"), encoding="utf-8").read().strip()
    except (OSError, ValueError):
        return "no Slack bot configured"
    esc = lambda t: str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    data = urllib.parse.urlencode({"channel": conf["dm_channel"], "text": f":rotating_light: *{esc(title)}*\n{esc(body[:3000])}",
                                   "parse": "none", "unfurl_links": "false", "unfurl_media": "false"}).encode()
    req = urllib.request.Request("https://slack.com/api/chat.postMessage", data=data,
                                 headers={"Authorization": f"Bearer {tok}"})
    with urllib.request.urlopen(req, timeout=20) as r:
        out = json.load(r)
    return "Slack DM" if out.get("ok") else f"Slack error: {out.get('error')}"


def notify(title, body, rec=None, save=None):
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    with open(LEDGER, "a", encoding="utf-8") as f:
        f.write(f"{stamp}  {title}\n")
    try:
        subprocess.run(["osascript", "-e", f'display notification {json.dumps(body[:200])} with title {json.dumps(title[:80])}'],
                       timeout=10, capture_output=True)
    except Exception:
        pass
    try:
        where = linear_issue(title, body, rec, save)
    except Exception as e:
        where = f"Linear send failed ({type(e).__name__})"
    try:
        where += f" + {slack_dm(title, body)}"
    except Exception as e:
        where += f" + Slack send failed ({type(e).__name__})"
    print(f"ALERT: {title} -> {where}")


def job_alert(job, rc, log):
    if rc == "skip" or (job == "sync" and rc == "255"):   # 255 = laptop asleep; the next hour retries
        return   # no result: neither a failure nor proof that an earlier one is over
    if rc == "0" and load_record(job) is None:
        return
    with job_lock(job):
        rec = load_record(job)
        if rc != "0":
            job_failed(job, rc, log, rec or {})
        elif rec is not None:
            job_recovered(job, rec)


def job_failed(job, rc, log, rec):
    today = date.today().isoformat()
    repeat = rec.get("day") == today
    if repeat and rec.get("issue_id"):
        print(f"ALERT suppressed: {job} already alerted today ({rec['identifier']})")
        return
    try:
        tail = "".join(open(log, encoding="utf-8", errors="replace").readlines()[-15:])
    except OSError:
        tail = "(log unreadable)"
    title = f"Mini runner: {job} failed (exit {rc})"
    body = (f"The scheduled `{job}` job on esep-mini exited {rc} at {datetime.now(timezone.utc):%Y-%m-%d %H:%MZ}.\n\n"
            f"Log on the mini: `{log}`\n\n```\n{tail}\n```\n\n"
            f"Runbook: `.claude/references/mini-runner.md`. This issue closes itself on the next successful run.")
    rec = dict(rec, day=today)
    save_record(job, rec)
    save = functools.partial(save_record, job)
    if repeat:   # alerted today, but Linear was down: only the issue is still owed
        print(f"ALERT: {title} -> {linear_issue(title, body, rec, save)} (Slack was tried earlier today)")
    else:
        notify(title, body, rec, save)


TOKEN_WARN_DAYS = 14


def login_alert():
    # YED-441: with a long-lived token the keychain login no longer matters, and checking it would alert forever.
    # Auth failures still surface as job failures. Warn before the token's recorded expiry, if one is recorded.
    if os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"):
        exp = os.environ.get("CLAUDE_TOKEN_EXPIRES", "")
        try:
            days = (date.fromisoformat(exp) - date.today()).days
        except ValueError:
            print("login check: long-lived token in use (no CLAUDE_TOKEN_EXPIRES recorded)")
            return
        if days > TOKEN_WARN_DAYS:
            print(f"login check: long-lived token, expires {exp} ({days} days)")
            return
        if not once_today("login"):
            return
        notify(f"Mini runner: Claude token expires in {days} days ({exp})",
               f"The long-lived Claude token on esep-mini expires {exp}. Run `claude setup-token` (over `ssh esep-mini` is "
               "fine), replace CLAUDE_CODE_OAUTH_TOKEN and CLAUDE_TOKEN_EXPIRES in the runner .env, then kick the smoke job.")
        return
    try:
        out = subprocess.run(["claude", "auth", "status"], capture_output=True, text=True, timeout=30).stdout
        st = json.loads(out)
    except Exception as e:
        st = {"loggedIn": False, "_err": type(e).__name__}
    exp = st.get("loginExpiresAt")
    if st.get("loggedIn") and exp:
        days = (datetime.fromisoformat(exp.replace("Z", "+00:00")) - datetime.now(timezone.utc)).total_seconds() / 86400
        if days > LOGIN_WARN_DAYS:
            return
        msg = f"expires in {days:.1f} days ({exp[:10]})"
    else:
        msg = "is logged out" + (f" ({st['_err']})" if st.get("_err") else "")
    if not once_today("login"):
        return
    notify(f"Mini runner: Claude login {msg}",
           f"The Claude Code login on esep-mini {msg}. Scheduled model jobs (sweep, smoke) fail without it.\n\n"
           "Durable fix (YED-441): `ssh esep-mini`, run `claude setup-token`, put the token in the runner .env as "
           "CLAUDE_CODE_OAUTH_TOKEN (plus CLAUDE_TOKEN_EXPIRES=YYYY-MM-DD). Stopgap: Screen Share in, run `claude` and `/login`.")


class FakeLinear:
    """In-memory stand-in for gql(), used by selftest. `down` names operations that fail."""

    def __init__(self):
        self.types = {}      # issue id -> state type
        self.comments = []   # (issue id, body)
        self.calls = 0
        self.down = ()

    def __call__(self, query, variables, key):
        self.calls += 1
        op = next(o for o in ("issueCreate", "commentCreate", "issueUpdate", "states(", "issues(") if o in query)
        if op in self.down:
            raise RuntimeError(f"{op} down")
        if op == "issueCreate":
            new = f"u{len(self.types) + 1}"
            self.types[new] = "backlog"
            return {"issueCreate": {"success": True, "issue": {"id": new, "identifier": f"YED-{new}"}}}
        if op == "commentCreate":
            self.comments.append((variables["i"]["issueId"], variables["i"]["body"]))
            return {"commentCreate": {"success": True}}
        if op == "issueUpdate":
            self.types[variables["id"]] = {"done": "completed"}[variables["i"]["stateId"]]
            return {"issueUpdate": {"success": True}}
        if op == "states(":
            return {"team": {"states": {"nodes": [{"id": "later", "position": 5}, {"id": "done", "position": 3}]}}}
        kind = self.types.get(variables["f"]["id"]["eq"])
        return {"issues": {"nodes": [{"state": {"type": kind}}] if kind else []}}


def backdate(job):
    """Make the stored failure look like yesterday's."""
    save_record(job, dict(load_record(job), day="2000-01-01"))


def case_fail_then_succeed(lin, slack, log):
    job_alert("sweep", "2", log)
    job_alert("sweep", "0", log)
    return (lin.types == {"u1": "completed"} and len(lin.comments) == 1 and slack.call_count == 1
            and lin.comments[0][1].startswith("sweep succeeded at ") and load_record("sweep") is None)


def case_fails_again_same_day(lin, slack, log):
    for rc in ("2", "0", "2"):
        job_alert("sweep", rc, log)
    return lin.types == {"u1": "completed", "u2": "backlog"} and slack.call_count == 2


def case_keeps_failing(lin, slack, log):
    job_alert("sweep", "2", log)
    job_alert("sweep", "2", log)
    once = slack.call_count == 1 and not lin.comments
    backdate("sweep")
    job_alert("sweep", "3", log)
    return (once and len(lin.types) == 1 and slack.call_count == 2 and len(lin.comments) == 1
            and "exited 3" in lin.comments[0][1] and "last log line" in lin.comments[0][1])


def case_closed_issue_not_reused(lin, slack, log):
    """1 Jan 2027: a failure was posted on a closed duplicate, where nobody would see it."""
    ok = True
    for kind in ("completed", "canceled", "duplicate", None):
        job_alert("sweep", "2", log)
        old = load_record("sweep")["issue_id"]
        lin.types[old] = kind
        backdate("sweep")
        job_alert("sweep", "2", log)
        ok = ok and load_record("sweep")["issue_id"] != old and not lin.comments
        os.remove(record_path("sweep"))
    return ok


def case_linear_down_at_create(lin, slack, log):
    lin.down = ("issueCreate",)
    job_alert("sweep", "2", log)
    lin.down = ()
    job_alert("sweep", "2", log)
    job_alert("sweep", "2", log)
    return len(lin.types) == 1 and slack.call_count == 1 and load_record("sweep")["issue_id"] == "u1"


def case_state_unreadable(lin, slack, log):
    job_alert("sweep", "2", log)
    backdate("sweep")
    lin.down = ("issues(",)
    job_alert("sweep", "2", log)
    return len(lin.types) == 1 and not lin.comments and slack.call_count == 2


def case_linear_down_at_recovery(lin, slack, log):
    job_alert("sweep", "2", log)
    lin.down = ("issueUpdate",)
    with contextlib.suppress(RuntimeError):   # main() catches it
        job_alert("sweep", "0", log)
    kept = load_record("sweep") is not None and not lin.comments
    lin.down = ("commentCreate",)
    job_alert("sweep", "0", log)
    return kept and lin.types == {"u1": "completed"} and load_record("sweep") is None


def case_recovery_without_issue(lin, slack, log):
    lin.down = ("issueCreate",)
    job_alert("sweep", "2", log)
    before = lin.calls
    job_alert("sweep", "0", log)
    return load_record("sweep") is None and lin.calls == before


def case_plain_success(lin, slack, log):
    job_alert("sweep", "0", log)
    return lin.calls == 0 and not os.path.exists(STATE)


def case_no_result(lin, slack, log):
    job_alert("sync", "9", log)
    before = (load_record("sync"), lin.calls)
    job_alert("sync", "skip", log)
    job_alert("sync", "255", log)
    return (load_record("sync"), lin.calls) == before and lin.types == {"u1": "backlog"}


def case_two_at_once(lin, slack, log):
    threads = [threading.Thread(target=job_alert, args=("sync", "9", log)) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return len(lin.types) == 1 and slack.call_count == 1


def case_damaged_record(lin, slack, log):
    os.makedirs(STATE)
    for rc in ("2", "0"):
        with open(record_path("sweep"), "w", encoding="utf-8") as f:
            f.write("{not json")
        job_alert("sweep", rc, log)
    return len(lin.types) == 1 and load_record("sweep") is None


def case_dry_run(lin, slack, log):
    job_alert("sweep", "2", log)
    before = (load_record("sweep"), lin.calls)
    with mock.patch.dict(os.environ, {"ALERT_DRY_RUN": "1"}):
        job_alert("sweep", "0", log)
        job_alert("other", "2", log)
    return (load_record("sweep"), lin.calls) == before and load_record("other") is None


CASES = [("fail then succeed: one issue, closed, one comment", case_fail_then_succeed),
         ("fails again the same day after recovering: alerts again, new issue", case_fails_again_same_day),
         ("keeps failing: one alert a day, next day is a comment", case_keeps_failing),
         ("a closed, duplicate or deleted issue is never commented on", case_closed_issue_not_reused),
         ("Linear down at create: the next failure creates it, no second Slack", case_linear_down_at_create),
         ("issue state unreadable: Slack only, no duplicate issue", case_state_unreadable),
         ("Linear down at recovery: the next success closes it", case_linear_down_at_recovery),
         ("recovery with no issue on record makes no call", case_recovery_without_issue),
         ("success with nothing open makes no call and writes nothing", case_plain_success),
         ("skip and a sleeping laptop change nothing", case_no_result),
         ("four failures at once open one issue", case_two_at_once),
         ("a damaged record still alerts and still clears", case_damaged_record),
         ("ALERT_DRY_RUN=1 makes no call and changes no state", case_dry_run)]


def selftest():
    """Runs every case with a temp state dir and no real key, notification or network. Returns the exit code."""
    failed = 0
    for name, case in CASES:
        with tempfile.TemporaryDirectory() as tmp:
            log = os.path.join(tmp, "job.log")
            with open(log, "w", encoding="utf-8") as f:
                f.write("last log line\n")
            lin, slack = FakeLinear(), mock.Mock(return_value="Slack DM")
            fakes = mock.patch.multiple(
                sys.modules[__name__], STATE=os.path.join(tmp, "state"), LEDGER=os.path.join(tmp, "ALERTS.txt"),
                env_key=mock.Mock(return_value="fake"), slack_dm=slack, gql=lin)
            out = io.StringIO()
            try:
                with fakes, mock.patch.dict(os.environ), mock.patch("subprocess.run"), contextlib.redirect_stdout(out):
                    os.environ.pop("ALERT_DRY_RUN", None)
                    ok = case(lin, slack, log)
            except Exception as e:
                print(f"error in case: {type(e).__name__}: {e}")
                ok = False
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
        failed += not ok
    return 1 if failed else 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--selftest"]:   # outside the catch-all below: a broken selftest must exit nonzero
        sys.exit(selftest())
    try:
        if len(sys.argv) >= 5 and sys.argv[1] == "job":
            job_alert(sys.argv[2], sys.argv[3], sys.argv[4])
        elif len(sys.argv) >= 2 and sys.argv[1] == "login":
            login_alert()
        else:
            print(__doc__.split("\n\n")[1]); sys.exit(64)
    except Exception as e:   # an alert must never fail the job
        print(f"ALERT error ({type(e).__name__}); job result unchanged")
