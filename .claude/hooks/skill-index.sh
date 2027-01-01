#!/usr/bin/env bash
# UserPromptSubmit hook (YED-357): print the skill index so it sits next to the prompt.
# Measured 1 Jan 2027 (skill_routing_eval.py): late in long sessions the right skill loaded on
# 7/18 prompts without this, 10/18 with the index in the system prompt, 18/18 with it next to
# the prompt. On 36 held-out prompts: 22/28 without, 28/28 with; 8/8 negatives both ways.
# Never blocks: always exits 0 and prints nothing if the index file is missing.
# Headless runs (`claude -p`: the mini's jobs, agents, the council) get nothing, so job prompts
# stay as written. SKILL_INDEX=on forces it (the eval uses this); SKILL_INDEX=off silences it.
case "${SKILL_INDEX:-}" in
  off) exit 0 ;;
  on) ;;
  *) [ "${CLAUDE_CODE_ENTRYPOINT:-}" = "sdk-cli" ] && exit 0 ;;
esac
f="${CLAUDE_PROJECT_DIR:-$(pwd)}/.claude/references/skill-index.md"
[ -f "$f" ] && sed -n '/<!-- index:start -->/,/<!-- index:end -->/p' "$f" | grep -v '^<!--'
exit 0
