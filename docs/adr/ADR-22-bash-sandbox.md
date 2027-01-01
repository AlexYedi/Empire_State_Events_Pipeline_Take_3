# ADR-22: Shell commands run in Claude Code's sandbox; `.env` is out of reach by default

**Status:** **Proposed 2027-01-01.** Alex asked for the PR in session ("lets go"; review in YED-689, proposal 7). It becomes Accepted when he merges it.

## Context

A session's shell commands ran as Alex, with nothing between them and his files or the internet. `.env` holds about 40 keys, the Supabase service key among them. Sessions read text other people wrote (web research, newsletters, transcripts). A planted instruction could get a command run that reads `.env` and sends it out. Deny rules and auto mode decide whether a command may start; nothing limited what it could reach. No such incident is known.

Do-nothing baseline, same probes without the sandbox: `.env` readable, every site reachable.

## Options

| Option | For | Against |
|---|---|---|
| **A. Built-in sandbox, on for the project, with a short exception list (chosen)** | Already installed; one reviewed file; `gh`, git and 82 of 84 checks work inside it | Not full isolation; exceptions are holes |
| B. Same, with no way out (`allowUnsandboxedCommands: false`) | No reviewed exits | Breaks Chrome renders, new worktrees and some 45 scripts that read `.env` or build on one that does |
| C. Container or VM | Real isolation | No keychain or connectors inside; days of work; nothing here runs strangers' code |
| D. Do nothing | Free | The path stays open |

## Decision

1. The sandbox is on in `.claude/settings.json`, and a session refuses to start without it.
2. Shell commands cannot read `.env` in any checkout. Claude's own file tools are not covered by the sandbox, so deny rules block them from the same files.
3. Shell commands reach GitHub, the production Supabase project, Notion's API and the Python package index. Any other site goes to auto mode's review.
4. Writes: the project, `esep-wt-*` worktrees, the event-claims folder and temp folders. Git hooks and git's own config stay protected.
5. **Exceptions run outside the sandbox:** `ssh esep-mini`, the style-check test, and seven scripts that need keys or another model's login (`review`, `council`, `second_opinion`, `spine_client`, `substrate`, `retrieve`, `notion_readback`). An exception applies only when it is the whole command: three attempts to attach a `.env` read to one were blocked.
6. Anything else that needs out is retried outside on request, and auto mode reviews that request.
7. `test_sandbox_settings.py` fails CI if this is switched off or widened by a catch-all.

## Consequences

- **What it does not stop.** A retry that auto mode approves. A command that edits one of the seven scripts and then runs it. GitHub as a way out, since it is an allowed site. Connected tools (Notion, HubSpot, Gmail), hooks and MCP servers, which run outside the sandbox. The `gh` login file, which stays readable.
- `enableWeakerNetworkIsolation` is on so that `gh` can check certificates. Claude Code's docs say it reduces security.
- Run exceptions as plain commands. `cd x && python3 …/review.py …` or a pipe keeps the command inside, where it fails and has to be retried.
- New worktrees, Chrome renders and the other key-reading scripts take the retry path: one extra step each.
- The mini's jobs load project settings. They give their sessions no shell, so the sandbox should not change them; that is not tested on the mini.
- To switch it off on one machine: `"sandbox": {"enabled": false, "failIfUnavailable": false}` in `.claude/settings.local.json`.
