#!/usr/bin/env python3
"""spine_boundary.py: deny-by-default list of the code files allowed to reach Supabase (YED-595, ADR-9).

Invariant 1 says every spine write goes through spine_client.py. This replaces the old regex writer scan
(spine_client --check-writers before YED-595), which tried to recognise write SHAPES and kept missing them
(`Request(data=…)` with no method, httpx, sessions, split strings, an import that exempted a whole file, and a
folder list that never walked supabase/). Instead:

  1. Every TRACKED code file (.py .sh .js .mjs .ts .yml .yaml, from `git ls-files`) that names a Supabase host, the
     REST path, a SUPABASE_* variable, the prod project ref, psql, psycopg or a postgres:// URL must be listed in
     .claude/references/spine-boundary-allowlist.json, one entry per file, with its target, mode and a reason.
  2. A listed file that no longer exists or no longer matches is STALE and fails, so the list can't rot.
  3. Every listed file must be T2 in .github/factory-tiers.json, so any edit to a file that can reach Supabase
     waits for Alex's review. That replaces the old import exemption: a person reads the diff, not a regex.

What it does NOT stop: someone deliberately hiding a host ("supa" + "base.co", or a host only in .env). The threat
model is a careless agent or a forgotten script, not an attacker. guard() in spine_client.py stays the layer that
checks what goes INTO a write; this layer checks that writes go through it. Each must hold on its own.

Run:  python3 .claude/scripts/spine_boundary.py            (exit 1 on any unlisted, stale or non-T2 file)
      python3 .claude/scripts/spine_boundary.py --selftest
"""
import json, os, re, subprocess, sys, tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
ALLOWLIST = ".claude/references/spine-boundary-allowlist.json"
POLICY = ".github/factory-tiers.json"
CODE_EXT = (".py", ".sh", ".js", ".mjs", ".ts", ".yml", ".yaml")
MARKERS = re.compile(r"supabase\.(?:co|com|in)\b|/rest/v1|\bSUPABASE_[A-Z_]+|oicikjyzmxqfomrrqkvf|\bpsql\b|psycopg"
                     r"|postgres(?:ql)?://")
MODES = {"guard", "imports_spine_client", "no_spine_client"}


def tracked_code(root: str) -> list[str]:
    out = subprocess.run(["git", "-C", root, "ls-files", "-z"], capture_output=True, text=True, check=True).stdout
    return sorted(p for p in out.split("\0") if p.endswith(CODE_EXT))


def reaches_supabase(root: str, rel: str) -> bool:
    try:
        return bool(MARKERS.search(open(os.path.join(root, rel), encoding="utf-8", errors="replace").read()))
    except OSError:
        return False


def load_allowlist(root: str) -> dict[str, dict]:
    doc = json.load(open(os.path.join(root, ALLOWLIST), encoding="utf-8"))
    return {e["path"]: e for e in doc["entries"]}


def default_tier(root: str):
    """The gate's own tier for a path, read the same way the gate reads it (test_factory_tiers.gate_tier)."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from test_factory_tiers import gate_tier      # noqa: E402  (same glob translation as alex-factory risk_tier.py)
    policy = json.load(open(os.path.join(root, POLICY), encoding="utf-8"))
    return lambda path: gate_tier(path, policy)


def check(root: str = ROOT, tier=None) -> dict[str, list[str]]:
    tier = tier or default_tier(root)
    listed = load_allowlist(root)
    code = tracked_code(root)
    hits = {p for p in code if reaches_supabase(root, p)}
    problems = {
        "unlisted": sorted(hits - set(listed)),
        "stale": sorted(p for p in listed if p not in hits),
        "not_t2": sorted(p for p in listed if p in hits and tier(p) != 2),
        "bad_entry": sorted(p for p, e in listed.items()
                            if e.get("mode") not in MODES or not (e.get("reason") or "").strip() or not e.get("target")),
    }
    if ALLOWLIST and tier(ALLOWLIST) != 2:
        problems["not_t2"].append(ALLOWLIST)
    return problems


def report(problems: dict[str, list[str]], n_listed: int) -> int:
    msgs = {"unlisted": "reaches Supabase but is not on the allowlist (route it through spine_client.py, or list it "
                        "with a reason and make it T2)",
            "stale": "is on the allowlist but no longer exists or no longer reaches Supabase (remove the entry)",
            "not_t2": "is allowlisted but not T2 in .github/factory-tiers.json (add it to t2 and CODEOWNERS)",
            "bad_entry": "has an allowlist entry missing mode, target or reason"}
    bad = 0
    for kind, paths in problems.items():
        for p in paths:
            print(f"  ✗ {p} {msgs[kind]}")
            bad += 1
    print(f"spine-boundary: {n_listed} allowlisted file(s), {bad} problem(s)")
    return 1 if bad else 0


# ---------------------------------------------------------------------------------------------------------------
def selftest() -> bool:
    ok_all, n = True, 0

    def ok(label, cond):
        nonlocal ok_all, n
        n += 1
        ok_all &= bool(cond)
        print(f"  {'✓' if cond else '✗'} {label}")

    t = tempfile.mkdtemp(prefix="spine_boundary_")
    shapes = {   # each one was a miss in the old regex scan (YED-595 review)
        "a/request_data.py": 'import urllib.request, os\nurllib.request.urlopen(urllib.request.Request('
                             'os.environ["SUPABASE_URL"] + "/x", data=b"{}"))\n',
        "a/httpx_post.py": 'import httpx\nhttpx.post("https://abc.supabase.co/rest/v1/person", json={})\n',
        "a/session_post.py": 'import requests\nrequests.Session().post(URL + "/rest/v1/person", json={})\n',
        "a/split_curl.sh": 'curl -d "{}" "$SUPABASE_URL/rest/""v1/person"\n',
        "a/import_and_raw.py": 'from spine_client import req\nimport requests\n'
                               'requests.post(SUPABASE_URL + "/person", json={"name": "x"})\n',
        "a/env_only.py": 'import os\nu = os.environ["SUPABASE_SPINE_URL"]\n',
        "a/psql.sh": 'psql "$DSN" -c "insert into person values (1)"\n',
    }
    files = {**shapes,
             "a/allowed.py": 'U = "https://abc.supabase.co/rest/v1"\n',
             "a/notes.md": "POST to https://abc.supabase.co/rest/v1/person\n",   # docs are not code
             "a/plain.py": "print('hello')\n"}
    for rel, body in files.items():
        os.makedirs(os.path.dirname(os.path.join(t, rel)), exist_ok=True)
        open(os.path.join(t, rel), "w").write(body)
    os.makedirs(os.path.join(t, os.path.dirname(ALLOWLIST)), exist_ok=True)
    entries = [{"path": "a/allowed.py", "target": "prod", "mode": "no_spine_client", "reason": "fixture"},
               {"path": "a/gone.py", "target": "prod", "mode": "no_spine_client", "reason": "stale fixture"},
               {"path": "a/plain.py", "target": "prod", "mode": "no_spine_client", "reason": "no longer matches"}]
    json.dump({"version": 1, "entries": entries}, open(os.path.join(t, ALLOWLIST), "w"))
    subprocess.run(["git", "-C", t, "init", "-q"], check=True)
    subprocess.run(["git", "-C", t, "add", "-A"], check=True)
    open(os.path.join(t, "a/untracked.py"), "w").write('requests.post("https://x.supabase.co/rest/v1/p")\n')

    every_t2 = lambda p: 2
    got = check(t, tier=every_t2)
    for rel in shapes:
        ok(f"unlisted: catches {rel.split('/')[1]}", rel in got["unlisted"])
    ok("allowlisted file that reaches Supabase passes", "a/allowed.py" not in sum(got.values(), []))
    ok("docs (.md) are not scanned", "a/notes.md" not in got["unlisted"])
    ok("untracked files are ignored (git ls-files only)", "a/untracked.py" not in got["unlisted"])
    ok("stale: a listed file that no longer exists fails", "a/gone.py" in got["stale"])
    ok("stale: a listed file that no longer matches fails", "a/plain.py" in got["stale"])
    got2 = check(t, tier=lambda p: 1)
    ok("not_t2: an allowlisted file outside T2 fails", "a/allowed.py" in got2["not_t2"])
    ok("not_t2: the allowlist itself must be T2", ALLOWLIST in got2["not_t2"])
    json.dump({"version": 1, "entries": [{"path": "a/allowed.py", "target": "prod", "mode": "whatever", "reason": ""}]},
              open(os.path.join(t, ALLOWLIST), "w"))
    ok("bad_entry: an unknown mode or empty reason fails", "a/allowed.py" in check(t, tier=every_t2)["bad_entry"])
    print(f"selftest: {'PASS' if ok_all else 'FAIL'} ({n} cases)")
    return ok_all


def main(argv: list[str]) -> int:
    if "--selftest" in argv:
        return 0 if selftest() else 1
    return report(check(), len(load_allowlist(ROOT)))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
