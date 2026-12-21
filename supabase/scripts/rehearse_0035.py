#!/usr/bin/env python3
"""rehearse_0035.py: twin rehearsal for migration 0035 (YED-453): claim fillfactor 85, claim_status_idx dropped, one
CLUSTER rewrite, before Alex pastes it into prod (CLAUDE.md invariant 2).

The twin connection and refusal logic are rehearse_0030.py's; the 0024 + 0033 setup and teardown, the 20-call parity
fixture, the call runner and the oracle are rehearse_0033.py's (imported, never copied). The twin starts at the
pre-0024 function, so gate P puts it at prod's shape (0024 with the twin substitution, then 0033 verbatim) and the
teardown takes it back: the twin ends as found.

Gates (each prints PASS/FAIL; exit 0 only if every gate passes):
  0  as found      snapshot Z (rehearse_0024 fingerprint, rehearse_0030 ACLs, claim id/status md5); claim is PRE
  P  setup         twin at prod's shape: match_claims_hybrid = 0033 (body md5 112f19de...)
  1  before        verify step 0 = A; step 1 negative control (rows 1-3 f, 4-5 t); the 0033 function's results on the
                   fixture (R_a) and the exact oracle's; v_public_spine_stats plan (uses claim_status_idx, buffers);
                   HOT experiment: the approve path's update (status candidate -> approved, then back) on the
                   candidates of the busiest source_keys, HOT share of those updates
  2  apply         the migration exactly as the dashboard will run it (the text, plus the line the dashboard appends
                   after any CREATE TABLE: asserted absent); NOTICE PRE then applied; wall-clock reported (the lock
                   window); step 1 all t; step 0 differs from A only in shape/reloptions, shape/indexes, size and
                   counter rows; data rows equal. Re-apply: NOTICE POST and no rewrite (relfilenode unchanged)
  3  parity        R_b == R_a on every call, all columns, in order (the HNSW rebuild must not change results); if a
                   call differs, it passes only where R_b equals the exact oracle. The installed function as
                   service_role still moves idx_scan on the HNSW index
  4  plans         no plan names claim_status_idx; v_public_spine_stats buffers before vs after (reported); the
                   approve path's read (source_key + status) uses a source_key index
  5  HOT           the same experiment after apply: HOT share >= 50% (the plan's R3 bar) and above prod's 19% baseline;
                   gate 1 also runs it with the index dropped and no rewrite (drop-only arm), so the rewrite's share of
                   the gain is measured. An upper bound for real traffic (one source at a time), not a forecast. Every
                   flipped status restored (claim id/status md5 == Z)
  6  rollback      staging/0035_rollback.sql == the migration's ROLLBACK block; after it, step 0 shape rows equal
                   A's, step 1 negative control holds again, the function's results equal R_a
  T  teardown      0035 rollback if still applied, 0033 + 0024 teardown; fingerprint, ACLs, status md5 equal Z.
                   One scoped exception: res.mch.* (the twin's pre-0024 function) may move when the row count is equal,
                   every other key is equal, and a probe finds exact score ties in two of its keyword legs (it does not
                   prove the moved rows are the tied ones); the rewrite changes physical row order and that function has
                   no id tie-break (YED-432). Printed as info, never silent. Prod's function (0033) is gated exactly in 3

Usage:
  python3 supabase/scripts/rehearse_0035.py --execute         # full rehearsal (~2 min), twin ends as found
  python3 supabase/scripts/rehearse_0035.py --teardown-only   # recovery after an interrupted run
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rehearse_0024 as r24  # noqa: E402
import rehearse_0030 as r30  # noqa: E402
import rehearse_0032 as r32  # noqa: E402
import rehearse_0033 as r33  # noqa: E402

SUPA, REPO = r30.SUPA, r30.REPO
MIGRATION = os.path.join(SUPA, "migrations", "0035_claim_fillfactor_drop_status_idx.sql")
VERIFY = os.path.join(SUPA, "staging", "0035_verify.sql")
ROLLBACK_FILE = os.path.join(SUPA, "staging", "0035_rollback.sql")
GATED_STEP1 = {"fillfactor_85", "claim_status_idx_dropped", "ten_indexes_definitions_unchanged"}
STEP0_MAY_CHANGE = ("shape/reloptions", "shape/indexes", "size/", "counter/", "live/")
DASHBOARD_RLS = "\n\n-- Added by Supabase: enable Row Level Security on newly created tables\nALTER TABLE {t} ENABLE ROW LEVEL SECURITY;\n"
HOT_SOURCES = 4          # the approve path flips every candidate of one source_key at a time
HOT_BAR = 50.0           # the plan's step-4 bar: above 50% HOT, R3 is not needed
PROD_HOT_BASELINE = 19.4  # prod 2026-12-21: 5,038 HOT of 25,979 updates (the null baseline; the twin's 0% is by construction)
# v_public_spine_stats' two claim subqueries, verbatim from prod's pg_get_viewdef (2026-12-21); the view itself is
# not on the twin (a later migration), and these are the only parts of it that read claim.
SPINE_STATS_CLAIM = ("select (select count(*) from public.claim c where c.status = 'approved') as signal_count, "
                     "(select max(c.created_at) from public.claim c where c.status = 'approved') as last_signal_at;")


# ------------------------------------------------------------------------------------------------ helpers
def run(sql: str, check: bool = True) -> subprocess.CompletedProcess:
    """Autocommit psql (committed writes), unlike r33.Twin which wraps every call in a rolled-back transaction."""
    return r30.psql(["-q", "--csv", "-t"], stdin=sql, check=check)


def rows(sql: str) -> list[list[str]]:
    return [r for r in csv.reader(io.StringIO(run(sql).stdout)) if r]


def verify_parts() -> tuple[str, str]:
    text = open(VERIFY, encoding="utf-8").read()
    head, tail = text.split("-- 1. AFTER", 1)
    return head, "-- 1. AFTER" + tail


def step0() -> dict:
    return {f"{s}/{o}": v for s, o, v in rows(verify_parts()[0])}


def step1() -> dict:
    return {k: v for k, v in rows(verify_parts()[1])}


def claim_state() -> str:
    ff, idx = rows("select coalesce(array_to_string(reloptions, ','), ''), to_regclass('public.claim_status_idx') is not null "
                   "from pg_class where oid = 'public.claim'::regclass;")[0]
    if ff == "" and idx == "t":
        return "PRE"
    if ff == "fillfactor=85" and idx == "f":
        return "POST"
    return f"OTHER(reloptions={ff!r}, status_idx={idx})"


def relfilenode() -> str:
    return rows("select relfilenode from pg_class where oid = 'public.claim'::regclass;")[0][0]


def status_md5() -> str:
    return rows("select md5(string_agg(id::text || ':' || status, ',' order by id)) from public.claim;")[0][0]


def dashboard_text() -> str:
    """What the dashboard SQL editor sends: the file, plus ENABLE RLS for every table the script creates."""
    src = open(MIGRATION, encoding="utf-8").read()
    made = re.findall(r"(?im)^\s*create\s+(?:temp(?:orary)?\s+|unlogged\s+)?table\s+(?:if\s+not\s+exists\s+)?([\w.\"]+)", src)
    return src + "".join(DASHBOARD_RLS.format(t=t) for t in made), made


def rollback_block() -> str:
    text = open(MIGRATION, encoding="utf-8").read()
    blk = text.split("-- ROLLBACK-BEGIN\n", 1)[1].split("-- ROLLBACK-END", 1)[0]
    return "".join(ln[3:] if ln.startswith("-- ") else ln for ln in blk.splitlines(keepends=True))


def apply(label: str) -> tuple[bool, list[str], float]:
    text, _ = dashboard_text()
    # Regression guard: prod's claim heap (14 MB) is above min_parallel_table_scan_size (8 MB) and the twin's (5 MB) is
    # not. The migration's max_parallel_maintenance_workers = 0 makes this inert; if that line is ever removed, this
    # puts the twin back on the parallel index-build path that failed the first prod paste.
    text = "set min_parallel_table_scan_size = 0;\n" + text
    t = time.time()
    p = r30.psql([], stdin=text, check=False)
    dt = time.time() - t
    n = r30.notices(p.stderr, "0035")
    print(f"  {'OK ' if p.returncode == 0 else 'ERR'} {label} ({dt:.1f} s wall clock)")
    for line in n:
        print(f"      NOTICE {line[:220]}")
    if p.returncode:
        print("      " + "\n      ".join(p.stderr.strip().splitlines()[-6:]))
    return p.returncode == 0, n, dt


def hot_counters() -> tuple[int, int, int]:
    r = rows("select n_tup_upd, n_tup_hot_upd, n_tup_newpage_upd from pg_stat_user_tables "
             "where relid = 'public.claim'::regclass;")[0]
    return int(r[0]), int(r[1]), int(r[2])


def hot_experiment(label: str) -> float:
    """The approve path's write (substrate.py: PATCH status candidate -> approved for a source_key's candidates), then
    the reverse, committed, on the HOT_SOURCES source_keys with the most candidates. Returns the HOT share in %."""
    keys = [r[0] for r in rows(f"select source_key from public.claim where status = 'candidate' group by 1 "
                               f"order by count(*) desc, 1 limit {HOT_SOURCES};")]
    klist = ",".join("'" + k.replace("'", "''") + "'" for k in keys)
    ids = [r[0] for r in rows(f"select id from public.claim where status = 'candidate' and source_key in ({klist}) order by id;")]
    idl = ",".join(f"'{i}'" for i in ids)
    u0, h0, p0 = hot_counters()
    run(f"update public.claim set status = 'approved' where id in ({idl});\nselect pg_stat_force_next_flush();")
    run(f"update public.claim set status = 'candidate' where id in ({idl});\nselect pg_stat_force_next_flush();")
    time.sleep(1.5)
    u1, h1, p1 = hot_counters()
    du, dh, dp = u1 - u0, h1 - h0, p1 - p0
    pct = 100.0 * dh / du if du else 0.0
    print(f"    {label}: {len(ids)} candidates of {len(keys)} source_keys flipped and back = {du} updates; "
          f"HOT {dh} ({pct:.0f}%), new-page {dp}")
    return pct


def explain(sql: str) -> str:
    return r30.psql(["-q", "-tA"], stdin=f"begin;\nexplain (analyze, buffers, costs off, timing off) {sql}\nrollback;\n").stdout


def buffers(plan: str) -> int:
    m = re.search(r"Buffers: shared hit=(\d+)(?: read=(\d+))?", plan)
    return int(m.group(1)) + int(m.group(2) or 0) if m else -1


def plans(label: str) -> tuple[bool, int]:
    view = explain(SPINE_STATS_CLAIM)
    sk = rows("select source_key from public.claim group by 1 order by count(*) desc limit 1;")[0][0].replace("'", "''")
    approve_read = explain(f"select id, metadata, extractor from public.claim where source_key = '{sk}' and status = 'candidate';")
    uses_status = "claim_status_idx" in view + approve_read
    sk_idx = bool(re.search(r"claim_source_idx|claim_source_key_claim_key_key", approve_read))
    b = buffers(view)
    print(f"    {label}: v_public_spine_stats' claim subqueries {b} buffers ({'claim_status_idx' if 'claim_status_idx' in view else 'no status index'}); "
          f"approve-path read via {'a source_key index' if sk_idx else 'NO source_key index'}")
    return (not uses_status and sk_idx), b


def provenance() -> None:
    head = subprocess.run(["git", "-C", REPO, "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "-C", REPO, "status", "--porcelain", "--", "supabase", ":!supabase/evidence"],
                           capture_output=True, text=True).stdout.strip()
    md5 = hashlib.md5(open(MIGRATION, "rb").read()).hexdigest()
    print(f"provenance: commit {head}{' (UNCOMMITTED changes under supabase/: not evidence)' if dirty else ''}; "
          f"0035 file md5 {md5}")


def tie_probe() -> dict:
    """Exact score ties in the legs of the rehearse_0024 fingerprint calls (query embedding: first claim by id)."""
    r = rows("""
with el as (select * from public.claim_current where status in ('approved','candidate')),
k as (select ts_rank_cd(tsv, websearch_to_tsquery('english', 'agents')) s,
             row_number() over (order by ts_rank_cd(tsv, websearch_to_tsquery('english', 'agents')) desc, id) rn
        from el where tsv @@ websearch_to_tsquery('english', 'agents'))
select (select count(*) from k where s = (select s from k where rn = 40) and rn > 40),
       (select count(*) from el where tsv @@ websearch_to_tsquery('english', 'company')),
       (select count(distinct ts_rank_cd(tsv, websearch_to_tsquery('english', 'company'))) from el
         where tsv @@ websearch_to_tsquery('english', 'company'));""")[0]
    return {"agents_cutoff_tied_left_out": int(r[0] or 0), "company_matches": int(r[1]), "company_distinct_scores": int(r[2])}


def same_results(a: dict, b: dict, calls) -> list[str]:
    return [c["id"] for c in calls if a.get(c["id"]) != b.get(c["id"])]


# ------------------------------------------------------------------------------------------------ teardown
def teardown(db, rb24: str) -> bool:
    st = claim_state()
    if st == "POST":
        good, _ = r30.run_sql(ROLLBACK_FILE, "0035 rollback (staging file)", tag="0035")
        if not good or claim_state() != "PRE":
            print(f"  REFUSED teardown: 0035 rollback left claim in {claim_state()}; not touching the function. Inspect by hand.")
            return False
    elif st != "PRE":
        print(f"  REFUSED teardown: claim in an unrecognised state {st}; changing nothing. Inspect by hand.")
        return False
    return r33.teardown(db, rb24)


# ------------------------------------------------------------------------------------------------ main
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--execute", action="store_true")
    ap.add_argument("--teardown-only", action="store_true")
    a = ap.parse_args()
    sys.stdout.reconfigure(line_buffering=True)
    provenance()
    r30.refuse_non_twin()
    r24.refuse_non_twin()
    db = r33.Twin()
    src24 = r24.read_migration()
    rb24 = r24.commented_block(src24, "ROLLBACK")
    print(f"twin {r30.TWIN_HOST} as {r30.TWIN_USER}")
    if a.teardown_only:
        return 0 if teardown(db, rb24) else 1
    if not a.execute:
        print("dry run: nothing touched. Use --execute.")
        return 0

    ok = True
    print("[0] as found: snapshot Z")
    Z, Zacl, S0 = r24.snapshot(), r30.snapshot(), status_md5()
    st, fn = claim_state(), r33.fn_state(db)
    print(f"    rehearse_0024 fingerprint keys {len(Z)} | ACL keys {len(Zacl)} | claim {st} | match_claims_hybrid {fn}")
    _, made = dashboard_text()
    g = st == "PRE" and not made
    print(f"  {'PASS' if g else 'FAIL'} claim is PRE; the migration creates no table, so the dashboard appends nothing "
          f"(found: {made or 'none'})")
    rb_ok = open(ROLLBACK_FILE, encoding="utf-8").read() == rollback_block()
    print(f"  {'PASS' if rb_ok else 'FAIL'} staging/0035_rollback.sql equals the migration's ROLLBACK block")
    if not (g and rb_ok):
        return 1

    print("[P] setup: twin at prod's shape (0024 with the twin substitution, then 0033 verbatim)")
    cols = r32.claim_current_cols()
    good, _ = r30.run_sql(r32.twin_0024(src24, cols, "0024"), "apply 0024 (twin substitution)", is_file=False, tag="0024")
    good = good and r30.run_sql(r33.MIGRATION, "apply 0033", tag="0033")[0] and r33.fn_state(db) == "0033"
    print(f"  {'PASS' if good else 'FAIL'} match_claims_hybrid is 0033 on the twin")
    if good:   # prod-like physical layout, so the HOT arms start where prod is: fillfactor 100, rows grouped by source
        run("set lock_timeout = '5s';\ncluster public.claim using claim_source_key_claim_key_key;\n"
            "alter table public.claim set without cluster;\nvacuum (analyze) public.claim;")
        good = claim_state() == "PRE"
        print(f"  {'PASS' if good else 'FAIL'} twin laid out like prod (fillfactor 100, grouped by source, vacuumed)")
    try:
        if good:
            ok &= gates(db)
        else:
            ok = False
    except SystemExit as e:          # a psql error inside a gate: still tear down and check the twin
        print(f"  FAIL a gate aborted: {e}")
        ok = False
    finally:
        print("[T] teardown -> twin as found")
        torn = teardown(db, rb24)
    if not torn:
        print("  FAIL teardown errored: twin NOT as found (run --teardown-only, then inspect)")
        return 1
    d = r24.gated_diff(Z, r24.snapshot())
    # The rewrite (and the HOT experiment) change claim's PHYSICAL row order, which no rollback restores. The twin's
    # as-found match_claims_hybrid is pre-0024: no id tie-break in its legs (YED-432, fixed by 0033 on prod), so rows
    # with exactly equal scores take ranks in scan order and res.mch.* (which hashes dense_rank / keyword_rank) can
    # move. Excused only when: every other key is equal, the moved key's row count is equal, and the probe finds
    # exact ties at the legs on this twin. 0033 itself (prod's function) is gated exactly in gate 3.
    moved = {k: v for k, v in d.items() if k.startswith("res.mch.") and v[0].split(" rows:")[0] == v[1].split(" rows:")[0]}
    if moved and len(moved) == len(d):
        ties = tie_probe()
        print(f"    tie probe: {ties}")
        if ties["agents_cutoff_tied_left_out"] > 0 and ties["company_distinct_scores"] < ties["company_matches"]:
            for k in moved:
                print(f"  info  {k}: same row count, ranks moved among exact ties in the twin's pre-0024 function "
                      f"(physical order changed; YED-432); not gated")
            d = {}
    print(f"  {'PASS' if not d else 'FAIL'} rehearse_0024 fingerprint equals snapshot Z ({len(Z)} keys)")
    r24.print_diff(d)
    d2 = r30.diff(r30.canon_only(Zacl), r30.canon_only(r30.snapshot()))
    print(f"  {'PASS' if not d2 else 'FAIL'} canonical ACLs, defaults, policies and view options equal snapshot Z")
    r30.print_diff(d2)
    s_ok = status_md5() == S0
    print(f"  {'PASS' if s_ok else 'FAIL'} every claim's status equals snapshot Z (id/status md5)")
    ok &= not d and not d2 and s_ok
    print(f"\nREHEARSAL 0035: {'PASS' if ok else 'FAIL'} (twin left as found)")
    return 0 if ok else 1


def gates(db) -> bool:
    ok = True
    calls, _ = r33.load_calls(db)

    print("[1] before: step 0 A, negative control, results, plans, HOT")
    A = step0()
    S1 = step1()
    for k, v in S1.items():
        print(f"    {v} {k}")
    g = all(S1.get(k) == "f" for k in GATED_STEP1) and all(v == "t" for k, v in S1.items() if k not in GATED_STEP1)
    print(f"  {'PASS' if g else 'FAIL'} negative control: the {len(GATED_STEP1)} gated rows read f, the other "
          f"{len(S1) - len(GATED_STEP1)} read t")
    ok &= g
    R_a = r33.run_variant(db, calls, "fn")
    ORC = r33.run_variant(db, calls, "orc", prelude=r33.generic([("orc", r33.oracle_body())]))
    print(f"    0033 function on {len(calls)} fixture calls: {sum(len(v) for v in R_a.values())} rows; "
          f"{len(same_results(R_a, ORC, calls))} calls differ from the exact oracle in row order or content")
    _, buf_a = plans("before")
    hot_experiment("before (status indexed: 0% by construction, a control)")
    # Drop-only arm (review 3b): the index gone, no rewrite, pages still full. Separates the two halves of 0035, so
    # the rewrite (the only part that needs the long lock) has to earn its place. The index is re-created after.
    run("set lock_timeout = '5s';\ndrop index public.claim_status_idx;")
    hot_d = hot_experiment("drop-only arm (index gone, no rewrite)")
    run("set lock_timeout = '5s';\ncreate index claim_status_idx on public.claim using btree (status);")
    if claim_state() != "PRE":
        print(f"  FAIL drop-only arm did not restore the index: claim {claim_state()}")
        return False

    print("[2] apply (as the dashboard runs it), re-apply, then the separate vacuum paste")
    rf0 = relfilenode()
    good, n, dt = apply("apply")
    g = good and any("PRE" in x for x in n) and any("table rewritten" in x for x in n)
    print(f"  {'PASS' if g else 'FAIL'} NOTICE PRE, then 'table rewritten'; lock window <= {dt:.1f} s on "
          f"{A.get('data/rows')} rows (prod ~11,900: scale accordingly)")
    ok &= g
    B = step0()
    rf1 = relfilenode()
    good2, n2, _ = apply("re-apply")
    g2 = good2 and any("POST" in x for x in n2) and relfilenode() == rf1 and rf1 != rf0
    print(f"  {'PASS' if g2 else 'FAIL'} re-apply: NOTICE POST, no rewrite (relfilenode {rf0} -> {rf1} -> {relfilenode()})")
    ok &= g2
    S1b = step1()
    for k, v in S1b.items():
        print(f"    {'ok ' if v == 't' else 'BAD'} {k}")
    g3 = bool(S1b) and all(v == "t" for v in S1b.values())
    print(f"  {'PASS' if g3 else 'FAIL'} step 1: {sum(v == 't' for v in S1b.values())}/{len(S1b)} ok")
    ok &= g3
    d = r30.diff(A, B)
    bad = [k for k in d if not k.startswith(STEP0_MAY_CHANGE)]
    print(f"  {'PASS' if not bad else 'FAIL'} step 0: only shape/reloptions, shape/indexes, size and counters moved; "
          f"data rows equal (unexpected: {bad or 'none'})")
    for k in sorted(d):
        print(f"      {k}: {d[k][0]} -> {d[k][1]}")
    ok &= not bad
    p = r30.psql([], stdin="vacuum (analyze) public.claim;\n", check=False)
    allvis = rows("select relallvisible || '/' || relpages from pg_class where oid = 'public.claim'::regclass;")[0][0]
    g4 = p.returncode == 0
    print(f"  {'PASS' if g4 else 'FAIL'} separate paste `vacuum (analyze) public.claim;` ran outside a transaction "
          f"(all-visible pages {allvis})")
    ok &= g4

    print("[3] parity after the rewrite (HNSW rebuilt)")
    R_b = r33.run_variant(db, calls, "fn")
    diff_ids = same_results(R_a, R_b, calls)
    excused = [c for c in diff_ids if R_b.get(c) == ORC.get(c)]
    g = not [c for c in diff_ids if c not in excused]
    print(f"  {'PASS' if g else 'FAIL'} results equal R_a on {len(calls) - len(diff_ids)}/{len(calls)} calls (all columns, "
          f"in order); differing {diff_ids or 'none'}, of which equal to the exact oracle {excused or 'none'}")
    ok &= g
    ok &= r33.gate_idx_delta(db, calls)

    print("[4] plans")
    g, buf_b = plans("after")
    print(f"  {'PASS' if g else 'FAIL'} no plan uses claim_status_idx; the approve-path read uses a source_key index; "
          f"v_public_spine_stats buffers {buf_a} -> {buf_b}")
    ok &= g

    print("[5] HOT (the approve path on rows a source at a time; an upper bound for real traffic, not a forecast)")
    hot_b = hot_experiment("after 0035")
    g = hot_b >= HOT_BAR and hot_b > PROD_HOT_BASELINE
    print(f"  {'PASS' if g else 'FAIL'} HOT share after 0035 {hot_b:.0f}% (bar {HOT_BAR:.0f}%, above prod's {PROD_HOT_BASELINE}% "
          f"baseline); drop-only arm {hot_d:.0f}%: the rewrite adds {hot_b - hot_d:+.0f} points")
    ok &= g

    print("[6] rollback (staging/0035_rollback.sql)")
    good, _ = r30.run_sql(ROLLBACK_FILE, "rollback", tag="0035")
    C = step0()
    shape_a = {k: v for k, v in A.items() if k.startswith(("shape/", "data/"))}
    shape_c = {k: v for k, v in C.items() if k.startswith(("shape/", "data/"))}
    g = good and shape_a == shape_c and claim_state() == "PRE"
    print(f"  {'PASS' if g else 'FAIL'} shape and data rows equal snapshot A; claim is PRE")
    r30.print_diff(r30.diff(shape_a, shape_c))
    S1c = step1()
    g2 = all(S1c.get(k) == "f" for k in GATED_STEP1) and all(v == "t" for k, v in S1c.items() if k not in GATED_STEP1)
    print(f"  {'PASS' if g2 else 'FAIL'} negative control holds again")
    R_c = r33.run_variant(db, calls, "fn")
    g3 = not same_results(R_a, R_c, calls)
    print(f"  {'PASS' if g3 else 'FAIL'} function results equal R_a on all {len(calls)} calls")
    ok &= g and g2 and g3
    return ok


if __name__ == "__main__":
    sys.exit(main())
