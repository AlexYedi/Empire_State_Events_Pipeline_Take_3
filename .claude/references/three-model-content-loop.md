# Three-model content loop (spec)

Status: approved by Alex on 2 Dec 2026 (YED-544, items 1 and 5; council `council-20261202-105736`, blind round). The variants were re-cut by reader later on 2 Dec (YED-546). This replaces #445's six-variant plan (A–D from Claude, E from Gemini, F from Codex). Alex, 2 Dec: "I won't read 6 variants."

**Shape:** Claude writes. Gemini and Codex edit. All three rank. Alex reads three posts, best first.

## 1. Draft (Claude)

Three variants per post, one per reader (Alex, 2 Dec, superseding Take / Number / Question from earlier that day). The readers differ mainly in technical awareness; every variant still has to work for a general reader.

| Variant | Written for | Altitude |
|---|---|---|
| **A** | hiring managers (reader #1) and potential future buyers | commercial judgment: what this means for a company deciding to hire or buy. Business-level technical depth. This variant carries the hiring-manager angle |
| **B** | sales and technical leaders in the AI space | practitioner depth: the mechanism, the trade-offs, what they would do differently. Higher technical awareness |
| **C** | the reader: whoever missed the room | plain language, every term explained, the same evidence. "Speaks to the reader" |

The opener is open in every variant: a take, a number with its baseline, or a specific question all fit, as long as it is a pattern break. When the opener is not the question to the reader, that question follows within the opening lines (FMT-17). All three variants use the same evidence and, for post-event posts, the same framework (slides plus the quote over them). There is no standing contrarian slot.

The day post keeps its order: the Going event leads, and the Pending events, then the Alternative events, follow under "Additional notable events today:". With no Going event, the Pending events share the body equally and only Alternative events sit under that header (FMT-06). Alternative events get a light check instead of full research (`pre-event-content` Step 3); their facts and URLs go in the §2 ledger like any other claim, and copy never says Alex is not attending (FID-07). That block is shared by all three variants and is edited once. If two variants make the same point once their opening lines are removed, redraft one of them. The only length limit is the channel's: LinkedIn's 3,000-character cap per variant (shared block included); on X, 280 characters per post, with a thread's hook under 200.

### Drafting order (YED-688)

For three-variant LinkedIn posts about an event or a build. X posts, the roundup, The Shortlist and pattern-synthesis keep their own formats. Show steps 1 and 2 (the evidence list with sources, and the three lines) before the drafts; the list starts the §2 ledger.

1. **Pick the shared evidence first:** the sourced items the post stands on, usually 4 to 6; never pad when fewer hold up. A slide and the quote over it count as one item. All three variants use those sourced facts and no others.
2. **Settle one line per variant:** the decision or question its reader has, and what this evidence changes about it. A: a hiring or buying decision. B: a design or go-to-market choice. C: something from everyday work or life this makes clearer (a comparison, not a new claim), and one thing they could try or ask.
3. **Write each variant from its own line,** not by rewording another. A names its decision within the first three paragraphs, and each piece of evidence in A says what it means for that decision, in the flow of the writing. Before an event, A names the decision and what to find out, without a verdict (FMT-07).
4. **Quotation marks are only for words a named person or source said.** Write example questions, labels and imagined lines without them: the claim check reads every quoted string as a real quote.

Why, with the test results and their limits: YED-688.

## 2. Claim ledger (Claude, before the edit pass)

Before the edit pass, list every firm- or person-level claim, every quote, every number and every hedge phrase in the three variants, each with its source (a brief section, a URL or a transcript timestamp). This list is the ledger, and the code check in §4 runs against it.

## 3. Edit pass (Gemini and Codex, in parallel, one call each)

- Each seat gets all three variants, the ledger, the source excerpts and the editor pack. The pack is compiled from `style/registry.yaml` by `style_compile.py` and sliced to the post's format and channel (`review.py edit --format <f> --channel <c>`): the precedence, the editor contract, the tier 1, 2, 4 and 5 rules that apply, and the LLM tells, about 4.5k tokens. Every edit and flag cites a rule ID from it; the code rejects an unknown, retired, rank_only or out-of-scope citation as a diagnostic. A fresh session per post; no long-lived threads (council of 2 Dec).
- The two seats edit with different emphases:
  - **Gemini:** hooks, reader interest, whether each variant fits its reader's technical level, anti-pattern hits.
  - **Codex:** structure, cuts, buried leads, and whether an edit changes what a claim says or how certain it sounds.
- Each edit comes back as JSON: `{variant, span, replacement, category, reason}`.
  - `span` is an exact substring of the draft.
  - `category` is one of `hook`, `cut`, `clarity`, `voice`, `structure`, `fact_or_hedge`.
  - A `voice` edit names the style-guide or anti-pattern rule it enforces.
- Seats can make up to about 5 edits per variant. "No change" is a valid return.
- Seats may also return:
  - one `alt_first_line` per variant (no new facts);
  - `fact_requests`, for facts they want added, citing the brief. Claude source-checks each before it goes in;
  - `flags`, for any problem with a fact, attribution or hedge.
- Seats may cut, reorder and reword. They may not add a name, number, quote or claim that isn't in the ledger.

## 4. Integrate (Claude) and code check

Claude applies, adjusts or rejects every edit, and records a reason for each rejection. Then `content_ledger.py check` runs on the finals:
- every hedge in the ledger is still attached to its claim;
- no proper noun, number or quoted string appears that wasn't in the draft or the ledger;
- every variant is within the channel's cap: 3,000 characters on LinkedIn, counting the shared events block; on X (`--channel x --x-mode standalone|thread`), 280 per post plus the X checks (thread hook under 200, one link in the last post, one hashtag per post);
- a hedge sits in the same clause as its claim; a hedge whose clause holds only part of the claim is a blocking note that `ready` turns into a flag;
- a quoted excerpt never drops a negation ("available" is not an excerpt of "not available" or "unavailable").

An edit that fails the check is rejected and logged. Prompt instructions alone don't count as a safeguard; the code check is the hard stop. Fact failures are resolved before ranking.

**Blocking flags gate the write (Alex, 2 Dec).** The code check can't see a missing attribution (for example, a figure with no stated source). So any `blocking_flag` from the edit pass or from a ranking ballot must be resolved before the draft is written to Notion: verify it, soften it or cut it, the same rule as the `output-evaluator` source check. The resolution is recorded in the audit toggle, and in the run's `flags.json` via `review.py flags RUN --resolve ID --as verified|softened|cut`. `review.py ready RUN --finals F` must exit 0 before the Notion write. It binds three things to the same publishable text: (a) a passing `content_ledger` check, run by `rank` before any seat is called and again by `ready` (its sha and result are stored in `flags.json`); (b) the matching edit run (`rank --edit`; ready exits 4 without it, or when the check used drafts other than the edit run's); (c) the ballots, which must have judged exactly these finals. A softened or cut correction changes the text, so the ballots are stale: re-run `rank` on the corrected finals with `--carry <rank run>`, which keeps a prior disposition only for a flag whose span still exists. Every flag needs a disposition, and the ranking must be complete.

## 5. Rank (all three models, fresh sessions)

- Each judge sees only the three finals:
  - labels shuffled independently for each judge;
  - no edit history, no angle names, no other ballots.
- Claude's ballot comes from a fresh `claude -p` context. The session that drove the edits doesn't judge.
- Each judge returns:
  - a rank from 1 to 3;
  - a one-line reason for its first pick;
  - a separate `blocking_flag` for a fact or hedge problem. A flag isn't a rank.
- The ballots are combined with **Borda scoring** (2 / 1 / 0):
  - if two variants tie, the one that was ranked above the other on more ballots wins;
  - a three-way tie is shown as **"no consensus"**, in fixed order A, B, C.
  - **Claude never breaks a tie.**
- If a seat fails (timeout or `quota`), the result is marked as a two-judge result. It is never labelled as three.

## 6. What Alex sees (Notion Content Drafts, `needs_review`)

1. **Blocking flags**, at the top, only if there are any.
2. **The #1 post:** copy-ready text, with its angle, character count, vote line (e.g. `3/3 first` or `2–1, Codex preferred Question: <reason>`) and a one-line reason it won.
3. **Its creative directions:** two or three, built from #1, in at least two forms. Alex picks and steers before anything is made (`visual-briefs.md` → *Default output*). The line `⟦carousel-link⟧` follows them.
4. **#2 and #3**, each in its own toggle, in rank order.
5. **A disagreement note**, only when the split could change his choice (e.g. two first-place votes and one last-place vote).
6. **The audit trail**, in a collapsed toggle: applied and rejected edits, the ledger and the sources.

Ballots and Borda arithmetic stay out of the page.

## 7. Other formats

| Format | Loop |
|---|---|
| Pre-event day posts, The Upcoming Week, post-event posts, speaker deep-dives and other secondary 3-variant posts | the full loop: draft → edit → integrate and check → rank (two calls per Gemini and Codex seat, one fresh Claude ballot; `review.py edit`, then `rank --edit`) |
| Connection notes (2 variants, 200 characters) | code checks, plus one batched seat call per day: "which of these read as templated?" |
| Creative directions, and the brief for the one Alex picks | built after ranking, from #1, and inherit the ledger. No separate pass |
| Prepared questions | Claude only |

## 8. Logging

Each run records Alex's chosen variant next to the three ballots (`.claude/.state/alt/<run>/choice.json`, filled in when he picks). This is information for YED-521 only. Nothing down-weights or drops a judge (standing rule: no removal path for any seat).

## 9. Carried over from #445 (closed in favour of this branch)

| #445 piece | Status here |
|---|---|
| `research-triage` review in the background (`/event-deep-research` step 5) | carried over |
| `research-brief` Scan head review | carried over |
| `deep-read` review, re-render path | carried over |
| `review.py pr`, `--prior`, PR template line | carried over; the branch diff goes in through auto-context or `--attach-working` (Gemini, 2 Dec: never review stale `origin/main` files) |
| `review.py bundle` (blind shuffled labels) | carried over and reused for §5 |
| `seat_prep.py` (adds only `visibility: public`) | carried over |
| Gemini web search kept and visible (`157fbb0`) | carried over |
| Claude drives the prompts, `review.py usage`, `quota` state (`c1d03a6`) | carried over |
| `review-routing.json` entry | carried over |
| `review.py draft` + variants E/F | **dropped** (replaced by §1–5) |
| on-disk repo snapshot (`f423837`, `repo_snapshot`) | **dropped** (broker, YED-534) |
| gate narrowing (`abad244`) | **landed separately** in #451 |
| off-the-record check per run (`1f65ecb`) | **dropped** (invariant 4, PR #450; code clean-up YED-543) |

CLAUDE.md §6 changes in PR #454 (stacked after YED-546): "Pre-event day posts ship 4 variants, A–D" becomes "Every post ships 3 variants, one per reader: A for hiring managers and potential buyers, B for sales and technical leaders in AI, C for the general reader", drafted by Claude, edited by Gemini and Codex, ranked by all three (this spec).

## 10. Alex's 2 Dec rulings

All of these now live as rules in `style/registry.yaml` (YED-546), so the editor pack carries them; the list stays here as the record of what was decided:
- Readers: hiring managers first, then potential future buyers, then sales and technical leaders in AI. They differ mainly in technical awareness. Every post still has to work for a general reader.
- Variants: A for hiring managers and buyers, B for sales and technical leaders, C for the general reader (§1).
- One first comment: the Hub link plus a callback to a prior post. No second "Sources" comment. Scheduled posts ship with no comment. **Amended 4 Dec (D6):** the comment carries 3 to 5 verified Learn-More resources, each with a few words on why to click, plus the Hub link once the page exists and a callback when one fits (PLAT-03).
- **4 Dec (D7):** speaker deep-dives and other secondary posts run the full loop with a separate rank of the finals, not the one-call provisional rank.
- Livestream talks: no room framing and no connection notes. The receipt is a detail only a close viewer would catch (a slide, an exact quote with its timestamp, a chat question).
- Confidential or unannounced slides, and hallway conversations: never reproduced exactly (no slide image, no verbatim hallway quote, no name). The information can inform analysis or be cited in paraphrase.
- Never state which events Alex will attend, except in the pre-event post for an event he is going to.
- Baselines are required for metrics (claims, lifts, percentages), not for dates, round sizes or series numbers.
- One thesis, plus enough support to deliver the research. No fixed counts of data points or insights.
- Self-disclosure: his point of view in analysis, the job search, NYC and failures are in. Family is out.
- Recorded audio or video of speakers or attendees is never published. Text quotes are on the record.
- Keep speaker hedges. Never invent a joke, a reaction or a personality line; flag `[PERSONALITY LINE NEEDED]` instead.
- Multi-talk posts cover the talks Alex picked. Never write "I left before X" or "X not covered".
- Pronouns: names and they/them for everyone; a gendered pronoun or Mr./Ms. only inside a quotation (FID-06).
- Carousels: 3–5 slides that add information; on day posts the last slide is the day's other events. Photo-real means real photos only.
- Ban the filler construction ("I'm curious to hear your thoughts"), not the word "curious".
