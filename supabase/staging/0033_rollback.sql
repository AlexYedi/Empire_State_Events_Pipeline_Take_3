-- 0033_rollback.sql: the ROLLBACK-BEGIN..ROLLBACK-END block of supabase/migrations/0033_hybrid_reaches_indexes.sql,
-- uncommented (rehearse_0033.py asserts the two are identical). Restores the 0024 match_claims_hybrid body byte for
-- byte (md5(prosrc) f119bbaa9c27b8888ed5cd441258a392) and proconfig {search_path=public}. Paste in the prod dashboard,
-- then run 0033_verify.sql step 0: fn/shape must read 0024 again.
begin;
set local lock_timeout = '5s';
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
as $function$
  with base as (
    select c.*
    from public.claim_current c
    where c.status = any(filter_statuses)
      and not c.is_retired
      and (filter_visibility is null or c.visibility = any(filter_visibility))
      and (filter_tiers is null or c.provenance_tier = any(filter_tiers))
      and (filter_entity_ids is null
           or exists (select 1 from public.claim_entity ce
                      where ce.claim_id = c.id and ce.entity_id = any(filter_entity_ids))
           or exists (select 1 from public.event_entity ee
                      where ee.event_id = c.event_id and ee.entity_id = any(filter_entity_ids)))
  ),
  dense as (
    select id, row_number() over (order by embedding <=> query_embedding) as r
    from base where embedding is not null
    order by embedding <=> query_embedding limit candidate_n
  ),
  kw as (
    select id, row_number() over (order by ts_rank_cd(tsv, websearch_to_tsquery('english', query_text)) desc) as r
    from base where tsv @@ websearch_to_tsquery('english', query_text)
    order by ts_rank_cd(tsv, websearch_to_tsquery('english', query_text)) desc limit candidate_n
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
  from fused f join base b on b.id = f.id
  order by f.score desc, b.asserted_at desc nulls last
  limit match_count;
$function$;
revoke all on function public.match_claims_hybrid(vector, text, integer, integer, integer, uuid[], text[], text[], text[]) from public, anon, authenticated;
grant execute on function public.match_claims_hybrid(vector, text, integer, integer, integer, uuid[], text[], text[], text[]) to service_role;
commit;
