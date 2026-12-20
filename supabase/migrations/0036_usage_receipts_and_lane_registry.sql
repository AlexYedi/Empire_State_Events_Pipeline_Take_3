-- =============================================================================
-- 0036 · usage receipts on claim_usage (stage, destination, role) + lane_registry corrections
-- Linear: YED-628 (decision 2, approved by Alex 2026-12-20). Spec: docs/proposals/2026-12-20-four-layer-council.md §5
-- (migration table, row 0036) and docs/proposals/2026-12-20-ws2-state-check.md ("Consumption receipts: the design").
-- 0034 and 0035 are RESERVED for the Postgres fixes plan (PR #519); this file is deliberately 0036.
--
-- NOT APPLIED. DDL is applied by Alex from the dashboard after a twin rehearsal (CLAUDE.md invariant 2):
--   python3 supabase/scripts/rehearse_0036.py --execute      (twin only; ends rolled back)
-- Paste on prod OUTSIDE the 07:00-09:00 UTC nightly window, then run the VERIFY block below in a read-only session.
--
-- WHY: the spine records what it PROPOSED (2,611 event-pack and 143 brief usages) but almost nothing about what was
-- CREATED (7) or PRESENTED (2), and nothing about where. Without that back half no claim, lane or source can ever be
-- scored by value. The council (§5) also found the lane registry out of step with what runs: research_frontier ran 4
-- times in 30 days while registered inactive, and email_channel wrote 352 claims while not registered at all.
--
-- WHAT (one transaction; idempotent: a second paste changes nothing):
--   1. public.claim_usage gets three columns:
--        stage        text NOT NULL DEFAULT 'proposed', CHECK in (proposed, created, presented, used_in_conversation)
--                     There is NO acted_on stage (council §5: twelve claims, three recommendations and one decision
--                     are different counts; actions are counted where they live, not per claim).
--                     BACKFILL by consumer, because the existing consumers already say which stage a row is:
--                       content   -> created    (substrate.py log-cited: the claim was cited in a Notion draft)
--                       published -> presented  (log-cited --consumer published: the draft shipped)
--                       anything else (event, brief, job, ideation, dev) -> proposed (a pack or brief offered it)
--                     Writers that do not send stage (retrieve.py, log-cited today) get 'proposed' by default.
--        destination  text NULL, `<system>:<id>` (notion:<page>, linkedin:<url>, linear:YED-n,
--                     conversation:<event-or-date>, hubspot:task:<id>). Two CHECKs: the shape, and
--                     public.no_contact_pii_v2(destination) (0025's canonical-form PII backstop, present on prod),
--                     so a destination can never carry an email address or a phone number (ADR-9). IDs and public
--                     URLs only.
--        role         text NULL, CHECK in (supports, counter, context): the premise role a claim played.
--      No index: no reader filters on these columns yet (the Monday brief counts all rows).
--      The use_count trigger (0022) fires on UPDATE OF claim_id, used_at only, so the backfill does not fire it.
--      ADR-10 decision 5 holds: nothing ranks on usage; these columns are receipts, read by the Monday brief only.
--   2. public.lane_registry corrections (ADR-13: the registry is DDL-managed; producers cannot write it):
--        research_frontier  active = true, and schedule rewritten to what runs (.github/workflows/hf-frontier.yml,
--                           Mondays 05:00 UTC). It has lane_run rows, so the nightly healthcheck stays green.
--        email_channel      REGISTERED, active = false. ADR-18 / ops/mini-runner/email-channel.sh. Inactive on purpose:
--                           email_channel.py writes no lane_run rows yet, and healthcheck_2b.py FAILs an ACTIVE lane
--                           with no lane_run rows ("registered but never ran") on every nightly run. 0016's contract:
--                           the lane's producer PR flips active = true once it writes its first lane_run row
--                           (0018's shape). Follow-up: email_channel.py writes lane_run, then a migration activates it.
--        claim_review, corpus_mine, segment_enrichment: KEPT as designed and inactive (Alex, 2026-12-20). Untouched.
--      MATURITY: lane_registry has no column that can mark a lane's maturity (designed / built / live). None is
--      added here; follow-up issue if the brief needs it.
--
-- LOCKS: ADD COLUMN without a volatile default is catalog-only; ADD CONSTRAINT .. CHECK scans claim_usage (about 2,800
--   rows) under ACCESS EXCLUSIVE for milliseconds. lock_timeout = 5s: a busy table fails the paste, nothing is held.
--
-- ROLLBACK (exact statements; rehearse_0036.py runs this block verbatim and proves the twin returns to its
--   pre-apply snapshot). Dropping the columns loses the stage / destination / role values written since apply.
--
-- PREREQUISITES: 0009 (claim_usage), 0016 + 0022 (lane_registry rows), 0025 (no_contact_pii_v2). PART 1 raises
--   unless each holds.
-- =============================================================================

begin;

set local lock_timeout = '5s';

-- PART 1 · preflight
do $pre$
declare
  cols text[];
begin
  if to_regclass('public.claim_usage') is null or to_regclass('public.lane_registry') is null
     or to_regclass('public.documents') is null then
    raise exception '0036: claim_usage, lane_registry or documents is missing (needs 0009 and 0016).';
  end if;
  if to_regprocedure('public.no_contact_pii_v2(text)') is null then
    raise exception '0036: public.no_contact_pii_v2(text) is missing (needs 0025).';
  end if;
  select array_agg(column_name::text order by column_name) into cols
    from information_schema.columns
   where table_schema = 'public' and table_name = 'claim_usage'
     and column_name in ('id', 'claim_id', 'document_id', 'consumer', 'used_at');
  if cols is distinct from array['claim_id', 'consumer', 'document_id', 'id', 'used_at'] then
    raise exception '0036: claim_usage does not have the 0009 columns (got %).', cols;
  end if;
  if (select count(*) from public.lane_registry
       where lane in ('research_frontier', 'claim_review', 'corpus_mine', 'segment_enrichment')) <> 4 then
    raise exception '0036: an expected lane_registry row is missing (research_frontier / claim_review / corpus_mine / segment_enrichment).';
  end if;
  if exists (select 1 from public.lane_registry where lane = 'email_channel'
               and not (owner = 'alex' and active = false)) then
    raise exception '0036: an email_channel lane_registry row already exists with another shape; inspect by hand.';
  end if;
end
$pre$;

-- PART 2a · claim_usage.stage (add nullable, backfill by consumer, then default + not null)
alter table public.claim_usage add column if not exists stage text;
update public.claim_usage
   set stage = case consumer when 'content' then 'created' when 'published' then 'presented' else 'proposed' end
 where stage is null;
alter table public.claim_usage alter column stage set default 'proposed';
alter table public.claim_usage alter column stage set not null;

-- PART 2b · claim_usage.destination and claim_usage.role
alter table public.claim_usage add column if not exists destination text;
alter table public.claim_usage add column if not exists role text;

-- PART 2c · CHECKs, catalog-guarded so a second paste adds nothing
do $chk$
begin
  if not exists (select 1 from pg_constraint where conrelid = 'public.claim_usage'::regclass
                   and conname = 'claim_usage_stage_check') then
    alter table public.claim_usage add constraint claim_usage_stage_check
      check (stage in ('proposed', 'created', 'presented', 'used_in_conversation'));
  end if;
  if not exists (select 1 from pg_constraint where conrelid = 'public.claim_usage'::regclass
                   and conname = 'claim_usage_role_check') then
    alter table public.claim_usage add constraint claim_usage_role_check
      check (role in ('supports', 'counter', 'context'));
  end if;
  if not exists (select 1 from pg_constraint where conrelid = 'public.claim_usage'::regclass
                   and conname = 'claim_usage_destination_shape') then
    alter table public.claim_usage add constraint claim_usage_destination_shape
      check (char_length(destination) <= 500 and destination ~ '^[a-z][a-z_]{1,30}:\S');
  end if;
  if not exists (select 1 from pg_constraint where conrelid = 'public.claim_usage'::regclass
                   and conname = 'claim_usage_destination_no_pii') then
    alter table public.claim_usage add constraint claim_usage_destination_no_pii
      check (public.no_contact_pii_v2(destination));
  end if;
end
$chk$;

comment on column public.claim_usage.stage is
  '0036 (YED-628): proposed (a pack or brief offered it) · created (a draft cited it) · presented (the draft shipped) · '
  'used_in_conversation. No acted_on: actions are counted where they live. Receipts only; nothing ranks on it (ADR-10 d5).';
comment on column public.claim_usage.destination is
  '0036 (YED-628): <system>:<id> where the use landed (notion:<page>, linkedin:<url>, linear:YED-n, '
  'conversation:<event-or-date>). IDs and public URLs only; CHECK no_contact_pii_v2 (ADR-9).';
comment on column public.claim_usage.role is
  '0036 (YED-628): the premise role the claim played: supports · counter · context.';

-- PART 3 · lane_registry corrections (the UPDATE runs inside the DO so GET DIAGNOSTICS sees it: 0018's lesson)
do $lane$
declare
  changed integer;
begin
  update public.lane_registry
     set active   = true,
         schedule = 'weekly GitHub Action (Monday 05:00 UTC, hf-frontier.yml): Hugging Face trending models + last week''s papers'
   where lane = 'research_frontier';
  get diagnostics changed = row_count;
  if changed <> 1 then
    raise exception '0036: expected exactly 1 research_frontier row to change, got %', changed;
  end if;

  insert into public.lane_registry
    (lane, schedule, owner, consumer, kill_rule, active, freshness_flag_days, freshness_fail_days)
  values
    ('email_channel',
     'Mac mini launchd every 30 min 06:30-19:30 ET (run-job.sh email -> ops/mini-runner/email-channel.sh); digests 06:30, 12:00, 17:00',
     'alex',
     'private email_signal claims for event packs; Slack digest cards; HubSpot hiring tasks (ADR-18, ADR-19)',
     'revisit, never kill (ADR-18 d10): 0 citations of email claims in 1 week; 0 hiring card items tagged act in 4 weeks; card engaged < 5 of 14 days -> one diagnostic card',
     false, 2, 4)
  on conflict (lane) do nothing;
end
$lane$;

-- PART 4 · postflight: raise (rolling everything back) unless the end state is exact
do $post$
begin
  if exists (select 1 from public.claim_usage where stage is null) then
    raise exception '0036 postflight: claim_usage rows without a stage';
  end if;
  if (select count(*) from pg_constraint where conrelid = 'public.claim_usage'::regclass
       and conname in ('claim_usage_stage_check', 'claim_usage_role_check', 'claim_usage_destination_shape',
                       'claim_usage_destination_no_pii')) <> 4 then
    raise exception '0036 postflight: a claim_usage CHECK is missing';
  end if;
  if public.no_contact_pii_v2('conversation:jane.doe@example.com') or not public.no_contact_pii_v2('notion:432d3699c2db81d38827da3632f03288') then
    raise exception '0036 postflight: no_contact_pii_v2 does not behave as the destination CHECK needs';
  end if;
  if not (select active from public.lane_registry where lane = 'research_frontier') then
    raise exception '0036 postflight: research_frontier is not active';
  end if;
  if (select count(*) from public.lane_registry where lane = 'email_channel' and not active) <> 1 then
    raise exception '0036 postflight: email_channel is not registered inactive';
  end if;
  if exists (select 1 from public.lane_registry
              where lane in ('claim_review', 'corpus_mine', 'segment_enrichment') and active) then
    raise exception '0036 postflight: an unbuilt lane is active';
  end if;
end
$post$;

commit;

-- =============================================================================
-- VERIFY (read-only). Run in a READ-ONLY session; each statement returns one row: <check name> | <t/f>.
-- Every row must be t. cu_backfill_by_consumer is exact only right after apply (later writers may move a row on).
-- =============================================================================
-- VERIFY:BEGIN
-- select 'cu_stage_column', coalesce((select is_nullable = 'NO' and data_type = 'text' and column_default = '''proposed''::text' from information_schema.columns where table_schema = 'public' and table_name = 'claim_usage' and column_name = 'stage'), false);
-- select 'cu_destination_role_columns', (select count(*) = 2 from information_schema.columns where table_schema = 'public' and table_name = 'claim_usage' and column_name in ('destination', 'role') and is_nullable = 'YES' and data_type = 'text');
-- select 'cu_stage_check', coalesce((select pg_get_constraintdef(oid) = 'CHECK ((stage = ANY (ARRAY[''proposed''::text, ''created''::text, ''presented''::text, ''used_in_conversation''::text])))' from pg_constraint where conrelid = 'public.claim_usage'::regclass and conname = 'claim_usage_stage_check'), false);
-- select 'cu_role_check', coalesce((select pg_get_constraintdef(oid) = 'CHECK ((role = ANY (ARRAY[''supports''::text, ''counter''::text, ''context''::text])))' from pg_constraint where conrelid = 'public.claim_usage'::regclass and conname = 'claim_usage_role_check'), false);
-- select 'cu_destination_shape', coalesce((select pg_get_constraintdef(oid) like 'CHECK (((char_length(destination) <= 500) AND (destination ~ %' from pg_constraint where conrelid = 'public.claim_usage'::regclass and conname = 'claim_usage_destination_shape'), false);
-- select 'cu_destination_no_pii', coalesce((select pg_get_constraintdef(oid) = 'CHECK (no_contact_pii_v2(destination))' from pg_constraint where conrelid = 'public.claim_usage'::regclass and conname = 'claim_usage_destination_no_pii' and convalidated), false);
-- select 'cu_no_acted_on', not exists (select 1 from pg_constraint where conrelid = 'public.claim_usage'::regclass and pg_get_constraintdef(oid) like '%acted_on%');
-- select 'cu_every_row_staged', not exists (select 1 from public.claim_usage where stage is null);
-- select 'cu_backfill_by_consumer', not exists (select 1 from public.claim_usage where stage <> case consumer when 'content' then 'created' when 'published' then 'presented' else 'proposed' end);
-- select 'cu_unique_pair_kept', exists (select 1 from pg_constraint where conrelid = 'public.claim_usage'::regclass and conname = 'claim_usage_claim_id_document_id_key' and contype = 'u');
-- select 'cu_use_count_trigger_unchanged', exists (select 1 from pg_trigger t where t.tgrelid = 'public.claim_usage'::regclass and t.tgname = 'claim_usage_sync_use_count' and t.tgenabled = 'O' and (select array_agg(a.attname::text order by a.attname) from pg_attribute a where a.attrelid = t.tgrelid and a.attnum = any(t.tgattr::int2[])) = array['claim_id', 'used_at']);
-- select 'cu_rls_still_on', (select relrowsecurity from pg_class where oid = 'public.claim_usage'::regclass);
-- select 'research_frontier_active', coalesce((select active and schedule like 'weekly GitHub Action (Monday 05:00 UTC, hf-frontier.yml)%' and owner = 'alex' and freshness_flag_days = 7 and freshness_fail_days = 14 from public.lane_registry where lane = 'research_frontier'), false);
-- select 'email_channel_registered', coalesce((select not active and owner = 'alex' and freshness_flag_days = 2 and freshness_fail_days = 4 and schedule like 'Mac mini launchd every 30 min%' and kill_rule like 'revisit, never kill (ADR-18 d10)%' from public.lane_registry where lane = 'email_channel'), false);
-- select 'unbuilt_lanes_kept_inactive', (select count(*) = 3 and bool_and(not active) from public.lane_registry where lane in ('claim_review', 'corpus_mine', 'segment_enrichment'));
-- select 'registry_original_six_present', (select count(*) = 6 from public.lane_registry where lane in ('corpus_mine', 'hiring_pulse', 'company_signals', 'research_frontier', 'feeds', 'segment_enrichment'));
-- select 'registry_rls_still_on', (select relrowsecurity from pg_class where oid = 'public.lane_registry'::regclass);
-- select 'registry_no_api_grants', not exists (select 1 from unnest(array['anon', 'authenticated']) r where has_table_privilege(r, 'public.lane_registry', 'select') or has_table_privilege(r, 'public.lane_registry', 'insert') or has_table_privilege(r, 'public.lane_registry', 'update') or has_table_privilege(r, 'public.lane_registry', 'delete'));
-- VERIFY:END

-- =============================================================================
-- ROLLBACK (uncomment to run). Removes the three columns and their CHECKs, unregisters email_channel and restores
-- research_frontier's 0016 seed (inactive, its seed schedule). Nothing else.
--
-- ROLLBACK:BEGIN
-- begin;
-- set local lock_timeout = '5s';
-- alter table public.claim_usage drop constraint if exists claim_usage_destination_no_pii;
-- alter table public.claim_usage drop constraint if exists claim_usage_destination_shape;
-- alter table public.claim_usage drop constraint if exists claim_usage_role_check;
-- alter table public.claim_usage drop constraint if exists claim_usage_stage_check;
-- alter table public.claim_usage drop column if exists role;
-- alter table public.claim_usage drop column if exists destination;
-- alter table public.claim_usage drop column if exists stage;
-- delete from public.lane_registry where lane = 'email_channel';
-- update public.lane_registry set active = false, schedule = 'weekly, Monday session (Hugging Face trending)' where lane = 'research_frontier';
-- commit;
-- ROLLBACK:END
-- =============================================================================
