-- 0033_verify.sql: probes for supabase/migrations/0033_hybrid_reaches_indexes.sql (YED-452 + YED-432).
-- Read-only. Two statements, each one result set (the dashboard SQL editor shows only the last statement's result,
-- so paste them one at a time). rehearse_0033.py runs step 0 at gates 1, 2 and 7 and step 1 at gates 1 (negative
-- control: every gated row must read f before apply) and 2 (every row t).
--
-- 0. BEFORE and AFTER the paste. Expected change, and nothing else among the `fn` rows:
--      fn / body_md5   f119bbaa9c27b8888ed5cd441258a392 (0024) -> the 0033 body md5
--      fn / shape      0024 -> 0033
--      fn / config     {search_path=public} -> {search_path=public,hnsw.iterative_scan=relaxed_order,hnsw.ef_search=1000}
--    fn / oid, signature, result columns and ACL are identical before and after (CREATE OR REPLACE), and all fn rows
--    are identical to the before-values again after the rollback.
--    `counter` rows are cumulative statistics, printed for the null-baseline delta (after minus before), never
--    compared for equality.
select section, obj, val from (
  select 'fn' as section, 'signature' as obj,
         coalesce((select string_agg(p.oid::regprocedure::text, ' | ') from pg_proc p
                    where p.proname = 'match_claims_hybrid' and p.pronamespace = 'public'::regnamespace), '<absent>') as val
  union all
  select 'fn', 'oid', coalesce((select p.oid::text from pg_proc p
                                 where p.oid = to_regprocedure('public.match_claims_hybrid(vector,text,integer,integer,integer,uuid[],text[],text[],text[])')), '<absent>')
  union all
  select 'fn', 'body_md5', coalesce((select md5(p.prosrc) from pg_proc p
                                      where p.oid = to_regprocedure('public.match_claims_hybrid(vector,text,integer,integer,integer,uuid[],text[],text[],text[])')), '<absent>')
  union all
  select 'fn', 'shape', coalesce((select case when md5(p.prosrc) = 'f119bbaa9c27b8888ed5cd441258a392' then '0024'
                                              when p.prosrc like '%-- 0033: legs on public.claim%' then '0033'
                                              else 'other' end
                                    from pg_proc p
                                   where p.oid = to_regprocedure('public.match_claims_hybrid(vector,text,integer,integer,integer,uuid[],text[],text[],text[])')), '<absent>')
  union all
  select 'fn', 'config', coalesce((select coalesce(p.proconfig::text, '{}') from pg_proc p
                                    where p.oid = to_regprocedure('public.match_claims_hybrid(vector,text,integer,integer,integer,uuid[],text[],text[],text[])')), '<absent>')
  union all
  select 'fn', 'result_columns',
         coalesce((select array_to_string(p.proargnames[10:], ',') || ' :: ' || p.prorettype::regtype::text
                          || ' stable=' || (p.provolatile = 's')::text || ' secdef=' || p.prosecdef::text
                     from pg_proc p
                    where p.oid = to_regprocedure('public.match_claims_hybrid(vector,text,integer,integer,integer,uuid[],text[],text[],text[])')), '<absent>')
  union all
  select 'fn', 'acl',
         coalesce((select coalesce(string_agg(e, ',' order by e collate "C"), 'NULL (default)')
                     from pg_proc p left join lateral (select case a.grantee when 0 then 'PUBLIC' else a.grantee::regrole::text end
                                                              || ':' || a.privilege_type as e
                                                         from aclexplode(p.proacl) a) s on true
                    where p.oid = to_regprocedure('public.match_claims_hybrid(vector,text,integer,integer,integer,uuid[],text[],text[],text[])')), '<absent>')
  union all
  select 'counter', 'snapshot_at', now()::text
  union all
  select 'counter', 'idx_scan:' || s.indexrelname, s.idx_scan::text
    from pg_stat_user_indexes s
   where s.relid = 'public.claim'::regclass and s.indexrelname in ('claim_embedding_hnsw', 'claim_tsv_gin', 'claim_status_idx')
  union all
  select 'counter', 'hot', (select n_tup_hot_upd || '/' || n_tup_upd from pg_stat_user_tables where relid = 'public.claim'::regclass)
) x
order by section, obj;

-- 1. AFTER the paste: every row must read ok = t. (Before the paste, the rehearsal expects the gated rows to read f.)
--    smoke_* call the function as the dashboard role (postgres) with the embedding of the lowest-id approved,
--    non-retired claim. The row with dense_rank 1 must be the exact nearest eligible claim, computed independently
--    here over both default statuses as (distance + 0, id): the probe itself, or a lower-id claim with an identical
--    embedding (YED-432 tie order). NOTE: this smoke call moves idx_scan; take the index-use snapshot AFTER step 1.
with f as (
  select p.* from pg_proc p
   where p.oid = to_regprocedure('public.match_claims_hybrid(vector,text,integer,integer,integer,uuid[],text[],text[],text[])')
),
e as (
  select $e$not (c.rank = 'deprecated' or (c.valid_to is not null and c.valid_to <= now()) or (select cv.outcome from public.claim_verification cv where cv.claim_id = c.id order by cv.checked_at desc, cv.id desc limit 1) is not distinct from 'contradicted')$e$ as txt
),
probe as (
  select c.id, c.embedding from public.claim_current c
   where c.status = 'approved' and not c.is_retired and c.embedding is not null
   order by c.id limit 1
),
nearest as (
  select c.id from public.claim_current c, probe
   where c.status in ('approved', 'candidate') and not c.is_retired and c.embedding is not null
   order by (c.embedding <=> probe.embedding) + 0, c.id limit 1
),
smoke as (
  select r.id, r.dense_rank from probe, public.match_claims_hybrid(probe.embedding, null, 20) r
)
select check_name, ok from (
  select 1 as n, 'one_overload_same_signature' as check_name,
         (select count(*) = 1 from pg_proc where proname = 'match_claims_hybrid' and pronamespace = 'public'::regnamespace)
         and exists (select 1 from f) as ok
  union all
  select 2, 'body_is_0033', coalesce((select prosrc like '%-- 0033: legs on public.claim%' from f), false)
  union all
  select 3, 'legs_read_claim_not_claim_current',
         coalesce((select prosrc ~ 'from public\.claim c\M' and prosrc !~ 'claim_current c\M'
                          and prosrc like '%join public.claim_current b on b.id = f.id and not b.is_retired%'
                          and (length(prosrc) - length(replace(prosrc, 'is_retired', ''))) / 10 = 1 from f), false)
  union all
  select 4, 'eligibility_inline_three_legs',
         coalesce((select (length(prosrc) - length(replace(prosrc, e.txt, ''))) / length(e.txt) = 3 from f, e), false)
  union all
  select 5, 'config_iterative_scan',
         coalesce((select proconfig = array['search_path=public', 'hnsw.iterative_scan=relaxed_order', 'hnsw.ef_search=1000'] from f), false)
  union all
  select 6, 'result_columns_unchanged',
         coalesce((select array_to_string(proargnames, ',') = 'query_embedding,query_text,match_count,candidate_n,rrf_k,'
                          'filter_entity_ids,filter_statuses,filter_tiers,filter_visibility,id,claim_text,claim_type,quote,'
                          'locator,provenance_tier,confidence,status,metadata,document_id,event_id,asserted_at,dense_rank,'
                          'keyword_rank,rrf_score,review_flag,last_check_outcome,is_overdue,visibility'
                          and not prosecdef and provolatile = 's' from f), false)
  union all
  select 7, 'exec_service_role_only',
         coalesce((select has_function_privilege('service_role', f.oid, 'execute')
                          and not has_function_privilege('anon', f.oid, 'execute')
                          and not has_function_privilege('authenticated', f.oid, 'execute') from f), false)
  union all
  select 8, 'eligibility_equals_claim_current',
         (select count(*) = 0 from public.claim c join public.claim_current cc on cc.id = c.id
           where (not (c.rank = 'deprecated' or (c.valid_to is not null and c.valid_to <= now()) or (select cv.outcome from public.claim_verification cv where cv.claim_id = c.id order by cv.checked_at desc, cv.id desc limit 1) is not distinct from 'contradicted'))
                 is distinct from (not cc.is_retired))
  union all
  select 9, 'no_zero_norm_embeddings',
         not exists (select 1 from public.claim where embedding is not null and vector_norm(embedding) = 0)
  union all
  select 10, 'smoke_returns_20_rows', (select count(*) = 20 from smoke)
  union all
  select 11, 'smoke_dense_rank_1_is_exact_nearest',
         (select count(*) = 1 from smoke s, nearest n where s.dense_rank = 1 and s.id = n.id)
) x
order by n;
