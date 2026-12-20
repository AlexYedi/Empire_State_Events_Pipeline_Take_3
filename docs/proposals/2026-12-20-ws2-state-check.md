# WS2 state check: what the intelligence base actually measures today (YED-630)

**Read on 2026-12-20, read-only.** Sources: prod Supabase (`oicikjyzmxqfomrrqkvf`) via read-only SELECT; Notion Content Drafts via SQL query; local run-state on the laptop (`.claude/.state/post-event/`). Nothing was written anywhere. Parent: YED-628 (council synthesis `2026-12-19-intelligence-layer-council.md`).

**Baseline for every number below: none.** WS2 exists because none of these were measured before; this file *is* the baseline. Each later workstream reports its change as a delta from these numbers.

## The five numbers

| # | Measure | Value | Read |
|---|---|---|---|
| 1 | Close-check pass/fail by event | **2 PASS, 1 FAIL, 3 never ran** (6 post-event runs with run-state; 9 run folders) | close-check is only recorded on the machine that ran the event, and only since YED-372 (Nov). The one FAIL is `themes-prop` (the draft's Themes property not set). Graph-side proxy: **67 of 90 attended events (74%) have ≥1 claim**; last 30 days **3 of 3**. |
| 2 | Notion outcome fill rate (published LinkedIn posts) | **30 of 74 scored (41%)** hit/partial/miss; 33 more `pending` (45%); 11 blank (15%) | Scoring **stopped after August**: May–Aug 26 of 35 scored (74%); Sep 4 of 16; **Oct–Dec 0 of 23**. Hits: 9 of 30 scored. |
| 3 | Published-post count | **74 LinkedIn posts** (39 pre-event, 33 post-event, 2 synthesis) + 2 DMs marked published; **69 of 74** carry a Published URL | Spine sees almost none of it: `claim_usage` consumer=`published` = **2 rows**; `artifact_outcome` = **0 rows**. 304 connection notes sit in `needs_review`, so whether a note was sent is not recorded anywhere. |
| 4 | Live lane schedules | **1 of 10 registered lanes active** (`hiring_pulse`: 9 runs in 30 days, last 2026-12-13; 118 market events from `ats_pulse` in 30 days) | Registry drift, both ways: `research_frontier` is `active=false` but ran **4 times** in 30 days (last 12-14); `email_channel` wrote **352 claims** in 30 days and is **not a registered lane at all**. `company_signals` is registered, inactive, never run. Event sources last seen: `inbox_miner` 09-10, `trend_radar` 09-08, `role-radar` 09-28 (all stopped). |
| 5 | Watchlist fill | **No watchlist field exists.** `company.target_tier` (named in the council brief) is not a column. The de facto watchlist is the ats_pull board registry: **30 companies** carry hiring pulses. `relevance_score` is filled on 501 of 503 companies but is not a pursuit list. | The council's WS7/WS9 assumed a field that isn't there. Decision 5 (25–40 private watchlist) needs a home first: see "What this changes" below. |

Claim flow for context (last 30 days): research 1,217 · email_channel 352 · attended (lane A) 309. Usage (30 days): event packs 1,095 · briefs 143 · content 7 · published 2.

### Side findings

- **19 `email_signal` claims are `approved`** (all `visibility=private`; 360 are candidates). Substrate's approve path refuses `email_signal`, so these predate that rule. No public reader can surface them (YED-641 audit). Leave them; note for WS8 lineage.
- **Lane registry is not the source of truth for what runs.** Three lanes disagree with it. Any freshness healthcheck that reads `lane_registry.active` misses `research_frontier` and `email_channel` entirely.
- Close-check evidence is machine-local; the Mac mini's run-state was not reachable from this session (no SSH in scope), so number 1 is a laptop-only floor.

## Consumption receipts: the design (Codex, council WS2)

**The problem the numbers show:** the system records what it *proposed* (1,095 event-pack usages) but almost nothing about what was *presented* (2), *acted on* (nothing) or what *happened* (0 in the spine, 30 in Notion). Without the back half, no claim, lane or source can ever be scored by value, and ADR-10 decision 8 (no usage-based ranking until ≥20 outcome rows) can never unlock, even though Notion already holds 30 scored outcomes.

**The chain:** `proposed → created → presented → acted_on → outcome`, each link keyed by a **destination ID** that already exists in the tool where the thing lives:

| Stage | Meaning | Destination ID (already exists) | Writer |
|---|---|---|---|
| proposed | a claim went into a pack / brief | the pack or brief `documents.id` | `retrieve.py` (already logs as `claim_usage`) |
| created | a draft used it | Notion Content Draft page id | content step, at Notion write |
| presented | the draft shipped | `Published URL` (LinkedIn post URL) or Notion page for private briefs | `/tag-outcome` or the publish-record step |
| acted_on | Alex (or a contact) did something because of it | Linear `YED-n`, HubSpot task id, Notion comment id | the step that creates that object |
| outcome | the result | `artifact_outcome` row for the document (goal, target, outcome, value, date) | `/tag-outcome` mirror (synthesis decision 6) |

**Shape (smallest that works, follows the table-count rule):** no new table. Extend `claim_usage` with two columns, `stage text check (stage in ('proposed','created','presented','acted_on'))` (existing rows backfill to `proposed`) and `destination text` (`notion:<page>`, `linkedin:<url>`, `linear:YED-n`, `hubspot:task:<id>`). Outcomes stay in `artifact_outcome`, joined through `document_id`. Migration number **0036 or later** (0033–0035 are reserved for the Postgres fixes, PR #519). Ships only with its first producer and reader, per decision 7: producer = the `/tag-outcome` mirror, reader = a `retrieve.py --receipts <claim>` line and the Monday brief's graph-health section.

**Privacy:** destinations are IDs and public URLs only. A HubSpot task id is not contact detail, so ADR-9 holds; `spine_client`'s guard still runs on every write.

**First proof (the do-nothing baseline is the table above):** mirror the 30 scored Notion outcomes into `artifact_outcome` (needs decision 6 + `documents` rows for the published posts), then re-read: `artifact_outcome` 0 → 30, which crosses ADR-10's ≥20 gate on day one.

## What this changes in the YED-628 plan

1. **Outcome scoring is the cheapest unlock.** 33 published posts sit at `pending` and 11 are blank. Scoring them in Notion (a /tag-outcome pass, ~20 minutes of Alex's judgment) plus the mirror gives the feedback loop real data this week. Recommendation: do this before any new collection lane.
2. **Watchlist needs a home before WS7/WS9.** Smallest home: a private `watchlist` list in `esep-private` (alongside `target-companies.md`), with the ats_pull registry generated from it. No spine column, because a company's pursuit status is private job-search state.
3. **Fix the lane registry before trusting freshness.** Register `email_channel`; set `research_frontier` to match reality. That is migration-sized (lane_registry is DDL-managed), so it rides with 0036.
