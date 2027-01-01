# Skill index

Added to every prompt by `.claude/hooks/skill-index.sh` (YED-357). Keep it under 25 rows: one row per situation, worded as the situation, not the skill's topic. Test any change with `.claude/scripts/skill_routing_eval.py`.

<!-- index:start -->
Skill index. If this message fits a row, load that skill with the Skill tool before answering. Load the one that fits best; add a second only when the message plainly asks for both. Load none for quick factual answers, small edits or a task already under way. This only adds a skill: a named command, a fixed route in agent-routing.md and a required architect consultation still come first.

| Situation | Skill |
|---|---|
| System design, where something should run, stack or tool choice, build plan | alex:cto-architect |
| Stuck between two or more viable technical options and need a way to decide | alex:trade-off-analysis-method |
| What could go wrong with a design, agent or automation before it ships | alex:consulting-failure-design |
| The task itself is alerting, monitoring or noticing that something did not run | alex:observability-designer |
| Something failed and the cause is not yet known: establish the cause before any redesign | alex:post-mortems-retrospectives |
| A problem that keeps coming back | alex:systems-thinking |
| One agent versus several; how to split work across agents | alex:multi-agent-orchestration |
| Testing LLM, agent or skill behaviour | alex:ai-evals |
| Tables, schemas, migrations | alex:database-designer |
| What to work on first; sequencing competing work | alex:prioritizing-roadmap |
| Writing a PRD or feature spec | alex:writing-prds |
| Qualifying an enterprise deal | alex:the-meddpicc-enterprise-deal-desk |
| Cold outreach email | alex:cold-email-personalization |
| Positioning, messaging, value proposition | alex:positioning-messaging |
<!-- index:end -->

## What was measured (1 Jan 2027)

Everything below the table is for readers; the hook does not print it. One run per prompt per arm, so no variance estimate. Sessions were headless and read-only (Skill, Read, Grep, Glob), two turns, Claude Code 2.1.358, Opus 5.6, with the real hook on (`SKILL_INDEX=on`) or off. "Loaded" means the Skill call returned without an error.

| Prompts | Hook off | Hook on |
|---|---|---|
| Fresh session: 28 held-out prompts written by Codex from the skill descriptions, which did not see this index | 22 of 28 | 27 of 28 |
| Fresh session: expected skill and no other `alex:` skill (the same 28, plus the hackathon prompt) | 14 of 29 | 25 of 29 |
| Late in 3 real long sessions: 6 prompts in each, 18 runs | 10 of 18 | 18 of 18 |
| No skill expected, fresh: 8 unrelated, 5 small edits and quick facts on indexed topics | 13 of 13 | 13 of 13 |
| No skill expected, late: a small edit, a quick fact, "keep going" and "make that last answer shorter", in each of the 3 sessions | 12 of 12 | 12 of 12 |

- **The 18 late runs** are `arch-nightly-job`, `fail-explicit-premortem`, `prod-prd`, `sales-qualify`, `tradeoff-stuck` and `sys-recurring`, chosen because they loaded the right skill in a fresh session, asked at the end of three sessions of roughly 200,000 to 330,000 tokens. None errored or was dropped.
- **An earlier round on Fable 5.2** gave the same picture: late, 7 of 18 with no index, 10 of 18 with it in the system prompt, 18 of 18 with it pasted after the prompt. Restoring every skill description to the listing cost about 23,000 tokens and changed nothing (16 of 20 either way). That is why the index sits next to the prompt.
- **Part of the fresh-session gain is naming.** Some hook-off misses loaded a neighbouring skill (`ai-evaluation-methodology` for `ai-evals`). The late-session misses loaded nothing at all.
- **Not measured:** whether answers get better, skills that are not in the table, and the third-fix architect consultation.

To repeat: `SKILL_INDEX=on python3 .claude/scripts/skill_routing_eval.py run --arm on --cases .claude/scripts/skill_routing_cases_heldout.json --extra-arg=--model --extra-arg=claude-opus-5-6`, then the same with `SKILL_INDEX=off`.
