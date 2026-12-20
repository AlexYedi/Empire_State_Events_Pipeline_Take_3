# The four-layer model: three-model council synthesis, round 2 (YED-628)

Date: 2026-12-20. Seats: Claude (lead), Gemini, Codex. Three rounds: blind answers, then two rounds of replies.
Verbatim, hash-verified transcript: `.claude/.state/alt/council-20261220-072346/transcript.md` (local). Nothing in this synthesis replaces it. Each seat's own words are there in full.
Inputs: Alex's four-layer model (verbatim in the brief), the [round-1 synthesis](2026-12-19-intelligence-layer-council.md), the [WS2 state check](2026-12-20-ws2-state-check.md), ADR-13 and ADR-15.

## 1. Verdict: all three seats adopt the model

All three seats adopt Alex's four layers, with his names. They also agree the model needs three things around it to work, or it repeats the classic flaw of the data-to-wisdom pyramid (Frické 2009): value does not rise by itself from collected data.

```
              INTENT RAIL (down): goals · standing questions · pursuits · watchlist
                              │  decides what gets collected and connected
   ┌──────────────────────────▼──────────────────────────┐
   │ 1. DATA GRAPH       what a source recorded          │
   │ 2. KNOWLEDGE GRAPH  what relates to what, by method │
   │ 3. ANALYSIS         which explanations hold         │
   │ 4. INSIGHT          why it matters, options, call   │
   └──────────────────────────┬──────────────────────────┘
              OUTCOME RAIL (up): decision → execution → outcome → revised understanding
   OPS PLANE underneath everything: reliability · privacy · lineage · evaluation
```

| Layer | Establishes | Never implies |
|---|---|---|
| Data Graph | What a source recorded, with provenance edges (claim→span, claim→event, event↔entity) | That it is true. A claim faithful to an AI-written brief inherits the brief's errors. |
| Knowledge Graph | What relates to what, by which method and with what confidence | That similarity is support |
| Analysis | Which explanations the evidence supports, including competing ones | That a plausible explanation is fact |
| Insight | Why it matters to Alex, so what, his options, a recommended course (including deliberate non-action), what would change it | That he accepted it |

**Settled points:**
- **"Data Graph" stays.** Data edges are facts of capture. Any edge that needs inference belongs to the Knowledge layer and carries its method. Claude withdrew its "reserve graph for Knowledge" position; Gemini followed.
- **Insight is distinct from Analysis.** An analysis is true or false whoever reads it; an insight is indexed to Alex's goals (Kent's analyst/policymaker split). It is too important to merge: recording "chose not to act" is how decisions get judged on process, not luck (decision-journal practice).
- **An insight is not a decision.** The system proposes; Alex's response is recorded separately; the outcome comes later. Merging them destroys the ability to measure whether intelligence influenced him (Codex).
- **The pull rule.** Higher layers pull lower-layer work for edge types, lanes and slices. Pull does **not** govern provenance, time, identity, visibility or monitoring. Those are plumbing that is brutal to retrofit (Gemini, adopted by all).
- **Data is "productive, unproven", not "healthy".** Knowledge is not "near empty": claim-to-claim relations are empty, but memberships, segment history and event links exist with unknown coverage (Codex, conceded by Claude).

**Codex's addition, which the other seats did not contest: operational maturity.** Every capability carries a state: designed → implemented → deployed → activated → verified → demonstrated value. This is separate from the layers. It names the pattern behind the dead lanes: the system had designs and code that never became activated or verified.

## 2. Alex's ten association types, plus three the list omits

| Type | Meaning in this system | Treatment (converged) |
|---|---|---|
| Semantic | (a) embedding similarity; (b) logical: supports, contradicts, qualifies, supersedes | (a) compute at query time; (b) store as scoped `claim_relation` edges, shown as candidates until precision is established |
| Co-occurrence | Entities and topics sharing a room, panel, document or window | Compute, normalised by collection volume; never stored as generic "related-to" edges |
| Pragmatic | What a statement does: objection, commitment, hedge, hiring signal, demand; speaker role | **High value, do now.** Store as claim attributes. Start with observable dimensions (`speaker_role`, `speech_act`, `adoption_stage`), validated on 50 labelled room claims before backfilling 3,034. |
| Temporal | When a fact held, and when the system learned it (bitemporal) | Store: validity windows, `person_role_history` (effective-dated) |
| Sequential | Orderings and transitions: a company's hiring sequence, a speaker changing position | Compute sequences; store substantiated supersession only |
| Taxonomic | Topic → theme, company → segment, role families | Store curated, versioned membership (ADR-13 SCD2 is the start); deepening it is real work, not free |
| Meronymic | Part-of: product of company, person at company, session of event | Store narrowly (person-at-company; product-of for watchlist companies) |
| Ontological | The allowed entity types and relations | A small designed schema (CHECK constraints). No OWL/RDF. |
| Experiential | (a) source proximity (`first_hand`); (b) Alex's own link: rooms attended, people met, what he tested, what happened when he acted | Store both; (b) comes from the debrief and the outcome rail. This is what makes an insight unique to Alex. |
| Sentimental | Generic polarity | **Drop.** Replace with target-scoped stance when a slice pulls it. |
| *Epistemic (added)* | Corroborates, contradicts, supersedes, counted by **independent** source groups | The real purpose of `claim_relation`; requires source-independence grouping first |
| *Identity (added)* | Same-as, through entity resolution | The foundation of Knowledge; every association is only as good as one node per real thing |
| *Causal (added)* | Why something happened | Never inferred as a Knowledge edge. Attributed causal claims live in Data; labelled competing causal hypotheses live in Analysis. |

## 3. Fit with where we are

| Layer | What exists | Workstreams |
|---|---|---|
| Ops plane | `lane_registry`, `lane_run`, `spine_client.py` | WS2, made permanent (absorbs Codex's proposed WS11) |
| Intent rail | Private watchlist (being finalised) | WS6 questions, WS7 collection |
| Data | `documents`, `claim` (11.8k), `event`, verification and judge tables, all lanes | WS7 lanes, WS8 lineage |
| Knowledge | Entities, aliases, `event_entity`, topics and cluster membership, segment history, embeddings; `claim_relation` = 0 rows | WS5 tags, WS8 relations, role history |
| Analysis | `mi.*` views, `mi_slice`, `slice.py`, `market_brief`, `retrieve.py` | WS1 dossier, WS4 room card, WS9 |
| Insight | Nothing durable; `route_brief.py` → Linear, posts | WS6 insight records, WS10 portfolio |
| Outcome rail | Notion (30 scored), `artifact_outcome` = 0 rows | WS3 |

**This confirms** ADR-15's layering (L0–L1 = Data, L2 = Knowledge, L3 = Analysis, L4 = Insight); the model is ADR-15 with better names, not a redesign. ADR-15 gets an amendment mapping the two.

**Now obsolete:**
- The `prediction` table, Brier records and gap-verdict forecasting (shelved).
- The per-event permission field.
- Job-first ordering.
- `lane_registry.active` as a source of truth.
- ADR-13's `target_tier` watchlist denominators, because that column does not exist.
- Relation-count and graph-density targets.
- Bulk association of all historical claims.
- Treating a generated pack as consumption.

## 4. The lanes, and Alex's question 7

**All three seats: yes, it is a major gap, and yes, it folds into the plan.** It sits in the Ops plane under every layer, not in the Data layer alone. The same stall threatens every migration and product in this plan.

**The key finding (Claude, from the November lane proposal):** silent lane death was predicted. The proposal scored it as its highest risk (RPN 392) and designed an alarm: flag on zero writes for 2 runs, fail on 3, fail on 14 days of staleness. **The alarm was never wired.** The fix was itself a casualty of the last mile. Codex's conclusion: the system cannot tell designed from implemented from activated from verified. Hence the operational-maturity field in §1.

**Agreed fixes:**
1. **Fail closed.** An active lane with a missing secret, empty input or refused write records a non-success. Only a retired lane may skip quietly (Gemini).
2. **One shared lane runner** that opens and closes a `lane_run` row for every producer (Gemini).
3. **An independent observer** (`reconcile_lanes.py`), because a dead scheduler cannot log its own death. It compares expected schedules, scheduler history, `lane_run` and actual writes, including unregistered writers and the Mac mini (Codex).
4. **Wire the November alarms**, interpreted with scan coverage so a legitimately empty complete scan is not a false alarm (Codex's refinement).
5. **Prove each alarm with a planted fault** that reaches Alex, not just the producer's own status.
6. **Five display states** derived by the observer: Healthy, Degraded, Blocked, Failed, Unknown. These are not new database enums.
7. **Every human last-mile step becomes a tracked item with its exact paste or click, shown with its age in the Monday brief.** A lane PR is not done until the first real run is verified.

**Lane by lane:**

| Lanes | Converged action |
|---|---|
| `company_signals`, `feeds` | Revive. Needs the watchlist secret and the `feed_items` guard-allowlist review. *Fact check after the council:* the seats said reviving it is an akta spend decision, but that was the November design. The current lane (YED-349) fetches GDELT, HN and SEC EDGAR for free. Only its Clay leg, run every second Monday session, spends credits, and that stays manual and gated. Akta is on pay-as-you-go with 188.8 credits, and the lane does not use it. |
| `research_frontier`, `notion_prior`, `email_channel` | Register correctly and log runs |
| `theme_sweep`, `reconcile` | Verify on the Mac mini; Unknown until then |
| `corpus_mine` | **Keep.** It is the entity-linking backfill: 22% of claims had no entity link on 4 Nov, which made them invisible to every slice. Re-measure first. |
| `claim_review`, `segment_enrichment` | Build when a consumer needs them (Codex), or remove from the registry until then (Claude, Gemini). See §8. |
| `inbox_miner`, `trend_radar`, `role-radar` | Retire after confirming their coverage is replaced |

## 5. Delivery plan (converged)

**Phase 0: Dec 20–24, no DDL, all parallel**
- **Alex's unlocks:**
  - Review the `feed_items` allowlist change. The `assert_public()` fix already merged in #520.
  - Decide whether to run the Clay leg of `company_signals`. The weekly fetch is free.
  - Lock the watchlist.
  - Pull a fresh LinkedIn export **before** any outcome scoring. Scoring from memory cannot recreate missing analytics (Codex).
- **Ops (WS2):**
  - Ship the shared runner, the independent observer and the November alarms, each proved by a planted fault.
  - Reconcile the Mac mini lanes.
  - **Reproduce** YED-573 (keyword search) before fixing it.
  - Fix `themes-prop`.
  - Define the slice inventory: implemented views vs runnable slices vs answerable questions. The November proposal names six slices and eight questions, so "8 of 8" is undefined.
  - Start a metric registry: every number declares unit, population, numerator, denominator and window.
- **Knowledge:**
  - Re-measure the entity link rate.
  - Run the scoped `corpus_mine` backfill.
  - Label 50 room claims for pragmatic tags before any backfill.
- **The flagship demonstration (all three seats):** one real target company + one upcoming room + one editorial position + one standing commercial question ("what separates AI companies with impressive technology from those that build repeatable enterprise businesses?"). Run by hand as private decision cards, compared with the unchanged workflow. It doubles as a private **decision replay** for January interviews (moved up from Phase 4).
- **Outcomes:** repair `content_ledger.py` evidence bindings.

**Private decision card (insight v0).** The system fills the first seven fields; Alex gives one response.

| Field | Content |
|---|---|
| Decision | What choice is approaching, and when it closes |
| Change | What is newly relevant |
| Evidence | Dated sources and premise references |
| Assessment | Best explanation, strongest alternative, remaining uncertainty |
| Why / so what | Significance for Alex |
| Recommendation | Proposed course, including deliberate non-action |
| Reconsider when | The evidence or event that would change it |
| Alex's response | Changed my plan · Settled an open question · Already knew / added little · Wrong or misleading |
| Subsequent evidence | Destination, execution and outcome references |

Cards live privately next to the watchlist and standing questions. **Linear keeps accepted actions only.**

**Migrations.** Each one ships with its first real producer and first real reader, is rehearsed on the twin, and Alex applies it. 0033–0035 are reserved for the Postgres plan.

| Migration | Contents | Producer → reader | When |
|---|---|---|---|
| 0036 | `claim_usage.stage` (proposed / created / presented) and `destination`; premise `role`; registry corrections (register `email_channel`, fix `research_frontier`, retire the stopped lanes). **No `acted_on` on `claim_usage`:** twelve claims, three recommendations and one decision are different counts. | `content_ledger.py`, publication reconciliation and the revised `tag-outcome` → Monday brief and outcome review | This week, after the schema is checked (Codex wants `0016` and the `claim_usage` constraints verified first) |
| 0037 | `insight` + `insight_claim` (supports / counter / context): kind, as-of, revision link, decision due date, response, effect | Decision cards → Monday decision queue, belief history | When a real consumer needs past judgments retrievable, using fields proven by the hand-run cards |
| 0038 | `document_source`, `independent_source_group`, `claim_derivation` (retraction cascade); bitemporal `person_role_history`; `mi_slice` filters; wider `claim_relation.method` | Event ingest and scoped relation miner → room card, slices, `assess_delta` | Early to mid January |

Not built: `entity_relation` (no reader), `requirement` as a table (pursuits are private job-search state, so it is a private file), a decision table, `prediction`.

**Phases 1–4** (Codex's sequence, endorsed by all, run in parallel where possible):
- **Phase 1:** activation and receipts.
- **Phase 2:** source independence, knowledge coverage, durable judgment history.
- **Phase 3, Jan 5–18:** commercial-transition assessments across the watchlist, since-last-seen, event selection by open question, editorial comparison against Alex's prior positions.
- **Phase 4, Jan 12–28 onward:** use the products through real hiring processes, more decision replays, the public-safe research demo, retirement of what has been replaced.

The offer deadline is an outcome deadline, not a completion date for the architecture. All four layers should be in practical use well before it.

## 6. Measurement: four levels, never blended

Every metric shows its do-nothing baseline. **Where no measurement exists, the baseline reads `unknown`, not 0.** All seats accepted Codex's audit that several round-2 baselines were invalid (for example, Gemini's "99.8% drop-off" mixed two unrelated populations).

| Level | Measure | Cadence | Baseline |
|---|---|---|---|
| **Health** (can Alex trust the machine?) | Per layer, below | Continuous | 20 Dec state check |
| **Steering** (is it reaching decisions in time?) | **Timely decision coverage:** eligible decisions that got relevant intelligence before closing ÷ eligible decision opportunities. **Decision influence rate:** distinct decisions where intelligence changed or settled the call ÷ eligible opportunities. | Weekly | unknown |
| **North star** (is it better than doing nothing?) | **Net substantiated decision improvement:** (improved − worsened) ÷ eligible decisions, against the unchanged workflow, reported separately for career, rooms and editorial | As cases mature | 0 difference vs the unchanged workflow; live effect unknown |
| **Goal outcomes** | Offer by 2027-01-28 and ≥4 processes by 1 Jan · matched-age post results and qualified inbound · questions resolved and assessments changed per room | As they occur | 9 hits of 30 scored posts (a selected historical sample); the rest unknown |

**Why both steering and north star.** Picture a system that changes Alex's mind often with compelling but misleading analysis: influence rises while improvement falls. Only the pair catches it (Codex).

**Counting unit:** the decision opportunity, defined when the choice arises (a pursuit enters consideration, an interview is scheduled, an event is shortlisted, an angle is considered), before its outcome. A good "skip it" stays in the denominator.

**Health per layer (converged items):**

| Layer | Metric | Target | Baseline |
|---|---|---|---|
| Ops | Silent skips; registry vs observed mismatches | 0 | ≥2 silent; ≥3 mismatches |
| Ops | Every expected run accounted for by the observer | 100% | unknown |
| Data | Freshness per lane against a declared SLA (ADR-13 7/14-day default) | All within SLA | hiring 12-13, research 12-14, Notion 12-10 |
| Data | Watchlist companies with a known coverage state | 100%, ≥95% inspected on schedule | unknown (30 boards carry pulses) |
| Data | Attended events with evidence or a recorded reason | 100% | 67/90 all-time, 3/3 last 30 days |
| Data | Exact span and number fidelity | 100% | unknown in production |
| Data | Judge false-pass upper bound (corrected estimator) | ≤0.08 | unknown (n = 0) |
| Knowledge | Entity-bearing claims correctly linked (not all claims: Codex) | ≥95% recall | 78% of all claims linked on 4 Nov; current unknown |
| Knowledge | Identity merge precision | ≥0.98 | unmeasured |
| Knowledge | Relation precision, shown with its confidence interval; candidates flagged until proven | ≥0.90; ≥0.95 for contradiction and supersession | 0 edges |
| Knowledge | Room claims with validated pragmatic tags | ≥90% after validation | 0 |
| Knowledge | Future-information leakage on historical fixtures | 0 | unknown |
| Analysis | Implemented views / runnable slices / answerable questions, counted separately | Defined after the inventory | "3 of 8" (undefined) |
| Analysis | Slice arithmetic against golden fixtures | Exact | unknown |
| Insight | Cards with dated premises and counter-evidence | 100% | none exist |
| Insight | Expired-untouched rate; "already knew" rate | ≤25%; reported | unknown |
| Outcome | Mature published posts with confirmed outcomes | ≥90%, the rest marked unavailable | 30/74 overall; 0/23 Oct–Dec; 0 in the store |

## 7. Evals, in order (respecting about 40 human labels a month)

| Order | Eval | Alex's part | Comparator |
|---|---|---|---|
| 1 | Privacy, exact evidence, provenance, retries, planted lane faults | Review failures | Current implementation |
| 2 | Search, historical correctness, slice arithmetic, denominators | Set representative questions | Current readers |
| 3 | Production judge audit, with ADR-15's sampling amended (separate the conditional audit from population estimates; no plain Wilson intervals on weighted samples) | Monthly labels | Incumbent judge |
| 4 | Entity linking, perspective and stance | Label ambiguous cases | Current resolver |
| 5 | Scoped epistemic relations, with hard negatives | Adjudicate candidates | Similarity search |
| 6 | Product usefulness: blind comparisons, **reported as counts**, never "70% win" on 10 cases | Selected real cases | Unchanged workflow |
| 7 | Decision improvement and source contribution (source ablation) | Mature consequential cases | Recorded original approach |

**Rules all three keep:**
- A permanent adversarial regression set, seeded with the five flawed edges Codex found in the seats' own worked chains, plus a rolling production set.
- Precision is always shown with coverage.
- Results are labelled demonstrated, promising, inconclusive or regression.
- Missing outcomes stay missing.
- Model or prompt changes re-run the frozen suite.

**Against Goodhart:**
- No count targets on claims, edges, insights or decisions.
- Counter-evidence is mandatory on every card (Heuer's analysis of competing hypotheses).
- Declines count the same as acts.
- Every proxy has a companion measure.
- The test: does the improvement survive when its easiest proxy is removed?

**Alex's time** (to be measured, not assumed):
- **Weekly:** about 15 minutes for card responses and outcome review.
- **Monthly:** the existing labelling session.
- **Quarterly:** reread past decisions, including declines.

Prefer recovering outcomes automatically from existing destinations over asking Alex.

**Codex's test for every product:** did Alex get this while the choice was still open, did it improve his view of the alternatives, and can we later show what difference it made? The failure to avoid is a system that is superb at explaining things after the window to act has closed.

## 8. Still open (side by side)

| Question | Claude | Gemini | Codex |
|---|---|---|---|
| North star label | Conceded to Codex: net improvement is the north star, reading "inconclusive (n=…)" through 28 Jan | Net improvement is true north (monthly/quarterly); timely decision-settling coverage steers weekly | Net improvement is the north star, reviewed as cases mature, with two weekly steering measures |
| Counting unit | Distinct insight | Eligible open opportunity | Independently defined decision opportunity (three insights feeding one pursuit = one decision) |
| Causation | None in Knowledge; labelled hypotheses allowed in Analysis | Causal hypotheses with discriminating tests in Analysis | Attributed causal claims in Data, competing hypotheses in Analysis; neither becomes verified causation |
| Hand-run insights before `insight` DDL | Ten first, then the schema | Ten first, then 0037 | No fixed number; build storage when a consumer needs history |
| Source independence vs insight schema | Insight (0037) before independence (0038) | Same as Claude | Independence before any automated product calls claims "corroborated"; manual cards fine meanwhile |
| November alarm | Wire as designed | Wire as designed | Wire it, but read zero writes with scan coverage, or complete empty scans false-alarm |
| Unbuilt lanes in the registry | Remove until a consumer exists | Remove; track ideas in Linear | Keep `claim_review` and `segment_enrichment` as designed capabilities |
| Scope vs Alex's hands | Codex's plan is too heavy for one operator | Same; lean two-tap capture | Accepted: six jobs become modules inside existing workflows; shadow comparisons sampled, not routine |

## 9. Decisions for Alex

1. **Adopt the architecture:** four layers with your names, the intent and outcome rails, the ops plane, and the operational-maturity states. *All three seats recommend it.*
2. **Migration 0036 as rescoped** (receipts without `acted_on`, plus registry corrections), after the schema check.
3. **`company_signals`:** the weekly fetch is free, so it needs only the watchlist secret and decision 4. The Clay leg is a separate credit decision, made each time it runs.
4. **Review the `feed_items` guard-allowlist change.** It unblocks both `company_signals` and `feeds`.
5. **Pick the demonstration:** one target company, one upcoming room, one editorial position. The standing question is already chosen.
6. **The open rows in §8.** The lead seat's recommendations: count by decision opportunity (Codex); keep unbuilt lanes out of the registry and in Linear (Claude, Gemini); build source independence before any automated "corroborated" label (Codex).
