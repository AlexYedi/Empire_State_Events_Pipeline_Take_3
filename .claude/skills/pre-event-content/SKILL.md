---
name: pre-event-content
description: Generate pre-event content for NYC AI/tech events from completed research briefs. Produces LinkedIn posts (personal and "The Upcoming Week" roundup), speaker/host connection request notes (200-char free-tier cap), prepared questions, and X (Twitter) pre-event drafts (1 single post + 1 thread, E-05). Writes to Notion Content Drafts database. Use when Alex says "draft pre-event content for [event]", "write the LinkedIn post for [event]", "DMs for [speaker/host]", "connection notes for [speaker/host]", "Sunday roundup post", or anything similar. Requires a completed research brief in Notion.
---

# Skill: Pre-Event Content Generation

Generate pre-event content for NYC AI/tech events based on completed research briefs.
Produces LinkedIn posts, speaker/host DMs, and prepared questions. Writes to Notion
Content Drafts database.

**Prerequisites:** The event must have a completed research brief in Notion (generated
by the event-research skill). The skill reads from the brief — it does not do its own research.

**Reference files (read before generating any content):**
- `.claude/references/audience-north-star.md` — **top-level ethos**: mission (democratize access), embedded-expert-correspondent persona, the three floors (Receipts / HM-Activation / Anti-Goodhart), and the Learn-More Set. The style-guide + anti-patterns codify its operative rules.
- `.claude/references/content-style-guide.md` — voice, tone, post architecture, audience, formatting
- `.claude/references/content-anti-patterns.md` — words, phrases, and patterns to avoid
- `.claude/references/outreach-templates.md` — **200-char connection request note patterns** (Patterns 1-3), anti-patterns, personalization rubric, character-count discipline

**Craft references (load when entering the relevant step; the `alex:*` ones are plugin skills, invoked via the Skill tool):**
- `alex:brand-storytelling` — narrative arcs, "5-second moment," movement framing → used in Step 2 + Step 3
- `alex:message-architecture` — Promise → Proof → Hook → CTA, hook formulas → used in Step 3
- `.claude/skills/content-patterns/visual-briefs.md` — carousel-as-narrative pattern, four arcs, per-slide schema, quality gates → used in Step 3b
- `alex:cold-email-personalization` (+ its `assets/`) — custom-signal openers, scoring rubric, QA checklist → used in Step 4

The imported skills *augment* but do **not override** the existing reference files. When guidance conflicts (e.g., voice rules), `content-style-guide.md` and `content-anti-patterns.md` win. Imported skills supply structure and rigor; the references supply Alex's voice.

---

## Input

Alex provides one of:
- An event name (skill fetches the research brief from Notion)
- A pasted research brief (if generating outside the Notion workflow)
- A list of events for The Upcoming Week post

Optional: **`--no-graph`** skips the room block (Step 1.3c), the follow-up question search (Step 1.9) and the Step 6 room-claim usage logging. It is the pilot's control arm (YED-567). `/check-new-events --no-graph` passes it here.

---

## Step 1: Load Context

1. Read all three reference files listed above
2. Fetch the research brief from Notion (search Content Drafts for the event name, Content Type = research_brief)
3. Extract from the brief:
   - Event name, date, location (virtual vs. in-person)
   - Topics with Current Events, Opportunities, Challenges, Use Cases, Top Questions
   - People with roles, POVs, connection angles
   - Companies with recent developments
   - Documentarian angle
   - **Verification Flags / provenance exclusions (v1.2, YED-132)** — the brief's `Verification Flags` section AND, if a `prior_context_pack` Content Draft is linked to this Event, its `UNVERIFIED` and `do-not-cite` items. These are the claims that must NOT flow into public copy as fact.
3b. **Pull prior posts on the theme (YED-208).** Pick the post's 1–3 themes from the fixed list and run the back-catalog query in `content-style-guide.md` → *Variants and prior-post callbacks*. Carry the hits into Steps 2–3 as callback candidates.
3c. **Load the room block (YED-567), unless `--no-graph`.** From the linked `prior_context_pack`, take the Continuity Ledger's `From earlier rooms` lines: first-hand claims from earlier rooms, each with speaker, event, date, `c:` id and flags. They ground the Step 1.9 forks. Keep every flag visible. An `identity unverified` line grounds nothing until its source is checked. A pack without the subsection (older run, or researched with `--no-graph`) means no room block: say so at 1.9. The Upcoming Week roundup never reads it.
4. Confirm with Alex what content types to generate for this event:
   - The Upcoming Week post (only if multiple events queued for the week)
   - Pre-Event LinkedIn post
   - Speaker/Host DMs
   - All of the above
5. **Check for an `## Author Steer — [date]` block** on the Event page (from the `steering-interview` skill). If present, honor it: answer #1 steers the content/angle/what-to-avoid, #2 steers structure/format, #4 is context to keep top of mind, #5 is the audience, and #6 or the pre-event `Personal line` is Alex's own line for any variant. If no steer block exists and Alex is present, offer to run `steering-interview` first ("anything you want to steer before I draft? or skip").
6. **Build the provenance exclusion list + apply it as a standing rule (v1.2, YED-132).** From the Verification Flags + `prior_context_pack` items collected in (3), assemble this run's **do-not-assert list**. Standing rule for Steps 2–5: **no item on the exclusion list appears in public copy as a stated fact.** For each, choose exactly one — (a) **drop it** (default; a `do-not-cite` benchmark like unverified deliverability stats is dropped, never paraphrased); (b) **attribute it explicitly** to its primary source, and only if one exists ("Attention's own release says…"); or (c) **soften to Alex's own observation**, never a factual claim about the firm/person (the source-check rule, CLAUDE.md §6). Thesis/positioning claims default to (b) or (c), never bare assertion. Surface the honored exclusions at the Step 6 write — a one-line `Excluded per provenance: […]` — so Alex sees what was kept out and why.

---

## Step 1.9: Sharpen steer (steering-interview Touch 2) — before any generation

The research brief is now loaded (Step 1) — that's the prep. **Before drafting** the Upcoming Week
post, the per-event post, notes, or questions, run **Touch 2 of `steering-interview`**
(`.claude/skills/steering-interview/SKILL.md`): derive **≤3 genuine forks from what the brief
surfaced** and put them to Alex — e.g. *"the brief found a non-obvious angle on [X] that isn't in
your usual framing — make it the hook, or keep the event-forward frame?"*, *"two speakers you'd tag
have opposing takes on [Y] — which do you foreground?"*, *"which segment is this one for — the fork
changes how far each variant leans into its reader?"* Grounded in a brief section, never generic
(prep-then-ask). If the brief has no real fork, say so. **Fork or not, settle the personal line (Touch 2 rule 5).** Keep the loop open; persist
the forks + Alex's calls into the `## Author Steer` (Sharpen) block and honor them below. Skippable.

**Forks from earlier rooms (YED-567).** When the Step 1.3c room block holds a line that bears on this event,
offer at least one fork grounded in it: *"[speaker] argued X at [event] — build the post on testing that here,
or keep the event-forward frame?"* Write each fork's `c:` ids into the Author Steer block, and later into Step
5.5's `ledger.json` as the claim's source, so they travel in the draft's working notes and audit toggle. If
Alex picks a **new** angle the room block doesn't cover, you may make **one** follow-up call:
`.venv/bin/python .claude/scripts/retrieve.py --ask "<≤45 chars, no names>" --json --exclude-document <this
event's research_brief doc id>`. Check its audit the same way as research does (`rpc_status`, `semantic: FAILED`
→ say "graph pull degraded"). Never make that call in a pilot paired run (the steer stays frozen across arms) or
with `--no-graph`.

(Touch 1 / Aim ran earlier — the pre-research intake at Step 1.5 or via `/check-new-events` Step
6a.0. This is the post-brief Sharpen touch.)

## Step 2: Generate The Upcoming Week Post (if requested)

**When:** Sunday (or week-open) post covering events for **the coming week only**.
**Input:** Multiple event research briefs (one per event that week).
**Sources = the briefs only (Alex, 2026-09-27), plus the light check for Alternative events (Alex, 2027-01-02).** The room block and any `--ask` call never feed the roundup. Draw each event's unit from its research brief (Quick Take + Verification Flags), the same way for every event. Do NOT read or align to the per-event pre-event drafts or their Author Steer, and do not flag "roundup angle doesn't match the event's own post" as a gap.
**Length:** Long-form, up to the 3,000 cap. Each event unit gets the room it needs; no target below the cap.

> **The roundup's job is to SET THE TABLE — not to take a side (rule added 2026-05-30, Upcoming Week post review).** This is the single most important thing about this format. The roundup calls out the topics, gives a brief state-of-the-union, and surfaces the genuine tensions in the field — **without taking a position on them.** Per the stance-license rule in `content-style-guide.md`: a viewpoint needs room for context + analysis to be worth anything, and a synopsis has none. **A hot take in a synopsis = zero value** (social-media slop / unearned posturing). Bold POV is deferred to the per-event and post-event posts, where there's space to earn it. Do NOT editorialize, do NOT declare winners, do NOT append a clever interrogation ("the number worth interrogating: X") to a synopsis — see `content-anti-patterns.md` (editorial kicker, taking-sides, self-as-protagonist).

**Before drafting, load `alex:brand-storytelling`** — but apply it for *framing the week's through-line*, NOT for manufacturing a thesis you then argue. The "movement/five-second-moment" lenses set the frame; they do not license a side.

### Structure

```
HOOK — Lead with the REAL, NAMED, CURRENT frame (e.g., "It's NYC Tech Week") and the
       ABUNDANCE, then narrow. Decenter the self — the events are the subject, Alex is
       the curator, NOT the protagonist. Surface the through-line / shared question the
       week's events collectively raise, posed as a QUESTION or a tension, not a verdict.
       Model: "Hundreds of events for NYC Tech Week — the seven worth watching are…"
       (NOT "Seven rooms on my calendar…" — that centers Alex and reads as a brag.)

Group the post by day. Within a day: Going, then Pending, then Alternative.

FOR EACH GOING EVENT (set the table — tight):
  - Event name + date + format (in-person / virtual)
  - 2-3 sentence synopsis = TOPIC + brief STATE OF THE UNION + the genuine TENSION
    that already exists in the field:
    * What's happening / who's on stage / the concrete facts (the informative core).
    * The state of the union: what's dominating the conversation in this space right now.
    * The tension/open question that exists in the FIELD — attributed to the field, not
      to Alex, and left OPEN. ("The field is split — X has shown A; Y just bet on B.")
    * Then STOP. No verdict, no "here's what I'd ask," no editorial kicker.
  - **Learn-More Set: 3–5 curated resources** (papers, company announcements, speaker writing, publications on the topics/tech/companies/people) → first comment; mandatory every post; **≤1,250 chars per comment** (Learn-More first, sources as a reply; see `content-style-guide.md` → The Learn-More Set)

PENDING EVENTS, under their day (if any):
  - At least one line for EVERY Pending event (applied / waiting on approval). Tag the event
    team where you can: tagging Pending events here has gotten Alex approved for them (2026-11-09).
  - Same table-setting treatment, lighter touch. In the roundup, never state which events Alex will attend, Going or Pending (FID-07).

OTHER GREAT EVENTS, closing their day (if any):
  - Close that day's events with one line: "Other great events to check out on [Day]:", then
    each Alternative event with what it is and who it is for. Tag the host where you can.
  - Why: readers have different interests, and not everyone gets into every event. Present
    these as good options in their own right, never as leftovers or events Alex is skipping.
  - A day with only Alternative events still gets this line, as "Great events to check out on [Day]:".
  - Facts come from the light check in Step 3, run once for the whole week. No synopsis, no
    tension, and no carousel slide of their own.

CTA:
  "If you can't make it or aren't in the NYC area but have a question you wish you could
  ask, connect and message me. If I'm in the room, I'll ask it. If you're going to any of
  these, say so, happy to connect before."
  (Conditional since 2027-01-02: the post now lists events Alex won't be at. Never promise
  to ask a question or meet someone at a specific event.)
```

**Scope discipline (added 2026-05-30):**
- **This week only.** Events outside the coming week (e.g., the following week) do NOT belong in this roundup — drop them or hold for the next one.
- **Going, Pending and Alternative events.** Going events lead; every Pending event still gets at least one line (2026-11-09); Alternative events close their day, under the heading above. Before drafting, check every candidate event against the three calendars: one that is on none of them comes out. If a calendar can't be read, say so in the hand-off.

**Generate 3 variants by reader** (Alex, 2026-12-02; `three-model-content-loop.md` §1): **A** for hiring managers and potential buyers (commercial judgment), **B** for sales and technical leaders in AI (practitioner depth), **C** speaks to the reader (plain language, every term explained). The roundup still sets the table in all three: the readers change the altitude, not the stance. *(Connection notes stay at 2, A/B, anchored to two signal types.)*

### Quality Checks
- One clear point per synopsis, with enough support to deliver the research; every metric carries its baseline
- **Each synopsis SETS THE TABLE — states the topic + state-of-union + a field tension, takes no side, and ends without an editorial kicker** (the highest-priority check for this format)
- **Decentered self — the events/field are the subject, not Alex; no "I/me" that reads as a brag** (scan every first-person word and cut the ones that center Alex)
- **Scope correct — only this week; Going events lead, every Pending event has at least one line, every confirmed Alternative event is listed under its day or named in the hand-off as cut for space**
- Each synopsis passes the "So What?" test *without* needing a hot take to get there
- 2-5 relevant hashtags at the end
- Emoji used sparingly as structural markers
- **Character budget (added 2026-06-10):** the whole roundup is **≤ 3,000 chars** (LinkedIn hard cap); no target below it (Alex, 2026-09-28). Count it and cut only if over 3,000, BEFORE presenting. Sources/deeper links go to the first comment, never inline. Show the count on hand-off. See `content-style-guide.md` → LinkedIn Character Budget.

---

## Step 3: Generate the Pre-Event Day Post

**When:** One post per day that has events, typically a few days ahead (Alex, 2026-11-09, "going forward for every event"). Order for a week: the Upcoming Week post first, then the day posts.
**Length:** Whatever the argument needs, up to the 3,000 cap.

**Day shape (2026-11-09):**
- **The Going event is the main post.** Everything in the structure below is about it.
- **That day's Pending events** go at the end, under the exact line `Additional notable events today:`, one or two lines each.
- **That day's Alternative events** (Alex, 2027-01-02) follow the Pending ones in the same block, one or two lines each: what the event is and who it is for. These are events he does not plan to attend but wants to share with the community.
- **A day with no Going event** (nothing confirmed): every Pending event gets equal billing, with some analysis of each. Alternatively, find a through-line that promotes them all. Alternative events stay in the closing block. A day with only Alternative events gets no day post.
- Only the post's own Going event may say Alex is going (FID-07 exception); never a Pending or Alternative event, and never a list of which events Alex will attend. Never say he is skipping one.

**Sequencing gate: check before drafting.** A day post synthesizes the Going and the Pending events, and the two calendars are researched in separate sessions. Do not start a day's post until research is finished for **every** Going and Pending event that day: each has a completed brief on its Notion Event page. If one is still running, stop and report which one. Do not draft around the gap. Alternative events never hold this gate: they need only the light check below.

**Once the gate passes, find the Alternative events and light-check them.** This runs in the parent session, which holds the calendar connector.
1. List the events for the day (day post) or the week (The Upcoming Week) on the Google Calendar named exactly "Alternative Events" (get its ID from `list_calendars`). If it can't be found or read, say so in the hand-off; never report it as "none". Skip any event that is also on the Going or Pending calendar that day.
2. Send one `alex:research-analyst` dispatch for all of them, passing only each event's public title, date and event URL. It confirms from the event page or the host's own site: still on, date, host, speaker (if any), topic, intended audience and how to get in (open, approval, waitlist, sold out, invite-only), with a source URL per fact.
3. Put each fact and its URL in the claim ledger (`three-model-content-loop.md` §2), so the editors and the source check can see it (FID-03). Leave out any fact it can't confirm. Leave out an event that is cancelled, moved to another day, can't be confirmed, or is sold out or invite-only, and name it in the hand-off. Say so in the line when an event needs approval or has a waitlist.
4. Over the 3,000 cap (either post): trim the variant's own body first if only that variant is over. Otherwise shorten the Alternative lines, then drop them (approval and waitlist events first) and name them in the hand-off, before touching the Pending lines. Remove a heading left empty.

The Upcoming Week usually runs first: its ledger, with the source URLs, is in the audit toggle of its Notion draft. A day post still does step 1, reuses those facts, reconfirms that each event is still on and open, and runs the full check on any event added since. Alternative events appear in The Upcoming Week (Step 2), the LinkedIn day post and the day post's carousel: not in X drafts or the first comment. They get no `/event-deep-research` run, Notion Event page, connection notes or prepared questions.

> **This post is the FIRST HALF of a deliberate two-part arc (rule added 2026-09-11 — canonical: `content-style-guide.md` → "The pre→post arc").** Structure it **macro → micro → implications**:
> 1. **Table-set the topic** — its current state, the trends, the recent developments.
> 2. **Dig into the specific perspective** the event description and the person presenting bring to it.
> 3. **Discuss that perspective's implications in the broader context.**
>
> Stance-license is **medium — structured, not a hot take.** You have deep Field Guide research, so the post is *substantiated* (not a lightly-held question) — but you were **not in the room**: **open the question, do not resolve it.** The reality-check (what was actually said, where the room agreed, where it argued) belongs to the **post-event post**, which cashes this setup against what actually happened.
>
> **Editorial steer overrides these defaults.** Step 1.9 (`steering-interview` Touch 2) and Alex's direction for the specific event/week lead — this format is collaboratively steered by design.

**Before drafting, load both:**
- `alex:brand-storytelling` — for the post's narrative arc. Apply **"Start in the middle of the action"** (Merci Grace) — open inside the tension, not with setup. Apply **"Problems beat successes"** (Jason Feifer) — the post's insight should orbit a real problem in the topic, not a celebration of progress.
- `alex:message-architecture` — for hook bank structure. Use the framework's **hook formulas** (question / contrarian / stat / story) to generate variants below. The Hook-Context-Insight-CTA architecture below maps to message-architecture's Audience → Promise → Proof → CTA.

### Structure

Follow the Hook-Context-Insight-CTA architecture from the style guide:

```
HOOK — First 1-2 lines. The question to the reader goes in the opening lines (FMT-17),
       alone or right after a surprising stat, a specific detail from the research,
       or a framing that makes someone stop. NOT "I'm excited to attend..."

CONTEXT — Why this event/topic matters right now. Connect to a broader trend or
          recent development from the research brief. This is where 2-3 data points land.

INSIGHT — The ONE thing. One deeply considered observation or one genuinely novel
          question about the topic. The thing that would make an expert pause.
          This is the entire value of the post.

CLOSE — one line, no verdict. The post's question to the reader is already in the
        opening lines (FMT-17); the close can come back to it.
```

**Generate 3 variants by reader** (Alex, 2026-12-02; replaces A–D; `three-model-content-loop.md` §1):
- **Variant A, for hiring managers and potential buyers.** Commercial judgment: what the Going event's question means for a company deciding to hire or buy. Business-level technical depth. This variant carries the hiring-manager angle.
- **Variant B, for sales and technical leaders in AI.** Practitioner depth: the mechanism, the trade-offs, what they would do differently. Higher technical awareness.
- **Variant C, speaks to the reader.** The person who missed the room: plain language, every term explained, the same evidence.

Each opener is a pattern break: a take, a number with its baseline, or a specific question, using a hook formula from message-architecture. **Before writing, read and follow the Drafting order in `three-model-content-loop.md` §1**: shared evidence first, then each variant from its own reader's decision or question. If two variants make the same point once their opening lines are removed, redraft one.

**Personality.** Never invent a joke, confession or reaction. Use the pre-event `Personal line` settled in Step 1.9, in Alex's words. If there is none, write the rest and leave `[PERSONALITY LINE NEEDED: <what kind of line, where>]` in place.

Every variant carries the same `Additional notable events today:` tail. Present them as inline options. Step 5.5 edits and ranks them, and all three ship to Notion. Never pre-select.

**Walk-in line (under the variants):** one ≤25-word phone-clip script Alex can say on camera walking into the room — the question he's walking in with, in plain speech. Ships in the same Notion page body under the variants; it is a script, not a post.

### Quality Checks
- **Sequencing gate passed:** research was complete for every Going and Pending event that day before drafting
- **Day shape:** the Going event is the main post, and the Pending events, then the light-checked Alternative events, sit under `Additional notable events today:`. With no Going event, the Pending events share the body and only Alternative events sit under that line
- **3 variants by reader:** A hiring managers and buyers, B sales and technical leaders, C the general reader; same evidence
- One thesis with enough support to deliver the research; every metric carries its do-nothing baseline; sources stay in the Notion draft
- **First comment (≤1,250 chars): 3–5 verified Learn-More resources, each with a few words on why to click, plus the Hub long-read link once the page exists and a verified callback to a prior post when one fits** (PLAT-03; Alex, 2026-12-02, amended 2026-12-04). No second Sources comment. Scheduled posts ship with no comment
- One clear insight or question that passes the expert-pause test
- No words/patterns from the anti-patterns file
- 2-5 relevant hashtags
- Emoji sparingly
- Documentarian framing: specific detail (reporter), synthesis (student), interpretation (analyst) — hit at least one
- **Source-check (added 2026-05-26):** any firm/person thesis or positioning claim is source-backed in the brief; if it's an unsourced brief assertion, verify or cut before this goes public
- **Character budget (added 2026-06-10):** post is **≤ 3,000 chars** (LinkedIn hard cap); no target below it (Alex, 2026-09-28). Count it; if over 3,000, cut to budget BEFORE presenting — never hand Alex an over-limit draft to trim. Sources go to the first comment or the carousel, never inline. Show the count on hand-off (e.g. "1,180 / 3,000"). See `content-style-guide.md` → LinkedIn Character Budget.

---

## Step 3b: Generate Visual Carousel Brief

For each LinkedIn post (Upcoming Week and/or Pre-Event), generate a single
**3-5 slide carousel brief** that tells the post's thesis through different
perspectives.

**Day-post carousels (2026-11-09):** every slide is about the Going event,
except the **last slide**, which highlights the day's other notable events
(Pending, then Alternative). On a day with no Going event, give each Pending
event equal space and keep Alternative events on the last slide.

This step is **not optional**. Every LinkedIn post deliverable ships with its
carousel brief embedded in the same Notion page body. DMs and prepared questions
do not get carousels — they are private artifacts.

### Step 3b.1: Read the canonical pattern

Read `.claude/skills/content-patterns/visual-briefs.md` in full. That file is
the authoritative definition of:

- The four narrative arcs (Hook → Evidence → Mechanism → CTA; Thesis A → B →
  Tension → Take → Invitation; Before → After → What Changed → So What; One
  Question, Five Perspectives)
- Universal slide requirements (slide N of N, job, visual mode, headline, body,
  palette, source attribution, alt text, tool routing)
- Quality gates (arc fit, job differentiation, frame parallelism, thumb test,
  source citations, final slide earns the swipe)
- Anti-patterns (recap-of-the-post slides, generic AI hero shots, stat-without-
  context slides, "Follow for more" final slides, color-by-vibe)
- Output schema for the Notion page body

Everything below assumes that file has been loaded. Do NOT re-derive the shape
in this skill; if the spec has drifted, update `visual-briefs.md` directly so
all skills inherit the change.

### Step 3b.2: Pick the narrative arc

Match the post's argument structure to one of the four arcs from
`visual-briefs.md`:

| Post type | Default arc | Default slide count |
|---|---|---|
| Per-event pre-event post grounded in a data point | Arc 1 — Hook → Evidence → Mechanism → CTA | 3-4 |
| Per-event pre-event post about a panel with multiple speakers | Arc 4 — One Question, Five Perspectives | 4-5 |
| Per-event pre-event post about a change/shift the event surfaces | Arc 3 — Before → After → What Changed → So What | 3-4 |
| The Upcoming Week roundup post | Arc 4 — One Question, Five Perspectives (one slide per event) | 4-5 |
| Two-thesis synthesis (handled by pattern-synthesis skill, not here) | Arc 2 | 4-5 |

If the post doesn't fit cleanly into one arc, the post itself is probably trying
to do too much — go back to Step 3 and tighten the thesis before generating the
brief.

### Step 3b.3: Draft the carousel brief

Produce exactly one carousel brief per LinkedIn post, in the output schema
defined at the bottom of `visual-briefs.md`. The brief must include:

- The arc name (one of the four)
- One-sentence carousel thesis (what the reader walks away with after swiping)
- Slide count (3-5, determined by complexity not default)
- Tool routing summary (which slides → which generation tool)
- Per-slide blocks with: slide N of N, job, visual mode, headline (max 8 words),
  exact body/content text, palette with accent hex, source attribution if any
  data point or quote appears, alt text, tool
- Quality gate self-check at the bottom (arc fit, job differentiation, frame
  parallelism if Arc 2 or 3, thumb test per slide, source citations, final
  slide earns the swipe)

Every slide must be load-bearing. If you can drop a slide and lose nothing, the
carousel is padded — cut it before shipping.

### Step 3b.4: Quality gate enforcement

Before moving to Step 4, run every quality gate from `visual-briefs.md` against
the carousel brief. If any gate fails:

- **Arc fit fails** → return to Step 3b.2 and pick a different arc
- **Job differentiation fails** → cut the redundant slide
- **Frame parallelism fails** (Arc 2 or 3 only) → redraft the paired slides
- **Thumb test fails on any slide** → shorten the headline or cut a sub-headline
- **Source citation missing on a stat or quote slide** → add the source line
- **Final slide is "Follow for more" or recap** → replace with the question,
  take, or synthesis

Do NOT ship a brief with a flagged gate. The gate exists because that failure
mode is repeating across runs.

### Step 3b.5: Render the visual with Claude design (default; rewritten 2026-09-19, YED-200)

**Do not restate rendering mechanics here.** The one source of truth is
`../content-patterns/visual-briefs.md` → `## Execution — Claude design (default) + Gemini (pictorial)`
and its `### Export` subsection. This step only says when to run it and what to hand over.

After Step 6 writes the Content Draft (post + embedded brief) to Notion:
1. Offer the **four format options** from visual-briefs.md (2 singles + 3-slide +
   5-slide carousel); let Alex pick, or generate the recommended option.
2. **Structured / label-dense visuals** (diagrams, matrices, stat cards, carousels): Claude authors
   a self-contained HTML/SVG design at 4:5 and exports it to PDF/PNG per the Execution section.
   Claude renders exactly what is authored, so labels and numbers stay intact.
3. **Pictorial imagery** (conceptual, editorial, photographic; no dense labels): Gemini.
4. Save the final rendered PDF/HTML in the event folder (final outputs only) and link it from the
   Notion Content Draft: a one-operation `notion-writer` payload, `update` on the draft's page id
   (already in the manifest from Step 6) with `content_updates`: `old_str` = `⟦carousel-link⟧`,
   `new_str` = `**Carousel (rendered):** <path>` + a blank line + `⟦carousel-link⟧` (`key` =
   `carousel:<event-slug>:<n>`, same manifest and loop as Step 6).

### Step 3b.6: Other rules

- **The brief is the artifact.** When the post is reviewed, the brief is
  reviewed alongside it. They are one Content Draft, not two. The brief stays
  in the Notion page body as the human-readable reference even after the
  render runs, because Alex may want to iterate later (edit the HTML, re-export).
- **Voice propagation.** If `update-voice-and-style.md` runs and updates the
  written voice, the visual voice in `visual-briefs.md` must be reviewed in the
  same pass. They are paired.
- **Tool routing field is metadata, not execution.** The "Tool:" line per slide
  describes visual-mode intent for human reference. **Execution is Claude design, or
  Gemini for pictorial imagery** (see visual-briefs.md `## Execution`).

---

## Step 3c: Generate X drafts (E-05)

X is a Core channel in **pilot** status (`docs/spec-distribution-channels.md`); the rules of
record are `.claude/references/x-content.md` — read it before this step. **Native X formats
only: never reformat the LinkedIn post into a thread.** This skill *describes* the step; the
drafts are cut in the parent run, and no X API, key or posting code is added (E-05 Must-not).

**When:** if the event is getting a pre-event LinkedIn post (Step 3), it also gets X drafts in
the same run and the same `needs_review` flow. Alex can skip X for an event by saying so.

**Produce — each artifact ships 3 variants, never pre-selected:**

1. **1 single X post** — the event hook re-cut from the post's thesis. ≤280 chars
   (x-content.md rule 1).
2. **1 thread, 4–7 posts** — hook under 200 chars (rule 3), one beat per post, at most 1 link
   in the LAST post (rule 5), at most 1 hashtag per post (rule 6), plain names with @handles
   only when verified (rule 8). Post 1 must stand alone.

**Machine checks before hand-off:** write the thread to the scratchpad and run
`python3 .claude/scripts/output_checks.py x --draft <thread.md> --x-mode thread` (the single post:
`--x-mode standalone`) — exit 0, zero findings required.
State the per-post character counts in the hand-off.

**Pilot rule:** the first X thread under this spec is one pilot draft, then the channel pauses
for Alex's verdict (`spec-distribution-channels.md` §2 principle 4).

## Step 4: Generate Speaker & Host Connection Request Notes

**Operational reality (rule added 2026-05-20):** LinkedIn free tier limits direct messages to 1st-degree connections; Premium/Sales Navigator plans burn scarce InMail credits when sending to non-connections. The right primitive for first-touch outreach to speakers/hosts Alex doesn't already know is a **connection request note** — which carries a **200-character hard cap on the free plan** (300 char on Premium). Alex is on the free plan, so target 200 chars.

The goal of this note is **connection request acceptance**, not engagement after acceptance. Optimize accordingly — punch over polish, question over praise, signal over greeting.

**For each person** identified in the research brief (speakers, hosts, organizers):

**Before drafting, load `alex:cold-email-personalization` and read these of its assets:**
- `assets/research-playbook.md` — what counts as a Tier 1 vs Tier 2 signal (recent talks, posts, hires, launches)
- `assets/scoring-rubric.md` — 0-100 scoring; **gate at ≥80 before presenting to Alex**
- `assets/qa-checklist.md` — pre-send checklist

**Also read `.claude/references/outreach-templates.md`** — that file is the canonical spec for 200-char connection-request-note patterns and anti-patterns.

**Mapping cold-email patterns → 200-char connection request notes:**
- "Custom Signal" path → use a specific moment from their talk abstract, recent post, podcast, or open-source work as the anchor
- "Whole Offer" path is **NOT applicable** — this is a connection request, not a pitch
- The **no-CTA rule** is non-negotiable — connection notes do NOT include "let's chat", "would love to connect", "coffee?" — the connection request itself IS the CTA

Generate **2 variants per person — Variant A and Variant B — anchored to DIFFERENT signals** (not just reworded versions of the same idea). Each variant must:

1. Follow a structural pattern from `outreach-templates.md` adapted to the 200-char form
2. Meet **Level 3 personalization** (connect their specific work to a specific research insight or event topic)
3. **Hard cap: 200 characters including spaces and punctuation.** Generate, then count, then trim. No exceptions.
4. Lead with the question/insight — drop greetings ("Hi Jane,"), drop self-intros ("I'm Alex..."), drop sign-offs ("Looking forward!")
5. **Score ≥80 on the cold-email-personalization rubric** before presenting. If below 80, regenerate.

### Variant differentiation (mandatory — A ≠ B)

The two variants must be anchored to materially different signals so Alex picks based on which signal lands harder, not which phrasing is prettier:

- **Variant A — Talk-anchored** (Pattern 1 from `outreach-templates.md`): references something specific from their session/talk/abstract for THIS event. Best when the talk abstract or session description has substance to engage with.
- **Variant B — Adjacent-work-anchored** (Pattern 2 from `outreach-templates.md`): references something specific from their recent post, podcast appearance, open-source commit, shipped product, or other work OUTSIDE the talk. Best when they have visible recent output to anchor on.

**For hosts/organizers (rather than speakers):** Variant A uses Pattern 1 if they're also presenting, or Pattern 3 (Host-Curation angle) if they're purely organizing. Variant B uses Pattern 2 (their recent work outside this event).

### Fallback: when only ONE signal exists

If person-research surfaces only one Tier 1 signal (e.g., they have a talk abstract but no recent visible work outside it — or vice versa), generate **only the variant that has a real anchor** and explicitly note "Variant B (or A) skipped — no [talk / adjacent work] signal found in research." DO NOT ship a Level 2 filler variant just to have two — a weak variant burns the impression on a one-shot channel. The skipped variant's field is the empty string (abstain-empty, next section) — the skip note lives in the presentation block, not in the field.

### Fact-before-prose + abstain-empty (Eric P1 — YED-220, added 2026-10-31)

Every variant is built **from a cited Evidence-Set source** — a row of an `Evidence Ledger` in the event's saved Evidence Set, `.claude/.state/research/<slug>.evidence.md` (written by `/event-deep-research` Step 4.2a; it is not in the Notion brief, so read that file before drafting) — the model only turns facts a structured source has already proven into prose; it never establishes a fact:

1. Each variant records `Source: [evidence-set URL] — [person/topic block]` in the presentation block — the Evidence-Set source it was built from (event-research Step 3 / ADR-5; briefs are pages with sections, not rows with ids). The gate (item 4) checks the cited URL against the Evidence Ledger rows of the event's saved Evidence Set, so an invented citation fails exactly like a missing one. No cited source, no variant.
2. **No cited Evidence-Set source → the variant field is the EMPTY string and nothing ships.** Not "N/A", not "unknown", not "TBD", not a dash, not a hedge sentence — empty. (The "Variant B — skipped" line in the presentation block is presentation metadata; the field itself is `""`.)
3. **Dates, counts, and enums are computed in code** from the source's machine values, never retyped as prose.
4. **Gate, run on the notes themselves (YED-671):** write every variant about to ship to `.claude/.state/research/<slug>.notes.json` (gitignored, beside the event's Evidence Set from `/event-deep-research` Step 4.2a) as `[{"field": "<Name> / A", "text": "<the note, exactly as it will be pasted>", "source_url": "<the url of an Evidence Ledger row>"}, ...]`; a skipped variant is `"text": "", "source_url": null`. Run `python3 .claude/scripts/variant_signal_gate.py check --notes .claude/.state/research/<slug>.notes.json --evidence .claude/.state/research/<slug>.evidence.md`. Exit 0 is required before the notes are shown to Alex or written to Notion, and the text shown and written is copied from that file, not retyped. Exit 4 lists each failing note: a citation that is not the `url:` of a web-verified ledger row (a Scan-head link, a link in prose, an email-signal or notion-prior row), prose with no citation, a hedge, or more than 200 characters. Exit 2 means nothing was checked (no evidence file on this machine for this event, or a malformed notes file): say so in the hand-off and ship no note until it runs. The parent session owns the notes file: fan-out sub-agents return drafts, the parent writes and gates them, and a note edited after Alex's review goes back into the file and through `check` before the Notion write. From the JSON output, copy each shipped note's `source_url` and `ledgers` into its `Source:` line in the presentation block, and read them: a URL from another person's ledger passes the check, and so does a row with `source_quoted: false` (no fetched quote; open the source before the note goes out). The check does not prove that the note says what the source says. `test_variant_signal_gate.py` tests the gate's logic on fixtures and checks no note.

> Source: `docs/archive/notes/eric-coldoutboundskills-harvest-2026-09-24.md` §3 row 1 (coldoutboundskills `clay-playbooks/SKILL.md` rules 2–4).

To fit, drop everything that isn't load-bearing:
- Greetings ("Hi Jane,") — drop (LinkedIn shows your name + headline; greeting adds zero info)
- Self-introductions ("I'm Alex, I work in...") — drop (your profile carries this)
- Soft framing ("I noticed...", "I've been thinking...") — drop, get to the point
- Sign-offs ("Looking forward...", "Cheers") — drop
- Multiple sentences setting up the question — drop, lead with the question

What stays: the **one sharp question or insight** that uses event context + a person-specific signal.

### Fallback: when there's no Tier 1 signal

If person-research surfaces no Tier 1 signal (no recent talk, no recent post, no concrete moment to anchor on), flag the person as **"needs more research"** and do NOT generate a filler note. A weak Level 2 note burns the connection request impression — and you only get one shot per person. Better to surface "Alex, do you have a specific signal for [Person] you can share?" than to ship a generic note that gets rejected or ignored.

### Approval-loop tuning for multi-speaker fan-out (Eric P5 — YED-220, added 2026-10-31)

Step 4 for a multi-speaker event (a dozen-plus people in the brief) is distillation work: the same
generation prompt applied person by person. Do NOT draft all of them in one pass, and do NOT fan
out to parallel sub-agents on round one — tune the prompt on Alex's edits first:

1. **Sample 1 — inline.** Draft ONE person's variants with the current prompt and present it.
   Alex's edits are signal: fold every correction back into the working prompt (pattern choice,
   question shape, what to cut) before touching person two.
2. **Batch of 10 — inline.** Draft the next ten with the tuned prompt. Edits come back → fold
   them in and run the next batch. Zero edits → that round counts toward the lock.
3. **Lock after 2 consecutive zero-edit rounds.** When two rounds in a row come back with no
   edits, the prompt is LOCKED — stop tuning it; further prompt changes are drift, not improvement.
4. **Then fan out.** The remaining people are drafted by parallel Task-tool sub-agents (Claude
   Code sub-agents — never an external Anthropic/OpenAI API key), each running the SAME locked
   prompt. Sub-agents draft only: every result still flows through the P1 gates above
   (Evidence-Set citation, 200-char cap, rubric ≥80) and the normal Step 4 HITL presentation —
   nothing ships without Alex.

**The first 1 + 10 always run inline.** Never fan out before Alex has edited (or zero-edited) at
least one sample and one batch — the lock cannot exist without his edits in the loop.

**Autonomous and batch runs: no loop, no fan-out.** CLAUDE.md's autonomy levels run the queue to
first-pass completion and stop only at the defined gates — there is no interactive Alex in the loop
to edit samples. In an autonomous or batch run (e.g. `/check-new-events`), do NOT run the approval
loop and do NOT fan out: draft every person inline with the current prompt in one pass, ship all
variants to Notion `needs_review` as usual, and record in the run summary that the approval loop
was not run. The loop (and any sub-agent fan-out) only happens in an interactive session with Alex
present.

Worked fixture (fictional names, a 41-speaker showcase):

| Round | Who | Inline or sub-agent | Alex's edits | Prompt state |
|---|---|---|---|---|
| 1 | 1 person (Dana Okafor, Northbeam Analytics) | inline | 2 — kill the praise opener; name the session title | tuned |
| 2 | next 10 | inline | 1 — Variant B cites a post, not the abstract | tuned |
| 3 | next 10 | inline | 0 | zero-edit round 1 |
| 4 | next 10 | inline | 0 | **LOCKED** (2 consecutive zero-edit rounds) |
| 5 | remaining 10 | parallel sub-agents | HITL presentation, as always | locked prompt |

> Source: `docs/archive/notes/eric-coldoutboundskills-harvest-2026-09-24.md` §3 row 5 (approval-loop
> tuning: sample 1 → batch of 10 → edits → repeat; lock after 2 zero-edit rounds, then parallel
> Task sub-agents) and §2 rule 6 (Claude Code sub-agents, never an external API key).

### Presentation Format

Present variants grouped by person:

```
### [Person Name] — [Role] at [Company]
Talk/Topic: [their specific talk or the event topic]

**Variant A — Talk-anchored** ([N] chars / 200 cap)
Signal anchored: [specific moment from their talk/abstract]
Source: [evidence-set URL] — [person/topic block]
> [full note text]
Rubric score: [X]/100

**Variant B — Adjacent-work-anchored** ([N] chars / 200 cap)
Signal anchored: [specific recent post / podcast / work outside the talk]
Source: [evidence-set URL] — [person/topic block]
> [full note text]
Rubric score: [X]/100
```

If only one signal exists (talk OR adjacent work but not both), present only the variant that has a real anchor and explicitly note the skip:

```
### [Person Name] — [Role] at [Company]
Talk/Topic: [their specific talk or the event topic]

**Variant A — Talk-anchored** ([N] chars / 200 cap)
Signal anchored: [specific moment from their talk/abstract]
> [full note text]
Rubric score: [X]/100

**Variant B — skipped:** no recent adjacent work surfaced in research — field is `""` (abstain-empty, Eric P1). To unlock: [what kind of signal would help — e.g., "their last LinkedIn post", "a recent podcast appearance"]
```

If NO Tier 1 signal is available at all (no talk content, no adjacent work), present as:

```
### [Person Name] — [Role] at [Company]
⚠️ NEEDS MORE RESEARCH — no Tier 1 signal found in brief
Suggestion: [what kind of signal would unlock this]
```

### Quality Checks
- Passes Level 3 personalization (not Level 1 or 2)
- Could NOT be sent to a different person by swapping the name
- No anti-pattern phrases (see `outreach-templates.md` anti-pattern table)
- No CTA ("let's chat", "coffee", "would love to connect", "20 min call")
- **Character count ≤ 200** (counted including spaces and punctuation, before submission to Alex) — checked by `variant_signal_gate.py check` (below), which fails a note of 201 or more
- Cold-email-personalization rubric score ≥80
- Specific person-signal is cited (not just "your work at [Company]")
- **Source-check (added 2026-05-26):** any claim about the person's or their firm's thesis/positioning is source-backed — don't assert an unverified brief claim in a note the person may read
- **Cites its Evidence-Set source (added 2026-10-31, Eric P1):** each variant names the Evidence-Set URL + person/topic block it was built from; a variant with no cited source has an EMPTY field (never "N/A" or a hedge) and nothing ships — gate: `python3 .claude/scripts/variant_signal_gate.py check --notes .claude/.state/research/<slug>.notes.json --evidence .claude/.state/research/<slug>.evidence.md` must exit 0
- **Fan-out discipline (added 2026-10-31, Eric P5):** multi-speaker runs go sample 1 → batch of 10 → prompt LOCKS after 2 consecutive zero-edit rounds → only then do remaining people fan out to parallel sub-agents; the first 1 + 10 always run inline (see the approval-loop section above)

---

## Step 5: Compile Prepared Questions

**Reframed 2026-05-20:** Prepared Questions are now generated **independently** from the same per-person research insights, not as a byproduct of unused DM variants (Step 4 produces connection notes: 2 variants per person, A talk-anchored and B adjacent-work-anchored, or 1 when only one real signal exists).

For each person identified in the brief, generate 1-3 prepared questions that:
- Reference a specific moment from their talk abstract, recent post, podcast, or work
- Connect that moment to a topic insight from the brief
- Could be asked live during Q&A or in conversation at the event
- Go one layer deeper than the source material did

The Step 4 connection note and the Step 5 prepared questions can share research foundation but serve different moments:
- **Step 4 note:** punchy, optimized for connection request acceptance, ≤200 chars, ONE sharpest question
- **Step 5 questions:** textured, optimized for in-person depth, multi-sentence OK, multiple angles per person

If the connection request is accepted (Step 4 lands), the prepared questions become natural follow-up material in subsequent DM or in-person conversation.

Format:

```
## Prepared Questions: [Event Name]

### For [Person Name] — [Talk Topic]
1. [Question] — (angle: [description])
2. [Question] — (angle: [description])

### For [Person Name] — [Talk Topic]
1. [Question] — (angle: [description])
```

Include context notes: "Ask this if [X topic] comes up" or "Good follow-up if they mention [Y]"

---

## Step 5.5: Three-model edit and rank (YED-545)

Applies to every post: the day post, The Upcoming Week and X drafts. Connection notes get the code checks plus one batched seat check a day ("which of these read as templated?"); prepared questions stay with Claude. Spec: `.claude/references/three-model-content-loop.md`. Commands: `three-model-review.md` § In the pipeline.

1. **Claim ledger.** Write `ledger.json`: every firm- or person-level claim, quote, metric and hedge phrase in the three variants, each with its source (a brief section or URL). `python3 .claude/scripts/content_ledger.py extract --ledger ledger.json --drafts drafts.json` lists the candidates it missed.
2. **Edit.** Run `python3 .claude/scripts/review.py edit drafts.json --ledger ledger.json --sources sources.md --format day-post --channel linkedin --label <event-slug>-day-post` (The Upcoming Week: `--format roundup`; X drafts: `--channel x --x-mode standalone` for the single post, `--channel x --x-mode thread` for the thread, with posts separated by a blank line or `1/` markers). Gemini and Codex each return span edits citing a rule. The edit prompt states the channel's length limit (LinkedIn 3,000 per variant; X 280 per post, the thread hook under 200).
3. **Integrate.** Apply, adjust or reject every edit, recording a reason for each rejection. Then run `content_ledger.py check drafts.json finals.json ledger.json` (X: add `--channel x --x-mode <mode>`), which must exit 0 (finals are exactly A, B and C; a failure already in the draft shows as `pre_existing` and is fixed or noted, not charged to an edit).
4. **Rank.** Run `python3 .claude/scripts/review.py rank finals.json --format day-post --channel linkedin --edit <edit run folder> --label <event-slug>-day-post` (same `--format`, `--channel` and `--x-mode` as step 2; `--edit` is required for the ready gate). It runs the `content_ledger` check first: a failing check calls no seat and exits 4. It gives three blind ballots on the full text (the shared events block included), Borda scoring and a head-to-head tie-break. A three-way tie is "no consensus", shown in order A, B, C. A seat that failed is named and the result is marked as two judges. Exit 4 means fewer than 2 valid ballots: no winner, re-run rank. It writes `flags.json`: every blocking flag from the edit pass and the ballots, each with `disposition: null`.
5. **Dispose of every flag.** For each flag: `python3 .claude/scripts/review.py flags <rank run> --resolve F<n> --as verified|softened|cut --note "<what was checked or changed>"`. `softened` and `cut` change the text, so they also take `--finals finals.json` (the corrected file); the corrected text must pass `content_ledger.py check` again or the disposition is refused. The ballots judged the old text, so re-run step 4 on the corrected finals with `--carry <rank run>`: a disposition carries over only where its flag's span still exists, and the rest are disposed again on the new run.
6. **Ready gate, then order for Notion.** `python3 .claude/scripts/review.py ready <rank run> --finals finals.json` must exit 0 before the Step 6 write. Exit 4 = an undisposed flag (including an ambiguous hedge the ledger check raised), an incomplete ranking, no `--edit` run or one whose drafts don't match the check, finals that fail the check now (the cap, or the X checks), or finals other than the text the ballots judged. Then write the variants in rank order, using `rank.md`'s vote lines, with each flag's disposition in the audit toggle. The source check (`output-evaluator`) still runs on the finals before the write. `ready` also enforces the pronoun rule (YED-596): public copy names people and uses they/them; any gendered pronoun or Mr./Ms. outside a quotation blocks the write. Run `python3 .claude/scripts/output_checks.py pronouns --draft <final.md>` to see the sentences.

## Step 6: Write to Notion

**Every post draft sets `Themes`** (the 1–3 picked in Step 1.3b, as a JSON array). Prepared questions and connection notes stay untagged.

Write all approved content to the **Content Drafts** database.

**Database:** `collection://6c24c9f5-66c9-4eed-a61d-3f9b87c3f775`

**Who writes (CLAUDE.md invariant 5).** The parent decides every page below and hands them to the
one Notion writer as a payload, the same loop as `/post-event-content` Step 5. Never paste draft
text into `notion-create-pages` by hand.

1. **Build the payload** at `<scratchpad>/notion-payload-<event-slug>-pre.json` (shape in
   `.claude/scripts/notion_payload.py`):
   - `run`: the event name · `manifest`: `.claude/.state/notion-manifests/<event-slug>.json` (the
     same per-event manifest `/event-deep-research` used; The Upcoming Week uses
     `upcoming-week-<start-date>.json`)
   - one `create` per page below, `parent: {"data_source_id": "6c24c9f5-66c9-4eed-a61d-3f9b87c3f775"}`,
     `dedup` = the exact title (search-before-create, invariant 8), `frozen_statuses: ["scheduled", "published"]`
   - `key`: `draft:<event-slug>:linkedin_post_pre` · `draft:<event-slug>:connection_note:<person-slug>` ·
     `draft:<event-slug>:prepared_questions` · `draft:upcoming-week-<start-date>:linkedin_post_pre`
   - `properties`: the fields listed per page below + `Goal` and `Target` per
     `../content-patterns/goal-tagging.md` + `Themes` on posts; relations as full page URLs (gotcha c)
   - `content`: **plain paragraphs, never code blocks** (`notion-write-gotchas.md` p). Each variant is
     its own run of paragraphs under a bold label; the format blocks shown below are layout guides,
     not fences to copy. The validator refuses a code fence in any `linkedin_*` draft, and a
     Content Drafts create with no `Content Type`.
   - every post draft's body ends with the line `⟦carousel-link⟧`, the marker Step 3b.5
     inserts the rendered-carousel link before (the writer edits only at parent-chosen markers; it does not use `insert_content`)
2. **Validate:** `python3 .claude/scripts/notion_payload.py <payload>` must print `VALID`. Fix the
   payload, never the validator.
3. **Dispatch `notion-writer`** (`model: sonnet`) with the payload path. Show its created / skipped /
   failed table inline; on `failed` rows fix the operation and re-dispatch (the manifest skips done rows).
   Then **verify:** `python3 .claude/scripts/notion_readback.py <payload>` must print `PASS`. Run it right after the writer returns (a later write to the same page shows up as a diff). A `FAIL` row means that write is not done: fix the operation and re-dispatch it, never edit the page by hand (YED-286, YED-380).
   If the writer itself is unavailable, stop: do not write inline. Keep the payload, tell Alex which drafts are unwritten, and re-dispatch when the writer is back (CLAUDE.md invariant 5). Report it in Step 7.

> **Visual carousel persistence rule (revised 2026-05-12):** Every LinkedIn post Content Draft (`linkedin_post_pre`, `linkedin_post_post`, `linkedin_post_synthesis`) MUST include the Step 3b carousel brief in the same page body, appended below the post copy under a `## Visual Brief — N-slide carousel` H2. The brief is one 3-5 slide carousel, not three single-image briefs — see `.claude/skills/content-patterns/visual-briefs.md` for the canonical shape. The carousel brief lives with the post it supports so Alex has both the copy and the per-slide prompts in one place. Step 3b.5 renders the carousel with Claude design (Gemini for pictorial imagery). The brief remains in the page body for human reference and for later iteration. If Step 3b was skipped for a given post, that's a Step 3b execution gap, not a Step 6 schema gap — go back and run it.

**Room-claim usage (YED-567, YED-577), after `notion_readback.py` prints `PASS`, unless `--no-graph`.** A
`--no-graph` run registers and logs nothing.
1. **Register each shipped page as a graph document.** Run this once per day-post page (one per day post, not per
   variant: the variants live on that page), plus once per carousel or connection-note page that has its own Notion
   page:
   `.venv/bin/python .claude/scripts/substrate.py register-content-doc --source-type linkedin_post|carousel|connection_note --title "<page title>" --notion-page-id <page id> --event-id <Going event's Notion page id> --doc-date <post date> --produced-by pre-event-content`.
   It prints the document id. A re-run returns the same id.
2. **Log only what the post cited.** The cited ids are the `c:` tokens in `ledger.json`'s sources, because the
   ledger lists every claim in the shipped variants. Author Steer ids that never reached the ledger were offered,
   not cited, so don't log them.
   `.venv/bin/python .claude/scripts/substrate.py log-cited --document <post doc id> --ids-file ledger.json --consumer content`.
   Log a carousel's own cited ids against the carousel's document, the same way.
   - Exit 2 means a prefix was missing, ambiguous or malformed, and nothing was written. Fix the ledger entry, or
     pass the full uuid with `--ids`.
   - `email_signal` claims are skipped and named in the line.
   - Never use `retrieve.py --log-usage content` here: it logs every claim a call printed, not what the post cited.
   - Never log against the research brief's document: its (claim, document) pairs are already the brief's.
3. **Report** `rooms usage: logged N cited claims → doc <id>` in Step 7, with one line per document.

**Published (manual, later):** when Alex reports the post went live, run
`substrate.py log-cited --document <post doc id> --ids-file ledger.json --consumer published`. It upgrades those
pairs from `content` to `published` in place. Don't automate this step.

### Content pages to create:

**The Upcoming Week post (if generated):**
```
"Title": "The Upcoming Week — [date range]"
"Content Type": "linkedin_post_pre"
"Event Phase": "pre_event"
"Content Status": "needs_review"
"Platform": "linkedin"
"Event": [relation to all events mentioned in the post]
"Topics": [relation to all topics across events]
```
Page body: the approved post variant + **the Step 3b carousel brief appended under a `## Visual Brief — N-slide carousel` H2** (one 3-5 slide carousel using one of the four arcs from `visual-briefs.md`). For The Upcoming Week roundup, the default arc is Arc 4 — One Question, Five Perspectives, with one slide per event.

**Pre-Event LinkedIn post:**
```
"Title": "[Going Event Name] — Pre-Event Post ([Day, MM-DD])"
"Content Type": "linkedin_post_pre"
"Event Phase": "pre_event"
"Content Status": "needs_review"
"Platform": "linkedin"
"Event": [relation to the Going event page, plus each Pending event page that day]
"People": [relation to people mentioned]
"Topics": [relation to topics covered]
```
Page body, in this order (`three-model-content-loop.md` §6): blocking flags (only if any) → the #1 variant with its reader, character count, vote line and a one-line reason it won → **the Step 3b carousel brief appended under a `## Visual Brief — N-slide carousel` H2** (one 3-5 slide carousel using one of the four arcs from `visual-briefs.md`). Arc selection per Step 3b.2 — match the post's argument structure to the right arc (data-anchored → Arc 1; multi-speaker panel → Arc 4; change-over-time → Arc 3). Then #2 and #3 in toggles (each with its `Additional notable events today:` tail), the Step 3 walk-in line, and a collapsed audit toggle (applied and rejected edits, the claim ledger, sources).

**Speaker/Host Connection Request Notes (one page per person):**
```
"Title": "Connection Note — [Person Name] re: [Event Name]"
"Content Type": "linkedin_dm_speaker" or "linkedin_dm_host"  # name preserved for backward compatibility; spec is now 200-char connection note per outreach-templates.md
"Event Phase": "pre_event"
"Content Status": "needs_review"
"Platform": "linkedin"
"Event": [relation to event page]
"People": [relation to person]
"Topics": [relation to relevant topics]
```
Page body: BOTH variants (A and B), each with character count, signal anchored, rubric score, and pattern. Format:
```
**Variant A — Talk-anchored** (N chars / 200 cap)
> [note text]
Signal anchored: [specific signal used]
Rubric score: [X]/100
Pattern: [Pattern 1/2/3 from outreach-templates.md]

**Variant B — Adjacent-work-anchored** (N chars / 200 cap)
> [note text]
Signal anchored: [specific signal used]
Rubric score: [X]/100
Pattern: [Pattern 1/2/3 from outreach-templates.md]
```
If only one variant produced (per fallback rule), the page body includes that variant plus the "Variant B skipped — needs [X signal]" note. Alex picks the variant to send when he engages with the page in needs_review.

**X drafts (E-05, if Step 3c ran):** separate Content Drafts rows — one page per X artifact
(the single post and the thread), NOT sections on the LinkedIn draft. Same write loop as above
(parent builds the payload, `notion-writer` executes — invariant 5).

```
"Title": "[Event Name] — X Single Post"  ·  "Title": "[Event Name] — X Thread"
"Content Type": "linkedin_post_pre"
"Event Phase": "pre_event"
"Content Status": "needs_review"
"Platform": "x"   # proposed new select option — see notion-schema.md → "Proposed"; if the live DB lacks it, flag in Step 7
"Event": [relation to event page]
"People": [relation to people mentioned]
"Topics": [relation to topics covered]
```

Page body: all 3 variants of the artifact as plain paragraphs (never code blocks), the thread's
variants with per-post character counts, and the `output_checks.py x` result summary.

**Prepared Questions:**
```
"Title": "Prepared Questions — [Event Name]"
"Content Type": "prepared_questions"
"Event Phase": "pre_event"
"Content Status": "needs_review"
"Platform": "notion_only"
"Event": [relation to event page]
"People": [relation to all people with questions]
"Topics": [relation to relevant topics]
```
Page body: the compiled question list from Step 5

---

## Step 7: Summary

```
## Pre-Event Content Complete: [Event Name]

### Generated
- The Upcoming Week: [Yes/No] ([X] events covered; Alternative events listed: [count, plus any left out and why, or "calendar not read"]) + carousel brief ([N] slides, Arc [name])
- Pre-Event Day Post: 3 variants by reader (A hiring managers and buyers, B sales and technical leaders, C the general reader), ranked [vote line] + carousel brief ([N] slides, Arc [name]); Pending events listed: [count]; Alternative events listed: [count, plus any left out and why, or "calendar not read"]
- X drafts (E-05): single post 3 variants + thread (4–7 posts) 3 variants, Platform = X; `output_checks.py x` findings: [count]. If the live DB lacks the `x` Platform option, flag it here.
- Speaker/Host Connection Notes: [count] people, [count] A-variants, [count] B-variants, [count] B-variants skipped (no adjacent-work signal), [count] flagged "needs more research" (avg rubric score: [X]/100; avg char count: [N]/200)
- Prepared Questions: [count] questions compiled
- Rooms (YED-567): [n room lines read · forks grounded in them · follow-up --ask yes/no · cited c: ids] or `skipped (--no-graph)`; `rooms usage: logged N cited claims → doc <id>` per registered page (or `skipped (--no-graph)`)

### Written to Notion
- Content Drafts: [count] pages created
- All relations linked to Event, People, Topics

### Content Status
All drafts set to "needs_review" — Alex reviews and moves to "approved" when ready to post.
```

---

## Error Handling

- **Research brief not found:** Ask Alex to run event-research skill first or paste the brief directly.
- **Follow-up `--ask` degraded or failed (Step 1.9):** say "graph pull degraded" at the fork, carry on from the brief and the room block, and don't retry in a loop.
- **No people in the brief:** Skip connection-note generation (Step 4). Only produce posts.
- **Notion write fails** (a `failed` row in the writer's table): Report exactly what failed. Fix that operation and re-dispatch (the manifest makes it safe), or present the content in conversation for manual copy.
- **Anti-pattern detected in own output:** Flag it, explain why, and regenerate that section.
- **Personalization below Level 3:** Flag the DM as weak and explain what's missing. Offer to regenerate with more context or skip.

---

## Cadence rules (do not violate)

- **Max one full pre-event run per event.** Don't re-run on the same post unless the brief changes materially.
