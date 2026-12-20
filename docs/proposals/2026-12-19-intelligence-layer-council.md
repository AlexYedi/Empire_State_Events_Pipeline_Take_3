# The intelligence layer: three-model council synthesis (YED-628)

**Date:** 2026-12-19. **Council run:** `.claude/.state/alt/council-20261219-071924/` (transcript.md, verified: every turn hash and file fetch re-derived). Seats: Claude (Fable, lead), Gemini (gemini-4-neon-high), Codex (default). Two exchange rounds after a blind round.
**Status:** synthesis for Alex. Nothing here is decided until Alex rules on the decisions in §6.

This is a joint synthesis. Every seat's position is kept, and where the seats disagree they are shown side by side (§4). Nothing has been scored out or dropped. The verbatim transcript is the record.

## 1. The question and the live facts

Alex asked whether "knowledge graph" misidentifies the intelligence layer, whether it needs added layers (context, semantic or other), and what everything is that maximizes its insight and value.

Prod on 2026-12-19:

| Object | Count |
|---|---|
| claims | 11,836 (8,755 approved; 1,980 in the last 30 days) |
| claims reaching a research pack | 1,939 distinct (16%) |
| claims reaching a content draft / a published post | 7 / 2 |
| `claim_relation` rows | 0 |
| `artifact_outcome` rows | 0 |
| active market lanes | 1 |

The do-nothing baseline for every "consumption" metric below is the row above.

## 2. Where all three seats agree

1. **"Knowledge graph" is the wrong design center.** The unit of value is the sourced, dated, judged claim and the judgments built on it, not the edge. Postgres stays, with no graph database, no RDF and no multi-hop traversal for its own sake. Codex adds that the graph remains a useful internal representation.
2. **Name: Empire Intelligence** is the product. The shared store underneath is the **Intelligence Base**. The name goes into docs and ADRs only, with no table renames. Claude conceded this in round 2. Codex: the name should not block any build.
3. **L1 extraction is over-invested.** The missing layers sit at the two ends of the cycle:
   - **intent**: standing questions, pursuits, positions
   - **context delivery**: consumer-shaped products, not packs
   - **outcome feedback**: did it change a decision or a result?

   The semantic layer (ADR-13) mostly exists. It needs inputs (perspective and commercial tags), and five of its eight canonical slices are blocked on an RPC.
4. **The operating model is the intelligence cycle:** requirement → collection → evidence → assessment → delivery → decision → outcome → revised requirement.
5. **The job search is the first consumer.** `/interview-prep` makes zero store calls today. Step 1.5 is the unanimous first build. It ships in this PR.
6. **Do not rebuild what exists.** The post-event router (`route_brief.py`, Step 3.8e) and the close check (`close_check.py`, Step 6.5) have shipped. The gap is that their outputs never come back to the store and are never checked as consumed.
7. **No all-pairs relation backfill.** Relations are mined only within scoped neighborhoods (same speaker, same company, active question, active position). Supersession needs the same proposition and the same scope.
8. **Close the outcome gap.** Revise `tag-outcome`'s Notion-only contract to mirror confirmed outcomes into `artifact_outcome` through `spine_client.py`, with rates only and never names. Bind evidence in `content_ledger.py` so `claim_usage` is written at publish as an observed fact.
9. **Amend ADR-15's sampling design.** The PPI gate needs about 800 labels against a supply of about 40 a month, and conditional judge audits are being conflated with population estimates.
10. **Evaluate blind against the unchanged workflow**, plus a source ablation. Each later product keeps its do-nothing arm.
11. **The `email_signal` exclusion (ADR-16) holds in every public-output reader.** Codex found a defect: `public_tiers.assert_public()` lets through a present-but-`None`, empty or unrecognized tier. That file is a privacy guard, so the fix waits for Alex's go.

## 3. Ideas each seat brought (all kept)

| Seat | Idea |
|---|---|
| Codex | **Expected value of information**: rank upcoming events, and each open question, by how likely an answer is to change a decision |
| Codex | **Commercial transition detector**: AI companies moving from founder-led to repeatable enterprise selling. Kept as dimensions with competing explanations, never a single stage field |
| Codex | **Flagship research program**: "what separates AI companies with impressive technology from those that build repeatable enterprise businesses?" One question that unites the job search, content and the portfolio |
| Codex | **Requirement records** with decision affected, best source, upcoming opportunity, and what a positive or negative result would mean. Plus a collection planner (`plan_collection.py`) |
| Codex | **Public corroboration**: a private room observation becomes a lead, and the post cites independent public evidence. Private premises are never laundered by paraphrase |
| Codex | **Consumption reconciliation**: proposed → created → presented → acted on → outcome, using destination receipts |
| Codex | **Pre→Post Gap verdicts feed a research-performance model**, not a forecast ledger. Forecasts are registered prospectively and kept separate |
| Codex | **Start with one real pursuit and run it through the full cycle** before building inventory |
| Gemini | **Effective-dated affiliations** (`person_role_history`): a known speaker moving to a target company is a top signal, and today `person.company_id` overwrites it |
| Gemini | **Revive watchlist lanes first** (`ats_pulse`, `company_signals`). Note: `ats_pulse` is writing weekly hiring pulses, the latest dated W50 (2026-12-13) |
| Gemini | **Portfolio showcase**: a sanitized hub route or MCP, "Ask the Rooms", over public-safe data. Plus a Brier-scored prediction record |
| Gemini | **Schema discipline critique**: Codex's first round implied about 38 tables. "Think huge means huge leverage, not huge DDL" |
| Claude | **Operator attention is architecture**: one same-night voice debrief feeds every consumer. Alex never becomes the data-entry clerk |
| Claude | **Linear already holds decisions and follow-ups** (the router writes them), so no `decision`/`action`/`commitment` tables |
| Claude | **Job-first ordering** against the offer deadline |
| Claude | **Portfolio decision replay** of one real, dated judgment, this week, using public-safe evidence |

## 4. Where the seats still disagree (side by side)

| Question | Gemini | Codex | Claude |
|---|---|---|---|
| Backfill room claims as `anonymized_ok` | Yes | No: attendance does not establish permission | No |
| New tables | About 10, in exactly 3 migrations | Fewer than its first round. Package each migration with its first producer and consumer; no fixed count | 5 plus metadata tags; one fewer migration |
| `interaction` / `commitment` tables | Yes (M2), private, from a voice debrief | Yes (step 13) | No: follow-ups stay in Linear; "met" is a confirmed role on `event_entity` |
| Stored company commercial stage | `company_commercial_state` (SCD2) | Separate dimensions, with the assessment as an inference with alternatives | An assessment row citing its claims, so it can be retracted |
| Retire the legacy Step 1.7a pull | After an 8–10 event win | Only with coverage across event types | Same as Codex, by ADR amendment |
| Watchlist as a prerequisite | Seed 25–40 targets first | Not needed for interview research or content prototypes | Needed for most of group A |
| One reader (`retrieve.py`) | Lenses inside `retrieve.py` | Internal modules allowed; the rule is one data-access and permission path | Any separate pack compiler is a second reader |
| Content value | Cross-event content lens | Broader: verification, supersession, counterevidence, callbacks, even in single-event posts | Mainly cross-event, plus public corroboration |
| Evaluation arms | 5 conditions (A–E) | Separate the room-evidence ablation from the system-vs-workflow comparison | 3 arms, to save Alex's scoring time |
| Gap verdicts as forecasts | Seed `prediction` from them | No: research performance only | Seed them, labelled separately |

## 5. The merged workstreams

N = no migration. M = migration (rehearsed on the twin, applied by Alex). C = check the live schema first.

| WS | Workstream | Contents (seat of origin) | DDL | Proof | Do-nothing baseline |
|---|---|---|---|---|---|
| 1 | **Job intelligence** | `/interview-prep` Step 1.5 (all three; **shipped in this PR**) · story candidates surfaced in the parent (Codex) · pursuit brief in `/scan-roles` and outreach (Gemini) · one real pursuit through the full cycle (Codex) | N | Blind preference on dossiers with and without Step 1.5; first-hand claims per dossier | 0 store calls; current dossier |
| 2 | **State check and measurement integrity** | One-day reconciliation: close-check results, Notion outcome fill, published-post count, live lane schedules, watchlist fill (all three) · consumption receipts (Codex) | N | Each number reported | Not measured |
| 3 | **Outcome and evidence binding** | `content_ledger.py` evidence bindings plus a cross-variant leakage fix · `claim_usage` written at publish · `tag-outcome` mirror (all three) · ADR-15 sampling amendment | N/C | Outcome rows; resolved bindings per published post | 0 outcome rows; free-text ledger |
| 4 | **Room intelligence** | Room card lens: since-last-seen, panel fault lines, speaker-named questions, open Linear follow-ups · blind A/B across event types · voice debrief | N | Blind packaging preference | Legacy pull won in September |
| 5 | **Editorial intelligence** | Cross-event leads plus public corroboration before drafting · `email_signal` exclusion in code · perspective and adoption-stage tags in `claim.metadata` on the 3,034 room claims | N (the guard needs Alex's go) | Posts carrying a cross-event point with public support | 2 claim uses in published posts |
| 6 | **Intent and judgment** | Requirements (standing questions, pursuits) · `insight`/`insight_claim` for positions and assessments · `prediction` · `claim_usage.role`/`stage` · widen `claim_relation.method` | M | Share of new claims attached to a question or position; questions resolved per evening | 0% |
| 7 | **Collection** | Event EVOI scoring in `/check-new-events` · collection planner · watchlist lanes tied to pursuits · `person_role_history` | N then M | Open questions resolved per evening; `watchlist_covered/size` | Alex's current picks; 1 active lane |
| 8 | **Source lineage and relations** | `document_source`, `independent_source_group`, `claim_derivation` · scoped `relation_miner.py` · `assess_delta.py` · `mi_slice` filter extension (unblocks 4 slices) | M | Relation precision ≥0.85 on 50 labelled edges; slices runnable | 0 relations; 3 of 8 slices |
| 9 | **Commercial transition detector and research program** | Dimensions with competing explanations · the flagship question | After WS6 | Lead time before a matching role posts | Role-posting date |
| 10 | **Portfolio** | Decision replay of one dated judgment (Claude: this week) · sanitized "Ask the Rooms" route or MCP (Gemini) · Brier-scored prediction record | N (publishing needs Alex) | Hiring conversations that cite it | Verbal description only |

What all three would **remove or refuse:** a new router or close check; all-pairs backfill; citation quotas; contradiction or insight count targets; automatic promotion of story candidates into career evidence; moving `me-model` into the store; automatic relevance reinforcement once 20 outcome rows exist.

## 6. Decisions for Alex

1. **Name.** Empire Intelligence (product) / Intelligence Base (store), in docs and ADRs only. Recommendation: yes. All three seats agree.
2. **Job-first ordering.** WS1 and WS2 first. Note: the offer target moved to 2027-01-28, with at least 4 processes by 1/1. The seats worked from 1/1/27. That changes nothing in the order.
3. **The `email_signal` guard and the `public_tiers.assert_public()` fix.** Privacy-guard files, so they need your go. Recommendation: approve. ADR-16 already lists the guard as owed.
4. **Per-event permitted-use field.** Recommendation (Codex and Claude): unknown stays private, and nothing is backfilled. Gemini's `anonymized_ok` backfill is the dissent.
5. **Watchlist seed** of 25–40 targets, private and never exposed through `mi_slice`.
6. **`tag-outcome` contract revision** to mirror confirmed outcomes into Supabase.
7. **Table count.** 5 (Claude), about 10 (Gemini) or packaged per consumer (Codex). Recommendation: Codex's rule (each migration ships with its first producer and reader), which caps the count in practice.
8. **Public prediction policy.** Publish your own scored record plus aggregates, and never name individual speakers' misses (Gemini).
