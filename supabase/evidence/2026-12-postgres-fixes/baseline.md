# Step 0 baseline: prod `oicikjyzmxqfomrrqkvf`, 2026-12-20 09:41 UTC

Read-only. Supabase MCP `execute_sql`, SELECT only (invariant 2). Counters are cumulative and have never been reset
(`pg_stat_database.stats_reset` is null; `pg_stat_statements_info` is not exposed), so every after-number for
0033–0035 is a **delta from this snapshot**, not an absolute. No latency was measured through the MCP (R5).

## Function under change

| | value |
|---|---|
| `match_claims_hybrid` overloads | 1: `(vector,text,integer,integer,integer,uuid[],text[],text[],text[])` |
| `md5(pg_get_functiondef)` | `2549c6c20bd5dcd8102e67da6b7cd552` |
| `md5(prosrc)` | `f119bbaa9c27b8888ed5cd441258a392` = md5 of the 0024 file's `$function$` body, byte for byte. **No drift since 0024.** |
| `proconfig` | `{search_path=public}` |
| `proacl` | `{postgres=X/postgres,service_role=X/postgres}` |
| PG / pgvector | 17.6 / 0.8.0 (iterative index scans available) |
| `hnsw.ef_search` (default) | 40 |
| `statement_timeout` (db) | 2min |

## `pg_stat_statements`: `match_claims_hybrid` (all PostgREST calls as `service_role`)

| queryid | calls | total ms | mean ms | max ms | temp blks read | temp blks written |
|---|---|---|---|---|---|---|
| 4051142350239003050 | 111 | 168,220.1 | 1,515.5 | 6,170.3 | 40,018,138 | 154,405 |
| -2695899371256301588 | 46 | 128,601.5 | 2,795.7 | 7,849.1 | 2,519,737 | 61,457 |
| 4209190837642373867 | 44 | 68,405.3 | 1,554.7 | 7,757.8 | 27,192 | 13,596 |
| **sum** | **201** | **365,226.9** | **1,817.0** (total/calls) | 7,849.1 | 42,565,067 | 229,458 |

The three queryids are the three PostgREST call shapes (argument sets) retrieve.py sends. The after-measure is
`(total_after − 365,226.9) / (calls_after − 201)` over the same queryids plus any new ones for the new function
(a `create or replace` keeps the queryid when the call text is unchanged, which it is).

## `claim` table and indexes

| | value |
|---|---|
| rows (live) | 11,842 (11,490 with an embedding) |
| status | approved 8,755 · candidate 3,014 · rejected 73 |
| provenance_tier | web_verified 7,639 · first_hand 2,171 · reference 798 · notion_prior 796 · email_signal 379 · model_inferred 59 |
| visibility | private 11,842 (no `public_ok` rows yet) |
| retired (`claim_current.is_retired`) | 0 |
| `n_tup_upd` / `n_tup_hot_upd` | 25,979 / 5,038 → **HOT 19.4% cumulative** (audit 11/19: 2.3%, 358/15,831). Delta since the audit: 4,680 / 10,148 = 46.1%. |
| `reloptions` | null (fillfactor 100) |
| heap / indexes / total | 14.7 MB / 30.9 MB / 64.8 MB |

| index | idx_scan | idx_tup_read | size |
|---|---|---|---|
| claim_embedding_hnsw | **3** | 125 | 23.5 MB |
| claim_tsv_gin | **2** | 498 | 2.8 MB |
| claim_status_idx | 286 | 2,722,588 | 238 KB |
| claim_pkey | 156,769 | 6,388,631 | 549 KB |
| claim_source_key_claim_key_key | 13,421 | 5,551 | 3.0 MB |
| claim_source_idx | 2,080 | 110,787 | 238 KB |
| claim_event_idx | 1,391 | 171,360 | 221 KB |
| claim_document_idx | 195 | 37,576 | 164 KB |
| claim_asserted_at_idx | 7 | 68,978 | 164 KB |
| claim_next_check_idx | 0 | 0 | 8 KB |
| claim_review_flag_idx | 0 | 0 | 8 KB |

`claim_status_idx` DDL (for 0035's rollback): `CREATE INDEX claim_status_idx ON public.claim USING btree (status)`.
The HNSW index's 3 scans are the audit's own hand probes, not retrieval: **retrieval has never used it.**

## Role settings (`pg_db_role_setting`), for 0034

| role | setconfig |
|---|---|
| (all roles) on db postgres | `app.settings.jwt_exp=3600` |
| anon | `statement_timeout=3s` |
| authenticated | `statement_timeout=8s` |
| authenticator | `session_preload_libraries=supautils, safeupdate`, `statement_timeout=8s`, `lock_timeout=8s` |
| postgres | `search_path="$user", public, extensions` |
| service_role | none |
| pipeline_writer | none |

Longest `service_role` statements (max ms): match_claims_hybrid 7,849 · claim INSERT 3,387 · claim UPDATE event_id 3,222 ·
mi_slice 3,115 · claim_usage INSERT 3,098. Nothing near the proposed 120 s transaction cap. `pipeline_writer` has no
statements in `pg_stat_statements`.

## Connection churn (R5 baseline)

`pg_stat_database.sessions` = 295,169 (audit 11/19: 231,287 → 63,882 sessions in 31 days, ~2,060/day).

## Amendment, 2026-12-20 11:43 UTC: what this session's own read-only runs moved

The 0033 prod read-only parity runs (`rehearse_0033.py --prod-readonly`, 9 runs between 09:58 and 11:35 UTC, each one
`begin read only` transaction, rolled back) executed the new body as a prepared statement and the installed function as
`postgres`. Nothing was written, but cumulative counters moved:

| counter | 09:41 snapshot | 11:43 | moved by |
|---|---|---|---|
| idx_scan claim_embedding_hnsw | 3 | 557 | this session's runs |
| idx_scan claim_tsv_gin | 2 | 626 | this session's runs |
| match_claims_hybrid calls as `postgres` | 0 | 211 | this session's runs |
| **match_claims_hybrid, the 3 `service_role` queryids** | **201 calls / 365,226.9 ms** | **201 / 365,226.9 ms** | **unchanged: the latency baseline holds** |

Consequences for the after-measure (reviewer finding 6):
- "`idx_scan` on claim_embedding_hnsw > 0 after the paste" proves nothing now. Verify step 1's smoke call itself moves
  the counters (one HNSW scan, one GIN scan; reviewers' finding X5 / #7), so the index-use "before" is `0033_verify.sql`
  step 0 run **after** step 1, and the "after" is step 0 again after the next real `retrieve.py` run.
- The latency after-measure stays restricted to `service_role` calls (PostgREST, warm), as a delta from 201 / 365,226.9 ms:
  `(total_after − 365,226.9) / (calls_after − 201)`. Calls made as `postgres` (the dashboard, these harness runs) are excluded.
