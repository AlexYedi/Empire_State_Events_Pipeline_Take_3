# 0034 design notes (YED-454, audit R4): what the evidence cut, and why

Plan of record: `docs/proposals/2026-12-20-postgres-fixes-execution-plan.md` (PR #519) v2 item 4 and Decision 2.
v2 asked for three role settings. Measured on 2026-12-20, two of them would never protect anything, so 0034 ships one.

| Role | Plan v2 | Shipped | Why |
|---|---|---|---|
| `postgres` | idle-in-txn 5 min, no txn cap (Decision 2) | **idle-in-txn 5 min** | Alex chose option A, 2026-12-20. Every direct session logs in as `postgres` |
| `pipeline_writer` | idle-in-txn 30 s, txn 180 s | nothing | NOLOGIN; only member is `postgres` (prod `pg_auth_members`, read-only). Role settings apply to the session's login role only, never via `SET ROLE` or membership: a setting on it never takes effect |
| `service_role` | same, only if proven effective via PostgREST | nothing | Effective, but useless and harmful when it fires (below) |

## `service_role` through PostgREST (twin, 2026-12-20 ~14:40 UTC, scratch experiment, then torn down)

A temporary diagnostic RPC (`public._yed454_diag()`, service_role only, dropped afterwards) read the live settings
over REST with the twin's secret key:

| Step | statement_timeout | idle_in_transaction | transaction_timeout | Result |
|---|---|---|---|---|
| before | 8s | 0 | 0 | |
| `alter role service_role set` 30s / 180s, `notify pgrst, 'reload config'` | 8s | 30s | 3min | settings reach PostgREST |
| transaction_timeout 2s, RPC `pg_sleep(4)` | 8s | 30s | 2s | **HTTP 503 PGRST001 "no connection to the server" after 14.0 s** (backend killed, FATAL; PostgREST retried) |
| teardown | | | | role reset, functions dropped, schema reloaded (RPC 404) |

Every PostgREST request runs under authenticator's `statement_timeout = 8s` and never idles inside its transaction,
so a 30 s idle cap or a 180 s transaction cap can never fire before the 8 s cancel (a clean 57014). When the
transaction cap does fire, it kills the connection and the client sees a 503 after retries. No protection, a worse
failure: left out. (Side finding for YED-572: every `match_claims_hybrid` call over REST was capped at 8 s, which
fits the 7,849 ms max in `pg_stat_statements` and the long-seed timeouts; 0033 brings q24 from 58 s to 239 ms.)

## Who connects as `postgres`, and could 5 min hurt it

- Prod `pg_stat_activity` (read-only, 2026-12-20 14:4x UTC): no `postgres` client backend open; only PostgREST
  (authenticator), `supabase_admin` (exporter) and `supabase_read_only_user` (mgmt-api). `pg_cron` not installed.
- Repo: every direct-DB path is one psql process per query (`topic_intel_compute.py`, `pii_guard_watch.py`,
  `healthcheck_2b.py`, the rehearsal harnesses). None holds a transaction open between statements.
- The timeout ends a session only after it sits IDLE inside an open transaction. A running statement (a long
  dashboard query, a VACUUM) is never idle. Twin gate 4 proves all three cases.

## Pooler finding (rehearsal run at 3f70f46, log kept)

Role settings are read once, at backend start. Through Supavisor (session mode) a new client connection can be
handed an existing backend that started before the ALTER, and that backend reads 0 until the pooler retires it. The
first full run failed its "new session reads 5min" check for exactly this reason while the termination test passed.
A second run (b56ed97) then saw a backend that started BEFORE the apply reporting 5min, so the reported value
does not track `backend_start` reliably through the pooler either. Gate 4 therefore reports the values as INFO and
gates only on behaviour: the idle-in-transaction session is terminated, the idle-outside and busy sessions survive.
Both failing logs are kept beside the passing one. On prod there was no open `postgres` backend at the time of
writing, so the next ones start with 5 min.

## Rollback

PART 1 refuses unless the prior value is absent (or already 5min). So `alter role postgres reset
idle_in_transaction_session_timeout` restores the captured prior state exactly, not a blind reset. `search_path` is
untouched (postflight and verify step 1 row 2).
