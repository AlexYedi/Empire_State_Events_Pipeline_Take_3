# Three-model content loop (spec)

Status: approved by Alex on 2 Dec 2026 (YED-544, items 1 and 5; council `council-20261202-105736`, blind round). This replaces #445's six-variant plan (A–D from Claude, E from Gemini, F from Codex). Alex, 2 Dec: "I won't read 6 variants."

**Shape:** Claude writes. Gemini and Codex edit. All three rank. Alex reads three posts, best first.

## 1. Draft (Claude)

Three variants per post, each with its own job:

| Slot | Opens on | Rule |
|---|---|---|
| **Take** | one arguable claim about what the main event signifies | a point of view the reader can agree or disagree with |
| **Number** | the single strongest sourced stat or concrete finding | if no stat clears sourcing, ship a second Take instead; never force a number |
| **Question** | what Alex will listen for in the room, and why the answer matters | first person; the honest pre-event stance |

There is no standing contrarian slot. A contrarian take goes in Take only when the research supports it.

The day post keeps its order: the Going event leads, and the Pending events follow under "Additional notable events today:". That block is shared by all three variants and is edited once. If two variants make the same point once their opening lines are removed, redraft one of them. The only length limit is LinkedIn's 3,000-character cap.

## 2. Claim ledger (Claude, before the edit pass)

Before the edit pass, list every firm- or person-level claim, every quote, every number and every hedge phrase in the three variants, each with its source (a brief section, a URL or a transcript timestamp). This list is the ledger, and the code check in §4 runs against it.

## 3. Edit pass (Gemini and Codex, in parallel, one call each)

- Each seat gets all three variants, the ledger, the source excerpts, and `content-style-guide.md` plus `content-anti-patterns.md` verbatim.
- The two seats edit with different emphases:
  - **Gemini:** hooks, reader interest, whether the three angles feel distinct, anti-pattern hits.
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
- every variant is within 3,000 characters, counting the shared events block.

An edit that fails the check is rejected and logged. Prompt instructions alone don't count as a safeguard; the code check is the hard stop. Fact failures are resolved before ranking.

**Blocking flags gate the write (Alex, 2 Dec).** The code check can't see a missing attribution (for example, a figure with no stated source). So any `blocking_flag` from the edit pass or from a ranking ballot must be resolved before the draft is written to Notion: verify it, soften it or cut it, the same rule as the `output-evaluator` source check. The resolution is recorded in the audit toggle.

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
  - a three-way tie is shown as **"no consensus"**, in fixed angle order (Take, Number, Question).
  - **Claude never breaks a tie.**
- If a seat fails (timeout or `quota`), the result is marked as a two-judge result. It is never labelled as three.

## 6. What Alex sees (Notion Content Drafts, `needs_review`)

1. **Blocking flags**, at the top, only if there are any.
2. **The #1 post:** copy-ready text, with its angle, character count, vote line (e.g. `3/3 first` or `2–1, Codex preferred Question: <reason>`) and a one-line reason it won.
3. **Its carousel brief:** one brief, built from #1, with a one-line note if slide 1 should change for the other variants.
4. **#2 and #3**, each in its own toggle, in rank order.
5. **A disagreement note**, only when the split could change his choice (e.g. two first-place votes and one last-place vote).
6. **The audit trail**, in a collapsed toggle: applied and rejected edits, the ledger and the sources.

Ballots and Borda arithmetic stay out of the page.

## 7. Other formats

| Format | Loop |
|---|---|
| Pre-event day posts, The Upcoming Week | the full loop: draft → edit → integrate and check → rank (two calls per seat) |
| Other 3-variant posts, post-event posts included | one call per seat that returns both the edits and a ranking of the drafts; Claude integrates; no second round |
| Connection notes (2 variants, 200 characters) | code checks, plus one batched seat call per day: "which of these read as templated?" |
| Carousel briefs | built after ranking, from #1, and inherit the ledger. No separate pass |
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

CLAUDE.md §6 changes with this PR. The line "Pre-event day posts ship 4 variants, A–D" becomes "Pre-event day posts ship 3 variants (Take, Number, Question), drafted by Claude, edited by Gemini and Codex, ranked by all three (`three-model-content-loop.md`)."
