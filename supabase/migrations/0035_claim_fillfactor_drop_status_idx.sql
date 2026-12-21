-- =============================================================================
-- 0035 · claim: fillfactor 85, drop claim_status_idx, one rewrite (audit R2, YED-453)
-- Linear: YED-453. Plan: docs/proposals/2026-12-20-postgres-fixes-execution-plan.md (PR #519) v2 step 3.
--
-- NOT APPLIED. DDL is applied by Alex from the dashboard after a twin rehearsal (CLAUDE.md invariant 2):
--   python3 supabase/scripts/rehearse_0035.py --execute
-- Before AND after the paste, run staging/0035_verify.sql step 0 on prod (read-only) and keep both outputs.
-- After the paste, step 1 must show every row ok = t.
-- WHEN: outside 07:00-09:00 UTC (the 0024 window rule) and with NO pipeline run in progress: check before pasting
--   that `.claude/hooks/event-claim.py` holds no claim and the mini's launchd jobs are idle. The transaction holds an
--   ACCESS EXCLUSIVE lock on claim from its first statement to commit (twin: 5-7 s for 5,731 rows; prod has ~11,900,
--   so expect ~10-15 s). Every read and write of claim waits for it. A REST call that waits past authenticator's 8 s
--   statement_timeout fails with 57014 and is NOT retried (spine_client.py retries socket errors only), and the anon
--   stats view (3 s) fails for the whole window. Nothing enforces the no-run rule but the check above.
-- BOUNDS: lock_timeout 5s bounds the WAIT for the lock (busy table: the paste fails fast and changes nothing);
--   statement_timeout 45s bounds the HOLD (a rewrite slower than that aborts and rolls everything back).
-- MEMORY (first prod paste, 2026-12-21 04:5x UTC, failed and rolled back, nothing changed): with 128MB and the
--   default 1 parallel maintenance worker, CLUSTER rebuilt the HNSW index in PARALLEL (prod's 14 MB heap is above
--   min_parallel_table_scan_size 8MB; the twin's 5 MB is not, so the rehearsal built serially and never took this
--   path). A parallel HNSW build puts its graph in dynamic shared memory sized by maintenance_work_mem, and the
--   container could not grow /dev/shm to 131 MB: ERROR 53200. Reproduced on the twin by forcing parallel planning
--   (intermittent: it depends on free shared memory). Serial builds use backend memory; 3/3 passed, ~4 s each.
-- AFTER: a second, separate paste `vacuum (analyze) public.claim;` sets the visibility map the rewrite leaves unset
--   (plain VACUUM takes SHARE UPDATE EXCLUSIVE: it blocks no read or write; it cannot run in a transaction block, so
--   it is its own paste).
--
-- WHY (prod, 2026-12-21 04:12 UTC, pg_stat_user_tables + pg_stat_statements; evidence 0035_design_notes.md):
--   Only 19% of claim updates are HOT (5,038 of 25,979); 18,094 moved the row to a new page. Two causes:
--   1. claim_status_idx. An update that changes an indexed column can never be HOT, and the main write path SETS
--      status (substrate.py approve / reject / demote: ~2,060 calls). Every one writes a new entry into all 11
--      indexes, HNSW included. Its readers do not need it: every app-side status filter also filters source_key or
--      id (their own indexes); match_claims_hybrid (0033) filters status after the HNSW/GIN legs; entity_neighborhood
--      starts from claim_entity; v_public_spine_stats counts approved claims (74% of rows) in two subqueries that
--      read ~3,100 buffers through the index on prod (EXPLAIN ANALYZE); as two seq scans of the rewritten heap they
--      read ~3,400-4,100: flat to slightly worse, milliseconds either way. idx_scan is 1,188 since the stats began,
--      ~12,000 tuples read per scan: it is never selective.
--   2. No free space. Fillfactor is 100, so a page has no room for the new version and HOT falls back to a new page.
--      A heap row is ~1 KB (the 384-dim embedding, ~1.5 KB, lives in TOAST); fillfactor 85 keeps ~1.2 KB free per
--      8 KB page, room for one new version beside the old one (page pruning reclaims the chain).
--   Fillfactor only shapes pages written after it is set, so the table is rewritten once.
--
-- WHY CLUSTER AND NOT VACUUM FULL (the plan said VACUUM FULL): VACUUM cannot run in a transaction block, and the
--   dashboard runs a multi-statement paste as one, so it would need its own paste with no lock_timeout in front of
--   it, and an ACCESS EXCLUSIVE request with no timeout queues behind any long reader and blocks every later one.
--   CLUSTER <table> USING <index> runs inside a transaction (here, inside a DO block): the same rewrite (new heap at
--   the new fillfactor, dead tuples dropped, every index rebuilt), under the bounds above, and atomic with the
--   ALTER and the DROP. The order matters, and is chosen: CLUSTER on the random-uuid primary key SCATTERS each
--   source's claims, about one per page, and the approve path flips a whole source at a time; at fillfactor 85 a
--   page has room for one new version, so a scattered row's update fits on its own page. Twin, same prod-like start
--   for every arm (0035_hot_arms log): HOT share of the approve path index kept 0%, drop only 2%, fillfactor 85 +
--   drop without rewrite 10%, rewrite grouped by source 32%, rewrite scattered by uuid 79%. That holds for the rows
--   that exist today (3,029 candidates await review); claims inserted later sit together and will do worse (~10-15%):
--   the plan's step-4 HOT check two weeks after the paste decides R3. SET WITHOUT CLUSTER clears the clustered mark.
--   No table is created (the dashboard appends ENABLE ROW LEVEL SECURITY after any CREATE TABLE; see
--   0034_prod_paste_verify.md); state passes between parts in transaction-local custom settings (yed0035.*).
--
-- WHAT (one transaction; idempotent: a second paste raises a NOTICE and rewrites nothing):
--   PART 1  preflight. Raises unless the session is postgres, PG 17, postgres owns claim, no index on claim is
--           marked clustered, and the state is exactly one of:
--             PRE   fillfactor unset, claim_status_idx present with its 0009 definition
--             POST  fillfactor = 85, claim_status_idx absent: NOTICE, nothing below changes anything
--           Records relfilenode, row count, status counts and the other 10 index definitions.
--   PART 0  LOCK claim ACCESS EXCLUSIVE first: one bounded wait, no lock upgrade later, counts taken under the lock.
--   PART 2  (PRE only) fillfactor 85; drop claim_status_idx; CLUSTER claim USING claim_pkey;
--           SET WITHOUT CLUSTER.
--           Then ANALYZE (planner statistics for the rewritten table; also in POST, harmless).
--   PART 3  postflight. Raises (rolling everything back) unless reloptions = {fillfactor=85}; claim_status_idx is
--           gone; the other 10 index definitions are unchanged and all valid; no index is marked clustered; in PRE
--           the relfilenode changed (the rewrite happened); row count and per-status counts are unchanged.
--
-- RE-RUNNABLE. lock_timeout 5s: if claim is busy the paste fails fast and changes nothing; re-paste later.
-- ROLLBACK: the ROLLBACK-BEGIN..ROLLBACK-END block at the end of this file: fillfactor reset, claim_status_idx
--   re-created from its 0009 definition. No rewrite is needed to roll back (pages keep their free space until
--   rewritten; harmless).
-- =============================================================================

begin;
set local lock_timeout = '5s';
set local statement_timeout = '45s';        -- bounds the lock HOLD (the rewrite); lock_timeout bounds the wait
set local maintenance_work_mem = '64MB';            -- HNSW graph for ~12k 384-dim vectors needs ~25 MB
set local max_parallel_maintenance_workers = 0;     -- serial index builds: see MEMORY below

-- PART 0 ----------------------------------------------------------------------
lock table public.claim in access exclusive mode;

-- PART 1 ----------------------------------------------------------------------
do $$
declare
  rel regclass := 'public.claim'::regclass;
  ff text[] := (select reloptions from pg_class where oid = 'public.claim'::regclass);
  sidx text := (select pg_get_indexdef(i.indexrelid) from pg_index i
                 where i.indrelid = 'public.claim'::regclass and i.indexrelid = to_regclass('public.claim_status_idx'));
  state text;
begin
  if current_user <> 'postgres' then
    raise exception '0035 preflight: run as postgres (the dashboard SQL editor), not %', current_user;
  end if;
  if current_setting('server_version_num')::int / 10000 <> 17 then
    raise exception '0035 preflight: expected PostgreSQL 17, found %', current_setting('server_version');
  end if;
  if (select relowner from pg_class where oid = rel) <> 'postgres'::regrole then
    raise exception '0035 preflight: public.claim is not owned by postgres';
  end if;
  if exists (select 1 from pg_index where indrelid = rel and indisclustered) then
    raise exception '0035 preflight: an index on claim is already marked clustered; inspect by hand';
  end if;
  if ff is null and sidx = 'CREATE INDEX claim_status_idx ON public.claim USING btree (status)' then
    state := 'PRE';
  elsif ff = array['fillfactor=85'] and sidx is null then
    state := 'POST';
  else
    raise exception '0035 preflight: unexpected state (reloptions %, claim_status_idx %); inspect by hand', ff, sidx;
  end if;
  perform set_config('yed0035.state', state, true);
  perform set_config('yed0035.relfilenode', (select relfilenode::text from pg_class where oid = rel), true);
  perform set_config('yed0035.rows', (select count(*)::text from public.claim), true);
  perform set_config('yed0035.by_status', (select string_agg(status || '=' || n, ',' order by status)
                                             from (select status, count(*) n from public.claim group by 1) s), true);
  perform set_config('yed0035.other_idx', (select string_agg(pg_get_indexdef(indexrelid), '|' order by indexrelid::regclass::text)
                                             from pg_index where indrelid = rel
                                              and indexrelid <> coalesce(to_regclass('public.claim_status_idx'), 0)), true);
  if state = 'PRE' then
    raise notice '0035 preflight: PRE (fillfactor unset, claim_status_idx present); % rows; rewriting', current_setting('yed0035.rows');
  else
    raise notice '0035 preflight: POST (already applied); nothing below changes anything';
  end if;
end $$;

-- PART 2 ----------------------------------------------------------------------
do $$
begin
  if current_setting('yed0035.state') = 'PRE' then
    alter table public.claim set (fillfactor = 85);
    drop index public.claim_status_idx;
    execute 'cluster public.claim using claim_pkey';
    alter table public.claim set without cluster;
  end if;
end $$;
analyze public.claim;

-- PART 3 ----------------------------------------------------------------------
do $$
declare
  rel regclass := 'public.claim'::regclass;
  other_now text := (select string_agg(pg_get_indexdef(indexrelid), '|' order by indexrelid::regclass::text)
                       from pg_index where indrelid = 'public.claim'::regclass);
begin
  if (select reloptions from pg_class where oid = rel) is distinct from array['fillfactor=85'] then
    raise exception '0035 postflight FAILED: claim reloptions are %, expected {fillfactor=85}',
      (select reloptions from pg_class where oid = rel);
  end if;
  if to_regclass('public.claim_status_idx') is not null then
    raise exception '0035 postflight FAILED: claim_status_idx still exists';
  end if;
  if other_now is distinct from current_setting('yed0035.other_idx') then
    raise exception '0035 postflight FAILED: the other claim indexes changed: % (was %)', other_now, current_setting('yed0035.other_idx');
  end if;
  if exists (select 1 from pg_index where indrelid = rel and (not indisvalid or not indisready or indisclustered)) then
    raise exception '0035 postflight FAILED: a claim index is invalid, not ready, or marked clustered';
  end if;
  if current_setting('yed0035.state') = 'PRE'
     and (select relfilenode::text from pg_class where oid = rel) = current_setting('yed0035.relfilenode') then
    raise exception '0035 postflight FAILED: claim was not rewritten (relfilenode unchanged)';
  end if;
  if (select count(*)::text from public.claim) <> current_setting('yed0035.rows')
     or (select string_agg(status || '=' || n, ',' order by status)
           from (select status, count(*) n from public.claim group by 1) s) <> current_setting('yed0035.by_status') then
    raise exception '0035 postflight FAILED: row or status counts changed during the rewrite';
  end if;
  raise notice '0035 applied: claim fillfactor 85, claim_status_idx dropped, % (rows %)',
    case current_setting('yed0035.state') when 'PRE' then 'table rewritten' else 'no rewrite (already applied)' end,
    current_setting('yed0035.rows');
end $$;

commit;

-- =============================================================================
-- ROLLBACK (paste the block below without the leading "-- " on each line). Restores the 0009 index and the default
-- fillfactor; the rewritten pages keep their free space until next rewritten (harmless). CREATE INDEX takes a SHARE
-- lock (writes wait while it builds; ~0.1 s).
-- =============================================================================
-- ROLLBACK-BEGIN
-- begin;
-- set local lock_timeout = '5s';
-- alter table public.claim reset (fillfactor);
-- create index if not exists claim_status_idx on public.claim using btree (status);
-- do $$
-- begin
--   if (select reloptions from pg_class where oid = 'public.claim'::regclass) is not null
--      or (select pg_get_indexdef('public.claim_status_idx'::regclass)) <> 'CREATE INDEX claim_status_idx ON public.claim USING btree (status)' then
--     raise exception '0035 rollback FAILED: fillfactor still set or claim_status_idx not restored';
--   end if;
--   raise notice '0035 rolled back: fillfactor default, claim_status_idx restored';
-- end $$;
-- commit;
-- ROLLBACK-END
