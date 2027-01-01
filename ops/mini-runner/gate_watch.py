#!/usr/bin/env python3
"""gate_watch.py: tell Alex when the factory gate goes quiet (YED-561, decision 1 follow-through).

The gate fails in two ways nobody sees. Between 4 Dec 05:17Z and 5 Dec 09:35Z, 25 factory-gate runs ended in
`startup_failure` (the workflow never started) and nothing said so for 28 hours: a blocked PR looks the same as a
PR waiting for review. This watcher checks for both signs:

  1. startup_failure: any workflow run on the repo that ended `startup_failure`.
  2. missing verdict: an open, non-draft PR whose head commit has no finished `factory-verdict` check run
     GRACE_MIN minutes after the push (the push time is when GitHub created the commit's first check suite).
  3. silent override (YED-563 gate ruling, 18 Dec): a PR merged while its head commit's latest `factory-verdict`
     said BLOCK, with no PR comment starting `override:` (a reason, or the YED issue that follows it up) within
     OVERRIDE_GRACE_MIN of the merge. The read-out found 3 real bugs merged over blocks with no follow-up for
     1-3 weeks; the fix is a one-line reason per override, not a stricter gate.

Every check runs on each repo in GATE_WATCH_REPOS (comma-separated owner/name; default ESEP and alex-factory). YED-644:
alex-factory's own gate was in startup_failure 6-20 Dec and nothing said so, because this watcher only read ESEP.
Finding keys carry the repo (`<repo>:sf-...`), so state never collides; a repo seen for the first time is seeded
silently, like a first run.

Modes:
  gate_watch.py check  [--state PATH] [--interval MIN] [--dry-run]
      Mini (every 15 min, run-job.sh `gate-watch`): pass --state; each finding alerts once, ever.
      Cloud (no state file): --interval MIN alerts only on findings that first became true in the last MIN
      minutes, so an hourly run reports each one once. In GitHub Actions the window widens to the time since the
      previous gate-watch.yml run (at most 24 h), so a late schedule hides nothing (YED-676).
      Exit 0, or 11 on a new finding with --exit-on-find;
      12 when GitHub can't be read (on the mini that is a job failure, so alert.py opens a Linear issue).
  gate_watch.py selftest
      Offline fixtures: check 3's window rules, plus all three checks on every watched repo (a fake GitHub).
  gate_watch.py replay --from ISO --to ISO
      Re-runs check 1 over a past window and says, for each startup failure, whether check 2 would also have
      fired on that commit. Read-only; never alerts. This is how the watcher is proved against the 4-5 Dec outage.

Alerts go to Slack through an incoming webhook (SLACK_WEBHOOK_URL in this checkout's .env or the environment),
plus a line on stdout. The message carries PR numbers, branch names, run links and times only; never PR text.
Reads GitHub's public REST API with no token (the repo is public; ~6 calls a run), or GITHUB_TOKEN if set.
Facts about a commit that can't change (push time, a finished verdict) are cached in GATE_WATCH_CACHE (default
~/Library/Caches/esep/gate-watch.json) so they are read once (YED-657).
Stdlib only. Never prints the webhook or a token.
"""
import argparse, contextlib, io, json, os, sys, tempfile, time, urllib.error, urllib.request
from datetime import datetime, timedelta, timezone

ESEP = "AlexYedi/Empire_State_Events_Pipeline_Take_3"
REPOS = [r.strip() for r in os.environ.get(
    "GATE_WATCH_REPOS", os.environ.get("GATE_WATCH_REPO", f"{ESEP},AlexYedi/alex-factory")).split(",") if r.strip()]
VERDICT = "factory-verdict"
GRACE_MIN = 20
OVERRIDE_GRACE_MIN = 60
OVERRIDE_WINDOW_MIN = 180   # mini: merges this far back past the grace are re-checked each run (bounded API calls)
MAX_LINES = 8
API = "https://api.github.com"
RETRY_PAUSE_S = 5
CACHE_MAX = 500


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


CALLS = [0]   # GitHub reads this run; logged, because the mini reads unauthenticated (60 an hour per IP)


def gh(path, retries=1):
    """One GitHub read. A 5xx is retried once after a short pause: 3 of the mini's 5 exit-12 runs in 13-20 Dec were
    one-off 502/503/504s (YED-645). GITHUB_TOKEN comes from the environment or this checkout's .env; without one
    the read is unauthenticated (60 an hour per IP, shared with every machine on the same network)."""
    CALLS[0] += 1
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "gate-watch"}
    tok = env_key("GITHUB_TOKEN")
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    try:
        with urllib.request.urlopen(urllib.request.Request(API + path, headers=headers), timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code >= 500 and retries > 0:
            time.sleep(RETRY_PAUSE_S)
            return gh(path, retries - 1)
        raise


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def startup_failures(repo, since, until):
    """Workflow runs created in [since, until) that ended startup_failure."""
    out, page = [], 1
    while page <= 10:
        q = f"/repos/{repo}/actions/runs?per_page=100&page={page}&created={since:%Y-%m-%dT%H:%M:%SZ}..{until:%Y-%m-%dT%H:%M:%SZ}"
        runs = gh(q).get("workflow_runs", [])
        out += [r for r in runs if r.get("conclusion") == "startup_failure"]
        if len(runs) < 100:
            break
        page += 1
    return out


def push_time(repo, sha):
    """(pushed_at, final). The commit-date fallback is not final: a check suite created later replaces it."""
    suites = gh(f"/repos/{repo}/commits/{sha}/check-suites?per_page=100").get("check_suites", [])
    times = [ts(s["created_at"]) for s in suites if s.get("created_at")]
    if times:
        return min(times), True
    return ts(gh(f"/repos/{repo}/commits/{sha}")["commit"]["committer"]["date"]), False


def has_verdict(repo, sha):
    runs = gh(f"/repos/{repo}/commits/{sha}/check-runs?check_name={VERDICT}&per_page=20").get("check_runs", [])
    return any(r.get("status") == "completed" for r in runs)


def cache_path():
    return os.environ.get("GATE_WATCH_CACHE") or os.path.expanduser("~/Library/Caches/esep/gate-watch.json")


def load_cache():
    """{`<repo>@<sha>`: facts}, oldest first. A missing or unreadable file is an empty cache."""
    try:
        with open(cache_path(), encoding="utf-8") as f:
            data = json.load(f)
        for entry in data.values():
            if "pushed_at" in entry:
                ts(entry["pushed_at"])
        return data
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


def save_cache(cache):
    """Write the newest CACHE_MAX entries. A failed write costs extra reads next run, never the run itself."""
    path = cache_path()
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(dict(list(cache.items())[-CACHE_MAX:]), f)
        os.replace(path + ".tmp", path)
    except OSError as e:
        print(f"gate-watch: cache not saved ({type(e).__name__})")


def missing_verdicts(repo, now):
    """[(pr, branch, sha, pushed_at, became_true_at)] for open non-draft PRs with no finished verdict."""
    out = []
    cache = load_cache()
    changed = False
    try:
        for pr in gh(f"/repos/{repo}/pulls?state=open&per_page=100"):
            if pr.get("draft"):
                continue
            sha = pr["head"]["sha"]
            key = f"{repo}@{sha}"
            entry = cache.get(key, {})
            if entry.get("verdict_done"):
                continue
            if "pushed_at" in entry:
                pushed = ts(entry["pushed_at"])
            else:
                pushed, final = push_time(repo, sha)
                if final:
                    entry = cache[key] = {"pushed_at": pushed.isoformat()}
                    changed = True
            due = pushed + timedelta(minutes=GRACE_MIN)
            if now < due:
                continue
            if has_verdict(repo, sha):
                cache[key] = {**entry, "verdict_done": True}
                changed = True
            else:
                out.append((pr["number"], pr["head"]["ref"], sha, pushed, due))
    finally:   # keep what was learned even if a later read fails (rate limit)
        if changed:
            save_cache(cache)
    return out


def latest_verdict(repo, sha):
    runs = gh(f"/repos/{repo}/commits/{sha}/check-runs?check_name={VERDICT}&per_page=20").get("check_runs", [])
    done = [r for r in runs if r.get("status") == "completed" and r.get("completed_at")]
    return max(done, key=lambda r: r["completed_at"]).get("output", {}).get("title") if done else None


def has_override(repo, num):
    comments = gh(f"/repos/{repo}/issues/{num}/comments?per_page=100")
    return any((c.get("body") or "").lstrip().lower().startswith("override:") for c in comments)


def silent_overrides(repo, now, window, pulls=None, verdict=None, override=None):
    """[(pr, branch, merged_at, became_true_at)]: merged over a BLOCK verdict with no `override:` comment.
    Only merges in [now - grace - window, now - grace] are read, so each run makes a bounded number of calls."""
    verdict = verdict or (lambda sha: latest_verdict(repo, sha))
    override = override or (lambda num: has_override(repo, num))
    grace = timedelta(minutes=OVERRIDE_GRACE_MIN)
    lo, hi = now - grace - window, now - grace
    if pulls is None:
        pulls = gh(f"/repos/{repo}/pulls?state=closed&sort=updated&direction=desc&per_page=50")
    out = []
    for pr in pulls:
        if not pr.get("merged_at"):
            continue
        merged = ts(pr["merged_at"])
        if not (lo <= merged <= hi):
            continue
        if verdict(pr["head"]["sha"]) == "BLOCK" and not override(pr["number"]):
            out.append((pr["number"], pr["head"]["ref"], merged, merged + grace))
    return out


def findings(now, lookback, repos=None, override_window=None):
    """Every current finding on every watched repo as (key, became_true_at, line); keys are `<repo>:<finding>`."""
    found = []
    for repo in repos or REPOS:
        found += [(f"{repo}:{k}", when, line)
                  for k, when, line in repo_findings(repo, now, lookback, override_window)]
    return found


def repo_findings(repo, now, lookback, override_window=None):
    name = repo.split("/")[-1]
    found = []
    for r in startup_failures(repo, now - lookback, now + timedelta(minutes=1)):
        when = ts(r["created_at"])
        found.append((f"sf-{r['id']}", when,
                      f"• {name}: `{r['name']}` never started (startup_failure) on `{r.get('head_branch')}` at {when:%H:%MZ}: {r['html_url']}"))
    for num, ref, sha, pushed, due in missing_verdicts(repo, now):
        mins = int((now - pushed).total_seconds() // 60)
        found.append((f"mv-{num}-{sha[:12]}", due,
                      f"• {name} PR #{num} (`{ref}`) has no `{VERDICT}` {mins} min after its last push ({sha[:7]}): "
                      f"https://github.com/{repo}/pull/{num}"))
    window = override_window or (
        timedelta(minutes=OVERRIDE_WINDOW_MIN) if lookback >= timedelta(hours=24) else lookback)
    for num, ref, merged, due in silent_overrides(repo, now, window):
        found.append((f"ov-{num}", due,
                      f"• {name} PR #{num} (`{ref}`) was merged at {merged:%m-%d %H:%MZ} over a BLOCK verdict with no "
                      f"`override:` comment. Add one line: `override: <why the finding is wrong, or YED-n>`: "
                      f"https://github.com/{repo}/pull/{num}"))
    return found


def selftest(_args=None):
    now = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
    def pr(n, merged_min_ago, sha):
        m = None if merged_min_ago is None else (now - timedelta(minutes=merged_min_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
        return {"number": n, "merged_at": m, "head": {"sha": sha, "ref": f"b{n}"}}
    pulls = [pr(1, 90, "block"), pr(2, 90, "pass"), pr(3, 90, "block"), pr(4, 30, "block"),
             pr(5, 600, "block"), pr(6, None, "block"), pr(7, 90, "none")]
    verdicts = {"block": "BLOCK", "pass": "PASS", "none": None}
    got = {n for n, *_ in silent_overrides(ESEP, now, timedelta(minutes=OVERRIDE_WINDOW_MIN), pulls,
                                           verdict=verdicts.get, override=lambda n: n == 3)}
    cases = [("merged over BLOCK, no override comment -> finding", 1 in got),
             ("merged on PASS -> none", 2 not in got),
             ("override: comment present -> none", 3 not in got),
             ("inside the grace period -> not yet", 4 not in got),
             ("older than the window -> not re-read", 5 not in got),
             ("closed unmerged -> none", 6 not in got),
             ("no verdict on the commit -> none (check 2's job)", 7 not in got)]
    saved = os.environ.get("GATE_WATCH_CACHE")
    with tempfile.TemporaryDirectory() as tmp:   # never touch the real cache
        os.environ["GATE_WATCH_CACHE"] = os.path.join(tmp, "new-folder", "gate-watch.json")
        try:
            cases += multi_repo_cases(now)
            cases += window_cases()
            cases += cache_cases(now)
        finally:
            if saved is None:
                os.environ.pop("GATE_WATCH_CACHE", None)
            else:
                os.environ["GATE_WATCH_CACHE"] = saved
    for name, ok in cases:
        print(("  ok   " if ok else "  FAIL ") + name)
    bad = sum(not ok for _, ok in cases)
    print(f"selftest: {'PASS' if not bad else 'FAIL'} ({len(cases) - bad}/{len(cases)})")
    return 1 if bad else 0


def fake_github(now, repos):
    """A GitHub stand-in for the selftest: on every repo, one startup_failure run, one open PR with no verdict
    past the grace period, and one PR merged over BLOCK with no override comment."""
    def iso(d):
        return d.strftime("%Y-%m-%dT%H:%M:%SZ")

    def gh_fake(path):
        repo = next(r for r in repos if path.startswith(f"/repos/{r}/"))
        rest = path[len(f"/repos/{repo}/"):]
        n = repos.index(repo)
        if rest.startswith("actions/runs"):
            return {"workflow_runs": [{"id": 100 + n, "conclusion": "startup_failure", "name": "factory-gate",
                                       "head_branch": "b", "created_at": iso(now - timedelta(minutes=5)),
                                       "html_url": "u"}]}
        if rest.startswith("pulls?state=open"):
            return [{"number": 10 + n, "draft": False, "head": {"sha": f"open{n}", "ref": "o"}}]
        if rest.startswith("pulls?state=closed"):
            return [{"number": 20 + n, "merged_at": iso(now - timedelta(minutes=OVERRIDE_GRACE_MIN + 30)),
                     "head": {"sha": f"merged{n}", "ref": "m"}}]
        if "/check-suites" in rest:
            return {"check_suites": [{"created_at": iso(now - timedelta(minutes=GRACE_MIN + 10))}]}
        if "/check-runs" in rest:
            sha = rest.split("/")[1]
            return {"check_runs": [] if sha.startswith("open") else
                    [{"status": "completed", "completed_at": iso(now), "output": {"title": "BLOCK"}}]}
        if rest.startswith("issues/"):
            return []
        raise AssertionError(f"fake GitHub: unexpected read {path}")
    return gh_fake


def multi_repo_cases(now):
    global gh
    real, repos = gh, [ESEP, "AlexYedi/alex-factory"]
    gh = fake_github(now, repos)
    try:
        keys = {k for k, *_ in findings(now, timedelta(hours=24), repos)}
    finally:
        gh = real
    cases = []
    for n, repo in enumerate(repos):
        short = repo.split("/")[-1]
        cases += [(f"{short}: planted startup_failure -> finding", f"{repo}:sf-{100 + n}" in keys),
                  (f"{short}: open PR with no verdict -> finding", f"{repo}:mv-{10 + n}-open{n}" in keys),
                  (f"{short}: merged over BLOCK, no override -> finding", f"{repo}:ov-{20 + n}" in keys)]
    cases.append(("keys never collide across repos", len(keys) == 6))
    legacy = migrate_keys({"sf-1", f"{ESEP}:sf-2", "AlexYedi/alex-factory:ov-3"})
    cases.append(("pre-YED-644 state keys read as ESEP's",
                  legacy == {f"{ESEP}:sf-1", f"{ESEP}:sf-2", "AlexYedi/alex-factory:ov-3"}))
    cases.append(("a repo new to the state file is seeded, not alerted",
                  new_findings([(f"{ESEP}:sf-9", now, ""), ("AlexYedi/alex-factory:sf-8", now, "")],
                               {f"{ESEP}:sf-1"}) == [(f"{ESEP}:sf-9", now, "")]))
    cases.append(("a watched repo with no past findings still alerts on its first one",
                  new_findings([("AlexYedi/alex-factory:sf-8", now, "")],
                               {watched_marker("AlexYedi/alex-factory")}) == [("AlexYedi/alex-factory:sf-8", now, "")]))
    return cases


def window_cases():
    """YED-676: stateless check() in Actions, with a startup_failure 3 h old and a silent override 4 h old."""
    global gh, REPOS
    now = datetime.now(timezone.utc)

    def iso(d):
        return d.strftime("%Y-%m-%dT%H:%M:%SZ")

    def run(gap):
        """check()'s output when the previous run was `gap` ago; gap None makes the lookup raise."""
        def gh_fake(path):
            if "/actions/workflows/gate-watch.yml/runs" in path:
                if gap is None:
                    raise OSError("lookup down")
                return {"workflow_runs": [{"id": 2, "created_at": iso(now)},
                                          {"id": 1, "created_at": iso(now - gap)}]}
            if "/actions/runs" in path:
                return {"workflow_runs": [{"id": 9, "conclusion": "startup_failure", "name": "factory-gate",
                                           "created_at": iso(now - timedelta(hours=3)), "html_url": "u"}]}
            if "pulls?state=open" in path:
                return []
            if "pulls?state=closed" in path:
                merged = now - timedelta(hours=4, minutes=OVERRIDE_GRACE_MIN)
                return [{"number": 7, "merged_at": iso(merged), "head": {"sha": "s", "ref": "m"}}]
            if "/check-runs" in path:
                return {"check_runs": [{"status": "completed", "completed_at": iso(now),
                                        "output": {"title": "BLOCK"}}]}
            if "/comments" in path:
                return []
            raise AssertionError(f"fake GitHub: unexpected read {path}")
        global gh
        gh = gh_fake
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            check(argparse.Namespace(state=None, interval=60, dry_run=True, exit_on_find=False))
        return out.getvalue()

    env = {"GITHUB_ACTIONS": "true", "GITHUB_REPOSITORY": ESEP, "GITHUB_RUN_ID": "2"}
    saved = {k: os.environ.get(k) for k in env}
    real, repos = gh, REPOS
    os.environ.update(env)
    REPOS = [ESEP]
    try:
        late, soon = run(timedelta(hours=6)), run(timedelta(minutes=50))
        stale, down = run(timedelta(days=3)), run(None)
    finally:
        gh, REPOS = real, repos
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    return [("previous run 6 h ago -> 3 h old finding reported",
             "window 360 min" in late and "never started" in late),
            ("previous run 50 min ago -> 3 h old finding not reported",
             "window 60 min" in soon and "never started" not in soon),
            ("previous run 3 days ago -> window clamps to 24 h", "window 1440 min" in stale),
            ("24 h window also covers an override older than the mini's window", "PR #7" in stale),
            ("lookup raises -> window is --interval, and says so",
             "window 60 min" in down and "using --interval" in down and "never started" not in down)]


def cache_cases(now):
    """YED-657: two open PRs on a fake GitHub, run repeatedly against one cache file."""
    global gh
    heads, done, suiteless, reads = {1: "a", 2: "b"}, {"a", "b"}, set(), []
    pushed = (now - timedelta(minutes=GRACE_MIN + 10)).strftime("%Y-%m-%dT%H:%M:%SZ")

    def gh_fake(path):
        if "pulls?state=open" in path:
            return [{"number": n, "draft": False, "head": {"sha": s, "ref": "o"}} for n, s in heads.items()]
        sha = path.split("/commits/")[1].split("/")[0]
        if "/check-suites" in path:
            reads.append(("push", sha))
            return {"check_suites": [] if sha in suiteless else [{"created_at": pushed}]}
        if "/check-runs" in path:
            reads.append(("verdict", sha))
            return {"check_runs": [{"status": "completed"}] if sha in done else []}
        return {"commit": {"committer": {"date": pushed}}}

    def run():
        """(PR numbers with no verdict, commit reads made)."""
        reads.clear()
        return [m[0] for m in missing_verdicts(ESEP, now)], sorted(reads)

    real = gh
    gh = gh_fake
    try:
        first, second = run(), run()
        heads[2] = "c"
        new_head, again = run(), run()
        done.add("c")
        finished, after = run(), run()
        with open(cache_path(), "w", encoding="utf-8") as f:
            f.write("{not json")
        corrupt = run()
        heads[2] = "d"
        done.add("d")
        suiteless.add("d")
        run()
        heads[3] = "e"
        suiteless.add("e")
        fallback, fallback_again = run(), run()
    finally:
        gh = real
    save_cache({f"r@{i}": {"verdict_done": True} for i in range(CACHE_MAX + 1)})
    capped = load_cache()
    both = [("push", "a"), ("push", "c"), ("verdict", "a"), ("verdict", "c")]
    return [("first run reads both heads", len(first[1]) == 4 and first[0] == []),
            ("unchanged heads -> no push_time or has_verdict calls", second == ([], [])),
            ("new head sha is read again", new_head == ([2], [("push", "c"), ("verdict", "c")])),
            ("unfinished verdict is checked again", again == ([2], [("verdict", "c")])),
            ("finished verdict is read once, then cached",
             finished == ([], [("verdict", "c")]) and after == ([], [])),
            ("corrupt cache file is treated as empty", corrupt == ([], both)),
            ("commit-date fallback is not cached",
             fallback == fallback_again == ([3], [("push", "e"), ("verdict", "e")])),
            ("cache keeps at most 500, dropping the oldest",
             len(capped) == CACHE_MAX and "r@0" not in capped and f"r@{CACHE_MAX}" in capped)]


def migrate_keys(keys):
    """State written before YED-644 holds bare keys (`sf-123`); they were all ESEP's."""
    return {k if ":" in k else f"{ESEP}:{k}" for k in keys}


def watched_marker(repo):
    """Kept in the state for every watched repo, so a repo that was clean when first watched is still 'known'."""
    return f"{repo}:watched"


def new_findings(found, seen):
    """Findings not yet alerted. A repo with no key in the state yet is seeded: its findings count as seen."""
    known = {k.split(":", 1)[0] for k in seen}
    return [f for f in found if f[0] not in seen and f[0].split(":", 1)[0] in known]


def slack(text, dry):
    url = env_key("SLACK_WEBHOOK_URL")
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


def load_state(path):
    try:
        return migrate_keys(set(json.load(open(path))))
    except (OSError, ValueError):
        return set()


def stateless_window(now, interval):
    """How far back a stateless run looks. In GitHub Actions: the time since the previous completed gate-watch.yml
    run, at least `interval` minutes and at most 24 h, because scheduled runs start late (YED-676)."""
    floor = timedelta(minutes=interval)
    repo = os.environ.get("GITHUB_REPOSITORY")
    if os.environ.get("GITHUB_ACTIONS") != "true" or not repo:
        return floor
    try:
        q = f"/repos/{repo}/actions/workflows/gate-watch.yml/runs?status=completed&per_page=10"
        me = os.environ.get("GITHUB_RUN_ID")
        last = max((ts(r["created_at"]) for r in gh(q).get("workflow_runs", []) if str(r["id"]) != me), default=None)
        why = "no earlier completed run"
    except Exception as e:   # the watch itself must still run
        last, why = None, type(e).__name__
    if last is None:
        print(f"gate-watch: previous run lookup gave nothing ({why}); using --interval {interval} min")
        return floor
    return max(floor, min(now - last, timedelta(hours=24)))


def check(args):
    now = datetime.now(timezone.utc)
    window = None if args.state else stateless_window(now, args.interval)
    lookback = timedelta(hours=24) if args.state else window
    found = findings(now, lookback, override_window=window)
    if args.state and not os.path.exists(args.state):   # first run: record what's already there, alert on nothing
        new = []
        print(f"gate-watch: first run, seeding {len(found)} existing finding(s) as already seen")
    elif args.state:
        seen = load_state(args.state)
        fresh = sorted({f[0].split(":", 1)[0] for f in found} - {k.split(":", 1)[0] for k in seen})
        if fresh:
            print(f"gate-watch: first time watching {', '.join(fresh)}; their current findings are seeded, not alerted")
        new = new_findings(found, seen)
    else:   # stateless: only what became true inside this run's window
        new = [f for f in found if f[1] > now - window]
    print(f"gate-watch {now:%Y-%m-%dT%H:%MZ}: {len(REPOS)} repo(s), {len(found)} current finding(s), {len(new)} new, "
          f"{CALLS[0]} GitHub reads" + (f", window {int(window.total_seconds() // 60)} min" if window else ""))
    if new:
        text = (f"*Factory gate watch*: {len(new)} new\n" + "\n".join(f[2] for f in new[:MAX_LINES]) +
                (f"\n• and {len(new) - MAX_LINES} more (full list in the runner log)" if len(new) > MAX_LINES else "") +
                "\nRunbook: `.claude/references/factory-merge-tiers.md`. A startup_failure usually means the "
                "reusable workflow ref or its permissions broke; re-run once, then check alex-factory. "
                "A silent override needs one `override:` comment on the PR.")
        print("\n".join(f[2] for f in new))   # the full list stays in the runner log
        print(f"ALERT -> {slack(text, args.dry_run)}")
    if args.state and not args.dry_run:
        os.makedirs(os.path.dirname(args.state) or ".", exist_ok=True)
        markers = {watched_marker(r) for r in REPOS}
        keep = (load_state(args.state) | {f[0] for f in found}) - markers
        json.dump(sorted(keep)[-2000:] + sorted(markers), open(args.state, "w"))
    return 11 if (new and args.exit_on_find) else 0


def replay(args):
    since, until = ts(args.frm), ts(args.to)
    for repo in REPOS:
        replay_repo(repo, since, until)
    return 0


def replay_repo(repo, since, until):
    sfs = startup_failures(repo, since, until)
    print(f"replay {repo} {since:%Y-%m-%dT%H:%MZ}..{until:%Y-%m-%dT%H:%MZ}: {len(sfs)} startup_failure run(s)")
    first = None
    for r in sorted(sfs, key=lambda r: r["created_at"]):
        v = has_verdict(repo, r["head_sha"])
        first = first or r["created_at"]
        print(f"  {r['created_at']}  {r['name']:<14} {r.get('head_branch')}  "
              f"check1=ALERT  check2={'no (verdict exists)' if v else 'ALERT (no verdict on ' + r['head_sha'][:7] + ')'}")
    if first:
        print(f"first alert would have fired within 15 min of {first} (mini cadence)")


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
    sub.add_parser("selftest")
    r = sub.add_parser("replay")
    r.add_argument("--from", dest="frm", required=True)
    r.add_argument("--to", required=True)
    args = p.parse_args()
    try:
        if args.cmd == "selftest":
            return selftest(args)
        if args.cmd == "replay":
            return replay(args)
        try:
            return check(args)
        finally:
            print(f"gate-watch: {CALLS[0]} GitHub calls")
    except urllib.error.HTTPError as e:
        print(f"FAIL: GitHub API {e.code} on a read ({e.reason}); the watcher could not see the gate")
        return 12
    except urllib.error.URLError as e:
        print(f"FAIL: GitHub unreachable ({e.reason})")
        return 12


if __name__ == "__main__":
    sys.exit(main())
