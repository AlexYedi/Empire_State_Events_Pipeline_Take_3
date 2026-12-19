---
description: "Job-search lens. Generate a 4-axis interview-prep dossier (company × role × stage × interviewer): fan out the 4 research specialists from this thread, synthesize here against me-model §1.5 with the interview-prep-dossier skill, write the dossier to Notion for comment review."
argument-hint: "[paste JD + company + interviewer + stage, or say 'prep me for [company]']"
---

# /interview-prep — Job-Search lens

Orchestration shape only. Methodology, north star (the best *person*, not the most qualified), the 11-section dossier structure and the quality bar: **`.claude/skills/interview-prep-dossier/SKILL.md`**. Read it first.

The pursuit around the interview (pipeline stages, MEDDPICC per process, warm paths, outreach plays, the story bank, take-homes, timing and negotiation) is in **`.claude/references/live-pursuit-playbook.md`** (moved from the gtm-os Hub's D10, YED-585).

## Step 1 — Intake (this thread)
Confirm all four axes; ask for any that are missing:
1. **Company** (+ domain)
2. **Role**: the JD verbatim, kept as a `VERBATIM SOURCE` block and passed unchanged into every dispatch
3. **Stage**: `recruiter_screen` · `hiring_manager` · `technical` · `panel` · `cross_functional` · `executive` · `final`
4. **Interviewer(s)**: name + title (+ LinkedIn)

Also capture Alex's stated focus or worry. Then read `.claude/references/me-model.md` (gitignored), **§1.5 Target-Role ICP** and the experience sections. The ICP drives the Fit Thesis and the gaps (YED-152). Never quote me-model into git, logs, or any file outside Notion.

## Step 1.5 — What the store already knows (this thread; YED-628)
Before any web research, pull the accumulated record so the specialists research the gaps instead of rediscovering it.

1. Write `seed.json` to the session scratchpad:
   - `entities`: the company (`type: company`), plus each interviewer (`type: person`)
   - `text`: the JD's role summary, verbatim
   - `focus`: Alex's stated focus or worry
   - `window_days`: 365
2. Run: `.venv/bin/python .claude/scripts/retrieve.py --lens company --seed <scratchpad>/seed.json --budget-tokens 6000 --out <scratchpad>/pack.md`
3. Read the pack's AUDIT line and report it in one line.
   - Unresolved seeds are reported, never guessed.
   - Exit 5 (claims exist but none were kept) is a failure to report, not to skip.
   - No claims for a company that is new to the store is a normal result: say so and go on.
4. List `.claude/.state/post-event/*/stories.md` (the private story candidates written by `route_brief.py`). Keep in the parent any story that bears on this company, its segment or the interviewers. Stories never go into a dispatch, and are never promoted into me-model automatically: Alex confirms each one he wants to use.
5. From the pack, write a **Known / Open** list for Step 2:
   - **Known**: dated first-hand room claims, hiring pulse, exec moves, prior occasions, people at the company Alex has already been in a room with.
   - **Open**: what the pack leaves uncertain or contradicts.
   
   This list is private to the parent and the dispatches. Lines tagged `[private: email_signal]` stay out of anything public (ADR-16).

## Step 2 — Research fan-out (parallel `Agent` calls, one message)
Each dispatch leads with the verbatim JD, then the job-lens framing from the skill's mapping table, then the Step 1.5 **Known / Open** list labelled "already in the store: verify what you use, spend your search on the Open items":
1. **company-researcher**: the company, Gmail-first.
2. **topic-landscape-analyst**: the segment and the role's domain topics.
3. **competitive-signal-scanner**: the company and named competitors, last 60 days.
4. **person-researcher**: each interviewer, Gmail-first. Skip this one only if no interviewer is named.

Wait for all four. If one returns thin, re-invoke only that one with deeper scope.

## Step 3 — Synthesis (this thread)
Assemble the 11-section dossier in the skill's structure from the four returns, the Step 1.5 pack, the intake and me-model §1.5. First-hand room evidence (what this company's people said in rooms Alex attended, with dates) is the dossier's edge over public research: put it in the sections it bears on, attributed and dated. Offer any matching story candidates in the Quick Take for Alex to confirm. Do not dispatch a synthesizer; the skill is the contract. Apply the honesty rules: unsourced thesis claims go to Verification Flags, and never write a fabricated hook.

## Step 4 — Notion write (this thread; MCP writes are parent-only)
1. Search before create: `notion-search` for the company or role in Content Drafts (and in Roles, if `/scan-roles` tracked it).
2. Write the dossier to Content Drafts as plain paragraphs (never code blocks), per `notion-write-gotchas.md`, and link the Roles row in the page body if one exists.
3. Status: `needs_review`. Alex reviews by inline comment.

## Step 5 — Report
Give the Quick Take in the conversation, the Notion URL and any Verification Flags. After the interview, the recording goes through `/ingest-recording`.

## Failure modes
- **Graph unreachable in Step 1.5** (no `.env` or `.venv` in a fresh worktree, network down): say so in one line and run Steps 2–5 as before. The dossier then states that it has no store context.
- **No interviewer named**: skip person-researcher. Section 5 covers what this stage's interviewer type usually probes.
- **me-model.md absent** (fresh worktree without the symlink): stop and ask. A dossier without the ICP is a company brief.
- **Notion write fails**: show the dossier in the conversation so it is not lost, then retry the write.
