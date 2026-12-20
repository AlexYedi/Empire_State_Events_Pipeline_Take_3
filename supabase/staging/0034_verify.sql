-- 0034_verify.sql: probes for supabase/migrations/0034_postgres_idle_in_txn_timeout.sql (YED-454).
-- Read-only. Two statements, each one result set (the dashboard SQL editor shows only the last statement's result,
-- so paste them one at a time). rehearse_0034.py runs step 0 at gates 1, 2 and 5 and step 1 at gates 1 (negative
-- control: gated rows read f before apply) and 2 (every row t).
--
-- 0. BEFORE and AFTER the paste. Expected change, and nothing else among the `role` / `dbrole` rows:
--      role / postgres   {search_path=...} -> {search_path=...,idle_in_transaction_session_timeout=5min}
--    `session` rows are this connection's live values (informational: the editor's connection may predate the paste).
--    `counter` rows are cumulative statistics for the null-baseline delta, never compared for equality.
select section, obj, val from (
  select 'role' as section, r.rolname::text as obj, coalesce(array_to_string(r.rolconfig, ' | '), '<none>') as val
    from pg_roles r where r.rolname in ('postgres', 'service_role', 'pipeline_writer', 'authenticator', 'anon', 'authenticated')
  union all
  select 'dbrole', case when s.setrole = 0 then '(all roles)' else s.setrole::regrole::text end || ' @ ' || coalesce(d.datname, '(all dbs)'),
         array_to_string(s.setconfig, ' | ')
    from pg_db_role_setting s left join pg_database d on d.oid = s.setdatabase
   where s.setrole in (0, 'postgres'::regrole)
  union all
  select 'session', 'current_user', current_user::text
  union all
  select 'session', 'session_user (the login role; role settings bind to it)', session_user::text
  union all
  select 'session', 'idle_in_transaction_session_timeout', current_setting('idle_in_transaction_session_timeout')
  union all
  select 'session', 'transaction_timeout', current_setting('transaction_timeout')
  union all
  select 'session', 'statement_timeout', current_setting('statement_timeout')
  union all
  select 'counter', 'snapshot_at', now()::text
  union all
  select 'counter', 'sessions/abandoned/fatal/killed',
         (select sessions || '/' || sessions_abandoned || '/' || sessions_fatal || '/' || sessions_killed
            from pg_stat_database where datname = current_database())
) s order by section, obj;

-- 1. AFTER the paste: every row ok = t.
select check_name, ok from (
  select 1 as n, 'postgres_idle_in_txn_5min' as check_name,
         coalesce((select array(select e from unnest(setconfig) e where e like 'idle\_in\_transaction\_session\_timeout=%')
                     = array['idle_in_transaction_session_timeout=5min']
                     from pg_db_role_setting where setrole = 'postgres'::regrole and setdatabase = 0), false) as ok
  union all
  select 2, 'postgres_search_path_unchanged',
         coalesce((select 'search_path="\$user", public, extensions' = any(setconfig)
                     from pg_db_role_setting where setrole = 'postgres'::regrole and setdatabase = 0), false)
  union all
  select 3, 'postgres_rolconfig_exactly_two_entries',
         coalesce((select cardinality(setconfig) = 2
                     from pg_db_role_setting where setrole = 'postgres'::regrole and setdatabase = 0), false)
  union all
  select 4, 'postgres_no_transaction_timeout',
         not exists (select 1 from pg_db_role_setting s, unnest(s.setconfig) e
                      where s.setrole in (0, 'postgres'::regrole) and e like 'transaction\_timeout=%')
  union all
  select 5, 'no_other_row_sets_idle_timeout_for_postgres',
         not exists (select 1 from pg_db_role_setting s, unnest(s.setconfig) e
                      where e like 'idle\_in\_transaction\_session\_timeout=%'
                        and s.setrole in (0, 'postgres'::regrole)
                        and not (s.setrole = 'postgres'::regrole and s.setdatabase = 0))
  union all
  select 6, 'service_role_and_pipeline_writer_untouched',
         (select count(*) from pg_roles where rolname in ('service_role', 'pipeline_writer')) = 2
         and not exists (select 1 from pg_roles where rolname in ('service_role', 'pipeline_writer') and rolconfig is not null)
  union all
  select 7, 'authenticator_unchanged',
         (select rolconfig from pg_roles where rolname = 'authenticator')
           @> array['statement_timeout=8s', 'lock_timeout=8s']
         and not exists (select 1 from pg_roles r, unnest(r.rolconfig) e where r.rolname = 'authenticator'
                          and (e like 'idle\_in\_transaction%' or e like 'transaction\_timeout=%'))
) c order by n;
