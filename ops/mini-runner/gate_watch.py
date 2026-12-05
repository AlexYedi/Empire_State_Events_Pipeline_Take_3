#!/usr/bin/env python3
"""gate_watch.py: tell Alex when the factory gate goes quiet (YED-561, decision 1 follow-through).

The gate fails in two ways nobody sees. Between 4 Dec 05:17Z and 5 Dec 09:35Z, 25 factory-gate runs ended in
`startup_failure` (the workflow never started) and nothing said so for 28 hours: a blocked PR looks the same as a
PR waiting for review. This watcher checks for both signs:

  1. startup_failure: any workflow run on the repo that ended `startup_failure`.
  2. missing verdict: an open, non-draft PR whose head commit has no finished `factory-verdict` check run
     GRACE_MIN minutes after the push (the push time is when GitHub created the commit's first check suite).

Modes:
  gate_watch.py check  [--state PATH] [--interval MIN] [--dry-run]
      Mini (every 15 min, run-job.sh `gate-watch`): pass --state; each finding alerts once, ever.
      Cloud (no state file): --interval MIN alerts only on findings that first became true in the last MIN
      minutes, so an hourly run reports each one once. Exit 0, or 11 on a new finding with --exit-on-find;
      12 when GitHub can't be read (on the mini that is a job failure, so alert.py opens a Linear issue).
  gate_watch.py replay --from ISO --to ISO
      Re-runs check 1 over a past window and says, for each startup failure, whether check 2 would also have
      fired on that commit. Read-only; never alerts. This is how the watcher is proved against the 4-5 Dec outage.

Alerts go to Slack from the one ESEP app: on the mini as the ESEP bot, into Alex's DM (the bot token and slack.json
in ~/Developer/esep-private, as for alert.py); in the cloud copy through that app's incoming webhook into
#esep-alerts (secret SLACK_WEBHOOK_URL), plus a line on stdout. The message carries PR numbers, branch names, run links and times only; never PR text.
Reads GitHub's public REST API with no token (the repo is public; ~6 calls a run), or GITHUB_TOKEN if set.
Stdlib only. Never prints the webhook or a token.
"""
import argparse, json, os, sys, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

REPO = os.environ.get("GATE_WATCH_REPO", "AlexYedi/Empire_State_Events_Pipeline_Take_3")
VERDICT = "factory-verdict"
GRACE_MIN = 20
MAX_LINES = 8
API = "https://api.github.com"


def env_key(name):
    v = os.environ.get(name)
    if v:
        return v
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".env")
    try:
        for line in open(path, encoding="utf-8"):
            k, _, val = line.strip().partition("=")
            if k == name:
                return val.strip().strip('"').strip("'") or None
    except OSError:
        pass
    return None


def gh(path):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "gate-watch"}
    tok = os.environ.get("GITHUB_TOKEN")
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    with urllib.request.urlopen(urllib.request.Request(API + path, headers=headers), timeout=30) as r:
        return json.load(r)


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def startup_failures(since, until):
    """Workflow runs created in [since, until) that ended startup_failure."""
    out, page = [], 1
    while page <= 10:
        q = f"/repos/{REPO}/actions/runs?per_page=100&page={page}&created={since:%Y-%m-%dT%H:%M:%SZ}..{until:%Y-%m-%dT%H:%M:%SZ}"
        runs = gh(q).get("workflow_runs", [])
        out += [r for r in runs if r.get("conclusion") == "startup_failure"]
        if len(runs) < 100:
            break
        page += 1
    return out


def push_time(sha):
    suites = gh(f"/repos/{REPO}/commits/{sha}/check-suites?per_page=100").get("check_suites", [])
    times = [ts(s["created_at"]) for s in suites if s.get("created_at")]
    if times:
        return min(times)
    return ts(gh(f"/repos/{REPO}/commits/{sha}")["commit"]["committer"]["date"])


def has_verdict(sha):
    runs = gh(f"/repos/{REPO}/commits/{sha}/check-runs?check_name={VERDICT}&per_page=20").get("check_runs", [])
    return any(r.get("status") == "completed" for r in runs)


def missing_verdicts(now):
    """[(pr, branch, sha, pushed_at, became_true_at)] for open non-draft PRs with no finished verdict."""
    out = []
    for pr in gh(f"/repos/{REPO}/pulls?state=open&per_page=100"):
        if pr.get("draft"):
            continue
        sha = pr["head"]["sha"]
        pushed = push_time(sha)
        due = pushed + timedelta(minutes=GRACE_MIN)
        if now >= due and not has_verdict(sha):
            out.append((pr["number"], pr["head"]["ref"], sha, pushed, due))
    return out


def findings(now, lookback):
    """Every current finding as (key, became_true_at, line)."""
    found = []
    for r in startup_failures(now - lookback, now + timedelta(minutes=1)):
        when = ts(r["created_at"])
        found.append((f"sf-{r['id']}", when,
                      f"• `{r['name']}` never started (startup_failure) on `{r.get('head_branch')}` at {when:%H:%MZ}: {r['html_url']}"))
    for num, ref, sha, pushed, due in missing_verdicts(now):
        mins = int((now - pushed).total_seconds() // 60)
        found.append((f"mv-{num}-{sha[:12]}", due,
                      f"• PR #{num} (`{ref}`) has no `{VERDICT}` {mins} min after its last push ({sha[:7]}): "
                      f"https://github.com/{REPO}/pull/{num}"))
    return found


def bot_dm(text):
    """On the mini: post to Alex's DM as the ESEP bot (the same app and DM as the email digests and alert.py).
    Returns None when the bot files are absent (the cloud copy), so the caller falls back to the webhook.
    Text is escaped (& < >) so a branch name can't ping or link."""
    priv = os.path.expanduser(os.environ.get("ESEP_PRIVATE") or "~/Developer/esep-private")
    try:
        conf = json.load(open(os.path.join(priv, "slack.json"), encoding="utf-8"))
        tok = open(os.path.join(priv, "slack-bot-token"), encoding="utf-8").read().strip()
    except (OSError, ValueError):
        return None
    esc = str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    data = urllib.parse.urlencode({"channel": conf["dm_channel"], "text": esc, "parse": "none",
                                   "unfurl_links": "false", "unfurl_media": "false"}).encode()
    req = urllib.request.Request("https://slack.com/api/chat.postMessage", data=data,
                                 headers={"Authorization": f"Bearer {tok}"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            out = json.load(r)
        return "Slack DM (bot)" if out.get("ok") else f"Slack bot error: {out.get('error')}"
    except Exception as e:
        return f"Slack bot send failed ({type(e).__name__})"


def slack(text, dry):
    if dry:
        return "dry run; Slack skipped"
    via_bot = bot_dm(text)          # mini: the ESEP bot's DM
    if via_bot is not None:
        return via_bot
    url = env_key("SLACK_WEBHOOK_URL")   # cloud copy: the ESEP app's incoming webhook (#esep-alerts)
    if not url:
        return "no Slack bot or SLACK_WEBHOOK_URL; stdout only"
    req = urllib.request.Request(url, data=json.dumps({"text": text}).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return f"Slack {r.status}"
    except Exception as e:
        return f"Slack send failed ({type(e).__name__})"


def load_state(path):
    try:
        return set(json.load(open(path)))
    except (OSError, ValueError):
        return set()


def check(args):
    now = datetime.now(timezone.utc)
    lookback = timedelta(hours=24) if args.state else timedelta(minutes=args.interval)
    found = findings(now, lookback)
    if args.state and not os.path.exists(args.state):   # first run: record what's already there, alert on nothing
        new = []
        print(f"gate-watch: first run, seeding {len(found)} existing finding(s) as already seen")
    elif args.state:
        seen = load_state(args.state)
        new = [f for f in found if f[0] not in seen]
    else:   # stateless: only what became true inside this run's interval
        new = [f for f in found if f[1] > now - timedelta(minutes=args.interval)]
    print(f"gate-watch {now:%Y-%m-%dT%H:%MZ}: {len(found)} current finding(s), {len(new)} new")
    if new:
        text = (f"*Factory gate watch* ({REPO.split('/')[1]}): {len(new)} new\n" + "\n".join(f[2] for f in new[:MAX_LINES]) +
                (f"\n• and {len(new) - MAX_LINES} more (full list in the runner log)" if len(new) > MAX_LINES else "") +
                "\nRunbook: `.claude/references/factory-merge-tiers.md`. A startup_failure usually means the "
                "reusable workflow ref or its permissions broke; re-run once, then check alex-factory.")
        print("\n".join(f[2] for f in new))   # the full list stays in the runner log
        print(f"ALERT -> {slack(text, args.dry_run)}")
    if args.state and not args.dry_run:
        os.makedirs(os.path.dirname(args.state) or ".", exist_ok=True)
        keep = load_state(args.state) | {f[0] for f in found}
        json.dump(sorted(keep)[-2000:], open(args.state, "w"))
    return 11 if (new and args.exit_on_find) else 0


def replay(args):
    since, until = ts(args.frm), ts(args.to)
    sfs = startup_failures(since, until)
    print(f"replay {since:%Y-%m-%dT%H:%MZ}..{until:%Y-%m-%dT%H:%MZ}: {len(sfs)} startup_failure run(s)")
    first = None
    for r in sorted(sfs, key=lambda r: r["created_at"]):
        v = has_verdict(r["head_sha"])
        first = first or r["created_at"]
        print(f"  {r['created_at']}  {r['name']:<14} {r.get('head_branch')}  "
              f"check1=ALERT  check2={'no (verdict exists)' if v else 'ALERT (no verdict on ' + r['head_sha'][:7] + ')'}")
    if first:
        print(f"first alert would have fired within 15 min of {first} (mini cadence)")
    return 0


def main():
    p = argparse.ArgumentParser(description="Watch the factory gate for startup failures and missing verdicts.")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--state", help="file of findings already alerted (mini); omit for stateless cloud mode")
    c.add_argument("--interval", type=int, default=60, help="minutes between runs, for stateless mode")
    c.add_argument("--dry-run", action="store_true")
    c.add_argument("--exit-on-find", action="store_true",
                   help="exit 11 on a new finding (cloud: GitHub then emails a failed run). The mini leaves it off: "
                        "Slack is the alert there, and a nonzero exit would also open a Linear issue via alert.py")
    r = sub.add_parser("replay")
    r.add_argument("--from", dest="frm", required=True)
    r.add_argument("--to", required=True)
    args = p.parse_args()
    try:
        return check(args) if args.cmd == "check" else replay(args)
    except urllib.error.HTTPError as e:
        print(f"FAIL: GitHub API {e.code} on a read ({e.reason}); the watcher could not see the gate")
        return 12
    except urllib.error.URLError as e:
        print(f"FAIL: GitHub unreachable ({e.reason})")
        return 12


if __name__ == "__main__":
    sys.exit(main())
