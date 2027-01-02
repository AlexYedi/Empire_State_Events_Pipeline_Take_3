---
description: "Workflow B-lite — take a post-event transcript (Supercut recording preferred; audio file via ElevenLabs or manual paste as fallbacks), condition it against the event roster, then run content-correspondent to produce LinkedIn drafts + outreach in Notion Content Drafts."
argument-hint: "[event name as it appears in Notion / Google Calendar / Supercut]"
---

# /post-event-content — post-event flow (Supercut-anchored)

> Granola: off, see `.claude/references/platform-constraints.md`.

Takes the transcript of Alex's own recording of an attended event (pulled from **Supercut** by default, 2026-09-28; audio file or manual paste as fallbacks), resolves the event to its Notion row, **conditions the transcript against the event roster (Step 3.5 — `transcript-conditioning`)**, then invokes content-correspondent (the skill in-thread, or the `alex:content-correspondent` agent; Step 4) with the conditioned quote bank.

**Input:** event name (one argument). The transcript comes from Supercut (Step 2A), an audio file (2B), or a paste (2C).

**Output (v2 — YED-96):**
- **`post_event_brief`** (the data store) — the full enhanced brief (18 sections incl. the **learnings tier**: pro-tips · best-practices · pitfalls · hot-takes · anecdotes · enriched concept glossary, + whole-quote Quote Bank + content-derived Speaker Map). Written **both** as the canonical Content Draft **and** appended to the **Event page** (`## Post-Event Brief`, pre + post side-by-side). Synthesized Step 3.7 from the conditioned transcript + roster + pre-event brief + Step 3.6 enrichment; every downstream draft references it.
- **Knowledge-graph write-back** (Step 3.8) — 3.8a: Notion People / Companies / Topics rows created/enriched (dedup-mandatory) and relinked to the Event · 3.8b: the event + roster + topics written to the MI graph (`substrate.py ensure-event`) · 3.8c: the brief's learnings staged as first-hand claims (`substrate.py stage-claims`) · 3.8d: every unassigned topic on the event gets a theme, assigned in-session (`assign_clusters.py`). 3.8b/c/d are mandatory but **not enforced**: a skipped graph write will not fail the run. The Step 6.5 close-check counts it, so report 3.8b/c/d status explicitly in the Step 6 summary.
- **LinkedIn post(s) + creative directions**, then the creative Alex picks (Step 4; per `visual-briefs.md` → *Default output*). **Outreach is opt-in** — only for people Alex names; otherwise skipped.
- **HubSpot CRM write (Step 5.5 — GATED, opt-in).** Pre-event research already wrote the named speakers, hosts and sponsors (YED-282); this step enhances those records with a post-event Note and adds people Alex met. Selective (only people Alex actually engaged or is deliberately pursuing — not the whole roster), dedup-first, **create-once** (Notes for existing contacts, never field-merge), behind a confirmation gate. Default: skip. See `docs/archive/proposals/post-event-hubspot-step.md`.
- All drafts in `needs_review`, Event Phase = `post_event`, linked to the Notion Event row.

---

## Trigger

This command runs when:
- Alex types `/post-event-content [event name]`
- Alex says "post-event content for [event]" / "draft the post for last night's [event]" / "write up [event] from Supercut"
- Alex says "run post-event-content speaker deep-dives for [event]" → Step 1.0 + Step 1 + Step 2 (read-only transcript intake), then Step 5.6 only
- Alex says "lite debrief for [event]", or the backfill (YED-366) runs a room with no usable recording → **Lite debrief mode** below

If the user invokes `content-correspondent` directly with raw pasted material, defer to that skill's existing path — this command adds Notion event-resolution + transcript intake + roster-grounded conditioning.

## Lite debrief mode (YED-387)

For a room that would otherwise get no debrief at all (no usable recording, or the backfill's second tier). A lite
debrief is honest about being thin, and it can be upgraded to a full run later.

- **Inputs:** Alex's recap (required, as in Step 3.7), plus the Supercut AI summary and chapters if a recording
  exists (angle input only, never a quote source), plus any slide photos.
- **Runs:** Step 1.0, Step 1, a lite synthesis, 3.8b (ensure-event), 3.8c (claims), 3.8d (themes), 3.8e (route) and
  Step 6.5. Mark `resolve` with `--meta mode=lite watched=<Step 1 answer>`.
- **Lite synthesis:** dispatch `post-event-synthesizer` in **lite mode**. It returns `## Quick Take`,
  `## The Thesis`, `## Substantive Insights` (exactly three, each attributed as "per Alex's recap" or "per the
  recording summary", paraphrase only, no quotes), `## People & Outreach State` (from the recap) and the routing
  block. The headings match what `substrate.py stage-claims` reads, so claims still reach the graph. Write it as
  the `post_event_brief` Content Draft with the title suffix `(lite)`.
- **Skipped, with reason `lite mode`:** transcript, anchor, condition, enrich, notion-kg, steer, draft,
  output-check, notion-write (posts), hubspot, deep-dives. No public copy comes out of a lite run.
- **Upgrade:** when a transcript turns up, start a normal run with the same Notion `Event Name`. `run_state.py show`
  lists what lite skipped; re-mark each step as it runs.

## Required inputs

1. **Event name** — fuzzy-match-friendly. The command resolves it against the Notion Events DB by title similarity, then anchors downstream lookups.
2. **Transcript** — resolved in Step 2: Alex's recording, transcript and photos in **Google Drive** (default since 2026-12-10), else a **Supercut** recording, else an audio file, else a paste.


**Step 1.0 — CLAIM THE EVENT before anything else (YED-213, added 2026-09-24).** Git isolation does not isolate
Notion: on 2026-09-20 two sessions ran this pipeline for the same event and only avoided duplicate pages because
one happened to notice a Notion timestamp. Run this FIRST, before any write.

**One event name (YED-373).** The claim, run-state and close-check each derive a slug from the event string, so a
hand-typed variant splits one event into two records. First run Step 1's Notion search (read-only, safe before the
claim) and use the Event's `Event Name` **verbatim** as `<event name>` everywhere below. `run_state.py show` warns
when an existing run-state looks like the same event under another spelling; resume that one instead.

```bash
python3 .claude/hooks/event-claim.py claim "<event name>" \
    --note "post-event; resume-point $(python3 .claude/scripts/run_state.py resume-point "<event name>")"
python3 .claude/scripts/run_state.py show "<event name>"
```

* **exit 0** — you own this event's Notion namespace (Event, People, Companies, Topics, Content Drafts) for the run.
  If `show` lists a prior run, **resume at its resume point** (steps marked done or skipped are not re-run; re-read
  their outputs instead). The claim note carries that point, so a second session that sees "held" also sees how far
  the first one got.
* **exit 3** — another session is already running it. **Go read-only for this event and report to Alex**, exactly as
  the reconciliation terminal does for git. Do not write. Takeover is deliberate and recorded:
  `--force "<why>"`. A crashed session's claim expires on its own after 4h.

**Release when the run closes** (or if you abandon it): `python3 .claude/hooks/event-claim.py release "<event name>"`.
`event-claim.py list` shows live claims across every session on this machine.

**Run-state convention (YED-372).** Every step below ends with one line:
`python3 .claude/scripts/run_state.py mark "<event name>" <step-id> --status done|skipped|failed [--reason "…"] [--duration-s N] [--meta k=v …]`.
`skipped` and `failed` need a reason. Use the same event string as the claim, so both share one slug. The file lives at
`.claude/.state/post-event/<slug>/run-state.json` (gitignored). It records progress and never blocks: Step 6.5 counts the gaps.
Meta that Step 6.5 reads: `themes --meta none_fits=N`, `route --meta routing_rows=N` (Step 3.8e), `notion-write
--meta themes_prop=set` (once the post draft's `Themes` is set).

| id | step | id | step | id | step |
|---|---|---|---|---|---|
| `resolve` | 1 | `synthesize` | 3.7 (`source-lines`: 3.7b) | `draft` | 4 |
| `transcript` | 2 | `notion-kg` | 3.8a | `output-check` | 4.5 |
| `anchor` | 3 (incl. 3.4) | `graph-event` | 3.8b | `notion-write` | 5 |
| `condition` | 3.5 | `claims` | 3.8c | `hubspot` | 5.5 |
| `enrich` | 3.6 | `themes` | 3.8d | `deep-dives` | 5.6 |
| | | `route` | 3.8e | `close-check` | 6.5 |
| | | `steer` | 3.9 | `carousel-pr` | 5.7 |

**Agent preflight.** Before any Agent-tool dispatch in this command, run
`python3 .claude/scripts/run_state.py preflight-agent <agent name>`. On exit 1, use the name from its hint. Plugin agents
need the prefix (`alex:content-correspondent`), and the bare name failed the Agentics 11/4 run.

## Step 1 — Resolve the Notion Event row

Search Notion Events DB (`9dcbc999-b4ed-4a51-b48a-10aaf171f1ba`) by event title using `mcp__notion__notion-search`. From the matching row, read:

- `Event Name` (title)
- `Event Date` (date) — anchors the Supercut recording match (`created_at`)
- `Google Calendar Event ID` (text) — deterministic join key when populated
- The page URL (used later for the Content Draft `Event` relation)

**If no Notion match:** prompt Alex with the top 3 candidates from Notion by title similarity. If still no match, accept "create draft without Notion anchor" — content can still be generated from the transcript alone; the Content Draft just won't have a Notion Event relation set.

**If multiple matches (same title, different dates):** present the candidates with dates and ask Alex to pick.

**Was Alex there? (YED-653.)** A recording proves it only for an event held only in a room. A virtual session can be
recorded and never watched: Revolt! Day 2 (15 Oct) was stored as attended that way. So for a livestream, a webinar, a
hybrid event, or any event whose format the Notion row and calendar entry leave unclear, ask once, in every mode
(full, lite, standalone deep-dives), and wait:

`Were you at "<event name>"? [in the room / watched live / watched the recording later / no]`

Record the answer: `run_state.py mark "<event name>" resolve --status done --meta watched=in_room|live|later|no`
(one call: a second `mark` on the same step replaces the first). A
recorded value is Alex's own answer, so a resumed run reuses it; a resumed run without one asks. An event held only in
a room is `in_room` without asking. Nothing else counts as an answer: not a recording, a transcript or a calendar status.

- **in_room, live:** carry on as attended.
- **later, no = recording only.** Quotes and claims stay first-hand, because they are the speakers' own words. What
  changes: the `Attendance:` line in Steps 3.7 and 4, the graph title in Step 3.8b, and Step 5.5, which is skipped with
  reason `recording only` unless Alex names someone. If the Notion row's `Event Status` says `attended`, tell Alex.
- **No answer (an unattended run):** write the drafts as recording only, and hold Steps 3.8b to 3.8e and 5.5 (mark them
  `skipped`, reason `attendance not answered`). Put the question first in the Step 6 summary; once Alex answers, run them.

**Working files live in one private directory (YED-363).** Once the Event Name is fixed, set it and use it for every
working file this run writes (drafts, inputs, debriefs, speaker maps, recaps). It is the run-state's folder, so it is
gitignored and survives the session:
```bash
WD="$(python3 -c 'import os,sys; sys.path.insert(0, ".claude/scripts"); import run_state; print(os.path.dirname(run_state.path_for(sys.argv[1])))' "<event name>")"
mkdir -p "$WD"   # .claude/.state/post-event/<slug>/
```
Never write a working file under `Event Content/`: the event folder holds Alex's uploads and the rendered finals
(`post-event/*.html`, `*.pdf`) only. CI fails on any tracked file a `.gitignore` rule matches.

## Step 2 — Get the transcript (Google Drive → Supercut → audio file → manual paste)

Four paths, in order of preference. Every path ends with the transcript saved to `event-transcripts/YYYY-MM-DD_<Event>.md`, and Step 3.5 conditioning then runs on it unchanged. Reference: `.claude/references/supercut.md`.

### 2-Drive — Google Drive (DEFAULT since 2026-12-10)
Alex puts every event's recording (`.m4a`), phone-recorder transcript (plain text named after the event) and photos (`PXL_*.jpg`) in Google Drive, the one store his phone, the Mac mini and the laptop all reach.
1. **Find them** with the Drive MCP, not a filesystem crawl (a `find` over `~/Library/CloudStorage` timed out on 12/10): `search_files` with `createdTime > '<event start, UTC>'` and an audio/text/image `mimeType` clause, or `title contains '<event title words>'`. Photos are named `PXL_<UTC timestamp>`, so match them to the event window in UTC (an evening ET event spans two UTC dates).
2. **Transcript (text)**: `download_file_content` saves it to disk. Copy it into `$WD`. It is a Pixel Recorder export: pause-based `[Speaker N]` labels, weak proper nouns. Cross-check only.
3. **Audio**: the Drive connector refuses files over 10 MB, so read it from the local mirror (`~/Library/CloudStorage/GoogleDrive-<account>/My Drive/...`). If a read hangs at 0 bytes (Drive for desktop not hydrating; seen 12/10), stop and ask Alex to put the file on the Desktop or mark it "Available offline". Don't download it through the browser without his OK. Then run **2B** on it. ElevenLabs spends credits, so confirm the run with Alex (12/10: approved for that event).
4. Persist as in 2A step 3. A panel on one passed mic diarizes into one or two speaker ids: Step 3.5 attributes by content.

### 2A — Supercut recording (fallback since 2026-12-10; was preferred from 2026-09-28)
1. **Find the recording.** MCP first: run ToolSearch `supercut` and use its `list_recordings` tool (parent thread only; connectors don't work in subagents). If the MCP isn't loaded this session, use REST (curl, since Cloudflare blocks Python's default user agent):
   ```bash
   set -a; source ./.env; set +a
   curl -sS -H "Authorization: Bearer $SUPERCUT_API" \
     "https://api.supercut.ai/v1/recordings/search?q=<event name, url-encoded>&limit=10"
   ```
   Match on title + `created_at` against the Step-1 Event Date. If Alex gives a recording id or link, use its `public_id` directly. More than one plausible match → list title + created_at + duration and ask Alex. No match → try `/recordings?list=shared`, then fall back to 2B/2C.
2. **Fetch the transcript.** MCP `get_transcript`, or REST `GET https://api.supercut.ai/v1/recordings/<public_id>/transcript`. Check `data.status`: `completed` → use `sentences[]` (`text`, `start`, `end`); `pending`/`processing` → tell Alex it's still processing and retry later (do not draft from a partial); `failed`/`unavailable` → fall back to 2B/2C.
3. **Persist** to `event-transcripts/YYYY-MM-DD_<Event>.md`: a header (event, date, `Source: Supercut <public_id>`, title) then one line per sentence as `(mm:ss) text`. Also pull `GET /recordings/<public_id>` for the AI `summary` + `chapters`. They feed Step 4's "Recording summary" slot (angle input only; never a quote source).
4. **Speakers.** The REST transcript has **no speaker labels**. When quotes will be attributed to named people (panels, multi-speaker talks), also download the audio asset (`/assets/system-audio` for a webinar, `/assets/microphone-audio` for an in-room recording; signed URL, download immediately) and run **2B** on it. Scribe's diarized, roster-seeded transcript becomes the quote source, and Supercut's is the cross-check. If the MCP transcript does carry speaker labels (unverified, see `supercut.md`), treat them like any diarization: labels are pause-based, so Step 3.5 still resolves speakers by content.

### 2B — Audio file → `/ingest-recording` (ElevenLabs Scribe — proven on n=4 events; YED-95)
If there's an audio file (`.m4a`/`.mp3`/`.wav`, a phone recording, or a Supercut audio asset from 2A step 4):
1. **Auto-seed keyterms from the Step-1 Notion roster** — pull this event's related **People** (speakers/hosts) + **Companies** (orgs/products) names into a temp keyterms file, one per line. (The `--expand-names` flag below then also seeds first/last tokens — the *Arielle / Donohue / Curran* lesson: speakers are often referred to by first-or-last name only.)
2. **Run the locked recipe** (`.claude/scripts/ingest_recording.py` — scribe_v2 + keyterms + word timestamps; see `/ingest-recording`):
   ```bash
   set -a; source ./.env; set +a
   uv run --with elevenlabs --with pillow python .claude/scripts/ingest_recording.py \
     --audio "<recording>" --keyterms-file "<roster keyterms>" --expand-names [--num-speakers N] \
     [--slides-dir "<event folder>"]   # include whenever the event folder has slide photos
   ```
3. Outputs (next to the audio): `… — Transcript (ElevenLabs).md` (the transcript) · `… .json` (word-level timestamps + confidence) · `… — REVIEW (low-confidence spots).md` (the quote-safety list → **carried into Step 3.5**) · `slide-recording-alignment.md/.json` (slide photo → recording offset + ±45 s context → **carried into Step 3.7's Slides Catalog**).
   - **Confirm pass (YED-166):** view each aligned photo next to its context and mark matched/mismatched. Any mismatch → re-run `align_slides.py` alone with `--recording-start` (free, no re-transcription). Full rules: `/ingest-recording` step 5.
4. **Persist** the EL transcript to `event-transcripts/YYYY-MM-DD_<Event>.md`. This is now the verbatim quote source.

### 2C — Manual paste (FALLBACK — recorder-app / other transcript)
1. Ask Alex to paste the transcript he has. **Persist immediately** to `event-transcripts/YYYY-MM-DD_<Event>.md` (save FIRST — unsaved = lost across sessions; memory `feedback-comment-workflow-2026-05-26`).
2. Recorder-app ASR under-renders proper nouns (**~55% vs ~87%** for the EL recipe across n=4) — prefer 2A/2B whenever a recording exists.

Any path: also capture any **summary / notes** Alex adds (angle/thesis input) and the **attendee names** he recalls (cross-reference Notion People for bucket sorting). If there's neither transcript nor recording, draft from his freeform recap + the pre-event brief — note lower fidelity, skip verbatim quotes.

## Step 3 — Confirm the event anchor (silent if unambiguous)

Only prompt if Step 1 had disambiguation (multiple or no Notion matches). Otherwise proceed silently to conditioning.

```
📝 Event: [Notion Event Name] — [date]
   Transcript: event-transcripts/[…].md  (~N turns / M words)
   Proceeding to condition + draft. [y / change / cancel]
```

### Step 3.4 — Detect event format (showcase branch)

Before conditioning, classify the event format from the transcript + event name:

- **Founder / Startup Showcase** — multiple founders pitch back-to-back, a QR/opt-in
  intro mechanic (named series: **The Shortlist**). If detected, apply the
  **`.claude/skills/content-patterns/founder-showcase.md`** style throughout:
  **establish the showcase FOCUS first** (hiring / product-launch / funding / mixed —
  ask Alex to clarify the purpose if ambiguous; it drives everything downstream);
  Step 3.7's brief becomes the **per-company 6-dimension breakdown**; Step 4's content-correspondent
  produces the **showcase recap** (**every company referenced — none dropped**) **+ creative
  directions** (the one-slide-per-company grid is one option; not a single-thesis room report) **+ a focus-driven first comment** (one verified
  reference link per company — careers pages if hiring, launch/blog/feature pages if product, etc.);
  the contact-extraction pass captures **founders + explicitly called-out teammates in the crowd**
  → CRM + an **Apollo enrichment CSV**. Enforce the showcase sensitivities: **funding a founder discloses
  on stage is on the record; nothing is off the record (CLAUDE.md invariant 4)**, and **garbled transcript names are web-verified before any
  public/CRM use** (fan out one `company-researcher` per company).
- **Standard** (talk / panel / roundtable / demo) — proceed with the normal flow below.

## Step 3.5 — Condition the transcript (`transcript-conditioning`)

Before drafting, condition the transcript so speaker labels and proper nouns can be trusted in public copy. Diarization splits on pauses, not identity, and ASR mangles proper nouns (Vercel → "Purcell", Mahan → "vahan", MCP → "FCP") — quoting that raw misattributes lines and prints garbled names. Invoke the `transcript-conditioning` skill with:

- **Raw transcript** — the Step 2 transcript (persisted to `event-transcripts/`).
- **Roster + known entities (ground truth)** — pulled from this event's Notion record: related **People** (speaker/host roster), **Companies** (canonical org/product names), and the linked pre-event **research_brief** Content Draft. Conditioning anchors speaker resolution + entity normalization to these.
- **Quote-safety input (when Step 2B / ElevenLabs was used)** — the `… — REVIEW (low-confidence spots).md` list + the word-level `.json` confidence. Map EL per-word confidence directly onto the quote tiers below: low-confidence words must NOT be quoted verbatim (→ paraphrase or exclude), high-confidence spans are verbatim-safe. This is the **R1 quote-safety contract** — a clean-looking transcript must *raise* quote safety, not silently lower it (YED-95).

**When to run:**
- **Run by default** for multi-speaker panels, in-person / manual-paste transcripts, or any note where a named person will be quoted publicly.
- **Skip** only when the transcript's speaker labels are clean AND the roster is ≤2 obvious speakers (per the skill's "When to use"). State the skip decision in one line.

**Output (passed to Step 4 in place of the raw transcript):**
1. Speaker resolution table (resolved person + tell + confidence)
2. Entity normalization glossary (+ ⚠️ excluded-garble list — never quoted)
3. Confidence-scored **quote bank** (HIGH = verbatim-safe; MED = paraphrase only)
4. Conditioning confidence score + down-weighted sections

**Discipline (Rule 12):** the transcript is a primary source for what a person *said in the room* — quote freely. It is NOT a source for external firm/person *thesis* claims; those still need independent citation before public use (the source-check rule, CLAUDE.md §6).

## Step 3.6 — Post-event enrichment (bounded · gated-on-use · cached)

Research the **net-new** entities the room surfaced that the pre-event brief didn't cover, so the brief stands alone and proper nouns / concepts are correct (the folder-only ABB run missed web-enrichable facts — YED-96). **Topology (hard rule):** subagents do the research and return structured text; the **parent owns the fan-out list and decides every write**; `notion-writer` executes the Notion ones (Step 5) and the parent makes the rest (CLAUDE.md invariants 5 and 6).

**What to enrich:**
- **Net-new speakers** flagged in the Step 3.7 Speaker Map (no pre-research) — full name · title · company · 1-line relevance · source URL · confidence.
- **Net-new companies / funds** named on stage.
- **Concepts / papers / frameworks** named (for the enriched Concept Glossary) — what it is, why it matters, a source link.

**Bounds (cost guards — YED-96 R5):**
- **Gated on use:** only enrich an entity that will appear in a public post OR is an opt-in outreach target. Don't crawl the long tail.
- **Cap N per event** (default ≤ 8 entities); enrich the highest-signal first, list the rest as "un-enriched — pull on demand."
- **Cache by entity:** check Notion People/Companies/Topics first (Step 3.8 dedup) — a recurring speaker/company already in the graph is NOT re-enriched; reuse the existing row.
- **Quality gate:** if you can't confirm an entity to a confidence bar, mark it **UNRESOLVED** rather than guess — a hallucinated bio feeds both the graph and public posts.

Feed results into the Step 3.7 brief (Concept Glossary · Speaker Map · Enrichment Resolutions) and the Step 3.8 write-back.

## Step 3.7 — Synthesize the `post_event_brief` (the data store / short-term memory)

Before content-correspondent drafts a single post, synthesize the **`post_event_brief`** as a Notion Content Draft. This is the post-event mirror of the pre-event `research_brief` — one comprehensive, browsable page that captures *everything the event produced* so it can be referenced by every downstream draft AND mined later as part of the knowledge graph.

**Inputs:**
- Conditioned quote bank + speaker resolution table + entity glossary (from Step 3.5)
- The pre-event `research_brief` (for pre→post comparison): `notion-fetch` the linked Notion Event page and read its research brief (Scan head + Deep Read), or the linked `research_brief` Content Draft. If neither exists, section 4 reads "n/a — no pre-event research"; never reconstruct a pre-event view after the fact.
- Notion roster (People + Companies + Topics relations from the Event row)
- Slides/photos uploaded by Alex (catalog them, don't re-OCR). When `slide-recording-alignment.json` exists, the Slides Catalog is **time-aligned**: one row per slide with recording offset · capture time · slide title · confirm-pass result, and quotes/stats cite the slide they were spoken over. Unaligned photos keep a row with no offset.
- Step 3.6 enrichment results (required: "essential, not optional")
- `Attendance: <in_room | live | later | no>` from Step 1. For `later` or `no`, the brief's first line under the page-index callout reads "Recording only, not attended", and nothing in it places Alex in the room.
- **Alex's recap (required, YED-259; for a recording-only event, ask only what stood out and what he would follow up on):** before dispatching, ask him for two minutes in his own words — who he spoke to, what he'd follow up on, what he missed, when he left — unless he already gave it this session. Save it to `$WD/alex-recap.md`. Without it the brief must not propose any follow-up (validated 2026-10-15).

**Theme-assignment marker (YED-307):** when you create the brief's Content Draft page, end its content with the marker pair `⟦theme-assignments⟧` / `⟦/theme-assignments⟧` on two lines. Step 3.8d's table goes there through a Step 5 `content_updates` op.

**Who writes it:** dispatch the **`post-event-synthesizer`** agent (`model: opus` or `fable`; text-only) with local file paths for every input above (the parent fetches the pre-event brief from Notion and saves it to a file first). It returns a ≤300-word **review head**, then the brief in the schema below, then gaps, then the **routing block** (Step 3.8e). Strip the block before writing the brief: `python3 .claude/scripts/route_brief.py strip <brief.md>`. The parent builds the payload and `notion-writer` writes it to Notion (`notion_payload.py` VALID → `notion-writer` → `notion_readback.py` PASS), never inline. Put the review head at the top and the full Quote Bank inside a toggle so the page stays reviewable. If Step 3.6 hasn't run yet, dispatch it once for pass 1 (Speaker Map + UNRESOLVED queue), run 3.6 on that queue, then pass 2 for the full brief.

**Completeness over curation (the v2 principle, YED-96):** the brief is the *exhaustive, enriched record of the room* — capture every quote (whole, not snippets), every learning, every named concept. Content (post/visual) is **selected** from the brief downstream; the brief itself discards nothing. Validated across n=4 formats — see `.claude/evals/post-event-brief-template-evidence.md` (the learnings tier fills even at demo nights; Pre→Post Gap is conditional on a pre-event brief; Stat Bank is format-variable).

**Required sections (the full enhanced brief — mirror this scaffold; expand each as the material warrants):**
1. **Page-index callout** at top + `/toc` hint (per `notion-write-gotchas.md` convention `i`)
2. **Quick Take** — three sentences: what the room actually was, the headline, the event-type tag for content routing (single-presenter talk / multi-presenter showcase / shared-conversation panel)
3. **The Thesis** — the single sharpest takeaway from the room, as a quotable line if possible
4. **Pre → Post Gap** — table contrasting what the pre-event brief predicted vs. what actually happened (highest-value beat). *Conditional:* if no pre-event brief is linked, pull it from the Event page; if none exists, mark "n/a — no pre-event research."
5. **Speaker Map** — **content-derived** mapping of each raw diarization `speaker_id` → person · role · company, each with HIGH/MED/LOW confidence + the tell. ⚠️ Raw diarization IDs are **NEVER 1:1 with people** — attribute by content, not by ID. Flag net-new speakers (no pre-research) for the Step 3.6 enrichment pass.
6. **Full Quote Bank** — EVERY quotable line, captured **whole (not snippets)**, attributed to the mapped speaker, each tagged HIGH (verbatim-safe) / MED (paraphrase only). Completeness is the point; selection happens downstream.
7. **Pro-Tips** — actionable "if X, do Y" practices stated/implied in the room (attributed, confidence-tagged)
8. **Best Practices / Patterns** — patterns recurring across speakers/companies
9. **Pitfalls / Anti-Patterns** — what NOT to do; failures named in the room
10. **Hot Takes** — contrarian / surprising claims (attributed, confidence-tagged; captured raw here — the publish gate in Step 4 decides what ships)
11. **Substantive Insights** — ranked by durability / content value
12. **Anecdotes** — memorable stories / moments as narrative (separate from the quote bank), for hooks
13. **Concept Glossary (enriched)** — every concept / paper / framework / tool / method named; one line on what it is from context + the Step 3.6 web-enrichment (what it is, why it matters, a source link) inline, so the brief stands alone
14. **Tools / Companies Mentioned** — table: name · what it is · context in the room
15. **Stat Bank** — numbers + value + confidence/caveat (never invent precision the speaker didn't claim). *Format-variable* — rich at case-study/masterclass, thin at roundtable/demo.
16. **Documentarian Angles** — the cuts available for future content (primary + alternates + synthesis candidates)
17. **Open Loops & Verification Flags** — follow-ups to close (touch-1 sends, comment/synthesis windows) + what cannot be asserted publicly without independent source (Rule 12 items)
18. **Enrichment Resolutions** — what the Step 3.6 pass resolved/corrected (net-new speakers identified, concepts confirmed, errors fixed — e.g. the ABB "Kilian = Meta not Amazon" catch), each with a source

**Operational sub-sections (pipeline plumbing — keep these alongside the 18):** **Slides Catalog** (one line per slide; time-aligned with recording offsets when Step 2B ran with `--slides-dir`) · **People & Outreach State** (person · role · bucket A/B/C/D · spoke? · next action) · **Content Assets Produced** (links to comment/posts/visual — fill after Step 5) · **Conditioning Notes** (speaker resolution + entity glossary + ⚠️ excluded-garble + conditioning confidence score).

### Step 3.7b — Check the brief against the transcript, before anything is written to Notion (YED-653)

On 2 Jan 2027, 12 of 42 checkable claims from earlier briefs did not match their transcript, mostly in the summary
sections. Skip this only in lite mode (no transcript), with a run-state reason; the claims are then stored as unchecked.

1. Save the stripped brief as `$WD/brief.md`, then
   `.venv/bin/python .claude/scripts/source_lines.py list --brief $WD/brief.md --out $WD/claims.json`.
2. Dispatch `post-event-synthesizer` in **source-lines mode** with only `claims.json` and the transcript paths, as a new
   dispatch, never by continuing the one that wrote the brief. Over about 60 claims, split the file and run the parts
   in parallel. Save each reply as `$WD/lines-1.json`, `lines-2.json` and so on.
3. `.venv/bin/python .claude/scripts/source_lines.py check --brief $WD/brief.md --lines $WD/lines-1.json --transcript <t.md>`,
   with one `--lines` per reply and one `--transcript` per file. It looks up every line and every quotation, and prints
   what is `UNCHECKED` or needs a `FIX`.
4. Correct each `FIX` in `$WD/brief.md`: use the speaker's words, put the hedge back, or cut it. A corrected claim is a
   new claim, so repeat from 1, adding every `--lines` file to `list`: it then returns only the claims still to check.

Write the corrected `$WD/brief.md` to Notion. Mark run-state step `source-lines`, and put the counts in the Step 6 summary.

**Notion properties:**
- `Title`: `Post-Event Brief — [Event Name] ([Event Date short])`
- `Content Type`: `post_event_brief`
- `Event Phase`: `post_event`
- `Content Status`: `needs_review`
- `Platform`: `notion_only` (it's an internal data store, not a publishable artifact)
- `Event`: relation to the resolved Notion Event row
- `People`: relations to every named person on the roster
- `Topics`: relations to every linked Topic
- `icon`: 🗃️ (data store)

**Also write the brief to the Event page + set the idempotency marker (v2 — YED-96):**
- **Event page:** append a `## Post-Event Brief` section to the resolved Event row's page body (mirroring how the pre-event research brief sits on the Event page), so pre + post sit **side-by-side** for in-context comparison. The canonical Content Draft above stays the downstream source-of-truth; the Event-page copy is the readable surface. (For long briefs, the Event-page section may be a rich summary + a link to the canonical Content Draft — never truncate the canonical copy.)
- **Idempotency marker:** before the first write, check the Event page for a `post_event_processed: YYYY-MM-DD` marker (a callout at the top of the `## Post-Event Brief` section). Notion returns it escaped, as `post\_event\_processed:` (gotcha q); treat either spelling as present, and copy the escaped form if you ever anchor an edit on it. If present, do NOT re-create the brief/Content Draft — update in place. Prevents double-writes on a re-run (there is no state store).
- **Rollback / safety:** the Event-page write is **append-only** under its own `## Post-Event Brief` heading — never `replace_content` the page (protects the pre-event brief already on the page).

**Why this step exists:** without the brief, the post-event content is one-shot — written once, then orphaned. With it, the data store survives the publishing of any single draft and feeds future synthesis posts, weekly recaps, knowledge-base mining, and re-engagement DMs. The pre-event flow has this (research_brief); the post-event flow now mirrors it.

After writing the brief, capture its URL and pass it to Step 4 (content-correspondent uses it as `=== Post-Event Brief ===` input alongside the conditioned quote bank).

## Step 3.8 — Knowledge-graph write-back: Notion (3.8a) + the MI graph (3.8b · 3.8c · 3.8d)

Until 2026-09-18 this step wrote **Notion only**, despite its name — which is why 24 of 27 events after Aug 20 never reached the Supabase graph and no person was added after Aug 6 (`docs/archive/notes/yed-160-scope-2026-09-17.md`). It now has three sub-steps. **All three are mandatory** (ADR-10; YED-160). Nothing blocks on them, but the **Step 6.5 close-check counts them**: a missing graph event row, zero claims or unthemed topics print as FAIL unless run-state records the step `skipped` with a reason. Run every sub-step and mark its outcome.

### Step 3.8a — Notion People / Companies / Topics (unchanged)

Persist what the event added to the **People / Companies / Topics** graph so it compounds across events. **Search-before-create dedup is mandatory** (pipeline rules #10/#11) — duplicate "Hebbia" / "Hermes Frangoudis" nodes rot the graph (YED-96 R4).

1. **Build the delta:** from the Step 3.6 enrichment + the Speaker Map, list every People/Companies/Topics entity the event touched.
2. **Dedup:** for each, `notion-search` the relevant DB first → classify **MATCH (existing row)** vs **NEW** ("net-new" is defined relative to the live DB index, not a guess).
3. **Write (parent / main-thread only — the Notion MCP does NOT work from a subagent):**
   - **NEW** → create the row (People: Name · Current Title · Role Context · Known POV/Bio · LinkedIn · `Events` relation · Last Researched — **never Email/Phone from a transcript or roster (ADR-9 tier 1)**; Companies: Company Name · Description · Industry/Space · Website · `Events` relation; Topics per schema).
   - **MATCH** → enrich the existing row (append POV/bio, bump Last Researched) + add the `Events` relation to this event — do NOT create a second node.
4. **Relink** all touched rows to the Event (bidirectional — the Event's People/Companies/Topics auto-populate).

Schema + property formats: `.claude/references/notion-schema.md`. If Alex prefers a review gate over auto-write, surface the NEW-vs-MATCH delta for confirmation first.

### Step 3.8b — The event, its roster and topics → the MI graph (`substrate.py ensure-event`)

After 3.8a, the Notion Event row's People / Companies / Topics relations are the roster. Build a manifest from them (parent thread — the Notion connector does not work in subagents) and hand it to the producer. `substrate.py` is the ONE producer path; every write goes through `spine_client` (ADR-9 guard).

1. **Build the manifest** (`/tmp` or the scratchpad — never commit it; it names people):
   - Event: `notion_page_id`, `title`, `kind: "attended"`, `event_date`, `location`, `google_calendar_event_id`.
     **Recording only (Step 1 answer `later` or `no`):** the `title` is "(not attended) <Event Name>". The label goes first because `retrieve.py` shows only the first 40 characters beside a claim. `kind` stays `attended`, as for Revolt! Day 2, so the sessions stay visible in the same lens as other rooms. If research already created the row, it keeps its plain title, so after the write read the row's graph `id` by `notion_page_id` and run `.venv/bin/python .claude/scripts/spine_write.py event --patch 'id=eq.<graph id>' --stdin` with `{"title": "(not attended) <Event Name>"}` on stdin, then read it back. If Alex later corrects the answer, patch the title back to the plain Event Name.
   - Entities: one single-database SQL query per DB (People · Companies · Topics) — `notion-query-data-sources` in SQL mode, `WHERE url IN (…)`. **Gotcha:** the SQL `url` column is `https://app.notion.com/<id>` (no `/p/`), while relation values are `https://app.notion.com/p/<id>` — strip `/p/` before the `IN` list or the query silently returns 0 rows. Multi-database queries need a Business plan; three single-database queries do not.
   - Roles: People → `speaker` | `host` | `attendee` (from Role Context), Companies → `subject` (host / sponsor / mentioned), Topics → `tagged_topic`. These are the graph's existing role values.
   - **General topics (YED-304 #267 rule):** when a concept from the event clearly belongs to a theme but doesn't warrant its own topic, don't mint a thin new topic. Tag that theme's standing general topic instead: add `{"type": "topic", "name": "<Theme> (general)", "role": "tagged_topic", "must_exist": true}`. Theme names are in `.claude/references/topic-themes.json`. General topics live in the graph only, with no Notion page.
   - People carry **professional fields only**: name · title · company · linkedin_url. Never email, phone, bio, or text from the transcript (ADR-9).
2. **Dry-run, then write:**
   ```
   .venv/bin/python .claude/scripts/substrate.py ensure-event --manifest <m.json> --dry-run
   .venv/bin/python .claude/scripts/substrate.py ensure-event --manifest <m.json>
   ```
   Re-running is safe: a second run reports `created=0`.

### Step 3.8c — The brief's learnings → first-hand claims (`substrate.py stage-claims`)

Save the Step 3.7 `post_event_brief` body to `.claude/.state/briefs/<event-slug>.md` (gitignored; the same text written to Notion), then:
```
.venv/bin/python .claude/scripts/substrate.py stage-claims --manifest <m.json> --brief $WD/brief.md \
    --brief-ref "notion:<post_event_brief page id>" --source-lines $WD/lines-1.json --transcript <t.md>
```
- Pass every `lines-N.json` and every transcript from Step 3.7b, repeating each flag. Each claim then stores the speaker's words (`quote`), who said them and the verdict
  (`metadata.source_check`). Code repeats the lookup before writing. Without it the claim is stored as unchecked, and
  `retrieve.py` shows `⚠ wording unchecked` beside it.
- Parses **only** The Thesis · Pro-Tips · Best Practices · Pitfalls · Hot Takes · Substantive Insights · Stat Bank. No inference: the brief is already written, so this is parsing plus a local embedding (bge-small, no metered API).
- Each claim points at this event (`claim.event_id`), carries `provenance_tier = first_hand`, `asserted_at` = the event date, confidence from the brief's HIGH/MED tags (0.8 / 0.6; 0.7 untagged), and a speaker link when the bullet names someone on this event's roster.
- Rule-12 lines ("unsourced", "don't publish") are staged with `metadata.do_not_publish = true`, confidence ≤ 0.5, and are **never** auto-approved.
- **Always pass `--approve`** — inherited approval, **ratified by Alex 2026-09-18**: claims parsed from a brief he has reviewed land `approved`. Rule-12 / do-not-publish claims never do; they stay `candidate`. To promote claims staged before this ruling: `substrate.py approve-claims --manifest <m.json>`.
- **0 claims parsed = loud failure (exit 3)**, not a silent pass — it means the brief's headings drifted.
- If there is genuinely no brief (e.g. a walk-in with no transcript), say so with the reason in the Step 6 summary — skipped, not silent.

**Prerequisite:** migration `supabase/migrations/0009_substrate_s1a_additive.sql` applied to prod (rehearsed on the twin via `supabase/scripts/rehearse_s1a.py`). Until it is, 3.8c fails with a 404 on `claim` — do not skip around it; say so in the Step 6 summary.

### Step 3.8d: assign a theme to every unassigned topic (`assign_clusters.py`)

The session that mints a topic assigns its theme, because it holds the transcript, the brief and the roster (YED-304, `docs/proposals/2026-11-03-dynamic-topic-taxonomy.md` §2). A topic with no theme is invisible to every trend: that was the 8 Aug to 4 Nov gap. Run this after 3.8b; it doesn't depend on 3.8c. Before relying on the general-topic rule, check that 3.8b reported `skipped_not_in_vocab=0`. If it didn't, a `(general)` topic name didn't match: fix the name from `topic-themes.json` and re-run 3.8b.

1. **List:** `python3 .claude/scripts/assign_clusters.py list --event <event notion_page_id>` prints the event's linked live topics that have no theme, plus the theme names.
2. **Decide in-session**, for each topic: the best-fitting theme from that list, with a confidence of 0.5–1.0 (0.9 clear fit · 0.7 reasonable · 0.5 weak). Use `NONE` plus a one-line reason when nothing fits. Those reasons feed the weekly theme-proposal issue: three or more coherent "none fits" topics propose a new theme. Write the decisions to a JSON file in the scratchpad.
3. **Dry-run, then write:** `assign_clusters.py apply --file <a.json>`, then `… --apply`. It writes only through `spine_client`, and only to topics that still have no theme, so it never overwrites an existing assignment.
4. **Make it visible.** Paste the printed lines into the Step 6 summary. That's mandatory, and it's where Alex reviews assignments. Also add them to the canonical post-event brief page: when Step 3.7 creates that page, end its content with the marker pair `⟦theme-assignments⟧` / `⟦/theme-assignments⟧`. Step 5's payload then carries one `update` op on that page (its id in `allowed_page_ids`), with `content_updates: [{"old_str": "⟦theme-assignments⟧\n⟦/theme-assignments⟧", "new_str": "⟦theme-assignments⟧\n## Theme assignments\n<the lines>\n⟦/theme-assignments⟧"}]`. If the brief was written inline without the marker, put the lines in the Step 6 summary only, and say so.

After a theme birth or merge, refresh `.claude/references/topic-themes.json` (the SQL is in the file's `_comment`) before the next run.

## Step 3.8e — Route the brief (YED-387)

The brief is long by design; most of it used to have no reader. The synthesizer's routing block names what someone
should act on and where it goes. Contract: `.claude/references/post-event-routing.md` (types, fields, rules).

1. `python3 .claude/scripts/route_brief.py extract <brief.md>`. Exit 0 = valid. Exit 2 = invalid: re-ask the
   synthesizer for the block, never hand-patch silently. Exit 3 = no block (a brief from before 3.8e): dispatch
   `post-event-synthesizer` in **routing-only mode** with the brief, the recap and the contract.
2. `python3 .claude/scripts/route_brief.py plan <brief.md> --event "<event>" --event-date YYYY-MM-DD
   --notion-event-url <Event page URL>` writes `routing-plan.json`, the Project Ideas payload and the private
   `stories.md` under `.claude/.state/post-event/<slug>/`.
3. **Prove-first (until YED-387's gate is met):** show Alex the planned rows (type · title · destination · due) and
   write only what he keeps.
4. **Linear:** search before create for each planned issue; a match counts as routed. Create the rest as planned
   (team, labels, due date, assignee).
5. **Notion:** `python3 .claude/scripts/notion_payload.py <routing-notion-payload.json>` → VALID → `notion-writer` →
   `python3 .claude/scripts/notion_readback.py <routing-notion-payload.json>` → PASS.
6. `python3 .claude/scripts/run_state.py mark "<event>" route --status done --meta routing_rows=<created+matched>`,
   or `--status skipped --reason "<why>"` when nothing was routable. The close-check counts it.

## Step 3.9 — Sharpen steer (steering-interview Touch 2) — the collaborative gate

The `post_event_brief` (Step 3.7) now exists — it has surfaced the room's real tensions, competing
theses, quote-safety calls, and the documentarian cuts. **Before content-correspondent drafts a
single post**, run **Touch 2 of `steering-interview`** (see `.claude/skills/steering-interview/SKILL.md`):

- **Derive ≤3 genuine forks from the brief** — each pointing at a specific section (e.g. *"the room
  split on X vs Y — lead with the tension or pick a side?"*, *"your strongest line is MED-confidence
  in the quote bank — paraphrase, drop the @-tag, or cut?"*, *"two cuts available: the contrarian
  one vs the synthesis — which is the post?"*). Never a generic "what's the angle?" — the brief is
  the prep that earns the specific question (prep-then-ask).
- **Fork or not, settle the personal line** (Touch 2 rule 5).
- **If the brief has no real fork, say so in one line.** A manufactured question is worse than none.
- **Keep the loop open:** incorporate Alex's call/pushback, adjust, confirm, then draft. May use
  `AskUserQuestion` for genuine either/or forks.
- **Persist** the forks + Alex's answers into the **Author Steer** block (Sharpen section) on the
  Event page, and thread them into the Step 4 content-correspondent input.
- **Skippable**, like all steering — if Alex says "just draft it," proceed.

Touch 1 (Aim) for post-event ran earlier (the "person you want to land well with" / enrichment
direction, folded around Step 3.6); this is the post-brief Sharpen touch.

## Step 4 — Invoke content-correspondent with structured input

**How to invoke it:** either run the `content-correspondent` **skill** in this thread (Skill tool), or dispatch the **`alex:content-correspondent`** agent (Agent tool) with the structured input written to a file. There is no agent named plain `content-correspondent`: the agent ships in the `alex` plugin, and plugin agents always carry the plugin prefix, so the bare name fails with "Agent type not found". The skill and the agent share the name; only the agent needs the prefix. Before dispatching, run `python3 .claude/scripts/run_state.py preflight-agent alex:content-correspondent` (the Agent preflight rule in Step 1.0 applies to every dispatch here).

Pass content-correspondent the following structured input (NOT a raw transcript paste):

```
Event: [Notion Event Name]
Date: [Event Date]
Notion Event URL: [Notion page URL]
Transcript source: [Supercut public_id + title / ElevenLabs file / manual paste]
Attendance: [in_room / live / later / no, from Step 1. For `later` or `no`, this overrides the skill's "you were in the
room" stance: no draft says or implies that Alex was there or watched live; the speakers' words are quoted as usual.]

=== Recording summary (angle input only — never a quote source) ===
[Supercut AI summary + chapters from Step 2A, if available; otherwise omit this block]

=== Conditioned Quote Bank + Glossary (from Step 3.5 — verbatim quote source) ===
[transcript-conditioning output: confidence-scored quote bank attributed to resolved speakers, the entity glossary (proper-noun spelling for public copy), the speaker-resolution table, and the conditioning confidence score. Quote HIGH-confidence lines verbatim; paraphrase MED; never print excluded-garble entities. If Step 3.5 was skipped, pass the raw diarized transcript here instead and note the skip.]

=== Attendees (cross-reference against Notion People DB) ===
[attendees + calendar_event.invitees, deduped]

=== Notion Pre-Event Brief (if available — for documentary thesis continuity) ===
[Pull from Notion: research_brief Content Draft linked to this Event]

=== Author Steer — Sharpen forks + Alex's calls (from Step 3.9) ===
[The ≤3 forks put to Alex and his decisions/pushback, verbatim. These are binding editorial
direction — the thesis pick, the quote-safety call, the cut chosen. content-correspondent honors
them over its defaults. Always include the post-event `Personal line` as saved, whichever source it came from. If Step 3.9 was skipped (no real fork / "just draft it"), note the skip.]

=== Field Color (Alex's own — the personality source for any variant, and the Snack Index) ===
[Alex's Wispr dictation (the subway-home "what I didn't say out loud") + phone photos/clips from
the room, with one-line captions. The personality source for every variant; never a quote source for
other people. Recording/consent rules: visual-briefs.md. If absent, the draft flags
[PERSONALITY LINE NEEDED: …] instead of inventing one.]
```

content-correspondent then runs its standard logic per `.claude/skills/content-correspondent/SKILL.md`: bucket-sorts contacts, drafts Tier 1 comment + Tier 2 post + creative directions + bucket A/B outreach DMs. Its "structured notes if the session was recorded; use for direct quotes from speakers" input is this block: the conditioned quote bank is the only verbatim quote source.

**v2 output set + gates (YED-96):**
- **Canonical outputs = the brief (Steps 3.7–3.8) + LinkedIn post(s) + two or three creative directions.** These always run. The creative itself is made after Alex picks and steers a direction; the idea picks its form (`visual-briefs.md` → *Default output*).
- **Outreach is OPT-IN, not default.** Do NOT auto-draft bucket A/B DMs. Generate outreach **only for people Alex explicitly names** for this event (captured via the `steering-interview` "person you want to land well with" answer). Free-LinkedIn connection-message limits make blanket outreach low-yield. Default: skip and note "outreach skipped — none flagged."
- **Attribution → public-content HARD GATE (the one irreversible failure — YED-96 R3):** a quote may be used **verbatim in a draft that @-tags a person ONLY if it is HIGH-confidence** in the conditioned quote bank. MED / low-confidence quotes → paraphrase, drop the tag, or exclude. A clean-looking transcript must not let a misattributed line reach a post that tags the wrong person.
- **Quote-safety framing:** the brief is *permissive capture*; the post is *gated publish* — stance-license earned (post-event = high), Rule-12 source-check on thesis claims, confidence tags enforced (`content-style-guide.md` / `content-anti-patterns.md`).

**Length guardrail (added 2026-06-10):** every Tier 2 post content-correspondent returns must be **≤ 3,000 characters** (LinkedIn hard cap) — the roundtable / topics×perspectives format with verbatim quotes is the one that overruns. Cut each version to budget BEFORE Step 5 commits it. Sources never go inline in the post body. **First comment: PLAT-03** (`style/registry.yaml`); Step 4.2 item 7 states the rule and checks it. Canonical rule: `.claude/references/content-style-guide.md` → LinkedIn Character Budget.

## Step 4.2 — Three-model edit and rank (YED-545)

Every public post that content-correspondent returns ships as three variants by reader (A hiring managers and buyers, B sales and technical leaders, C the general reader). Spec: `.claude/references/three-model-content-loop.md`. Commands: `three-model-review.md` § In the pipeline.

1. **Claim ledger.** Write `$WD/ledger.json` from the `post_event_brief`: every firm- or person-level claim, quote, metric and hedge phrase, each with its source (a slide, or a transcript timestamp). Run `python3 .claude/scripts/content_ledger.py extract --ledger $WD/ledger.json --drafts $WD/drafts.json` to list what was missed.
2. **Edit.** Run `python3 .claude/scripts/review.py edit $WD/drafts.json --ledger $WD/ledger.json --sources $WD/sources.md --format post-event --channel linkedin --label <event-slug>-post` (a livestream: `--format livestream`; a multi-talk post: `--format multi-talk`).
3. **Integrate and check.** Apply, adjust or reject every edit, with a reason for each rejection. `content_ledger.py check $WD/drafts.json $WD/finals.json $WD/ledger.json` must exit 0 (finals are exactly A, B and C; a failure already in the draft shows as `pre_existing` and is fixed or noted, not charged to an edit). Read `style_notes` in its report now, before ranking (YED-688; it never fails the check): `[PERSONALITY LINE NEEDED…]` stays for Alex and is named in the Step 6 summary; fill or remove any other unfilled placeholder, and cut a `VOX-*` hit unless it is a proper name or Alex dictated it.
4. **Rank.** Run `python3 .claude/scripts/review.py rank $WD/finals.json --format post-event --channel linkedin --edit <edit run folder> --label <event-slug>-post` (same `--format` as Step 2; `--edit` is required for the ready gate). It runs the `content_ledger` check first: a failing check calls no seat and exits 4. Exit 4 after the ballots means fewer than 2 valid ballots: no winner, re-run rank. It writes `flags.json`: every blocking flag from the edit pass and the ballots, each with `disposition: null`.
5. **Dispose of every flag.** For each flag: `python3 .claude/scripts/review.py flags <rank run> --resolve F<n> --as verified|softened|cut --note "<what was checked or changed>"`. `softened` and `cut` change the text, so they also take `--finals $WD/finals.json` (the corrected file); the corrected text must pass `content_ledger.py check` again or the disposition is refused. The ballots judged the old text, so re-run item 4 on the corrected finals with `--carry <rank run>`: a disposition carries over only where its flag's span still exists, and the rest are disposed again on the new run.
6. **Ready gate.** `python3 .claude/scripts/review.py ready <rank run> --finals $WD/finals.json` must exit 0 before Step 5 writes anything to Notion. Exit 4 = an undisposed flag (including an ambiguous hedge the ledger check raised), an incomplete ranking, no `--edit` run or one whose drafts don't match the check, finals that fail the check now, or finals other than the text the ballots judged. Step 4.5 checks the finals, and Step 5 writes them in rank order (`three-model-content-loop.md` §6), with each flag's disposition in the audit toggle.
7. **First-comment check (PLAT-03).** Write the comment exactly as it would be posted to `$WD/comment.txt` (empty for a scheduled post): 3 to 5 Learn-More resources that add value beyond the post (the paper, the company announcement, the speaker's own writing, a strong publication), each on its own line with a few words on why it is worth the click; the Hub link once the Hub page exists; a callback to a prior post when one fits. Open every link before using it. Then run `python3 .claude/scripts/content_ledger.py comment --text $WD/comment.txt --scheduled yes|no --verified-link <url> ... [--hub <url>] [--verified-callback "<the callback sentence>"]`. Pass `--verified-callback` only after confirming the prior post it cites was published. Exit 4 = a scheduled post with a comment, a comment over 1,250 characters, fewer than 3 or more than 5 verified Learn-More links, a bare link with no reason to click, or a sentence that is not a short header or a verified callback.

Connection notes and DMs skip this loop. Every other public post runs the full loop above (`three-model-content-loop.md` §7), speaker deep-dives (Step 5.6) and other secondary posts included (Alex, 4 Dec 2026, D7): each gets its own `$WD` with `ledger.json`, `sources.md` and `drafts.json`, then items 1 to 6, with its own `--label`.

## Step 4.5 — Output check (quote + source), before anything reaches Notion — YED-259

Public copy only (posts, first comment, creative directions, and later the text of the creative Alex picks, before its final); DMs skip this. The check is evidence for Alex's review, not a gate: every draft still lands as `needs_review`, with the verdict on top.

1. **Write the inputs to local files** in `$WD` (Step 1): the transcript of any **earlier** event a draft borrows a room claim from (its claim line says `⚠ wording unchecked` unless it was checked), each public draft *with its first comment and sources*, and the Step 3.7 `post_event_brief` (speaker map, quote bank, evidence). A check that can't see the sources reports false "unsourced" fails (validated 2026-10-15).
2. **Run the deterministic pass** for each draft file:
   `python3 .claude/scripts/output_checks.py quotes --draft <draft> --transcript <conditioned transcript>` (repeat `--transcript` per recording) and `python3 .claude/scripts/output_checks.py sources --draft <draft>`, and `python3 .claude/scripts/output_checks.py pronouns --draft <draft>` (YED-596: names and they/them only; exit 4 lists each sentence with a gendered pronoun outside a quotation; fix them before Step 5).
3. **Dispatch `output-evaluator` twice in one message** (`model: opus`), mode `quote` and mode `source`, passing the draft, both JSON outputs, the transcript path(s), the brief file, and the event folder's slide photos. It is read-only; it never edits copy.
4. **Carry the verdict into Step 5:** each draft page starts with a callout `Checks: PASS` or `Checks: FAIL n` plus the fails table (item · code · evidence · direction). Fix nothing silently: Alex decides each fail at review. A `PARAPHRASE-AS-QUOTE` or `MISATTRIBUTED` finding is named in the Step 6 summary.
5. **Log both verdicts (YED-698),** one line per dispatch, with the agent id the Agent tool returned:
   `python3 .claude/scripts/fact_check_log.py add --draft draft:<event-slug>:<content-type>:<n> --mode quote|source --agent <agent id>`
   (`--draft` = the draft's Step 5 payload `key`). Exit 2 or 3: do what the message says, so no finding is lost.
   **Settle each flag when it is dealt with,** here if the copy changed before the write, otherwise in whatever session works through Alex's review comments on the draft: `… open --draft <key>` lists the run and item numbers, then
   `… settle --run <run> --item <n> --as fixed|cut|kept|verified` (kept = Alex kept the copy; verified = checked, the copy was right).

## Step 5 — Write drafts to Notion (via `notion-writer`, CLAUDE.md invariant 5) — YED-259

Once content-correspondent returns drafts and Step 4.5 has checked them, the parent **decides every write and hands them to the one Notion writer** as a payload. The parent never pastes draft text into `notion-create-pages` by hand on this step any more; the writer adds search-before-create, a per-event manifest (a retry can't duplicate a draft) and a read-back of every page.

1. **Build the payload** at `<scratchpad>/notion-payload-<event-slug>.json` (shape documented in `.claude/scripts/notion_payload.py`):
   - `run`: the event name · `manifest`: `.claude/.state/notion-manifests/<event-slug>.json` (gitignored; reused across reruns of this event)
   - one `create` operation per draft into Content Drafts (`parent: {"data_source_id": "6c24c9f5-66c9-4eed-a61d-3f9b87c3f775"}`), `key` = `draft:<event-slug>:<content-type>:<n>`, `dedup` = the draft title, `frozen_statuses: ["scheduled", "published"]`
   - `properties`: `Content Type` per draft (linkedin_post_post, linkedin_dm_speaker, linkedin_dm_host, …) · `Event Phase` = `post_event` · `Content Status` = `needs_review` · `Platform` = `linkedin` · `Event` relation = Notion Event URL · `People` relation = matched People rows · `Goal` + `Target` per `content-patterns/goal-tagging.md`
   - `content`: the draft as plain paragraphs (never code blocks; `notion-write-gotchas.md`), starting with the Step 4.5 `Checks:` callout. Every post draft also carries `## Creative directions` below the #1 variant, then the line `⟦carousel-link⟧`, where the chosen creative is added later
   - **Updates to existing pages** (e.g. a People enrich from Step 3.6 / 3.8a, the Event row): `update` with the bare-UUID `page_id` (gotcha o), `key` = `person:<slug>:enrich-<YYYY-MM-DD>` (or `<type>:<slug>:<purpose>-<date>`), properties only by default. **List every pre-existing page the payload updates in top-level `allowed_page_ids`**; the validator and the writer refuse an update to any page that is in neither the manifest nor that list. Never Email / Phone / Phone Number from a transcript or roster (ADR-9 tier 1); the validator refuses them on People unless the op carries `"alex_provided": true`.
   - **Body edits** (rare here): the writer edits only at parent-chosen `⟦markers⟧` (it does not use `insert_content`). Use `content_updates` on a marker, as in `/event-deep-research` Step 4: insert a dated section before `⟦/research-log⟧`; on a legacy page without the marker, `old_str` = the exact stored last block (≥20 chars) and `new_str` = that block + the section + `⟦/research-log⟧`.
2. **Validate:** `python3 .claude/scripts/notion_payload.py <payload>` must print `VALID`. Fix the payload, never the validator.
3. **Dispatch `notion-writer`** (`model: sonnet`) with the payload path. Show its created / updated / skipped / failed table inline.
   Then **verify:** `python3 .claude/scripts/notion_readback.py <payload>` must print `PASS`. Run it right after the writer returns (a later write to the same page shows up as a diff). A `FAIL` row means that write is not done: fix the operation and re-dispatch it, never edit the page by hand (YED-286, YED-380).
4. **On `failed` rows:** read the error, fix that operation in the payload and re-dispatch; the manifest makes the rerun safe (done rows are skipped). If the writer itself is unavailable, stop: do not write inline. Keep the payload, tell Alex which drafts are unwritten, and re-dispatch when the writer is back (CLAUDE.md invariant 5). Report it in Step 6.

## Step 5.5 — HubSpot CRM write (GATED · selective · create-once) — YED-142

**Spec + rationale:** `docs/archive/proposals/post-event-hubspot-step.md`. Since YED-282 (2026-11-01), `/event-deep-research` writes the event's **named** speakers, presenters, hosts and sponsors to HubSpot pre-event (record shape in `notion-schema.md`). This step **enhances** those records: search first, and add a post-event Note to the existing contact before creating any new one. It creates only people Alex actually met or is deliberately pursuing. Governing rules: pipeline value philosophy (*relationships, not enrichment*), CLAUDE.md invariants **8** (dedup-search before create) and **9** (HubSpot selective, create-once), and the **HubSpot write order** in `.claude/references/notion-schema.md` (Company → Contact + association → Note).

**Topology (hard rule):** all HubSpot writes happen **in the parent thread** — HubSpot writes stay in the parent by policy (CLAUDE.md invariant 5), and the confirmation table must render inline.

### 5.5a — Build the candidate list (selective — default is exclusion)
A person qualifies for a HubSpot write **only if one holds**:
- Alex **actually spoke with them** in the room (`People & Outreach State` → spoke? = yes), OR
- they are an **opt-in outreach target** (named in Step 4), OR
- they are a **deliberate pipeline / job-search target** (e.g. a hiring manager at a company Alex is pursuing).

Everyone else stays in Notion People — do NOT create a HubSpot record for "someone I researched." If the candidate list looks like the whole roster, that is the failure signal — cut it back to real relationships.

- **Showcase reuse:** for a **founder-showcase** event (Step 3.4), the contact-extraction pass already produced the candidate set (founders + explicitly called-out teammates) + the Apollo enrichment CSV — **reuse that set**, don't re-derive.
- **Default skip:** if nobody clears the bar, skip this step and note `HubSpot: skipped — no contact cleared the relevance bar; Notion People holds the roster.`

### 5.5b — Dedup-search (mandatory — Rule 11)
For each candidate, search HubSpot before deciding to write:
- `mcp__claude_ai_HubSpot__search_crm_objects` by **name + company** (email is the primary dedup key when known).
- Classify each: **NEW** (no match) vs **EXISTS** (matched contact — capture its record id).
- (If unsure of internal property names, call `mcp__claude_ai_HubSpot__search_properties` / `discover_hubspot_schema` first — per the HubSpot MCP guidance.)

### 5.5c — GATE: confirmation table (STOP — Alex approves before any write)
Present the full plan and **wait**. This is a Tier-3 irreversible external write — never auto-execute.

```
🧩 HubSpot write plan — [Event Name] ([date])   (post-event · create-once)

| # | Person            | Company       | Status | Action                    | Note preview                                  |
|---|-------------------|---------------|--------|---------------------------|-----------------------------------------------|
| 1 | [name]            | [company]     | NEW    | create Co→Contact→assoc→Note | "Met at [event] [date]; discussed X; next: Y" |
| 2 | [name]            | [company]     | EXISTS | add Note only             | "[event] [date]: discussed X; next: Y"        |
| … |                   |               |        |                           |                                               |

Approve all / edit row N / skip row N / skip HubSpot entirely?
```

### 5.5d — Write (create-once, in dependency order — only approved rows)
- **Company** (if NEW) → `mcp__claude_ai_HubSpot__manage_crm_objects` (standard fields). If the company already exists, reuse it — do not duplicate.
- **Contact** — **NEW** → create + associate to the Company (HubSpot association). **EXISTS** → do **NOT** recreate and do **NOT** field-merge existing properties (Rule 6 — the fragile update path); proceed to the Note only.
- **Note** (every approved row, new or existing) → create a Note engagement via `manage_crm_objects`, associated to the contact, body = `event · date · role · what was discussed · next step`. The Note **is** the event-association mechanism (Static Lists are unavailable via MCP).
  - **Idempotency:** before adding, check the contact for an existing Note that names **this event** — if present, skip (no note-spam on re-run).

### 5.5e — Report
Roll the results into the Step 6 summary: created contacts/companies, Notes added, rows skipped (with reason). If the HubSpot MCP is unavailable, **fail clean** — surface the candidate + note table in chat so Alex can act manually; the Notion writes (Steps 3.7–3.8, 5) are already committed and unaffected.

## Step 5.6 — Speaker deep-dives (OPTIONAL — ask, never auto-run)

Evergreen, one-per-presenter teardown posts built from the `post_event_brief` + transcript. Methodology:
`.claude/skills/content-patterns/speaker-deep-dive.md` (read it in full before running).

1. **Ask Alex:** "Speaker deep-dives for this event? [yes / later / no]". `no` or `later` → skip to Step 5.7
   (note `later` in the summary). No default run.
2. **Standalone on a past event** ("run post-event-content speaker deep-dives for <event>"): allowed for any
   event whose Notion page has a `post_event_brief` + a transcript. Run Step 1.0 (claim) and Step 1 (resolve)
   first (its attendance question included; the answer governs the copy here too), then Step 2 read-only (reuse the local `event-transcripts/YYYY-MM-DD_<Event>.md` if present, else
   2A/2B/2C), then jump here; skip Steps 3–5.5. Release the claim when done.
3. **Build slices** (parent) → **fan out** one `general-purpose` drafting agent per presenter, in parallel, in
   one message; text + web only, working files under gitignored `.claude/.state/deep-dives/<event-slug>/`.
4. **Collect**, re-invoke any thin return alone, then run the full loop (Step 4.2, items 1 to 6) on each speaker's
   variants. Per speaker, set `WD=.claude/.state/deep-dives/<event-slug>/<speaker-slug>` and write there:
   `drafts.json` (`{"variants": {"A": ..., "B": ..., "C": ...}}`), `ledger.json` (every claim, quote, metric and
   hedge in that speaker's variants, sourced to the speaker's slice of the `post_event_brief`, a slide or a
   transcript timestamp; run `content_ledger.py extract --ledger $WD/ledger.json --drafts $WD/drafts.json` for what
   was missed) and `sources.md` (the excerpts the ledger cites). Then `review.py edit` and `rank --edit` with
   `--label <event-slug>-<speaker-slug>`, flags, and `ready` on the rank run (exit 0). Then **write to Notion with the Step 5 loop**
   (`notion-writer`, CLAUDE.md invariant 5): one
   Content Draft per speaker, `needs_review`, 3 reader variants (A, B, C; FMT-01 to FMT-04), plain paragraphs. Nothing lands in a tracked path.
5. **Failure:** no `post_event_brief` → stop and say so; no transcript → paraphrase-only, flagged; a Notion
   write fails → return that draft in chat.

## Step 5.7 — Publish finals to Drive (YED-621, ADR-20)

Finals reach the laptop and phone through Google Drive, not git: no live sync between machines, and no content PR
(the YED-461 branch-and-PR path existed only to move finals off the mini; ADR-20 retires it).

1. **Carousels publish themselves**, once Alex has directed one and the final is rendered. Until then mark
   `carousel-pr` `skipped --reason "waiting for Alex's direction"`. `render_carousel.py` copies every passing render into
   `My Drive/ESEP Finals/<event folder>/<UTC stamp>-<host>/` and prints it as `publish.dest`. A render whose
   `publish` block says `"ok": false` failed: report the error, never work around it.
2. **Publish any other final by name** (a graph or diagram, a debrief page, a Stack Card; never a transcript, recording or folder):
   `python3 .claude/scripts/publish_finals.py <file>... [--event "<MM DD YY Event>"]`. Files outside
   `Event Content/<event>/` need `--event`.
3. Carry each `dest` into the Step 6 summary. A lite run or a run with no render says "nothing published".

## Step 6.5 — Close-check (runs before the Step 6 summary; never blocks)

```bash
python3 .claude/scripts/close_check.py "<event name>" --notion-event-id <Notion Event page id>
```

Read-only: graph event row, claims > 0 (or `claims` skipped with a reason), every linked topic themed. The Notion-side `Themes` on the post draft is self-reported from run-state meta, and so are the routing rows
(skipped until Step 3.8e exists). The run-state gaps print last. The script records its own `close-check` step and
exits 0 on PASS or FAIL. On `CLOSE-CHECK: FAIL (n) — …`, **report the items and offer the fix for each** (re-run the
step, or mark it skipped with the reason). Don't stop the run, and don't hide the line.

On `CLOSE-CHECK: INCOMPLETE (n) — errored: …` (exit 2), a graph read raised, so those checks never ran and the run is
unverified (YED-542). Don't write the summary yet. Read the `ERROR` rows. If an `ERROR` comes from the interpreter (for
example `unsupported operand type(s) for |`), re-run the same command with `.venv/bin/python` instead of `python3`.
Otherwise fix the error (for example, an unreachable graph or a missing `SUPABASE_API_KEY`). Then re-run the
close-check, and write the summary only from a PASS or FAIL verdict. A deliberate skip with a reason in run-state is
still `SKIPPED`, not an error.

## Step 6 — Summary

```
✅ /post-event-content complete: [Event Name]

Transcript source: [Supercut <public_id> — title / ElevenLabs file / manual paste]
Close-check (6.5): [PASS / FAIL n — items]
Attendance (Step 1): [in_room / live / later / no / not answered: graph steps held]
Graph write-back (3.8b/3.8c): [ensure-event ok / claims staged N / skipped: reason]  (counted by the close-check)
Theme assignment (3.8d): [N assigned · M none-fits / skipped: reason], followed by one line per topic: "topic → theme (confidence)" or "topic → none fits (reason)"
Routing (3.8e): [N Linear issues (C created · M matched) · P Project Ideas rows · S stories (local) / skipped: reason]
Output check (4.5): [PASS / FAIL n — name any PARAPHRASE-AS-QUOTE or MISATTRIBUTED finding]
Fact-check log (4.5): [paste `fact_check_log.py count --month <YYYY-MM>`; fails still open: n]
Drafts created: N  (notion-writer: created C · skipped S · failed F · manifest <path>)
  - Tier 1 comment: [Notion URL]
  - Tier 2 post + creative directions ([forms]; waiting for Alex / chosen: [form]): [Notion URL]
  - Bucket A outreach: N drafts
  - Bucket B outreach: N drafts

HubSpot (Step 5.5): [N contacts created / M Notes added / K skipped]  — or "skipped — no contact cleared the bar"
Speaker deep-dives (Step 5.6): [N drafts / later / no]
Finals in Drive (Step 5.7; run-state id `carousel-pr`): [<publish dest>, one per publish / nothing published: reason]

All drafts in needs_review. Edit in Notion → mark approved when ready to ship.
```

---

## Failure modes

- **Nothing in Drive** — check the event window in UTC and the `(Owned) Professional` folder; then try Supercut (2A).
- **No Supercut match** — try `list=shared` and a wider date window once; still nothing → offer 2B (audio file) or 2C (paste). Never guess between two plausible recordings; ask Alex.
- **Supercut transcript `pending`/`processing`** — not final. Tell Alex and stop; do not draft from a partial transcript.
- **Supercut transcript `failed`/`unavailable`** — final (e.g. no audio). Fall back to 2B/2C.
- **Supercut 401/403** — `SUPERCUT_API` missing, expired or wrong workspace (regenerate under Settings → Personal API Tokens). A 403 with "Error 1010" is Cloudflare rejecting the client's user agent, not an auth failure: use curl.
- **Supercut MCP not loaded this session** (added after the session started) — use the REST path; restart Claude Code to pick up the MCP.
- **No transcript at all** — draft from Alex's recap + the pre-event brief (lower fidelity, no verbatim quotes).
- **Notion Event row not found** — present top 3 title-similarity candidates from Events DB. If none, allow "create draft without Notion anchor" path.
- **Notion People DB doesn't match the recalled attendees** — pass attendee names through unmatched; content-correspondent will still draft outreach but Content Draft `People` relation will be sparse. Acceptable — Alex can backfill in Notion if needed.
- **A Notion write fails** — flag the error, return the in-memory drafts to Alex in chat so the work isn't lost. He can paste manually.
- **HubSpot (Step 5.5) MCP unavailable / errors** — fail clean: surface the candidate + Note table in chat for manual entry. Notion writes (Steps 3.7–3.8, 5) are already committed and unaffected. Never retry blindly against the CRM.
- **HubSpot dedup ambiguous** (multiple contacts match name+company) — do NOT guess. Present the matches to Alex in the Step 5.5c gate and let him pick the record or mark NEW.
- **HubSpot candidate list looks like the whole roster** — that's the over-creation signal. Re-apply the 5.5a bar (spoke-with / opt-in / pursued-target) and cut it back; the rest belong in Notion People only.

---

## Why this design

The friction kill is removing the transcript-paste step, not removing Alex from the loop. Supercut already records, transcribes and summarizes; pulling that by API/MCP (vs. finding a file and pasting it) frees Alex from the post-event drain of "now I have to find the file and paste it in." Conditioning (Step 3.5) stays in the loop because no vendor transcript is safe to quote from raw.

The dual-path resolution (GCal ID first, title fuzzy fallback) means:
- Future events captured via `/check-new-events` get the deterministic join automatically
- Existing events from before the GCal ID property was added still work via fallback
- No backfill required for the 2 events tomorrow — they'll match on title+date

Summary + transcript together is intentional: the summary drives angle/thesis decisions, the conditioned transcript provides verbatim quotes for color. Summary alone is too tidy for Alex's documentarian voice; transcript alone is too noisy for fast angle-finding.

---

## Ground truth references

- **Conditioning skill (Step 3.5)**: `.claude/skills/transcript-intelligence/transcript-conditioning/SKILL.md` — speaker resolution, entity glossary, confidence-scored quote bank
- **Downstream skill**: `.claude/skills/content-correspondent/SKILL.md` — content generation logic, bucket sorting, ladder
- **Speaker deep-dives (Step 5.6)**: `.claude/skills/content-patterns/speaker-deep-dive.md` — replaces the retired `/evergreen-deep-dive` command
- **Supercut (Step 2A)**: `.claude/references/supercut.md` — auth, endpoints, MCP vs REST, verified/unverified facts
- **Notion write rules (Step 5, via `notion-writer`)**: `.claude/references/notion-write-gotchas.md` + `.claude/references/notion-schema.md` (full property mapping; Step 5 writes go through the writer per CLAUDE.md invariant 5)
- **HubSpot step spec (Step 5.5)**: `docs/archive/proposals/post-event-hubspot-step.md` — the gated selective create-once pattern + pre-mortem
- **HubSpot CRM schema + Notes convention**: `.claude/references/notion-schema.md` (canonical fields for all three write destinations)
- **Notion Events DB ID**: `9dcbc999-b4ed-4a51-b48a-10aaf171f1ba`
- **Notion Content Drafts DB ID**: `6c24c9f5-66c9-4eed-a61d-3f9b87c3f775`
- **Upstream chain**: `/check-new-events` → `/event-deep-research` writes `Google Calendar Event ID` to Events DB → this command uses it
