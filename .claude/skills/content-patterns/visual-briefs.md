# Visual Briefs Pattern — Carousel-as-Narrative

A reusable content shape for the visual companion to every LinkedIn post Alex
ships. This file is the authoritative definition. Skills that generate or review
visual briefs (`pre-event-content`, `pattern-synthesis`, `content-correspondent`,
and any future content skills) should read it rather than re-derive the shape.

Owner: Alex — personal voice. Edit this file when the visual style or carousel
structure evolves; all skills that import it inherit the change.

---

## The core idea

A LinkedIn post is a thesis. A visual carousel is that thesis told through
**different perspectives** — not the same image redrawn five times, not three
disconnected hero images, but a deliberate narrative arc where each slide takes
a real angle on the post's argument.

The carousel is the public-facing artifact of Alex's documentarian voice. Where
the post text demonstrates synthesis, the carousel demonstrates that the
synthesis is *visible* — the patterns are real enough to render.

Most LinkedIn carousels fail because they treat the format as a slideshow of
the post's bullet points. That isn't a carousel — that's reading reluctance
disguised as engagement. Alex's carousels earn the swipe by giving each slide
a job the previous slide couldn't do.

---

## Default output: the idea picks the form, Alex steers (Alex, 2027-01-02)

**Every post ships with supporting creative. No form is the default.** The research and the shape of the
idea decide whether it is a carousel, a graph, a diagram, video, photography or something else. This
replaces the 27 May allowance for text-only posts and the one-carousel-per-post rule. DMs and prepared
questions never get creative.

Starting points, not rules:

| If the idea is | Try |
|---|---|
| A number or a trend | one strong graph |
| A process, or an argument in steps | a carousel, one of the four arcs below |
| A comparison or a system | one diagram |
| Something Alex built | a screen recording or short video |
| A room, a person or a moment | photography |

**The order. Nothing is rendered before Alex directs.**

1. **Offer directions.** Once the variants are ranked, put two or three creative directions for #1 under a
   `## Creative directions` H2 directly below it, followed by the line `⟦carousel-link⟧` (the insert point for
   any form). Write the draft to Notion and carry on with the run.
2. **Alex directs.** Having read the Deep Read and the variants, Alex picks or changes a direction and sets its
   shape, its style and the information it must carry. If Alex already gave a direction, in the Deep Read
   session or a steering interview, that is step 2: write that one under `## Creative directions` instead of
   inventing others, and start the rough once the draft is in Notion.
3. **One rough version, then stop and wait** for Alex's notes. If Alex approves the rough as it is, it becomes
   the final. Only Alex can shorten this, by saying so.
4. **Check, then the final.**

No answer yet: the draft waits in `needs_review` with its directions, and the run summary lists it as
**waiting for Alex's creative direction**. Never pick for Alex, and never fall back to a carousel.

### Finishing a waiting draft (steps 2 to 4, in this run or a later session)

Starts when Alex gives a direction in chat. A Notion comment counts too, but nothing watches for it: read the
comments when Alex opens a session on that draft.

1. **Load** the Content Draft page, its Event page with the research brief, and the run's `ledger.json` if it
   still exists. Skip a draft that is `scheduled` or `published`. **Confirm which variant Alex is posting.** If
   it is not #1, recheck the direction against that variant's reader and claims, and say what changes.
2. **Rough, made in the main conversation,** not by `visual-renderer`. Structured visuals: HTML in the session
   scratchpad, rendered with `ESEP_PUBLISH=off python3 .claude/scripts/render_carousel.py …`. Images and video:
   the prompt and a described frame, since generating spends credits and waits for Alex's go. Photos and
   screen recordings: which one, the crop and the caption. **Show it and stop until Alex answers.**
3. **Check the creative's own text,** because it is written after the post was checked. Put every headline,
   label, number and quote in a file, each as a plain full sentence with its context ("42% of teams stall at
   handoff", not "42%"), because `output_checks.py` skips headings, bullets and lines under 12 characters. Run its
   `sources` and `pronouns` checks, plus `quotes` against the transcript for anything post-event, then
   `output-evaluator`. Evidence: pre-event = the research brief; roundup = each event's brief; synthesis = both
   briefs; post-event = the `post_event_brief` and transcript. Verify, soften or cut anything unsourced.
4. **Final, by form.**

   | Form | Made by | Delivered |
   |---|---|---|
   | Carousel | `visual-renderer`, brief text in the dispatch | the PDF; `render_carousel.py` copies it to Drive |
   | One graph or diagram | main conversation, one `.slide`, `render_carousel.py <file> --png <out.png>` in the event folder | the PNG (a one-page PDF posts as a document); the same command copies it to Drive, so do not publish it again |
   | Generated image | Higgsfield, after Alex's go on credits | the image, through `publish_finals.py` |
   | Generated video or audio | Higgsfield or Runway, after Alex's go on credits | its link; `publish_finals.py` refuses video and audio, to protect raw recordings |
   | Photo or screen recording | Alex | Alex's own file, with the agreed crop and caption |

5. **Attach.** One `notion-writer` update on the page, with the page id in `allowed_page_ids` and
   `key` = `creative:<page id>:r<n>`. First time: `old_str` = `⟦carousel-link⟧`, `new_str` = the brief under
   `## Visual Brief — <form>` (carousels: `## Visual Brief — N-slide carousel`) + `**Creative (<form>):** <path or link>`
   + a blank line + `⟦carousel-link⟧`. A later version replaces the earlier one: `old_str` = the whole stored block
   from that heading through `⟦carousel-link⟧`, as fetched from the page. Then run `notion_readback.py`.
6. **Report** the form, the number of rounds and the link.

Everything below about arcs, slides and slide count applies **only when the chosen form is a carousel**.
Sourcing, accessibility, recording and consent rules apply to every form.

**Default ship path (updated 2026-08-07 — Claude design; Gamma REMOVED).** Claude
is the default generator for all structured / label-dense visual content — singles
and carousels. After producing the brief, Claude authors the visual as a
**self-contained HTML/SVG design** and renders it to a 4:5 PDF/PNG. Default export is a
headless-Chrome auto-render (⌘P → Save as PDF from a published Artifact is the manual
fallback); see `## Execution` below for the exact command.
Claude renders exactly what's authored — no re-interpretation, which is what broke
dense labels in the removed Gamma/Canva path. See `## Execution — Claude design (default) + Higgsfield
(pictorial)` below.

**Media routing (Alex, 13 Oct):** carousels and structured visuals = Claude HTML → headless Chrome → PDF, rendered by the `visual-renderer` agent (nothing exported by hand); **images and video = Higgsfield**; **Runway = audio only**; **Gamma = presentations only**, never content PDFs or carousels.

**Why Gamma was ripped out (2026-08-07):** Gamma was chosen in 2026-05 over Canva
because Canva's `generate-design` garbled dense labels. But the now-removed Gamma was also a
constrained app that re-interpreted the brief — it re-flowed and mangled dense labels
too, and forced a tool→export hand-off. Authoring the pixels directly in HTML/SVG
removes both failure modes: nothing re-interprets the content, and iteration stays
in-conversation (edit the file, republish, same URL). **Pictorial imagery**
(conceptual / editorial illustration, no dense labels) → **Higgsfield** (13 Oct routing;
line art for ideas, real photos for events). **Canva is vestigial.**

Slide count is determined by the post's thesis complexity, not by a default:

- **3 slides** — single-thesis posts with one supporting data point and one CTA
- **4 slides** — single-thesis posts with two supporting angles, or two-thesis
  synthesis posts
- **5 slides** — two-thesis synthesis posts with a comparison view, weekly
  roundup posts covering 3+ events, or multi-data-point posts where each data
  point earns a slide

If the natural arc fits in 3 slides, do not pad to 5. If the arc actually
requires 6+, the post itself is probably trying to do too much — go back to the
copy.

---

## Option framework: two or three directions (2027-01-02; replaces the 1/1/1 set of 2026-09-28)

Offer **two or three directions in at least two different forms**, not near-identical candidates of one
design. Each is short enough to read in ten seconds:

- **Form**, and why this idea has that shape (one sentence).
- **What it shows:** the exact information it carries that the post text does not, with its source.
- **Rough sketch:** a few lines of text or ASCII. No HTML, image or video yet.
- **What it needs from Alex,** if anything: a photo, a clip, a screen recording.

When `=== Field Color ===` media exists, one direction uses it. One direction may be unexpected: a map, a
poll, a joke card, a format the series hasn't used. Say which one you recommend.

### Recording and consent (short rules)

- Recorded speech from events is **never public**: no clip or audio of a speaker or attendee (Alex, 2 Dec). Text quotes are on the record; nothing is off the record for text (rule `FID-09`, `FID-10`).
- **Confidential or unannounced slides:** never photographed or reproduced exactly; the information can inform the analysis or be cited in paraphrase (rule `FID-08`).
- Wide room shots are fine; **close-ups of a person need their yes**. Speakers on stage are fine and get tagged. If a speaker asks for no photos, none.
- **Hallway talk:** never verbatim and never named; paraphrase it or use it as analysis (rule `FID-08`).
- Alex's own clips of himself (walk-in lines, talking-head takes) are fine. Never an AI avatar or cloned voice presented as him (rule `FID-12`).

**Emphasis: real visual information** — infographics, architecture / flow diagrams, statistics, charts/graphs, matrices, before/after, "where the value moves." Typography-only cards are a fallback, not the goal; never stock or decorative AI imagery. Every statistic in the post is a candidate for a chart or a stat-callout.

**Tooling (updated 2026-08-07): Claude design is the DEFAULT generator for all structured visual content** — every single image and every carousel — authored as self-contained HTML/SVG and published via the Artifact tool, because Claude renders exactly the labels / diagrams / matrices / stat-callouts as authored (no app re-interpretation — the failure mode of the removed Gamma and Canva paths).
- **Author:** hand-write the design — dark editorial ground, ONE meaning-bearing accent (see palette below), real typographic hierarchy, inline SVG for diagrams / arrows / timelines. Load the `artifact-design` (+ `artifact-diagramming`, `dataviz`) skills first for calibration.
- **Size + export:** 4:5 (1080×1350) per slide; use container-query units so it's exact at full size and responsive. Add print CSS (`@page{size:1080px 1350px}` + a page-break per slide) so headless Chrome `--print-to-pdf` (default) — or ⌘P → Save as PDF (fallback) — yields a clean multi-page carousel PDF. See `## Execution` for the render command.
- **Charts: legend on top, high-contrast series (Alex, 2026-10-07).** Put the key above the chart, so the reader knows what each colour means before reading the bars, never after. Every series must stand off the dark ground: no slate-on-slate fills (the open-weight carousel's `#3A4560` "closed" bar nearly vanished; `#38BDF8` open vs `#F59E0B` closed fixed it). Use dark label text on bright fills.
- **Pictorial only:** Higgsfield for conceptual / editorial imagery with no dense labels (13 Oct routing; Claude writes the prompt). Events use real photos, never generated ones. Gamma = presentations only; Canva vestigial.

**Post-event learnings cuts (added 2026-06-27, YED-96).** When the source is a v2 `post_event_brief` with a learnings tier, three high-value visual cuts open up — each must ADD the tactic, never re-print the post's quotes:
- **Pro-Tips checklist** — the room's "if X, do Y" tips as a clean checklist / framework card (Arc 1 mechanism, or a standalone matrix).
- **Pitfalls / anti-patterns** — what NOT to do, as a contrast or red-accent risk card.
- **Best-practice before→after** — a pattern shown as the shift it produces (Arc 3).
Source each tip to the named speaker in the brief; the Arc-4 guard still applies (no quote-card-per-speaker repetition of the post body).

## The four narrative arcs

Every carousel uses one of these four arcs. Each arc is a different way to render
the *same* thesis. The skill picks the arc that matches the post's argument
structure, not the one that's prettiest.

### Arc 1 — Hook → Evidence → Mechanism → CTA

Best for: **single-thesis posts grounded in a specific data point.**

| Slide | Job | Visual mode |
|---|---|---|
| 1 | Hook — a provocation, headline, or unanswered question | Bold typography card |
| 2 | Evidence — the data point that makes the hook real | Single-number data viz with one annotation |
| 3 | Mechanism — the diagram or org chart that explains *why* the data is what it is | Diagram / org chart |
| 4 (optional) | Counterpoint — the strongest objection or the nuance the data hides | Quote card or split-frame comparison |
| Final | CTA — the question the post is asking the reader | Bold typography card with the closing question |

Use this when you want the carousel to mirror the post's argumentative structure.

### Arc 2 — Thesis A → Thesis B → Tension → Take → Invitation

Best for: **two-thesis synthesis posts (pattern-synthesis skill output).**

| Slide | Job | Visual mode |
|---|---|---|
| 1 | Thesis A — one side of the tension, with the speaker/event credited | Quote card or org chart of the side's structure |
| 2 | Thesis B — the other side, in the same visual shape as Slide 1 | Quote card or org chart, mirrored layout |
| 3 | Tension — the strategic question the two theses force against each other | Diagram showing the two arrows pointing at the same target |
| 4 | Take — Alex's lean (or the criterion he's using to decide) | Bold typography with the take in 1-2 sentences |
| 5 (optional) | Invitation — the open question to the reader | Bold typography card |

Slides 1 and 2 must be visually parallel — same layout, same color logic, same
type hierarchy. The parallel structure IS the editorial choice. If the two sides
look different, the reader concludes one is more important than the other.

### Arc 3 — Before → After → What Changed → So What

Best for: **change-over-time posts** (DORA paradox, hiring shift, role
convergence, title rewrite, "category invented in 60 days").

| Slide | Job | Visual mode |
|---|---|---|
| 1 | Before — what the world looked like 1-3 years ago | Org chart, diagram, or stat card |
| 2 | After — what it looks like now | Same shape as Slide 1, transformed |
| 3 | What changed — the specific mechanism or trigger | Diagram with the delta highlighted |
| 4 (optional) | Implication — what teams should do differently now | Bold typography card |
| Final | So what — the question the reader should now ask of their own org | Bold typography card |

Slides 1 and 2 must use the **same visual frame** (same axes, same layout, same
color palette assignments) so the change is legible at a glance. If the frames
differ, the change is hidden.

### Arc 4 — One Question, Five Perspectives

Best for: **multi-speaker panel posts** (the per-speaker curiosity snippet
format), **weekly roundup posts** covering multiple events.

| Slide | Job | Visual mode |
|---|---|---|
| 1 | The question or theme that runs through all perspectives | Bold typography card |
| 2-N | One perspective per slide — each named (speaker / event / company) | Quote card or stat card per perspective |
| Final | Synthesis — what the perspectives reveal together that none reveal alone | Diagram or typography card |

Slides 2-N must all follow the same template (name + role + their angle) so
the reader can compare. Vary the *content*, not the *frame*.

> **Arc 4 guard (added 2026-05-26):** quote/stat cards are valid ONLY if each
> perspective slide ADDS context the post body doesn't already state — e.g., what
> the speaker actually built/demoed, or a distinct data point. If the post text
> already lists the quotes, a quote-card-per-speaker carousel is pure repetition.
> Pick a different arc instead (often Arc 1 or Arc 3) that visualizes the
> *implication* of the convergence rather than re-printing the quotes.

> **Arc 4 variant — Company-Spotlight Grid (added 2026-08-25):** for **founder /
> startup showcase** recaps (see `founder-showcase.md`), slides 2…N are one
> **company card** each, in an identical frame (founder/role · one-liner · Problem ·
> Unique · Recent/funding · Hiring · stage/HQ), bracketed by a cover (Slide 1) and a
> synthesis (Slide N). The added information is the structured 6-dimension breakdown
> the post text only summarizes — not a re-print. Amber (hiring) accent. First shipped:
> The Shortlist — August Founder Showcase.

---

## Universal slide requirements

Every slide in every carousel must specify:

1. **Slide N of N** — explicit position in the arc, with the arc name from above.
2. **Job** — one sentence on what this slide does that the others don't.
3. **Visual mode** — pick from:
   - Bold typography card
   - Single-number data viz
   - Diagram / org chart
   - Quote card (named source, dated)
   - Split-frame comparison
   - Framework / matrix
4. **Headline** — max 8 words. Will be rendered at ~48px minimum on 1080px-wide
   canvas.
5. **Body / content** — the text, data, or diagram description that fills the
   slide. Spell out exact text — do not say "include the relevant stat" without
   naming the stat.
6. **Palette** — dark background + white text + ONE accent color. Accent by topic:
   - Tech / AI / agents → blue (#1E40AF or similar saturated cobalt)
   - Data / infrastructure → green (#059669 or similar deep emerald)
   - Business / GTM / hiring → amber (#D97706 or similar burnt orange)
   - Contrarian / security / risk → red (#DC2626 or similar)
   - Documentarian / synthesis → off-white on dark slate, no accent (signals
     editorial mode)
7. **Source attribution** — small text, bottom corner. Format: "Source: [name],
   [year]." Required if any data point or quote appears on the slide.
8. **Alt text** — one sentence describing what the slide *shows*, not how it
   *looks*. This is the accessibility artifact and the LLM-readable version of
   the slide for posts that get scraped by agents.
9. **Tool routing** (updated 2026-08-07 — Claude design default):
   - **Any slide whose meaning depends on text labels** (boxes + arrows, before/after,
     "where the value moves," stack/layer diagrams, matrices, stat cards, timelines) —
     **author as Claude HTML/SVG** (real text + inline `rect`/`line`/`path`, published
     via the Artifact tool). The label is real text, never generated pixels — which is
     why this beats both Canva shape-layouts and any raster tool. This is the default
     for essentially every content-pipeline slide.
   - **Higgsfield** — illustrative or *textless* conceptual imagery only (events use real photos)
     (no embedded labels to misspell). Claude writes the prompt.
   - **Avoid** — any generated/raster image for a slide whose meaning depends on text
     labels (labels come out garbled / duplicated / misspelled — observed live on the
     AI Demo Night "moat moves" visual, 2026-05-26). Gamma removed; Canva vestigial.

---

## Execution — Claude design (default) + Higgsfield (pictorial)

**Default = Claude design (HTML/SVG → headless Chrome).** Author the carousel/single
as one self-contained HTML file — a `.slide` frame per slide at 4:5 (1080×1350), dark
editorial ground, one meaning-bearing accent, real typographic hierarchy, and
hand-authored inline SVG for diagrams / arrows / timelines. Load `artifact-design`
(+ `artifact-diagramming`, `dataviz`) first. Render the PDF with headless Chrome (see
Export below; each slide prints as one 4:5 page → LinkedIn carousel). Publishing via the
Artifact tool is optional, for preview or in-conversation iteration (edit the file,
republish to the same URL). No app re-interprets the content — the labels render exactly as written.

### Export — automated PDF (default), ⌘P manual fallback

The carousel renders to an upload-ready 4:5 PDF **fully automatically** — no Gamma/Canva,
no manual print dialog. Verified live 2026-08-12 (RevGenius "Where the Value Moved").

1. **Author for clean pagination.** In the HTML: one `.slide` per slide at 1080×1350;
   `@page{size:1080px 1350px;margin:0}`; `-webkit-print-color-adjust:exact` (so backgrounds
   print); `.slide:not(:last-child){break-after:page}` (avoids a trailing blank page). Fonts
   must be CSP/offline-safe — **macOS system faces only** (e.g. Iowan Old Style + Menlo),
   never a webfont URL (it will silently fall back).
2. **Render with headless Chrome** — preferred: `python3 .claude/scripts/render_carousel.py <file.html> --png <preview.png>` (renders, then checks overflow, page count and 4:5 size; the `visual-renderer` agent runs it). Manual equivalent:
   ```
   "/Applications/Tech Stack/Google Chrome.app/Contents/MacOS/Google Chrome" \
     --headless=new --disable-gpu --no-pdf-header-footer --virtual-time-budget=3000 \
     --print-to-pdf=OUT.pdf "file://IN.html"
   ```
   ⚠️ Chrome is at the **NON-standard path** `/Applications/Tech Stack/Google Chrome.app` on
   Alex's machine — there is no `/Applications/Google Chrome.app`. Locate it with
   `mdfind "kMDItemCFBundleIdentifier == 'com.google.Chrome'"`; don't assume the default.
3. **Verify before handing over.** Grep the PDF bytes for page count and `/MediaBox` — expect
   N pages at `810 1013` pt (= 1080×1350 px @72dpi). Optionally screenshot the stacked slides
   (`--screenshot --window-size=1160,<N×1350 + gaps>`) and eyeball for overflow / clipped labels.
4. **Deliver** the PDF for a LinkedIn **document** post (renders as the swipeable carousel);
   drop a copy in the event folder.

**Fallback:** if headless Chrome isn't available, publish the HTML via the Artifact tool and
Alex exports with ⌘P → Save as PDF — the same `@page` CSS makes it a clean multi-page carousel.

**Pictorial imagery = Higgsfield** (13 Oct routing). Claude writes an architectural
prompt (composition + style + mood + negatives; see `AI Image Generation` under the
visual spec below). Use only for conceptual / editorial illustration with no dense labels;
events get real photos, never generated ones.

### Frame parallelism (tool-neutral rule, kept from the retired MCP section)

For Arc 2 (Thesis A vs B) and Arc 3 (Before vs After), structurally paired slides MUST share a visual
frame: same quote placement, same attribution layout, same font hierarchy. The same applies to Arc 4
(One Question, N Perspectives): slides 2 through N-1 share a frame; slide 1 (question) and slide N
(synthesis) are distinct typography slides that match each other. In Claude design this is one shared
CSS class per paired slide type.

> The retired Gamma and removed Canva MCP mechanics (pre-2026-08) that lived here were deleted 2026-09-19 (YED-200). They
> are in git history if ever needed. The live path is the Execution section above.


## Quality gates

Run these against every carousel brief before shipping it into Notion. For any other form, run the ones that
apply: thumb test, source citations, and "does it add information the post lacks?"

- **Arc fit** — does the chosen arc match the post's argumentative structure?
  If you used Arc 1 (Hook → Evidence → Mechanism → CTA) for a two-thesis
  synthesis post, the arc is wrong. Pick again.
- **Job differentiation** — can each slide's "job" sentence be swapped with
  another slide's? If yes, two slides are doing the same thing. Cut one.
- **Frame parallelism** — for Arc 2 (Thesis A vs B) and Arc 3 (Before vs After),
  the structurally paired slides must share visual frame. Different frames hide
  the comparison.
- **Thumb test per slide** — on a 375px iPhone SE viewport, is the headline
  readable in 2 seconds without zooming? If not, the headline is too long or
  the font is too small.
- **Source citations** — any slide with a number or a named quote must have a
  source line. Carousels without sources read as opinion, not reporting.
- **Slide count integrity** — is each slide load-bearing? If you could ship the
  carousel without slide 3 and lose nothing, slide 3 is decoration. Cut it.
- **Adds information (not repetition)** — does each slide carry something the
  post text doesn't already say? A slide that re-prints a quote or line from the
  post fails. Visuals add structure, comparison, progression, or a diagram —
  never a re-typeset of the copy. (Added 2026-05-26.)
- **Final slide earns the swipe** — the final slide is what the reader is left
  with. A weak final slide ("Follow for more") tells the reader the carousel
  was filler. The final slide should be the question, the take, or the
  synthesis — never housekeeping.

---

## Anti-patterns

The following kill carousels and should be flagged in any brief that drifts
toward them:

- **Five versions of the same image.** A carousel is not a redundancy mechanism.
  Each slide must take a different perspective on the same thesis.
- **Recap-of-the-post slides.** "Here's what we covered." The carousel IS the
  coverage. Recap slides signal the carousel doesn't trust the rest of itself.
- **Quote-card carousels that re-print the post body.** If the slides just
  typeset quotes or lines already written in the post, the carousel adds nothing
  — it's text-forward repetition, not visual content. A visual earns its place
  only by adding a structure, comparison, progression, architecture, or
  "where-the-value-moves" view the copy doesn't carry. (Added 2026-05-26, AI Demo
  Night post review.)
- **Generic AI hero shots.** A glowing brain, a robot at a desk, a city skyline
  with overlay text. Stock-AI imagery is the visual equivalent of consultant-ese.
- **Photographic people on individual slides.** Generated faces or photographic
  portraits introduce uncanny-valley risk and consume attention away from the
  argument. Use quote cards with names typed, not faces.
- **Decorative iconography.** Lightbulbs, gears, arrows pointing nowhere. If an
  icon isn't load-bearing in the diagram, remove it.
- **Color-by-vibe.** Pink and purple gradients because they look "AI-ish."
  Accent color is determined by topic per the palette rules above — never by
  mood.
- **"Follow for more" final slides.** The final slide is the synthesis or the
  question. The follow-me ask undermines the documentarian voice.
- **Inconsistent type hierarchy.** Body text smaller than caption text, headline
  competing with multiple sub-headlines. One headline per slide, one body block,
  one annotation max.
- **Stat-without-context slides.** "242%" alone is a number, not an argument.
  Every data point needs the question it answers.

---

## Voice propagation rule

When `update-voice-and-style.md` runs, it propagates to this file too. Visual
voice is part of voice — the typography choices, the color rules, the
anti-patterns listed above all carry editorial weight. If Alex's written voice
evolves (e.g., he leans further into contrarian framing), the visual brief
defaults evolve with it (e.g., red accent becomes more common, quote cards lead
more often).

Edits to this file should be made under one of:

- **Style evolution** — when the visual voice itself changes (new palette, new
  arc, new anti-pattern).
- **Tool capability shift** — when a generation tool's text-rendering quality
  changes the routing logic (e.g., Imagen 5 ships and can do dense org charts
  better than GPT-Image-1).
- **Quality gate failure pattern** — when multiple carousels fail the same gate,
  add it explicitly so the gate becomes preventive.

Do not edit this file to fix a single post's visual problem. Fix the post; only
edit here when the pattern is repeating.

---

## Output schema (copy into the Notion Content Draft page body)

Use this exact structure. Skills that write to Notion should produce this block
verbatim and append it under the LinkedIn post copy with a `## Visual Brief —
N-slide carousel` H2.

```
## Visual Brief — N-slide carousel (Arc: [arc name])

**Carousel thesis:** [one-sentence restatement of the post's thesis, framed
visually — what the reader should walk away with after swiping through.]

**Slide count:** N
**Aspect ratio:** 4:5 (1080x1350) — LinkedIn carousel default
**Tool routing summary:** [nearly always "all slides → Claude design (HTML/SVG)"; note any slide that is textless pictorial → Higgsfield]

---

### Slide 1 of N — [Job]

- **Visual mode:** [bold typography / data viz / diagram / quote card / etc.]
- **Headline:** [max 8 words]
- **Body / content:** [exact text or diagram description]
- **Palette:** dark bg + white text + [accent color, with hex]
- **Source attribution:** [if any data point or quote — exact source line]
- **Alt text:** [one sentence describing what the slide shows]
- **Tool:** [Claude design (HTML/SVG) — default; Higgsfield only for textless pictorial]

### Slide 2 of N — [Job]

[same structure]

[... continue for all N slides ...]

---

**Quality gate checks:**
- Arc fit: [pass / flag — why]
- Job differentiation: [pass / flag]
- Frame parallelism (if Arc 2 or 3): [pass / flag / n/a]
- Thumb test per slide: [pass / flag — which slide]
- Source citations: [pass / flag]
- Final slide earns the swipe: [pass / flag]
```

---

## Reference

- `.claude/skills/content-patterns/two-thesis-synthesis.md` — pattern for the
  two-thesis text post that Arc 2 visually mirrors.
- `.claude/references/content-style-guide.md` — written voice rules; visual
  voice rules above must remain consistent with the style guide's tone.
- `.claude/references/content-anti-patterns.md` — language anti-patterns;
  visual anti-patterns above are the parallel set.
- `notion-schema.md` + `notion-write-gotchas.md` — Notion Content Drafts schema, property gotchas (multi-select
  JSON-array-string, relations as full page URLs, etc.).

---

# Visual spec (moved from `content-style-guide.md` and `content-anti-patterns.md`, 2 Dec 2026, YED-546)

The style guide now holds voice only (`.claude/references/style/registry.yaml` plus the readable guide). Everything below is the visual and platform spec. Stale tool and workflow sections were dropped in the move (Gemini/Imagen 3, the manual ⌘P export as default, "no locked brand kit"); the routing above is current.

**Visuals must add, never repeat.** A visual earns its place only by adding information the post text doesn't carry: a structure, comparison, progression, architecture, or "where the value moves" view. Every post ships with creative; the idea picks the form and Alex steers it (see *Default output* above).

### Format & Sizing (LinkedIn-Optimized)

LinkedIn's mobile feed crops to fit. **4:5 portrait is the default** — it takes
**25% more vertical screen space than 1:1 and 122% more than 16:9** — at a fixed feed
width a 4:5 image is 1.25× as tall, 1:1 is 1.0×, and 16:9 is 0.5625×, so 1.25/0.5625 = 2.22.
(Corrected 2026-09-20: this read "~20%" and "~65%". Three judge seats independently flagged
the line; the arithmetic is checkable and the old 65% understated the case for 4:5.) More
of the feed occupied is the mechanism people cite for longer dwell; treat the dwell-time
link as the reason to prefer 4:5, not as a measured result of ours.

| Format | Dimensions | When to Use |
|---|---|---|
| Single image (default) | 1080x1350 (4:5) | Most pre-event and post-event visuals |
| Single image (acceptable) | 1200x1200 (1:1) | Only when 4:5 crops the content badly |
| Carousel / PDF slides | 1080x1350 (4:5) — consistent across all slides | Multi-step narratives |
| Retina export | Create at 2160x2700, export at 1080x1350 | Always — no exceptions |

- File format: **PNG** for graphics with text, **JPG** for photos, **PDF** for carousels
- Max file size: **5 MB per image**, 100 MB per PDF carousel (corrected 2026-09-30: this read 10 MB; LinkedIn's photo limit is 5 MB)

### LinkedIn Media Limits (personal profile, organic — added 2026-09-30)

Hard limits from LinkedIn's own help pages, checked 2026-09-30. Use each medium's own page: the general media-types page (a564109) gives a blanket 100 MB figure that contradicts the per-medium pages. Ads specs differ; these are organic.

| Medium | Hard limits | Source |
|---|---|---|
| **Video** | MP4/MOV/WEBM and others · 75 KB–5 GB · 3 s–15 min · ratio 1:2.4 to 2.4:1 (9:16, 4:5, 1:1, 16:9 all OK) · 256x144 to 4096x2304 · 10–60 fps · captions via SRT, desktop upload only | [a548372](https://www.linkedin.com/help/linkedin/answer/a548372), [a552177](https://www.linkedin.com/help/linkedin/answer/a552177) |
| **Images** | Up to 20 per post · 5 MB each · ≥552x276, 1080 px wide recommended · ratio 3:1 to 4:5 · alt text supported · no image + link preview in the same post | [a527229](https://www.linkedin.com/help/lms/answer/a527229) |
| **Document (carousel)** | PDF/PPT/DOC · 100 MB · 300 pages · 1 per post · **title required** · **viewers can download it** · not editable after posting · animations render static · flatten layers, one page size | [a518909](https://www.linkedin.com/help/linkedin/answer/a518909) |
| **Text** | Post 3,000 chars · article 125,000 chars · comment 1,250 chars max (third-party figure; 2,297 failed on 2026-10-07; lower it if anything ≤1,250 fails; see The Learn-More Set) | [a528176](https://www.linkedin.com/help/linkedin/answer/a528176), [a522483](https://www.linkedin.com/help/linkedin/answer/a522483) |
| **Poll** | 2–4 options · question ≤140 chars, options ≤30 · 1 day to 2 weeks | [a522948](https://www.linkedin.com/help/linkedin/answer/a522948) |
| **Live** | ≤4 h · access needs >150 followers/connections · third-party streaming tool | [a548518](https://www.linkedin.com/help/linkedin/answer/a548518) |
| **Scheduling** | 10 min to 3 months ahead · events/jobs can't be scheduled | [a1347212](https://www.linkedin.com/help/linkedin/answer/a1347212) |

**Operating rules that follow:**
- **One media type per post. Video and images never mix** (working assumption, Alex 2026-09-30; LinkedIn documents no rule, but image + link is officially blocked and mixed media is reported unsupported). Pick the medium per post.
- **4:5 is the tallest single image LinkedIn accepts.** A 9:16 still falls outside the 3:1–4:5 range and gets cropped or letterboxed; reserve 9:16 for video.
- **Native image carousels were removed (Dec 2023).** A swipeable carousel is a document post.
- **Carousel PDFs are public files.** Anyone can download one, so nothing goes on a slide that wouldn't survive being saved and forwarded.
- **Video captions:** burn them in rather than relying on the desktop-only SRT upload.

**Benchmarks, not LinkedIn rules (third-party, low–medium confidence):** the "see more" fold (~140 mobile / ~210 desktop chars), the outbound-link reach penalty (~60%, Forbes 2026-07-30; the reason links go in the first comment), the carousel slide-count sweet spot, and any hashtag cap. LinkedIn publishes no recommended organic video length.

**Unverified (settle by test post, not desk research):** organic custom video thumbnails, animated GIF behavior in feed posts. *(The 1,250-char comment cap moved to the Text row, 2026-10-07.)*

### The 2-Second Thumb Test (Non-Negotiable Quality Gate)

If the core message isn't readable in 2 seconds while scrolling on a phone, the visual fails.
This is the visual equivalent of the post's hook.

- **Max 8 words** in the primary headline on any image
- **Min font size: 48px at 1080px wide** (~4.5% of image width)
- **Contrast: light-on-dark OR dark-on-light. Never medium-on-medium.**
- **No paragraph text on images.** That's what the post body is for.
- Test at 375px wide (iPhone SE viewport) before shipping — if you squint, it's too small

### One Visual = One Idea

Each image communicates exactly one concept. If the post caption has to explain
the image, the image isn't working. If the image tries to show three things, none land.

- Data visual → one stat or one comparison
- Framework visual → one diagram or one process
- Quote card → one quote, attributed
- Carousels tell multi-step stories, but each slide still gets one idea

### Data Visual Principles

When visualizing a stat, **extract the insight** — don't recreate the full chart.
The audience is scrolling, not analyzing.

- Lead with the number: "23% improvement" at 72px bold, context smaller beneath
- Comparison format: before/after, side-by-side, or progress bar — not raw charts
- Kill chart junk: no gridlines, no 3D, no legends requiring cross-reference
- **One accent color** for the data point you want seen. Gray for everything else.
- Source attribution: small text, bottom corner — "Source: [name], 2026"

### Carousel Architecture

Carousels (uploaded as LinkedIn PDFs) need structure to pay off.

- **Slide 1 (Hook):** Bold headline + visual hook. This is the thumbnail — treat like a book cover.
- **Slides 2-N (Content):** One idea per slide, consistent layout, progressive narrative.
- **Final slide:** on a day post, the day's other events (Alex, 9 Nov). Otherwise a specific question tied to the post's tension, or the Hub link.
- **Slide count:** 3–5, chosen by thesis complexity (see Default output above). Never pad to 5.
- **Page numbers:** Bottom corner, small — signals "there's more to swipe."

### Color Strategy

**Brand tokens (Alex, 30 Sep):** the signature acid green `#8FE83A` is the underline and the name mark; keep the dark base plus topic accents. Photo-real for events (real photos only, never generated), line-art illustration for ideas. Visual recognition compounds over time.

- Safest high-impact formula for carousels: **Dark background + white text + one accent color**
- **Photos are the second palette** *(added 2026-09-28 — voice v2)*. A real photo of a real room beats a typeset card for any post whose value is *being there*.
- Accent by topic area:
  - Tech / AI → blue
  - Data / infrastructure → green
  - Business / GTM → amber
- **Never more than 3 colors** in a single visual (background + text + one accent), plus the signature green mark. The red contrarian accent is retired (2 Dec): red next to the signature green is a red-green pair.
- Avoid: red-green pairings (colorblind-hostile), pure white backgrounds (mobile glare), neon-on-neon

### No Stock Photo Energy — Ever

"Stock photo energy" means generic, interchangeable, could-be-any-company. The
visual must be specific to *this* content.

- ✓ Good: A designed stat card with the actual number from the research brief
- ✓ Good: A diagram mapping the actual framework the post discusses
- ✓ Good: A generated line-art illustration of a specific concept in the post (never a generated photo of an event: photo-real means a real photo)
- ✗ Bad: Stock photo of people shaking hands, laptops on desks, abstract geometric patterns
- ✗ Bad: A Canva template where only the text changed — if the layout looks familiar, it's a template

### AI Image Generation: Be Architectural, Not Aspirational

When prompting Higgsfield for custom visuals, treat the prompt like a
creative brief, not a wish. Prompt quality directly determines output quality.

- **Specify composition:** "centered, symmetrical, negative space on left for text overlay"
- **Specify style explicitly:** "flat vector illustration" / "editorial magazine photography" / "technical diagram style" — **never** "professional looking"
- **Specify negatives:** "no text, no watermarks, no people, no generic tech imagery"
- **Specify mood:** "authoritative and clean" vs. "bold and provocative" vs. "minimal and sophisticated"
- **Iterate:** the first output is a draft. Refine until it passes the brief.

### Accessibility (Non-Negotiable)

- **Alt text on every image** — LinkedIn supports it. Describe what the visual *shows*, not what it *looks like*.
- **Never rely on color alone** to convey meaning — pair color with labels, patterns, or icons.
- **Contrast ratio 4.5:1 minimum** for text on background (verify with WebAIM contrast checker)
- **No flashing or rapid animation** in GIFs
- **If it's a data visual, include the data in the post text too** — the image complements, never replaces

### Format Selection by Content Type

Match format to content, not vice versa. Don't make a carousel when a single image is sharper.

| Content Moment | Best Format | Why |
|---|---|---|
| One killer stat | Single image, 4:5 portrait | Hero number + context. Clean, shareable. |
| Process or framework | Carousel (3–5 slides) | Each step gets a slide. Swipe = narrative momentum. |
| Hot take / contrarian insight | Bold typography card, or a 60–90 s talking-head clip | Text IS the visual, or the tone of voice is. |
| Event recap with multiple moments | Carousel with photos | Correspondent angle. Each slide = one moment. |
| Being there (room, slide, view, food) | 2–4 phone photos, LinkedIn multi-image | A real room beats a typeset card. *(Added 2026-09-28 — voice v2.)* |
| Walk-in / walk-out | 30–60 s face clip, 9:16 vertical, captions on | The arc's video half. *(Added 2026-09-28 — voice v2.)* |
| A build shipping | 30-Second Demo: screen + camera, 60–120 s | Show it doing the thing, then what it didn't do. *(Added 2026-09-28 — voice v2.)* |
| A mechanism clearer in motion | 8–15 s motion card (Claude HTML/SVG animation) | Motion carries the mechanism. *(Added 2026-09-28 — voice v2.)* |
| A dispatch with no time to write | ~2 min audiogram in Alex's real voice + photos | Labeled as his voice; never a clone. *(Added 2026-09-28 — voice v2.)* |
| Before a multi-room night | LinkedIn native poll | Cheap interaction; report the result in the recap. *(Added 2026-09-28 — voice v2.)* |
| Comparison (before/after, X vs Y) | Single image, split layout | Side-by-side at a glance. |
| Conceptual or abstract idea | Generated line-art illustration (Higgsfield) | Ideas get line art; events get real photos. |
| Multi-event weekly preview | Carousel (3–5 slides; group events when there are more than 5) | Each event gets its own visual treatment. |

### LinkedIn Media Limits (personal profile, organic — added 2026-09-30)

Hard limits from LinkedIn's own help pages, checked 2026-09-30. Use each medium's own page: the general media-types page (a564109) gives a blanket 100 MB figure that contradicts the per-medium pages. Ads specs differ; these are organic.

| Medium | Hard limits | Source |
|---|---|---|
| **Video** | MP4/MOV/WEBM and others · 75 KB–5 GB · 3 s–15 min · ratio 1:2.4 to 2.4:1 (9:16, 4:5, 1:1, 16:9 all OK) · 256x144 to 4096x2304 · 10–60 fps · captions via SRT, desktop upload only | [a548372](https://www.linkedin.com/help/linkedin/answer/a548372), [a552177](https://www.linkedin.com/help/linkedin/answer/a552177) |
| **Images** | Up to 20 per post · 5 MB each · ≥552x276, 1080 px wide recommended · ratio 3:1 to 4:5 · alt text supported · no image + link preview in the same post | [a527229](https://www.linkedin.com/help/lms/answer/a527229) |
| **Document (carousel)** | PDF/PPT/DOC · 100 MB · 300 pages · 1 per post · **title required** · **viewers can download it** · not editable after posting · animations render static · flatten layers, one page size | [a518909](https://www.linkedin.com/help/linkedin/answer/a518909) |
| **Text** | Post 3,000 chars · article 125,000 chars · comment 1,250 chars max (third-party figure; 2,297 failed on 2026-10-07; lower it if anything ≤1,250 fails; see The Learn-More Set) | [a528176](https://www.linkedin.com/help/linkedin/answer/a528176), [a522483](https://www.linkedin.com/help/linkedin/answer/a522483) |
| **Poll** | 2–4 options · question ≤140 chars, options ≤30 · 1 day to 2 weeks | [a522948](https://www.linkedin.com/help/linkedin/answer/a522948) |
| **Live** | ≤4 h · access needs >150 followers/connections · third-party streaming tool | [a548518](https://www.linkedin.com/help/linkedin/answer/a548518) |
| **Scheduling** | 10 min to 3 months ahead · events/jobs can't be scheduled | [a1347212](https://www.linkedin.com/help/linkedin/answer/a1347212) |

**Operating rules that follow:**
- **One media type per post. Video and images never mix** (working assumption, Alex 2026-09-30; LinkedIn documents no rule, but image + link is officially blocked and mixed media is reported unsupported). Pick the medium per post.
- **4:5 is the tallest single image LinkedIn accepts.** A 9:16 still falls outside the 3:1–4:5 range and gets cropped or letterboxed; reserve 9:16 for video.
- **Native image carousels were removed (Dec 2023).** A swipeable carousel is a document post.
- **Carousel PDFs are public files.** Anyone can download one, so nothing goes on a slide that wouldn't survive being saved and forwarded.
- **Video captions:** burn them in rather than relying on the desktop-only SRT upload.

**Benchmarks, not LinkedIn rules (third-party, low–medium confidence):** the "see more" fold (~140 mobile / ~210 desktop chars), the outbound-link reach penalty (~60%, Forbes 2026-07-30; the reason links go in the first comment), the carousel slide-count sweet spot, and any hashtag cap. LinkedIn publishes no recommended organic video length.

**Unverified (settle by test post, not desk research):** organic custom video thumbnails, animated GIF behavior in feed posts. *(The 1,250-char comment cap moved to the Text row, 2026-10-07.)*

### Visual anti-patterns

| Pattern | Why It Fails |
|---|---|
| Stock photo energy | Generic, interchangeable. Handshakes, laptops on desks, abstract geometric patterns. Signals "I didn't make anything specific to this content." |
| Canva template tell | A template where only the text changed. If the layout looks familiar to a scroller, the template did the work — not you. |
| Paragraph text on images | That's what the post body is for. Images get max 8 words in the headline. |
| Font under 48px at 1080px wide | Fails the 2-second thumb test. If you squint at 375px wide (iPhone SE viewport), the scroller won't read it either. |
| Medium-on-medium contrast | Gray text on gray, pastel on pastel, light blue on beige. Light-on-dark or dark-on-light only. |
| Chart junk | Gridlines, 3D effects, legends requiring cross-reference. Extract the insight, don't recreate the chart. |
| More than 3 colors in a visual | Background + text + accent = 3, plus the signature green mark. More is noise. |
| Red-green color pairings | Colorblind-hostile. 8% of men can't reliably distinguish. Use labels or patterns alongside color. |
| Pure white backgrounds on mobile | Glare on phones. Dark backgrounds read better in LinkedIn's mobile feed. |
| Neon on neon | Unreadable. Also tacky. |
| 16:9 landscape default | Loses vertical screen space vs 4:5 (a 4:5 image is 2.22× as tall at feed width). Default is 1080x1350 (4:5 portrait). Phone clips are 9:16 vertical; 16:9 is acceptable for screen-demo video. (Note added 2026-09-28 — voice v2.) |
| **Card-only feed** | Ten consecutive posts with a typeset card and no photo, clip or face is a format failure, not a taste choice. (Added 2026-09-28 — voice v2.) |
| Carousel over 5 slides | The post is probably trying to do too much. Go back to the copy. |
| Missing page numbers on carousel | No signal that there's more to swipe. Put them small, bottom corner. |
| Missing alt text | Accessibility miss. Every image, every time. |
| Relying on color alone to convey meaning | Use labels, patterns, or icons alongside color — not instead of them. |
| Tiny or missing source attribution on data visuals | If the number is worth showing, the source is worth citing. Small text, bottom corner. |
| Visual tries to show multiple ideas | One visual = one idea. If you need three, make three visuals (or a carousel). |
| **Quote-card carousel that re-prints the post** | Visuals must ADD information, not repeat the copy. Ensconcing quotes/lines already in the post body into slides is text-forward repetition, not visual content. Use visuals for architectures, user journeys, graphs, before/after states, frameworks, or "where the value moves" diagrams — anything clearer or more compelling *in visual form*. If a slide adds no new / simpler / more-compelling information beyond the text, cut it. (Added 2026-05-26, AI Demo Night post review — supersedes the default Arc-4 quote-card carousel pattern; propagate to `content-patterns/visual-briefs.md`.) |

### AI image prompting anti-patterns

| Pattern | Why It Fails |
|---|---|
| Aspirational adjectives ("professional looking") | Meaningless to the model. Specify style concretely: "flat vector illustration" / "editorial magazine photography" / "technical diagram style". |
| No negative prompts | The model fills gaps with defaults. Specify what NOT to include: "no text, no watermarks, no people, no generic tech imagery, no stock photo energy". |
| Single-shot acceptance | The first output is a draft, never the deliverable. Refine until it passes the brief. |
| No composition spec | The model centers everything by default. Specify: "symmetrical, negative space on left for text overlay" / "wide landscape" / "centered subject with asymmetric framing". |
| No mood specification | Output drifts generic. Specify: "authoritative and clean" / "bold and provocative" / "minimal and sophisticated". |
| Treating the prompt as a wish, not a brief | Prompt quality = output quality. Write architecturally: composition + style + mood + negatives. |
