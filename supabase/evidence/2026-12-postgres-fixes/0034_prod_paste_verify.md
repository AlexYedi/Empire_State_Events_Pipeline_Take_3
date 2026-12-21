# 0034 prod paste record (YED-454)

Applied by Alex from the dashboard SQL editor, 2026-12-21 04:05:46 UTC, from main at 359fff2 (PR #529).
Migration file md5 f1d34fa907ef93f71d002c5c135a2d76, identical to the file the PASS twin rehearsal ran
(`0034_rehearsal-20261220T151306Z.log`).

## Before / after (staging/0034_verify.sql step 0)

| | step 0 before (04:05:00) | step 0 after (04:10:05) |
|---|---|---|
| role/postgres | `search_path="\$user", public, extensions` | same + `idle_in_transaction_session_timeout=5min` |
| session idle_in_transaction_session_timeout | 0 | 5min |
| session transaction_timeout | 0 | 0 |
| service_role / pipeline_writer | `<none>` / `<none>` | `<none>` / `<none>` |
| authenticator | supautils, safeupdate; statement 8s; lock 8s | unchanged |
| anon / authenticated | 3s / 8s | unchanged |
| sessions/abandoned/fatal/killed | 297013/342/0/4 | 297046/342/0/4 |

Null baseline: the before snapshot. +33 sessions in 5 min is ordinary traffic; fatal 0 → 0 and killed 4 → 4,
so nothing has hit the new timeout (it fires only on a postgres session idle inside an open transaction for 5 min).

Step 1 (7 checks): all `ok = true`. Step 4, `show idle_in_transaction_session_timeout` in a new editor tab: `5min`.
MCP read of `pg_db_role_setting` after the paste: postgres role-wide row = search_path + 5min, nothing else changed.

## The dashboard error, and why the apply is still complete

The editor returned `ERROR 42P01: relation "_0034_before" does not exist`. The prod postgres log (04:05:47) shows the
statement the dashboard actually ran: our file, then a line the dashboard appends whenever a script contains a
CREATE TABLE:

    -- Added by Supabase: enable Row Level Security on newly created tables
    ALTER TABLE _0034_before ENABLE ROW LEVEL SECURITY;

Our `begin … commit` ran all three parts; PART 3 (postflight) passed, the transaction committed, and `on commit drop`
removed the temp table. The appended ALTER TABLE then failed on the missing table. A failed postflight would have
raised inside the transaction and rolled back the ALTER ROLE; the role carries the setting, so it passed. Alex ran the
migration a second time (idempotent POST path), with the same appended-statement error and no change.

The twin rehearsal could not see this: it runs the file through psql, which adds nothing.

## Rules taken from this (apply from 0035)

1. A pasted migration creates no table, temp or otherwise: the dashboard appends `ENABLE ROW LEVEL SECURITY` for it.
   Keep before-state inside the check (a DO-block variable or a re-read), not in a scratch table.
2. Rehearsals also run the file with the dashboard's appended line, so the twin sees what prod will see.
