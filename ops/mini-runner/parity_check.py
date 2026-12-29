#!/usr/bin/env python3
"""YED-411 step 6: daily laptop <-> mini parity check. Read-only: it compares and reports, it never syncs or fixes.

Catches the silent failures found on 11/18 (symlinks skipped by worktrees, a source 17 days stale) before a session
hits them. Runs under launchd, which cannot read ~/Documents (TCC), so the hard links into that checkout are checked
from this side: each private file in the landing folder must have link count >= 2 (1 = the ~/Documents link broke).

Checks (each PASS / FAIL / SKIP with evidence):
  sync-job     the hourly sync job started in the last 2 h (YED-661: launchd can stop starting it; not a laptop problem)
  sync-age     last good private sync (.synced-at) < 2 h when the laptop is reachable, < 36 h otherwise
  hard-links   every private file in the landing folder has >= 2 links
  private      laptop vs mini content (rsync --dry-run --checksum, read-only keys) for the 4 files + reviews/
  memory       laptop vs mini note content (MEMORY.md excluded) and every laptop index line present on the mini
  inbox        no memory-inbox item older than 8 days (a missed Friday review)
Writes ~/Developer/esep-private/parity.json (read by /freshen). Exit 0 all pass/skip, 11 any FAIL. Stdlib only.
"""
import json, os, subprocess, sys, time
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
SYNC_START_LIMIT_H = 2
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


def sync_job_status(names, now):
    """(status, evidence) from the sync-<UTC>.log file names: run-job.sh creates one the moment the job starts, whether
    or not the laptop answers. So an old newest log means the job was never started, not that the laptop was away."""
    starts = []
    for n in names:
        try:
            starts.append(datetime.strptime(n, "sync-%Y%m%dT%H%M%SZ.log").replace(tzinfo=timezone.utc))
        except ValueError:
            continue
    fix = "launchd is not starting com.esep.sync-inputs; this is not a laptop problem (YED-661)"
    if not starts:
        return "FAIL", f"no sync run on record: {fix}"
    last = max(starts)
    age_h = (now - last).total_seconds() / 3600
    if age_h < SYNC_START_LIMIT_H:
        return "PASS", f"last started {last:%Y-%m-%d %H:%MZ} ({age_h:.1f} h ago)"
    return "FAIL", f"has not started since {last:%Y-%m-%d %H:%MZ} ({age_h:.1f} h ago; limit {SYNC_START_LIMIT_H} h): {fix}"


def selftest():
    now = datetime(2026, 12, 23, 11, 15, tzinfo=timezone.utc)
    cases = [
        ("started within the hour", ["sync-20261223T100200Z.log", "sync-20261221T055100Z.log"], "PASS"),
        ("21 Dec stall", ["sync-20261221T055100Z.log", "sync-20261221T045100Z.log"], "FAIL"),
        ("exactly at the limit", ["sync-20261223T091500Z.log"], "FAIL"),
        ("no logs", [], "FAIL"),
        ("other files ignored", ["sweep-20261223T100200Z.log", "sync-junk.log"], "FAIL"),
    ]
    bad = [c[0] for c in cases if sync_job_status(c[1], now)[0] != c[2]]
    if "not a laptop problem" not in sync_job_status(cases[1][1], now)[1]:
        bad.append("evidence names the cause")
    print(f"parity_check selftest: {len(cases) + 1 - len(bad)}/{len(cases) + 1}" + (f" FAILED: {bad}" if bad else " passed"))
    return 1 if bad else 0


def main():
    reachable = subprocess.run(["ssh", "-i", f"{HOME}/.ssh/esep_sync", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8",
                                "-o", "IdentitiesOnly=yes", LAPTOP, "true"], capture_output=True).returncode != 255
    # sync-job: did launchd start it at all?
    names = [p.name for p in LOGS.glob("sync-*.log")] if LOGS.is_dir() else []
    rec("sync-job", *sync_job_status(names, datetime.now(timezone.utc)))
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
            rec("private", "PASS" if not diff else "FAIL", "identical by checksum" if not diff else f"differ: {diff[:8]}")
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
                ok = not diff and not missing_lines
                rec("memory", "PASS" if ok else "FAIL",
                    "notes identical, index complete" if ok else f"notes differ: {(diff or [])[:8]}; index lines missing: {len(missing_lines)}")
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
        print(f"{r['check']:<11} {r['status']:<4} {r['evidence']}")
    print(f"PARITY: {'OK' if not fails else 'FAIL (' + ', '.join(r['check'] for r in fails) + ')'}")
    return 0 if not fails else 11


if __name__ == "__main__":
    sys.exit(selftest() if "--selftest" in sys.argv[1:] else main())
