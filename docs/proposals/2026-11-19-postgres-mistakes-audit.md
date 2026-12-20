# Postgres mistakes audit: Scott Mead's checklist run against The-Prod-Brain

**Source:** Postgres NYC, "The Postgres Mistakes that we all still make", Scott Mead (Databricks; ex-AWS Aurora/RDS, built RDS Proxy), 2026-11-18.
**Target:** Supabase project `oicikjyzmxqfomrrqkvf` (PG 17.6, pgvector 0.8.0, 83 MB, `max_connections` 60, up 105 days with stats never reset, so every counter below covers 2026-08-06 → 2026-11-19).
**Method:** read-only. `pg_stat_*`, `pg_stat_statements`, `get_advisors`, and `EXPLAIN (ANALYZE, BUFFERS)` on SELECTs via the MCP, plus the repo migrations and `substrate.py` / `spine_client.py`. No writes, no DDL.

## TL;DR

We're 83 MB, so most of the talk is about a scale we don't have. Three of Scott's mistakes are live anyway, because they don't depend on scale:

| # | Scott's mistake | Live here? | Evidence | Fix | Size |
|---|---|---|---|---|---|
| 1 | Unused index that turns off HOT | **Yes, worst** | `claim_embedding_hnsw` is 19 MB (the biggest object on `claim`), with **0 scans in 105 days**. `claim` HOT ratio is **2.3%** (358 / 15,831 updates). | Rewrite the retrieval RPC so it *uses* the index (R1). Add fillfactor and move the mutable columns off the vector row (R2, R3). | S / S / M |
| 0 | "It's always connections" | **Yes, as cold backends** | The same HNSW query took **739 ms on a fresh backend vs 2.6 ms warm**, with identical buffers (1,267 hits). | Never benchmark through the MCP. One connection per script run. Keep the keep-alive rule (R5). | S |
| — | Query shape that defeats the planner (adjacent to his MVCC point) | **Yes, the costliest statement in the DB** | `match_claims_hybrid` averages **1.55 s** (max seen 3.9 s). EXPLAIN shows a 2.51 s run: 47k temp pages spilled, a nested loop over a materialized CTE 41×, and 401k rows discarded. | R1. Expected ~1.5 s → tens of ms (estimate, prove on the twin). | S |
| 2 | Idle in transaction (external call inside a txn) | **Not today, unguarded** | `idle_in_transaction_session_timeout = 0` and `transaction_timeout = 0` globally. No per-role override for `service_role`, `pipeline_writer` or `postgres`. PostgREST keeps txns short by construction. | Per-role timeouts. Add a "no LLM/Notion call inside a DB txn" rule to the spine contract (R4). | S |
| 3 | Bulk DELETE instead of partitions | **No** | Biggest delete count is 571 rows. No retention jobs. | Partition append-only logs *when* a retention purge is written, not before (R7). | — |
| 4 | JSON that grows on every update | **No** | `claim.metadata` p50 147 B, p99 1 KB, no history arrays. Only `merge_history` on person/company appends, and merges are rare. | Keep it that way: the history goes to a table, never a JSON array (rule, R6). | — |
| 5 | "Just raise max_connections" | **No** | 60, PostgREST-pooled, 1 idle authenticator backend. | Don't. | — |

**The headline for the graph:** we built a vector index the retrieval path can't reach. We pay for it on every write and get nothing for it on reads. That is Scott's unused-index story with pgvector in the role of the B-tree.

## Findings in detail

### F1. The hybrid retrieval RPC can't use HNSW (highest impact)

`public.match_claims_hybrid` (migration `0024_readers_on_claim_current.sql`, lines 105–158):

```sql
with base as (select c.* from public.claim_current c where …filters…),
dense as (select id, row_number() over (order by embedding <=> query_embedding) r
          from base … order by embedding <=> query_embedding limit candidate_n),
kw    as (… from base where tsv @@ … ),
fused as (…)
select … from fused f join base b on b.id = f.id …
```

Why it's slow:
1. **An index can only serve `ORDER BY embedding <=> q LIMIT k` on a base-table scan.** `dense` reads from a CTE built over a *view* with a `LEFT JOIN LATERAL` per row (`claim_current` → latest `claim_verification`). The planner has no index to use, so it computes cosine distance for all 9,783 rows every call. The same is true of the GIN index for the keyword leg (`claim_tsv_gin`: 2 scans ever).
2. **`base` is referenced three times, so Postgres materializes it.** `c.*` includes the 1.5 KB embedding, so the CTE spills to disk (temp read 47,208 pages).
3. **The planner estimates `base` at `rows=1`** (the LATERAL + `IS DISTINCT FROM` filter fools it), so the final `fused ⋈ base` becomes a nested loop that rescans the 9,783-row spill 41 times (401,062 rows removed by join filter).

Measured: hybrid 2,512 ms (EXPLAIN ANALYZE). Production mean 1,555 ms over 44 calls, 3,944 ms over 5 calls with a different filter shape. Same probe, direct HNSW on `claim`: **2.6 ms warm**.

### F2. Writes pay for the index the reads don't use (Scott's HOT point)

- `claim`: 9,856 live rows, **15,831 updates, 358 HOT (2.3%)**. Heap 14 MB, indexes 27 MB, TOAST 15 MB.
- An update is HOT only if (a) no indexed column changes and (b) the new version fits on the same page. We fail both:
  - The hot write paths set `status` (indexed: `claim_status_idx`), `event_id` (`claim_event_idx`) and `document_id` (`claim_document_idx`).
  - `fillfactor` is the default 100 and rows average ~1.45 KB (the inline 384-dim embedding), so pages are full and even metadata-only PATCHes go non-HOT.
- **Every non-HOT update inserts a new entry into every index on the table, the HNSW graph included.** HNSW inserts are the expensive kind (graph navigation), which is why claim INSERT/UPDATE statements show 380–1,140 ms means in `pg_stat_statements`. Dead HNSW entries also cut recall until vacuum runs: our probe asked for 40 neighbours and got **39** back (`ef_search` 40, dead tuples in the candidate list).
- `claim_status_idx` earns little: 52 scans in 105 days, on a column where 94% of rows are `approved`. A sequential scan of `claim` takes ~12 ms.

### F3. Fresh connections are the real latency tax at our size (Scott's mistake zero)

- The same `ORDER BY embedding <=> … LIMIT 40` took **739 ms** on a fresh backend and **2.6 ms** on a warm one, with identical work (1,267 shared buffer hits each). The difference is per-backend startup: fork, auth, catalog cache, loading the `vector` extension and the index metapages. Confidence 70%: two cold samples, one warm, consistent with the mechanism Scott described.
- `pg_stat_database`: 231,287 sessions over 105 days (~2,200/day), about 20 transactions per session. Most of that churn is Supabase's own exporter, mgmt-api and MCP traffic, which we don't control. Baseline it now so later changes have a comparison point.
- Two things here are **already right**, and the reason matters:
  - `spine_client.req` reuses one keep-alive HTTPS connection (YED-149, after the 10% SYN-stall finding). That is Scott's pooling lesson applied at the HTTP layer. Keep it.
  - All writes go through PostgREST, which holds a warm pool, so no script of ours forks a backend per query.
- **Gotcha:** the Supabase MCP `execute_sql` gets a fresh backend per call. Any latency measured through the MCP overstates real query time by about 0.6–0.7 s on first use of an extension. Never benchmark through it; use `EXPLAIN ANALYZE` buffer counts, or `pg_stat_statements` means (PostgREST traffic, warm).

### F4. No guard against idle-in-transaction (Scott's $2M payments outage)

- Global `idle_in_transaction_session_timeout = 0`, `transaction_timeout = 0`, `lock_timeout = 0`, `statement_timeout = 120s`. Only Supabase's own roles carry overrides (`authenticator` 8 s, `anon` 3 s, `supabase_auth_admin` IIT 60 s).
- Today's risk is low: PostgREST wraps each request in its own short transaction. The exposure is direct sessions: the rehearsal scripts and ADR-13 read sessions via the pooler as `postgres` or `pipeline_writer`, plus any future agent that holds a psycopg transaction open across an LLM, Notion or HTTP call. That last case is Scott's payments example in agent clothes, and he said agents write it by default.
- Migrations: no `lock_timeout` in the template. A DDL that waits on an `ACCESS EXCLUSIVE` lock queues every reader behind it, which is a connection storm triggered by a migration.

### F5. Dead weight (low priority)

- 55 zero-scan indexes, only 2 MB in total (the HNSW index is separate, F1). Most are on the legacy `pre2b` schema (9 tables, 1.2 MB) and on tables not yet in use (`feed_items`, `sweep_query`, `claim_label`, `entity_alias`).
- 9 unindexed foreign keys (advisor). Harmless at this size; they matter for `DELETE` on the parent.

## Recommendations (ranked)

| R | What | Why | Effort | Gate |
|---|---|---|---|---|
| **R1** | Rewrite `match_claims_hybrid`. The dense leg queries `public.claim` directly with `ORDER BY embedding <=> q LIMIT candidate_n * 4` and `SET hnsw.iterative_scan = relaxed_order` (pgvector 0.8) in the function's `SET` clause, then applies the status/retired/entity filters to that candidate set. The keyword leg queries `claim` directly so `claim_tsv_gin` is usable. Select ids only in the legs (no `c.*`, no embedding in a CTE). Join `claim_current` once, for the final ≤ `match_count` ids. | F1. The costliest statement in the DB, and the hot path for every brief that reads the graph. | S (one migration) | Twin rehearsal + a result-parity check against the old function on 20 saved queries (same ids in the top 20 within RRF ties) |
| **R2** | `ALTER TABLE public.claim SET (fillfactor = 85)`, then a one-off `VACUUM FULL public.claim` in a quiet window. 55 MB rewrites in seconds, but it takes an exclusive lock. Drop `claim_status_idx`. | F2. Gives metadata-only updates room to be HOT. Removes one HOT-blocker on the most frequent status flip. | S | Twin first. Re-measure HOT % after 2 weeks (baseline 2.3%) |
| **R3** | Design question (ADR): split the mutable review state off the vector row, into `claim_state(claim_id pk, status, reviewed_at, review_flag, next_check_at, use_count, last_used_at, utility_score)`. `claim` keeps the immutable text, embedding and provenance. | F2 at the root. This is Scott's "move the part that changes into its own table" rule. Status flips stop rewriting a 1.5 KB row and stop touching HNSW. | M (data contract change: views, RPCs, `substrate.py`) | ADR + `alex:cto-principal-architect` read. Only if the R2 HOT % stays < 50% |
| **R4** | Per-role timeouts: `ALTER ROLE service_role SET idle_in_transaction_session_timeout = '30s'`, also `transaction_timeout = '120s'`; the same for `pipeline_writer`. Add `SET lock_timeout = '5s';` to the top of every migration (template + `APPLY.md`). Add to `market-intel-spine.md`: **"Only SQL inside a DB transaction. Never an LLM, Notion, HTTP or embedding call while a transaction is open."** | F4. Cheap insurance against the one failure that turns a slow vendor into a dead database. | S | Twin rehearsal (PostgREST behaviour unchanged) |
| **R5** | Measurement hygiene: no latency benchmarks through the MCP. Every perf claim cites EXPLAIN buffers or `pg_stat_statements` means. Snapshot `pg_stat_database.sessions` monthly as the connection-churn baseline. | F3, and the null-baseline rule. | S (reference edit) | none |
| **R6** | Keep the JSON rule explicit: history goes to a table, never a growing JSON array. That includes `merge_history`, if merges become frequent. | F2/F4 pattern, currently healthy. | — | — |
| **R7** | Partition only when a retention purge exists. When `feed_items`, `claim_usage` or `sweep_query` get a "delete older than N days" job, make them monthly range partitions and drop old partitions instead of deleting. | Scott's partition point. Premature today (largest delete = 571 rows). | — | Trigger: any retention DELETE job is proposed |
| **R8** | Archive `pre2b` (dump to R2, then drop the schema) once a grep confirms no reader. Index the 9 FKs only if parent deletes start. | F5 | S | grep + Alex |

**Not recommended:** raising `max_connections`, a compute upgrade, adding PgBouncer ourselves (Supavisor already sits in front), or partitioning now. None of these addresses a measured problem.

## What's sound (keep)

- Writes are single-path (`spine_client` → PostgREST), so the keep-alive connection reuse and short per-request transactions come for free.
- The PII guard and the read-only MCP mean diagnostics like this one run without write risk.
- Upserts use `on_conflict` + `resolution=` (idempotent, retry-safe). The approve path batches 50 ids per PATCH (`substrate.py:1644`).
- No JSON-append bloat on claims. Autovacuum is keeping up: worst dead-tuple ratio on a real table is 10.9% on `claim`, and the last autovacuum was 2026-11-12.

## Teaching layer

- **HOT (heap-only tuple):** Postgres never overwrites a row. An update writes a new version. If no indexed column changed and the new version fits on the same 8 KB page, the indexes don't need touching (HOT). Otherwise every index gets a new entry. That makes an index on a frequently-updated column a write tax even when nobody reads it.
- **Why a vector index makes it worse:** a B-tree insert costs a few page touches. An HNSW insert walks a graph to find neighbours. Non-HOT updates on a vector table pay that walk every time.
- **Why the RPC missed the index:** an index is a sorted shortcut on a *table*. Once you wrap the table in a view with a per-row subquery, then in a CTE, the planner is sorting a computed result set, and no shortcut exists for that.
- **Interview framing:** "I ran a Postgres expert's failure checklist against my own knowledge graph. The vector index on my claims table had zero reads in 105 days, because my hybrid-search function's query shape hid it from the planner, while every write was paying to maintain it. Rewriting one function moves retrieval from ~1.5 s to (expected) tens of ms, and a fillfactor change plus one dropped index lets most updates skip index maintenance entirely."

## Confidence

- F1, F2: **90%**. Direct EXPLAIN ANALYZE and stats counters, never reset.
- R1 speed-up magnitude: **65%**, an estimate until rehearsed on the twin. Recall parity needs the 20-query check.
- F3 cold-backend attribution: **70%**. Three samples, consistent mechanism.
