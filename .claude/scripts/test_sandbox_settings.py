#!/usr/bin/env python3
"""test_sandbox_settings: the Bash sandbox in .claude/settings.json is exactly the one ADR-22 reviewed.

Settings are data, so a loosened one fails nothing by itself. Any change to the sandbox block or the `Read(...)` deny
rules has to be made twice, here and in the settings, which puts it in front of a reviewer as a policy change. Both
files are owner-reviewed. This reads the file; it does not start a sandbox.

Usage:  python3 .claude/scripts/test_sandbox_settings.py
"""
from __future__ import annotations

import copy
import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
REVIEWED = {
    "sandbox": {
        "enabled": True,
        "failIfUnavailable": True,
        "allowUnsandboxedCommands": True,
        "enableWeakerNetworkIsolation": True,
        "filesystem": {
            "denyRead": [
                "./**/.env",
                "./**/.env.save",
                "./**/.env.local",
                "./**/.env.secrets",
                "./**/.env.*.local",
                "./**/.env.*.old-merged",
                "./**/.envrc",
                "~/Documents/GitHub/**/.env",
                "~/Documents/GitHub/**/.env.save",
                "~/Documents/GitHub/**/.env.local",
                "~/Documents/GitHub/**/.env.secrets",
                "~/Documents/GitHub/**/.env.*.local",
                "~/Documents/GitHub/**/.env.*.old-merged",
                "~/Documents/GitHub/**/.envrc",
                "~/Developer/**/.env",
                "~/Developer/**/.env.save",
                "~/Developer/**/.env.local",
                "~/Developer/**/.env.secrets",
                "~/Developer/**/.env.*.local",
                "~/Developer/**/.env.*.old-merged",
                "~/Developer/**/.envrc"
            ],
            "allowWrite": [
                "~/Documents/GitHub/esep-wt-*",
                "~/Documents/GitHub/Empire_State_Events_Pipeline_Take_3/.git",
                "~/Developer/Empire_State_Events_Pipeline_Take_3/.git",
                "~/Developer/Empire_State_Events_Pipeline_Take_3-rc/.git",
                "~/.claude/event-claims",
                "/private/tmp/claude-501",
                "/private/var/folders"
            ],
            "denyWrite": [
                "~/Documents/GitHub/Empire_State_Events_Pipeline_Take_3/.git/hooks",
                "~/Documents/GitHub/Empire_State_Events_Pipeline_Take_3/.git/config",
                "~/Developer/Empire_State_Events_Pipeline_Take_3/.git/hooks",
                "~/Developer/Empire_State_Events_Pipeline_Take_3/.git/config",
                "~/Developer/Empire_State_Events_Pipeline_Take_3-rc/.git/hooks",
                "~/Developer/Empire_State_Events_Pipeline_Take_3-rc/.git/config"
            ]
        },
        "network": {
            "allowedDomains": [
                "github.com",
                "api.github.com",
                "*.githubusercontent.com",
                "pypi.org",
                "files.pythonhosted.org"
            ],
            "allowMachLookup": [
                "com.apple.pasteboard.*"
            ]
        },
        "excludedCommands": [
            "ssh esep-mini *",
            "zsh ops/mini-runner/freshen.sh",
            "python3 .claude/scripts/test_ruff_ratchet.py",
            "python3 .claude/scripts/review.py *",
            ".venv/bin/python .claude/scripts/review.py *",
            "python3 .claude/scripts/council.py *",
            ".venv/bin/python .claude/scripts/council.py *",
            "python3 .claude/scripts/second_opinion.py *",
            ".venv/bin/python .claude/scripts/second_opinion.py *",
            "python3 .claude/scripts/spine_client.py *",
            ".venv/bin/python .claude/scripts/spine_client.py *",
            "python3 .claude/scripts/substrate.py *",
            ".venv/bin/python .claude/scripts/substrate.py *",
            "python3 .claude/scripts/retrieve.py *",
            ".venv/bin/python .claude/scripts/retrieve.py *",
            "python3 .claude/scripts/notion_readback.py *",
            ".venv/bin/python .claude/scripts/notion_readback.py *"
        ]
    },
    "read_deny": [
        "Read(**/.env)",
        "Read(**/.env.save)",
        "Read(**/.env.local)",
        "Read(**/.env.secrets)",
        "Read(**/.env.*.local)",
        "Read(**/.env.*.old-merged)",
        "Read(**/.envrc)",
        "Read(~/Documents/GitHub/**/.env)",
        "Read(~/Documents/GitHub/**/.env.save)",
        "Read(~/Documents/GitHub/**/.env.local)",
        "Read(~/Documents/GitHub/**/.env.secrets)",
        "Read(~/Documents/GitHub/**/.env.*.local)",
        "Read(~/Documents/GitHub/**/.env.*.old-merged)",
        "Read(~/Documents/GitHub/**/.envrc)",
        "Read(~/Developer/**/.env)",
        "Read(~/Developer/**/.env.save)",
        "Read(~/Developer/**/.env.local)",
        "Read(~/Developer/**/.env.secrets)",
        "Read(~/Developer/**/.env.*.local)",
        "Read(~/Developer/**/.env.*.old-merged)",
        "Read(~/Developer/**/.envrc)"
    ]
}


def differences(want: object, got: object, where: str = "") -> list[str]:
    if isinstance(want, dict) and isinstance(got, dict):
        return [d for k in sorted(set(want) | set(got)) for d in differences(want.get(k), got.get(k), f"{where}.{k}".strip("."))]
    if isinstance(want, list) and isinstance(got, list):
        return [f"{where}: missing {x}" for x in want if x not in got] + [f"{where}: not reviewed {x}" for x in got if x not in want]
    return [] if want == got and type(want) is type(got) else [f"{where}: reviewed {want!r}, found {got!r}"]


def current(settings: dict) -> dict:
    deny = (settings.get("permissions") or {}).get("deny") or []
    return {"sandbox": settings.get("sandbox"), "read_deny": [r for r in deny if str(r).startswith("Read(")]}


def main() -> int:
    with open(os.path.join(ROOT, ".claude", "settings.json"), encoding="utf-8") as f:
        found = differences(REVIEWED, current(json.load(f)))
    gone = [c for c in REVIEWED["sandbox"]["excludedCommands"] for w in c.split()
            if w.endswith((".py", ".sh")) and not os.path.isfile(os.path.join(ROOT, w))]
    for line in found + [f"exception names a missing script: {c}" for c in gone]:
        print(f"FAIL {line}")
    # The comparison itself: each loosening, applied to the reviewed block, must be reported.
    box = "sandbox"
    loosen = {
        "switched off": lambda s: s[box].update(enabled=False),
        "allowed to fail open": lambda s: s[box].pop("failIfUnavailable"),
        "a key file made readable": lambda s: s[box]["filesystem"]["denyRead"].pop(),
        "a Read deny rule dropped": lambda s: s["read_deny"].pop(),
        "one more site": lambda s: s[box]["network"]["allowedDomains"].append("example.com"),
        "one more excepted script": lambda s: s[box]["excludedCommands"].append("python3 .claude/scripts/gmail_auth.py *"),
        "git hooks made writable": lambda s: s[box]["filesystem"]["denyWrite"].pop(0),
        "a new setting": lambda s: s[box].update(ignoreViolations={}),
    }
    missed = []
    for name, change in loosen.items():
        bad = copy.deepcopy(REVIEWED)
        change(bad)
        if not differences(REVIEWED, bad):
            missed.append(name)
            print(f"FAIL not caught: {name}")
    print(f"test_sandbox_settings: settings {'differ' if found or gone else 'match'}; {len(loosen) - len(missed)}/{len(loosen)} loosenings caught")
    return 1 if found or gone or missed else 0


if __name__ == "__main__":
    sys.exit(main())
