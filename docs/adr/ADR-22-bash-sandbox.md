# ADR-22: Shell commands run in Claude Code's sandbox; `.env` is out of reach by default

**Status:** **Proposed 2027-01-01.** Alex asked for the PR in session ("lets go"; review in YED-689, proposal 7). It becomes Accepted when he merges it.

## Context

A session's shell commands ran as Alex, with nothing between them and his files or the internet. `.env` holds about 40 keys, the Supabase service key among them. Sessions read text other people wrote (web research, newsletters, transcripts). A planted instruction could get a command run that reads `.env` and sends it out. Deny rules and auto mode decide whether a command may start; nothing limited what it could reach. No such incident is known.

Do-nothing baseline, same probes without the sandbox: `.env` readable, every site reachable.

## Options

| Option | For | Against |
|---|---|---|
| **A. Built-in sandbox, on for the project, with a short exception list (chosen)** | Already installed; one reviewed file; `gh`, git and all but two of the repo's checks work inside it | Not full isolation; exceptions are holes |
| B. Same, with no way out (`allowUnsandboxedCommands: false`) | No reviewed exits | Breaks Chrome renders, new worktrees and some 45 scripts that read `.env` or build on one that does |
| C. Container or VM | Real isolation | No keychain or connectors inside; days of work; nothing here runs strangers' code |
| D. Do nothing | Free | The path stays open |

## Decision

1. The sandbox is on in `.claude/settings.json`, and a session refuses to start without it.
2. Shell commands cannot read key files under `~/Documents/GitHub` or `~/Developer`, at any depth: `.env`, `.env.save`, `.env.local`, `.env.secrets`, `.env.*.local`, `.env.*.old-merged`, `.envrc`. A key file with another name is not covered. Claude's own file tools are outside the sandbox, so deny rules block them from the same files.
3. Shell commands reach GitHub and the Python package index. Any other site goes to auto mode's review. Supabase and Notion are not on the list: without keys nothing inside needs them, and the scripts that do run outside.
4. Writes: the folder the session runs in, a worktree it is attached to, the event-claims folder and temp folders. (As merged, this also listed `esep-wt-*`. Claude Code does not expand that wildcard for writes, so it granted nothing and was removed the same day; listing the exact folder allowed file writes but not commits.) Git hooks and git's own config stay protected.
5. **Exceptions run outside the sandbox:** `ssh esep-mini`, the style-check test, and `freshen.sh`, and seven scripts that need keys or another model's login (`review`, `council`, `second_opinion`, `spine_client`, `substrate`, `retrieve`, `notion_readback`). An exception skips every limit, sites included. It applies only when it is the whole command: three attempts to attach a `.env` read to one were blocked.
6. Anything else that needs out is retried outside on request, and auto mode reviews that request.
7. `test_sandbox_settings.py` holds a copy of the reviewed block and fails CI on any difference.

## Consequences

- **What it does not stop.** A retry that auto mode approves. A command that edits an excepted script and then runs it. Write-protecting those scripts was considered and rejected: `git pull` and branch switches run inside the sandbox and would fail halfway whenever one of them changed. GitHub as a way out, since it is an allowed site. Connected tools (Notion, HubSpot, Gmail), hooks and MCP servers, which run outside the sandbox. The `gh` login file, which stays readable.
- `enableWeakerNetworkIsolation` is on so that `gh` can check certificates. Claude Code's docs say it reduces security.
- `allowMachLookup` for the pasteboard lets commands read and write the clipboard, which the handoff commands need. Anything on the clipboard is readable by a shell command.
- Run exceptions as plain commands. `cd x && python3 …/review.py …` or a pipe keeps the command inside, where it fails and has to be retried.
- New worktrees, Chrome renders and the other key-reading scripts take the retry path: one extra step each.
- **The mini.** Its scheduled model jobs run without a shell. The on-demand `smoke` job does use one and needs keys, so `run-job.sh` switches the sandbox off for that job only. Remote sessions on the mini are sandboxed like the laptop's. The `smoke` job passed there on 1 Jan 2027 after the merge (4 of 4 checks); a remote session has not been tried.
- To switch it off on one machine: `"sandbox": {"enabled": false, "failIfUnavailable": false}` in `.claude/settings.local.json`.
