# 0035 design notes (YED-453): claim fillfactor 85, drop claim_status_idx, one rewrite

Plan: `docs/proposals/2026-12-20-postgres-fixes-execution-plan.md` (PR #519) v2 step 3. Probes on prod were
read-only (Supabase MCP, `begin read only` where a plan was taken), 2026-12-21 04:12 UTC.

## Baseline on prod (the do-nothing number every after-number is a delta from)

| | value |
|---|---|
| rows | 11,857 (approved 8,755 · candidate 3,029 · rejected 73) |
| heap / TOAST / total | 14.0 MB (1,755 pages) / 18.0 MB / 61.8 MB |
| row width | ~2.5 KB logical, ~1 KB in the heap (the 384-dim embedding, ~1.5 KB, is in TOAST) |
| reloptions | none (fillfactor 100) |
| updates: total / HOT / new page | 25,979 / 5,038 (19%) / 18,094 |
| dead tuples | 1,781; last autovacuum 2026-11-20 |
| claim_status_idx | idx_scan 1,188, idx_tup_read 14,178,487 (~12,000 per scan: never selective) |
| maintenance_work_mem / work_mem | 32 MB / 2,184 kB |

## Why the status index goes

- **It blocks HOT on the main write path.** An update that changes an indexed column can never be HOT.
  `pg_stat_statements`: the PostgREST PATCHes that SET `status` (substrate.py approve / reject / demote / prose
  replace) ran ~2,060 times; each wrote a new entry into all 11 indexes, the 23 MB HNSW included.
- **No reader needs it.**
  - App code: every status filter also filters `source_key` or `id` (`substrate.py` 2005, 2064, 2481, 2704 …),
    which have their own indexes. Rehearsal gate 4 checks the approve-path read plan uses a source_key index.
  - `match_claims_hybrid` (0033) filters status after the HNSW / GIN legs.
  - `entity_neighborhood` starts from `claim_entity`.
  - `v_public_spine_stats` counts approved claims (74% of rows). On prod its claim subqueries use the index:
    `EXPLAIN (ANALYZE, BUFFERS)` read 1,469 + 1,662 = 3,131 buffers, with 8,167 heap fetches (the visibility map is
    stale). A seq scan reads the heap once, ~1,800 pages after the rewrite. On the twin (38% approved, so the index
    path is cheaper there) the buffers were 1,560 → 1,628: roughly flat. Reported, not gated.
  - No function body names the index; `pg_depend` shows no dependency.

## Why fillfactor 85

A heap row is ~1 KB, so ~6–7 rows per 8 KB page. Fillfactor 85 keeps ~1.2 KB free per page: room for one new row
version beside the old one, and page pruning reclaims the HOT chain. Fillfactor only shapes pages written after it is
set, so the table is rewritten once.

## Why CLUSTER instead of the plan's VACUUM FULL

`VACUUM` cannot run inside a transaction block. The dashboard runs a multi-statement paste as one (0034 prod log), so
`set lock_timeout …; vacuum full …` fails, and a lone `vacuum full` paste waits for its ACCESS EXCLUSIVE lock with
no timeout. Queued behind any long reader, it then blocks every later reader and writer of claim.
`CLUSTER public.claim USING claim_pkey` is allowed in a transaction (even inside a DO block: tested on the twin). It
does the same rewrite (new heap at the new fillfactor, dead tuples gone, every index rebuilt), under
`lock_timeout = 5s` and atomically with the ALTER and DROP. `SET WITHOUT CLUSTER` clears the clustered mark it
leaves. The row order by uuid is meaningless and harmless.

No table is created, so the dashboard appends nothing (the 0034 lesson). Parts pass state through
transaction-local custom settings (`yed0035.*` via `set_config(…, true)`).

## Twin rehearsal (`rehearse_0035.py`, log `0035_rehearsal-20261221T042137Z.log`, PASS)

| gate | result |
|---|---|
| setup | twin at prod's function shape (0024 + 0033) |
| negative control | 3 gated rows f before apply, 5/5 t after |
| apply | 7.0 s wall clock on 5,731 rows (5.3 s in the previous run); re-apply: NOTICE POST, no rewrite |
| step 0 | only reloptions, index list, sizes and counters moved; row and status counts equal |
| parity | 0033 results identical on 27/27 fixture calls after the HNSW rebuild (all 19 columns, in order); HNSW idx_scan +18 for 18 unfiltered calls |
| HOT | approve path (685 candidates of 4 source_keys, flipped and back = 1,370 updates): **0% → 78% HOT** |
| rollback | shape and data equal snapshot A; results equal |
| teardown | rehearse_0024 fingerprint, ACLs and every claim's status equal the as-found twin |

Two earlier runs failed, and both logs are kept:
- `…T041736Z`: the twin has no `v_public_spine_stats` (a later migration); the harness now explains its two
  claim subqueries verbatim.
- `…T041847Z`: every 0035 gate passed, but the rehearse_0024 fingerprint's `res.mch.*` moved on 4 calls of the twin's
  as-found pre-0024 function. Cause: exact score ties in its legs (46 rows share the 'agents' keyword score at the
  40-row cutoff, 18 left out; 'company' has 191 matches and 2 distinct scores; one equal-distance pair in the dense
  leg). That function has no id tie-break (YED-432, fixed by 0033 on prod), and the rewrite changes physical row
  order, which no rollback restores. The harness excuses such a move only if every other key is equal, the row count
  is equal, and the tie probe finds the ties. It prints it as info.

## Lock window on prod

The rewrite holds ACCESS EXCLUSIVE on claim. Twin: 5–7 s wall clock for 5,731 rows (including psql connect, ~1 s), so
expect **~10–15 s on prod** (2.1× the rows; the HNSW rebuild dominates). REST calls that wait past authenticator's 8 s
statement_timeout fail with 57014, and the anon stats view (3 s) fails for the window. Hence the paste rule: outside
07:00–09:00 UTC, no pipeline run in progress (check `event-claim.py` holds and the mini's launchd jobs).
`lock_timeout 5s` makes the paste fail fast, changing nothing, if claim is busy when it starts.

## After the paste (step 4 of the plan)

HOT % on claim is a delta from the step-0 snapshot taken right after the paste (counters `upd / hot_upd / newpage_upd`).
Two weeks after the paste, above 50% → R3 (splitting review state into `claim_state`) is not needed; close YED-453.
