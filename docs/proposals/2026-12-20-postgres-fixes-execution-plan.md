# Execution plan: the Postgres audit fixes (R1, R4, R2)

**Spec:** `docs/proposals/2026-11-19-postgres-mistakes-audit.md` (merged in #517).
**Issues:** R1 = YED-452 (with YED-432 folded in) · R4 = YED-454 · R2 = YED-453. Related, deliberately **not** in this plan: YED-573 (keyword half ANDs every term), see "Out of scope".
**Target:** prod `oicikjyzmxqfomrrqkvf`. Rehearsal twin: Phantom-Test-Case (`PHANTOM_TEST_DB_DSN`), same harness as `rehearse_0024/0030/0032.py`.
**Rules that shape this plan:** invariant 2 (DDL = Alex pastes a repo migration in the dashboard after a twin rehearsal; the MCP stays read-only), branch → PR for every migration, the null-baseline rule (every "after" number is compared with a fresh "before" number), `docs/migration-playbook.md` moves 1 and 6 (measure first; prove the rollback before prod).

## v2 (2026-12-20, after the three-model review): read this first; it supersedes v1 below where they conflict

Claude (Fable), Gemini and Codex reviewed v1 blind, then answered each other for two rounds (transcript on esep-mini: `.claude/.state/alt/council-20261220-042903/transcript.md`, verified with `council.py verify`). v1 is kept below as written.

### What all three agree changed

1. **v1's step 1 was unsound.** It switched the dense leg to HNSW (approximate) *and* gated it on exact parity with 0024 (exact). An approximate index cannot pass an exact gate by construction, and `relaxed_order` makes it worse. Split it:
   - **Exact rewrite first (no ANN change).** Fix only the query *shape*: ids-only legs, dense leg ordered by `(c.embedding <=> query_embedding) + 0, c.id` before the `LIMIT` (the `+ 0` keeps it exact and off the HNSW index on purpose), keyword leg takes the top `candidate_n` then ranks, tsquery parsed once (scalar InitPlan), one final join to `claim_current`, `id` as the last tie-break everywhere (YED-432). `LANGUAGE sql`.
   - **Legs read `claim_current` by default** (narrow), so there is one `is_retired` definition. Direct-`claim` legs with the predicate expanded only if step 0 shows they are materially faster; then keep `and not b.is_retired` on the final join as defense in depth.
   - **Parity gate:** exact ordered parity (ids, ranks, scores) against an *independently written deterministic 0024 reference query* (0024 plus in-leg `id` tie-breaks), at a fixed evaluation time, on the 20 fixture queries plus seeded lifecycle rows on the twin (`deprecated`, `valid_to` past/future, `contradicted`, contradicted→confirmed, tied `checked_at`). Assert results are non-empty. Record separately where deterministic tie-breaks change historical 0024 output.
   - **Plan gate:** `PREPARE` + `plan_cache_mode = force_generic_plan` + `EXPLAIN (ANALYZE, BUFFERS)`: no temp spill, bounded loops on the final join, GIN used on selective lexical queries (not gated on every query: stop-word or very common terms may rightly skip it).
   - **Prod check:** replay the fixture through PostgREST after the paste (the function gets ~0.5 calls/day, so waiting for organic traffic is too slow). Repeat calls enough to state a p95; record DB time and HTTP time separately.
2. **Then decide whether HNSW stays at all** (Decision A, Alex), from the exact rewrite's prod latency. If exact retrieval is fast enough, the 19 MB HNSW index that has never been scanned can simply be dropped, which removes the expensive part of every non-HOT write without any table rewrite. Before dropping: check `pg_stat_statements_info.dealloc` (the 0-scan evidence is only as good as the stats history), grep every repo consumer of `<=>`, check `idx_scan` since 11/19, and rehearse re-creating the index (rollback is a rebuild, not instant).
3. **Only if exact retrieval misses the bar:** a later migration adds an HNSW leg with `hnsw.iterative_scan = strict_order`, an explicit `ef_search` from a measured sweep, an exact path for selective `filter_entity_ids`, and a recall/overlap threshold on the real prod graph that Alex signs off as a retrieval-quality change, with separate tuning and acceptance queries.
4. **Timeouts: `transaction_timeout` must be greater than `statement_timeout` (120 s).** On PG 17, an equal value means a slow statement ends in a session kill (FATAL) instead of a cancel (ERROR). Use **180 s**. `pipeline_writer`: idle-in-transaction 30 s, transaction 180 s. `service_role`: the same, **only if** the twin proves, via a diagnostic RPC over real PostgREST after `NOTIFY pgrst, 'reload config'`, that the setting is actually in effect for PostgREST sessions; otherwise ship without it. Rollback restores the captured prior values, not a blind `RESET`.
5. **`VACUUM FULL` is not a default step any more.** It takes an exclusive lock for its whole run, and `lock_timeout` only bounds the *wait*. A `pg_stat_activity` check beforehand is not a guard (a transaction can start in between). If a rewrite ever runs: from a session with `SET lock_timeout = '5s'`, a stated abort-if-longer-than bound, twin-measured duration, then a plain `VACUUM (ANALYZE)` so stats and the visibility map are fresh.
6. **Step 4 is not a two-week HOT % gate.** Fillfactor only affects pages written after it is set; on the un-rewritten heap the two-week HOT % cannot say whether the fillfactor works. Judge R3 on **claim write latency** (`pg_stat_statements` deltas), with HOT % reported against the share of updates that could be HOT at all (updates that change no indexed column). A HOT ratio under 50% alone no longer triggers R3.
7. **Step 0 additions:** `BEGIN READ ONLY` per diagnostic transaction (safe under transaction pooling); `pg_stat_statements_info` (reset, dealloc) and a fresh snapshot before *every* prod change; true heap vs TOAST placement of the embedding (count TOAST values with total chunk length 1,544 bytes; `pg_column_size` cannot tell inline from external); zero-vector count; `pg_get_indexdef` for every index on `claim` and `claim_verification`; `work_mem`, `maintenance_work_mem`; which columns the update paths in `substrate.py` actually change; who reads `claim_status_idx` (especially `status = 'candidate'`); `pg_roles` (`rolcanlogin`, `rolconfig`); any non-repo sessions as `postgres`; a grep for direct-connection scripts. **Privacy read of the 20-query fixture before it enters this public repo** (query text can carry brief or job-search content).
8. **Migration numbers follow deployment order.** Whichever change reaches prod first takes 0033; do not create a later-applied file with an earlier number.

### Where they still disagree (side by side; Alex decides)

| Question | Claude (Fable) | Gemini | Codex |
|---|---|---|---|
| **Order of timeouts vs exact rewrite** | In parallel; timeouts land when proven, before any exclusive lock | Timeouts first (guardrails before touching the read path); don't block on `service_role` | Timeouts first *if* the rehearsal proves workloads tolerate them; never a prerequisite for the rewrite |
| **Role-level timeout on `postgres`** | Yes: idle-in-transaction 5–10 min, no transaction cap, plus the harness setting | Yes: 5 min idle-in-transaction, no transaction cap, after a `pg_stat_activity` check | Prefers connection-setup only; accepts 5 min after inventorying direct sessions and confirming Supabase and dashboard workflows tolerate it |
| **If exact is fast: what 0035 does** | Drop HNSW + `claim_status_idx`, set fillfactor from measured widths, no rewrite; leave a row-count/latency trigger for re-adding HNSW | Same; verify by claim UPDATE latency, skip the HOT % gate | Drop HNSW only after the dealloc / consumers / twin write-benefit checks; the rewrite is a separate decision |
| **Is the heap rewrite tied to retrieval speed?** | Exact slow → rewrite, then the HNSW leg | Exact slow → rewrite first (rebuild HNSW before anything reads it), then the HNSW leg | **Independent decisions** (Decision B): rewrite only if twin batch replay shows a material write improvement, whatever retrieval speed is. Four outcomes: fast/small → drop HNSW, no rewrite; fast/large → drop, then rewrite; slow/small → keep HNSW, no rewrite; slow/large → keep, rewrite, then ANN |
| **Twin write experiments** | At most one replay at two fillfactors, after the HNSW decision | Proportional: twin timing, `maintenance_work_mem`, a `substrate.py` column audit | A matrix: HNSW present/absent × status index present/absent × repacked at tested fillfactors; elapsed, buffers, WAL, HOT, sizes |
| **Latency bar for staying exact** | p95 < 100 ms | ~100 ms warm p95 | Ordinary warm p95 < 100 ms **and** long-seed / restrictive-filter p95 < 250 ms |
| **If exact is ever too slow: how to branch** | plpgsql only if an HNSW leg is built | plpgsql or `UNION ALL` branching, only for the HNSW leg | Escalate step by step and stop at the first that works: SQL → plpgsql with one `force_custom_plan` query → explicit selective-filter branches → dynamic SQL |

### Decisions for Alex

1. **The latency bar that decides whether HNSW stays.** Recommendation: Codex's two-part bar (warm p95 < 100 ms; long-seed and restrictive-filter p95 < 250 ms). It covers the long-seed timeouts behind YED-572, which a single number would hide. Needed only after the exact rewrite is on prod.
2. **A 5-minute idle-in-transaction timeout on the `postgres` role.** Recommendation: yes, after step 0's session inventory comes back clean. It guards the failure the audit names (an agent-written script that forgets to set it), and it cannot kill an active statement such as a `VACUUM FULL`.
3. **If a `VACUUM FULL` is ever needed: allow it from `psql` with a session `lock_timeout`.** The dashboard cannot bound the lock wait. That is an exception to invariant 2's paste-only rule. Recommendation: decide only if Decision B says a rewrite is worth it; Codex's case that it may never be needed is strong.

### What the next session builds, in order

1. Step 0, with the v2 additions (read-only).
2. The timeouts migration (v2 item 4; `postgres` only per decision 2) and the exact-rewrite migration (v2 item 1) on separate branches, each with its twin rehearsal and PR. Number them in the order they will be pasted.
3. Stop before any prod paste. Decisions A and B come after the exact rewrite's prod numbers.

---

## v1 (as written before the review)

## Order, and why this order

| Step | What | Issue | Risk | Why here |
|---|---|---|---|---|
| 0 | Tooling + fresh baseline | — | none (read-only) | The audit's numbers are from 11/19. Re-measure before changing anything, so the after-numbers have a same-month baseline. |
| 1 | Migration **0033**: rewrite `match_claims_hybrid` | YED-452 + YED-432 | medium (changes the hot read path) | Biggest win: the costliest statement in the DB and the read path of every brief. Read-only function, no data change, rollback = re-create the 0024 body. |
| 2 | Migration **0034**: per-role timeouts + `lock_timeout` rule + spine-contract line | YED-454 | low | Cheap insurance; independent of 1. Ships with the R5 measurement note (reference edit). |
| 3 | Migration **0035**: `claim` fillfactor 85, drop `claim_status_idx`, one-off `VACUUM FULL` | YED-453 | medium (exclusive lock for seconds; touches the write path) | Last, because it is the only step that takes a table lock and rewrites the table, and because step 1 must not depend on `claim_status_idx` existing. |
| 4 | Two-week HOT re-measure → R3 decision | YED-453 | none | R3 (split mutable state off the vector row) is an ADR only if HOT stays < 50%. |

Steps 1–3 are three separate PRs and three separate prod pastes. One change at a time on prod, so a regression has one suspect.

## Step 0: tooling and baseline (read-only)

1. **Tooling.** The rehearsal harness shells out to `psql` at `/opt/homebrew/opt/libpq/bin/psql`. The Mac mini has neither `psql` nor a Python Postgres driver. Either run steps 1–3 on the laptop, or `brew install libpq` on the mini (keg-only, so it lands exactly at that path).
2. **Baseline probe** (prod, read-only session per ADR-13: `set session characteristics as transaction read only`, assert `transaction_read_only = on`). Save output to `supabase/evidence/2026-12-postgres-fixes/baseline.txt`:
   - `pg_get_functiondef` md5 of `match_claims_hybrid`; confirm it is the 0024 body (no drift since 11/19).
   - `pg_stat_statements` calls + mean for `match_claims_hybrid` (audit: 1,555 ms mean).
   - `claim`: `n_tup_upd`, `n_tup_hot_upd` (audit: 2.3% HOT), per-index `idx_scan` (audit: HNSW 0 scans, GIN 2, `claim_status_idx` 52), sizes, `reloptions`.
   - `pg_db_role_setting` for `service_role`, `pipeline_writer`, `postgres`, `authenticator`.
   - Snapshot the counter values with a timestamp, since stats are cumulative and never reset: the after-measure is a delta from this snapshot, not an absolute.
3. **Query set for parity.** Export 20 real retrieval calls (embedding + `query_text` + filters) from recent `retrieve.py` runs, covering: no filter, `filter_entity_ids`, `filter_tiers`, `filter_visibility = ['public_ok']`, `query_text` null (dense-only rung), long seed text (the YED-572 shape). Store as `supabase/fixtures/0033_parity_queries.json` (public claim content only; no email/phone passes `spine_client`'s guard anyway).

## Step 1: migration 0033, `match_claims_hybrid` that reaches its indexes

**Design** (same signature, same 19 output columns, same RRF formula, so `retrieve.py` needs no change):

```sql
-- sketch, not final
create or replace function public.match_claims_hybrid(... same 9 args ...)
returns table(... same 19 columns ...)
language sql stable
set search_path to 'public'
set hnsw.iterative_scan to 'relaxed_order'      -- pgvector 0.8: keep scanning until filters are satisfied
as $function$
  with q as materialized (                       -- parse the tsquery ONCE (fixes YED-572's per-row re-parse)
    select case when query_text is null then null
                else websearch_to_tsquery('english', query_text) end as tq
  ),
  dense as materialized (                        -- base-table scan: the HNSW index can serve ORDER BY ... LIMIT
    select c.id, c.embedding <=> query_embedding as dist
    from public.claim c
    where c.embedding is not null and <eligibility predicate on claim columns>
    order by c.embedding <=> query_embedding
    limit candidate_n
  ),
  dense_r as (select id, row_number() over (order by dist, id) as r from dense),   -- re-sort: relaxed_order
  kw as (                                        -- base-table scan: claim_tsv_gin can serve the @@
    select c.id, row_number() over (order by ts_rank_cd(c.tsv, q.tq) desc, c.id) as r
    from public.claim c, q
    where q.tq is not null and c.tsv @@ q.tq and <eligibility predicate>
    order by ts_rank_cd(c.tsv, q.tq) desc, c.id
    limit candidate_n
  ),
  fused as (... unchanged RRF over ids only ...)
  select <19 columns> from fused f join public.claim_current b on b.id = f.id   -- claim_current joined ONCE, ≤ 2×candidate_n ids
  order by f.score desc, b.asserted_at desc nulls last, b.id                      -- YED-432: id is the last tie-breaker
  limit match_count;
$function$;
```

The **eligibility predicate** is the 0024 `base` filter rewritten onto `claim` itself: `status = any(filter_statuses)`, visibility, tiers, the entity `exists` pair, and `is_retired` expanded inline (`rank <> 'deprecated'`, `valid_to` not passed, latest `claim_verification` outcome not `contradicted`). Expanding `is_retired` inline instead of reading the view is what lets the planner use the index. **It must be the same predicate as the view's**, so the migration adds a postflight that asserts, over every claim, that the inline predicate and `claim_current.is_retired` agree (zero rows differ), and the rehearsal does the same.

**Why each piece** (for the PR description and the teaching layer):
- An index serves `ORDER BY embedding <=> q LIMIT k` only on a **table** scan. 0024 sorted a CTE built on a view, so every call scored all ~9.8k rows.
- `materialized` on `dense` stops the planner from inlining the CTE into the join and losing the LIMIT; the legs now carry ids only, so nothing 1.5 KB-wide spills to disk (audit: 47k temp pages).
- `iterative_scan = relaxed_order`: with a filter, plain HNSW returns the top `ef_search` neighbours and then filters, which can return fewer than `candidate_n`. Iterative scan keeps walking the graph until `candidate_n` rows pass. `relaxed_order` can return them slightly out of distance order, hence the re-sort in `dense_r`.
- `q` parses the tsquery once per call, which is the root cause behind YED-572's long-text timeouts.

**Files (one PR, branch `fix/yed-452-hybrid-uses-indexes`):**
- `supabase/migrations/0033_hybrid_reaches_indexes.sql`: preflight (0024 shape present), the function, a postflight (predicate agreement; grants = 0024's: EXECUTE revoked from public/anon/authenticated, granted to service_role), `ROLLBACK-BEGIN..END` block = the 0024 function body verbatim. `set local lock_timeout = '5s'`.
- `supabase/scripts/rehearse_0033.py`: imports twin connection, refusal logic, ACL snapshot from `rehearse_0030.py` / `rehearse_0024.py` (nothing copied, same as 0032).
- `supabase/staging/0033_verify.sql`: step 0 (read-only, before and after the paste), step 1 (every row `ok = t`).
- `supabase/fixtures/0033_parity_queries.json` from step 0.

**Rehearsal gates** (`python3 supabase/scripts/rehearse_0033.py --execute`; twin ends as found):
1. As found: snapshot catalog + ACLs; old function results on the 20 queries (old = oracle for the *same* function contract; this is a pure performance rewrite, so here the old output **is** a valid oracle, unlike the playbook's move-7 case).
2. Apply 0033 verbatim; re-apply is a no-op.
3. **Parity:** for each of the 20 queries, top-`match_count` ids equal the old function's, compared as ordered lists after applying the same `(score, asserted_at, id)` tie-break to both. Any difference fails the gate and prints the diff. Expected and allowed difference: none. If HNSW's approximate recall drops a true neighbour, that shows up here, and the fix is raising `hnsw.ef_search` in the function's SET clause, not loosening the gate.
4. **Speed:** `EXPLAIN (ANALYZE, BUFFERS)` on each query, old vs new. Gate: the plan shows `Index Scan using claim_embedding_hnsw` on the dense leg, no temp spill, no nested loop over a materialized CTE. Latency is reported, not gated (the twin's size differs; real numbers come from prod `pg_stat_statements` after the paste).
5. Predicate agreement: 0 rows where inline eligibility ≠ `claim_current` eligibility.
6. Grants: `anon`/`authenticated` denied EXECUTE; `service_role` allowed.
7. Rollback block → catalog identical to snapshot 1; old results reproduced.

**Prod (Alex):** paste `0033_verify.sql` step 0 → paste 0033 ("Run without RLS") → paste step 1 (every row `ok = t`). I then run a read-only probe: function md5 changed, and after ~1 day of normal runs, `pg_stat_statements` mean for the new function vs the 1,555 ms baseline (reset-free delta: calls and total time minus the step-0 snapshot), plus `idx_scan` on `claim_embedding_hnsw` > 0.

**Rollback on prod:** paste the `ROLLBACK-BEGIN..END` block (the 0024 body). No data touched, so this is complete.

**Expected result:** ~1.5 s → tens of ms (confidence 65%, from the audit's 2.6 ms warm HNSW probe; the claim_current join on ≤ 80 ids adds a few ms). `retrieve.py`'s YED-572 retry ladder can be simplified afterwards, as a separate PR, only once prod shows no timeouts on long seeds for a week.

## Step 2: migration 0034, timeouts and the transaction rule

- `alter role service_role set idle_in_transaction_session_timeout = '30s'; alter role service_role set transaction_timeout = '120s';` and the same for `pipeline_writer`. Not `postgres` (dashboard and Supabase's own tooling run as it; a 120 s transaction cap there would break long dashboard maintenance like step 3's VACUUM FULL).
- **Check first (rehearsal gate):** no current `service_role` or `pipeline_writer` workload legitimately exceeds 120 s per transaction. Read `pg_stat_statements` max times for those roles in step 0; `statement_timeout` is already 120 s globally, so a transaction cap of 120 s is consistent, but `topic_intel_compute.py` and the nightly jobs get checked by name.
- Role settings apply to **new** sessions only; PostgREST's pool picks them up on its next reconnect (note in the PR, no restart needed for correctness).
- `supabase/migrations/README` or template header: every migration starts `begin; set local lock_timeout = '5s';` (0024+ already do; this makes it the written rule). `APPLY.md` gets the same line.
- `.claude/references/market-intel-spine.md`: add **"Only SQL inside a DB transaction. Never an LLM, Notion, HTTP or embedding call while a transaction is open."** plus R5: no latency benchmarks through the MCP; perf claims cite EXPLAIN buffers or `pg_stat_statements` deltas.
- Rehearsal: apply on the twin; prove a session as `pipeline_writer` that idles 31 s in a transaction is terminated; prove PostgREST still serves a normal RPC; roll back with `alter role ... reset ...`.

## Step 3: migration 0035, fillfactor and the status index

- `alter table public.claim set (fillfactor = 85); drop index if exists public.claim_status_idx;` in one transaction with `lock_timeout = '5s'`.
- **Before dropping the index:** confirm no query plan depends on it. Read `pg_stat_statements` for statements filtering `claim.status` and EXPLAIN the top ones on the twin with the index dropped; the audit measured a seq scan of `claim` at ~12 ms, and 94% of rows are `approved`, so the index is rarely selective. Step 1's new function must not need it either (it uses HNSW/GIN, then filters).
- **Fillfactor only affects pages written after the change**, so it needs a rewrite: `VACUUM FULL public.claim;` (cannot run inside a transaction block, so it is a separate paste). It takes an `ACCESS EXCLUSIVE` lock for the rewrite (~55 MB including TOAST and indexes; seconds) and rebuilds every index including HNSW. Schedule: outside 07:00–09:00 UTC (the 0024 window rule) and with no pipeline run in progress (check `event-claim.py` holds and the mini's launchd jobs).
- Rehearsal: twin timing of the VACUUM FULL (with HNSW rebuild), result parity of `match_claims_hybrid` before/after on the 20 queries (an index rebuild can change HNSW recall slightly; same gate as step 1), rollback = `alter table ... reset (fillfactor)`; `create index claim_status_idx ...` from its original DDL (captured in step 0 with `pg_get_indexdef`).

## Step 4: re-measure and the R3 decision

Two weeks after step 3: HOT % on `claim` computed as a delta from the post-step-3 snapshot (baseline 2.3%). Above 50% → R3 is not needed; close YED-453. Below 50% → write the R3 ADR (split mutable review state into `claim_state`) and ask `alex:cto-principal-architect` the second-fix question before building, since it would be the third change to the same table in one workstream.

## Out of scope (and why)

- **YED-573** (keyword leg ANDs every term, so it returns ~0 hits): switching to OR semantics changes *which* claims come back. That is a retrieval-quality change that needs its own eval, and putting it in 0033 would break 0033's parity gate, the one proof that the rewrite is safe. It goes next, on the faster function, as its own PR with a recall comparison.
- R3, R6, R7, R8: conditional or not yet triggered (see the audit).

## Who does what

| | Claude (session) | Alex |
|---|---|---|
| Step 0 | probe, query export, evidence file | `brew install libpq` on the mini, or run on the laptop |
| Each step | migration, rehearsal script, verify SQL, twin rehearsal, PR | merge the PR; paste verify-0, migration, verify-1 in the dashboard |
| After each paste | read-only verification probe, evidence file, Linear comment + close | — |

## Machine

Nothing here is tied to the mini: the code is in git, the target is Supabase, and every secret the harness needs (`PHANTOM_TEST_DB_DSN`, `MI_DB_DSN`, `SUPABASE_API_KEY`) is in `.env` on both machines. The one local requirement is `psql` at `/opt/homebrew/opt/libpq/bin/psql`, which the 0024–0032 rehearsal scripts expect; it is not installed on the mini.
