#!/usr/bin/env python3
"""Nightly upkeep on the mini: back up what exists only there, and trim its logs (YED-673 items 5 and 6).

  upkeep.py backup [--upload]   what would go to R2; --upload sends it and reads it back
  upkeep.py rotate [--apply]    which logs would go; --apply deletes and trims them
  upkeep.py --selftest

Backup: one .tar.gz a day to the private R2 bucket, under mini-backup/: 7 weekday files and 12 month files, each
overwritten a week or a year later, so nothing older than a year stays and storage stops growing. If something it expects
is missing, the archive goes to mini-backup/partial.tar.gz instead, so it can't replace a complete one.
Left out on purpose: secrets (.env, Gmail and Slack tokens: make new ones), the email run folders (they hold message
bodies, which ADR-18 keeps there only), and anything the laptop or Notion also has.
The archive holds email subjects, senders' names and short extracts. Cloudflare encrypts it at rest; we add no key.

Logs: run logs older than KEEP_DAYS go, except each job's newest (missed_runs.py reads it). A log that one process
keeps open (OPEN_LOGS; remote-control.out.log was 524 MB on 2 Jan) is cut to its last TAIL bytes, and only when that process
writes in append mode: otherwise it would go on writing at the old position and the file would be as long as before.
"""
import argparse
import hashlib
import io
import os
import re
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PRIVATE = Path(os.environ.get("ESEP_PRIVATE") or Path.home() / "Developer/esep-private")
LOGS = Path.home() / "Library/Logs/esep-runner"
ONLY_HERE = [".claude/.state/" + name for name in ("email", "sweeps", "market-briefs", "telemetry", "pii-refusals.jsonl")]
DATABASES = ["factory/runs.sqlite"]   # under PRIVATE
NEVER = re.compile(r"(^|/)\.env|token|secret|oauth|\.pem$|\.key$", re.I)
BODIES = re.compile(r"^\.claude/\.state/email/runs/")
OPEN_LOGS = ("remote-control.out.log", "remote-control.err.log")
RUN_LOG = re.compile(r"^(?P<job>[a-z-]+)-\d{8}T\d{6}Z\.log$")
OFTEN = {"gate-watch", "sync", "build-dispatch", "email", "email-heartbeat"}   # many runs a day
KEEP_DAYS, KEEP_DAYS_OFTEN = 180, 30
BIG, TAIL = 50_000_000, 5_000_000
MAC_APPEND = 0x8


def build(root, private):
    """(archive bytes, file count, what is missing). Databases go through sqlite's own backup, so a copy taken while
    one is being written is still whole."""
    out, count, missing = io.BytesIO(), 0, []
    with tarfile.open(fileobj=out, mode="w:gz") as tar, tempfile.TemporaryDirectory() as tmp:
        for name in ONLY_HERE:
            top = root / name
            files = [top] if top.is_file() else sorted(p for p in top.rglob("*") if p.is_file() and not p.is_symlink())
            if not files:
                missing.append(name)
            for p in files:
                inside = str(p.relative_to(root))
                if not NEVER.search(inside) and not BODIES.match(inside):
                    tar.add(p, inside)
                    count += 1
        for name in DATABASES:
            if not (private / name).is_file():
                missing.append(name)
                continue
            copy = Path(tmp) / Path(name).name
            source, target = sqlite3.connect(f"file:{private / name}?mode=ro", uri=True), sqlite3.connect(copy)
            with target:
                source.backup(target)
            source.close()
            target.close()
            tar.add(copy, f"private/{name}")
            count += 1
    return out.getvalue(), count, missing


def keys(now):
    return [f"mini-backup/daily/{now:%u-%a}.tar.gz".lower(), f"mini-backup/monthly/{now:%m-%b}.tar.gz".lower()]


def backup(args, root=ROOT, private=PRIVATE, store=None, now=None):
    data, count, missing = build(root, private)
    print(f"backup: {count} files, {len(data) / 1e6:.1f} MB compressed" + (f"; missing: {', '.join(missing)}" if missing else ""))
    targets = ["mini-backup/partial.tar.gz"] if missing else keys(now or datetime.now())
    if not count:
        print("backup: nothing found to back up")
        return 1
    if not args.upload:
        print(f"backup: would write {' and '.join(targets)} (nothing sent; --upload sends)")
        return 0
    if store is None:
        sys.path.insert(0, str(ROOT / ".claude/scripts"))
        import dockb_common as common
        client, bucket = common.r2_client(), common.env()["R2_BUCKET"]
        store = (lambda k, d: client.put_object(Bucket=bucket, Key=k, Body=d),
                 lambda k: client.get_object(Bucket=bucket, Key=k)["Body"].read())
    put, get = store
    for key in targets:
        put(key, data)
        back = get(key)
        if hashlib.sha256(back).digest() != hashlib.sha256(data).digest():
            print(f"backup: {key} does not read back as sent")
            return 1
        with tarfile.open(fileobj=io.BytesIO(back)) as tar:
            print(f"backup: {key} sent, read back and opened ({len(tar.getnames())} files)")
    return 1 if missing else 0


def old_logs(folder, now):
    """Run logs past their age, never a job's newest."""
    by_job = defaultdict(list)
    for p in folder.iterdir():
        found = RUN_LOG.match(p.name)
        if found and p.is_file():
            by_job[found["job"]].append(p)
    out = []
    for job, files in by_job.items():
        days = KEEP_DAYS_OFTEN if job in OFTEN else KEEP_DAYS
        out += [p for p in sorted(files)[:-1] if now - p.stat().st_mtime > days * 86400]
    return sorted(out)


def append_only(path, run=subprocess.run):
    """True only when lsof shows that no process can write to this file, or that each one that can appends. Anything
    unclear is False. (MAC_APPEND: the bit in lsof's flags on a Mac.)"""
    done = run(["/usr/sbin/lsof", "+fg", "-F", "aG", "--", str(path)], capture_output=True, text=True, timeout=60)
    if done.returncode not in (0, 1) or done.stderr.strip() or (done.returncode == 1) != (not done.stdout.strip()):
        return False
    waiting = False   # a writer whose flags have not been seen yet
    for line in done.stdout.splitlines() + ["f"]:
        if line[:1] in "pfa" and waiting:
            return False
        if line[:1] == "a":
            waiting = line[1:].strip() in ("w", "u")
        elif line[:1] == "G" and waiting:
            try:
                waiting = not int(line[1:].split(";")[0], 16) & MAC_APPEND
            except ValueError:
                return False
            if waiting:
                return False
    return True


def rotate(args, folder=LOGS, now=None, safe=append_only):
    gone = old_logs(folder, now or time.time())
    big = [p for p in (folder / name for name in OPEN_LOGS) if p.is_file() and not p.is_symlink() and p.stat().st_size > BIG]
    verb = "deleted" if args.apply else "would delete"
    print(f"rotate: {verb} {len(gone)} run logs, {sum(p.stat().st_size for p in gone) / 1e6:.1f} MB")
    if args.apply:
        for p in gone:
            p.unlink()
    failed = 0
    for p in big:
        size = p.stat().st_size
        if not safe(p):
            print(f"rotate: {p.name} ({size / 1e6:.0f} MB) left alone: not sure its process appends")
            failed = 1
        elif args.apply:
            with open(p, "rb") as handle:
                handle.seek(-TAIL, os.SEEK_END)
                tail = handle.read()
            p.with_suffix(".previous").write_bytes(tail)
            os.truncate(p, 0)
            print(f"rotate: {p.name} cut from {size / 1e6:.0f} MB; its last {TAIL / 1e6:.0f} MB are in {p.stem}.previous")
        else:
            print(f"rotate: would cut {p.name} ({size / 1e6:.0f} MB) to its last {TAIL / 1e6:.0f} MB")
    return failed


def selftest():
    results = []

    def expect(name, good):
        results.append(bool(good))
        print(("PASS " if good else "FAIL ") + name)

    with tempfile.TemporaryDirectory() as tmp:
        root, private, logs = Path(tmp) / "repo", Path(tmp) / "private", Path(tmp) / "logs"
        for name in (".claude/.state/email/senders.json", ".claude/.state/email/gmail-token.json", ".claude/.state/email/runs/r1/batch.json", ".claude/.state/sweeps/d/a.json",
                     ".claude/.state/market-briefs/b.md", ".claude/.state/telemetry/t.jsonl", ".claude/.state/pii-refusals.jsonl",
                     ".claude/.state/notion-export-live/x.md", ".env"):
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text("x")
        (private / "factory").mkdir(parents=True)
        db = sqlite3.connect(private / "factory/runs.sqlite")
        db.execute("create table runs (id)")
        db.execute("insert into runs values (1)")
        db.commit()
        data, count, missing = build(root, private)
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            names = tar.getnames()
            tar.extract("private/factory/runs.sqlite", Path(tmp) / "back")
        expect("the mini-only files are in, the rest is not", count == 6 and not missing and not any("notion-export" in n for n in names))
        expect("no email run folder goes in", not any("/runs/" in n for n in names))
        expect("no secret goes in", not any("token" in n or ".env" in n for n in names))
        expect("the database copy opens, taken while another connection holds it",
               sqlite3.connect(Path(tmp) / "back/private/factory/runs.sqlite").execute("select count(*) from runs").fetchone() == (1,))
        bucket, yes, no = {}, argparse.Namespace(upload=True, apply=True), argparse.Namespace(upload=False, apply=False)
        day = datetime(2027, 1, 4)
        expect("without --upload nothing is sent", backup(no, root, private, (bucket.__setitem__, bucket.get), day) == 0 and not bucket)
        expect("--upload writes the weekday and month files and reads them back",
               backup(yes, root, private, (bucket.__setitem__, bucket.get), day) == 0
               and sorted(bucket) == ["mini-backup/daily/1-mon.tar.gz", "mini-backup/monthly/01-jan.tar.gz"])
        expect("a file that reads back wrong fails", backup(yes, root, private, (bucket.__setitem__, lambda _k: b"cut"), day) == 1)
        (root / ".claude/.state/market-briefs/b.md").unlink()
        whole = dict(bucket)
        codes = {backup(yes, root, private, (bucket.__setitem__, bucket.get), datetime(2027, 1, d)) for d in range(4, 12)}
        expect("a missing folder fails and never replaces a complete backup", codes == {1}
               and {k: v for k, v in bucket.items() if "partial" not in k} == whole and "mini-backup/partial.tar.gz" in bucket)
        db.close()

        logs.mkdir()
        now = time.time()
        for name, days in (("sync-20261101T000000Z.log", 62), ("sync-20261220T000000Z.log", 13), ("sweep-20261101T000000Z.log", 62),
                           ("sweep-20261230T000000Z.log", 3), ("smoke-20260601T000000Z.log", 215), ("launchd-sync-inputs.log", 300), ("ALERTS.txt", 300)):
            (logs / name).write_text("x")
            os.utime(logs / name, (now - days * 86400,) * 2)
        expect("frequent jobs keep 30 days, others 180, and the newest always stays",
               [p.name for p in old_logs(logs, now)] == ["sync-20261101T000000Z.log"])
        big = logs / "remote-control.out.log"
        global BIG, TAIL
        was, BIG, TAIL = (BIG, TAIL), 1000, 100
        big.write_bytes(b"a" * 2000 + b"z" * 100)
        expect("without --apply nothing changes", rotate(no, logs, now) == 0 and big.stat().st_size == 2100 and (logs / "sync-20261101T000000Z.log").exists())
        newest = logs / "sweep-20261230T000000Z.log"
        newest.write_bytes(b"e" * 3000)
        os.utime(newest, (now - 3 * 86400,) * 2)
        rotate(yes, logs, now, lambda _p: False)
        expect("a job's newest log is never cut, however big", newest.stat().st_size == 3000)
        (logs / "sync-20261101T000000Z.log").write_text("x")
        os.utime(logs / "sync-20261101T000000Z.log", (now - 62 * 86400,) * 2)
        def lsof(out, code=0, err=""):
            return append_only("x", lambda *_a, **_k: subprocess.CompletedProcess([], code, out, err))
        expect("lsof: appending, or not open: safe", lsof("p1\nf1\naw\nG0xa;0x0\nf3\nar\nG0x1;0x0") and lsof("", 1))
        expect("lsof: not appending, no flags, unreadable flags or an error: not safe",
               not any((lsof("p1\nf1\naw\nG0x2;0x0"), lsof("p1\nf1\naw"), lsof("p1\nf1\naw\nf2\nar\nG0x8;0x0"),
                        lsof("p1\nf1\naw\nG?"), lsof("", 2), lsof("", 1, "lsof: status error"))))
        mac = sys.platform == "darwin"   # lsof's flag column is what the mini has; Linux differs
        for append, want in ((False, 1), (True, 0)):
            writer = subprocess.Popen([sys.executable, "-c", "import os,sys,time\nf=os.open(sys.argv[1], os.O_WRONLY | (os.O_APPEND if sys.argv[2]=='1' else 0))\n"
                                       "print('open', flush=True)\nsys.stdin.readline()\nos.write(f, b'next')", str(big), str(int(append))],
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            writer.stdout.readline()
            code = rotate(yes, logs, now, append_only if mac else lambda _p, a=append: a)
            writer.communicate("\n")
            if append:
                expect("an open log in append mode is cut, and its process goes on writing from the start",
                       code == want and big.read_bytes() == b"next" and (logs / "remote-control.out.previous").read_bytes() == b"z" * 100)
            else:
                expect("an open log not in append mode is left alone and reported", code == want and big.stat().st_size == 2100)
        expect("--apply deletes the old logs", not (logs / "sync-20261101T000000Z.log").exists() and (logs / "sweep-20261101T000000Z.log").exists())
        BIG, TAIL = was
    print(f"selftest: {sum(results)}/{len(results)} passed")
    return 0 if all(results) else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--selftest", action="store_true")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("backup").add_argument("--upload", action="store_true")
    sub.add_parser("rotate").add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.selftest:
        return selftest()
    if not args.command:
        parser.print_help()
        return 64
    return {"backup": backup, "rotate": rotate}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
