-- =============================================================================
-- 0037 · hygiene batch: PII CHECKs on identifier columns · lane_run.dry_run · lane maturity · topic backlog alarm ·
--        set_updated_at search_path · drop doc_claims
-- Linear: YED-436, YED-465, YED-651 (item 3), YED-342, YED-266. One paste for all five.
--
-- NOT APPLIED. Alex applies it from the dashboard after a twin rehearsal (CLAUDE.md invariant 2):
--   python3 supabase/scripts/rehearse_0037.py --execute      (twin only; ends as found)
-- BEFORE THE PASTE: merge the PII watcher PR (YED-434) and this PR. Both stop code reading doc_claims.
-- Paste OUTSIDE 07:00-09:00 UTC (the nightly compute), role postgres, "Run without RLS". Then run
-- supabase/staging/0037_verify.sql: every row must read t.
--
-- WHAT (one transaction; a second paste changes nothing)
--   1. YED-436 · public.no_contact_pii_v2 CHECKs on the eight text columns 0023 left without one. They hold model, run
--      and batch identifiers, so no value is expected to change; the CHECK is the missing database layer (ADR-15 d11).
--      v2 (0025), not v1: it is the current canonical form and accepts NULL.
--   2. YED-465 · lane_run.dry_run boolean not null default false. True = the run built rows and wrote none on purpose.
--      The 8 research_frontier rows so far were all such runs (EVENT_WRITES_LIVE unset, items_written 0): set to true.
--      hiring_pulse keeps false: it writes for real, and its kill switch relies on the zero-write alarm.
--   3. YED-651 item 3 · lane_registry.maturity, one of six states. Each state includes the ones before it:
--        designed      a row in the registry; nothing runs
--        built         code exists and its tests pass; nothing runs it on a schedule
--        deployed      runs on a schedule; writes nothing for real, or writes without logging a lane_run row
--        activated     writes real rows and logs each run in lane_run
--        verified      activated, and a sample of its rows was checked against the source
--        demonstrated  verified, and a brief, post or decision used its rows
--      New lanes start at designed. Nothing is set to verified or demonstrated here: no check is on record.
--      lane_registry.active is untouched. email_channel stays inactive until it logs its runs (YED-651 item 2).
--   4. YED-342 · topic_intelligence_health: canonicalization_backlog stops counting merged-away topics (the 0016 idiom).
--      2 Jan 2027 on prod: 49 unassigned, 13 of them merged away, 36 live. The alarm stays tripped after this fix, now
--      for a true reason; it clears when the live topics are assigned or dismissed.
--   5. YED-266 · set_updated_at gets search_path = '' (advisor WARN); its body calls only now(). doc_claims is dropped
--      (ADR-10 S1b; 0 rows; no view, function or foreign key uses it). PART 1 refuses if it holds a row.
--   NOT HERE: YED-393 (a 'superseded' claim status) conflicts with ADR-15 d7; see the issue.
--
-- AFTER THE PASTE: add "dry_run" to spine_client.ALLOW["lane_run"] (guard file, Alex's call) and drop "doc_claims" from
--   ALLOW. Until then research_frontier stores false; the health check still treats that lane as dry, so nothing goes red.
--
-- LOCKS: short ACCESS EXCLUSIVE locks. Dropping doc_claims also locks public.event for a moment (its foreign key). The widest scan is claim.judge_model (about 12,200 rows, 6,900 with a value).
-- PREREQUISITES: 0013, 0016, 0022, 0023, 0025, 0036. PART 1 raises unless each holds.
-- =============================================================================

begin;

set local lock_timeout = '5s';

-- PART 1 · preflight
do $pre$
declare
  missing text;
  n bigint;
begin
  if to_regprocedure('public.no_contact_pii_v2(text)') is null then
    raise exception '0037: public.no_contact_pii_v2(text) is missing (needs 0025).';
  end if;
  if not exists (select 1 from information_schema.columns where table_schema = 'public'
                   and table_name = 'claim_usage' and column_name = 'stage') then
    raise exception '0037: claim_usage.stage is missing (needs 0036).';
  end if;
  if to_regclass('topic_intelligence.topic_intelligence_health') is null then
    raise exception '0037: topic_intelligence_health is missing (needs 0013).';
  end if;
  select string_agg(l, ', ') into missing
    from unnest(array['hiring_pulse', 'company_signals', 'research_frontier', 'email_channel', 'theme_sweep', 'reconcile', 'feeds', 'notion_prior', 'claim_review', 'corpus_mine', 'segment_enrichment']) l
   where not exists (select 1 from public.lane_registry r where r.lane = l);
  if missing is not null then
    raise exception '0037: lane_registry rows are missing: %', missing;
  end if;
  if to_regclass('public.doc_claims') is not null then
    execute 'select count(*) from public.doc_claims' into n;
    if n > 0 then
      raise exception '0037: doc_claims holds % row(s); expected 0. Nothing was changed.', n;
    end if;
  end if;
end
$pre$;

-- PART 2 · YED-436: one CHECK per identifier column
do $chk$
declare
  p text[];
begin
  foreach p slice 1 in array array[
    ['claim', 'judge_model'],
    ['claim_verification', 'run_id'],
    ['claim_verification', 'checker_model'],
    ['claim_label', 'sample_run'],
    ['claim_label', 'stratum'],
    ['claim_label', 'labeler'],
    ['judge_audit', 'batch'],
    ['judge_audit', 'judge_model']]
  loop
    if not exists (select 1 from pg_constraint where conrelid = format('public.%I', p[1])::regclass
                     and conname = p[1] || '_' || p[2] || '_no_pii') then
      execute format('alter table public.%I add constraint %I check (public.no_contact_pii_v2(%I))',
                     p[1], p[1] || '_' || p[2] || '_no_pii', p[2]);
    end if;
  end loop;
end
$chk$;

-- PART 3 · YED-465: lane_run.dry_run. The backfill runs only when the column is new, so a second paste never
-- rewrites a run recorded after this migration.
do $dry$
begin
  if not exists (select 1 from information_schema.columns where table_schema = 'public'
                   and table_name = 'lane_run' and column_name = 'dry_run') then
    alter table public.lane_run add column dry_run boolean not null default false;
    update public.lane_run set dry_run = true where lane = 'research_frontier' and items_written = 0;
  end if;
end
$dry$;
comment on column public.lane_run.dry_run is
  '0037 (YED-465): true when the run built rows and wrote none on purpose. healthcheck_2b.py judges such a run on items_seen.';

-- PART 4 · YED-651 item 3: lane_registry.maturity. Values are seeded only when the column is new.
do $mat$
begin
  if not exists (select 1 from information_schema.columns where table_schema = 'public'
                   and table_name = 'lane_registry' and column_name = 'maturity') then
    alter table public.lane_registry add column maturity text not null default 'designed'
      constraint lane_registry_maturity_check
      check (maturity in ('designed', 'built', 'deployed', 'activated', 'verified', 'demonstrated'));
    update public.lane_registry r set maturity = v.maturity
      from (values
       ('hiring_pulse', 'activated'),
       ('company_signals', 'activated'),
       ('research_frontier', 'deployed'),
       ('email_channel', 'deployed'),
       ('theme_sweep', 'deployed'),
       ('reconcile', 'deployed'),
       ('feeds', 'built'),
       ('notion_prior', 'designed'),
       ('claim_review', 'designed'),
       ('corpus_mine', 'designed'),
       ('segment_enrichment', 'designed')) as v(lane, maturity)
     where r.lane = v.lane;
  end if;
end
$mat$;
comment on column public.lane_registry.maturity is
  '0037 (YED-651): designed · built · deployed (runs, but writes nothing real or logs no lane_run) · activated (writes real rows and logs runs) · verified (sample checked) · demonstrated (a brief, post or decision used it).';

-- PART 5 · YED-342: 0013's view with one change, the tombstone filter in canon (and its description)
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
  select (select count(*) from public.topic
           where cluster_id is null and not coalesce(metadata ? 'merged_into', false)) as v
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
     'unassigned topics, merged-away ones excluded (DEGRADED: spine conflict_log human_pending facet has no MI-graph counterpart and is omitted)'),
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

-- PART 6 · YED-266
alter function public.set_updated_at() set search_path = '';
drop table if exists public.doc_claims;

-- PART 7 · postflight: raise (rolling everything back) unless the end state is exact
do $post$
declare
  want bigint;
  got numeric;
begin
  if (select count(*) from pg_constraint where conname in ('claim_judge_model_no_pii', 'claim_verification_run_id_no_pii', 'claim_verification_checker_model_no_pii', 'claim_label_sample_run_no_pii', 'claim_label_stratum_no_pii', 'claim_label_labeler_no_pii', 'judge_audit_batch_no_pii', 'judge_audit_judge_model_no_pii') and convalidated) <> 8 then
    raise exception '0037 postflight: a PII CHECK is missing';
  end if;
  if public.no_contact_pii_v2('run jane.doe@example.com') or not public.no_contact_pii_v2('claude-opus-5-6') then
    raise exception '0037 postflight: no_contact_pii_v2 does not behave as the CHECKs need';
  end if;
  select count(*) into want from public.topic where cluster_id is null and not coalesce(metadata ? 'merged_into', false);
  select metric into got from topic_intelligence.topic_intelligence_health where tripwire = 'canonicalization_backlog';
  if got is distinct from want then
    raise exception '0037 postflight: canonicalization_backlog reads %, expected %', got, want;
  end if;
  if (select active from public.lane_registry where lane = 'email_channel') then
    raise notice '0037: email_channel is active; another migration activated it. Not changed here.';
  end if;
  if to_regclass('public.doc_claims') is not null then
    raise exception '0037 postflight: doc_claims still exists';
  end if;
end
$post$;

commit;
