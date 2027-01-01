# ADR-21: No agent holds private-data tools together with web tools; the mail lookup gets its own agent inside the workflow

**Status:** **Proposed 2027-01-01.** Alex gave the go in session ("execute", on the review in YED-689; decision issue YED-670). It becomes Accepted when he merges the build.
**Supersedes:** the researcher-read clause of ADR-11 Decision 5 (Gmail reads kept on `company-researcher` and `person-researcher`). The rest of that decision, the Gmail write-scope revocation, stands. ADR-16 stands, with the consequence noted below.

## Context

Since 21 Jun 2026 the two researchers searched Alex's mailbox before the web, to write a `Prior correspondence` line. Each held WebSearch, WebFetch and two Gmail read tools.

That is three things in one agent: private data, untrusted text and a way to send a request out (the "lethal trifecta", Simon Willison, 2025). A fetched page can carry instructions. An agent that follows them can search mail and then fetch an attacker's URL with what it found in the query string. No write tool is involved, so the existing lint rule (no untrusted reader holds a write tool) passed both files, and none of the 19 deny rules covers it. The path is inferred from the tool lists; it has not been demonstrated.

A second path did not depend on the tools. Step 1.7a pulled Gmail correspondence in the parent, the conditioner wrote it on each card's `Relationship state (Gmail)` line, and the People and Company cards were handed to the same web researchers as their prior-pack slice.

Do-nothing baseline: 2 of 15 agents held both Gmail and web tools; mail-derived lines reached 2 of the 4 web specialists whenever an entity had prior correspondence; and the parent, the most privileged context in a run, read correspondence threads itself.

Found in the 28 Dec audit (YED-670) and ranked first by the 1 Jan review against the Daytona agent-frameworks article (YED-689: architect, product and systems reads plus a three-model council). The design changed twice under three-model review on PR #561: round 1 moved the lookup out of the parent and into a mail-only agent, and round 2 moved that agent and the check of its reply inside the workflow.

## Options

| Option | For | Against |
|---|---|---|
| A. Remove Gmail from the researchers; the parent looks up mail (first cut) | Small change | The parent reads more raw mail than before, and keeping it from web agents depends on a wording match over model-written prose |
| E. A mail-only agent the parent dispatches, a script that checks its reply, a block for the synthesizer (second cut) | Message text has no field to travel in | The raw reply still lands in the parent before the check. An old session skips the lookup but keeps researchers that hold Gmail. The synthesizer could copy the lines into graph-bound output |
| **F. The workflow runs the mail-only agent and its own code checks the reply and writes the Scan-head section (chosen)** | The reply never reaches the parent, a specialist or the synthesizer. An old session is stopped before any researcher runs. No extra script or parent steps | The lookup exists only in the workflow: the hand-run fallback has none. The brief loses the free-text relationship summary |
| B. Keep the tools, add a lint exception and a prompt rule against following page instructions | No feature change | A prompt rule cannot defend a tool combination |
| C. Run the researchers in a container or hosted sandbox | Matches the article's advice | A sandbox does not stop a web fetch from carrying mail text out; the leak needs no code execution |
| D. Do nothing | Free | Leaves the path open |

## Decision

1. `company-researcher` and `person-researcher` hold `WebSearch, WebFetch` only. (`person-researcher` also loses `Read`, which its contract never used.)
2. **Rule 3 in `lint_agent_tools.py`:** an agent that holds any private-data tool (Gmail, Google Drive, Calendar, Docs, Sheets, Slides, Slack, Granola, Notion, HubSpot, Supabase; matched on the whole server name) and any way to send a request out (WebSearch, WebFetch, Bash, any other MCP server) fails CI.
3. **`correspondence-reader`** (new; Gmail search and read only) is dispatched by the fan-out workflow, first and alone, for every Person and Company in the triage plan. It returns rows of entity, kind, a state from six fixed values, a message count and a date, plus whether Gmail worked and whether the lookup was complete.
4. **The workflow's code** checks every field against the list the parent asked about and writes each line itself: `- Person · <name>: <state>; at least <n> messages; most recent <date>`. It appends them to the finished Scan head as `## Prior contact`. The reply goes nowhere else.
5. **Silence means "checked, none".** An incomplete lookup, a rejected row or a failed lookup puts a ⚠️ line in that section, so it is in the saved brief and not only in the chat.
6. **Stale sessions stop.** Agents load at session start, so an old session still has the old researchers. If `correspondence-reader` cannot start, the workflow ends before dispatching any of them.
7. The conditioner is not given correspondence. As a net, `withholdMail` drops anything that reads as mail-derived from every specialist's slice and from the synthesizer's pack.
8. The workflow drops `email-signal` ledger rows returned by a web specialist. A newsletter lead has to be verified on the web.

## Consequences

- The parent no longer searches or reads correspondence. It still pulls newsletters (see Not in this change).
- The brief says "warm; at least 3 messages; most recent 2026-11-22", not what the thread covered. Alex rereads the thread for that.
- The research lane ADR-16 allowed stops adding mail-derived claims to the graph. Existing rows stay.
- `withholdMail` matches on wording. It is a net, not proof: a mail fact restated in other words would pass. It can also drop a line about a company that sells email products; the researcher can find that again on the web.
- Headless `claude -p` runs on the laptop do not get the Gmail connector (checked 1 Jan 2027; `inbox-reader` fails there the same way), so a headless research run reports UNKNOWN.
- The workflow's run journal on the local disk holds the reader's raw reply, as session transcripts already hold mail an interactive session reads.
- The plugin repo carries its own copy of `lint_agent_tools.py`; it does not have rule 3 until it is copied there.

## Not in this change

- **The parent still reads newsletters in Step 1.7a** (`label:Content/newsletters`), and newsletter notes still reach the topic specialist. They are published text, not private correspondence, but they are untrusted text in the most privileged context. YED-531 moves that pull onto the inbox-refresh path.
- `entities`, `focus`, the triage plan and the verbatim invite go to the web specialists unfiltered. They come from the calendar invite and from Alex, not from mail.
- No sandbox or container. See option C.
