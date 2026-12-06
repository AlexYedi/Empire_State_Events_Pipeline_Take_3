#!/usr/bin/env python3
"""deployed.py: when did the mini first run a merged PR? (YED-563 step 2, the M1 handoff "deploy commit by hand").

Every mini job logs `commit <sha> <subject>` after run-job.sh pulls main. A PR counts as deployed at the first job
whose logged commit CONTAINS the PR's merge commit (merge commit is an ancestor of, or equal to, the logged one),
so a job that ran a later main still counts. Read-only: `gh` for the merge commit, `git` locally, one `ssh` read of
the mini's log folder.

Usage (laptop, in the repo):
  python3 ops/mini-runner/deployed.py 495            # PR number
  python3 ops/mini-runner/deployed.py --sha 42da5ac  # a commit on main
  python3 ops/mini-runner/deployed.py --selftest
Exit 0 deployed; 3 not yet deployed (no job has run it); 2 bad input.
"""
import argparse
import json
import re
import subprocess
import sys

REPO = "AlexYedi/Empire_State_Events_Pipeline_Take_3"
MINI = "esep-mini"
LOGS = "~/Library/Logs/esep-runner"
LINE = re.compile(r"^(?P<file>[^:]+\.log):commit (?P<sha>[0-9a-f]{7,40})\b")


def run(cmd: list[str], check=True) -> str:
    return subprocess.run(cmd, capture_output=True, text=True, check=check).stdout


def merge_sha(pr: int) -> str:
    d = json.loads(run(["gh", "pr", "view", str(pr), "--repo", REPO, "--json", "mergeCommit,state"]))
    if d.get("state") != "MERGED" or not d.get("mergeCommit"):
        raise SystemExit(f"PR #{pr} is not merged")
    return d["mergeCommit"]["oid"]


def mini_jobs() -> list[tuple[str, str]]:
    """(log file, logged sha) for every mini job log, oldest first (log names carry a UTC timestamp)."""
    out = run(["ssh", "-o", "BatchMode=yes", MINI, f"cd {LOGS} && grep -m1 -H '^commit ' *.log"], check=False)
    jobs = [(m["file"], m["sha"]) for m in map(LINE.match, out.splitlines()) if m]
    return sorted(jobs, key=lambda j: re.sub(r"^[a-z-]+-", "", j[0]))


def contains(newer: str, older: str) -> bool:
    return subprocess.run(["git", "merge-base", "--is-ancestor", older, newer], capture_output=True).returncode == 0


def first_deploy(target: str, jobs, contains_fn=contains):
    for f, sha in jobs:
        if contains_fn(sha, target):
            return f, sha
    return None


def selftest() -> bool:
    # history: a <- b <- c ; target b. Jobs ran a, then c: deployed at the c job, not the a job.
    anc = {("a", "a"), ("b", "b"), ("c", "c"), ("b", "a"), ("c", "a"), ("c", "b")}
    def fn(newer, older):
        return (newer, older) in anc
    jobs = [("sync-20261206T060000Z.log", "a"), ("gate-watch-20261206T062311Z.log", "c")]
    ok1 = first_deploy("b", jobs, fn) == ("gate-watch-20261206T062311Z.log", "c")
    ok2 = first_deploy("z", jobs, fn) is None
    ok3 = [j[0] for j in sorted([("sync-20261206T070000Z.log", "x"), ("gate-watch-20261206T062311Z.log", "y")],
                                key=lambda j: re.sub(r"^[a-z-]+-", "", j[0]))][0].startswith("gate-watch")
    for label, ok in (("a later job that contains the merge commit counts as the deploy", ok1),
                      ("no job containing it → not deployed", ok2),
                      ("jobs sort by their UTC stamp, not by job name", ok3)):
        print(f"  {'✓' if ok else '✗'} {label}")
    print(f"selftest: {'PASS' if ok1 and ok2 and ok3 else 'FAIL'}")
    return ok1 and ok2 and ok3


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("pr", nargs="?", type=int)
    ap.add_argument("--sha")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return 0 if selftest() else 1
    if not (a.pr or a.sha):
        ap.print_usage()
        return 2
    target = run(["git", "rev-parse", a.sha if a.sha else merge_sha(a.pr)]).strip()
    hit = first_deploy(target, mini_jobs())
    label = f"PR #{a.pr}" if a.pr else a.sha
    if not hit:
        print(f"{label} ({target[:7]}): not deployed yet; no mini job has run a commit that contains it")
        return 3
    f, sha = hit
    stamp = re.search(r"(\d{8}T\d{6}Z)", f)
    print(f"{label} ({target[:7]}) first ran on the mini in {f} (job commit {sha}"
          f"{', at ' + stamp.group(1) if stamp else ''})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
