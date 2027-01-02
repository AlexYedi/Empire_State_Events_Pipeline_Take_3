# `.claude/evals/` — the shared eval home

The single home for LLM-as-judge quality evaluation in this pipeline (established 2026-06-26, YED-89; coordinates
with the `eval-harness` project, Notion `348d3699…`). **One judge system, not two.** Since YED-231 (2026-09-28) the
build judge is **one Sonnet reviewer that raises flags**: design `.claude/references/judge.md`, method
`.claude/skills/judge-build/SKILL.md`.

## Layout
| File | Job |
|---|---|
| `judge.py` | the one entry point: `run` (bundle + reviewer brief) → `run --resume` (log + one-line verdict) → `ack` (flags only) |
| `judge_lib.py` | score (`build-quality@6` caps), `finalize()` (final pass/flag + reasons, guarded paths), bundle build (file / files / git range), quote check, privacy guard |
| `../hooks/seat-log.py` | the ONLY writer of reviewer rows (real UTC time, content hash, harness-computed score) |
| `rubrics/build-quality-v6.md` | the rubric, **frozen at `@6`**; never mutate it. Older versions (`@1`–`@5`) are in git history |
| `prompts/judge-system-v2.md` | the reviewer's instructions (defects before scores, earned 1.0). v1 is in git history |
| `calibration_stats.py` | a plain **report**: judge-vs-Alex agreement, always-pass baseline, κ, flag recall, flat-1.0 rate, runs per artifact class. **Nothing gates on it** |
| `controls.py` · `controls/manifest.json` | the control set (real labelled states by git blob). `controls.py plan` prints the runs. Run it only when the reviewer's model id changes |
| `logs/*.jsonl` | **authoritative, append-only** run log. Local only: gitignored and untracked since 2026-09-28 (history to that date is in git at `2510701`) |
| `post-event-brief-template-evidence.md` | brief-template evidence, still cited by `/post-event-content` |
| `test_judge_lib.py` · `test_judge_e2e.py` · `test_bundle_multifile.py` · `test_null_baseline.py` | offline, free; run all four (`python3 .claude/evals/test_<name>.py` from the repo root) before changing any of the above |
| `output_evaluator_eval.py` | the `output-evaluator` agent's test (not the judge): 57 checks labelled by Alex on real drafts, scored against pass-everything; results are under "output-evaluator results" below. `agent_eval.py` covers other agents on invented public inputs. Rerun it when that agent's model or file changes, at least twice (`run --model <full id> --repeat 2 --jobs 8`, about 90 seconds). `--set heldout` runs 22 lines from two later events (3 November, 10 December) that the rules were never tuned on. Private test data: `.claude/.state/evals/output-evaluator-v0/` and `output-evaluator-heldout-v0/` in the main checkout |
| `test_output_evaluator_eval.py` | its offline selftest, for CI |
| `agent_eval.py` · `agent_cases.json` | fixed inputs for the Read-only agents (`knowledge-conditioning`, `event-research-synthesizer`, `field-guide-renderer`, `email-triager`), run several times each and scored in code, the edited agent beside `origin/main`. **Run it after editing one of those agents**: `python3 .claude/evals/agent_eval.py run` (outside the Bash sandbox). A report: nothing gates on it. Cases are invented; never add real mail or notes |
| `test_agent_eval.py` | its offline selftest: the checks, and that an empty or echoed answer fails every case |
| `test_event_claim.py` | the `event-claim.py` hook's tests (not the judge) |

## output-evaluator results
Kept here, not in the agent file: the checker reads that file, so it must not hold its own test results.

| Run (2027-01-01 unless dated) | Right, of 57 | Bad items passed, of 23 | Good items failed, of 34 |
|---|---|---|---|
| Pass everything (do-nothing baseline) | 34 | 23 | 0 |
| Opus 5.5, original run, 2026-10 | 52 | 0 | 5 |
| Opus 5.5, old rules, 2 runs | 53, 52 | 0, 0 | 4, 5 |
| Opus 5.6, old rules, 3 runs | 50, 48, 48 | 3, 3, 4 | 4, 6, 5 |
| Opus 5.5, current rules, 2 runs | 52, 53 | 0, 0 | 5, 4 |
| Opus 5.6, current rules, 2 runs | 52, 51 | 0, 0 | 5, 6 |

- Labels: `.claude/.state/labels/oe-labels-v0.json` (Alex, 2026-10-23; L35 is n/a) plus `oe-relabels-2026-10-24.json`, his
  keep-the-hedges ruling, which covers L18, L19 and L26. Older notes also counted L23 and L24 (54 against 32). Alex took
  them out on 2027-01-01 (YED-351): they are overstatements, not dropped hedges, so his original label stands.
- Bar for a model or rule change: no bad item passed in at least 2 repeats, and no more than 6 good items failed in any
  repeat. Miss it, and read the named items before using that model or rule on drafts.
- The current rules were tuned on these same items, so 0 is a best case: expect somewhat less on new
  drafts (held-out test: YED-699). The items are handed to the
  checker, so problems nobody listed are not measured. The labels were made by judging Opus 5.5's answers, which favours 5.5.

## Run-log rows
Reviewer row (written by `seat-log.py`):
```json
{ "run_id":"", "timestamp":"", "artifact":"path | range:abc1234..def5678 | files:N@sha", "artifact_sha256":"",
  "artifact_type":"skill|command|hook|code|ref|deep_read|dossier", "rubric":"build-quality@6",
  "judge_model":"claude:sonnet", "judge_provider":"anthropic", "session_id":"",
  "criterion_scores":[{"id":"","score":0.0,"reasoning":""}], "weighted_score":0.0, "verdict":"pass|flag",
  "final_verdict":"pass|flag", "flag_reasons":[], "defects":[], "quote_check":{}, "calibration_set":"prospective",
  "evidence_parity":true, "bundle_sha256":"", "bundle_version":3, "alex_ack":null }
```
`verdict` is the score verdict; `final_verdict` adds the deterministic rules (guarded path, privacy flag, flat 1.0,
fabricated quotes). Ack row (written by `judge.py ack`, never by editing a row):
`{"record_type":"ack", "run_id", "artifact", "artifact_sha256", "verdict": <final_verdict>, "alex_ack":"agree|disagree", "alex_ack_at", "note"}`.
Older rows from the retired seats (`gemini`, `openai`, `quorum`, `quorum_ack`) are in git history at `2510701`.

## Reading the report honestly
A metric a do-nothing policy scores just as well on is not a standard (YED-212): "83% agreement" was once exactly the
always-pass baseline. `calibration_stats.py` prints every agreement number beside that baseline, and its `--json`
carries a `null_check` per seat: `unvalidated` when agreement does not beat the baseline by +0.10 (n ≥ 10). Truth is matched on content hash, not file name. Alex's acks
seed truth; rows in `calibration_set` {control, bakeoff, negative-control, triage-experiment} never count.

## What was removed (YED-231)
The Gemini and OpenAI seats, the quorum merge, seat statuses and demotion rules, canaries, the last-voting-seat guard,
the spend cap and `pricing.json`; on 2026-09-28 their residue (rubrics @1–@5, prompt v1, bake-off
controls, `emit-judge-runs.sh`, `spend-ledger.jsonl`) and the June transcription-eval corpus were removed from the tree. The judge scores and flags; it never auto-rewrites and never hard-blocks.
