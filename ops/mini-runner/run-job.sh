#!/bin/zsh
# esep-mini scheduled-job runner (YED-347; fallback per decision YED-385 after bridge env ids proved unstable).
# Called by launchd: run-job.sh <job>. Runs in the REAL checkout (it holds the gitignored inputs), on main only.
# Never prints secrets: .env is read by spine_client.py itself, never by this script.
set -u
REAL="$HOME/Developer/Empire_State_Events_Pipeline_Take_3"
LOGDIR="$HOME/Library/Logs/esep-runner"
JOB="${1:-}"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
export ENABLE_CLAUDEAI_MCP_SERVERS=false   # no claude.ai connectors in any job
mkdir -p "$LOGDIR"
LOG="${RUNJOB_LOG:-$LOGDIR/${JOB:-unknown}-$(date -u +%Y%m%dT%H%M%SZ).log}"   # a re-exec keeps the same log
exec >>"$LOG" 2>&1
echo "== $JOB start $(date -u +%FT%TZ) host=$(hostname)"

cd "$REAL" || { echo "FAIL: no checkout at $REAL"; exit 2; }
BR="$(git branch --show-current)"
[[ "$BR" == "main" ]] || { echo "FAIL: checkout is on '$BR', not main; refusing to run"; /usr/bin/python3 ops/mini-runner/alert.py job "$JOB" 3 "$LOG"; exit 3; }
SELF="$REAL/ops/mini-runner/run-job.sh"
SELF_SHA="$(shasum "$SELF" | awk '{print $1}')"
git pull --ff-only -q origin main || echo "WARN: git pull failed; running on $(git log -1 --format=%h)"
# zsh has already read this script into memory, so a pull that changes it would otherwise run the OLD version once
# (2026-11-13: the first `sweep` run failed "unknown job" right after pulling the commit that added it). Re-exec once.
if [[ -z "${RUNJOB_REEXEC:-}" && "$(shasum "$SELF" | awk '{print $1}')" != "$SELF_SHA" ]]; then
  echo "run-job.sh changed in this pull; re-running on the new version"
  RUNJOB_REEXEC=1 RUNJOB_LOG="$LOG" exec /bin/zsh "$SELF" "$JOB"
fi
echo "commit $(git log -1 --format='%h %s')"
[[ -x .venv/bin/python ]] || uv venv -q --python 3.12 .venv || { echo "FAIL: venv bootstrap"; /usr/bin/python3 ops/mini-runner/alert.py job "$JOB" 4 "$LOG"; exit 4; }
PY=.venv/bin/python

# YED-395: the laptop holds the local inventories reconcile reads (untracked Event Content, event-transcripts,
# .claude/.state/{research,briefs,post-event}). sync_inputs pulls a read-only mirror of them into INPUTS, outside
# every git work tree, over Tailscale with a dedicated key the laptop restricts to `rrsync -ro <checkout>`.
# --delete only ever touches INPUTS (a pure mirror). *.PRIVATE.* files are never copied (reconcile skips them anyway).
INPUTS="$HOME/Developer/esep-inputs"
LAPTOP="${ESEP_LAPTOP:-alexs-macbook-pro-2}"
INPUTS_SYNCED="$HOME/Developer/esep-inputs.synced-at"   # YED-442: last good sync; beside the mirror so --delete never touches it
sync_inputs() {
  mkdir -p "$INPUTS"
  # Media is excluded: reconcile classifies by file NAME and returns no evidence class for MEDIA_EXT
  # (reconcile.py), so copying recordings/slides would move gigabytes for zero signal. Keep this list in step with MEDIA_EXT.
  local media=(png jpg jpeg gif pdf html m4a mp3 mp4 mov wav docx pptx svg webp zip)
  # YED-442: never add -m/--prune-empty-dirs: a carousel-only event folder must still arrive (empty) or the brief loses the room.
  local ex=(--exclude='*.PRIVATE.*' --exclude='.DS_Store')
  for e in $media; do ex+=(--exclude="*.$e" --exclude="*.${(U)e}"); done
  /opt/homebrew/bin/rsync -a --delete --delete-excluded --relative "${ex[@]}" \
    -e "ssh -i $HOME/.ssh/esep_sync -o BatchMode=yes -o ConnectTimeout=10 -o IdentitiesOnly=yes" \
    "$LAPTOP:Event Content/" ":event-transcripts/" \
    ":.claude/.state/research/" ":.claude/.state/briefs/" ":.claude/.state/post-event/" \
    ":.claude/.state/inbox/" ":.claude/.state/notion-manifests/" \
    "$INPUTS/"
  local rc=$?
  # 23/24 = partial transfer (e.g. one source dir doesn't exist on the laptop yet): keep what arrived, don't fail the job.
  [[ $rc -eq 23 || $rc -eq 24 ]] && { echo "WARN: partial sync rc=$rc (a source path is missing on the laptop)"; rc=0; }
  [[ $rc -eq 0 ]] && touch "$INPUTS_SYNCED"
  return $rc
}

# YED-441: model jobs authenticate with a long-lived token (`claude setup-token`) instead of the keychain login, which
# launchd-started jobs lost on 11/13 and 11/17. Only CLAUDE_CODE_OAUTH_TOKEN (and its optional, non-secret
# CLAUDE_TOKEN_EXPIRES date) is read from .env, for the jobs that call `claude` or check its login. The value is never
# echoed or written to the log; without it the job falls back to the keychain login, as before.
load_claude_token() {
  local line k v
  [[ -f .env ]] || { echo "auth: no .env; keychain login"; return 0; }
  while IFS= read -r line || [[ -n "$line" ]]; do
    k="${line%%=*}"; v="${line#*=}"
    v="${v%\"}"; v="${v#\"}"; v="${v%\'}"; v="${v#\'}"
    case "$k" in
      CLAUDE_CODE_OAUTH_TOKEN) [[ -n "$v" ]] && export CLAUDE_CODE_OAUTH_TOKEN="$v" ;;
      CLAUDE_TOKEN_EXPIRES)    [[ -n "$v" ]] && export CLAUDE_TOKEN_EXPIRES="$v" ;;
    esac
  done < .env
  [[ -n "${CLAUDE_CODE_OAUTH_TOKEN:-}" ]] && echo "auth: long-lived token from .env" || echo "auth: no CLAUDE_CODE_OAUTH_TOKEN in .env; keychain login"
}
[[ "$JOB" == (smoke|sweep|brief|inbox|email) ]] && load_claude_token

# YED-411 step 2: one-way sync of private inputs, laptop -> mini. The laptop is the source; nothing is ever deleted.
# Lands in PRIVATE (outside every git work tree), then installs into the runner checkout only where git ignores the
# path and does not track it (refuses otherwise: exit 9, alert). The ~/Documents checkout is not writable by launchd
# (TCC), so it reads PRIVATE through links set up once by ops/mini-runner/link-private.sh: HARD links for files
# (worktree creation copies regular files but skips symlinks), a symlink for the reviews directory. --inplace keeps
# each file's inode, so the hard links stay live; a sync that replaced files would silently cut them.
PRIVATE="${ESEP_PRIVATE:-$HOME/Developer/esep-private}"
PRIVATE_FILES=(.claude/references/me-model.md .claude/references/target-companies.md
               .claude/references/inbox-denylist.md .claude/references/inbox-allowlist.md)
PRIVATE_DIRS=(.claude/.state/reviews)
safe_private_path() {   # $1 repo, $2 relative path: 0 only if git ignores it AND does not track it
  git -C "$1" check-ignore -q "$2" && ! git -C "$1" ls-files --error-unmatch "$2" >/dev/null 2>&1
}
sync_private() {
  mkdir -p "$PRIVATE"
  local srcs=() p
  for p in $PRIVATE_FILES; do srcs+=(":$p"); done
  for p in $PRIVATE_DIRS; do srcs+=(":$p/"); done
  srcs[1]="$LAPTOP${srcs[1]}"
  /opt/homebrew/bin/rsync -a --inplace --relative --exclude='.DS_Store' \
    -e "ssh -i $HOME/.ssh/esep_sync -o BatchMode=yes -o ConnectTimeout=10 -o IdentitiesOnly=yes" \
    "${srcs[@]}" "$PRIVATE/"
  local rc=$?
  [[ $rc -eq 23 || $rc -eq 24 ]] && { echo "WARN: partial private sync rc=$rc"; rc=0; }
  [[ $rc -ne 0 ]] && return $rc
  date -u +%FT%TZ > "$PRIVATE/.synced-at"
  local refused=0
  for p in $PRIVATE_FILES $PRIVATE_DIRS; do
    [[ -e "$PRIVATE/$p" ]] || continue
    if ! safe_private_path "$REAL" "$p"; then echo "REFUSED: $p is tracked or not gitignored in the runner checkout"; refused=1; continue; fi
    mkdir -p "$REAL/${p:h}"
    if [[ -d "$PRIVATE/$p" ]]; then /opt/homebrew/bin/rsync -a "$PRIVATE/$p/" "$REAL/$p/"; else cp -p "$PRIVATE/$p" "$REAL/$p"; fi
  done
  echo "private sync $([[ $refused -eq 0 ]] && echo OK || echo 'with REFUSALS'): $(find "$PRIVATE" -type f ! -name .synced-at | wc -l | tr -d ' ') files, synced $(cat "$PRIVATE/.synced-at")"
  [[ $refused -eq 0 ]] || return 9
}

# YED-411 step 4: one-way Claude memory, laptop -> mini (memory_sync.py has the rules). Uses its own key, which the
# laptop pins to `rrsync -ro <laptop memory dir>`, so it can read that folder and nothing else. No key = skip, not failure.
MEMSLUG="-Users-sameoldexpressions-Documents-GitHub-Empire-State-Events-Pipeline-Take-3"
sync_memory() {
  local key="$HOME/.ssh/esep_memory" mirror="$PRIVATE/memory-laptop"
  [[ -f "$key" ]] || { echo "memory sync SKIP: no $key yet (setup: mini-runner.md, step 4)"; return 0; }
  mkdir -p "$mirror"
  /opt/homebrew/bin/rsync -a --delete --include='*.md' --exclude='*' \
    -e "ssh -i $key -o BatchMode=yes -o ConnectTimeout=10 -o IdentitiesOnly=yes" "$LAPTOP:./" "$mirror/"
  local rc=$?
  [[ $rc -ne 0 ]] && { echo "memory sync: pull rc=$rc; mini memory left as is"; return $rc; }
  "$PY" ops/mini-runner/memory_sync.py --laptop "$mirror" \
    --target "$HOME/.claude/projects/$MEMSLUG/memory" \
    --target "$HOME/.claude/projects/-Users-sameoldexpressions-Developer-Empire-State-Events-Pipeline-Take-3/memory" \
    --baseline "$PRIVATE/memory-baseline" --inbox "$PRIVATE/memory-inbox" \
    --extra "$HOME/.claude/projects/-Users-sameoldexpressions/memory"
}

# YED-680: set NORESULT=1 when a run exits 0 without having done its work. alert.py is then told `skip`, so the run
# can't close the issue of an earlier, real failure. no_result_if <regex> sets it when the job's own log says so.
NORESULT=""
no_result_if() { [[ $RC -eq 0 ]] && grep -qE -- "$1" "$LOG" && NORESULT=1; }
case "$JOB" in
  sync)
    # One sync at a time: /freshen and the hourly launchd run can overlap. Wait up to 90 s; a lock older than
    # 15 min is stale (a killed run) and is cleared.
    LOCK="$PRIVATE/.sync.lock"; mkdir -p "$PRIVATE"
    GOT=0   # YED-563 read-out: only the run that created the lock may delete it, and no lock means no sync
    for _ in {1..30}; do mkdir "$LOCK" 2>/dev/null && { GOT=1; break; }
      [[ -n "$(find "$LOCK" -maxdepth 0 -mmin +15 2>/dev/null)" ]] && rmdir "$LOCK" 2>/dev/null; sleep 3; done
    if (( GOT )); then
      trap 'rmdir "$LOCK" 2>/dev/null' EXIT
      sync_inputs
      RC=$?
    else
      echo "sync: another sync still holds $LOCK after 90 s; skipping this run (exit 0, no alert)"
      RC=0; NORESULT=1
    fi
    if (( GOT )) && [[ $RC -ne 255 ]]; then   # no lock: skip the private and memory syncs too
      sync_private; PRC=$?; [[ $PRC -eq 255 ]] && { PRC=0; NORESULT=1; }; [[ $RC -eq 0 && $PRC -ne 0 ]] && RC=$PRC
      sync_memory;  MRC=$?; [[ $MRC -eq 255 ]] && { MRC=0; NORESULT=1; }; [[ $RC -eq 0 && $MRC -ne 0 ]] && RC=10
    fi
    (( GOT )) && { [[ $RC -eq 0 ]] && echo "sync OK${NORESULT:+ for inputs; private or memory skipped (laptop went away)}: $(find "$INPUTS" -type f | wc -l | tr -d ' ') files in $INPUTS" \
                    || { [[ $RC -eq 255 ]] && echo "sync SKIP: laptop unreachable (asleep / off Tailscale); next hour retries" \
                                           || echo "sync FAIL rc=$RC: a real error, read this log"; }; }
    ;;
  upkeep)
    # YED-673: backup first; logs are trimmed even when it fails, and either failure alerts.
    "$PY" ops/mini-runner/upkeep.py backup --upload; RC=$?
    "$PY" ops/mini-runner/upkeep.py rotate --apply || { TRC=$?; [[ $RC -eq 0 ]] && RC=$TRC; }
    ;;
  reconcile)
    # Read-only (reconcile.py writes nothing to any database). Only output: the gitignored queue file + this log.
    # Inventories come from the laptop mirror when one exists (best-effort fresh pull first), else this checkout.
    sync_inputs && echo "pre-reconcile sync OK" || echo "WARN: pre-reconcile sync failed; using last mirror"
    ROOT="$REAL"; [[ -d "$INPUTS/Event Content" ]] && ROOT="$INPUTS"
    echo "inventory root: $ROOT"
    Q=.claude/.state/reconcile-queue.json
    mkdir -p .claude/.state
    BASE=()
    [[ -f "$Q" ]] && cp "$Q" .claude/.state/reconcile-queue.prev.json && BASE=(--baseline .claude/.state/reconcile-queue.prev.json)
    $PY .claude/scripts/substrate.py reconcile --report --root "$ROOT" --queue "$Q" "${BASE[@]}"
    RC=$?
    ;;
  smoke)
    # Proves the claude -p path headless under launchd: tools limited, no MCP, no prompts (dontAsk denies anything else).
    claude -p --model sonnet --permission-mode dontAsk --strict-mcp-config --no-session-persistence \
      --settings '{"sandbox":{"enabled":false,"failIfUnavailable":false}}' \
      --allowedTools "Bash(.venv/bin/python:*)" "Bash(hostname)" "WebSearch" -- \
      "READ-ONLY smoke test. Make no writes anywhere and never display .env or any secret. Run each command below as its own separate Bash call (no chaining), report raw output, and keep going if one fails.
(a) .venv/bin/python .claude/scripts/spine_client.py --selftest   -> PASS if the last line says all guard cases pass.
(b) .venv/bin/python -c \"import sys; sys.path.insert(0,'.claude/scripts'); import spine_client as s; print(s.req('GET','/lane_registry?select=lane,active'))\"   -> PASS if it starts with (200,
(c) one WebSearch for: PostgREST horizontal filtering documentation   -> PASS if at least one result.
(d) hostname   -> PASS only if exactly esep-mini.
End with one line per check (check | PASS/FAIL | evidence), then SMOKE: ALL PASS or SMOKE: FAIL (<which>)."
    RC=$?
    # claude exits 0 whatever the checks said (YED-680): only a verdict line of its own makes this a pass.
    [[ $RC -eq 0 ]] && ! grep -qE '^[*` ]*SMOKE: ALL PASS[*`. ]*$' "$LOG" && { echo "no line says the smoke test passed"; RC=15; }
    ;;
  sweep)
    # YED-384: daily theme sweep, the first scheduled job that runs a model. Read-only: the theme-sweeper agent holds
    # WebSearch + WebFetch only; theme-sweep.sh validates every manifest and writes only under .claude/.state/sweeps/.
    sync_inputs && echo "pre-sweep sync OK" || echo "WARN: pre-sweep sync failed; using last mirror"
    INPUTS_ROOT="$INPUTS" PY="$PY" zsh ops/mini-runner/theme-sweep.sh
    RC=$?
    ;;
  inbox)
    # YED-530 / ADR-17: event-day inbox refresh. launchd wakes it hourly 09:05-18:05; inbox_refresh.py `due` decides
    # whether a checkpoint (11:00, start - 2h) is ready, so most wakes do nothing. Watch cards come from the laptop's
    # .claude/.state/inbox via the read-only mirror; watermark and seen ids live in this checkout. The Gmail connector
    # is turned on only for the reader and header runs inside inbox-refresh.sh (this script turns connectors off).
    sync_inputs && echo "pre-inbox sync OK" || echo "WARN: pre-inbox sync failed; using last mirror"
    INBOX_WATCH_DIR="$INPUTS/.claude/.state/inbox" INBOX_MANIFEST_DIR="$INPUTS/.claude/.state/notion-manifests" \
      PY="$PY" zsh ops/mini-runner/inbox-refresh.sh
    RC=$?
    [[ $RC -eq 20 ]] && { RC=0; NORESULT=1; }   # 20 = no checkpoint was due, so nothing ran
    ;;
  email)
    # YED-571 / ADR-18, delivery v2 YED-584 / ADR-19: email channel (hiring + information). launchd wakes it every 30
    # min 06:30-19:30; email_channel.py decides the mode (06:30 / 12:00 / 17:00 digest batches, else a code-only poll).
    # Gmail is read with the read-only token in $ESEP_PRIVATE (gmail_auth.py), never through a connector; the Slack
    # bot token and slack.json live there too. The reader run holds no tools. Hiring -> HubSpot tasks, news -> Slack DM.
    # Watch cards (event topics for calendar weighting) come from the laptop mirror, like the inbox job.
    sync_inputs >/dev/null 2>&1 && echo "pre-email sync OK" || echo "WARN: pre-email sync failed; using last mirror"
    INBOX_WATCH_DIR="$INPUTS/.claude/.state/inbox" ESEP_PRIVATE="$PRIVATE" PY="$PY" zsh ops/mini-runner/email-channel.sh auto
    RC=$?
    no_result_if "^EMAIL: nothing to read"   # an idle poll doesn't show that the reader works again
    ;;
  email-heartbeat)
    # YED-571: alerts when no email run has landed for 2 hours inside 07:00-19:30 ET. Runs from its own plist, so a
    # dead email job can't silence its own alarm. No model, no Gmail call; reads the cursor file only.
    "$PY" .claude/scripts/email_channel.py heartbeat
    RC=$?
    ;;
  gate-watch)
    # YED-561: Slack DM when a factory-gate run never starts (startup_failure) or an open PR has no factory-verdict
    # 20 min after its last push. Public GitHub reads only, no model, no repo writes. Each finding alerts once
    # (state file below). Exit 12 = GitHub unreadable, which alerts through alert.py like any failed job.
    "$PY" ops/mini-runner/gate_watch.py check --state "$HOME/Library/Logs/esep-runner/.gate-watch.json"
    RC=$?
    # YED-673: same 15-minute wake, separate question: did every scheduled job run, and finish? Local files only, so it
    # still works when GitHub doesn't. It alerts under its own name, so a gate failure earlier in the day can't use up
    # its one alert, and the job's exit code stays the gate's.
    "$PY" ops/mini-runner/missed_runs.py check --state "$HOME/Library/Logs/esep-runner/.missed-runs.json"
    "$PY" ops/mini-runner/alert.py job missed-runs $? "$LOG"
    ;;
  factory-digest)
    # YED-564: the factory's 05:30 Slack DM (alex-factory factory_report.py digest): the session status block's
    # report plus the last 24 h from runs.sqlite. No model, no repo writes; SLACK_WEBHOOK_URL and LINEAR_API_KEY are
    # read by the script itself. Uses the alex-factory clone the build-dispatch job keeps fresh.
    AF="$HOME/Developer/alex-factory"
    if [[ ! -f "$AF/factory/factory_report.py" ]]; then
      echo "FAIL: no $AF/factory/factory_report.py (build-dispatch clones it on its first run)"; RC=13
    else
      git -C "$AF" pull --ff-only -q origin core-v0 || echo "WARN: alex-factory pull failed"
      ESEP_PRIVATE="$PRIVATE" /usr/bin/python3 "$AF/factory/factory_report.py" digest \
        --out "$REAL/.claude/.state/sweeps/factory-$(date +%F).json"
      RC=$?
    fi
    ;;
  export)
    # YED-384 plan B3: incremental Notion export of brief bodies from the last run's cursor. Read-only against Notion
    # (notion_export.py only GETs); writes only the gitignored OUT folder and notion-export.watermark.json.
    # No model, no database writes. The first run on a machine has no watermark, so it backfills once.
    # OUT is one stable folder refreshed in place (one subfolder per event), NOT the script's default .state/briefs/:
    # reconcile reads that directory as post-event briefs, so ~170 exported bodies there would skew its report.
    WM=.claude/.state/notion-export.watermark.json
    OUT="${NOTION_EXPORT_OUT:-.claude/.state/notion-export-live}"
    echo "out: $OUT"
    if [[ -f "$WM" ]]; then
      MODE=incremental
      "$PY" -c 'import json,sys; w=json.load(open(sys.argv[1])); print("cursor: since=%s advanced=%s retry=%d" % (w.get("since"), w.get("advanced"), len(w.get("failed") or [])))' "$WM"
    else
      MODE=backfill; echo "no watermark yet: this run is a one-time backfill"
    fi
    # NOTION_TOKEN goes from this checkout's .env into the exporter's environment only; it is never echoed or exported
    # into this shell. Missing key = exit 7 (alerts), not a silent skip.
    "$PY" - "$MODE" "$OUT" <<'PYEOF'
import os, sys
key = None
try:
    for line in open(".env", encoding="utf-8"):
        k, _, v = line.strip().partition("=")
        if k == "NOTION_TOKEN":
            key = v.strip().strip('"').strip("'") or None
except OSError:
    pass
if not key:
    print("FAIL: no NOTION_TOKEN in the runner checkout's .env (add the Notion integration token there; launchd reads no shell profile)")
    sys.exit(7)
py = os.path.abspath(".venv/bin/python")
os.execve(py, [py, ".claude/scripts/notion_export.py", sys.argv[1], "--out", sys.argv[2]], dict(os.environ, NOTION_TOKEN=key))
PYEOF
    RC=$?
    # notion_export exits 0 even when single pages fail (it counts them and holds the cursor). Surface a held cursor
    # as a failure so the alert fires; the held pages are retried first on the next run.
    if [[ $RC -eq 0 && -f "$WM" ]] && ! "$PY" -c 'import json,sys; sys.exit(0 if json.load(open(sys.argv[1])).get("advanced") else 1)' "$WM"; then
      echo "export: some pages failed; cursor held, they retry first next run"; RC=8
    fi
    ;;
  brief)
    # YED-384: Monday Market Brief for the current ISO week. Deterministic (market_brief.py is the whole render step
    # of /market-brief; no model). GET-only spine reads through spine_client; writes only the gitignored
    # .claude/.state/market-briefs/market-brief-<week>.md. No Notion publish, no spine writes.
    # YED-442: a failed sync still ships the brief (exit unchanged), but the brief itself says its inputs may be stale.
    STALE=()
    if sync_inputs; then echo "pre-brief sync OK"; else
      echo "WARN: pre-brief sync failed; using last mirror"
      STALE=(--sync-failed-at "$(date -u +%FT%TZ)")
      [[ -f "$INPUTS_SYNCED" ]] && STALE+=(--mirror-from "$(date -u -r "$INPUTS_SYNCED" +%FT%TZ)")
    fi
    ROOT="$REAL"; [[ -d "$INPUTS/Event Content" ]] && ROOT="$INPUTS"
    WEEK="${BRIEF_WEEK:-$(date +%G-W%V)}"
    echo "week: $WEEK · inventory root: $ROOT"
    # market_brief reads a flat directory of RAW manifests and re-validates each strictly (the normalized *.valid.json
    # carries extra keys and is rejected). Sweeps live in .claude/.state/sweeps/<date>/: link the last 14 days' raw
    # ones; the script drops invalid ones and keeps those whose window overlaps the read week or the week before.
    SW="$(mktemp -d)"
    for f in .claude/.state/sweeps/*/*.raw.json(N.mw-2); do ln -s "$PWD/$f" "$SW/${${f:h}:t}-${f:t}"; done
    echo "sweep manifests linked: $(ls "$SW" | wc -l | tr -d ' ')"
    "$PY" .claude/scripts/market_brief.py --week "$WEEK" --root "$ROOT" --sweeps "$SW" "${STALE[@]}"
    RC=$?
    rm -rf "$SW"
    ;;
  parity)
    # YED-411 step 6: daily read-only laptop <-> mini parity check (parity_check.py has the rules). Compares and reports;
    # never syncs or fixes. Exit 11 on any FAIL, which alerts. Writes esep-private/parity.json for /freshen.
    "$PY" ops/mini-runner/parity_check.py
    RC=$?
    no_result_if "^(private|memory) +SKIP"   # the laptop was asleep or a key is missing: those checks didn't run
    ;;
  build-dispatch)
    # YED-564 (M3): the factory dispatcher. Picks up Linear issues labelled factory:build, runs the read-only builder as
    # the unprivileged user claugemdex (sudoers rule; the wrapper is root-owned in /usr/local/factory), and opens a PR as
    # alexyedi-agent. All of that is alex-factory's factory_dispatch.py; this job only schedules it.
    # Code: its own clone of alex-factory on core-v0 (a public repo, and launchd can't read ~/Documents under TCC),
    # fast-forwarded every run, so it runs exactly what Alex merged there. Secrets: esep-private/factory-builder.env,
    # read by the dispatcher itself, never by this script. State: esep-private/factory/ (runs.sqlite, lock, STOP).
    # Stop switch: touch ~/Developer/esep-private/factory/STOP. One tick at a time (the dispatcher holds a flock).
    AF="$HOME/Developer/alex-factory"
    if [[ ! -d "$AF/.git" ]]; then
      git clone -q --branch core-v0 https://github.com/AlexYedi/alex-factory.git "$AF" || { echo "FAIL: clone alex-factory"; RC=13; }
    fi
    if [[ -z "${RC:-}" ]]; then
      AFB="$(git -C "$AF" branch --show-current)"
      if [[ "$AFB" != "core-v0" ]]; then echo "FAIL: $AF is on '$AFB', not core-v0; refusing to run"; RC=3
      else
        git -C "$AF" pull --ff-only -q origin core-v0 || echo "WARN: alex-factory pull failed; running on $(git -C "$AF" log -1 --format=%h)"
        echo "alex-factory $(git -C "$AF" log -1 --format='%h %s')"
        ESEP_PRIVATE="$PRIVATE" /usr/bin/python3 "$AF/factory/factory_dispatch.py" tick
        RC=$?
        no_result_if "^factory-dispatch: STOP file present"
        no_result_if "^factory-dispatch: another tick is running"
        # Exit 12 = GitHub or Linear gave no clear answer this tick; the dispatcher retries next tick and escalates a
        # stuck run to needs-human on its own. One blip is not worth an alert: alert only after 3 in a row (30 min).
        STREAK="$PRIVATE/factory/.retry-streak"
        if [[ $RC -eq 12 ]]; then
          N=$(( $(cat "$STREAK" 2>/dev/null || echo 0) + 1 )); echo $N > "$STREAK"
          (( N < 3 )) && { echo "build-dispatch: retry $N in a row; alerting at 3"; RC=0; NORESULT=1; }
        else
          rm -f "$STREAK"
        fi
      fi
    fi
    ;;
  *)
    echo "FAIL: unknown job '$JOB' (known: sync, reconcile, smoke, sweep, inbox, email, email-heartbeat, gate-watch, build-dispatch, factory-digest, export, brief, parity)"; RC=64 ;;
esac
echo "== $JOB end $(date -u +%FT%TZ) exit=$RC"
# Failure alert (Linear issue when LINEAR_API_KEY is in .env, plus Slack, a notification and ALERTS.txt; once per job
# per day); a success closes the issue again. Then a login check after every model job. alert.py never changes the exit code.
RESULT=$RC; [[ $RC -eq 0 && -n "$NORESULT" ]] && RESULT=skip
# Exit 14 = the job finished but a step failed (YED-700). That alerts as "<job>-steps", so a small failure early in the day
# can't use up the one daily alert of a real one, and it neither opens nor closes the job's own issue.
if [[ "$JOB" == (inbox|email) && $RESULT == (0|14) ]]; then
  # A plain email poll skips the digest-run steps, so only a clean catch-up (daily, 06:30) shows that they work again.
  [[ $RC -eq 14 || "$JOB" == inbox ]] || grep -q '^EMAIL: done (catchup)' "$LOG" && \
    "$PY" ops/mini-runner/alert.py job "$JOB-steps" "$RESULT" "$LOG"
  [[ $RC -eq 14 ]] && RESULT=skip
fi
"$PY" ops/mini-runner/alert.py job "$JOB" "$RESULT" "$LOG"
# brief runs no model, but it is the one job sure to run every Monday: a weekly early warning before sweeps start failing.
[[ "$JOB" == (sweep|smoke|brief|inbox|email) ]] && "$PY" ops/mini-runner/alert.py login
exit $RC
