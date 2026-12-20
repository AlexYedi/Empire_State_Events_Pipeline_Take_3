# supabase/migrations

Numbered in the order they are pasted on prod (never a later-applied file with an earlier number). Each one is
applied by Alex in the dashboard SQL editor after a twin rehearsal (`supabase/scripts/rehearse_NNNN.py`) and checked
with `supabase/staging/NNNN_verify.sql` before and after (CLAUDE.md invariant 2).

**Every migration opens with `begin; set local lock_timeout = '5s';`** (the written rule from 0034, YED-454; 0024
and 0028 onward already do, 0025 to 0027 predate it). DDL waits at most 5 s for a lock instead of queueing behind a long reader and blocking everything behind
itself; on a timeout, re-paste. Statements that cannot run in a transaction block (`VACUUM`, `CREATE INDEX
CONCURRENTLY`) are separate pastes, from a session with `set lock_timeout = '5s'`.

Inside a migration, as everywhere: only SQL while a transaction is open (`.claude/references/market-intel-spine.md`).
