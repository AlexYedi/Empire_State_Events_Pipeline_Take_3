#!/bin/zsh
# Event-day inbox refresh (YED-530, ADR-17). Called by run-job.sh `inbox` on the mini (hourly; `due` decides), or by
# hand from any checkout:  zsh ops/mini-runner/inbox-refresh.sh <slug> [checkpoint]
#
# Isolation (tested 2026-12-01): every run takes --setting-sources project, so the allow rules in the user and local
# settings files (which pre-approve Notion and Linear writes) never apply; --permission-mode dontAsk then denies any
# tool not in that run's --allowedTools. --strict-mcp-config would also drop the claude.ai Gmail connector, so the
# Gmail runs rely on the two flags above instead; the web and no-tool runs use it as well. Gmail runs keep the built-in
# ToolSearch: connector tools are deferred and load only through it (2026-12-01 replay: without it, a header run
# never saw get_message). ToolSearch loads tool schemas; it reads and writes nothing.
# Every model step is its own headless run with the smallest tool set that does the job, and every output goes to a
# file that .claude/scripts/inbox_refresh.py checks before the next step reads it:
#   triage + read   inbox-reader      Gmail search/get_thread ONLY (no built-ins, no project MCP, no web)
#   headers         haiku, no agent   Gmail get_message ONLY; code parses the RAW headers, the model's reply is ignored
#   resolve         newsletter-resolver  WebSearch/WebFetch ONLY; sees title + publisher, never the email
#   extract         sonnet, no tools  quotes the PAGE text code fetched; code checks each quote verbatim
#   write           notion-writer     the validated payload only (the one sanctioned writer, invariant 5)
# Email text is never echoed into this log; only counts are.
# A failed step doesn't stop the later ones, but the run then exits 14 and names it (YED-700). run_meta.py records the
# model and cost of every model step, including those of a run that stops early.
set -u
PY="${PY:-.venv/bin/python}"
IR=".claude/scripts/inbox_refresh.py"
BUDGET="${INBOX_BUDGET_USD:-3}"
# Wall-clock limits per model run (YED-694). The slowest on the laptop: 61 s (resolver), 11 s for the others; the writer
# has no measured run. Exit 124 = limit reached, and the step is named as failed. Re-set them from the mini's first runs.
LIMITED=(/usr/bin/python3 ops/mini-runner/run_limited.py "${INBOX_LIMIT_S:-300}")   # never $PY: see run_limited.py
WRITE_LIMITED=(/usr/bin/python3 ops/mini-runner/run_limited.py "${INBOX_WRITE_LIMIT_S:-600}")
GMAIL_READ=(mcp__claude_ai_Gmail__search_threads mcp__claude_ai_Gmail__get_thread)
NO_GMAIL_WRITES=(mcp__claude_ai_Gmail__create_draft mcp__claude_ai_Gmail__update_draft mcp__claude_ai_Gmail__label_message
  mcp__claude_ai_Gmail__label_thread mcp__claude_ai_Gmail__unlabel_message mcp__claude_ai_Gmail__unlabel_thread
  mcp__claude_ai_Gmail__create_label mcp__claude_ai_Gmail__update_label mcp__claude_ai_Gmail__update_message_labels
  mcp__claude_ai_Gmail__download_gmail_attachment mcp__claude_ai_Gmail__untrash_message mcp__claude_ai_Gmail__untrash_thread)

# failed <step> <code>: report a failed model step. Returns 1 at a time limit (124): what stops one step stops the next, so
# the run ends there, before `finish`: the mail isn't marked as seen and the checkpoint is due again next hour.
STOP=""
failed() {
  [[ $2 -ne 124 ]] && { echo "   $1 exit $2"; FAILED+=("${1%% *}"); return 0; }
  echo "   $1 stopped at its time limit; its .stderr file is in the run folder"; FAILED+=("${1%% *} (time limit)")
  [[ "$1" == notion-writer ]] && return 0   # the last model step: its read-back and `finish` still run
  ALL+=("$SLUG (${1%% *}: time limit)"); STOP=1
  return 1
}

ALL=()   # every event with failed steps, for the last line of a scheduled run
run_one() {   # run_one <slug> <checkpoint>
  local SLUG="$1" CP="$2" RUN T M RC
  local -a FAILED=() OUTS=()   # failed steps; model output files this run wrote (a resumed run dir also holds older ones)
  # INBOX_RESUME=<run dir>: redo the steps from the header fetch on an existing run (triage and reads are kept).
  RUN="${INBOX_RESUME:-.claude/.state/inbox/$SLUG/$(date -u +%Y%m%dT%H%M%SZ)-$CP}"
  mkdir -p "$RUN"
  {
  echo "-- $SLUG · $CP -> $RUN${INBOX_RESUME:+ (resume from headers)}"
  [[ -n "${INBOX_RESUME:-}" ]] || "$PY" "$IR" plan --slug "$SLUG" --run "$RUN" --checkpoint "$CP" || return 5

  # Gmail is a claude.ai connector; only the reader and header runs turn connectors on (run-job.sh turns them off).
  gmail_run() {   # gmail_run <out.jsonl> <prompt file> <claude args...>
    local out="$1" prompt="$2"; shift 2
    OUTS+=("$out")
    ENABLE_CLAUDEAI_MCP_SERVERS=true MAX_MCP_OUTPUT_TOKENS=60000 "${LIMITED[@]}" claude -p "$@" --tools ToolSearch --setting-sources project \
      --permission-mode dontAsk --no-session-persistence --disallowedTools "${NO_GMAIL_WRITES[@]}" \
      --max-budget-usd "$BUDGET" --output-format stream-json --verbose -- "$(cat "$prompt")" < /dev/null > "$out" 2> "$out.stderr"
  }
  if [[ -z "${INBOX_RESUME:-}" ]]; then
  gmail_run "$RUN/triage.stream.jsonl" "$RUN/triage.prompt.txt" --agent inbox-reader --model sonnet \
    --allowedTools "${GMAIL_READ[@]}" || failed "triage" $? || return 14
  T=($("$PY" "$IR" candidates --run "$RUN")) || return 6
  else T=(); fi
  for tid in $T; do
    gmail_run "$RUN/read-$tid.stream.jsonl" "$RUN/read-$tid.prompt.txt" --agent inbox-reader --model sonnet \
      --allowedTools "${GMAIL_READ[@]}" || failed "read $tid" $? || return 14
  done
  M=($("$PY" "$IR" hits --run "$RUN")) || return 7
  for mid in $M; do
    # Session persistence stays ON here: a RAW message over the tool-output limit is saved to a file under the
    # session, and the parser follows that path. The model sees at most a stub; its reply is never read.
    OUTS+=("$RUN/headers-$mid.stream.jsonl")
    ENABLE_CLAUDEAI_MCP_SERVERS=true "${LIMITED[@]}" claude -p --model haiku --tools ToolSearch --setting-sources project --permission-mode dontAsk \
      --allowedTools mcp__claude_ai_Gmail__get_message --disallowedTools "${NO_GMAIL_WRITES[@]}" \
      --max-budget-usd 1 --output-format stream-json --verbose -- "$(cat "$RUN/headers-$mid.prompt.txt")" \
      < /dev/null > "$RUN/headers-$mid.stream.jsonl" 2> "$RUN/headers-$mid.stderr" || failed "headers $mid" $? || return 14
  done
  "$PY" "$IR" gate --run "$RUN" || return 8
  OUTS+=("$RUN/resolve.stream.jsonl")
  ENABLE_CLAUDEAI_MCP_SERVERS=false "${LIMITED[@]}" claude -p --agent newsletter-resolver --model sonnet --tools WebSearch,WebFetch \
    --strict-mcp-config --setting-sources project --permission-mode dontAsk --allowedTools WebSearch WebFetch \
    --no-session-persistence \
    --max-budget-usd "$BUDGET" --output-format stream-json --verbose -- "$(cat "$RUN/resolve.prompt.txt")" \
    < /dev/null > "$RUN/resolve.stream.jsonl" 2> "$RUN/resolve.stderr" || failed "resolver" $? || return 14
  "$PY" "$IR" verify --run "$RUN"; RC=$?   # 10 = no page to extract, not a failure
  [[ $RC -ne 0 && $RC -ne 10 ]] && { echo "   verify exit $RC"; FAILED+=(verify); }
  if [[ $RC -eq 0 ]]; then
    OUTS+=("$RUN/extract.stream.jsonl")
    ENABLE_CLAUDEAI_MCP_SERVERS=false "${LIMITED[@]}" claude -p --model sonnet --tools "" --strict-mcp-config --setting-sources project \
      --permission-mode dontAsk \
      --no-session-persistence --max-budget-usd 1 --output-format stream-json --verbose \
      -- "$(cat "$RUN/extract.prompt.txt")" < /dev/null > "$RUN/extract.stream.jsonl" 2> "$RUN/extract.stderr" || failed "extract" $? || return 14
  fi
  local MAN="${INBOX_MANIFEST_DIR:-.claude/.state/notion-manifests}/$SLUG.json"
  "$PY" "$IR" box --run "$RUN" --manifest "$MAN"; RC=$?   # 10 = nothing new, not a failure
  [[ $RC -ne 0 && $RC -ne 10 ]] && { echo "   box exit $RC"; FAILED+=(box); }
  if [[ $RC -eq 0 && -f "$RUN/payload.json" && "${INBOX_WRITE:-1}" == "1" ]]; then
    if "$PY" .claude/scripts/notion_payload.py "$RUN/payload.json"; then
      OUTS+=("$RUN/write.json")
      "${WRITE_LIMITED[@]}" claude -p --agent notion-writer --setting-sources project --permission-mode dontAsk --no-session-persistence \
        --max-budget-usd 2 \
        --allowedTools mcp__notion__notion-fetch mcp__notion__notion-search mcp__notion__notion-update-page Read Write \
        --output-format json -- "Execute the payload at $RUN/payload.json exactly as specified; return your table." \
        < /dev/null > "$RUN/write.json" 2> "$RUN/write.stderr" || failed notion-writer $?
      # Also after a failed or stopped writer: it may have written part of the payload, and this says which part.
      "$PY" .claude/scripts/notion_readback.py "$RUN/payload.json" > "$RUN/readback.txt" 2>&1 \
        && echo "   readback: $(tail -1 "$RUN/readback.txt")" \
        || { echo "   readback exit $? (details in $RUN/readback.txt)"; FAILED+=(readback); }
    else
      echo "   payload INVALID; nothing written"; FAILED+=(payload)
    fi
  fi
  "$PY" "$IR" finish --run "$RUN"; RC=$?
  if (( ${#FAILED} )); then
    echo "   finished with failures: ${(j:, :)${(@u)FAILED}}"
    ALL+=("$SLUG (${(j:, :)${(@u)FAILED}})")
    [[ $RC -eq 0 ]] && RC=14
  fi
  return $RC
  } always {   # also on the early returns above; doesn't change the exit code
    "$PY" ops/mini-runner/run_meta.py inbox "$SLUG/${RUN:t}" "${OUTS[@]}"
  }
}

if [[ $# -ge 1 ]]; then
  run_one "$1" "${2:-manual}"
  exit $?
fi
FAILS=0 RUNS=0 CODE=0
DUE="$("$PY" "$IR" due)" || { echo "INBOX: the due check itself failed"; exit 9; }
for LINE in ${(f)DUE}; do
  RUNS=$((RUNS+1))
  run_one "${LINE%%$'\t'*}" "${LINE#*$'\t'}" || { C=$?; FAILS=$((FAILS+1)); [[ $C -ne 14 || $CODE -eq 0 ]] && CODE=$C; }   # a harder code wins over 14
  [[ -n "$STOP" ]] && break   # the other events stay due
done
echo "INBOX: done, $RUNS due, $FAILS failed"
(( ${#ALL} )) && echo "   finished with failures: ${(j:; :)ALL}"   # again at the end: alert.py sends only the last lines
[[ $RUNS -eq 0 ]] && exit 20   # nothing was due: run-job.sh reports no result instead of a success (YED-680)
exit $CODE
