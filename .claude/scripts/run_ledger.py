#!/usr/bin/env python3
"""run_ledger: one home for every review, council and single-seat run, and one line per run (YED-549).

Why: runs used to be written inside the worktree that started them, so removing a worktree deleted its evidence
(2 Dec). They now go to ~/.esep/runs/ (ESEP_RUNS_DIR overrides it), and runs.jsonl there says what each run backs.

  run_ledger.py runs [--pr N] [--issue YED-n] [--json]   which runs back a PR or an issue
  run_ledger.py check            exit 1 if a run folder has no line, a line has no folder, or a hash no longer matches
  run_ledger.py import           copy runs still sitting in any worktree's .claude/.state/alt (copies, never deletes)
  run_ledger.py archive [--upload]   one .tar.gz of every run + its sha256; --upload sends it to R2 and reads it back
  run_ledger.py restore FILE.tar.gz DIR    unpack into an empty folder and re-check every hash there
  run_ledger.py --selftest

A line is appended when a run finishes and again when its findings are disposed of; the last line for a run wins.
How a run is tied to a PR: its number when given, else its branch is the PR's branch, else its commit is one of the
PR's commits. A run started from main matches only by number, so pass --pr to council.py start for those.
`archive --upload` leaves this machine: Alex approves the first one.
"""
from __future__ import annotations
import argparse, datetime as dt, glob, hashlib, json, os, re, shutil, subprocess, sys, tarfile, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
RUNS_DIR = os.environ.get("ESEP_RUNS_DIR") or os.path.expanduser("~/.esep/runs")
LEDGER = "runs.jsonl"
LOGS = ("review-log.jsonl",)
R2_PREFIX = "runs/"
# The file that is a run's result, by kind: its hash goes in the line.
RESULT = {"review": "digest.md", "council": "transcript.md", "edit": "edits.md", "rank": "rank.md", "ask": "response.md"}
ISSUE = re.compile(r"\b(yed|gtm)-(\d+)\b", re.I)


def _git(*args: str, repo: str = ROOT) -> str:
    p = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    return p.stdout.strip() if p.returncode == 0 else ""


def file_sha(path: str) -> str | None:
    try:
        with open(path, "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest()
    except OSError:
        return None


def _json(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def kind_of(run_id: str) -> str:
    head = run_id.split("-", 1)[0]
    return head if head in RESULT else "ask"


def stamp(rd: str, pr: int | None = None, issue: str | None = None) -> None:
    """At the start of a run: what it ran on. Read later by record(), when HEAD may have moved."""
    origin = {"branch": _git("rev-parse", "--abbrev-ref", "HEAD"), "sha": _git("rev-parse", "HEAD"),
              "dirty": bool(_git("status", "--porcelain", "--untracked-files=no")), "checkout": ROOT, "pr": pr,
              "issue": issue.upper() if issue else None, "session_id": os.environ.get("CLAUDE_CODE_SESSION_ID"),
              "started_at": dt.datetime.now().astimezone().isoformat(timespec="seconds")}
    with open(os.path.join(rd, "origin.json"), "w", encoding="utf-8") as fh:
        json.dump(origin, fh, indent=1)
    if os.path.dirname(os.path.abspath(rd)) == RUNS_DIR:
        os.chmod(RUNS_DIR, 0o700)              # briefs and replies: for this account only


def _old_origin(rd: str) -> dict:
    """Runs from before origin.json: a PR review names its branch and commit in the artifact's first lines."""
    try:
        with open(os.path.join(rd, "artifact.md"), encoding="utf-8") as fh:
            m = re.search(r"^Branch `([^`]+)` at ([0-9a-f]{12}),", fh.read(4000), re.M)
    except OSError:
        m = None
    return {"branch": m.group(1), "sha": m.group(2)} if m else {}


def seats_of(rd: str, kind: str) -> dict:
    if kind == "council":
        st = _json(os.path.join(rd, "state.json"))
        said = {t.get("speaker") for t in st.get("turns", [])}
        return {s: "failed" if s in st.get("failed", {}) else "answered" if s in said else "no answer"
                for s in st.get("seats", [])}
    if kind == "ask":
        m = _json(os.path.join(rd, "meta.json"))
        return {m["seat"]: m.get("state", "unknown")} if m.get("seat") else {}
    return {s: (v or {}).get("state", "unknown") for s, v in _json(os.path.join(rd, "receipt.json")).get("seats", {}).items()}


def line_for(rd: str) -> dict:
    run_id = os.path.basename(rd.rstrip("/"))
    kind = kind_of(run_id)
    o = _json(os.path.join(rd, "origin.json")) or _old_origin(rd)
    found = ISSUE.search(o.get("branch") or "")
    result = os.path.join(rd, RESULT[kind])
    return {"run_id": run_id, "kind": kind, "checkpoint": _json(os.path.join(rd, "receipt.json")).get("checkpoint"),
            "issue": o.get("issue") or (f"{found.group(1).upper()}-{found.group(2)}" if found else None),
            "pr": o.get("pr"), "branch": o.get("branch"), "sha": o.get("sha"), "dirty": o.get("dirty"),
            "session_id": o.get("session_id"), "started_at": o.get("started_at"), "seats": seats_of(rd, kind),
            "result": RESULT[kind] if os.path.isfile(result) else None, "result_sha256": file_sha(result)}


def record(rd: str) -> None:
    """Append this run's line beside its folder. A ledger problem is said out loud and never costs the run."""
    try:
        rec = {**line_for(rd), "recorded_at": dt.datetime.now().astimezone().isoformat(timespec="seconds")}
        with open(os.path.join(os.path.dirname(os.path.abspath(rd)), LEDGER), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception as e:  # noqa: BLE001
        print(f"run_ledger: no line written for {rd}: {type(e).__name__}: {e}", file=sys.stderr)


def read(runs_dir: str) -> dict:
    """run id -> its last line, plus how many lines could not be read under the key None."""
    out, bad = {}, 0
    try:
        with open(os.path.join(runs_dir, LEDGER), encoding="utf-8") as fh:
            for raw in fh:
                try:
                    rec = json.loads(raw)
                    out[rec["run_id"]] = rec
                except (ValueError, KeyError, TypeError):
                    bad += 1
    except OSError:
        pass
    if bad:
        out[None] = bad
    return out


def folders(runs_dir: str) -> list[str]:
    """Run folders only: each kind leaves one of these files from its first step."""
    marks = ("receipt.json", "state.json", "meta.json", "brief.md", "origin.json")
    return sorted(d for d in glob.glob(os.path.join(runs_dir, "*")) if os.path.isdir(d)
                  and any(os.path.exists(os.path.join(d, m)) for m in marks))


def backs(rec: dict, number: int, branch: str, commits: list[str]) -> str | None:
    """Why this run backs the PR, or None."""
    if rec.get("pr") is not None:
        return "its number" if rec["pr"] == number else None
    if rec.get("branch") and rec["branch"] not in ("main", "HEAD") and rec["branch"] == branch:
        return "its branch"
    sha = rec.get("sha") or ""
    return "its commit" if len(sha) >= 12 and any(c.startswith(sha) for c in commits) else None


def pr_facts(number: int) -> tuple[str, list[str]]:
    p = subprocess.run(["gh", "pr", "view", str(number), "--json", "headRefName,commits"], cwd=ROOT,
                       capture_output=True, text=True)
    if p.returncode:
        raise SystemExit(f"gh could not read PR #{number}: {p.stderr.strip()[:200]}")
    d = json.loads(p.stdout)
    return d["headRefName"], [c["oid"] for c in d["commits"]]


def cmd_runs(a) -> int:
    recs = read(RUNS_DIR)
    unread = recs.pop(None, 0)
    rows = list(recs.values())
    if a.pr:
        branch, commits = pr_facts(a.pr)
        rows = [{**r, "backs_by": why} for r in rows if (why := backs(r, a.pr, branch, commits))]
    if a.issue:
        rows = [r for r in rows if r.get("issue") == a.issue.upper()]
    if a.json:
        print(json.dumps(rows, indent=1))
    else:
        for r in rows:
            seats = " ".join(f"{s}:{v}" for s, v in r["seats"].items()) or "no seats"
            print(f"{r['run_id']} · {r.get('checkpoint') or r['kind']} · {(r.get('sha') or 'no commit')[:12]} · {seats}"
                  + (f" · by {r['backs_by']}" if a.pr else "") + f" · {os.path.join(RUNS_DIR, r['run_id'])}")
        print(f"{len(rows)} of {len(recs)} runs" + (f" · {unread} unreadable lines" if unread else ""))
    return 0


def problems(runs_dir: str) -> list[str]:
    recs = read(runs_dir)
    out = [f"{recs.pop(None)} unreadable lines in {LEDGER}"] if None in recs else []
    have = {os.path.basename(d) for d in folders(runs_dir)}
    out += [f"{r}: folder has no line (still running, or stopped early)" for r in sorted(have - set(recs))]
    for rid, rec in sorted(recs.items()):
        if rid not in have:
            out.append(f"{rid}: line has no folder")
        elif file_sha(os.path.join(runs_dir, rid, RESULT[rec["kind"]])) != rec.get("result_sha256"):
            out.append(f"{rid}: {RESULT[rec['kind']]} changed after its line was written")
    return out


def worktrees() -> list[str]:
    out = _git("worktree", "list", "--porcelain")
    return [line[9:] for line in out.splitlines() if line.startswith("worktree ")]


def import_from(sources: list[str], runs_dir: str) -> dict:
    """Copy each run folder that is not here yet, through a temporary name so a stopped copy never looks whole.
    A folder whose name is taken by different content is reported, never merged."""
    n = {"copied": 0, "already here": 0, "differs": []}
    os.makedirs(runs_dir, mode=0o700, exist_ok=True)
    for src in sources:
        for d in folders(src):
            rid = os.path.basename(d)
            dest = os.path.join(runs_dir, rid)
            if os.path.exists(dest):
                name = RESULT[kind_of(rid)]
                same = file_sha(os.path.join(d, name)) == file_sha(os.path.join(dest, name))
                n["already here"] += same
                n["differs"] += [] if same else [d]
                continue
            tmp = tempfile.mkdtemp(prefix=".import-", dir=runs_dir)
            shutil.copytree(d, os.path.join(tmp, rid))
            os.rename(os.path.join(tmp, rid), dest)
            os.rmdir(tmp)
            record(dest)
            n["copied"] += 1
        for log in LOGS:
            old, new = (open(p, encoding="utf-8").read().splitlines() if os.path.isfile(p) else []
                        for p in (os.path.join(src, log), os.path.join(runs_dir, log)))
            fresh = [x for x in old if x not in set(new)]
            if fresh:
                with open(os.path.join(runs_dir, log), "a", encoding="utf-8") as fh:
                    fh.write("\n".join(fresh) + "\n")
    return n


def archive(runs_dir: str, out_dir: str) -> tuple[str, str]:
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"runs-{dt.datetime.now():%Y%m%d-%H%M%S}.tar.gz")
    with tarfile.open(path, "w:gz") as tar:
        for d in folders(runs_dir):
            tar.add(d, arcname=os.path.basename(d))
        for name in (LEDGER, *LOGS):
            if os.path.isfile(os.path.join(runs_dir, name)):
                tar.add(os.path.join(runs_dir, name), arcname=name)
    return path, file_sha(path)


def restore(path: str, dest: str) -> list[str]:
    if os.path.isdir(dest) and os.listdir(dest):
        raise SystemExit(f"{dest} is not empty: restore never writes over anything")
    os.makedirs(dest, exist_ok=True)
    with tarfile.open(path) as tar:
        tar.extractall(dest, filter="data")
    return problems(dest)


def upload(path: str, digest: str) -> str:
    """To the private bucket, then read back and compare: an upload nobody can read back is not an archive."""
    import dockb_common as dk
    key = R2_PREFIX + os.path.basename(path)
    with open(path, "rb") as fh:
        dk.r2_put(key, fh.read())
    back = dk.r2_client().get_object(Bucket=dk.env()["R2_BUCKET"], Key=key)["Body"].read()
    if hashlib.sha256(back).hexdigest() != digest:
        raise SystemExit(f"{key}: what came back from R2 is not what was sent")
    return key


def selftest() -> int:
    res = []

    def check(name, good):
        res.append(bool(good))
        print("ok  " if good else "FAIL", name)
    with tempfile.TemporaryDirectory() as tmp:
        wt, home = os.path.join(tmp, "wt-alt"), os.path.join(tmp, "runs")
        rd = os.path.join(wt, "review-20261202-1-pr")
        os.makedirs(rd)
        open(os.path.join(rd, "artifact.md"), "w").write("visibility: public\n# PR\n\nBranch `fix/yed-7-x` at aaaaaaaaaaaa, against\n")
        json.dump({"checkpoint": "pr-internal", "seats": {"codex": {"state": "reviewed"}}}, open(os.path.join(rd, "receipt.json"), "w"))
        open(os.path.join(rd, "digest.md"), "w").write("digest")
        cd = os.path.join(wt, "council-20261203-1")
        os.makedirs(cd)
        json.dump({"seats": ["gemini", "codex"], "turns": [{"speaker": "codex"}], "failed": {"gemini": {}}}, open(os.path.join(cd, "state.json"), "w"))
        open(os.path.join(cd, "transcript.md"), "w").write("said")
        open(os.path.join(wt, "review-log.jsonl"), "w").write('{"run": 1}\n')
        os.makedirs(os.path.join(wt, "not-a-run"))
        n = import_from([wt], home)
        shutil.rmtree(wt)                                  # the 2 Dec accident
        recs = read(home)
        check("deleting the worktree loses no run", n["copied"] == 2 and len(recs) == 2 and not problems(home))
        r, c = recs["review-20261202-1-pr"], recs["council-20261203-1"]
        check("an old PR review still yields branch, commit and issue", (r["branch"], r["sha"], r["issue"]) == ("fix/yed-7-x", "a" * 12, "YED-7"))
        check("a failed seat is named", c["seats"] == {"gemini": "failed", "codex": "answered"})
        full = ["b" * 40, "a" * 40]
        check("matched by branch", backs(r, 9, "fix/yed-7-x", []) == "its branch")
        check("matched by commit", backs({**r, "branch": "renamed"}, 9, "other", full) == "its commit")
        check("another PR is not matched", backs(r, 9, "other", ["c" * 40]) is None)
        check("a given number wins over the branch", backs({**r, "pr": 8}, 9, "fix/yed-7-x", full) is None)
        check("a run on main does not back a PR from main's name", backs({"branch": "main", "sha": None}, 9, "main", full) is None)
        again = os.path.join(tmp, "again-alt", "council-20261203-1")
        os.makedirs(again)
        open(os.path.join(again, "state.json"), "w").write("{}")
        open(os.path.join(again, "transcript.md"), "w").write("something else")
        check("a taken name with other content is reported, not merged",
              import_from([os.path.dirname(again)], home)["differs"] == [again] and not problems(home))
        path, digest = archive(home, os.path.join(tmp, "out"))
        check("an archive restores with every hash intact", restore(path, os.path.join(tmp, "back")) == [] and len(read(os.path.join(tmp, "back"))) == 2)
        open(os.path.join(tmp, "back", "council-20261203-1", "transcript.md"), "a").write("!")
        check("a changed result is caught", any("changed after" in p for p in problems(os.path.join(tmp, "back"))))
        shutil.rmtree(os.path.join(home, "council-20261203-1"))
        os.makedirs(os.path.join(home, "review-20261204-1-pr"))
        open(os.path.join(home, "review-20261204-1-pr", "origin.json"), "w").write("{}")
        p = problems(home)
        check("a missing folder and a missing line are both reported", any("no folder" in x for x in p) and any("no line" in x for x in p))
        stamp(os.path.join(home, "review-20261204-1-pr"), pr=12, issue="yed-9")
        record(os.path.join(home, "review-20261204-1-pr"))
        last = read(home)["review-20261204-1-pr"]
        check("a run records the checkout it ran on", last["sha"] == _git("rev-parse", "HEAD") and (last["pr"], last["issue"]) == (12, "YED-9"))
        record(os.path.join(tmp, "nowhere", "x"))
        check("a ledger that cannot be written does not raise", True)
    print(f"selftest: {sum(res)}/{len(res)} passed")
    return 0 if all(res) else 1


def main(argv: list[str]) -> int:
    if argv[:1] == ["--selftest"]:
        return selftest()
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("runs"); r.add_argument("--pr", type=int); r.add_argument("--issue"); r.add_argument("--json", action="store_true")
    sub.add_parser("check")
    sub.add_parser("import")
    z = sub.add_parser("archive"); z.add_argument("--upload", action="store_true"); z.add_argument("--out", default=os.path.expanduser("~/.esep/archive"))
    b = sub.add_parser("restore"); b.add_argument("file"); b.add_argument("dir")
    a = ap.parse_args(argv)
    if a.cmd == "runs":
        return cmd_runs(a)
    if a.cmd == "check":
        found = problems(RUNS_DIR)
        print("\n".join(found) or "every run has a line and every hash matches")
        return 1 if found else 0
    if a.cmd == "restore":
        found = restore(a.file, a.dir)
        print("\n".join(found) or f"restored {len(folders(a.dir))} runs, every hash matches")
        return 1 if any("changed after" in f or "no folder" in f for f in found) else 0
    n = import_from([os.path.join(w, ".claude", ".state", "alt") for w in worktrees()], RUNS_DIR)
    print(f"import: {n['copied']} copied, {n['already here']} already here, {len(n['differs'])} with a taken name and other content")
    for d in n["differs"]:
        print(f"  {d}")
    if a.cmd == "archive":
        path, digest = archive(RUNS_DIR, a.out)
        print(f"{path} · {os.path.getsize(path) / 1e6:.1f} MB · sha256 {digest}")
        if a.upload:
            print(f"uploaded and read back: {upload(path, digest)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
