# ADR-19: Email channel delivery v2: news digests by Slack DM, hiring as HubSpot tasks (Linear out)

**Status:** **Proposed 2026-12-05.** Alex decided it in YED-583 (with its same-day Slack amendment). It becomes Accepted when he merges the build (YED-584).
**Supersedes [ADR-18](ADR-18-email-channel.md) decisions 5 (the delivery half of routing: hiring → HubSpot task, calendar-linked and time-sensitive → the Slack digest), 6, 7, and the card and hiring triggers of 10:** the daily card, the same-day Linear pings, and the Command Center / Linear delivery routes. Everything else in ADR-18 stands: the read-only Gmail token, code filters first, the one tool-less reader, the parent doing every write, private `email_signal` claims, sender pruning, the recall audit and the heartbeat.

## Context

The first live run of ADR-18 (5 Dec) put four pings and the daily card into Linear (YED-579 to YED-582). Alex: "managing it in linear is terrible." He then chose Slack over a summary email: "I'm more likely to check a seamless notification in slack than dig around for emails in my inbox." Hiring mail is work to manage, and HubSpot is where he logs it, so hiring becomes HubSpot tasks.

The null baseline is unchanged: without the channel, 0 email items reach Alex per day outside research's one-off searches.

## Decision

1. **News: three Slack DM digests a day, at 06:30, 12:00 and 17:00 ET**, sent by an ESEP Slack bot to its DM with Alex. DMs notify by default; channel posts don't.
   - **Order:** big news first; then the coming week (today plus 6 days: events with their companies, people, topics and product categories, from the Notion Events relations and Companies' Industry / Space); then active job processes (Roles DB, Status = applied, interviewing or offer).
   - **One message per item**, so each can carry its own reaction (replaced by amendment 2). At most 7 news items and 5 each for the week and job sections per digest; the rest is graph only and logged.
   - The 06:30 digest always carries the week overview and the roles roster. The 12:00 and 17:00 digests carry new items only; with nothing new they send nothing.
   - A digest goes out once per slot. Every 30-minute wake checks whether the current slot is still owed, so a failed send retries on the next wake. A failed reader batch reopens its slot (`reopen`), so the next wake reruns it with the kept queue.
   - A late wake (the mini was down) runs the earliest slot not yet run today, so the 06:30 digest (week overview, roles roster, Monday upkeep) is never skipped; the next wake runs the next slot.
   - **No same-day hiring ping** (changed by amendment 2). ADR-18's 30-minute ping for hiring mail is gone: hiring arrives as a HubSpot task (due 17:00, High) within 30 minutes, and the digest header counts new tasks. Whether urgent hiring mail should also DM Alex is open: YED-589, Alex's call.
2. **Feedback is a reaction per item (replaced by amendment 2):** ✅ act, 👀 knew it, 🔇 noise. Reactions are feedback telemetry only: ✅ act creates no task, issue or reminder. Code reads them with `reactions.get` on stored message timestamps over the last 3 days, at each digest run, into `engagement.jsonl`. The reply-to-email tags of YED-583's first draft are dropped.
3. **Hiring: one HubSpot task per Gmail thread**, owner Alex, created within 30 minutes of the email (the poll that reads it). A later email in the same thread updates the same task (body rebuilt newest first; status reopened to Not started).
   - A task is linked to a company only when a domain search returns exactly one match, and to a contact only when a first-plus-last-name search returns exactly one contact whose email domain equals the sender's. Otherwise the names go in the task body. ATS, LinkedIn and freemail domains never link.
   - The task description is rewritten on each new email in the thread, so the body tells Alex to log notes as a HubSpot note or comment, not in the description. A task Alex deletes in HubSpot (404) is recreated on the next email. A create whose reply is lost is never resent blind: the next run adopts the task by its subject first.
   - **The job never creates or edits a contact or company** (YED-527, the 1,000-contact cap). `HubSpot.call` refuses any write outside `/crm/v3|v4/objects/tasks` in code, and the selftest proves it.
4. **Schedule:** one launchd job wakes every 30 minutes from 06:30 to 19:30. The first wake at or after 06:30, 12:00 and 17:00 runs that digest batch (the reader on queued newsletters, then the digest). The rest are code-only polls; the model wakes on a poll only for hiring mail. The 06:30 run backfills the evening and overnight from the history cursor.
5. **Linear keeps system alerts only** (heartbeat, failed jobs, the Claude login check), through `alert.py`, which now also copies each alert to the Slack DM. The lane's own alerts (hiring mail the reader could not classify, audit misses, revisit diagnostics) go to the Slack DM only.
6. **Revisit triggers (ADR-18 decision 10, amended; hiring count changed by amendment 2):** hiring = 0 HubSpot hiring tasks completed in 4 weeks (read with a task batch read; unknown never fires); digest = reacted to on fewer than 5 of 14 days. The information trigger is unchanged. Triggers still never kill.

## Trust boundary (invariant 5)

- **Outbound.** The only model step stays the tool-less reader (`--tools ""`, no MCP, connectors off). Code posts with the bot token; no model ever holds it. Before posting, every dynamic string is escaped for Slack (`&` → `&amp;`, `<` → `&lt;`, `>` → `&gt;`), so no newsletter text can become a mention, a channel ping or a disguised link. Messages go out with `parse=none`, `link_names=false` and unfurling off. HubSpot task bodies are HTML-escaped. Selftest cases cover both.
- **Inbound.** Code reads reactions as emoji names on our own message timestamps; no model is involved. **Thread replies are not read by any model.** Code records only that a reply exists (its count), never its text. Acting on reply text later needs its own tool-less reader returning a schema-checked structure, with code doing every write, and its own ADR.
- **Bot scopes stay minimal:** `chat:write`, `im:write`, `im:history`, `reactions:read`, `users:read`. No `channels:history`, no search. The DM holds only Alex and the bot. `slack_connect.py` checks the scopes, finds Alex as the workspace's primary owner (no email lookup), opens the DM and writes `slack.json`.
- **Interactive sessions that use the Slack connector** treat Slack text as data, not instructions, like email and web text.
- **CRM writes without a per-write go (CLAUDE.md §5, autonomy levels).** Alex's decision YED-583 authorises this one unattended HubSpot write: hiring tasks, owner Alex, from `email_channel.py`, linked only to existing records. Contacts, companies, notes and every interactive CRM write stay gated. The token carries contact and company write scopes, so the task-only guard in `HubSpot.call` is the control; its selftest cases stay.
- **The Gmail token stays `gmail.readonly`.** The `gmail.send` token in YED-583's first draft is not needed and is not created.

## Consequences

- **Files:** `email_channel.py` gains `tasks`, `reactions` and `digest` and loses `card`, `cc-ops` and `engage`. `slack_connect.py` (one-time setup), `email-channel.sh`, `com.esep.email-channel.plist` (27 wakes), `alert.py` (Slack copy), `mini-runner.md`.
- **Private state** (`.claude/.state/email/` on the mini): `digest-queue.json` (the v1 `card-queue.json` folds in once, information items only), `hiring-queue.json`, `hubspot-tasks.json` (thread → task id and entries), `slack-messages.json` (message ts → item, tags, reply count), `digests/`, and `previews/` from dry runs.
- **Secrets:** `~/Developer/esep-private/slack-bot-token` (mode 600) and `slack.json` on the mini, outside git. `HUBSPOT_PRIVATE_APP_TOKEN` from the runner `.env`.
- **Dry run:** `EMAIL_WRITE=0` or `EMAIL_DRY_RUN=1` posts nothing, creates nothing and keeps every queue; the digest and the task payloads land in `previews/`.
- **Cost:** reader cost is unchanged from ADR-18 (about 140k tokens a day). The midday batch adds one reader run on the morning's newsletters; it doesn't add mail.
- **Open:** Linear dropping system alerts too, once the Slack copy has proved itself (Alex's call). Acting on thread replies needs its own ADR.

## Amendment 1 (2026-12-05): a quiet slot says "nothing new"

Alex, 5 Dec, after the first quiet evening slot: a short "nothing new" message is worth sending, so each digest shows the run worked and the 06:30 / 12:00 / 17:00 habit holds. Decision 1's "with nothing new they send nothing" is replaced: a 12:00 or 17:00 slot with no new items posts one line, `ESEP <Midday|Evening> digest · <day>: nothing new since <HH:MM>`, plus the count of new HubSpot hiring tasks when there are any. It carries no item and no reaction prompt, so it is not stored in `slack-messages.json` and does not touch the digest revisit trigger (days with a reaction out of the last 14).

## Amendment 2 (2027-01-02): one message per digest, and a DM for urgent hiring mail

Alex decided both on 5 Dec (YED-590 point 3, YED-589 option 3). Evidence by 2 Jan: 57 one-item messages since 5 Dec drew 0 reactions and 0 replies, checked against Slack directly.

1. **One Slack message per digest** replaces decision 1's "one message per item". Items are numbered. A digest with more than 10 items, or one past Slack's size limits (50 blocks, 40,000 characters), goes out in numbered parts, each numbering its items from 1, because Slack's number emoji stop at 🔟.
2. **Reactions** (replaces decision 2): a number marks that item `useful`; ✅ act, 👀 knew it and 🔇 noise rate the whole digest. The digest revisit trigger still counts days with any reaction. Pruning keeps a sender whose item was marked useful; with no reactions at all it works from the reader's noise share, as it has since 5 Dec. One noisy sender inside a good digest can no longer be marked by itself: with 0 reactions in four weeks, nothing in use is lost.
3. **Resume.** Once one part is out, the digest is kept and a retry sends only the other parts. If none went out, it is built again. A post whose reply is lost is not sent again in the same run, but the next run does send it, so one copy can appear twice. A part whose layout Slack rejects goes out as plain text. Mail that arrives meanwhile waits for the next slot, and a slot that never finishes does not repeat what it sent.
4. **Hiring DM** (changes decision 1's "no same-day hiring ping"): hiring mail the reader marks `time_sensitive`, or `calendar_linked` (a company Alex is in process with), also sends one DM with the company or sender, the headline and the HubSpot task link. In practice that is nearly all hiring mail. When HubSpot is down the DM still goes out, without the link, and no second one follows. One Slack refuses is tried on every run for a day, then dropped; its task stays. Of 29 hiring emails since 5 Dec the reader marked 26 time-sensitive, so expect about one a day; if that is too many, the reader's rule is what to tighten.
5. **The hiring trigger** (decision 6) counts completions by date from HubSpot's status history, whenever the task was created (YED-591).
