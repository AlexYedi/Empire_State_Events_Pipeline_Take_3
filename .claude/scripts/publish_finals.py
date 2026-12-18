#!/usr/bin/env python3
"""Copy finished event outputs one way into Google Drive, write-once (YED-621, ADR-20).

No live sync between the laptop and the mini (Alex, 18 Dec): each run writes in its own checkout or
worktree, and the finals it produces are copied here into a new, never-reused folder:

    <Drive>/My Drive/ESEP Finals/<event folder>/<UTC stamp>-<host>/<files> + MANIFEST.json

Drive for desktop then puts them on the laptop and the phone. Nothing here overwrites, deletes or
reads back from Drive into a checkout, so two machines can never clobber each other.

The finals root is $ESEP_FINALS_ROOT, else the one Google Drive account under
~/Library/CloudStorage. Zero or several accounts, or a root that is not writable, is an error
(exit 2): a final that silently stays on one machine is the failure this exists to prevent.

Usage:
  publish_finals.py <file-or-dir>... [--event NAME] [--dry-run]   # dirs: final types only, recursive
  publish_finals.py --selftest
Prints a JSON report. render_carousel.py calls publish() after every passing render of a file
inside an `Event Content/` folder.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import pathlib
import shutil
import socket
import subprocess
import sys
import tempfile

FINAL_SUFFIXES = {".pdf", ".html", ".htm", ".png", ".jpg", ".jpeg", ".svg", ".gif", ".mp4", ".webp"}
FINALS_DIRNAME = "ESEP Finals"
SKIP_PREFIXES = (".probe-", ".x-export-")  # render_carousel temp files


class PublishError(Exception):
    pass


def finals_root(env=None, home=None):
    env = os.environ if env is None else env
    if env.get("ESEP_FINALS_ROOT"):
        root = pathlib.Path(env["ESEP_FINALS_ROOT"]).expanduser()
    else:
        cloud = pathlib.Path(home or pathlib.Path.home()) / "Library" / "CloudStorage"
        drives = sorted(cloud.glob("GoogleDrive-*/My Drive")) if cloud.is_dir() else []
        if len(drives) != 1:
            raise PublishError(
                f"expected exactly one Google Drive account under {cloud}, found {len(drives)}; "
                "set ESEP_FINALS_ROOT to the folder finals should go to")
        root = drives[0] / FINALS_DIRNAME
    if not root.parent.is_dir():
        raise PublishError(f"finals root's parent does not exist: {root.parent}")
    return root


def event_name_for(path):
    """The `Event Content/<event>` folder a path sits in, or None."""
    parts = pathlib.Path(path).resolve().parts
    for i, p in enumerate(parts[:-1]):
        if p == "Event Content" and i + 1 < len(parts) - 1:
            return parts[i + 1]
    return None


def collect(paths):
    """(source, relative name) pairs. Files are taken as given; dirs contribute final types only."""
    out = []
    for p in map(pathlib.Path, paths):
        if p.is_file():
            out.append((p, p.name))
        elif p.is_dir():
            for f in sorted(p.rglob("*")):
                if (f.is_file() and f.suffix.lower() in FINAL_SUFFIXES
                        and not f.name.startswith(SKIP_PREFIXES)
                        and not any(part.startswith(".") for part in f.relative_to(p).parts)):
                    out.append((f, str(f.relative_to(p))))
        else:
            raise PublishError(f"not found: {p}")
    if not out:
        raise PublishError("nothing to publish")
    return out


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def host_name():
    """macOS LocalHostName (alexs-macbook-pro-2, esep-mini) beats gethostname(), which can be just 'Mac'."""
    try:
        name = subprocess.run(["scutil", "--get", "LocalHostName"], capture_output=True, text=True, check=False,
                              timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        name = ""
    return name or socket.gethostname()


def git_sha(path):
    try:
        return subprocess.run(["git", "-C", str(pathlib.Path(path).parent), "rev-parse", "--short", "HEAD"],
                              capture_output=True, text=True, timeout=10, check=False).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def publish(paths, event=None, dry_run=False, root=None, now=None, host=None):
    items = collect(paths)
    event = event or event_name_for(items[0][0])
    if not event:
        raise PublishError("cannot tell the event: pass --event or publish from inside 'Event Content/<event>/'")
    root = pathlib.Path(root) if root else finals_root()
    stamp = (now or dt.datetime.now(dt.UTC)).strftime("%Y%m%dT%H%M%SZ")
    host = (host or host_name()).split(".")[0]
    dest = root / event / f"{stamp}-{host}"
    report = {"ok": False, "event": event, "dest": str(dest), "dry_run": dry_run,
              "files": [{"src": str(s), "name": n} for s, n in items]}
    if dry_run:
        report["ok"] = True
        return report
    dest.mkdir(parents=True, exist_ok=False)  # write-once: a reused folder is an error, never a merge
    manifest = {"event": event, "host": host, "published_utc": stamp, "git": git_sha(items[0][0]), "files": []}
    for src, name in items:
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target)
        want = sha256(src)
        if sha256(target) != want:
            raise PublishError(f"hash mismatch after copy: {target}")
        manifest["files"].append({"name": name, "sha256": want, "bytes": target.stat().st_size, "src": str(src)})
    (dest / "MANIFEST.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    report["ok"] = True
    report["count"] = len(items)
    return report


def selftest():
    checks = []

    def ck(name, cond):
        checks.append((name, bool(cond)))

    with tempfile.TemporaryDirectory() as t:
        t = pathlib.Path(t)
        ev = t / "repo" / "Event Content" / "12 10 26 Some Event?"
        (ev / "post-event").mkdir(parents=True)
        (ev / "carousel.html").write_text("<html></html>")
        (ev / "carousel.pdf").write_bytes(b"%PDF-1.4 x")
        (ev / "post-event" / "notes.txt").write_text("transcript, not a final")
        (ev / "post-event" / "slide.png").write_bytes(b"png")
        (ev / ".probe-abc.html").write_text("temp")
        drive = t / "Drive"
        drive.mkdir()
        now = dt.datetime(2026, 12, 18, 15, 0, tzinfo=dt.UTC)

        ck("event name: read from the Event Content/<event> folder",
           event_name_for(ev / "carousel.pdf") == "12 10 26 Some Event?")
        ck("event name: None outside Event Content", event_name_for(t / "x.pdf") is None)

        names = sorted(n for _, n in collect([ev]))
        ck("collect: a folder yields final types only, skipping text and render temp files",
           names == ["carousel.html", "carousel.pdf", "post-event/slide.png"])

        r = publish([ev / "carousel.pdf", ev / "carousel.html"], root=drive, now=now, host="esep-mini.local")
        dest = pathlib.Path(r["dest"])
        ck("publish: write-once folder named <event>/<UTC stamp>-<short host>",
           dest == drive / "12 10 26 Some Event?" / "20261218T150000Z-esep-mini")
        ck("publish: files copied byte for byte",
           (dest / "carousel.pdf").read_bytes() == b"%PDF-1.4 x")
        m = json.loads((dest / "MANIFEST.json").read_text())
        ck("publish: manifest lists each file with its sha256",
           {f["name"] for f in m["files"]} == {"carousel.pdf", "carousel.html"}
           and all(len(f["sha256"]) == 64 for f in m["files"]))

        try:
            publish([ev / "carousel.pdf"], root=drive, now=now, host="esep-mini")
            ck("publish: the same stamp folder is never reused", False)
        except FileExistsError:
            ck("publish: the same stamp folder is never reused", True)

        d = publish([ev], root=drive, now=now, host="laptop", dry_run=True)
        ck("dry run: reports the plan and writes nothing",
           d["ok"] and not (drive / "12 10 26 Some Event?" / "20261218T150000Z-laptop").exists())

        try:
            publish([t / "loose.pdf"], root=drive)
            ck("publish: a missing file is an error", False)
        except PublishError:
            ck("publish: a missing file is an error", True)

        loose = t / "loose.pdf"
        loose.write_bytes(b"x")
        try:
            publish([loose], root=drive)
            ck("publish: no event outside Event Content without --event is an error", False)
        except PublishError:
            ck("publish: no event outside Event Content without --event is an error", True)

        home = t / "home"
        (home / "Library" / "CloudStorage" / "GoogleDrive-a@x" / "My Drive").mkdir(parents=True)
        ck("root: the one Drive account's My Drive/ESEP Finals",
           finals_root(env={}, home=home) == home / "Library/CloudStorage/GoogleDrive-a@x/My Drive/ESEP Finals")
        (home / "Library" / "CloudStorage" / "GoogleDrive-b@x" / "My Drive").mkdir(parents=True)
        try:
            finals_root(env={}, home=home)
            ck("root: two Drive accounts is an error, not a guess", False)
        except PublishError:
            ck("root: two Drive accounts is an error, not a guess", True)
        ck("root: ESEP_FINALS_ROOT wins",
           finals_root(env={"ESEP_FINALS_ROOT": str(drive / "F")}, home=home) == drive / "F")
        try:
            finals_root(env={}, home=t / "nohome")
            ck("root: no Drive at all is an error", False)
        except PublishError:
            ck("root: no Drive at all is an error", True)

    fails = [n for n, ok in checks if not ok]
    for n, ok in checks:
        print(f"  {'✓' if ok else '✗'} {n}")
    print(f"selftest: {len(checks) - len(fails)}/{len(checks)} publish-finals cases pass")
    return 0 if not fails else 1


def main():
    if "--selftest" in sys.argv:
        return selftest()
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--event")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    try:
        report = publish(a.paths, event=a.event, dry_run=a.dry_run)
    except (PublishError, OSError) as e:
        print(json.dumps({"ok": False, "error": str(e)}, indent=1))
        return 2
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
