#!/usr/bin/env python3
"""YED-411 step 6: daily laptop <-> mini parity check. Read-only: it compares and reports, it never syncs or fixes.

Catches the silent failures found on 11/18 (symlinks skipped by worktrees, a source 17 days stale) before a session
hits them. Runs under launchd, which cannot read ~/Documents (TCC), so the hard links into that checkout are checked
from this side: each private file in the landing folder must have link count >= 2 (1 = the ~/Documents link broke).

Checks (each PASS / FAIL / SKIP with evidence):
  start:<job>  sync, gate-watch and build-dispatch each started recently (YED-661: launchd can silently stop starting them)
  plists       installed com.esep.* LaunchAgents match the repo (a merge does not reload launchd)
  sync-age     last good private sync (.synced-at) < 2 h when the laptop is reachable, < 36 h otherwise
  hard-links   every private file in the landing folder has >= 2 links
  private      laptop vs mini content (rsync --dry-run --checksum, read-only keys) for the 4 files + reviews/
  memory       laptop vs mini note content (MEMORY.md excluded) and every laptop index line present on the mini
  inbox        no memory-inbox item older than 8 days (a missed Friday review)
Writes ~/Developer/esep-private/parity.json (read by /freshen). Exit 0 all pass/skip, 11 any FAIL. Stdlib only.
"""
import json, os, plistlib, re, subprocess, sys, tempfile, time
from datetime import datetime, timezone
from pathlib import Path

HOME = Path.home()
PRIVATE = Path(os.environ.get("ESEP_PRIVATE", HOME / "Developer/esep-private"))
LAPTOP = os.environ.get("ESEP_LAPTOP", "alexs-macbook-pro-2")
RSYNC = "/opt/homebrew/bin/rsync"
FILES = [".claude/references/me-model.md", ".claude/references/target-companies.md",
         ".claude/references/inbox-denylist.md", ".claude/references/inbox-allowlist.md"]
MEMSLUG = "-Users-sameoldexpressions-Documents-GitHub-Empire-State-Events-Pipeline-Take-3"
MINI_MEM = Path(os.environ.get("ESEP_MINI_MEM", HOME / f".claude/projects/{MEMSLUG}/memory"))
LOGS = Path(os.environ.get("ESEP_RUNNER_LOGS", HOME / "Library/Logs/esep-runner"))
AGENTS = HOME / "Library/LaunchAgents"
LAUNCHD_LABEL = {"sync": "com.esep.sync-inputs", "gate-watch": "com.esep.gate-watch", "build-dispatch": "com.esep.build-dispatch"}
JOB_START_LIMIT_H = {"sync": 2, "gate-watch": 1, "build-dispatch": 2}
results = []


def rec(name, status, evidence):
    results.append({"check": name, "status": status, "evidence": evidence})


def ssh(key):
    return f"ssh -i {HOME}/.ssh/{key} -o BatchMode=yes -o ConnectTimeout=10 -o IdentitiesOnly=yes"


def dry(key, srcs, dest, extra=()):
    """Paths that would change if we synced now (= differ by checksum). None if the laptop is unreachable."""
    cmd = [RSYNC, "-n", "-a", "-c", "--itemize-changes", "--relative", *extra, "-e", ssh(key), *srcs, str(dest) + "/"]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if p.returncode == 255:
        return None
    if p.returncode not in (0, 23, 24):
        raise RuntimeError(f"rsync rc={p.returncode}: {p.stderr.strip()[-200:]}")
    return [l.split(" ", 1)[1] for l in p.stdout.splitlines() if l[:2] in (">f", "<f", "cf") or l.startswith(">f")]


def compare_status(diff, missing_lines=None):
    """(status, evidence) for a laptop <-> mini comparison. diff is what dry() returned; missing_lines is given for memory
    only. A diff of None means nothing was compared, so it is never a PASS (YED-704)."""
    if diff is None:
        return "SKIP", "laptop dropped off during the comparison; compared next run"
    ok = not diff and not missing_lines
    if missing_lines is None:
        return "PASS" if ok else "FAIL", "identical by checksum" if ok else f"differ: {diff[:8]}"
    return ("PASS" if ok else "FAIL",
            "notes identical, index complete" if ok else f"notes differ: {diff[:8]}; index lines missing: {len(missing_lines)}")


def job_start_status(job, limit_h, names, now):
    """(status, evidence) from the <job>-<UTC>.log file names: run-job.sh creates one the moment a job starts, whether or
    not the job then succeeds. So an old newest log means the job was never started. Future stamps are ignored (a wrong
    clock must not hide a stall). A run by hand also counts as a start; only sync is ever run by hand, and the stall this
    looks for hit all three jobs together."""
    starts = []
    for n in names:
        if not n.startswith(f"{job}-"):
            continue
        try:
            t = datetime.strptime(n, f"{job}-%Y%m%dT%H%M%SZ.log").replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        if t <= now:
            starts.append(t)
    label = LAUNCHD_LABEL[job]
    fix = (f"not a laptop problem (YED-661). Read the newest {job} log and `launchctl print gui/$(id -u)/{label}`: state = running "
           "means one long or hung run is holding up the next start; otherwise launchd has stopped starting it: reload the "
           "plist (mini-runner.md, install step 12)")
    if not starts:
        return "FAIL", f"no {job} run on record: {fix}"
    last = max(starts)
    age_h = (now - last).total_seconds() / 3600
    if age_h < limit_h:
        return "PASS", f"last started {last:%Y-%m-%d %H:%MZ} ({age_h:.1f} h ago)"
    return "FAIL", f"has not started since {last:%Y-%m-%d %H:%MZ} ({age_h:.1f} h ago; limit {limit_h} h): {fix}"


def load_plist(path):
    """Comments go first: launchd accepts `--` inside one (com.esep.email-channel has it), Python's XML parser does not."""
    return plistlib.loads(re.sub(rb"<!--.*?-->", b"", Path(path).read_bytes(), flags=re.S))


def plist_drift(repo_dir, agents_dir):
    """The three frequent jobs if not installed, and any installed com.esep.* LaunchAgent that differs from the repo's copy. A merge updates the repo copy only;
    launchd keeps the old schedule until someone installs and reloads the plist. Comments don't count as a difference."""
    drift = [f"com.esep.{n}.plist (not installed)" for n in ("sync-inputs", "gate-watch", "build-dispatch")
             if not (Path(agents_dir) / f"com.esep.{n}.plist").exists()]
    for inst in sorted(Path(agents_dir).glob("com.esep.*.plist")):
        repo = Path(repo_dir) / inst.name
        if not repo.exists():
            continue
        if load_plist(inst) != load_plist(repo):
            drift.append(inst.name)
    return drift


def selftest():
    now = datetime(2026, 12, 23, 11, 15, tzinfo=timezone.utc)
    cases = [
        ("started within the limit", "sync", ["sync-20261223T100200Z.log", "sync-20261221T055100Z.log"], "PASS"),
        ("21 Dec sync stall", "sync", ["sync-20261221T055100Z.log", "sync-20261221T045100Z.log"], "FAIL"),
        ("21 Dec gate-watch stall", "gate-watch", ["gate-watch-20261221T062200Z.log"], "FAIL"),
        ("exactly at the limit", "sync", ["sync-20261223T091500Z.log"], "FAIL"),
        ("a future log does not hide a stall", "sync", ["sync-20261221T055100Z.log", "sync-20261230T100200Z.log"], "FAIL"),
        ("another job's log does not count", "build-dispatch", ["gate-watch-20261223T111000Z.log", "build-dispatch-x.log"], "FAIL"),
        ("no logs", "sync", [], "FAIL"),
    ]
    bad = [c[0] for c in cases if job_start_status(c[1], JOB_START_LIMIT_H[c[1]], c[2], now)[0] != c[3]]
    compares = [
        ("private: laptop dropped", None, None, "SKIP"),
        ("private: no difference", [], None, "PASS"),
        ("private: a difference", ["a.md"], None, "FAIL"),
        ("memory: laptop dropped", None, [], "SKIP"),
        ("memory: laptop dropped, index lines missing", None, ["- a"], "SKIP"),
        ("memory: no difference", [], [], "PASS"),
        ("memory: a difference", ["a.md"], [], "FAIL"),
        ("memory: index lines missing", [], ["- a"], "FAIL"),
    ]
    bad += [c[0] for c in compares if compare_status(c[1], c[2])[0] != c[3]]
    with tempfile.TemporaryDirectory() as d:
        repo, agents = Path(d) / "repo", Path(d) / "agents"
        repo.mkdir(), agents.mkdir()
        new = {"Label": "com.esep.x", "StartCalendarInterval": [{"Minute": 2}]}
        for name, installed in (("same", new), ("old", {"Label": "com.esep.x", "StartInterval": 3600})):
            commented = plistlib.dumps(new).replace(b"<plist", b"<!-- runs claude -p --agent x -->\n<plist", 1)
            (repo / f"com.esep.{name}.plist").write_bytes(commented)
            (agents / f"com.esep.{name}.plist").write_bytes(plistlib.dumps(installed))
        (agents / "com.esep.not-in-repo.plist").write_bytes(plistlib.dumps(new))
        for name in ("sync-inputs", "gate-watch"):   # build-dispatch is left out: it must be reported as missing
            (agents / f"com.esep.{name}.plist").write_bytes(plistlib.dumps(new))
        if plist_drift(repo, agents) != ["com.esep.build-dispatch.plist (not installed)", "com.esep.old.plist"]:
            bad.append("plist drift")
    n = len(cases) + len(compares) + 1
    print(f"parity_check selftest: {n - len(bad)}/{n}" + (f" FAILED: {bad}" if bad else " passed"))
    return 1 if bad else 0


def main():
    reachable = subprocess.run(["ssh", "-i", f"{HOME}/.ssh/esep_sync", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8",
                                "-o", "IdentitiesOnly=yes", LAPTOP, "true"], capture_output=True).returncode != 255
    # job starts: did launchd start the frequent jobs at all?
    names = [p.name for p in LOGS.glob("*.log")] if LOGS.is_dir() else []
    now = datetime.now(timezone.utc)
    for job, limit in JOB_START_LIMIT_H.items():
        rec(f"start:{job}", *job_start_status(job, limit, names, now))
    # plists: is what launchd was given still what the repo says?
    try:
        drift = plist_drift(Path(__file__).resolve().parent, AGENTS)
        rec("plists", "FAIL" if drift else "PASS",
            f"missing or different from the repo: {drift}. Install and reload them (mini-runner.md, install step 12)"
            if drift else "installed LaunchAgents match the repo")
    except Exception as e:
        rec("plists", "FAIL", f"compare error: {e}")
    # sync-age
    try:
        last = datetime.fromisoformat((PRIVATE / ".synced-at").read_text().strip().replace("Z", "+00:00"))
        age_h = (datetime.now(timezone.utc) - last).total_seconds() / 3600
        limit = 2 if reachable else 36
        rec("sync-age", "PASS" if age_h < limit else "FAIL",
            f"last sync {last:%Y-%m-%d %H:%MZ} ({age_h:.1f} h ago; limit {limit} h, laptop {'reachable' if reachable else 'unreachable'})")
    except (OSError, ValueError) as e:
        rec("sync-age", "FAIL", f"no readable .synced-at ({type(e).__name__})")
    # hard-links
    bad = [f for f in FILES if (PRIVATE / f).exists() and os.stat(PRIVATE / f).st_nlink < 2]
    missing = [f for f in FILES if not (PRIVATE / f).exists()]
    rec("hard-links", "FAIL" if bad or missing else "PASS",
        f"broken: {bad}; missing: {missing}" if bad or missing else f"{len(FILES)} files linked into the ~/Documents checkout")
    if not reachable:
        for c in ("private", "memory"):
            rec(c, "SKIP", "laptop unreachable (asleep or off Tailscale); compared next run")
    else:
        try:
            srcs = [f"{LAPTOP}:{FILES[0]}"] + [f":{f}" for f in FILES[1:]] + [":.claude/.state/reviews/"]
            diff = dry("esep_sync", srcs, PRIVATE, ("--exclude=.DS_Store",))
            rec("private", *compare_status(diff))
        except Exception as e:
            rec("private", "FAIL", f"compare error: {e}")
        try:
            if not (HOME / ".ssh/esep_memory").exists():
                rec("memory", "SKIP", "no esep_memory key")
            else:
                diff = dry("esep_memory", [f"{LAPTOP}:./"], MINI_MEM, ("--exclude=MEMORY.md", "--include=*.md", "--exclude=*"))  # YED-563: rsync filters are first-match-wins
                lap_idx = PRIVATE / "memory-laptop/MEMORY.md"
                mini_idx = MINI_MEM / "MEMORY.md"
                missing_lines = []
                if lap_idx.exists() and mini_idx.exists():
                    have = set(mini_idx.read_text(encoding="utf-8").splitlines())
                    missing_lines = [l for l in lap_idx.read_text(encoding="utf-8").splitlines() if l.strip() and l not in have]
                rec("memory", *compare_status(diff, missing_lines))
        except Exception as e:
            rec("memory", "FAIL", f"compare error: {e}")
    # inbox
    inbox = PRIVATE / "memory-inbox"
    items = [p for p in inbox.rglob("*.md")] if inbox.is_dir() else []
    old = [p for p in items if time.time() - p.stat().st_mtime > 8 * 86400]
    rec("inbox", "FAIL" if old else "PASS",
        f"{len(items)} item(s), {len(old)} older than 8 days (Friday review missed)" if old else f"{len(items)} item(s), none overdue")
    fails = [r for r in results if r["status"] == "FAIL"]
    report = {"checked_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
              "ok": not fails, "results": results}
    PRIVATE.mkdir(parents=True, exist_ok=True)
    (PRIVATE / "parity.json").write_text(json.dumps(report, indent=1))
    for r in results:
        print(f"{r['check']:<20} {r['status']:<4} {r['evidence']}")
    print(f"PARITY: {'OK' if not fails else 'FAIL (' + ', '.join(r['check'] for r in fails) + ')'}")
    return 0 if not fails else 11


if __name__ == "__main__":
    sys.exit(selftest() if "--selftest" in sys.argv[1:] else main())
