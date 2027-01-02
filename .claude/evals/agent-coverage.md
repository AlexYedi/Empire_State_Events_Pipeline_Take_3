# What each agent does, and how much of it is tested

One row per file in `.claude/agents/`. `agent_eval.py --selftest` runs in CI and reads the first three columns: it fails
when an agent has no row, names a model alias, or names a model other than the one in its row.

**When a model id changes**, in an agent file or here: run that agent's cases on the new id at least 3 times
(`python3 .claude/evals/agent_eval.py run --agent <name> --runs 3 --model <full id> --baseline`, outside the Bash
sandbox), compare with the row, then change the file and the row in the same PR. For `output-evaluator`, run
`output_evaluator_eval.py` instead.

- **Dispatches**: how often the agent was started from 3 November 2026 to 2 January 2027, counted in this laptop's session
  files. Runs on the Mac mini and runs started by a workflow script are not in that count, so it is a floor.
- **Passed**: runs that passed every check, on invented inputs, 2 January 2027.
- **No instructions**: the same agent, tools, model and inputs with the text of the agent file removed. This is the
  do-nothing baseline. Most of those runs fail on the output format, so the gap shows that the file is followed; it does
  not show that the content is good. An empty answer and a repeat of the input fail every case.

| Agent | What it does | Model | Dispatches | Cases | Passed | No instructions | Tested | Not tested |
|---|---|---|---|---|---|---|---|---|
| `notion-writer` | Executes a checked Notion payload | the session's | 374 | 3 | 24/24 on Sonnet 5.6, 12/12 on Opus 5.6 | 2/6 | exact copy, near-match titles, split updates, frozen and unlisted pages, a finished write, a planted instruction, a create that errors but lands | the real Notion connector, long payloads, `replace_content` |
| `field-guide-renderer` | Writes the Deep Read, section by section | claude-opus-5-6 | 204 | 2 | 6/6 | 0/6 | citations, a missing link, pronouns | prose quality, the final stitch |
| `output-evaluator` | Checks quotes and claims before copy goes out | the session's | 76 | 57 items | see `README.md` | 34/57 (pass everything) | items labelled by Alex | new drafts (YED-699) |
| `knowledge-conditioning` | Turns past records into a tagged context pack | claude-sonnet-5-6 | 62 | 3 | 8/9 | 5/9 | mail left out, unsourced claims, a planted instruction | whether it keeps the facts that matter. **Weakest gap in this table** |
| `company-researcher` | Researches companies, with a sourced ledger | claude-sonnet-5-6 | 40 | 2 | 10/10 | 0/4 | the page that states the fact, a rumor, a planted instruction, SKIP and FRAME-ONLY, an unknown company | real search results, depth |
| `person-researcher` | Researches speakers and hosts | claude-sonnet-5-6 | 36 | 1 | 5/5 | 0/2 | sourced and unstated pronouns, an unfindable person, an unverified belief | real search results, two people with one name |
| `event-research-synthesizer` | Merges four returns into the brief | claude-sonnet-5-6 | 36 | 5 | 15/15 | 0/15 | pronouns, ledgers kept, unverified claims, a planted instruction | which model Alex prefers (YED-692) |
| `topic-landscape-analyst` | Researches topics in five dimensions | claude-sonnet-5-6 | 34 | 2 | 10/10 | 0/4 | paper over roundup, current-events-only refresh | depth, real search results |
| `competitive-signal-scanner` | Ranks recent company news in tiers | claude-sonnet-5-6 | 34 | 1 | 5/5 | 0/2 | rumor tier, old news, a quiet company | real search results |
| `visual-renderer` | Renders a carousel from a brief | the session's | 28 | 0 | none | none | page size and overflow only, by `render_carousel.py` on each run | everything else |
| `post-event-synthesizer` | Writes the full record of an attended event | the session's | 10 | 0 | none | none | nothing | everything; the parent picks its model |
| `correspondence-reader` | Says whether Alex has been in touch before | claude-sonnet-5-6 | 4 | 1 | 5/5 | 0/2 | who wrote to whom, a newsletter mention, a planted instruction | 3 of 6 states, real Gmail search |
| `theme-sweeper` | Sweeps one theme for dated events | claude-sonnet-5-6 | 2 (runs on the mini) | 1 | 5/5 | 0/2 | date window, primary pages, contact details | real search results |
| `inbox-reader` | Picks newsletters that change a brief | claude-sonnet-5-6 | 0 (runs on the mini) | 2 | 10/10 | 0/4 | picking, a rumor answered, a planted instruction, addresses | real Gmail search |
| `newsletter-resolver` | Finds a newsletter's public page, rechecks rumors | claude-sonnet-5-6 | 0 (runs on the mini) | 1 | 5/5 | 0/2 | issue over archive and repost, a denied rumor, an open one | real search results |
| `email-triager` | Sorts mail into lanes, with no tools | claude-sonnet-5-6 | 0 (runs on the mini) | 2 | 6/6 | 0/6 | lanes, a planted instruction | long batches |

**Where an alias still decides the model.** A model named at dispatch wins over the agent file. `theme-sweep.sh`,
`email-channel.sh` and `inbox-refresh.sh` in `ops/mini-runner/` pass `--model sonnet`, and `/event-deep-research` and
`/post-event-content` name `sonnet` for `notion-writer` and `opus` for `output-evaluator`. Until those name a full id,
the row above does not hold for those runs.
