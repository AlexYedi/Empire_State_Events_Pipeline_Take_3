#!/usr/bin/env bash
# UserPromptSubmit hook (YED-357): print the skill index so it sits next to the prompt.
# What it buys, and how that was measured: the end of .claude/references/skill-index.md.
# Never blocks: always exits 0 and prints nothing if the index file is missing.
# Headless runs (`claude -p`: the mini's jobs, agents, the council) get nothing, so job prompts
# stay as written. SKILL_INDEX=on forces it (the eval uses this); SKILL_INDEX=off silences it.
case "${SKILL_INDEX:-}" in
  off) exit 0 ;;
  on) ;;
  *) case "${CLAUDE_CODE_ENTRYPOINT:-}" in sdk-*|*github-action*) exit 0 ;; esac ;;
esac
f="${CLAUDE_PROJECT_DIR:-$(pwd)}/.claude/references/skill-index.md"
[ -f "$f" ] && sed -n '/<!-- index:start -->/,/<!-- index:end -->/p' "$f" | grep -v '^<!--'
exit 0
