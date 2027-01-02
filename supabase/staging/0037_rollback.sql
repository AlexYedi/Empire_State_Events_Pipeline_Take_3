-- 0037_rollback.sql: undoes 0037. doc_claims comes back empty (it was empty), with its indexes, RLS, comment and grants.
-- FIRST: if spine_client.ALLOW["lane_run"] already lists dry_run, revert that line. Otherwise the next research_frontier
-- run sends a column that is gone, and its lane_run row is refused.
-- Loses: dry_run and maturity values written since the paste. Revert the code PRs as well if the watcher should read doc_claims.
begin;
set local lock_timeout = '5s';
alter table public.claim drop constraint if exists claim_judge_model_no_pii;
alter table public.claim_verification drop constraint if exists claim_verification_run_id_no_pii;
alter table public.claim_verification drop constraint if exists claim_verification_checker_model_no_pii;
alter table public.claim_label drop constraint if exists claim_label_sample_run_no_pii;
alter table public.claim_label drop constraint if exists claim_label_stratum_no_pii;
alter table public.claim_label drop constraint if exists claim_label_labeler_no_pii;
alter table public.judge_audit drop constraint if exists judge_audit_batch_no_pii;
alter table public.judge_audit drop constraint if exists judge_audit_judge_model_no_pii;
alter table public.lane_run drop column if exists dry_run;
alter table public.lane_registry drop column if exists maturity;
create or replace view topic_intelligence.topic_intelligence_health
  with (security_invoker = on) as
with
latest as (select max(as_of_date) as d from topic_intelligence.topic_trend),
tagged_events as (
  select count(distinct e.id) as n
  from public.event_entity ee
  join public.event e on e.id = ee.event_id
  join public.topic t on t.id = ee.entity_id
  where ee.entity_type='topic' and ee.role='tagged_topic'
    and e.kind='attended' and t.cluster_id is not null
),
occupancy as (
  select max(tt.event_count)::numeric / greatest((select n from tagged_events),1) as v
  from topic_intelligence.topic_trend tt, latest
  where tt.window_type='all_time' and tt.subject_level='cluster' and tt.as_of_date=latest.d
),
insuff as (
  select avg((tt.trend_label='insufficient_data')::int)::numeric as v
  from topic_intelligence.topic_trend tt, latest
  where tt.window_type='month' and tt.subject_level='cluster' and tt.as_of_date=latest.d
),
membership as (
  select avg((cluster_assignment_confidence < 0.80)::int)::numeric as v
  from public.topic where cluster_id is not null
),
canon as (
  select (select count(*) from public.topic where cluster_id is null) as v
),
freshness as (
  select (current_date - max(as_of_date)) as v from topic_intelligence.topic_trend
),
bridge as (
  select coalesce(max(bridge_person_count::numeric / cooccurrence_event_count),0) as v
  from topic_intelligence.topic_pair_metric tpm, latest
  where tpm.window_type='all_time' and tpm.as_of_date=latest.d and tpm.cooccurrence_event_count > 0
)
select * from (
  values
  ('granularity_occupancy',  'D2', (select round(v,3) from occupancy),  0.200,
     'largest theme share of attended, theme-tagged events'),
  ('granularity_insufficient','D2',(select round(v,3) from insuff),      0.400,
     'month-window themes at insufficient_data'),
  ('membership_confidence',   'D1', (select round(v,3) from membership), 0.150,
     'topics assigned below 0.80 confidence'),
  ('canonicalization_backlog','MT-7',(select v::numeric from canon),      5.000,
     'unassigned topics (DEGRADED: spine conflict_log human_pending facet has no MI-graph counterpart and is omitted)'),
  ('runtime_snapshot_gap',    'D4', (select v::numeric from freshness),  1.000,
     'days since latest trend snapshot (REVIEW FIX: freshness — the spine''s all-history max gap tripped forever after the 2026-08->10 outage)'),
  ('bridge_inflation',        'B',  (select round(v,2) from bridge),     10.000,
     'worst bridge:co-occurrence ratio')
) as h(tripwire, decision, metric, threshold, description)
cross join lateral (
  select case
    when h.metric is null then 'no_data'
    when h.metric >  h.threshold then 'trip'
    when h.metric >= h.threshold * 0.75 then 'watch'
    else 'ok'
  end as status
) s;
alter function public.set_updated_at() reset search_path;
create table if not exists public.doc_claims (
  id uuid primary key default gen_random_uuid(),
  document_sha256 text not null,
  claim_key text not null,
  claim_text text not null,
  claim_type text,
  locator jsonb,
  quote text,
  proposed_entities jsonb default '[]',
  confidence numeric,
  extractor text not null default 'gemini',
  extractor_model text,
  lane text,
  status text not null default 'candidate' check (status in ('candidate', 'approved', 'rejected')),
  promoted_event_id uuid references public.event(id) on delete set null,
  created_at timestamptz not null default now(),
  reviewed_at timestamptz,
  unique (document_sha256, claim_key)
);
create index if not exists doc_claims_status_idx on public.doc_claims (status);
create index if not exists doc_claims_sha_idx on public.doc_claims (document_sha256);
alter table public.doc_claims enable row level security;
comment on table public.doc_claims is 'DEPRECATED by ADR-10 (2026-09-18): superseded by public.claim. Kept (0 rows) until S1b drops it.';
revoke all on public.doc_claims from public, anon, authenticated;
grant all on public.doc_claims to service_role;
commit;
