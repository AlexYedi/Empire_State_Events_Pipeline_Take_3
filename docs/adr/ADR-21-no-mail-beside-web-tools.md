# ADR-21: No agent holds private-data tools together with web tools; mail lookups move to the parent

**Status:** **Proposed 2027-01-01.** Alex gave the go in session ("execute", on the review in YED-689; decision issue YED-670). It becomes Accepted when he merges the build.
**Supersedes:** ADR-11 Decision 5, which kept Gmail reads on `company-researcher` and `person-researcher`. ADR-16 stands, with the consequence noted below.

## Context

Since 21 Jun 2026 the two researchers searched Alex's mailbox before the web, to write a `Prior correspondence` line. Each held WebSearch, WebFetch and two Gmail read tools.

That is three things in one agent: private data, untrusted text and a way to send a request out (the "lethal trifecta", Simon Willison, 2025). A fetched page can carry instructions. An agent that follows them can search mail and then fetch an attacker's URL with what it found in the query string. No write tool is involved, so the existing lint rule (no untrusted reader holds a write tool) passed both files, and none of the 19 deny rules covers it. The path is inferred from the tool lists; it has not been demonstrated.

A second path did not depend on the tools. Step 1.7a pulled Gmail correspondence in the parent, the conditioner wrote it on each card's `Relationship state (Gmail)` line, and the People and Company cards were handed to the same web researchers as their prior-pack slice.

Do-nothing baseline: 2 of 15 agents held both Gmail and web tools, and mail-derived lines reached 2 of the 4 web specialists whenever an entity had prior correspondence.

Found in the 28 Dec audit (YED-670) and ranked first by the 1 Jan review against the Daytona agent-frameworks article (YED-689: architect, product and systems reads plus a three-model council).

## Options

| Option | For | Against |
|---|---|---|
| **A. Remove Gmail from the researchers; the parent looks up mail; code withholds mail lines from web agents (chosen)** | Removes a leg of the trifecta instead of guarding it. Keeps the `Prior correspondence` line. Enforced by a lint rule and a code check | The parent still reads raw mail (see Not in this change) |
| B. Keep the tools, add a lint exception and a prompt rule against following page instructions | No feature change | A prompt rule cannot defend a tool combination |
| C. Run the researchers in a container or hosted sandbox | Matches the article's advice | A sandbox does not stop a web fetch from carrying mail text out; the leak needs no code execution |
| D. Do nothing | Free | Leaves the path open |

## Decision

1. `company-researcher` and `person-researcher` hold `WebSearch, WebFetch` only. (`person-researcher` also loses `Read`, which its contract never used.)
2. **Rule 3 in `lint_agent_tools.py`:** an agent that holds any private-data tool (Gmail, Drive, Calendar, Slack, Granola, Notion, HubSpot, Supabase) and any way to send a request out (WebSearch, WebFetch, Bash, any other MCP server) fails CI.
3. The parent's Step 1.7a Gmail lookup now covers every Person and Company in the triage plan, new entities included, and passes the conditioner one relationship-state line per entity.
4. The conditioner keeps every mail-derived fact on the card's `Relationship state (Gmail)` line. The fan-out workflow drops those lines, and any line with a Gmail source, from every specialist's slice in code (`withholdMail`) and reports the count in its audit.
5. The synthesizer, which holds `Read` only, gets the whole pack and writes `Prior correspondence:` in the Scan head. It keeps mail out of the Evidence Set and the ledger.

## Consequences

- The web researchers stop producing `email-signal` ledger rows, so the research lane ADR-16 allowed stops adding mail-derived claims to the graph. Existing rows stay. Nothing else writes that tier from research.
- For an entity with no Notion record, the mail lookup used to happen only in the researcher. It now happens in the parent, one search per entity, outside the N=8 cap.
- `withholdMail` matches on wording (Gmail, correspondence, emailed, inbox, a Gmail permalink). It is a net under the conditioner's contract, not proof: a mail fact restated in other words on another line would pass. `test_fanout_mail_withhold.py` pins the cases it does catch with synthetic markers, and fails if node is missing.
- A line about a company that sells email products can be withheld by mistake. The cost is one lost lead for a researcher who can find it again on the web.
- The plugin repo carries its own copy of `lint_agent_tools.py`; it does not have rule 3 until it is copied there.

## Not in this change

- **The parent still reads raw mail and newsletters in Step 1.7a.** It is the most privileged context in the run. Moving that read to code (the mini's fetch-and-scrub pattern from ADR-18) is the next step and is tracked in YED-689, proposal 2.
- Newsletter and trend notes still reach the topic specialist. They are published text, not private correspondence; YED-531 moves that pull onto the inbox-refresh path.
- No sandbox or container. See option C.
