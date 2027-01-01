#!/usr/bin/env python3
"""test_sandbox_settings: the Bash sandbox in .claude/settings.json stays on and stays narrow (ADR-22).

Settings are data, so a loosened one fails nothing by itself. This pins what ADR-22 decided: on, refusing to start
without it, `.env` unreadable to shell commands and to Claude's file tools, no catch-all site, and every exception
naming one script that exists. It reads the file; it does not start a sandbox.

Usage:  python3 .claude/scripts/test_sandbox_settings.py
"""
from __future__ import annotations

import copy
import json
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
ENV_PATHS = ("~/Documents/GitHub/*/.env", "~/Developer/*/.env")
WILD_OK = {"*.githubusercontent.com"}
SCRIPT = re.compile(r"(?:python3|\.venv/bin/python) (\.claude/scripts/[a-z_]+\.py)(?: \*)?")


def problems(settings: dict) -> list[str]:
    out = []
    box = settings.get("sandbox") or {}
    for key in ("enabled", "failIfUnavailable"):
        if box.get(key) is not True:
            out.append(f"sandbox.{key} is not true")
    unread = (box.get("filesystem") or {}).get("denyRead") or []
    deny = (settings.get("permissions") or {}).get("deny") or []
    for path in ("./.env", *ENV_PATHS):
        if path not in unread:
            out.append(f"sandbox.filesystem.denyRead lacks {path}")
    for rule in ("Read(/.env)", *(f"Read({p})" for p in ENV_PATHS)):
        if rule not in deny:
            out.append(f"permissions.deny lacks {rule}")
    for host in (box.get("network") or {}).get("allowedDomains") or []:
        if "*" in host and host not in WILD_OK:
            out.append(f"allowed site {host} is a wildcard")
    for cmd in box.get("excludedCommands") or []:
        m = SCRIPT.fullmatch(cmd)
        if cmd != "ssh esep-mini *" and not (m and os.path.isfile(os.path.join(ROOT, m.group(1)))):
            out.append(f"exception '{cmd}' is not one existing script")
    return out


def main() -> int:
    with open(os.path.join(ROOT, ".claude", "settings.json"), encoding="utf-8") as f:
        live = json.load(f)
    found = problems(live)
    for p in found:
        print(f"FAIL {p}")
    breaks = {
        "switched off": lambda s: s["sandbox"].update(enabled=False),
        "allowed to fail open": lambda s: s["sandbox"].pop("failIfUnavailable"),
        ".env readable by the shell": lambda s: s["sandbox"]["filesystem"]["denyRead"].remove("./.env"),
        ".env readable by the Read tool": lambda s: s["permissions"]["deny"].remove("Read(/.env)"),
        "any Supabase project": lambda s: s["sandbox"]["network"]["allowedDomains"].append("*.supabase.co"),
        "every python script": lambda s: s["sandbox"]["excludedCommands"].append("python3 *"),
        "a script that is not there": lambda s: s["sandbox"]["excludedCommands"].append("python3 .claude/scripts/nope.py *"),
    }
    missed = []
    for name, change in breaks.items():
        bad = copy.deepcopy(live)
        try:
            change(bad)
        except (KeyError, ValueError):
            pass
        if len(problems(bad)) <= len(found) and not found:
            missed.append(name)
            print(f"FAIL not caught: {name}")
    total = 1 + len(breaks)
    print(f"test_sandbox_settings: {total - bool(found) - len(missed)}/{total} passed")
    return 1 if found or missed else 0


if __name__ == "__main__":
    sys.exit(main())
