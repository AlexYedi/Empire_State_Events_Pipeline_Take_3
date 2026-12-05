#!/bin/zsh
# Email channel, slice one (YED-571, ADR-18). Called by run-job.sh `email` on the mini (launchd: 06:30, every 30 min,
# 17:30), or by hand:  zsh ops/mini-runner/email-channel.sh [auto|poll|catchup|closeout]
#
# The fetch is code only (email_channel.py, read-only Gmail token, no model). The ONE model step is the reader:
#   reader   email-triager, sonnet, --tools "" (no tools at all), no MCP (--strict-mcp-config, and run-job.sh turns
#            claude.ai connectors off), project settings only, dontAsk. Prompt on stdin; output = one JSON manifest
#            that email_channel.py `check` validates before anything is written.
# Every write happens in email_channel.py (the parent): private email_signal claims through spine_client, the
# card file, Linear pings. Email text is never echoed into this log; only counts are.
set -u
PY="${PY:-.venv/bin/python}"
EC=.claude/scripts/email_channel.py
BUDGET="${EMAIL_BUDGET_USD:-4}"
MODE="${EMAIL_MODE:-${1:-auto}}"   # EMAIL_MODE=catchup forces the card path (dry runs)
FAIL=0

OUT="$("$PY" "$EC" fetch --mode "$MODE")"; RC=$?
RUN="${OUT##*$'\n'}"
if [[ $RC -ne 0 && $RC -ne 10 ]]; then
  echo "EMAIL: fetch failed (exit $RC)"; exit $RC
fi
echo "-- run $RUN"
if [[ $RC -eq 0 ]]; then
  for P in $("$PY" "$EC" plan --run "$RUN"); do
    N="${${P:t:r}#prompt-}"
    claude -p --agent email-triager --model sonnet --tools "" --strict-mcp-config --setting-sources project \
      --permission-mode dontAsk --no-session-persistence --max-budget-usd "$BUDGET" --output-format json \
      < "$P" > "$RUN/reader-$N.json" 2> "$RUN/reader-$N.stderr" || echo "   reader $N exit $?"
  done
  if "$PY" "$EC" check --run "$RUN"; then :; CK=0; else CK=$?; fi
  if [[ $CK -eq 0 ]]; then
    "$PY" "$EC" route --run "$RUN" || { echo "   route failed"; FAIL=7; }
  else
    echo "   check: no valid items (exit $CK); queue kept for the next run"; FAIL=6
  fi
fi

M="$("$PY" -c 'import json,sys; print(json.load(open(sys.argv[1])).get("mode",""))' "$RUN/run.json" 2>/dev/null)"
if [[ $FAIL -ne 0 && ( "$M" == "catchup" || "$M" == "closeout" ) ]]; then
  echo "   reader/check/route failed: no card, prune or revisit this run; the card waits for the next clean batch"
elif [[ "$M" == "catchup" || "$M" == "closeout" ]]; then
  # The daily card goes out at the catch-up (or at the close-out if the mini missed the morning; `card` sends at most
  # one a day). Mondays: prune first (so the hygiene list is on the card), then the weekly recall audit; the first
  # Monday of the month adds the 5-item spot-check. prune/audit/revisit each run at most once per their period.
  # Audits never fail the job.
  if [[ "$(date +%u)" == "1" ]]; then
    "$PY" "$EC" prune; PRC=$?; [[ $PRC -ne 0 && $PRC -ne 10 ]] && echo "   prune failed (exit $PRC)"
  fi
  "$PY" "$EC" card --deliver "${EMAIL_CARD_DELIVER:-linear}"; CRC=$?
  [[ $CRC -ne 0 && $CRC -ne 10 ]] && { echo "   card failed (exit $CRC)"; FAIL=8; }
  if [[ "$(date +%u)" == "1" ]]; then
    "$PY" "$EC" audit; ARC=$?; [[ $ARC -ne 0 && $ARC -ne 10 ]] && echo "   audit did not complete (exit $ARC)"
    if [[ "$(date +%d)" -le 7 ]]; then
      "$PY" "$EC" spot-check; SRC=$?; [[ $SRC -ne 0 && $SRC -ne 10 ]] && echo "   spot-check did not complete (exit $SRC)"
    fi
  fi
  "$PY" "$EC" revisit; RRC=$?
  [[ $RRC -ne 0 && $RRC -ne 10 ]] && echo "   revisit failed (exit $RRC)"
fi
echo "EMAIL: done ($M), exit $FAIL"
exit $FAIL
