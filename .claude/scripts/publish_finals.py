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
  publish_finals.py <file>... [--event NAME] [--dry-run]
  publish_finals.py --selftest
Files only, never folders (a folder sweep picked up recordings and vendor decks in review): each file
must be a regular file (no symlinks) with a final type (pdf, html, png, jpg, svg, gif, webp). All files
in one call belong to one event. Files are staged in `.partial-<stamp>-<host>` and renamed into place
only after every hash checks, so a failed publish never looks like the newest final.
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

FINAL_SUFFIXES = {".pdf", ".html", ".htm", ".png", ".jpg", ".jpeg", ".svg", ".gif", ".webp"}
FINALS_DIRNAME = "ESEP Finals"


class PublishError(Exception):
    pass


def drive_app_running():
    """Is the Google Drive app up? Its CloudStorage folder stays mounted after the app quits, but
    nothing in it syncs, and new folders fail with EDEADLK (esep-mini, 20 Dec)."""
    try:
        return subprocess.run(["pgrep", "-x", "Google Drive"], capture_output=True).returncode == 0
    except OSError:
        return False


def finals_root(env=None, home=None, running=drive_app_running):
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
        if not running():
            raise PublishError("the Google Drive app is not running on this machine: open it (and set it to "
                               "open at login); finals written now would not sync")
        root = drives[0] / FINALS_DIRNAME
    if not root.is_dir():
        # Never create the root: two machines creating it at once made two same-named Drive folders
        # (18 Dec), each machine then saw only its own. Create it once, in Drive, and let it sync.
        raise PublishError(f"finals root does not exist here yet: {root}. Create '{root.name}' once in "
                           "Drive (or wait for it to sync to this machine); this script never creates it")
    return root


def event_name_for(path):
    """The `Event Content/<event>` folder a path sits in, or None."""
    parts = pathlib.Path(path).resolve().parts
    for i, p in enumerate(parts[:-1]):
        if p == "Event Content" and i + 1 < len(parts) - 1:
            return parts[i + 1]
    return None


def collect(paths):
    """(source, name) pairs: regular files of a final type, unique names. Anything else is an error."""
    out, seen = [], set()
    for p in map(pathlib.Path, paths):
        if p.is_symlink() or not p.is_file():
            raise PublishError(f"not a regular file (folders and symlinks are refused): {p}")
        if p.suffix.lower() not in FINAL_SUFFIXES:
            raise PublishError(f"not a final type ({', '.join(sorted(FINAL_SUFFIXES))}): {p}")
        if p.name in seen:
            raise PublishError(f"two files named {p.name}: publish them in separate calls")
        seen.add(p.name)
        out.append((p, p.name))
    if not out:
        raise PublishError("nothing to publish")
    return out


def check_event(event):
    if not event or event in (".", "..") or "/" in event or "\\" in event or event.startswith("."):
        raise PublishError(f"bad event name: {event!r}")
    return event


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
    if not event:
        found = {event_name_for(src) for src, _ in items}
        if None in found or len(found) != 1:
            raise PublishError("cannot tell one event from these files: pass --event, or publish files "
                               f"from a single 'Event Content/<event>/' folder (found {sorted(map(str, found))})")
        event = found.pop()
    event = check_event(event)
    root = pathlib.Path(root) if root else finals_root()
    stamp = (now or dt.datetime.now(dt.timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    host = (host or host_name()).split(".")[0]
    dest = root / event / f"{stamp}-{host}"
    report = {"ok": False, "event": event, "dest": str(dest), "dry_run": dry_run,
              "files": [{"src": str(s), "name": n} for s, n in items]}
    if dry_run:
        report["ok"] = True
        return report
    if dest.exists():
        raise FileExistsError(f"write-once: {dest} already exists")
    staging = dest.with_name(".partial-" + dest.name)
    staging.mkdir(parents=True, exist_ok=False)
    manifest = {"event": event, "host": host, "published_utc": stamp, "git": git_sha(items[0][0]), "files": []}
    for src, name in items:
        target = staging / name
        shutil.copy2(src, target)
        want = sha256(src)
        if sha256(target) != want:
            raise PublishError(f"hash mismatch after copy, left in {staging}: {name}")
        manifest["files"].append({"name": name, "sha256": want, "bytes": target.stat().st_size, "src": str(src)})
    (staging / "MANIFEST.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    staging.rename(dest)  # the finished folder appears only once every file has checked out
    report["ok"] = True
    report["count"] = len(items)
    return report


def selftest():
    checks = []

    def ck(name, cond):
        checks.append((name, bool(cond)))

    def raises(fn, exc=PublishError):
        try:
            fn()
        except exc:
            return True
        return False

    with tempfile.TemporaryDirectory() as t:
        t = pathlib.Path(t)
        ev = t / "repo" / "Event Content" / "12 10 26 Some Event?"
        other = t / "repo" / "Event Content" / "12 09 26 Other"
        (ev / "post-event").mkdir(parents=True)
        other.mkdir(parents=True)
        (ev / "carousel.html").write_text("<html></html>")
        (ev / "carousel.pdf").write_bytes(b"%PDF-1.4 x")
        (ev / "post-event" / "carousel.pdf").write_bytes(b"%PDF-1.4 y")
        (ev / "notes.txt").write_text("transcript, not a final")
        (ev / ".env").write_text("KEY=secret")
        (other / "o.pdf").write_bytes(b"o")
        (ev / "link.pdf").symlink_to(ev / "carousel.pdf")
        drive = t / "Drive"
        drive.mkdir()
        now = dt.datetime(2026, 12, 18, 15, 0, tzinfo=dt.timezone.utc)

        def pub(files, **kw):
            return publish(files, root=drive, now=now, **kw)


        ck("event name: read from the Event Content/<event> folder",
           event_name_for(ev / "carousel.pdf") == "12 10 26 Some Event?")
        ck("event name: None outside Event Content", event_name_for(t / "x.pdf") is None)

        r = pub([ev / "carousel.pdf", ev / "carousel.html"], host="esep-mini.local")
        dest = pathlib.Path(r["dest"])
        ck("publish: write-once folder named <event>/<UTC stamp>-<short host>",
           dest == drive / "12 10 26 Some Event?" / "20261218T150000Z-esep-mini")
        ck("publish: files copied byte for byte", (dest / "carousel.pdf").read_bytes() == b"%PDF-1.4 x")
        m = json.loads((dest / "MANIFEST.json").read_text())
        ck("publish: manifest lists each file with its sha256",
           {f["name"] for f in m["files"]} == {"carousel.pdf", "carousel.html"}
           and all(len(f["sha256"]) == 64 for f in m["files"]))
        ck("publish: no .partial staging folder is left after success",
           not any(p.name.startswith(".partial-") for p in dest.parent.iterdir()))
        ck("publish: the same stamp folder is never reused",
           raises(lambda: pub([ev / "carousel.pdf"], host="esep-mini"), FileExistsError))

        ck("refused: a folder (no sweeping)", raises(lambda: pub([ev], host="h")))
        ck("refused: a non-final type (.txt)", raises(lambda: pub([ev / "notes.txt"], host="h")))
        ck("refused: .env, named explicitly", raises(lambda: pub([ev / ".env"], host="h")))
        ck("refused: a symlink", raises(lambda: pub([ev / "link.pdf"], host="h")))
        ck("refused: two files with the same name",
           raises(lambda: pub([ev / "carousel.pdf", ev / "post-event" / "carousel.pdf"], host="h")))
        ck("refused: files from two events with no --event",
           raises(lambda: pub([ev / "carousel.pdf", other / "o.pdf"], host="h")))
        ck("refused: a missing file", raises(lambda: pub([t / "missing.pdf"], host="h")))
        loose = t / "loose.pdf"
        loose.write_bytes(b"x")
        ck("refused: outside Event Content without --event", raises(lambda: pub([loose], host="h")))
        ck("refused: an --event that escapes the root",
           raises(lambda: pub([loose], event="../../etc", host="h"))
           and raises(lambda: pub([loose], event="..", host="h")))
        ck("--event: names the folder for a file outside Event Content",
           pub([loose], event="12 18 26 Debrief", host="h")["ok"])

        d = pub([ev / "carousel.pdf"], host="laptop", dry_run=True)
        ck("dry run: reports the plan and writes nothing",
           d["ok"] and not (drive / "12 10 26 Some Event?" / "20261218T150000Z-laptop").exists())

        home = t / "home"
        (home / "Library" / "CloudStorage" / "GoogleDrive-a@x" / "My Drive").mkdir(parents=True)
        ck("root: a root not yet synced here is an error, never created",
           raises(lambda: finals_root(env={}, home=home, running=lambda: True))
           and not (home / "Library/CloudStorage/GoogleDrive-a@x/My Drive/ESEP Finals").exists())
        (home / "Library" / "CloudStorage" / "GoogleDrive-a@x" / "My Drive" / "ESEP Finals").mkdir()
        ck("root: the one Drive account's My Drive/ESEP Finals",
           finals_root(env={}, home=home, running=lambda: True) == home / "Library/CloudStorage/GoogleDrive-a@x/My Drive/ESEP Finals")
        (home / "Library" / "CloudStorage" / "GoogleDrive-b@x" / "My Drive" / "ESEP Finals").mkdir(parents=True)
        ck("root: two Drive accounts is an error, not a guess", raises(lambda: finals_root(env={}, home=home, running=lambda: True)))
        (drive / "F").mkdir()
        ck("root: ESEP_FINALS_ROOT wins",
           finals_root(env={"ESEP_FINALS_ROOT": str(drive / "F")}, home=home) == drive / "F")
        (t / "home2/Library/CloudStorage/GoogleDrive-a@x/My Drive/ESEP Finals").mkdir(parents=True)
        ck("root: Drive app not running is an error, even with the folder present",
           raises(lambda: finals_root(env={}, home=t / "home2", running=lambda: False)))
        ck("root: no Drive at all is an error", raises(lambda: finals_root(env={}, home=t / "nohome")))

    fails = [n for n, ok in checks if not ok]
    for n, ok in checks:
        print(f"  {'✓' if ok else '✗'} {n}")
    print(f"selftest: {len(checks) - len(fails)}/{len(checks)} publish-finals cases pass")
    return 0 if not fails else 1


def main():
    if "--selftest" in sys.argv:
        return selftest()
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--event")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    try:
        report = publish(a.files, event=a.event, dry_run=a.dry_run)
    except (PublishError, OSError) as e:
        print(json.dumps({"ok": False, "error": str(e)}, indent=1))
        return 2
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
