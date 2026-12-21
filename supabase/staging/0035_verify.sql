-- 0035_verify.sql: probes for supabase/migrations/0035_claim_fillfactor_drop_status_idx.sql (YED-453).
-- Read-only. Two statements, each one result set (the dashboard SQL editor shows only the last statement's result,
-- so paste them one at a time). rehearse_0035.py runs step 0 before and after apply and after rollback, and step 1
-- as a negative control before apply (gated rows read f) and after apply (every row t).
--
-- 0. BEFORE and AFTER the paste. Expected changes, and nothing else among the `shape` rows:
--      shape / reloptions        <none> -> fillfactor=85
--      shape / indexes           11 -> 10 (claim_status_idx gone; the other 10 definitions unchanged: md5 below)
--    `live` rows are the pre-paste go/no-go: both 0 right before pasting the migration (else wait and re-run step 0).
--    `data` rows must be equal before and after (the rewrite moves no row). `size` rows move by construction: the
--    rewrite drops dead tuples and leaves 15% of each page free. `counter` rows are cumulative statistics for the
--    null-baseline delta (HOT %: n_tup_hot_upd / n_tup_upd, as a delta from the after snapshot), never compared.
select section, obj, val from (
  select 'shape' as section, 'reloptions' as obj, coalesce(array_to_string(reloptions, ','), '<none>') as val
    from pg_class where oid = 'public.claim'::regclass
  union all
  select 'shape', 'indexes', count(*)::text || ' | ' || string_agg(indexrelid::regclass::text, ',' order by indexrelid::regclass::text)
    from pg_index where indrelid = 'public.claim'::regclass
  union all
  select 'shape', 'other 10 index defs md5 (expect 18f20e3907cb5383b9fc4978448f5a88)',
         md5(string_agg(pg_get_indexdef(indexrelid), '|' order by indexrelid::regclass::text))
    from pg_index where indrelid = 'public.claim'::regclass
     and indexrelid <> coalesce(to_regclass('public.claim_status_idx'), 0)
  union all
  select 'shape', 'match_claims_hybrid body md5 (0033: 112f19de35288d173d49bb029c78f630)', md5(prosrc)
    from pg_proc where oid = to_regprocedure('public.match_claims_hybrid(vector,text,integer,integer,integer,uuid[],text[],text[],text[])')
  union all
  select 'data', 'rows', count(*)::text from public.claim
  union all
  select 'data', 'by status', string_agg(status || '=' || n, ',' order by status)
    from (select status, count(*) n from public.claim group by 1) s
  union all
  select 'size', 'heap pages | heap | toast | total',
         (select relpages::text from pg_class where oid = 'public.claim'::regclass) || ' | ' ||
         pg_size_pretty(pg_relation_size('public.claim')) || ' | ' ||
         pg_size_pretty(coalesce((select pg_relation_size(reltoastrelid) from pg_class where oid = 'public.claim'::regclass), 0)) || ' | ' ||
         pg_size_pretty(pg_total_relation_size('public.claim'))
  union all
  select 'live', 'API backends active in the last 2 min (want 0 right before the paste)', count(*)::text
    from pg_stat_activity where usename = 'authenticator' and state_change > now() - interval '2 minutes'
  union all
  select 'live', 'locks held on claim by other sessions (want 0)', count(*)::text
    from pg_locks where relation = 'public.claim'::regclass and pid <> pg_backend_pid() and granted  union all
  select 'counter', 'snapshot_at', now()::text
  union all
  select 'counter', 'upd / hot_upd / newpage_upd / dead', n_tup_upd || ' / ' || n_tup_hot_upd || ' / ' || n_tup_newpage_upd || ' / ' || n_dead_tup
    from pg_stat_user_tables where relid = 'public.claim'::regclass
  union all
  select 'counter', 'seq_scan / idx_scan', seq_scan || ' / ' || idx_scan
    from pg_stat_user_tables where relid = 'public.claim'::regclass
  union all
  select 'counter', 'idx_scan hnsw / gin / pkey', string_agg(idx_scan::text, ' / ' order by
           array_position(array['claim_embedding_hnsw','claim_tsv_gin','claim_pkey'], indexrelname::text))
    from pg_stat_user_indexes where indexrelname in ('claim_embedding_hnsw', 'claim_tsv_gin', 'claim_pkey')
) x order by section, obj;

-- 1. AFTER the paste: every row ok = t.
select check_name, ok from (
  select 1 as n, 'fillfactor_85' as check_name,
         coalesce((select reloptions = array['fillfactor=85'] from pg_class where oid = 'public.claim'::regclass), false) as ok
  union all
  select 2, 'claim_status_idx_dropped', to_regclass('public.claim_status_idx') is null
  union all
  select 3, 'ten_indexes_definitions_unchanged',
         (select count(*) = 10 and md5(string_agg(pg_get_indexdef(indexrelid), '|' order by indexrelid::regclass::text))
                 = '18f20e3907cb5383b9fc4978448f5a88'
            from pg_index where indrelid = 'public.claim'::regclass)
  union all
  select 4, 'all_indexes_valid_ready_not_clustered',
         not exists (select 1 from pg_index where indrelid = 'public.claim'::regclass
                      and (not indisvalid or not indisready or indisclustered))
  union all
  select 5, 'match_claims_hybrid_still_0033',
         coalesce((select md5(prosrc) = '112f19de35288d173d49bb029c78f630' from pg_proc
                    where oid = to_regprocedure('public.match_claims_hybrid(vector,text,integer,integer,integer,uuid[],text[],text[],text[])')), false)
) x order by n;
