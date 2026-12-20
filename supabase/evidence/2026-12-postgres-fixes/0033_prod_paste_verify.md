# 0033 prod paste, 2026-12-20 (~14:31 UTC), pasted by Alex in the dashboard

Verify step 1 (11 checks), all ok = true:
one_overload_same_signature, body_is_0033, legs_read_claim_not_claim_current, eligibility_inline_three_legs,
config_iterative_scan, result_columns_unchanged, exec_service_role_only, eligibility_equals_claim_current,
no_zero_norm_embeddings, smoke_returns_20_rows, smoke_dense_rank_1_is_exact_nearest

Verify step 0 re-run (14:31:46 UTC): fn shape 0033, body_md5 112f19de35288d173d49bb029c78f630,
config {search_path=public,hnsw.iterative_scan=relaxed_order,hnsw.ef_search=1000}, acl postgres+service_role EXECUTE.
Counters: idx_scan hnsw 668, gin 795, claim_status_idx 1186, hot 5038/25979.

Claude read-only confirmation (MCP): 1 overload, md5 = repo, claim = claim_current = 11,845, zero-norm 0,
service_role match_claims_hybrid 201 calls / 365,226.9 ms (unchanged: no pipeline call since the paste).
