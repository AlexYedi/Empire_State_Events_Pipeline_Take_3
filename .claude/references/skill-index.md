# Skill index

Added to every prompt by `.claude/hooks/skill-index.sh` (YED-357). Keep it under 25 rows: one row per situation, worded as the situation, not the skill's topic. Test any change with `.claude/scripts/skill_routing_eval.py`.

<!-- index:start -->
Skill index. If this message fits a row, load that skill with the Skill tool before answering. Load the one that fits best; add a second only when the message plainly asks for both. Load none for quick factual answers, small edits or a task already under way.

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
