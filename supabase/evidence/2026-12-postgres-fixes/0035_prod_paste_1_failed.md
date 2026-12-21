# 0035 first prod paste: failed, rolled back, nothing changed (YED-453)

2026-12-21 ~04:51 UTC, dashboard SQL editor, main at ab19ad0 (PR #532), file md5 feb17727…

The pre-paste step 0 (04:50:16) showed both `live` rows at 0. Shape and data were as expected: 11 indexes, the other-10
md5 `18f20e39…`, the 0033 body, 11,857 rows, and counters upd/hot/newpage/dead 25979/5038/18094/1780.

The paste returned:

    ERROR: 53200: could not resize shared memory segment "/PostgreSQL.4249899670" to 131115520 bytes: Cannot allocate memory
    CONTEXT: SQL statement "cluster public.claim using claim_pkey"

Prod afterwards (MCP, read-only): reloptions null; claim_status_idx present; 11 indexes, all valid and none clustered;
11,857 rows; relfilenode 35766 (not rewritten). The whole transaction rolled back.

**Cause.** CLUSTER rebuilds every index. With `maintenance_work_mem = 128MB` (set by the migration) and the default
`max_parallel_maintenance_workers = 1`, prod's 14 MB heap is above `min_parallel_table_scan_size` (8 MB), so the HNSW
index was built in parallel. A parallel pgvector HNSW build keeps its graph in dynamic shared memory sized by
maintenance_work_mem, and the container could not grow /dev/shm to ~131 MB. The twin's heap is 5 MB, below the
threshold, so every rehearsal built serially. The rehearsal never took the failing path.

**Reproduced on the twin** by forcing parallel planning (`min_parallel_table_scan_size = 0`). The same statement
failed with the same error. It is intermittent: one of three tries passed, depending on free shared memory.

**Fix (PR after #532).** `maintenance_work_mem = 64MB` and `max_parallel_maintenance_workers = 0`, so builds are
serial and use the backend's own memory. Forced-parallel planning on the twin: 3/3 passed, ~4 s each. The rehearsal
harness now prepends `set min_parallel_table_scan_size = 0;` when it applies the migration, so the twin plans the way
prod does. Full rehearsal PASS: `0035_rehearsal-20261221T045306Z.log`, file md5 `65131998…`.

**Lesson.** A rehearsal on a smaller twin can sit below a planner threshold that prod crosses. Size-dependent
planner switches (parallel workers, and hash vs sort) must be forced on the twin, not assumed.
