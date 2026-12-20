#!/usr/bin/env python3
"""Deliver finals another machine published to Drive into this checkout's Event Content folders (YED-621, ADR-20).

publish_finals.py writes each final once into Drive:

    <Drive>/My Drive/ESEP Finals/<event folder>/<UTC stamp>-<host>/<files> + MANIFEST.json

This script is the laptop's other half. It copies every complete publish from another host into

    <checkout>/Event Content/<event folder>/<files>

so the mini's post-event outputs sit beside the laptop's own. It copies and never moves: the Drive folder
remains the write-once record and the phone's copy. Rules:
  * A publish is taken only when every file in its MANIFEST is present here and its sha256 matches
    (Drive downloads files one at a time); otherwise it is PENDING and tried again on the next run.
  * Publishes from this host are skipped (their originals are already here), as are `.partial-*` folders.
  * A file already at the destination with the same hash is left alone. A different file of the same name
    is never overwritten: the incoming one goes to `Event Content/<event>/from-<stamp>-<host>/` and the
    run reports CONFLICT.
  * Each publish is ingested once: the ledger is .claude/.state/finals-ingested.json in the checkout.

Usage:
  ingest_finals.py [--checkout PATH] [--dry-run] [--summary]   # default checkout: the repo's main worktree
  ingest_finals.py --selftest
/freshen runs it on the laptop. Exit 0 when nothing failed (PENDING is not a failure), 2 on an error.
"""
import argparse
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from publish_finals import (FINAL_SUFFIXES, PublishError, check_event, finals_root,  # noqa: E402
                            host_name, sha256)

LEDGER = pathlib.Path(".claude/.state/finals-ingested.json")


def main_checkout():
    out = subprocess.run(["git", "worktree", "list", "--porcelain"], capture_output=True, text=True,
                         cwd=pathlib.Path(__file__).resolve().parent, check=True).stdout
    return pathlib.Path(out.split("\n", 1)[0].removeprefix("worktree ").strip())


def check_name(name):
    if not name or "/" in name or "\\" in name or name.startswith(".") or \
            pathlib.Path(name).suffix.lower() not in FINAL_SUFFIXES:
        raise PublishError(f"bad file name in manifest: {name!r}")
    return name


def copy_verified(src, dest, want):
    tmp = dest.with_name(f".ingest-{dest.name}")
    shutil.copy2(src, tmp)
    if sha256(tmp) != want:
        tmp.unlink()
        raise PublishError(f"hash mismatch copying {src}")
    tmp.rename(dest)


def ingest(root, checkout, me, dry_run=False):
    ledger_path = checkout / LEDGER
    done = set(json.loads(ledger_path.read_text())["ingested"]) if ledger_path.exists() else set()
    content = checkout / "Event Content"
    report = {"ingested": [], "pending": [], "conflicts": [], "errors": [], "skipped_own": 0}
    for pub in sorted(p for p in root.glob("*/*") if p.is_dir() and not p.name.startswith(".")):
        key = f"{pub.parent.name}/{pub.name}"
        if key in done:
            continue
        try:
            event = check_event(pub.parent.name)
            mpath = pub / "MANIFEST.json"
            if not mpath.is_file():
                report["pending"].append({"publish": key, "why": "no MANIFEST.json yet"})
                continue
            manifest = json.loads(mpath.read_text(encoding="utf-8"))
            folder_host = pub.name.split("-", 1)[1] if "-" in pub.name else ""
            if me.lower() in (str(manifest.get("host", "")).lower(), folder_host.lower()):
                report["skipped_own"] += 1
                continue
            files = [(check_name(f["name"]), f["sha256"]) for f in manifest["files"]]
            missing = [n for n, h in files if not (pub / n).is_file() or sha256(pub / n) != h]
            if missing:
                report["pending"].append({"publish": key, "why": f"not yet complete here: {missing}"})
                continue
            dest_dir = content / event
            plan = []
            for name, h in files:
                dest = dest_dir / name
                if dest.exists() and sha256(dest) == h:
                    continue
                if dest.exists():
                    dest = dest_dir / f"from-{pub.name}" / name
                    report["conflicts"].append({"publish": key, "file": name, "kept": str(dest_dir / name),
                                                "incoming": str(dest)})
                plan.append((pub / name, dest, h))
            if not dry_run:
                for src, dest, h in plan:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    copy_verified(src, dest, h)
                done.add(key)
            report["ingested"].append({"publish": key, "copied": [str(d) for _, d, _ in plan]})
        except (PublishError, OSError, ValueError, KeyError, TypeError) as e:
            report["errors"].append({"publish": key, "error": f"{type(e).__name__}: {e}"})
    if not dry_run and report["ingested"]:
        ledger_path.parent.mkdir(parents=True, exist_ok=True)
        ledger_path.write_text(json.dumps({"ingested": sorted(done)}, indent=1) + "\n", encoding="utf-8")
    report["ok"] = not report["errors"]
    return report


def selftest():
    checks = []

    def ck(name, cond):
        checks.append((name, bool(cond)))
        print(f"  {'✓' if cond else '✗'} {name}")

    with tempfile.TemporaryDirectory() as tmp:
        t = pathlib.Path(tmp)
        root, co = t / "Finals", t / "repo"
        (co / "Event Content").mkdir(parents=True)

        def publish(event, stamp, host, files, manifest_files=None):
            d = root / event / f"{stamp}-{host}"
            d.mkdir(parents=True)
            for n, body in files.items():
                (d / n).write_bytes(body)
            mf = manifest_files if manifest_files is not None else \
                [{"name": n, "sha256": sha256(d / n)} for n in files]
            (d / "MANIFEST.json").write_text(json.dumps({"host": host, "files": mf}))
            return d

        ev = "11 17 26 Stacksync x Supabase"
        publish(ev, "20261220T100000Z", "esep-mini", {"c.pdf": b"PDF1", "c.html": b"<h>"})
        r = ingest(root, co, "laptop", dry_run=True)
        ck("dry run: plans the copy, writes nothing",
           r["ingested"] and not (co / "Event Content" / ev).exists() and not (co / LEDGER).exists())
        r = ingest(root, co, "laptop")
        ck("a complete mini publish lands in Event Content/<event>/",
           (co / "Event Content" / ev / "c.pdf").read_bytes() == b"PDF1" and r["ok"])
        ck("the Drive copy stays (copy, never move)", (root / ev / "20261220T100000Z-esep-mini" / "c.pdf").exists())
        r = ingest(root, co, "laptop")
        ck("ledger: a publish is ingested once", not r["ingested"] and not r["pending"])

        publish(ev, "20261220T110000Z", "Laptop", {"own.pdf": b"X"})
        d = publish(ev, "20261220T110001Z", "Mac", {"own2.pdf": b"Y"})
        d.rename(d.with_name("20261220T110001Z-laptop"))
        r = ingest(root, co, "laptop")
        ck("own host's publishes are skipped (case-insensitive; manifest host or folder suffix)",
           r["skipped_own"] == 2 and not (co / "Event Content" / ev / "own.pdf").exists()
           and not (co / "Event Content" / ev / "own2.pdf").exists())

        d = publish("E2", "20261220T120000Z", "esep-mini", {"a.pdf": b"A"},
                    manifest_files=[{"name": "a.pdf", "sha256": "0" * 64}])
        r = ingest(root, co, "laptop")
        ck("hash not matching yet is PENDING, nothing copied",
           r["pending"] and not (co / "Event Content" / "E2").exists() and r["ok"])
        (d / "MANIFEST.json").write_text(json.dumps({"host": "esep-mini", "files": [
            {"name": "a.pdf", "sha256": sha256(d / "a.pdf")}, {"name": "b.pdf", "sha256": "1" * 64}]}))
        r = ingest(root, co, "laptop")
        ck("a file not downloaded yet is PENDING", r["pending"] and not (co / "Event Content" / "E2").exists())

        (root / "E3" / ".partial-20261220T130000Z-esep-mini").mkdir(parents=True)
        (root / "E3" / "20261220T130001Z-esep-mini").mkdir(parents=True)
        r = ingest(root, co, "laptop")
        ck(".partial folders are ignored; no MANIFEST yet is PENDING",
           [p["publish"] for p in r["pending"] if p["publish"].startswith("E3")] == ["E3/20261220T130001Z-esep-mini"])

        (co / "Event Content" / "E4").mkdir()
        (co / "Event Content" / "E4" / "same.pdf").write_bytes(b"S")
        (co / "Event Content" / "E4" / "mine.pdf").write_bytes(b"LAPTOP")
        publish("E4", "20261220T140000Z", "esep-mini", {"same.pdf": b"S", "mine.pdf": b"MINI"})
        r = ingest(root, co, "laptop")
        e4 = co / "Event Content" / "E4"
        ck("same file already there: left alone", (e4 / "same.pdf").read_bytes() == b"S"
           and not (e4 / "from-20261220T140000Z-esep-mini" / "same.pdf").exists())
        ck("different file of the same name: never overwritten, incoming goes to from-<publish>/, CONFLICT",
           (e4 / "mine.pdf").read_bytes() == b"LAPTOP"
           and (e4 / "from-20261220T140000Z-esep-mini" / "mine.pdf").read_bytes() == b"MINI"
           and len(r["conflicts"]) == 1)

        publish("E5", "20261220T150000Z", "esep-mini", {"x.pdf": b"X"},
                manifest_files=[{"name": "../../escape.pdf", "sha256": "0" * 64}])
        publish("..", "20261220T150000Z", "esep-mini", {"y.pdf": b"Y"})
        r = ingest(root, co, "laptop")
        ck("a manifest name with a path, or a bad event folder, is an error and writes nothing",
           len(r["errors"]) >= 1 and not r["ok"] and not (t / "escape.pdf").exists()
           and not (co / "escape.pdf").exists())

    fails = [n for n, ok in checks if not ok]
    print(f"selftest: {len(checks) - len(fails)}/{len(checks)} ingest-finals cases pass")
    return 1 if fails else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--checkout", help="repo checkout whose Event Content/ receives the finals")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--summary", action="store_true", help="one line instead of the JSON report (for /freshen)")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    try:
        report = ingest(finals_root(), pathlib.Path(a.checkout) if a.checkout else main_checkout(), host_name(),
                        dry_run=a.dry_run)
    except (PublishError, OSError, subprocess.SubprocessError) as e:
        print(f"ERROR {e}" if a.summary else json.dumps({"ok": False, "error": str(e)}, indent=1))
        return 2
    if a.summary:
        print(f"{len(report['ingested'])} new, {len(report['pending'])} pending, "
              f"{len(report['conflicts'])} conflicts, {len(report['errors'])} errors")
    else:
        print(json.dumps(report, indent=1))
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())
