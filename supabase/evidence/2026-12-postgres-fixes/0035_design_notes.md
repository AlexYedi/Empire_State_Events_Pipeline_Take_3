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
| updates: total / HOT / new page | 25,979 / 5,038 (19.4%) / 18,094 |
| dead tuples | 1,781; last autovacuum 2026-11-20 |
| claim_status_idx | idx_scan 1,188, idx_tup_read 14,178,487 (~12,000 per scan: never selective) |
| the other 10 index definitions | md5 `18f20e3907cb5383b9fc4978448f5a88` on prod and on the twin (the verify file's literal) |
| maintenance_work_mem / work_mem | 32 MB / 2,184 kB |

## Why the status index goes

- **It blocks HOT on the main write path.** An update that changes an indexed column can never be HOT.
  `pg_stat_statements`: the PostgREST PATCHes that SET `status` (substrate.py approve / reject / demote / prose
  replace) ran ~2,060 times; each wrote a new entry into all 11 indexes, the 23 MB HNSW included.
- **No reader needs it.**
  - App code: every status filter also filters `source_key`, `id` or `event_id`, or uses `neq.rejected`
    (`substrate.py` 2005, 2064, 2481, 2704 …). Rehearsal gate 4 checks the approve-path read uses a source_key index.
  - `match_claims_hybrid` (0033) filters status after the HNSW / GIN legs.
  - `entity_neighborhood` starts from `claim_entity`.
  - No function body names the index; `pg_depend` shows no dependency. Not checked: consumers outside this repo.
- **The one cost: `v_public_spine_stats`.** It counts approved claims (74% of rows) in two subqueries. On prod today
  they go through the index: 3,131 buffers, with 8,167 heap fetches because the visibility map is stale. Without the
  index they are two seq scans of the rewritten heap, ~3,400–4,100 buffers on prod. With a fresh visibility map an
  index-only scan would be much cheaper (twin: 266 buffers against 1,628). So this is a real, small cost: still
  milliseconds, far inside anon's 3 s timeout, on a read that runs a few times a day.

## Why fillfactor 85

A heap row is ~1 KB, so ~6–7 rows per 8 KB page. Fillfactor 85 keeps ~1.2 KB free per page: room for one new row
version beside the old one, and page pruning reclaims the HOT chain. Fillfactor only shapes pages written after it is
set, so the table is rewritten once.

## Why CLUSTER instead of the plan's VACUUM FULL, and why on the primary key

`VACUUM` cannot run inside a transaction block. The dashboard runs a multi-statement paste as one (0034 prod log), so
`set lock_timeout …; vacuum full …` fails, and a lone `vacuum full` paste waits for its ACCESS EXCLUSIVE lock with
no timeout. Queued behind any long reader, it then blocks every later reader and writer of claim.
`CLUSTER public.claim USING claim_pkey` is allowed in a transaction (even inside a DO block: tested on the twin). It
does the same rewrite (new heap at the new fillfactor, dead tuples gone, every index rebuilt), atomically with the
ALTER and DROP. The migration takes `lock table … access exclusive` first, so there is one bounded wait
(`lock_timeout 5s`), no lock upgrade, and counts are taken under the lock. The hold is bounded too:
`statement_timeout 45s` aborts and rolls back a slower rewrite.

**The row order is a choice.** Five arms on the twin, each from the same prod-like start (fillfactor 100, rows
grouped by source as inserted); log `0035_hot_arms-20261221T*.log`. HOT share of the approve path (every candidate of
4 sources flipped candidate → approved and back, 1,370 updates):

| arm | HOT |
|---|---|
| A index kept (today) | 0% |
| B drop index only | 2% |
| C fillfactor 85 + drop, no rewrite | 10% |
| D C + rewrite grouped by source_key | 32% |
| **E C + rewrite scattered by uuid (0035)** | **79%** |

At fillfactor 85 a page has room for one new version. Scattering puts about one of a source's rows on each page,
so each update fits on its own page. That holds for the rows that exist today (3,029 candidates await review). Claims
inserted later sit together on fresh pages and will behave like arm C (~10–15%). The plan's step-4 HOT check two
weeks after the paste will show that, and it decides R3 (moving review state into its own table).

A plain `vacuum (analyze) public.claim;` follows as a separate paste. It sets the visibility map the rewrite leaves
unset, and it blocks no read or write.

No table is created, so the dashboard appends nothing (the 0034 lesson). Parts pass state through
transaction-local custom settings (`yed0035.*` via `set_config(…, true)`).

## Twin rehearsal (`rehearse_0035.py`, log `0035_rehearsal-20261221T044259Z.log`, PASS, file md5 feb17727…; the HOT arms start from a prod-like layout)

| gate | result |
|---|---|
| setup | twin at prod's function shape (0024 + 0033) |
| negative control | 3 gated rows f before apply, 5/5 t after |
| apply | 6.0 s wall clock on 5,731 rows (5.3–7.0 s across runs); re-apply: NOTICE POST, no rewrite |
| step 0 | only reloptions, index list, sizes and counters moved; row and status counts equal |
| vacuum paste | ran outside a transaction; all-visible 814/814 pages |
| parity | 0033 results identical on 27/27 fixture calls after the HNSW rebuild (all 19 columns, in order); HNSW idx_scan +18 for 18 unfiltered calls |
| HOT | drop-only arm 4% → full 0035 **79%** (bar 50%, prod baseline 19.4%) |
| rollback | shape and data equal snapshot A; results equal |
| teardown | rehearse_0024 fingerprint, ACLs and every claim's status equal the as-found twin |

Earlier runs that failed (all logs kept):
- `…T041736Z`: the twin has no `v_public_spine_stats` (a later migration); the harness now explains its two
  claim subqueries verbatim.
- `…T041847Z`: every 0035 gate passed, but the rehearse_0024 fingerprint's `res.mch.*` moved on 4 calls of the twin's
  as-found pre-0024 function. Cause: exact score ties in its legs (46 rows share the 'agents' keyword score at the
  40-row cutoff, 18 left out; 'company' has 191 matches and 2 distinct scores; one equal-distance pair in the dense
  leg). That function has no id tie-break (YED-432, fixed by 0033 on prod), and the rewrite changes physical row
  order, which no rollback restores. The harness excuses such a move only if every other key is equal, the row count
  is equal, and a probe finds ties in two keyword legs. The probe does not prove the moved rows are the tied ones, so
  this is a scoped judgement, printed as info. Prod's function (0033) is gated exactly in gate 3.
- `…T042923Z`: CLUSTER grouped by source_key (a review-round change) gave 32% HOT, below the 50% bar. The five-arm
  experiment above followed, and the migration went back to `claim_pkey`, this time as a measured choice.

## Review (alex:reviewer on Fable, mode code): "fix first", all findings taken

| # | finding | disposition |
|---|---|---|
| 1 | the header said failed REST calls are retried; spine_client retries socket errors only | corrected; the pre-paste check (event-claim holds, mini jobs idle) is explicit |
| 2 | no bound on the lock hold | `statement_timeout 45s` |
| 3a | "above before" was vacuous (0% by construction) | the gate compares to prod's 19.4% |
| 3b | index drop and rewrite confounded | drop-only arm (4%) plus the five-arm experiment |
| 3c | the pkey scatter may flatter the result | measured: true for future rows (arm C), and scatter is the better layout for today's rows; documented |
| 4 | counts taken before the strong lock, so a concurrent write could cause a false abort | `lock table … access exclusive` first |
| 5 | lock ordering safe; others queue behind the waiter | same fix as 4 |
| 6 | reader-cost numbers wrong | corrected above (a real, small cost) |
| 7 | no VACUUM for the visibility map | separate `vacuum (analyze)` paste, rehearsed |
| 8 | tie-exception wording stronger than the probe | softened |
| 9 | verify hash provenance | read from prod and from the twin; identical |
| 10 | allowlist reason | now says direct psql DML and the index drop/re-create |

## Lock window on prod

ACCESS EXCLUSIVE on claim from the first statement to commit. Twin: 5–7 s wall clock for 5,731 rows (including psql
connect, ~1 s), so expect **~10–15 s on prod** (2.1× the rows; the HNSW rebuild dominates); hard cap 45 s.
REST calls that wait past authenticator's 8 s statement_timeout fail with 57014 and are not retried. The anon stats
view (3 s) fails for the window. Hence the paste rule: outside 07:00–09:00 UTC, no pipeline run in progress (check
`event-claim.py` holds and the mini's launchd jobs). `lock_timeout 5s` makes the paste fail fast, changing nothing,
if claim is busy when it starts.

## After the paste (step 4 of the plan)

HOT % on claim is a delta from the step-0 snapshot taken right after the paste (counters `upd / hot_upd / newpage_upd`).
Two weeks after the paste: above 50% → R3 (splitting review state into `claim_state`) is not needed; close YED-453.
Expect existing rows high and new rows near arm C. A low number means R3, not another fillfactor turn.
