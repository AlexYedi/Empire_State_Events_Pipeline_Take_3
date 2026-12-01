# ADR-17: Event-day inbox refresh, and a newsletter → public-claim path

**Status:** **Accepted 2026-12-01** (Alex: "approve with the header gate, build YED-530"; Command Center card `r1201-inbox-path`). Builds on [ADR-11](ADR-11-retire-inbox-signal-lane.md) and [ADR-16](ADR-16-research-email-claims.md) and reverses neither: the miner stays retired, and `email_signal` stays private.
**Governs:** when the pipeline re-reads Alex's newsletter label before an event; which process may read email bodies; and the only route by which something first seen in a newsletter can reach public copy.
**Council:** Claude, Gemini and Codex, 2 rounds, verbatim in `.claude/.state/alt/council-20261201-104108/transcript.md` (private). The decisions below are their joint synthesis plus Alex's calls on the four disagreements.

## Context

On 2026-12-01 the pipeline missed Justin Thaler's a16z piece on Anthropic's module-lattice algorithms, the most relevant expert analysis for that night's security panel. It reached `Content/Newsletters` at 10:03 ET on the event day. Research had searched that label once, the evening before. The label query would have matched it, so this was a **timing** miss.

There were two more gaps:
- **Provenance.** Even if found, ADR-16 makes any Gmail-derived claim `email_signal`: private, and unsourced for public copy, although the same issue is published on the open web.
- **Trust boundary.** In Step 1.7a the parent session reads raw email while it holds write tools. That breaks CLAUDE.md invariant 5 in spirit: email is attacker-controlled text.

ADR-7's inbox lane died of non-use: one run, a cron that was never enabled, and no human surface. Any fix has to run without Alex remembering to start it, and has to show up where he already reads.

## Decision

1. **Event-day refresh, keyed to research, not to brief approval.** Research writes a watch card per event: topics, entities, thesis, the brief's open RUMOR flags, start time, and the time research read Gmail (the watermark). On the event day the refresh runs at two checkpoints, **11:00 and start − 2h**. Each runs at most once per event, and a late wake runs the latest ready one only (`inbox_refresh.py due`). It reads the label from the New York date of the watermark minus 1h, read and unread, deduped by message id. The query is day-granular because the Gmail connector returned nothing for an epoch `after:` in the acceptance replay. It advances the watermark only after a triage that completed.
2. **Tool-isolated reading.** Email bodies are read only by `inbox-reader`, in a headless run that holds Gmail `search_threads` and `get_thread` and nothing else (no built-ins, no project MCP servers, no web). The run makes two passes:
   - triage on subject and snippet, at most 8 threads;
   - one full read per candidate, returning 0–3 hits that name the watch item they change.
   Code drops any thread or message id that the run's own tool output does not contain.
3. **Bulk-mail header gate (Alex, fail closed).** A hit is eligible for the public path only if its raw headers carry `List-Id` or `List-Unsubscribe`.
   - **Code parses the headers** from a separate `get_message` RAW run. A model's report about them is never trusted. Gmail's `list:` operator cannot test for "any List-Id", and List-Unsubscribe isn't searchable, which is why it is done this way.
   - A hit without either header stays a **private lead only**.
4. **Public path: the page, never the email.**
   - `newsletter-resolver` (web tools only) receives the Subject header and the sender's display name. It never sees the body, a link or an address. It returns a URL.
   - Code accepts the URL only if it is https, a public host, and on the same site as the message's own `List-Post` host (or its List-Id domain when there is no List-Post). List-Post is compared, never fetched.
   - Code fetches the page and requires the title on it.
   - A no-tools extractor quotes the **page** against the brief's watch item (never email text). Code checks the quote verbatim.
   - What passes is a **new** `web-verified` ledger row (claim, quote, url, fetch stamp). The email row, if any, stays `email_signal`, untouched and private.
5. **Open rumors are rechecked on the web at every checkpoint,** even when the inbox is quiet. A changed status is reported once.
6. **Surface: the brief Alex already reads.** A dated "Since research ran" box is inserted above `⟦research-brief⟧` on the Event page and the `research_brief` draft, through the validated notion-writer payload. It sits in `⟦since-research⟧ … ⟦/since-research⟧` markers.
   - It is insert-only, newest on top, so the laptop and the mini never share box state.
   - Nothing is written when nothing changed.
   - No push notification in v1.
7. **Settings decided with this ADR:**
   - Checkpoints: Codex's design.
   - Push: none in v1.
   - Undated entity query at research time: deferred (Gemini and Codex).
   - Header gate: on.

## Consequences

- `notion_payload.py` gains the `⟦since-research⟧` section and one anchor form: insert before a bare start marker, with the inserted sections closed. Both are covered by the selftest.
- New files:
  - `.claude/scripts/inbox_refresh.py` (selftest)
  - `inbox-reader` and `newsletter-resolver` agents (T1 readers, no writers; `lint_agent_tools.py` clean)
  - `ops/mini-runner/inbox-refresh.sh`
  - the `inbox` job in `run-job.sh`
  - `com.esep.inbox-refresh.plist`, which Alex installs after a dry run on the mini
- The mini mirrors `.claude/.state/inbox/` and `notion-manifests/` read-only from the laptop. Run state (watermark, seen ids, checkpoints) is per machine.
- **Open:**
  - **Step 1.7a still reads newsletters in the parent.** Moving it onto `inbox-reader` is follow-up work, not done here.
  - **Graph staging of the new web-verified rows** is a manual append to the event's Evidence Set, then a Step 4.2b re-run. Automating it is follow-up work.
  - **Mini auth (unverified).** Headless Gmail-connector access on the mini under the long-lived token has not been tested; the dry run checks it before the plist is installed.
- **Measurement (null baseline: today's pipeline surfaces 0 post-research newsletters):**
  - Acceptance is the 2026-12-01 replay: the a16z message must be a hit and must clear the gate, the resolver, the title check and the quote check.
  - Then two live weeks, raw counts against the frozen original brief: runs due vs run, hits, hits that changed a question or a draft, public claims verified, review minutes, misses Alex finds by hand, and private leaks (must be 0).
