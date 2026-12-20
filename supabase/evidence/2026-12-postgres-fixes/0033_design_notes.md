# 0033 design notes: how the design got here (2026-12-20)

## Sequence

1. Built to plan v1 (HNSW dense leg, exact-parity gate). Plan v2 (PR #519 head 5b6aab3, 09:50 UTC) landed after this
   session's first fetch; the adversarial review (alex:reviewer, Fable) caught it.
2. Alex chose **HNSW now** (over v2's exact-first sequence), expecting the graph to reach hundreds of thousands of claims
   once a daily research lane runs, and wanting HNSW tuned and reliable before that volume arrives.
3. Read-only prod measurements before any twin rehearsal (`rehearse_0033.py --prod-readonly`, 20 calls, v1 body):

   | variant | exact parity | median (warm, generic plan) |
   |---|---|---|
   | 0024 as installed | n/a (the baseline) | 527–564 ms (long seed 6.3–9.2 s) |
   | HNSW, ef_search 40 (default), relaxed_order | 9/20 (11 miss a true neighbour) | 4.1 ms |
   | HNSW, ef_search 100 | 16/20 | 4.3 ms |
   | HNSW, ef_search 200 | 18/20 | 5.2 ms |
   | HNSW, ef_search 400 | 20/20 | 6.7 ms |
   | HNSW, ef_search 1000 | 20/20 | 10.8 ms |
   | v2 exact rewrite (`+ 0`, legs on claim_current) | 20/20 by construction | 88.5 ms (max 107.9) |

   Every miss was checked: the oracle's claim had a strictly smaller, unique distance (not a tie).
4. Fix 1: ef_search 1000. Fix 2: the read-only plan showed PG 17 reusing the pool CTE's ORDER BY as a known order
   (Incremental Sort, "Presorted Key: p.dist", 65 of 160 pool rows read) while relaxed_order does not guarantee that
   order; switched to strict_order.
5. A third change (an exact path for selective filters, from the review) tripped the **second-fix stop rule**.
   alex:cto-principal-architect (Fable), asked "is this a design problem, and what should we remove?", answered yes
   (85%): an approximate index was being tuned to pass an exact test, and one ANN path served every filter
   selectivity. Its design A, adopted as one rewrite: route filtered calls to an exact arm, HNSW only for unfiltered
   calls, relaxed_order + a full re-sort with `dist + 0` (pgvector's PG 17+ pattern) instead of strict_order, 2x pool
   instead of 4x (every caller value fits one ef_search pass), `and not b.is_retired` on the final join, zero-norm
   embeddings asserted absent.
6. **Gate kept exact** (Alex's rule for this session: exact top-k parity; on a miss raise ef_search, never loosen the
   gate). The architect's proposed recall threshold (dense recall@candidate_n mean >= 0.98, min >= 0.95; fused top-k
   overlap >= 0.95) is the bar for the **ongoing recall monitor**, which Alex signs off separately; it is not a
   relaxation of this rehearsal.

7. Second review round on design A (alex:reviewer on Fable, and Codex via `review.py pr`) found, independently, the
   same three-valued-logic hole: with no filter and candidate_n NULL, `candidate_n <= 500` is NULL, so BOTH arms' WHERE
   clauses were NULL and the dense leg came back empty (0024: `limit NULL` = unlimited). No caller sends NULL today
   (retrieve.py:308, :598). Fixed by wrapping the route in coalesce(..., false); a status set without 'approved' now
   also routes exact (Fable #3). These are predicate bugs inside design A, applied without re-dispatching the stop-rule
   question; disclosed here and in the PR. Fixture q24-q27 test every side of the route.

## Final results (commit 7f97d56, body md5 112f19de35288d173d49bb029c78f630, 27 fixture calls)

- Prod read-only (`0033_prod_readonly_parity-*.log`): exact parity 27/27 (1,340 rows; literal id parity with the installed
  0024 function on 22/27, the other 5 proven tie orders); HNSW arm executed on 18/18 unfiltered calls and never on the 9
  filtered; 0 temp blocks; median 12.4 ms vs 534 ms; worst new call 239 ms (q24, NULL candidate_n, exact arm) vs 58 s
  for the old function on the same call.
- Twin rehearsal (`0033_rehearsal-*.log`, re-run at ddf95c5 after the CI refactor of the harness; same body md5): every gate PASS, twin left as found.

## Known limits (logged, not fixed here)

- Entity-filtered calls take the exact arm and are slower than 0024 on prod: q14 20.8 -> ~33 ms, q15 25.0 -> ~34 ms
  (null-baseline rule: reported, not hidden). No current caller sets filter_entity_ids.
- filter_visibility parity is vacuous on real data (no public_ok claims on prod or the twin); only the twin's planted
  rows in gate 5 exercise it.
- A distance tie wider than the 2 x candidate_n pool on the HNSW arm could lose its lowest ids (Codex X2). Prod's
  largest group of identical embeddings is 2 (2026-12-20), so it needs > 20 identical distances to bite.

- The HNSW arm is approximate by design. Today it is exact on every fixture call; the recall monitor watches drift.
- Iterative scans stop at hnsw.max_scan_tuples (20,000 default) / scan_mem_multiplier x work_mem. The HNSW arm only
  faces the status + retirement filter (~1 in 65 rows removed today), so the cap cannot bind; filtered calls are exact.
- At ~50k claims or on a monitor breach: revisit m / ef_construction and a REINDEX CONCURRENTLY cadence.
- Literal id parity with the installed 0024 function is 19/23; the other 4 (q08, q17, q21, q22) are proven tie orders
  (same exact distance / ts_rank_cd at every shared rank): the YED-432 change.
