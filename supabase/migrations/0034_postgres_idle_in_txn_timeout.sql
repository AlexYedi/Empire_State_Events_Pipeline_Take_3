-- =============================================================================
-- 0034 · a 5-minute idle-in-transaction timeout on the `postgres` login role (audit R4)
-- Linear: YED-454. Plan: docs/proposals/2026-12-20-postgres-fixes-execution-plan.md (PR #519) v2 item 4 + Decision 2.
-- Decision 2 (Alex, 2026-12-20): option A, `postgres` gets idle_in_transaction_session_timeout = 5min, no
-- transaction cap.
--
-- NOT APPLIED. DDL is applied by Alex from the dashboard after a twin rehearsal (CLAUDE.md invariant 2):
--   python3 supabase/scripts/rehearse_0034.py --execute
-- Before AND after the paste, run staging/0034_verify.sql step 0 on prod (read-only) and keep both outputs.
-- After the paste, step 1 must show every row ok = t.
--
-- WHY: audit failure mode F4 (docs/proposals/2026-11-19-postgres-mistakes-audit.md, row 2). A direct session that
--   opens a transaction and then waits on something slow (an LLM, Notion, HTTP or embedding call, or a script that
--   crashed half way) holds its locks and its snapshot until someone notices. Today
--   idle_in_transaction_session_timeout = 0 everywhere, so nothing ends it. Every direct session to this database
--   logs in as `postgres` (the dashboard SQL editor, MI_DB_DSN scripts, rehearsal harnesses), so `postgres` is
--   where the guard has to sit. The setting ends a session only after it has sat IDLE inside an open transaction
--   for 5 minutes; it never touches a running statement (a long query or a VACUUM keeps running).
--
-- WHAT IS NOT HERE, AND WHY (the plan's R4 also named service_role and pipeline_writer; measured 2026-12-20,
--   evidence in supabase/evidence/2026-12-postgres-fixes/0034_design_notes.md):
--   service_role  PostgREST does apply impersonated-role settings (twin: a diagnostic RPC read idle 30s / txn 3min
--                 after `alter role service_role set ...` + `notify pgrst, 'reload config'`). But every PostgREST
--                 request already runs under authenticator's statement_timeout = 8s and never idles inside its
--                 transaction, so a 30s idle / 180s transaction cap can never fire first. When forced to fire (txn
--                 2s, pg_sleep(4)) it killed the backend (FATAL) and PostgREST answered 503 PGRST001 after 14 s of
--                 retries, where the statement timeout gives a clean 57014. Zero protection, a worse failure mode:
--                 left out.
--   pipeline_writer  NOLOGIN; its only member is postgres. Role settings apply to the session's LOGIN role only
--                 (never via SET ROLE or membership), so a setting on it would never take effect: left out.
--   transaction_timeout on postgres: not set (Decision 2: it would cap long dashboard maintenance).
--
-- WHAT (one transaction; idempotent: a second paste raises a NOTICE and changes nothing):
--   PART 1  preflight. Raises unless the session is postgres; the cluster is PG 17; postgres can log in; and the
--           setting is in exactly one of two states:
--             PRE   no idle_in_transaction_session_timeout in any pg_db_role_setting row that applies to postgres
--                   (role-wide, postgres-in-this-database, or database-wide)
--             POST  role-wide postgres row holds idle_in_transaction_session_timeout=5min, no other row sets it.
--                   NOTICE, then the same ALTER is a no-op in effect.
--           Anything else (another value, or a per-database override) raises: inspect by hand. Records the full
--           role-wide rolconfig for PART 3.
--   PART 2  ALTER ROLE postgres SET idle_in_transaction_session_timeout = '5min'.
--   PART 3  postflight. Raises (rolling everything back) unless the role-wide rolconfig is exactly the PART 1 value
--           plus the one new entry (search_path untouched); service_role and pipeline_writer still carry no timeout
--           setting; and no other pg_db_role_setting row sets the parameter.
--
-- TAKES EFFECT for backends that START after the paste. Role settings bind once, at backend start, to the LOGIN role
--   (session_user). Through the Supavisor pooler a new client connection can be handed a backend that started
--   earlier, which keeps the value it started with until the pooler retires it (twin rehearsal, 2026-12-20). The same
--   lag applies to the rollback. On prod no postgres backend was open at 2026-12-20 14:4x UTC (pg_stat_activity),
--   so the next ones start with 5min. After the paste, a FRESH dashboard editor tab must show
--   `show idle_in_transaction_session_timeout` = 5min (verify step 0 also prints session_user). No restart needed.
-- RE-RUNNABLE, lock_timeout 5s (ALTER ROLE locks only the pg_db_role_setting row); re-paste on timeout.
-- ROLLBACK: the ROLLBACK-BEGIN..ROLLBACK-END block at the end of this file. PART 1 proved the prior value was
--   ABSENT, so RESET restores the captured prior state, provided nobody set another value in between. Like the
--   apply, it reaches new backends only.
-- =============================================================================

begin;
set local lock_timeout = '5s';

-- PART 1 ----------------------------------------------------------------------
create temp table _0034_before on commit drop as
  select coalesce((select setconfig from pg_db_role_setting
                    where setrole = 'postgres'::regrole and setdatabase = 0), '{}'::text[]) as cfg;

do $$
declare
  role_cfg text[] := (select cfg from _0034_before);
  role_val text[] := array(select e from unnest((select cfg from _0034_before)) e
                            where e like 'idle\_in\_transaction\_session\_timeout=%');
  other_n int;
begin
  if current_user <> 'postgres' then
    raise exception '0034 preflight: run as postgres (the dashboard SQL editor), not %', current_user;
  end if;
  if current_setting('server_version_num')::int / 10000 <> 17 then
    raise exception '0034 preflight: expected PostgreSQL 17, found %', current_setting('server_version');
  end if;
  if not (select rolcanlogin from pg_roles where rolname = 'postgres') then
    raise exception '0034 preflight: postgres is not a login role';
  end if;
  -- rows other than the role-wide postgres row that would set the parameter for a postgres session
  select count(*) into other_n
    from pg_db_role_setting s, unnest(s.setconfig) e
   where e like 'idle\_in\_transaction\_session\_timeout=%'
     and ((s.setrole = 'postgres'::regrole and s.setdatabase <> 0)
          or (s.setrole = 0 and s.setdatabase in (0, (select oid from pg_database where datname = current_database()))));
  if other_n > 0 then
    raise exception '0034 preflight: a per-database or database-wide row already sets idle_in_transaction_session_timeout; inspect pg_db_role_setting by hand';
  end if;
  if cardinality(role_val) = 0 then
    raise notice '0034 preflight: PRE (postgres has no idle_in_transaction_session_timeout); rolconfig = %', role_cfg;
  elsif role_val = array['idle_in_transaction_session_timeout=5min'] then
    raise notice '0034 preflight: POST (already applied); the ALTER below changes nothing';
  else
    raise exception '0034 preflight: postgres already has %; not the captured prior state, inspect by hand', role_val;
  end if;
end $$;

-- PART 2 ----------------------------------------------------------------------
alter role postgres set idle_in_transaction_session_timeout = '5min';

-- PART 3 ----------------------------------------------------------------------
do $$
declare
  before_cfg text[] := array(select e from unnest((select cfg from _0034_before)) e
                              where e not like 'idle\_in\_transaction\_session\_timeout=%' order by e);
  after_cfg text[] := array(select e from unnest(coalesce((select setconfig from pg_db_role_setting
                              where setrole = 'postgres'::regrole and setdatabase = 0), '{}'::text[])) e order by e);
  other_n int;
begin
  if after_cfg <> array(select e from unnest(before_cfg || 'idle_in_transaction_session_timeout=5min'::text) e order by e) then
    raise exception '0034 postflight FAILED: postgres rolconfig is %, expected % plus idle_in_transaction_session_timeout=5min',
      after_cfg, before_cfg;
  end if;
  if exists (select 1 from pg_roles where rolname in ('service_role', 'pipeline_writer')
              and exists (select 1 from unnest(coalesce(rolconfig, '{}'::text[])) e
                           where e like 'idle\_in\_transaction\_session\_timeout=%' or e like 'transaction\_timeout=%')) then
    raise exception '0034 postflight FAILED: service_role or pipeline_writer carries a timeout setting (0034 sets none)';
  end if;
  select count(*) into other_n
    from pg_db_role_setting s, unnest(s.setconfig) e
   where e like 'idle\_in\_transaction\_session\_timeout=%'
     and not (s.setrole = 'postgres'::regrole and s.setdatabase = 0)
     and s.setrole in (0, 'postgres'::regrole);
  if other_n > 0 then
    raise exception '0034 postflight FAILED: another pg_db_role_setting row sets the parameter for postgres sessions';
  end if;
  raise notice '0034 applied: postgres idle_in_transaction_session_timeout = 5min (new sessions)';
end $$;

commit;

-- =============================================================================
-- ROLLBACK (paste the block below without the leading "-- " on each line). PART 1 proved the prior value was absent,
-- so RESET restores the captured state exactly; search_path and every other entry are untouched.
-- =============================================================================
-- ROLLBACK-BEGIN
-- begin;
-- set local lock_timeout = '5s';
-- alter role postgres reset idle_in_transaction_session_timeout;
-- do $$
-- begin
--   if exists (select 1 from pg_db_role_setting s, unnest(s.setconfig) e
--               where s.setrole = 'postgres'::regrole and e like 'idle\_in\_transaction\_session\_timeout=%') then
--     raise exception '0034 rollback FAILED: postgres still carries idle_in_transaction_session_timeout';
--   end if;
--   raise notice '0034 rolled back: postgres idle_in_transaction_session_timeout removed (new sessions get 0)';
-- end $$;
-- commit;
-- ROLLBACK-END
