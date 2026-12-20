#!/usr/bin/env python3
"""rehearse_0034.py: twin rehearsal for migration 0034 (YED-454): `postgres` gets idle_in_transaction_session_timeout
= 5min, before Alex pastes it into prod (CLAUDE.md invariant 2). Twin = Phantom-Test-Case; the connection, the
refusal logic and the scrubbed child env are rehearse_0030.py's (imported, never copied).

Gates (each prints PASS/FAIL; exit 0 only if every gate passes; the twin ends as found whatever happens):
  0  as found      twin reachable as postgres, PG 17; snapshot Z = verify step 0 `role` + `dbrole` rows; PRE state
  1  before        verify step 1 negative control (rows 1 and 3 read f, the rest t); PART 1 alone passes (PRE)
  2  apply         migration file as pasted: NOTICE PRE, then applied; step 1 all t; step 0 differs from Z in
                   postgres's role-wide settings row only, and only by the new entry
  3  idempotent    second paste: NOTICE POST, state identical to gate 2
  4  enforcement   the twin's idle pooled postgres backends are ended so every test session starts a fresh
                   backend, and each one prints its own setting (all must read 5min); one that idles inside BEGIN for 5 min + 15 s is terminated
                   (FATAL idle-in-transaction timeout) while one that idles OUTSIDE a transaction for the same time
                   still answers; a session that runs a statement every 60 s inside one transaction for 6 min
                   survives (the clock is idle time, not transaction age). --skip-wait skips this gate (not evidence)
  5  PostgREST     the twin's REST API (secret key, service_role) reads a table and calls an RPC with the same
                   status before and after apply (no role setting reaches it)
  6  rollback      staging/0034_rollback.sql == the migration's ROLLBACK block; running it restores snapshot Z
                   exactly; verify step 1 rows 1 and 3 read f again; after ending the pooled backends a fresh
                   one reads 0

Usage:
  python3 supabase/scripts/rehearse_0034.py --execute              # full gate (~7 min: gate 4 waits), twin ends as found
  python3 supabase/scripts/rehearse_0034.py --execute --skip-wait  # quick run, gate 4 skipped (not evidence)
  python3 supabase/scripts/rehearse_0034.py --teardown-only        # roll the twin back if a run was interrupted
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rehearse_0030 as r30  # noqa: E402  (twin connection, refusal logic, scrubbed env)

SUPA, REPO = r30.SUPA, r30.REPO
MIGRATION = os.path.join(SUPA, "migrations", "0034_postgres_idle_in_txn_timeout.sql")
VERIFY = os.path.join(SUPA, "staging", "0034_verify.sql")
ROLLBACK_FILE = os.path.join(SUPA, "staging", "0034_rollback.sql")
NEW_ENTRY = "idle_in_transaction_session_timeout=5min"
GATED_STEP1 = {"postgres_idle_in_txn_5min", "postgres_rolconfig_exactly_two_entries"}
IDLE_WAIT = 315  # 5 min + 15 s


def run(sql: str, check: bool = True) -> subprocess.CompletedProcess:
    return r30.psql(["-q", "--csv", "-t"], stdin=sql, check=check)


def rows(sql: str) -> list[list[str]]:
    import csv
    import io
    return [r for r in csv.reader(io.StringIO(run(sql).stdout)) if r]


def verify_parts() -> tuple[str, str]:
    text = open(VERIFY, encoding="utf-8").read()
    head, tail = text.split("-- 1. AFTER", 1)
    return head, "-- 1. AFTER" + tail


def step0() -> dict:
    return {f"{s}/{o}": v for s, o, v in rows(verify_parts()[0])}


def step1() -> dict:
    return {k: v for k, v in rows(verify_parts()[1])}


def structural(snap: dict) -> dict:
    """The rows that must equal Z after rollback (sessions and counters move by construction)."""
    return {k: v for k, v in snap.items() if k.startswith(("role/", "dbrole/"))}


def rollback_block() -> str:
    text = open(MIGRATION, encoding="utf-8").read()
    block = text.split("-- ROLLBACK-BEGIN\n", 1)[1].split("-- ROLLBACK-END", 1)[0]
    lines = block.splitlines()
    if not all(ln.startswith("-- ") or ln == "--" for ln in lines):
        sys.exit("ROLLBACK block: every line must start with '-- '")
    return "\n".join(ln[3:] for ln in lines) + "\n"


def apply_file(path_or_sql: str, is_sql: bool = False) -> subprocess.CompletedProcess:
    sql = path_or_sql if is_sql else open(path_or_sql, encoding="utf-8").read()
    return r30.psql([], stdin=sql, check=False)


def notices(p: subprocess.CompletedProcess) -> str:
    return " / ".join(ln.split("NOTICE:", 1)[1].strip() for ln in p.stderr.splitlines() if "NOTICE:" in ln)


def report(ok: bool, label: str) -> bool:
    print(f"  {'PASS' if ok else 'FAIL'} {label}")
    return ok


# --- gates ------------------------------------------------------------------------------------------------------

def gate_found() -> tuple[bool, dict]:
    print("[0] as found")
    who = rows("select current_user, current_setting('server_version_num');")[0]
    z = step0()
    pre = NEW_ENTRY not in z.get("role/postgres", "")
    ok = report(who[0] == "postgres" and who[1].startswith("17"), f"twin reachable as {who[0]}, server {who[1]}")
    ok &= report(pre, f"PRE state: role/postgres = {z.get('role/postgres')}")
    for k, v in sorted(structural(z).items()):
        print(f"    {k} = {v}")
    return ok, z


def gate_before() -> bool:
    print("[1] before: negative control + PART 1 alone")
    s1 = step1()
    for k, v in s1.items():
        print(f"    {v} {k}")
    ok = report(all(s1[k] == "f" for k in GATED_STEP1) and all(v == "t" for k, v in s1.items() if k not in GATED_STEP1),
                f"negative control: the {len(GATED_STEP1)} gated rows read f, the other {len(s1) - len(GATED_STEP1)} read t")
    text = open(MIGRATION, encoding="utf-8").read()
    part1 = text.split("-- PART 2 ---", 1)[0].split("begin;\n", 1)[1]
    p = apply_file("begin;\n" + part1 + "\nrollback;\n", is_sql=True)
    return ok & report(p.returncode == 0 and "PRE" in notices(p), f"PART 1 on the twin: {notices(p)[:160]}")


def gate_apply(z: dict) -> tuple[bool, dict]:
    print("[2] apply (the migration file as pasted)")
    p = apply_file(MIGRATION)
    ok = report(p.returncode == 0 and "PRE" in notices(p) and "0034 applied" in notices(p),
                f"rc {p.returncode}: {notices(p)[:220] or p.stderr.strip()[-220:]}")
    s1 = step1()
    ok &= report(all(v == "t" for v in s1.values()), f"verify step 1: {sum(v == 't' for v in s1.values())}/{len(s1)} rows t")
    a = step0()
    diff = {k for k in set(structural(a)) | set(structural(z)) if a.get(k) != z.get(k)}
    want = z["role/postgres"] + " | " + NEW_ENTRY
    same_row = "dbrole/postgres @ (all dbs)"  # the same pg_db_role_setting row, shown twice
    ok &= report(diff == {"role/postgres", same_row} and a["role/postgres"] == want == a.get(same_row),
                 f"step 0 differs from Z only in postgres's role-wide row: {a.get('role/postgres')}")
    return ok, a


def gate_idempotent(a: dict) -> bool:
    print("[3] idempotent re-paste")
    p = apply_file(MIGRATION)
    again = step0()
    ok = report(p.returncode == 0 and "POST" in notices(p), f"second paste: {notices(p)[:160]}")
    return ok & report(structural(again) == structural(a), "state identical to gate 2")


def _session(script: str, out: dict, key: str) -> None:
    p = r30.psql(["-q", "-tA"], stdin=script, check=False)
    out[key] = (p.returncode, p.stdout.strip(), p.stderr.strip())


FRESH_SQL = ("select count(pg_terminate_backend(pid)) from pg_stat_activity where usename = 'postgres' "
             "and backend_type = 'client backend' and application_name = 'Supavisor' and pid <> pg_backend_pid() "
             "and state = 'idle';")
READ = "select 'setting=' || current_setting('idle_in_transaction_session_timeout') || ' pid=' || pg_backend_pid();\n"


def fresh_backends() -> str:
    """Twin only: end the pooler's postgres backends, so the next connections start new ones (role settings bind at
    backend start; Supavisor hands every connection of this client the same pooled backend, which keeps the value it
    started with). Ends the idle ones, then its own (the connection drops by design). Never touches pg_net."""
    n = rows(FRESH_SQL)[0][0]
    r30.psql(["-q", "-tA"], stdin="select pg_terminate_backend(pg_backend_pid());\n", check=False)
    return f"{n} idle + own"


def _setting(out: str) -> str:
    m = re.search(r"setting=(\S+)", out)
    return m.group(1) if m else "?"


def gate_enforcement() -> bool:
    print(f"[4] enforcement (fresh backends; waits {IDLE_WAIT} s)")
    print(f"    fresh backends: ended {fresh_backends()} pooled postgres backend(s) on the twin")
    busy = "begin;\n" + READ + "".join(f"select {i};\n\\! sleep 60\n" for i in range(6)) + "select 'busy-alive';\ncommit;\n"
    scripts = {"idle_in_txn": f"begin;\n{READ}\\! sleep {IDLE_WAIT}\nselect 'idle-alive';\ncommit;\n",
               "idle_no_txn": f"{READ}\\! sleep {IDLE_WAIT}\nselect 'plain-alive';\n",
               "busy_txn": busy}
    out: dict = {}
    threads = [threading.Thread(target=_session, args=(sc, out, k)) for k, sc in scripts.items()]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    for k, (rc, so, se) in out.items():
        fatal = next((ln for ln in se.splitlines() if "FATAL" in ln or "idle-in-transaction" in ln), "")
        print(f"    {k}: {_setting(so)}, rc {rc}, last stdout {so.splitlines()[-1:] if so else []}, error {fatal[:150]!r}")
    ok = report(all(_setting(out[k][1]) == "5min" for k in out), "every test session ran on a backend reading 5min")
    rc, so, se = out["idle_in_txn"]
    ok &= report(rc != 0 and "idle-alive" not in so and re.search(r"idle-in-transaction timeout", se) is not None,
                 f"idle inside BEGIN for {IDLE_WAIT} s: terminated with the idle-in-transaction FATAL")
    rc, so, _ = out["idle_no_txn"]
    ok &= report(rc == 0 and "plain-alive" in so, f"idle OUTSIDE a transaction for {IDLE_WAIT} s: still answers")
    rc, so, _ = out["busy_txn"]
    return ok & report(rc == 0 and "busy-alive" in so, "a statement every 60 s inside one 6-min transaction: survives")


def rest_status(key: str) -> dict:
    calls = {"GET claim": ("GET", "claim?select=id&limit=1", None),
             "RPC entity_neighborhood": ("POST", "rpc/entity_neighborhood", {"seed_ids": []})}
    got = {}
    for name, (method, path, body) in calls.items():
        req = urllib.request.Request(f"{r30.TWIN_REST}/{path}", method=method,
                                     data=json.dumps(body or {}).encode() if method == "POST" else None,
                                     headers={"apikey": key, "Authorization": f"Bearer {key}",
                                              "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                got[name] = str(r.status)
        except urllib.error.HTTPError as e:
            got[name] = f"{e.code} {json.loads(e.read() or b'{}').get('code', '')}"
    return got


def gate_rollback(z: dict) -> bool:
    print("[6] rollback")
    blk = rollback_block()
    ok = report(open(ROLLBACK_FILE, encoding="utf-8").read() == blk, "staging/0034_rollback.sql == the migration's ROLLBACK block")
    p = apply_file(ROLLBACK_FILE)
    ok &= report(p.returncode == 0 and "rolled back" in notices(p), f"rollback ran: {notices(p)[:160]}")
    after = step0()
    ok &= report(structural(after) == structural(z), "step 0 role/dbrole rows equal snapshot Z (as found)")
    s1 = step1()
    ok &= report(all(s1[k] == "f" for k in GATED_STEP1), "verify step 1 gated rows read f again")
    print(f"    fresh backends: ended {fresh_backends()} pooled postgres backend(s) on the twin")
    val = rows("show idle_in_transaction_session_timeout;")[0][0]
    return ok & report(val == "0", f"a fresh backend after the rollback reads {val}")


def teardown() -> None:
    """Leave the twin as found: if 0034 is on it, run the rollback file."""
    if NEW_ENTRY in step0().get("role/postgres", ""):
        p = apply_file(ROLLBACK_FILE)
        print(f"teardown: rollback rc {p.returncode}: {notices(p)[:160]}")
        if p.returncode != 0 or NEW_ENTRY in step0().get("role/postgres", ""):
            sys.exit("TEARDOWN FAILED: the twin still carries 0034; run staging/0034_rollback.sql by hand")
    fresh_backends()
    print("teardown: twin carries no 0034 setting (as found)")


def provenance() -> None:
    import hashlib
    head = subprocess.run(["git", "-C", REPO, "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "-C", REPO, "status", "--porcelain", "--", "supabase", ":!supabase/evidence"],
                           capture_output=True, text=True).stdout.strip()
    md5 = hashlib.md5(open(MIGRATION, "rb").read()).hexdigest()
    print(f"provenance: commit {head}{' (UNCOMMITTED changes under supabase/: not evidence)' if dirty else ''}; "
          f"0034 file md5 {md5}; {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--execute", action="store_true", help="run the gates on the twin (it ends as found)")
    ap.add_argument("--skip-wait", action="store_true", help="skip gate 4's 5-minute waits (not evidence)")
    ap.add_argument("--teardown-only", action="store_true", help="roll the twin back and stop")
    args = ap.parse_args()
    if args.teardown_only:
        teardown()
        return 0
    if not args.execute:
        ap.print_help()
        return 2
    sys.stdout.reconfigure(line_buffering=True)
    provenance()
    key = r30.ENV.get("PHANTOM_TEST_CASE_SUPABASE_SECRET_KEY") or sys.exit("PHANTOM_TEST_CASE_SUPABASE_SECRET_KEY not set")
    if r30.TWIN_REF not in r30.ENV.get("PHANTOM_TEST_DB_DSN", ""):
        sys.exit("REFUSED: PHANTOM_TEST_DB_DSN does not name the twin; the secret key may belong elsewhere")
    ok, z = gate_found()
    if not ok:
        print("RESULT: FAIL (twin not in the PRE state; nothing applied)")
        return 1
    try:
        ok &= gate_before()
        rest_before = rest_status(key)
        ok_apply, a = gate_apply(z)
        ok &= ok_apply
        ok &= gate_idempotent(a)
        ok &= gate_enforcement() if not args.skip_wait else report(True, "[4] enforcement SKIPPED (--skip-wait): not evidence")
        print("[5] PostgREST")
        rest_after = rest_status(key)
        ok &= report(rest_after == rest_before, f"same status before and after apply: {rest_after}")
        ok &= gate_rollback(z)
    finally:
        teardown()
    print(f"RESULT: {'PASS' if ok else 'FAIL'}{' (gate 4 skipped: not evidence)' if args.skip_wait else ''}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
