-- =============================================================================
-- 0033 · match_claims_hybrid reaches its HNSW and GIN indexes; id is the last tie-breaker
-- Linear: YED-452 (R1 of docs/proposals/2026-11-19-postgres-mistakes-audit.md) + YED-432 (tie order).
-- Plan: docs/proposals/2026-12-20-postgres-fixes-execution-plan.md step 1 (PR #519, with its review amendments).
--
-- NOT YET APPLIED. Twin rehearsal (supabase/scripts/rehearse_0033.py --execute) + Alex dashboard paste required
-- (CLAUDE.md invariant 2).
--
-- WHY: 0024's body sorts a CTE built on the claim_current VIEW (a LEFT JOIN LATERAL per row). An index can serve
-- `ORDER BY embedding <=> q LIMIT k` and `tsv @@ q` only on a TABLE scan, so every call scored every claim
-- (claim_embedding_hnsw: 3 scans ever, all hand probes; claim_tsv_gin: 2). The CTE carried c.* (the 1.5 KB
-- embedding) and was referenced three times, so it was materialized and spilled to temp (42.6M temp blocks read
-- over 201 calls), and the planner's rows=1 estimate made the final join a nested loop over the spill.
-- Baseline (supabase/evidence/2026-12-postgres-fixes/baseline.md): 201 calls, 365,227 ms total, mean 1,817 ms.
--
-- WHAT (one transaction, one statement that matters):
--   CREATE OR REPLACE of the same 9-argument function: same argument names, types and defaults, same 19 output
--   columns, same RRF formula, same EXECUTE grants (CREATE OR REPLACE keeps the ACL; the grant lines are
--   restated). retrieve.py needs no change. Design A of the second-fix-stop-rule review (2026-12-20; evidence file):
--     * q (materialized): websearch_to_tsquery parsed ONCE per call (0024 re-parsed it per candidate row: YED-572).
--     * The dense leg has two arms; parameter-only predicates route each call to exactly one (Postgres plans them as
--       One-Time Filters, so the other arm never executes, even under the generic plan a SQL function gets). The
--       route is wrapped in coalesce(..., false) so the two predicates are exact complements for every argument, NULL
--       included: candidate_n NULL (0024: `limit NULL` = unlimited) or filter_statuses NULL goes to the exact arm,
--       never to neither. A status set without 'approved' (a rare status: selective) also goes exact.
--         ann   (unfiltered calls: no entity / visibility / tier filter, statuses include 'approved' (74% of claims),
--               candidate_n <= 500): reads public.claim,
--               ORDER BY embedding <=> q LIMIT 2 * candidate_n, so claim_embedding_hnsw serves it.
--               hnsw.iterative_scan = relaxed_order keeps walking the graph until enough rows pass the status /
--               retirement filter; hnsw.ef_search = 1000 (pgvector's maximum; default 40): on prod data ef 40 missed
--               true neighbours on 11 of 20 calls, 100 on 4, 200 on 2, 400 and 1000 on none.
--         exact (any filter, a status set without 'approved', or candidate_n null or > 500):
--               ORDER BY (embedding <=> q) + 0, id: deliberately not
--               the index. Post-filtering an approximate scan fails on selective filters (an entity, public_ok, a
--               rare tier), and those candidate sets are small enough to scan exactly.
--       dense then sorts the arm's rows by (dist + 0, id) and keeps candidate_n. The `+ 0` matters on PG 17: without
--       it the planner reuses the arm's ORDER BY as a known order and stops reading early, which relaxed_order does
--       not guarantee (pgvector README's PG 17+ note; seen in the read-only plan, 2026-12-20).
--     * kw: the keyword leg reads public.claim directly, tsv @@ (the parsed tsquery), so claim_tsv_gin applies.
--     * the eligibility filters are 0024's base filters verbatim, with ONE rewrite: `not c.is_retired` (a view
--       column) becomes the view's own is_retired expression inline, on claim columns, in each of the three legs
--       (ann, exact, kw). The postflight checks the function holds that text exactly three times and that it agrees
--       with claim_current.is_retired on every claim. The final join to claim_current also keeps
--       `and not b.is_retired`, so any future drift between the copies drops rows instead of leaking retired claims.
--     * legs carry ids only; claim_current is joined ONCE, for the <= 2 x candidate_n fused ids.
--     * YED-432: id is the last sort key in both row_number() windows and the final ORDER BY, so ties are
--       reproducible. This is the only intended change in output, and only among exact ties. One stated limit: on the
--       HNSW arm, a distance tie wider than the 2 x candidate_n pool could lose its lowest ids before the (dist, id)
--       sort. Prod's largest group of identical embeddings is 2 (2026-12-20); the recall monitor watches it.
--
-- NOT HERE: YED-573 (keyword leg ANDs every term): a recall change, its own PR after this one, so this
-- migration keeps an exact-parity gate. retrieve.py's YED-572 retry ladder stays until prod shows a clean week.
--
-- RE-RUNNABLE: PART 1 accepts the 0024 shape (PRE) or the 0033 shape (already applied: NOTICE, then the same
-- CREATE OR REPLACE is a no-op in effect). lock_timeout 5s; re-paste on timeout.
--
-- APPLY (Alex, prod dashboard, "Run without RLS"): supabase/staging/0033_verify.sql step 0, this file, then
-- step 1 (every row ok = t). Outside 07:00-09:00 UTC. The dashboard does not show NOTICEs, so a successful paste of
-- this file reads "Success. No rows returned"; step 1 is the visible proof (the postflight would have raised).
-- ROLLBACK: the ROLLBACK-BEGIN..ROLLBACK-END block at the end of this file (the 0024 body, byte for byte).
-- =============================================================================

begin;
set local lock_timeout = '5s';

-- PART 1 ----------------------------------------------------------------------
do $pre$
declare
  f regprocedure := to_regprocedure('public.match_claims_hybrid(vector,text,integer,integer,integer,uuid[],text[],text[],text[])');
  src text;
begin
  if f is null then
    raise exception '0033 preflight: public.match_claims_hybrid (9-argument, 0024 shape) is missing. Apply 0024 first.';
  end if;
  if (select count(*) from pg_proc where proname = 'match_claims_hybrid' and pronamespace = 'public'::regnamespace) <> 1 then
    raise exception '0033 preflight: expected exactly one match_claims_hybrid overload';
  end if;
  if not exists (select 1 from pg_attribute where attrelid = 'public.claim_current'::regclass and attname = 'is_retired') then
    raise exception '0033 preflight: claim_current.is_retired missing (0024 not applied)';
  end if;
  if (select string_to_array(extversion, '.')::int[] from pg_extension where extname = 'vector') < array[0, 8, 0] then
    raise exception '0033 preflight: pgvector >= 0.8.0 needed for hnsw.iterative_scan';
  end if;
  if not exists (select 1 from pg_indexes where schemaname = 'public' and indexname = 'claim_embedding_hnsw'
                 and indexdef like '%USING hnsw (embedding vector_cosine_ops)%')
     or not exists (select 1 from pg_indexes where schemaname = 'public' and indexname = 'claim_tsv_gin'
                    and indexdef like '%USING gin (tsv)%') then
    raise exception '0033 preflight: claim_embedding_hnsw (hnsw, vector_cosine_ops) or claim_tsv_gin (gin) missing';
  end if;
  select prosrc into src from pg_proc where oid = f;
  if md5(src) = 'f119bbaa9c27b8888ed5cd441258a392' then
    raise notice '0033 preflight OK: PRE state (0024 body)';
  elsif src like '%-- 0033: legs on public.claim%' then
    raise notice '0033 preflight: already applied (0033 body present); re-applying is a no-op';
  else
    raise exception '0033 preflight: match_claims_hybrid body is neither the 0024 body (md5 f119bbaa...) nor 0033: %', md5(src);
  end if;
end
$pre$;

-- PART 2 ----------------------------------------------------------------------
create or replace function public.match_claims_hybrid(
  query_embedding    vector,
  query_text         text,
  match_count        integer DEFAULT 20,
  candidate_n        integer DEFAULT 40,
  rrf_k              integer DEFAULT 60,
  filter_entity_ids  uuid[]  DEFAULT NULL::uuid[],
  filter_statuses    text[]  DEFAULT ARRAY['approved'::text, 'candidate'::text],
  filter_tiers       text[]  DEFAULT NULL::text[],
  filter_visibility  text[]  DEFAULT NULL::text[])
returns table(id uuid, claim_text text, claim_type text, quote text, locator jsonb, provenance_tier text,
              confidence numeric, status text, metadata jsonb, document_id uuid, event_id uuid,
              asserted_at timestamp with time zone, dense_rank integer, keyword_rank integer,
              rrf_score double precision,
              review_flag text, last_check_outcome text, is_overdue boolean, visibility text)
language sql
stable
set search_path to 'public'
set hnsw.iterative_scan to 'relaxed_order'
set hnsw.ef_search to '1000'
as $function$
  -- 0033: legs on public.claim (HNSW + GIN reachable), ids only; claim_current joined once (YED-452, YED-432)
  with q as materialized (
    select websearch_to_tsquery('english', query_text) as tq
  ),
  ann as materialized (
    select c.id, c.embedding <=> query_embedding as dist
    from public.claim c
    where filter_entity_ids is null and filter_visibility is null and filter_tiers is null and coalesce(candidate_n <= 500 and filter_statuses @> array['approved'], false)
      and c.embedding is not null
      and c.status = any(filter_statuses)
      and not (c.rank = 'deprecated' or (c.valid_to is not null and c.valid_to <= now()) or (select cv.outcome from public.claim_verification cv where cv.claim_id = c.id order by cv.checked_at desc, cv.id desc limit 1) is not distinct from 'contradicted')
    order by c.embedding <=> query_embedding
    limit 2 * candidate_n
  ),
  exact as (
    select c.id, c.embedding <=> query_embedding as dist
    from public.claim c
    where not (filter_entity_ids is null and filter_visibility is null and filter_tiers is null and coalesce(candidate_n <= 500 and filter_statuses @> array['approved'], false))
      and c.embedding is not null
      and c.status = any(filter_statuses)
      and not (c.rank = 'deprecated' or (c.valid_to is not null and c.valid_to <= now()) or (select cv.outcome from public.claim_verification cv where cv.claim_id = c.id order by cv.checked_at desc, cv.id desc limit 1) is not distinct from 'contradicted')
      and (filter_visibility is null or c.visibility = any(filter_visibility))
      and (filter_tiers is null or c.provenance_tier = any(filter_tiers))
      and (filter_entity_ids is null
           or exists (select 1 from public.claim_entity ce
                      where ce.claim_id = c.id and ce.entity_id = any(filter_entity_ids))
           or exists (select 1 from public.event_entity ee
                      where ee.event_id = c.event_id and ee.entity_id = any(filter_entity_ids)))
    order by (c.embedding <=> query_embedding) + 0, c.id
    limit candidate_n
  ),
  dense as (
    select p.id, row_number() over (order by p.dist + 0, p.id) as r
    from (select id, dist from ann union all select id, dist from exact) p
    order by p.dist + 0, p.id
    limit candidate_n
  ),
  kw as (
    select c.id, row_number() over (order by ts_rank_cd(c.tsv, (select tq from q)) desc, c.id) as r
    from public.claim c
    where c.tsv @@ (select tq from q)
      and c.status = any(filter_statuses)
      and not (c.rank = 'deprecated' or (c.valid_to is not null and c.valid_to <= now()) or (select cv.outcome from public.claim_verification cv where cv.claim_id = c.id order by cv.checked_at desc, cv.id desc limit 1) is not distinct from 'contradicted')
      and (filter_visibility is null or c.visibility = any(filter_visibility))
      and (filter_tiers is null or c.provenance_tier = any(filter_tiers))
      and (filter_entity_ids is null
           or exists (select 1 from public.claim_entity ce
                      where ce.claim_id = c.id and ce.entity_id = any(filter_entity_ids))
           or exists (select 1 from public.event_entity ee
                      where ee.event_id = c.event_id and ee.entity_id = any(filter_entity_ids)))
    order by ts_rank_cd(c.tsv, (select tq from q)) desc, c.id
    limit candidate_n
  ),
  fused as (
    select coalesce(d.id, k.id) as id, d.r as dr, k.r as kr,
           coalesce(1.0 / (rrf_k + d.r), 0) + coalesce(1.0 / (rrf_k + k.r), 0) as score
    from dense d full outer join kw k on d.id = k.id
  )
  select b.id, b.claim_text, b.claim_type, b.quote, b.locator, b.provenance_tier, b.confidence,
         b.status, b.metadata, b.document_id, b.event_id, b.asserted_at,
         f.dr::integer, f.kr::integer, f.score::float,
         b.review_flag, b.last_check_outcome, b.is_overdue, b.visibility
  from fused f join public.claim_current b on b.id = f.id and not b.is_retired
  order by f.score desc, b.asserted_at desc nulls last, b.id
  limit match_count;
$function$;
revoke all on function public.match_claims_hybrid(vector, text, integer, integer, integer, uuid[], text[], text[], text[]) from public, anon, authenticated;
grant execute on function public.match_claims_hybrid(vector, text, integer, integer, integer, uuid[], text[], text[], text[]) to service_role;

-- PART 3 ----------------------------------------------------------------------
do $post$
declare
  f regprocedure := to_regprocedure('public.match_claims_hybrid(vector,text,integer,integer,integer,uuid[],text[],text[],text[])');
  eligibility constant text := $e$not (c.rank = 'deprecated' or (c.valid_to is not null and c.valid_to <= now()) or (select cv.outcome from public.claim_verification cv where cv.claim_id = c.id order by cv.checked_at desc, cv.id desc limit 1) is not distinct from 'contradicted')$e$;
  src text;
  cfg text[];
  n_diff bigint;
begin
  select prosrc, proconfig into src, cfg from pg_proc where oid = f;
  if src is null or src not like '%-- 0033: legs on public.claim%' then
    raise exception '0033 postflight FAILED: 0033 body not installed';
  end if;
  if (length(src) - length(replace(src, eligibility, ''))) / length(eligibility) <> 3 then
    raise exception '0033 postflight FAILED: the inline eligibility expression must appear exactly three times (ann, exact, kw)';
  end if;
  if src ~ 'claim_current c\M' or (length(src) - length(replace(src, 'is_retired', ''))) / 10 <> 1
     or src not like '%join public.claim_current b on b.id = f.id and not b.is_retired%' then
    raise exception '0033 postflight FAILED: the legs must read public.claim; is_retired only on the final join';
  end if;
  if cfg is distinct from array['search_path=public', 'hnsw.iterative_scan=relaxed_order', 'hnsw.ef_search=1000'] then
    raise exception '0033 postflight FAILED: proconfig is %', cfg;
  end if;
  if (select prosecdef or provolatile <> 's' or prorettype <> 'record'::regtype from pg_proc where oid = f) then
    raise exception '0033 postflight FAILED: function must be SECURITY INVOKER and STABLE';
  end if;
  if not has_function_privilege('service_role', f, 'execute')
     or has_function_privilege('anon', f, 'execute') or has_function_privilege('authenticated', f, 'execute') then
    raise exception '0033 postflight FAILED: EXECUTE must be service_role only (anon / authenticated denied)';
  end if;
  execute format('select count(*) from public.claim c join public.claim_current cc on cc.id = c.id '
                 'where (%s) is distinct from (not cc.is_retired)', eligibility) into n_diff;
  if n_diff <> 0 then
    raise exception '0033 postflight FAILED: inline eligibility disagrees with claim_current.is_retired on % claims', n_diff;
  end if;
  if exists (select 1 from public.claim where embedding is not null and vector_norm(embedding) = 0) then
    raise exception '0033 postflight FAILED: zero-norm embeddings exist (a cosine HNSW index cannot return them)';
  end if;
  if (select count(*) from public.claim) <> (select count(*) from public.claim_current) then
    raise exception '0033 postflight FAILED: claim and claim_current row counts differ';
  end if;
  raise notice '0033 postflight OK: 0033 body, eligibility = claim_current on all % claims, EXECUTE service_role only',
    (select count(*) from public.claim);
end
$post$;

commit;

-- =============================================================================
-- ROLLBACK (paste the block below, without the leading "-- "). Restores the 0024 body byte for byte (md5(prosrc)
-- f119bbaa9c27b8888ed5cd441258a392) and proconfig {search_path=public}. Same signature and return shape, so
-- CREATE OR REPLACE keeps the OID and the ACL. No data is touched, so this is a complete rollback.
-- =============================================================================
-- ROLLBACK-BEGIN
-- begin;
-- set local lock_timeout = '5s';
-- create or replace function public.match_claims_hybrid(
--   query_embedding    vector,
--   query_text         text,
--   match_count        integer DEFAULT 20,
--   candidate_n        integer DEFAULT 40,
--   rrf_k              integer DEFAULT 60,
--   filter_entity_ids  uuid[]  DEFAULT NULL::uuid[],
--   filter_statuses    text[]  DEFAULT ARRAY['approved'::text, 'candidate'::text],
--   filter_tiers       text[]  DEFAULT NULL::text[],
--   filter_visibility  text[]  DEFAULT NULL::text[])
-- returns table(id uuid, claim_text text, claim_type text, quote text, locator jsonb, provenance_tier text,
--               confidence numeric, status text, metadata jsonb, document_id uuid, event_id uuid,
--               asserted_at timestamp with time zone, dense_rank integer, keyword_rank integer,
--               rrf_score double precision,
--               review_flag text, last_check_outcome text, is_overdue boolean, visibility text)
-- language sql
-- stable
-- set search_path to 'public'
-- as $function$
--   with base as (
--     select c.*
--     from public.claim_current c
--     where c.status = any(filter_statuses)
--       and not c.is_retired
--       and (filter_visibility is null or c.visibility = any(filter_visibility))
--       and (filter_tiers is null or c.provenance_tier = any(filter_tiers))
--       and (filter_entity_ids is null
--            or exists (select 1 from public.claim_entity ce
--                       where ce.claim_id = c.id and ce.entity_id = any(filter_entity_ids))
--            or exists (select 1 from public.event_entity ee
--                       where ee.event_id = c.event_id and ee.entity_id = any(filter_entity_ids)))
--   ),
--   dense as (
--     select id, row_number() over (order by embedding <=> query_embedding) as r
--     from base where embedding is not null
--     order by embedding <=> query_embedding limit candidate_n
--   ),
--   kw as (
--     select id, row_number() over (order by ts_rank_cd(tsv, websearch_to_tsquery('english', query_text)) desc) as r
--     from base where tsv @@ websearch_to_tsquery('english', query_text)
--     order by ts_rank_cd(tsv, websearch_to_tsquery('english', query_text)) desc limit candidate_n
--   ),
--   fused as (
--     select coalesce(d.id, k.id) as id, d.r as dr, k.r as kr,
--            coalesce(1.0 / (rrf_k + d.r), 0) + coalesce(1.0 / (rrf_k + k.r), 0) as score
--     from dense d full outer join kw k on d.id = k.id
--   )
--   select b.id, b.claim_text, b.claim_type, b.quote, b.locator, b.provenance_tier, b.confidence,
--          b.status, b.metadata, b.document_id, b.event_id, b.asserted_at,
--          f.dr::integer, f.kr::integer, f.score::float,
--          b.review_flag, b.last_check_outcome, b.is_overdue, b.visibility
--   from fused f join base b on b.id = f.id
--   order by f.score desc, b.asserted_at desc nulls last
--   limit match_count;
-- $function$;
-- revoke all on function public.match_claims_hybrid(vector, text, integer, integer, integer, uuid[], text[], text[], text[]) from public, anon, authenticated;
-- grant execute on function public.match_claims_hybrid(vector, text, integer, integer, integer, uuid[], text[], text[], text[]) to service_role;
-- commit;
-- ROLLBACK-END
