# ADR-21: No agent holds private-data tools together with web tools; correspondence gets its own mail-only agent

**Status:** **Proposed 2027-01-01.** Alex gave the go in session ("execute", on the review in YED-689; decision issue YED-670). It becomes Accepted when he merges the build.
**Supersedes:** the researcher-read clause of ADR-11 Decision 5 (Gmail reads kept on `company-researcher` and `person-researcher`). The rest of that decision, the Gmail write-scope revocation, stands. ADR-16 stands, with the consequence noted below.

## Context

Since 21 Jun 2026 the two researchers searched Alex's mailbox before the web, to write a `Prior correspondence` line. Each held WebSearch, WebFetch and two Gmail read tools.

That is three things in one agent: private data, untrusted text and a way to send a request out (the "lethal trifecta", Simon Willison, 2025). A fetched page can carry instructions. An agent that follows them can search mail and then fetch an attacker's URL with what it found in the query string. No write tool is involved, so the existing lint rule (no untrusted reader holds a write tool) passed both files, and none of the 19 deny rules covers it. The path is inferred from the tool lists; it has not been demonstrated.

A second path did not depend on the tools. Step 1.7a pulled Gmail correspondence in the parent, the conditioner wrote it on each card's `Relationship state (Gmail)` line, and the People and Company cards were handed to the same web researchers as their prior-pack slice.

Do-nothing baseline: 2 of 15 agents held both Gmail and web tools; mail-derived lines reached 2 of the 4 web specialists whenever an entity had prior correspondence; and the parent, the most privileged context in a run, read correspondence threads itself.

Found in the 28 Dec audit (YED-670) and ranked first by the 1 Jan review against the Daytona agent-frameworks article (YED-689: architect, product and systems reads plus a three-model council). The design below changed after the three-model review of the first cut of this PR (findings G1–G7, X1–X6 on PR #561).

## Options

| Option | For | Against |
|---|---|---|
| A. Remove Gmail from the researchers; the parent looks up mail and the conditioner carries it on one labelled line that code strips from web agents (the first cut) | Small change | The parent reads more raw mail than before. The strip is a wording match on model-written prose. First-touch events have no pack, so the line is lost |
| **E. A mail-only agent returns four fields per entity; code rebuilds the line; only the synthesizer receives it (chosen)** | No context holds mail and web together. What leaves the mail agent is a state from a fixed list, a count and a date, so message text cannot ride through. Works with an empty pack. Enforced by lint, a script and a workflow test | One more agent file and one more step in Step 1.7a. The brief loses the free-text relationship summary |
| B. Keep the tools, add a lint exception and a prompt rule against following page instructions | No feature change | A prompt rule cannot defend a tool combination |
| C. Run the researchers in a container or hosted sandbox | Matches the article's advice | A sandbox does not stop a web fetch from carrying mail text out; the leak needs no code execution |
| D. Do nothing | Free | Leaves the path open |

## Decision

1. `company-researcher` and `person-researcher` hold `WebSearch, WebFetch` only. (`person-researcher` also loses `Read`, which its contract never used.)
2. **Rule 3 in `lint_agent_tools.py`:** an agent that holds any private-data tool (Gmail, Google Drive, Calendar, Docs, Sheets, Slides, Slack, Granola, Notion, HubSpot, Supabase; matched on the whole server name) and any way to send a request out (WebSearch, WebFetch, Bash, any other MCP server) fails CI.
3. **`correspondence-reader`** (new; Gmail search and read only) looks up every Person and Company in the triage plan, new entities and first-touch events included. It returns JSON: entity, kind, a state from six fixed values, a message count, a date.
4. **`correspondence_lines.py`** (new) reads only those fields, checks each (the entity must be one the parent asked about), and writes the line itself: `- Person · <name>: <state>; <n> messages; most recent <date>`. Rejection messages never quote the row.
5. The fan-out workflow takes that text as a `correspondence` arg, checks every line against the same shape again, and gives it to the synthesizer only. The synthesizer (Read only) writes `Prior correspondence:` under a person who has their own line and one `Company threads:` line for company-level hits. It keeps both out of the Evidence Set and the ledger.
6. The conditioner is no longer given correspondence and leaves any mail it finds in a Notion page body out of the pack. As a net under that, `withholdMail` in the workflow drops any line in a specialist's slice that reads as mail-derived, with everything nested under it.
7. The workflow drops `email-signal` ledger rows returned by a web specialist. A newsletter lead has to be verified on the web and ledgered as `web-verified`.

## Consequences

- The parent no longer searches or reads correspondence. It still pulls newsletters (see Not in this change).
- The brief's correspondence line gets shorter: "warm; 3 messages; most recent 2026-11-22", not a sentence about what the thread covered. Alex rereads the thread for the substance. That is the price of keeping message text out of every model context but one.
- The research lane ADR-16 allowed stops adding mail-derived claims to the graph: web specialists' `email-signal` rows are dropped at admission. Existing rows stay.
- `withholdMail` matches on wording (Gmail, correspondence, emailed, inbox, a Gmail link). It is a net, not proof: a mail fact restated in other words would pass. It can also drop a line about a company that sells email products; the cost is one lost lead the researcher can find again on the web.
- `test_fanout_mail_withhold.py` runs the whole workflow under node with stubbed agents and checks the prompts it would dispatch. It fails if node is missing.
- A failed Gmail lookup exits 5 and is reported as unknown, never as "no prior contact". Headless `claude -p` runs on the laptop do not get the Gmail connector (checked 1 Jan 2027: `inbox-reader` fails there the same way), so a headless research run would report unknown.
- A session started before this change has no `correspondence-reader` loaded (invariant 7). The command says to pass an empty block and note it, not to fall back to a parent search.
- The plugin repo carries its own copy of `lint_agent_tools.py`; it does not have rule 3 until it is copied there.

## Not in this change

- **The parent still reads newsletters in Step 1.7a** (`label:Content/newsletters`), and newsletter notes still reach the topic specialist. They are published text, not private correspondence, but they are untrusted text in the most privileged context. YED-531 moves that pull onto the inbox-refresh path.
- `entities`, `focus`, the triage plan and the verbatim invite go to the web specialists unfiltered. They come from the calendar invite and from Alex, not from mail.
- No sandbox or container. See option C.
