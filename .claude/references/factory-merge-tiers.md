# Factory merge tiers

How a pull request to `main` gets merged. The policy is `.github/factory-tiers.json`; the gate
is the `factory-gate` workflow, which runs the shared core from `AlexYedi/alex-factory`.

| Tier | What it covers | Who approves |
|---|---|---|
| T0 | Text in `docs/adr/*.md`, `docs/specs/*.md`, `docs/proposals/*.md`, `docs/bakeoff/**/*.md`, `docs/history.md` | Nobody: the gate passes once checks pass. Alex still clicks merge |
| T1 | `.claude/scripts/**`, `.claude/skills/**`, `.claude/commands/**`, `.claude/references/*.md` | A model review; the gate passes once it passes. Alex still clicks merge |
| T2 | Everything else, and any guard, gate, PII, writer, spine, SQL or `.github` change; the policy docs (`agent-routing.md`, `factory-merge-tiers.md`, `platform-constraints.md`); and every `.claude/scripts` file a Mac mini job runs | Alex approves and merges |

No tier auto-merges (YED-560, decision 3): every merge to `main` is Alex's click. The gate decides
whether a PR may merge, not when. The gate decision is the `factory-verdict` check, posted by the
factory App. No approval count is required, so a code owner's "Request changes" blocks a PR of any tier until that owner approves.

Rules for agents opening PRs:

- Work in a session started with `factory-agent`, so commits and PRs come from `alexyedi-agent` and
  Alex can approve them. GitHub never lets an author approve their own PR.
- The agent account can't push `.github/workflows/**`, by design. For a workflow change, ask Alex to
  push it; the PR can still be opened as the agent.
- When a PR falls behind `main`, run `gh pr update-branch <n>`. An unchanged diff keeps its approval.
- `factory-tests` runs `tests_command` in `.github/factory-tiers.json`: every `--selftest` script and `test_*.py`
  under `.claude/scripts`, every skill fixture test, `.claude/evals/test_*.py`, `supabase/scripts/test_*.py` and the
  `ops/mini-runner` selftests (YED-672). Run the ones you touched before pushing.
- A new `.claude/scripts` file that a mini job (`ops/mini-runner/`) runs must be listed in T2;
  `test_factory_tiers.py` fails otherwise. It also fails when CODEOWNERS and the tiers disagree.

- Keep a PR to one tier when you can. A mixed PR takes the highest tier it touches.
- A new script, skill, reference or command is T2 even inside a T1 folder. Land it first, then iterate at T1.
- A model BLOCK on a commit is sticky. Fix the code and push; don't ask for an override.
- If the gate says `blocklist_unconfigured`, `policy_invalid` or a token error, stop and report.
  These fail closed on purpose.

## When gate watch DMs you

`ops/mini-runner/gate_watch.py` (mini every 15 min, `gate-watch.yml` hourly) DMs Slack on two signs that the gate went quiet, plus silent overrides. It watches every repo in `GATE_WATCH_REPOS` (default ESEP and `alex-factory`, YED-644), and each line names its repo:

- **startup_failure:** a gate run never started. Usually the `alex-factory` pin in `factory-gate.yml` / `factory-tests.yml` or the gate's permissions broke. Re-run once (`gh run rerun <id>`); if it fails again, check the pinned SHA still exists in `AlexYedi/alex-factory` and what the last change to those two files was.
- **no `factory-verdict` 20 min after a push:** the gate started but never finished. Open the PR's `factory-gate` run. A missing secret shows up as a token error in `review` or `decide`; those secrets live in the `factory-review` and `factory-decide` environments, not at repo level (the caller passes none, YED-561 D2).

Each finding alerts once. The mini keeps what it has seen in `~/Library/Logs/esep-runner/.gate-watch.json`; delete it to re-seed (the next run records what exists and alerts on none).
