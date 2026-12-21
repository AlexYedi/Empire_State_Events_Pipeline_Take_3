#!/usr/bin/env python3
"""
rehearse_0036.py: prove migration 0036 (claim_usage stage / destination / role + lane_registry corrections, YED-628)
on the Phantom-Test-Case twin, before Alex pastes it into the prod dashboard (CLAUDE.md invariant 2).

Gates (all must pass, in order):
  0  preflight   refuse prod; twin reachable; 0009/0016/0025 objects present; claim_usage has no stage column yet
                 (else: --reset-first); research_frontier carries the 0016 seed; email_channel not registered
  0b fixture     three claim_usage rows on real twin claim + document ids, consumers event / content / published, so the
                 backfill has something to map (the twin's claim_usage is empty)
  1  snapshot A  fingerprint: lane_registry rows, claim_usage rows (consumer, claim, doc), public-schema catalog
  1b negative    VERIFY on the UN-migrated twin: every value check must NOT be t, every keep-style check t
  2  apply       0036, verbatim; then VERIFY: every row t
  3  re-apply    0036 again: snapshot identical to after step 2; VERIFY all t
  3b behaviour   inside rolled-back transactions: a clean created row with notion destination + role passes; a
                 destination carrying an email, one carrying a phone, stage acted_on, role other and a destination
                 with no `<system>:` prefix are each REFUSED by the database
  4  faults      plant each fault, VERIFY must flag its named check, fix it, snapshot must equal post-apply, VERIFY all t
  5  rollback    the migration's ROLLBACK block, verbatim
  6  snapshot C  must EQUAL snapshot A: the rollback is PROVEN only if so
  7  cleanup     the fixture rows are deleted; the twin is left in its pre-0036 state

HARD REFUSAL: only ever connects to the twin's session pooler, as the twin's tenant user, with the twin's password.
Host and user are constants (no env overrides), checked before every connection. psql child processes get an
environment scrubbed of every variable that names or holds prod material. There is no override flag.

Default is a dry run: print the plan from the migration file and exit, with NO connection.

Usage:
  python supabase/scripts/rehearse_0036.py                    # dry run: plan only, no connection
  python supabase/scripts/rehearse_0036.py --preflight-only   # connect, preflight, stop
  python supabase/scripts/rehearse_0036.py --execute          # full gate, ends rolled back
  python supabase/scripts/rehearse_0036.py --execute --reset-first   # after an interrupted run

Env: PHANTOM_TEST_DB_PASSWORD (from .env or the environment; never printed). PSQL_BIN optional.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SUPA = os.path.dirname(HERE)
REPO = os.path.dirname(SUPA)
PSQL = os.environ.get("PSQL_BIN", "/opt/homebrew/opt/libpq/bin/psql")

TWIN_REF = "ytfzzsxcxxbejnowmkmk"
PROD_REF = "oicikjyzmxqfomrrqkvf"
TWIN_HOST = "aws-1-us-east-2.pooler.supabase.com"
TWIN_USER = f"postgres.{TWIN_REF}"
TWIN_CONN = (f"host={TWIN_HOST} port=5432 user={TWIN_USER} dbname=postgres "
             "sslmode=require connect_timeout=30")
PROD_SECRET_KEYS = {"MARKET_INTEL_SUPABASE_DB_PASSWORD", "SUPABASE_API_KEY", "MI_SUPABASE_URL",
                    "MI_SUPABASE_ANON_KEY", "MI_DB_DSN", "DATABASE_URL", "PGHOST", "PGUSER",
                    "PGSERVICE", "PGPASSFILE"}

MIGRATION = os.path.join(SUPA, "migrations", "0036_usage_receipts_and_lane_registry.sql")
RF_SEED_SCHEDULE = "weekly, Monday session (Hugging Face trending)"
FIXTURE_TAG = "rehearse_0036"        # fixture rows are found again by used_at = FIXTURE_AT
FIXTURE_AT = "2001-01-01 00:00:00+00"
# Checks that test something 0036 creates: each must be NOT t before apply (a check that passes without the
# migration proves nothing). Every other VERIFY check is keep-style and must be t on both sides.
VALUE_CHECKS = ["cu_stage_column", "cu_destination_role_columns", "cu_stage_check", "cu_role_check",
                "cu_destination_shape", "cu_destination_no_pii", "cu_every_row_staged", "cu_backfill_by_consumer",
                "research_frontier_active", "email_channel_registered"]

FAULTS = [
    ("4a", "alter table public.claim_usage drop constraint claim_usage_destination_no_pii;",
     "cu_destination_no_pii",
     "alter table public.claim_usage add constraint claim_usage_destination_no_pii "
     "check (public.no_contact_pii_v2(destination));"),
    ("4b", "update public.lane_registry set active = true where lane = 'email_channel';",
     "email_channel_registered",
     "update public.lane_registry set active = false where lane = 'email_channel';"),
    ("4c", "update public.lane_registry set active = true where lane = 'corpus_mine';",
     "unbuilt_lanes_kept_inactive",
     "update public.lane_registry set active = false where lane = 'corpus_mine';"),
    ("4d", f"update public.claim_usage set stage = 'proposed' where used_at = '{FIXTURE_AT}' and consumer = 'published';",
     "cu_backfill_by_consumer",
     f"update public.claim_usage set stage = 'presented' where used_at = '{FIXTURE_AT}' and consumer = 'published';"),
]

PREFLIGHT_SQL = f"""
select 'claim_usage_rows', count(*)::text from public.claim_usage;
select 'has_stage_column', exists (select 1 from information_schema.columns where table_schema = 'public'
  and table_name = 'claim_usage' and column_name = 'stage')::text;
select 'has_v2', (to_regprocedure('public.no_contact_pii_v2(text)') is not null)::text;
select 'rf_seed', coalesce((select (schedule = $s${RF_SEED_SCHEDULE}$s$ and not active)::text
  from public.lane_registry where lane = 'research_frontier'), 'missing');
select 'email_channel_present', exists (select 1 from public.lane_registry where lane = 'email_channel')::text;
select 'registry_rows', count(*)::text from public.lane_registry;
select 'fixture_rows', count(*)::text from public.claim_usage where used_at = '{FIXTURE_AT}';
select 'claims', count(*)::text from public.claim;
select 'documents', count(*)::text from public.documents;
"""

# Three fixture rows on distinct real claims and one real document; used_at marks them for cleanup.
FIXTURE_SQL = f"""
insert into public.claim_usage (claim_id, document_id, consumer, used_at)
select c.id, d.id, x.consumer, '{FIXTURE_AT}'::timestamptz
  from (select id, row_number() over (order by id) rn from public.claim order by id limit 3) c
  join (values (1, 'event'), (2, 'content'), (3, 'published')) as x(rn, consumer) on x.rn = c.rn
  cross join (select id from public.documents order by id limit 1) d
on conflict (claim_id, document_id) do nothing;
"""
FIXTURE_DELETE_SQL = f"delete from public.claim_usage where used_at = '{FIXTURE_AT}';"

SNAPSHOT_SQL = """
select 'lane_registry.rows', md5(coalesce(string_agg(row_to_json(l)::text, '|' order by lane), ''))
  from public.lane_registry l;
select 'lane_registry.count', count(*)::text from public.lane_registry;
select 'lane_registry.acl_rls', coalesce(relacl::text, '-') || ' rls=' || relrowsecurity::text
  from pg_class where oid = 'public.lane_registry'::regclass;
select 'claim_usage.rows', md5(coalesce(string_agg(claim_id::text||':'||document_id::text||':'||consumer, '|'
         order by claim_id, document_id), '')) from public.claim_usage;
select 'claim_usage.acl_rls', coalesce(relacl::text, '-') || ' rls=' || relrowsecurity::text
  from pg_class where oid = 'public.claim_usage'::regclass;
select 'public.cols', md5(coalesce(string_agg(table_name||'.'||column_name||':'||data_type||':'||
         is_nullable||':'||coalesce(column_default,''), '|' order by table_name, column_name), ''))
  from information_schema.columns where table_schema = 'public';
select 'public.constraints', md5(coalesce(string_agg(conrelid::regclass::text||'.'||conname||':'||
         pg_get_constraintdef(oid), '|' order by conrelid::regclass::text, conname), ''))
  from pg_constraint where connamespace = 'public'::regnamespace;
select 'public.relations', md5(coalesce(string_agg(c.relname||':'||c.relkind::text||':'||
         c.relrowsecurity::text||':'||coalesce(c.relacl::text,''), '|' order by c.relname), ''))
  from pg_class c where c.relnamespace = 'public'::regnamespace and c.relkind in ('r','v','m','p');
select 'public.triggers', md5(coalesce(string_agg(tgrelid::regclass::text||'.'||tgname||':'||tgenabled::text,
         '|' order by 1), '')) from pg_trigger where not tgisinternal
  and tgrelid in (select oid from pg_class where relnamespace = 'public'::regnamespace);
"""

# (label, destination, stage, role, expected constraint or None for accepted). Each runs in its own transaction, always
# rolled back. A refusal counts only when it names the expected CHECK, so a probe cannot pass on the wrong layer.
_PROBE_ROW = ("(select id from public.claim order by id offset 5 limit 1), "
              "(select id from public.documents order by id limit 1), 'content'")
BEHAVIOUR = [
    ("clean created row: notion destination + supports", "notion:432d3699c2db81d38827da3632f03288", "created",
     "supports", None),
    ("presented row: linkedin URL destination", "linkedin:https://www.linkedin.com/posts/x_agents-activity-7273000000000000000-AbCd",
     "presented", "context", None),
    ("used_in_conversation: conversation:<date event>", "conversation:2026-12-18 Daytona AI Builders",
     "used_in_conversation", None, None),
    ("destination carrying an email -> refused", "conversation:jane.doe@example.com", "used_in_conversation", None,
     "claim_usage_destination_no_pii"),
    ("destination carrying an obfuscated email -> refused", "conversation:jane.doe [at] example.com", "created", None,
     "claim_usage_destination_no_pii"),
    ("destination carrying a phone -> refused", "conversation:call 555-123-0100", "created", None,
     "claim_usage_destination_no_pii"),
    ("stage acted_on -> refused (no acted_on stage)", "linear:YED-628", "acted_on", None, "claim_usage_stage_check"),
    ("role other -> refused", "linear:YED-628", "created", "other", "claim_usage_role_check"),
    ("destination without <system>: -> refused", "just some text", "created", None, "claim_usage_destination_shape"),
]


# ----------------------------------------------------------------------------- file parsing
def read_migration() -> str:
    with open(MIGRATION, encoding="utf-8") as fh:
        return fh.read()


def commented_block(src: str, tag: str) -> str:
    m = re.search(rf"^-- {tag}:BEGIN\n(.*?)^-- {tag}:END", src, re.S | re.M)
    if not m:
        sys.exit(f"migration has no -- {tag}:BEGIN/END block")
    return "\n".join(line[3:] if line.startswith("-- ") else line.lstrip("-")
                     for line in m.group(1).splitlines())


def verify_statements(sql: str) -> list[tuple[str, str]]:
    return [(m.group(1), m.group(0)) for m in re.finditer(r"^select '([a-z0-9_]+)'.*$", sql, re.M)]


# ----------------------------------------------------------------------------- env + psql
def load_env(path: str) -> dict:
    env = {}
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    return env


ENV = load_env(os.path.join(REPO, ".env"))


def refuse_non_twin(conninfo: str = TWIN_CONN) -> None:
    host = re.search(r"\bhost=(\S+)", conninfo)
    user = re.search(r"\buser=(\S+)", conninfo)
    if (PROD_REF in conninfo or not host or host.group(1) != TWIN_HOST
            or not user or user.group(1) != TWIN_USER):
        sys.exit(f"REFUSED: target must be the twin pooler {TWIN_HOST} as {TWIN_USER}. "
                 "This script never touches prod.")


def twin_password() -> str:
    pw = ENV.get("PHANTOM_TEST_DB_PASSWORD") or os.environ.get("PHANTOM_TEST_DB_PASSWORD")
    if not pw:
        sys.exit("PHANTOM_TEST_DB_PASSWORD not set (.env). Is .env symlinked into this worktree?")
    prod_pw = ENV.get("MARKET_INTEL_SUPABASE_DB_PASSWORD") or os.environ.get("MARKET_INTEL_SUPABASE_DB_PASSWORD")
    if prod_pw and pw == prod_pw:
        sys.exit("REFUSED: the twin password equals the prod password; refusing to guess which DB this is.")
    return pw


def child_env() -> dict:
    """os.environ minus anything that names or holds prod material, plus the twin password."""
    env = {k: v for k, v in os.environ.items()
           if k not in PROD_SECRET_KEYS and PROD_REF not in v}
    env.pop("PGOPTIONS", None)
    env.update(PGPASSWORD=twin_password())
    return env


def psql(args: list[str], stdin: str | None = None, check: bool = True) -> subprocess.CompletedProcess:
    refuse_non_twin()
    p = subprocess.run([PSQL, TWIN_CONN, "-X", "-v", "ON_ERROR_STOP=1"] + args,
                       input=stdin, text=True, capture_output=True, env=child_env())
    if check and p.returncode != 0:
        sys.stderr.write(p.stderr[-1500:])
        sys.exit(f"psql failed (rc={p.returncode})")
    return p


def kv(sql: str) -> dict:
    out = psql(["-tA", "-F", "\t"], stdin=sql).stdout
    return dict(line.split("\t", 1) for line in out.splitlines() if "\t" in line)


def run_sql(sql: str, label: str) -> bool:
    p = psql([], stdin=sql, check=False)
    ok = p.returncode == 0
    print(f"  {'OK ' if ok else 'ERR'} {label}")
    if not ok:
        print("      " + (p.stderr.strip().splitlines() or ["?"])[-1])
    return ok


def apply(label: str) -> bool:
    refuse_non_twin()
    p = subprocess.run([PSQL, TWIN_CONN, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", MIGRATION],
                       text=True, capture_output=True, env=child_env())
    ok = p.returncode == 0
    print(f"  {'OK ' if ok else 'ERR'} {label}")
    if not ok:
        print("      " + (p.stderr.strip().splitlines() or ["?"])[-1])
    return ok


def run_verify(stmts: list[tuple[str, str]]) -> dict:
    """VERIFY in a read-only session, one statement at a time (ON_ERROR_STOP off), so a statement that errors on the
    un-migrated twin (the stage column does not exist yet) reads as 'err' instead of hiding the rows after it."""
    refuse_non_twin()
    sql = "set session characteristics as transaction read only;\n" + "\n".join(s for _, s in stmts)
    p = subprocess.run([PSQL, TWIN_CONN, "-X", "-tA", "-F", "\t"], input=sql, text=True,
                       capture_output=True, env=child_env())
    got = dict(line.split("\t", 1) for line in p.stdout.splitlines() if "\t" in line)
    rows = {n: got.get(n, "err") for n, _ in stmts}
    print("    " + "  ".join(f"{n}={v}" for n, v in rows.items()))
    return rows


def all_t(rows: dict, label: str) -> bool:
    bad = [n for n, v in rows.items() if v != "t"]
    print(f"  VERIFY({label}) -> {'PASS' if not bad else 'FAIL'} "
          f"({len(rows) - len(bad)}/{len(rows)} t)" + (f" :: not t: {bad}" if bad else ""))
    return not bad


def diff(a: dict, b: dict) -> dict:
    return {k: (a.get(k), b.get(k)) for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k)}


def show_diff(d: dict) -> None:
    for k, (x, y) in d.items():
        print(f"    DIFF {k}: before={x} after={y}")


def lit(v) -> str:
    return "null" if v is None else "'" + str(v).replace("'", "''") + "'"


def behaviour() -> bool:
    ok_all = True
    for label, dest, stage, role, want in BEHAVIOUR:
        sql = ("begin;\ninsert into public.claim_usage (claim_id, document_id, consumer, stage, destination, role) "
               f"values ({_PROBE_ROW}, {lit(stage)}, {lit(dest)}, {lit(role)});\nrollback;\n")
        p = psql([], stdin=sql, check=False)
        m = re.search(r'violates check constraint "([a-z_]+)"', p.stderr)
        got = None if p.returncode == 0 else (m.group(1) if m else "other error")
        good = got == want
        ok_all &= good
        print(f"  {'PASS' if good else 'FAIL'} {label}: " + ("accepted" if got is None else f"refused by {got}")
              + ("" if good else f" (wanted {want or 'accepted'})"))
    return ok_all


# ----------------------------------------------------------------------------- plan
def plan(src: str, stmts, rollback_sql: str) -> None:
    sha = hashlib.sha256(src.encode()).hexdigest()[:16]
    print("rehearse_0036 — DRY RUN (no connection made)\n")
    print(f"  target           twin {TWIN_REF} via {TWIN_HOST} as {TWIN_USER} (hard-coded; prod refused)")
    print(f"  migration        {os.path.relpath(MIGRATION, REPO)}  sha256:{sha}…  {len(src.splitlines())} lines")
    print(f"  verify checks    {len(stmts)}: {', '.join(n for n, _ in stmts)}")
    print(f"  value checks     must be NOT t before apply: {', '.join(VALUE_CHECKS)}; all others t")
    print(f"  behaviour probes {len(BEHAVIOUR)} (rolled back): " + "; ".join(b[0] for b in BEHAVIOUR))
    print(f"  rollback stmts   {len([ln for ln in rollback_sql.splitlines() if ln.strip()])} lines")
    print("  planted faults   " + "; ".join(f"{s} -> must flag {n}" for s, _, n, _ in FAULTS))
    print("\n  steps: 0 preflight · 0b fixture · 1 snapshot A · 1b negative control · 2 apply + verify · "
          "3 re-apply idempotent · 3b behaviour · 4 planted faults + fix · 5 rollback · 6 snapshot C == A · 7 cleanup")
    print("\n  run with --execute to perform it (twin only).")


# ----------------------------------------------------------------------------- gates
GATES: list[tuple[str, bool]] = []


def gate(name: str, ok: bool) -> None:
    GATES.append((name, ok))
    if not ok:
        sys.exit(f"GATE FAIL at {name}")


def preflight() -> None:
    print("\n[0] preflight")
    ver = psql(["-tA", "-c", "show server_version"]).stdout.strip()
    print(f"  {'server_version':22s} {ver} (prod 17.6)")
    pf = kv(PREFLIGHT_SQL)
    for k, v in pf.items():
        print(f"  {k:22s} {v}")
    if pf.get("has_v2") != "true":
        sys.exit("PREFLIGHT FAIL — no_contact_pii_v2 missing on the twin (apply 0025 there first)")
    if pf.get("has_stage_column") != "false" or pf.get("email_channel_present") != "false" or pf.get("rf_seed") != "true":
        sys.exit("PREFLIGHT FAIL — the twin is not in the pre-0036 state; re-run with --reset-first")
    if pf.get("fixture_rows") != "0":
        sys.exit("PREFLIGHT FAIL — fixture rows from an earlier run are present; re-run with --reset-first")
    if int(pf.get("claims", "0")) < 6 or int(pf.get("documents", "0")) < 1:
        sys.exit("PREFLIGHT FAIL — the twin needs at least 6 claims and 1 document for the fixture + probes")


def seed_fixture() -> None:
    print("\n[0b] fixture: 3 claim_usage rows (event / content / published)")
    run_sql(FIXTURE_SQL, "fixture insert") or sys.exit("fixture insert failed")
    n = kv(f"select 'n', count(*)::text from public.claim_usage where used_at = '{FIXTURE_AT}';").get("n")
    print(f"  fixture rows: {n}")
    gate("0b fixture (3 rows)", n == "3")


def negative_control(stmts) -> None:
    print("\n[1b] negative control: VERIFY on the un-migrated twin")
    rows = run_verify(stmts)
    vals_off = all(rows[n] != "t" for n in VALUE_CHECKS)
    keep_t = all(v == "t" for n, v in rows.items() if n not in VALUE_CHECKS)
    print(f"  value checks not t: {vals_off}; keep-style checks t: {keep_t}")
    gate("1b negative control", vals_off and keep_t)


def apply_and_verify(stmts) -> dict:
    print("\n[2] apply 0036")
    ok = apply("0036_usage_receipts_and_lane_registry.sql") and all_t(run_verify(stmts), "post-apply")
    staged = psql(["-tA", "-F", "\t"], stdin=f"select consumer, stage from public.claim_usage where used_at = "
                  f"'{FIXTURE_AT}' order by consumer;").stdout.strip().replace("\n", " · ").replace("\t", "→")
    print(f"  fixture backfill: {staged}")
    gate("2 apply + verify + backfill", ok and staged == "content→created · event→proposed · published→presented")
    snap_b = kv(SNAPSHOT_SQL)

    print("\n[3] re-apply 0036 (idempotency)")
    ok = apply("0036 second paste")
    d = diff(snap_b, kv(SNAPSHOT_SQL))
    show_diff(d)
    print(f"  snapshot after re-apply == after apply: {not d}")
    gate("3 re-apply idempotent", ok and not d and all_t(run_verify(stmts), "post-reapply"))

    print("\n[3b] behaviour: the database accepts clean receipts and refuses the rest (each rolled back)")
    ok = behaviour()
    d = diff(snap_b, kv(SNAPSHOT_SQL))
    show_diff(d)
    gate("3b behaviour", ok and not d)
    return snap_b


def planted_faults(stmts, snap_b: dict) -> None:
    print("\n[4] planted faults: VERIFY must flag each one; the fix must restore the applied state")
    for step, fault_sql, must_fail, fix_sql in FAULTS:
        print(f"  [{step}] plant: {fault_sql}")
        psql([], stdin=fault_sql)
        rows = run_verify(stmts)
        caught = rows.get(must_fail) == "f"
        print(f"  flagged: {[n for n, v in rows.items() if v != 't']} -> {must_fail} "
              f"{'caught' if caught else 'NOT caught'}")
        print(f"  [{step}] fix:   {fix_sql}")
        psql([], stdin=fix_sql)
        d = diff(snap_b, kv(SNAPSHOT_SQL))
        show_diff(d)
        gate(f"{step} fault -> {must_fail}", caught and not d and all_t(run_verify(stmts), f"after fix {step}"))


def rollback_proven(rollback_sql: str, snap_a: dict) -> None:
    print("\n[5] rollback (the migration's ROLLBACK block, verbatim)")
    gate("5 rollback runs", run_sql(rollback_sql, "ROLLBACK block"))
    print("\n[6] snapshot C (after rollback): must EQUAL snapshot A")
    d = diff(snap_a, kv(SNAPSHOT_SQL))
    show_diff(d)
    print(f"  snapshot C == snapshot A: {'ROLLBACK PROVEN' if not d else 'MISMATCH'}")
    gate("6 snapshot C == A", not d)


# ----------------------------------------------------------------------------- main
def main() -> int:
    ap = argparse.ArgumentParser(description="Rehearse migration 0036 on the twin.")
    ap.add_argument("--dry-run", action="store_true", help="print the plan only (default)")
    ap.add_argument("--execute", action="store_true", help="run the full gate against the twin")
    ap.add_argument("--preflight-only", action="store_true", help="connect, run preflight, stop")
    ap.add_argument("--reset-first", action="store_true",
                    help="run the ROLLBACK block and delete fixture rows before preflight; idempotent")
    a = ap.parse_args()

    src = read_migration()
    stmts = verify_statements(commented_block(src, "VERIFY"))
    rollback_sql = commented_block(src, "ROLLBACK")
    names = [n for n, _ in stmts]
    if not stmts:
        sys.exit("VERIFY block parsed to zero checks")
    for n in VALUE_CHECKS + [f[2] for f in FAULTS]:
        if n not in names:
            sys.exit(f"{n} is not a VERIFY check in the migration")

    if not (a.execute or a.preflight_only) or a.dry_run:
        plan(src, stmts, rollback_sql)
        return 0

    refuse_non_twin()
    print(f"TARGET twin: {TWIN_HOST} as {TWIN_USER}  at "
          f"{dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}")
    print(f"migration sha256:{hashlib.sha256(src.encode()).hexdigest()[:16]}…")
    if a.reset_first:
        print("\n[-] reset: ROLLBACK block + fixture delete")
        if not (run_sql(rollback_sql, "rollback (reset)") and run_sql(FIXTURE_DELETE_SQL, "fixture delete (reset)")):
            sys.exit("reset failed")
    preflight()
    if a.preflight_only:
        return 0

    seed_fixture()
    try:
        print("\n[1] snapshot A (before)")
        snap_a = kv(SNAPSHOT_SQL)
        for k, v in snap_a.items():
            print(f"  {k:22s} {v}")
        negative_control(stmts)
        snap_b = apply_and_verify(stmts)
        planted_faults(stmts, snap_b)
        rollback_proven(rollback_sql, snap_a)
    finally:
        print("\n[7] cleanup: delete the fixture rows")
        run_sql(FIXTURE_DELETE_SQL, "fixture delete")

    print("\ngates: " + "  ".join(f"{n}={'PASS' if ok else 'FAIL'}" for n, ok in GATES))
    print("\n0036 REHEARSAL: GREEN — safe for Alex to paste 0036 into prod (The-Prod-Brain) outside "
          "07:00–09:00 UTC, then run the VERIFY block there.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
