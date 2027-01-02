#!/usr/bin/env bash
# Stop hook — build-session telemetry emitter (YED-88 · PRD US-2)
#
# Contract-first, lean foundation (decided 2026-06-26: defer the OTEL collector + Langfuse platform):
#   1. ALWAYS append an authoritative `build_session` record to
#      .claude/.state/telemetry/build-sessions/<session_id>.jsonl (source of truth; survives any
#      backend change). Sharded per session 2026-09-12 (YED-159); moved to this GITIGNORED location
#      2026-09-28 (YED-229) — appending to a TRACKED file every turn meant every branch switch needed
#      a "telemetry churn" commit. The pre-shard single file build-sessions.jsonl and the pre-YED-229
#      tracked shards under .claude/artifacts/build-sessions/ are frozen history; readers
#      (build_journal.py) read both the frozen tracked history and the live gitignored shards.
#   2. PROJECT to PostHog /capture/ ONLY if $POSTHOG_PROJECT_TOKEN is set (derived, swappable adapter).
#
# Content-gated by construction: emits metadata + counts ONLY — never prompt/tool-input/output bodies (YED-81).
# Contract: .claude/references/build-session-contract.md (v3 — adds the subagent_dispatch record; build_session shape unchanged).
# The telemetry half is silent. ran_line.py (YED-681) prints one `systemMessage` line for Alex saying which agents
# and council seats ran; it is silent on turns with none of them, and it never blocks.

set -uo pipefail
[ -n "${SKILL_ROUTING_EVAL:-}" ] && exit 0   # eval sessions are not build sessions (YED-357)
cd "${CLAUDE_PROJECT_DIR:-$(pwd)}" || exit 0

# Load project .env (where POSTHOG_PROJECT_TOKEN lives) if the key isn't already in the environment.
# A .env is not auto-loaded into a hook's process, so source it here. All non-assignment lines in
# .env are `#` comments, so this is safe; guarded so it never aborts the hook.
if [ -z "${POSTHOG_PROJECT_TOKEN:-}" ] && [ -f ".env" ]; then
  set -a; . ./.env 2>/dev/null || true; set +a
fi

INPUT=$(cat)
SESSION_ID=$(echo "$INPUT" | jq -r '.session_id // empty' 2>/dev/null)
[ -z "$SESSION_ID" ] && exit 0

# The line for Alex: built by code from the transcript and the council run folder. Runs before the telemetry, so a
# telemetry failure cannot hide it; if it cannot be built, it says so.
ran_line() {
  printf '%s' "$INPUT" | python3 .claude/scripts/ran_line.py "$@" 2>/dev/null \
    || printf '%s\n' '{"systemMessage":"ran: unknown (the line could not be built)"}'
}

# Disable override (settings.local.json)
SETTINGS_LOCAL=".claude/settings.local.json"
if [ -f "$SETTINGS_LOCAL" ]; then
  if jq -e '.hooks.disable | index("build-session-emit")' "$SETTINGS_LOCAL" >/dev/null 2>&1; then
    ran_line --recorder-off
    exit 0
  fi
fi
ran_line

CONTRACT_VERSION="3"
TRANSCRIPT=$(echo "$INPUT" | jq -r '.transcript_path // empty' 2>/dev/null)
CWD=$(echo "$INPUT" | jq -r '.cwd // empty' 2>/dev/null)
PROJECT=$(basename "${CWD:-${CLAUDE_PROJECT_DIR:-$(pwd)}}")
ENDED_AT=$(date -u +%Y-%m-%dT%H:%M:%SZ)
RUN_VERSION=$(git rev-parse --short HEAD 2>/dev/null || echo "nogit")

# --- transcript-derived metrics (content-gated = counts only; validated vs a real transcript 2026-06-26) ---
# Token note: summing input_tokens across turns is MEANINGLESS (omits cache + re-counts growing context),
# so we capture honest signals only: output_tokens (sum = total generated) + peak_context_tokens
# (last turn's input+cache_read ≈ peak context). Precise cost is the deferred OTEL path.
TOOL_USES=0; ASSISTANT_MSGS=0; USER_PROMPTS=0; OUTPUT_TOKENS=0; PEAK_CONTEXT=0; STARTED_AT=""; BUILD_TOUCHED=false; TOOLS_USED="[]"
if [ -n "$TRANSCRIPT" ] && [ -f "$TRANSCRIPT" ]; then
  TOOL_USES=$(jq -s '[.[]? | (.message.content // []) | .[]? | select(.type=="tool_use")] | length' "$TRANSCRIPT" 2>/dev/null || echo 0)
  TOOLS_USED=$(jq -cs '[.[]? | (.message.content // []) | .[]? | select(.type=="tool_use") | .name] | unique' "$TRANSCRIPT" 2>/dev/null || echo "[]")
  ASSISTANT_MSGS=$(jq -s '[.[]? | select(.type=="assistant")] | length' "$TRANSCRIPT" 2>/dev/null || echo 0)
  USER_PROMPTS=$(jq -s '[.[]? | select(.type=="user") | .message.content | if type=="string" then 1 elif (any(.[]?; .type=="text")) then 1 else empty end] | length' "$TRANSCRIPT" 2>/dev/null || echo 0)
  OUTPUT_TOKENS=$(jq -s '[.[]? | .message.usage.output_tokens // empty] | add // 0' "$TRANSCRIPT" 2>/dev/null || echo 0)
  PEAK_CONTEXT=$(jq -s '[.[]? | .message.usage | select(.) | (.input_tokens // 0) + (.cache_read_input_tokens // 0)] | last // 0' "$TRANSCRIPT" 2>/dev/null || echo 0)
  STARTED_AT=$(jq -rs '[.[]? | .timestamp // empty] | first // ""' "$TRANSCRIPT" 2>/dev/null || echo "")
  if jq -es 'any(.[]?; (.message.content // []) | .[]? | select(.type=="tool_use" and (.name=="Edit" or .name=="Write")) | ((.input.file_path // "") | test("\\.claude/(skills|agents|commands|hooks)")))' "$TRANSCRIPT" >/dev/null 2>&1; then
    BUILD_TOUCHED=true
  fi
fi

# Defensive defaults (guard against empty → invalid JSON)
[ -z "${TOOL_USES//[0-9]/}" ] || TOOL_USES=0
[ -z "${ASSISTANT_MSGS//[0-9]/}" ] || ASSISTANT_MSGS=0
[ -z "${USER_PROMPTS//[0-9]/}" ] || USER_PROMPTS=0
[ -z "${OUTPUT_TOKENS//[0-9]/}" ] || OUTPUT_TOKENS=0
[ -z "${PEAK_CONTEXT//[0-9]/}" ] || PEAK_CONTEXT=0
echo "$TOOLS_USED" | jq -e . >/dev/null 2>&1 || TOOLS_USED="[]"

# --- build the authoritative record (content-gated) ---
RECORD=$(jq -nc \
  --arg sid "$SESSION_ID" --arg cv "$CONTRACT_VERSION" --arg rv "$RUN_VERSION" \
  --arg proj "$PROJECT" --arg started "$STARTED_AT" --arg ended "$ENDED_AT" \
  --argjson tool_uses "$TOOL_USES" --argjson amsgs "$ASSISTANT_MSGS" --argjson uprompts "$USER_PROMPTS" \
  --argjson otok "$OUTPUT_TOKENS" --argjson peak "$PEAK_CONTEXT" \
  --argjson tools "$TOOLS_USED" --argjson touched "$BUILD_TOUCHED" \
  '{event:"build_session", contract_version:$cv, session_id:$sid, run_version:$rv, project:$proj,
    started_at:$started, ended_at:$ended, tool_uses:$tool_uses, assistant_messages:$amsgs,
    user_prompts:$uprompts, output_tokens:$otok, peak_context_tokens:$peak,
    tools_used:$tools, build_dir_touched:$touched}' 2>/dev/null) || exit 0

[ -z "$RECORD" ] && exit 0

# --- 1. authoritative append-only record (always) ---
# Sharded per session since 2026-09-12 (YED-159): one file per session_id under build-sessions/.
# Moved to a GITIGNORED directory 2026-09-28 (YED-229): the tracked single file (build-sessions.jsonl)
# and later the tracked shards were each in turn "the one guaranteed merge conflict and N churn
# commits/month" — sharding fixed the conflicts but not the churn (every Stop still dirtied a tracked
# file). Writing under .claude/.state/ (already gitignored) removes the churn entirely: nothing here
# is committed, so nothing here needs reconciling across branches/worktrees. Readers read legacy
# tracked history (single file + old shards) + these live shards.
SHARD_ID=$(printf '%s' "$SESSION_ID" | tr -c 'A-Za-z0-9._-' '_')
mkdir -p .claude/.state/telemetry/build-sessions
printf '%s\n' "$RECORD" >> ".claude/.state/telemetry/build-sessions/${SHARD_ID}.jsonl"

# --- 1b. dispatch record (contract v3, YED-259): one metadata row per subagent dispatch ---
# Rebuilt from the transcript on every Stop (idempotent; background agents settle on a later Stop).
# Local only, never projected to PostHog. Never blocks: the script swallows its own errors.
if [ -n "$TRANSCRIPT" ] && [ -f "$TRANSCRIPT" ] && command -v python3 >/dev/null 2>&1; then
  python3 .claude/scripts/dispatch_record.py "$TRANSCRIPT" "$SESSION_ID" .claude/.state/telemetry/dispatches >/dev/null 2>&1 || true
fi

# --- 2. PostHog projection (derived; only if key present) ---
if [ -n "${POSTHOG_PROJECT_TOKEN:-}" ]; then
  PAYLOAD=$(echo "$RECORD" | jq -c \
    --arg k "$POSTHOG_PROJECT_TOKEN" --arg did "alex-${PROJECT}" --arg ts "$ENDED_AT" \
    '{api_key:$k, event:"build_session", distinct_id:$did, timestamp:$ts, properties:.}')
  curl -sf --max-time 5 -X POST "${POSTHOG_HOST:-https://us.i.posthog.com}/capture/" \
    -H "Content-Type: application/json" -d "$PAYLOAD" >/dev/null 2>&1 || true
fi

exit 0
