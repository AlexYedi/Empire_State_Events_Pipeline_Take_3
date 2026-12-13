# ADR-18: Email as a near-real-time channel, slice one: hiring + information (email is a pointer, not a source)

**Status:** **Accepted 2026-12-05** (Alex merged the build, PR #476, `67e7b09`). Proposed the same day: Alex made every choice below in YED-569 (council 5 Dec; his decisions and thresholds are in that issue's comments).
**Supersedes [ADR-11](ADR-11-retire-inbox-signal-lane.md) for this lane only:** ADR-11 retired the `/scan-inbox` miner. That retirement stands: nothing archived comes back, and no `gmail.modify` scope returns. This ADR opens a different, read-only lane in its place. It builds on [ADR-16](ADR-16-research-email-claims.md) (`email_signal` stays private) and [ADR-17](ADR-17-inbox-event-day-refresh.md) (the only public route is a web-verified page), and reverses neither.
**Governs:** how Gmail is read on a schedule, which process may read email bodies, what is written where, and how the lane is measured and revisited.
**Council:** Claude (Fable), Gemini and Codex, blind then cross-answered: `.claude/.state/alt/council-20261205-044226/transcript.md` (private).

## Context

The inbox gets about 125 threads a day, and roughly 20% carry signal: hiring mail, and newsletters with dated developments that bear on the week's events and job processes. Today the pipeline sees none of it outside research's one-off searches and ADR-17's event-day refresh of one label. The null baseline is therefore **0 email items surfaced per day**.

ADR-7's lane died for three reasons, and the council agreed a cron alone would not have saved it:
- nothing scheduled it (one run in total);
- a human approval gate sat on every write;
- no consumer read what it wrote.

## Decision

1. **Email is a pointer, not a source.** An email can tell the system that something happened. Public copy still needs the publisher's page (ADR-17's web-verified path). Email-only facts land as private `email_signal` claims (ADR-16) and nowhere public.
2. **Read-only credential, deterministic fetch.** A Google Cloud OAuth client owned by Alex, in production status (a "testing" app's refresh tokens die after 7 days), holds one scope: `gmail.readonly`. `gmail_auth.py` runs the consent once on the laptop, refuses any other scope, and streams the token over ssh to `~/Developer/esep-private/` on the mini (mode 600, outside git). The fetch (`email_channel.py fetch`) is Python with a history-ID cursor; no model runs in it, and it never follows a link.
3. **Code filters first, in this order:** the ADR-9 denylist (sender, domain, label); CI and tooling mail; LinkedIn job-alert digests; IRL events (Luma, Eventbrite, Partiful and similar; out of scope, because Luma is the IRL engine); webinars (dropped from slice one); personal mail; marketing and retail. Survivors are **hiring** (ATS senders, LinkedIn InMail, live-process companies from the Roles DB, recruiter language) and **information** (the `Content/Newsletters` label or an allowlisted sender).
4. **One tool-less reader.** `email-triager` (sonnet) runs with `--tools ""`, no MCP and project settings only; the 2026-12-05 dispatch's init event shows 0 tools and 0 servers. It receives bodies with addresses, phone numbers and links scrubbed, plus the coming week's context: Going/Pending events from Notion, research watch cards, live Roles, and the graph's topic and company names. It returns one manifest. Code checks every id, enum, length and calendar reference, and scrubs any contact detail. **The parent does every write.**
5. **Taxonomy:** lane (hiring / information / noise) × timing (calendar-linked / time-sensitive / evergreen).
   - Hiring → card.
   - Information, calendar-linked → card + graph.
   - Information, time-sensitive → card + graph + the current-events queue (extra research; a new format ships one pilot draft, then pauses).
   - Information, evergreen → graph only, no card.
6. **Cadence (Gemini's design).** A 06:30 catch-up and a 17:30 close-out run the reader. Code-only polls run every 30 minutes in between, and the model wakes on a poll only for hiring mail (new, or retrying after a failed reader run).
7. **Surface: one card a day, at most 7 items, tagged act / knew it / noise.** Hiring and calendar-linked items take the urgent path: a same-day ping, once per message.
   - **Delivery.** Headless runs cannot reach the Command Center artifact (verified 2026-12-05: a `claude -p` init event carries no artifact tools, with connectors on or off). So the card is written as the exact `actions/em-<date>` document. It reaches Linear unattended, and the Command Center through any session (`email_channel.py cc-ops`). Alex picks the primary route (Command Center card `em1205-card-route`).
   - **Delivery windows (what reaches Alex when).** Hiring and calendar-linked: a ping on the run that reads them, within 30 minutes from 06:30 to 17:30. Mail after 17:30 is read at the next 06:30 catch-up. Time-sensitive information with no calendar link: next morning's card, not a ping. Widening the urgent path to deadline-bearing information is Alex's call, not a default. Evergreen information: graph only. The card is sent only after a clean reader pass; a failed run leaves it queued for the next clean batch.
8. **Automatic sender pruning, reversible.** Information senders with ≥8 reads, ≥75% noise, 0 citations and no act / knew-it tags go to graph-only. Senders already graph-only at ≥90% noise go to skip.
   - Hiring senders are never pruned.
   - Every move is on the Monday hygiene list with its undo (`sender --restore`, which also pins the sender).
   - Unsubscribing stays manual, because the system never follows email links.
   - Cutting a whole category goes through a revisit card and Alex's order.
9. **Recall audit by another model family (Gemini, through `second_opinion.py` and its public gate).** Every Monday it grades 20 dropped threads: metadata and snippet only, scrubbed, never denylisted mail. Escalation (accepted 5 Dec):
   - any hiring or calendar-linked miss pings the same day;
   - information pings below 85% rolling 4-week recall;
   - a monthly 5-item spot-check of carded items pings below 80%.
10. **Revisit triggers, never kills.**
   - Information: 0 citations of email claims in 1 week.
   - Hiring: 0 card items tagged act in 4 weeks.
   - Card: engaged on fewer than 5 of 14 days.
   A trigger raises one diagnostic card covering sources, extraction and consumption, plus options with a recommendation. The kill order is always Alex's.
11. **Heartbeat from outside the job.** A separate launchd job alerts when no run has landed for 2 hours inside 07:00–19:30 ET.

## Consequences

- **New files:**
  - `.claude/scripts/gmail_auth.py` and `.claude/scripts/email_channel.py` (selftests)
  - the `email-triager` agent
  - `ops/mini-runner/email-channel.sh`
  - the `email` and `email-heartbeat` jobs in `run-job.sh`
  - `com.esep.email-channel.plist` and `com.esep.email-heartbeat.plist`, installed by Alex after a dry run on the mini
- **Private state lives under `.claude/.state/email/` on the mini:** cursor, queue, sender ledger, card files, the metadata log the audit samples, and audit grades. Bodies exist only inside a run directory, scrubbed.
- **Graph rows:** `claim` with `lane = email_channel`, `provenance_tier = email_signal`, `visibility = private`, `status = candidate`. Each key is a sha256, so a re-run inserts nothing twice. No DDL is needed: there is no lane FK, and `lane_registry` is untouched.
- **Measured cost (5 Dec replay):** about 140k tokens a day for hiring plus information. The 2026-12-05 dispatch read 4 items for 16.7k input tokens.
- **Open:**
  - **Card delivery route:** Alex's pick (decision 7).
  - **Current events.** The queue fills, but the extra-research step and the one pilot draft are follow-up work (YED-574). Until then, time-sensitive items reach the card and the graph without web verification.
  - **`agy` on the mini:** the audit's Gemini seat must be signed in there. If it is not, the audit logs "did not complete" and the job still passes. It is checked in the dry run.
  - **Citations:** they count `claim_usage` only. Content drafted from a card item without a recorded usage is invisible to the information trigger.
- **Measurement:** null baseline is 0 email items surfaced per day and 0% recall.
  - The first two live weeks report raw counts: items carded, urgent pings, tags (act / knew it / noise), claims written and cited, auditor misses, and private leaks (must be 0).
- **Reversing:** stop the two LaunchAgents, delete the token, and revoke the grant in Google Account settings. Write a new ADR to record it.

## Status history

| Date | Status | Note |
|---|---|---|
| 2026-12-05 | Proposed | Written with the YED-571 build. |
| 2026-12-05 | Accepted | Alex merged PR #476 after two live dry runs on the mini (no writes, no Linear). |
