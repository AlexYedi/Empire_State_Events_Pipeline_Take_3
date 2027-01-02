#!/usr/bin/env python3
"""rehearse_0037.py: twin rehearsal for migration 0037 (hygiene batch: YED-436, 465, 651 item 3, 342, 266), before Alex
pastes it into prod (CLAUDE.md invariant 2). Connection, refusal logic and psql runner are rehearse_0036.py's (imported).

Gates (exit 0 only if every gate passes; the twin ends as found, also after a failure):
  0  as found    snapshot Z of the public + topic_intelligence catalog and the rows 0037 touches
  P  setup       twin at prod's shape: 0036 applied, anon/authenticated read grant on doc_claims revoked (prod has none),
                 three lane_run fixture rows (two research_frontier with 0 written, one hiring_pulse with 0 written)
  1  negative    0037_verify.sql on the un-migrated twin: every check except keep_* must NOT read t; keep_* read t
  2  guard       one row in doc_claims -> the migration refuses and changes nothing
  3  apply       0037 verbatim (wall clock printed: the lock window); verify all t
  4  re-apply    nothing changes, and a run recorded after the paste keeps its dry_run value
  5  behaviour   each new CHECK refuses an email and a phone number and accepts the identifiers in use; maturity refuses
                 an unknown state; an UPDATE still moves updated_at with the empty search_path; lane_run takes dry_run
  6  faults      four planted faults, each caught by its named check
  7  rollback    0037_rollback.sql returns the twin to its post-setup snapshot
  T  teardown    fixture rows out, 0036 rolled back, grants restored: snapshot equals Z

Usage:  python3 supabase/scripts/rehearse_0037.py              # print the plan, no connection
        python3 supabase/scripts/rehearse_0037.py --execute    # twin only
        python3 supabase/scripts/rehearse_0037.py --teardown-only   # recovery after an interrupted run
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rehearse_0036 as r36  # noqa: E402

MIG = os.path.join(r36.SUPA, "migrations", "0037_hygiene_batch.sql")
VERIFY = os.path.join(r36.SUPA, "staging", "0037_verify.sql")
ROLLBACK = os.path.join(r36.SUPA, "staging", "0037_rollback.sql")
AT = "2001-01-01 00:00:00+00"      # marks fixture rows
PII = [("claim", "judge_model"), ("claim_verification", "run_id"), ("claim_verification", "checker_model"),
       ("claim_label", "sample_run"), ("claim_label", "stratum"), ("claim_label", "labeler"),
       ("judge_audit", "batch"), ("judge_audit", "judge_model")]
IDS = ["claude-opus-5-5", "claude-opus-5-6", "quote-match-v1", "web-ground-2026-12-30", "yed452-20261220T093015Z",
       "sample-2026-12-30-a", "first_hand", "alex", "9dcbc999-b4ed-4a51-b48a-10aaf171f1ba", "gpt-5.2-codex", "gemini-3-pro"]
SNAP = """
select 'cols', md5(string_agg(table_schema||'.'||table_name||'.'||column_name||':'||data_type||':'||is_nullable||':'||coalesce(column_default,''), '|'
  order by table_schema, table_name, column_name)) from information_schema.columns where table_schema in ('public','topic_intelligence');
select 'cons', md5(string_agg(conrelid::regclass::text||'.'||conname||':'||pg_get_constraintdef(oid), '|' order by conrelid::regclass::text, conname))
  from pg_constraint where connamespace = 'public'::regnamespace;
select 'rels', md5(string_agg(c.oid::regclass::text||':'||c.relkind::text||':'||c.relrowsecurity::text||':'||coalesce((select string_agg(x::text, ',' order by x::text) from unnest(c.relacl) x),'')||':'||coalesce(c.reloptions::text,'')
  ||':'||coalesce(obj_description(c.oid, 'pg_class'),''), '|' order by c.oid::regclass::text)) from pg_class c
  where c.relnamespace in ('public'::regnamespace, 'topic_intelligence'::regnamespace) and c.relkind in ('r','v','m','i');
select 'idx', md5(string_agg(indexdef, '|' order by indexname)) from pg_indexes where schemaname = 'public';
select 'trgs', md5(string_agg(pg_get_triggerdef(oid)||tgenabled::text, '|' order by tgrelid::regclass::text, tgname)) from pg_trigger where not tgisinternal;
select 'fns', md5(string_agg(oid::regprocedure::text||prosrc||coalesce(proconfig::text,'')||coalesce(proacl::text,''), '|' order by oid::regprocedure::text))
  from pg_proc where pronamespace = 'public'::regnamespace and prokind = 'f';
select 'view', md5(pg_get_viewdef('topic_intelligence.topic_intelligence_health'::regclass));
select 'lanes', md5(string_agg(to_jsonb(r)::text, '|' order by lane)) from public.lane_registry r;
select 'runs', count(*)::text || md5(coalesce(string_agg(to_jsonb(r)::text, '|' order by lane, started_at), '')) from public.lane_run r;
select 'claims', count(*)::text || md5(string_agg(id::text||status||coalesce(judge_model,''), '|' order by id)) from public.claim;
"""
SETUP = f"""begin;
revoke select on public.doc_claims from anon, authenticated;
insert into public.lane_run (lane, started_at, finished_at, status, items_seen, items_written, items_refused, credits_spent) values
 ('research_frontier', '{AT}', '{AT}', 'success', 250, 0, 0, 0), ('research_frontier', '{AT}'::timestamptz + interval '7 days', '{AT}'::timestamptz + interval '7 days', 'success', 260, 0, 0, 0),
 ('hiring_pulse', '{AT}', '{AT}', 'success', 4000, 0, 0, 0);
commit;"""
TEAR = """begin; delete from public.lane_run where started_at < '2001-03-01';
delete from public.doc_claims where claim_key = 'rehearse_0037'; grant select on public.doc_claims to anon, authenticated; commit;"""
FAULTS = [
    ("alter table public.judge_audit drop constraint judge_audit_batch_no_pii;", "pii_judge_audit_batch",
     "alter table public.judge_audit add constraint judge_audit_batch_no_pii check (public.no_contact_pii_v2(batch));"),
    ("update public.lane_registry set maturity = 'verified' where lane = 'feeds';", "maturity_values",
     "update public.lane_registry set maturity = 'built' where lane = 'feeds';"),
    ("update public.lane_run set dry_run = true where lane = 'hiring_pulse';", "dry_run_backfill",
     "update public.lane_run set dry_run = false where lane = 'hiring_pulse';"),
    ("alter function public.set_updated_at() reset search_path;", "search_path_fixed",
     "alter function public.set_updated_at() set search_path = '';"),
]
RESULTS: list[bool] = []


def gate(name: str, ok: bool, note: str = "") -> None:
    RESULTS.append(ok)
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f"  {note}" if note else ""), flush=True)


def run_file(path: str) -> tuple[bool, str, float]:
    r36.refuse_non_twin()
    t = time.time()
    p = subprocess.run([r36.PSQL, r36.TWIN_CONN, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", path], text=True,
                       capture_output=True, env=r36.child_env())
    return p.returncode == 0, p.stderr.strip(), time.time() - t


def verify() -> dict:
    """One read-only session, one check at a time: on the un-migrated twin a missing column reads as 'err'."""
    body = re.sub(r"^--.*\n", "", open(VERIFY, encoding="utf-8").read(), flags=re.M).split("\norder by 2, 1;")[0]
    checks = body.split("\nunion all ")
    p = subprocess.run([r36.PSQL, r36.TWIN_CONN, "-X", "-tA", "-F", "\t"], text=True, capture_output=True, env=r36.child_env(),
                       input="set session characteristics as transaction read only;\n" + "\n".join(c + ";" for c in checks))
    got = dict(ln.split("\t", 1) for ln in p.stdout.splitlines() if "\t" in ln)
    return {re.match(r"select '(\w+)'", c).group(1): got.get(re.match(r"select '(\w+)'", c).group(1), "err") for c in checks}


def verify_whole_file() -> bool:
    """The file exactly as Alex pastes it: one result set, every row t."""
    out = r36.psql(["-tA", "-F", "\t", "-f", VERIFY]).stdout.splitlines()
    return len(out) == len(verify()) and all(ln.endswith("\tt") for ln in out)


def refused(sql: str) -> str:
    """Run in a transaction that always rolls back; '' when accepted, else the error line."""
    p = r36.psql([], stdin="begin;\n" + sql + "\nrollback;\n", check=False)
    return "" if p.returncode == 0 else (p.stderr.strip().splitlines() or ["?"])[0]


def behaviour() -> None:
    vals = ["reach jane.doe@example.com", "call +1 (212) 555-0142"]
    # Evaluate the installed CHECK expressions themselves, so empty tables are tested too.
    sql = "".join(f"select '{t}.{c}', pg_get_constraintdef(oid) from pg_constraint where conname = '{t}_{c}_no_pii';\n" for t, c in PII)
    defs = r36.kv(sql)
    gate("5a every new CHECK calls no_contact_pii_v2 on its own column",
         all(defs.get(f"{t}.{c}") == f"CHECK (no_contact_pii_v2({c}))" for t, c in PII))
    q = "".join(f"select '{i}', public.no_contact_pii_v2({r36.lit(v)})::text;\n" for i, v in enumerate(vals + IDS))
    r = r36.kv(q)
    gate("5b email and phone refused, identifiers in use accepted",
         [r[str(i)] for i in range(len(vals + IDS))] == ["false"] * 2 + ["true"] * len(IDS),
         "" if all(r[str(i + 2)] == "true" for i in range(len(IDS))) else str([v for i, v in enumerate(IDS) if r[str(i + 2)] != "true"]))
    row = "where id = (select id from public.claim order by id limit 1);"
    gate("5c a real UPDATE of claim.judge_model with an email is refused by its CHECK",
         "claim_judge_model_no_pii" in refused(f"update public.claim set judge_model = '{vals[0]}' {row}"))
    e = refused(f"update public.claim set judge_verdict = 'supported', judge_model = 'claude-opus-5-6', "
                f"judge_prompt_hash = repeat('a', 64), judged_at = now() {row}")   # 0023: the four are set together
    gate("5d a full judge record with a model id is accepted", e == "", e)
    gate("5e maturity refuses an unknown state",
         "lane_registry_maturity_check" in refused("update public.lane_registry set maturity = 'live' where lane = 'feeds';"))
    gate("5f updated_at still moves on UPDATE with the empty search_path", refused(
        "do $$ declare a timestamptz; b timestamptz; i uuid; begin select id, updated_at into i, a from public.company where updated_at < now() limit 1; "
        "update public.company set name = name where id = i; select updated_at into b from public.company where id = i; "
        "if b is distinct from now() or a is not distinct from b then raise exception 'updated_at did not move'; end if; end $$;") == "")
    gate("5g lane_run takes a dry_run row", refused(
        f"insert into public.lane_run (lane, started_at, status, items_seen, items_written, dry_run) values ('feeds', '{AT}', 'success', 1, 0, true);") == "")


def teardown(z: dict | None) -> None:
    print("[T] teardown")
    st = r36.kv("select 'm37', exists (select 1 from information_schema.columns where table_schema='public' and table_name='lane_run' and column_name='dry_run')::text;\n"
                "select 'm36', exists (select 1 from information_schema.columns where table_schema='public' and table_name='claim_usage' and column_name='stage')::text;\n"
                "select 'dc', (to_regclass('public.doc_claims') is not null)::text;")
    if st["m37"] == "true" or st["dc"] == "false":
        ok, err, _ = run_file(ROLLBACK)
        print("  0037 rollback:", "ok" if ok else err[-300:])
    r36.psql([], stdin=TEAR)
    if st["m36"] == "true":
        r36.run_sql(r36.commented_block(r36.read_migration(), "ROLLBACK"), "0036 rolled back")
    if z is not None:
        d = r36.diff(z, r36.kv(SNAP))
        r36.show_diff(d)
        gate("T the twin equals snapshot Z", not d)


def main() -> int:
    if "--teardown-only" in sys.argv:
        teardown(None)
        return 0
    if "--execute" not in sys.argv:
        print(__doc__)
        return 0
    r36.refuse_non_twin()
    print(f"TARGET twin {r36.TWIN_REF}; prod is refused\n[0] as found")
    z = r36.kv(SNAP)
    gate("0 snapshot Z", len(z) == 10, f"{len(z)} keys")
    try:
        print("[P] setup")
        gate("P 0036 applied", r36.apply("0036"))
        r36.psql([], stdin=SETUP)
        a = r36.kv(SNAP)
        print("[1] negative control")
        v = verify()
        gate("1 no value check passes before apply", all(x != "t" for n, x in v.items() if not n.startswith("keep_")),
             str([n for n, x in v.items() if x == "t" and not n.startswith("keep_")] or ""))
        gate("1 keep checks pass before apply", all(x == "t" for n, x in v.items() if n.startswith("keep_")),
             str([n for n, x in v.items() if x != "t" and n.startswith("keep_")] or ""))
        print("[2] guard")
        r36.psql([], stdin="insert into public.doc_claims (document_sha256, claim_key, claim_text) values ('x', 'rehearse_0037', 'x');")
        ok, err, _ = run_file(MIG)
        gate("2 a row in doc_claims stops the migration", not ok and "doc_claims holds 1 row" in err)
        r36.psql([], stdin="delete from public.doc_claims where claim_key = 'rehearse_0037';")
        gate("2 nothing was changed", r36.kv(SNAP) == a)
        view = "select tripwire, to_jsonb(h)::text from topic_intelligence.topic_intelligence_health h where tripwire <> 'canonicalization_backlog';"
        others = r36.kv(view)
        print("[3] apply")
        ok, err, secs = run_file(MIG)
        gate("3 0037 applies", ok, f"{secs:.1f}s wall clock" + ("" if ok else " :: " + err[-400:]))
        v = verify()
        gate(f"3 verify {sum(x == 't' for x in v.values())}/{len(v)} t", all(x == "t" for x in v.values()), str([n for n, x in v.items() if x != "t"] or ""))
        gate("3 the other five health rows are unchanged", len(others) == 5 and r36.kv(view) == others)
        gate("3 the verify file pasted whole returns one result set, all t", verify_whole_file())
        print("[4] re-apply")
        r36.psql([], stdin=f"insert into public.lane_run (lane, started_at, status, items_seen, items_written, dry_run) values ('research_frontier', '{AT}'::timestamptz + interval '14 days', 'success', 9, 0, false);")
        b = r36.kv(SNAP)
        ok, err, _ = run_file(MIG)
        gate("4 second paste succeeds and changes nothing (a later run keeps dry_run = false)", ok and r36.kv(SNAP) == b)
        r36.psql([], stdin=f"delete from public.lane_run where started_at = '{AT}'::timestamptz + interval '14 days';")
        b = r36.kv(SNAP)
        print("[5] behaviour")
        behaviour()
        gate("5 probes left nothing behind", r36.kv(SNAP) == b)
        print("[6] planted faults")
        for bad, name, fix in FAULTS:
            r36.psql([], stdin=bad)
            v = verify()
            r36.psql([], stdin=fix)
            gate(f"6 {name} catches its fault, and only it", [n for n, x in v.items() if x != "t"] == [name])
        gate("6 faults undone", r36.kv(SNAP) == b)
        print("[7] rollback")
        ok, err, _ = run_file(ROLLBACK)
        d = r36.diff(a, r36.kv(SNAP))
        r36.show_diff(d)
        gate("7 rollback returns the post-setup snapshot", ok and not d, "" if ok else err[-300:])
    finally:
        teardown(z)
    print(f"\nrehearse_0037: {sum(RESULTS)}/{len(RESULTS)} gates passed")
    return 0 if all(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
