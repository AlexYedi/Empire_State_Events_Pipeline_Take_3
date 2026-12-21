# 0035 prod paste record (YED-453)

Second paste, from the dashboard SQL editor, on 2026-12-21 at ~05:08 UTC, from main at 2759f57 (PR #534 on top of
#532), file md5 `651319989b8db96de7158686d39f90b5`. The first paste failed and rolled back:
`0035_prod_paste_1_failed.md`.

## Steps

| step | result |
|---|---|
| 1 verify step 0 (04:50:16) | both `live` rows 0 (go); PRE shape |
| 2 migration | Success (no error) |
| 3 verify step 1 | 5/5 ok |
| 4 `vacuum (analyze) public.claim;` | Success; last_vacuum 05:10:06, last_analyze 05:10:07 |
| 5 verify step 0 (05:10:37) | below |

## Before → after (verify step 0)

| | before (04:50:16) | after (05:10:37) |
|---|---|---|
| reloptions | `<none>` | `fillfactor=85` |
| indexes | 11 (incl. claim_status_idx) | 10 |
| other 10 index defs md5 | 18f20e39… | 18f20e39… (unchanged) |
| match_claims_hybrid md5 | 112f19de… | 112f19de… (0033, unchanged) |
| rows / by status | 11,857 / 8,755 · 3,029 · 73 | identical |
| heap pages / heap / toast / total | 1,755 / 14 MB / 18 MB / 62 MB | 1,958 / 15 MB / 18 MB / 60 MB |
| upd / hot / newpage / dead | 25,979 / 5,038 / 18,094 / 1,780 | 25,979 / 5,038 / 18,094 / **0** |
| live rows | 0 / 0 | 0 / 0 |

MCP read-only after the paste: relfilenode 35766 → 49126 (rewritten), relallvisible 1,958 / 1,958, HNSW 23,486,464
bytes (same size, rebuilt).

Heap pages rose 11.6%, from 1,755 to 1,958: 15% of each page is now kept free, and the 1,780 dead tuples are gone.
The total shrank 2 MB, because the indexes were rebuilt compact and claim_status_idx (232 KB) was dropped.

## The HOT baseline for step 4 (YED-654)

HOT % is measured from **upd 25,979 / hot 5,038 / newpage 18,094** at 2026-12-21 05:10:37 UTC. The step-4 number is
(hot − 5,038) / (upd − 25,979). The do-nothing reference is the lifetime 19.4%. Two weeks out is 2027-01-04.
