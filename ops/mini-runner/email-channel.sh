#!/bin/zsh
# Email channel (YED-571, ADR-18; delivery v2 YED-584, ADR-19). Called by run-job.sh `email` on the mini (launchd:
# every 30 min 06:30-19:30, which includes the 06:30 / 12:00 / 17:00 digest slots), or by hand:
#   zsh ops/mini-runner/email-channel.sh [auto|poll|catchup|midday|closeout]
#
# The fetch is code only (email_channel.py, read-only Gmail token, no model). The ONE model step is the reader:
#   reader   email-triager, sonnet, --tools "" (no tools at all), no MCP (--strict-mcp-config, and run-job.sh turns
#            claude.ai connectors off), project settings only, dontAsk. Prompt on stdin; output = one JSON manifest
#            that email_channel.py `check` validates before anything is written.
# Every write happens in email_channel.py (the parent), never in a model: private email_signal claims through
# spine_client, HubSpot tasks (tasks only; contacts and companies are refused in code), Slack DMs with the bot token
# (no model holds it). Email text is never echoed into this log; only counts are.
set -u
PY="${PY:-.venv/bin/python}"
EC=.claude/scripts/email_channel.py
BUDGET="${EMAIL_BUDGET_USD:-4}"
# Wall-clock limit per reader run (YED-694): the slowest of 96 took 39 s. Exit 124 = limit reached; the mail stays queued.
LIMITED=(/usr/bin/python3 ops/mini-runner/run_limited.py "${EMAIL_LIMIT_S:-300}")   # never $PY: see run_limited.py
MODE="${EMAIL_MODE:-${1:-auto}}"   # EMAIL_MODE=catchup forces a digest batch (dry runs)
FAIL=0       # no readable batch / route / digest: these hold back or lose the digest
TFAIL=0      # every other failed step (9 = HubSpot tasks, 14 = the rest, one reader batch of several included); 9 wins
STEPS=()     # the failed steps by name, for the last lines of the log (alert.py sends only those)
soft() { echo "   $2"; STEPS+=("$1"); [[ $TFAIL -eq 0 ]] && TFAIL=14; }   # soft <step> <message>: report it and keep going

STARTED="$(date -u +%Y-%m-%dT%H:%M:%SZ)"; RUN=""
record() { "$PY" "$EC" lane-run --run "$RUN" --started "$STARTED" --exit "$1" --steps "${(j:,:)STEPS}"; }   # YED-651

OUT="$("$PY" "$EC" fetch --mode "$MODE")"; RC=$?
RUN="${OUT##*$'\n'}"
if [[ $RC -ne 0 && $RC -ne 10 ]]; then
  RUN=""; STEPS+=(fetch); record $RC || echo "   the run was not recorded in lane_run either"
  echo "EMAIL: fetch failed (exit $RC)"; exit $RC
fi
echo "-- run $RUN"
if [[ $RC -eq 0 ]]; then
  OUTS=()
  PLAN="$("$PY" "$EC" plan --run "$RUN")"; LRC=$?; [[ $LRC -ne 0 && $LRC -ne 10 ]] && { soft plan "plan failed (exit $LRC)"; PLAN=""; }
  for P in ${(f)PLAN}; do
    N="${${P:t:r}#prompt-}"
    OUTS+=("$RUN/reader-$N.json")
    "${LIMITED[@]}" claude -p --agent email-triager --model sonnet --tools "" --strict-mcp-config --setting-sources project \
      --permission-mode dontAsk --no-session-persistence --max-budget-usd "$BUDGET" --output-format json \
      < "$P" > "$RUN/reader-$N.json" 2> "$RUN/reader-$N.stderr" 
    CRC=$?
    if [[ $CRC -eq 124 ]]; then   # what stops one reader stops the next: leave the rest queued, so the job ends before the next run is due
      soft "reader $N (time limit)" "reader $N stopped at its time limit; later batches wait for the next run. See $RUN/reader-$N.stderr"; break
    elif [[ $CRC -ne 0 ]]; then soft "reader $N" "reader $N exit $CRC"; fi
  done
  "$PY" ops/mini-runner/run_meta.py email "${RUN:t}" "${OUTS[@]}"   # model and cost of each reader run (YED-700)
  if "$PY" "$EC" check --run "$RUN"; then :; CK=0; else CK=$?; fi
  if [[ $CK -eq 0 ]]; then
    "$PY" "$EC" route --run "$RUN" || { echo "   route failed"; STEPS+=(route); FAIL=7; }
  else
    echo "   check: no valid items (exit $CK); queue kept for the next run"; STEPS+=(check); FAIL=6
  fi
fi

# Hiring -> HubSpot tasks on every run (a failed write stays queued and retries here next run).
"$PY" "$EC" tasks; TRC=$?
[[ $TRC -ne 0 && $TRC -ne 10 ]] && { echo "   tasks failed (exit $TRC); hiring stays queued"; STEPS+=(tasks); TFAIL=9; }

M="$("$PY" -c 'import json,sys; print(json.load(open(sys.argv[1])).get("mode",""))' "$RUN/run.json" 2>/dev/null)"
if [[ "$M" == (catchup|midday|closeout) ]]; then
  # Digest runs read Alex's reactions on the last 3 days of digest messages first (✅ act / 👀 knew it / 🔇 noise).
  "$PY" "$EC" reactions; XRC=$?; [[ $XRC -ne 0 && $XRC -ne 10 ]] && soft reactions "reactions failed (exit $XRC)"
  # Mondays' catch-up prunes first, so the hygiene list is in that morning's digest.
  if [[ "$M" == "catchup" && "$(date +%u)" == "1" ]]; then
    "$PY" "$EC" prune; PRC=$?; [[ $PRC -ne 0 && $PRC -ne 10 ]] && soft prune "prune failed (exit $PRC)"
  fi
fi
if [[ $FAIL -ne 0 && "$M" == (catchup|midday|closeout) ]]; then
  "$PY" "$EC" reopen --run "$RUN"
  echo "   reader/check/route failed: no digest this run; slot reopened, the next wake reruns the batch"
else
  # The digest goes out once per slot (06:30, 12:00, 17:00). It runs on every wake, so a failed send retries on the
  # next one; `digest` decides whether the current slot is still owed.
  if [[ "$M" == (catchup|midday|closeout) ]]; then "$PY" "$EC" digest --slot "$M"; else "$PY" "$EC" digest; fi; DRC=$?
  [[ $DRC -ne 0 && $DRC -ne 10 ]] && { echo "   digest failed (exit $DRC)"; STEPS+=(digest); FAIL=8; }
fi
if [[ "$M" == "catchup" ]]; then
  # Mondays: the weekly recall audit; the first Monday of the month adds the 5-item spot-check. A failed
  # audit, spot-check or revisit stops nothing and never holds back the digest, but the job ends with exit 14 (YED-700).
  # prune/audit/revisit each run at most once per their period.
  if [[ "$(date +%u)" == "1" ]]; then
    "$PY" "$EC" audit; ARC=$?; [[ $ARC -ne 0 && $ARC -ne 10 ]] && soft audit "audit did not complete (exit $ARC)"
    if [[ "$(date +%d)" -le 7 ]]; then
      "$PY" "$EC" spot-check; SRC=$?; [[ $SRC -ne 0 && $SRC -ne 10 ]] && soft spot-check "spot-check did not complete (exit $SRC)"
    fi
  fi
  "$PY" "$EC" revisit; RRC=$?
  [[ $RRC -ne 0 && $RRC -ne 10 ]] && soft revisit "revisit failed (exit $RRC)"
fi
[[ $FAIL -eq 0 ]] && FAIL=$TFAIL
record $FAIL || { soft lane-run "the run was not recorded in lane_run"; [[ $FAIL -eq 0 ]] && FAIL=$TFAIL; }
(( ${#STEPS} )) && echo "   finished with failures: ${(j:, :)STEPS}"
[[ $RC -eq 10 ]] && echo "EMAIL: nothing to read"   # run-job.sh looks for this line (YED-680)
echo "EMAIL: done ($M), exit $FAIL"
exit $FAIL
