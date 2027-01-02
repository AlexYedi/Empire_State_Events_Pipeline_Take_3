# Factory merge tiers

How a pull request to `main` gets merged. The policy is `.github/factory-tiers.json`; the gate
is the `factory-gate` workflow, which runs the shared core from `AlexYedi/alex-factory`.

| Tier | What it covers | Gate review (Alex approves every tier) |
|---|---|---|
| T0 | Text in `docs/adr/*.md`, `docs/specs/*.md`, `docs/proposals/*.md`, `docs/bakeoff/**/*.md`, `docs/history.md` | None beyond the required checks |
| T1 | `.claude/scripts/**`, `.claude/skills/**`, `.claude/commands/**`, `.claude/references/*.md` | A model review, as advice. The factory App may also approve, which doesn't replace Alex |
| T2 | Everything else, and any guard, gate, PII, writer, spine, SQL or `.github` change; the policy docs (`agent-routing.md`, `factory-merge-tiers.md`, `platform-constraints.md`); and every `.claude/scripts` file a Mac mini job runs | The same model review, and the verdict stays BLOCK until Alex has approved that commit |

No tier auto-merges (YED-560, decision 3): every merge to `main` is Alex's click. What GitHub
enforces, on every path since YED-664, is his approval. Before, T0 and T1 paths had no owner, and the agent account merged
#582 there with no approval. Once he has approved, an agent account could still press merge; don't. The tiers now only set
how deeply the gate reviews.

## What blocks a merge, and what only advises (gate split, YED-516)

Two things block a merge. Both are code, and neither depends on a model run finishing:

| Required | What it is | Where it is set |
|---|---|---|
| `scan` and `factory-tests / factory-tests` | The secret scan and `tests_command`, taken from the base branch so a PR cannot edit the tests that judge it | Ruleset `protect-main`, required status checks |
| A code owner's approval, on every path | `.github/CODEOWNERS` gives every path to Alex (YED-664); `test_factory_tiers.py` fails if one loses its owner | Ruleset `protect-main`, "require code owner review" |

The model's review is advice. `factory-gate` still runs on every PR and the factory App still posts
`factory-verdict` with its findings, but neither is a required check. Read the verdict before you click merge.
Merging over a BLOCK still needs a PR comment starting `override:` with a reason (YED-563); gate watch DMs when
one is missing.

What the verdict catches that the two required items do not, so it is worth reading:

- A **new file** in a T1 folder (`.claude/scripts/`, `skills/`, `commands/`, `references/`). The gate marks it T2.
- **Diff contents**: the model review of what the change does.
- **Fewer tests than before**: the gate's count check. `tests_command` has its own floor (`MIN_CHECKS`), which is
  required.

Before the split (to 1 Jan 2027) all four checks were required, so a merge waited on the model run, and approving
then merging raced the gate's re-run.

**Not changed by the split:** a PR authored from Alex's own account cannot get a code-owner approval, because
GitHub never lets an author approve their own PR. It merges only through the ruleset's admin bypass. From 14 Nov to
26 Nov that was 72 of 83 merges (87%). The fix is who authors, not the gate: see the first rule below.

A code owner's "Request changes" blocks a PR of any tier until that owner approves.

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
  `test_factory_tiers.py` fails otherwise. It also fails when Alex isn't a path's only owner.

- Keep a PR to one tier when you can. A mixed PR takes the highest tier it touches.
- A PR from Alex's own account can't get his approval, so it needs the admin bypass, now on every path. The bypass also
  skips the required checks: wait for `scan` and `factory-tests` to be green first.
- A new script, skill, reference or command is T2 even inside a T1 folder. Land it first, then iterate at T1.
- A model BLOCK on a commit is sticky and is advice to Alex, not a lock. Fix the code and push; don't ask for an override.
- If the gate says `blocklist_unconfigured`, `policy_invalid` or a token error, stop and report.
  These fail closed on purpose.

## When gate watch DMs you

`ops/mini-runner/gate_watch.py` (mini every 15 min, `gate-watch.yml` hourly) DMs Slack on two signs that the gate went quiet, plus silent overrides. It watches every repo in `GATE_WATCH_REPOS` (default ESEP and `alex-factory`, YED-644), and each line names its repo:

- **startup_failure:** a gate run never started. Usually the `alex-factory` pin in `factory-gate.yml` / `factory-tests.yml` or the gate's permissions broke. Re-run once (`gh run rerun <id>`); if it fails again, check the pinned SHA still exists in `AlexYedi/alex-factory` and what the last change to those two files was.
- **no `factory-verdict` 20 min after a push:** the gate started but never finished. Open the PR's `factory-gate` run. A missing secret shows up as a token error in `review` or `decide`; those secrets live in the `factory-review` and `factory-decide` environments, not at repo level (the caller passes none, YED-561 D2).

Each finding alerts once. The mini keeps what it has seen in `~/Library/Logs/esep-runner/.gate-watch.json`; delete it to re-seed (the next run records what exists and alerts on none).
