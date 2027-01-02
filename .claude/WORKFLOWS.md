# Empire State Events Pipeline — Workflows Reference

This document is the rerun manual for the pipeline workflows. Read top to bottom to understand the system; jump by section when re-running a specific workflow.

**Status legend:**
- ✅ **Wired** — fully built, tested, ready to run
- 🟠 **Built, validation blocked** — files exist, but runtime invocation has a known gap (see "Known gap" below)
- 🟡 **Scaffolded** — command file exists with documented triggers/inputs/flow, agent wiring not yet executed end-to-end
- ⚪ **Future** — referenced but not yet started

| Workflow | Status | Command | Purpose |
|---|---|---|---|
| **A.0 — Calendar Auto-Ingest** | ✅ Wired (validated 2026-05-20) | `/check-new-events` | Thin wrapper on top of A — detects PIPELINE-block events in "Going to Events" GCal, dedups, then loops A + pre-event-content with continue-or-quit between events |
| A — Event Deep Research | ✅ Wired (synthesizer pivot landed 2026-05-07 — fan-out runs in parent thread) | `/event-deep-research` | Pre-event: parse invite → 4-specialist parallel fan-out → synthesizer → Notion + HubSpot |
| B — Post-Event | ✅ Wired | `/post-event-content` | Post-event: transcript → conditioning → `post_event_brief` → drafts + outreach |

**Retired 2026-09-27:** the `/post-event-synthesis`, `/weekly-recap` and `/voice-pass` scaffolds (drafted 2026-05-04, never wired) were deleted. Their jobs already run elsewhere: post-event = `/post-event-content`; the Sunday "Upcoming Week" roundup = the `pre-event-content` skill; voice polish = the rules inside every content skill + Alex's Notion comment loop. YED-198 closed. Rebuild any of them only against a named publishing friction.

### Commands added since (2026-05 → 2026-07) — not part of the original workflow spine

The workflows above are the pipeline core. These commands were built afterward and were not
reflected in this table until the 2026-07-11 refresh (the doc had drifted ~2 months behind reality).

| Command | Status | Purpose |
|---|---|---|
| `/post-event-content` | ✅ Wired | Day-to-day post-event: Supercut transcript (or audio file / paste) → conditioning → `post_event_brief` → content-correspondent drafts (skill in-thread, or the `alex:content-correspondent` agent). |
| `/ingest-recording` | ✅ Wired | Any event audio (phone `.m4a`, or a Supercut audio asset) → ElevenLabs scribe_v2 roster-seeded, diarized transcript (feeds `/post-event-content`). |
| `/interview-prep` | ✅ Wired | **Job-Search lens.** 4-axis dossier: 4 research specialists in parallel → synthesis in the parent against `me-model.md` §1.5 (skill `interview-prep-dossier`) → Notion. Judge gate, Postgres persist and `dossier-synthesizer` retired 2026-09-28. |
| `/scan-roles` | ✅ Wired | Job-search signal scanner (skill `role-radar`), Notion-only, HITL, legitimate-sources only. |
| `/audit` · `/plan` · `/backlog-review` | ✅ Wired | Evidence → draft → all three models answer the draft (`council.py start --draft`) → merge → Alex (YED-681; shared ending in `.claude/references/council-ending.md`). Also run when Alex asks in plain words. `/plan` replaces Claude Code's built-in one in this repo. |
| `/judge-build` | ✅ Wired (on demand) | One Sonnet reviewer scores a build artifact vs `build-quality@6` (frozen) and raises flags; never rewrites, never blocks. Run only on the artifact-class triggers in its SKILL.md; Alex is asked only on a flag. Spec: `.claude/references/judge.md`. |
| `tag-outcome` (skill) | ✅ Wired | Manual outcome-tagging ritual — closes the acted-on-value loop (Goal vs realized Outcome). Still invocable as `/tag-outcome`; the wrapper command file was pruned 2026-09-28. |

**Pruned 2026-09-28 (0–1 uses in 30 days):** `/evergreen-deep-dive` (folded into `/post-event-content` Step 5.6 as optional speaker deep-dives), `/scan-trends`, `/scan-voices` (+ skills `trend-radar`, `voice-radar`), `/systems-analyze` (call the `alex:systems-analyst` plugin agent directly), `/toolbox`, retired `/dod-close` + retired `/rigor-review` (the DoD gate and weekly review were replaced by `.github/pull_request_template.md`), `/morning-refresh`, `/recompute-relevance` (the script `.claude/scripts/recompute_relevance.py` stays), and the imported suite `/run-market-landscape-study` · `/analyze-competitive-landscape` · `/create-messaging-brief` · `/generate-channel-copy` · `/test-and-report`. Recover any with `git checkout archive/pre-reset-2026-09-28 -- <path>`.

**Archived 2026-09-28 to `docs/archive/`** (no runs in 30 days): `/ingest-doc` + `/ask-library` + skill `doc-knowledge-base` (the Supabase doc-KB tables, R2 `esep-library` stay; `dockb_common.py` moved to `.claude/scripts/`, deps in `requirements-dockb.txt`, since `substrate.py`/`retrieve.py` import it) · `/scan-inbox` + skill `inbox-miner` + `inbox_signal_write.py` + `signal-taxonomy.md`, retired by [ADR-11](../docs/adr/ADR-11-retire-inbox-signal-lane.md) (`inbox_boundary.py` stays as `spine_client`'s denylist parser).

> **Market-Intelligence Engine** is its own arc (spine + `/ops/market-intel` dashboard in the
> `empire-state-hub` repo). Source of truth: the Notion roadmap (https://app.notion.com/p/3e9d3699c2db8163919afb3040099d3c) +
> `.claude/references/market-intel-spine.md`. **Rigor/measurement layer** source of truth:
> `.claude/references/{roadmap,build-session-contract,judge}.md` + `.github/pull_request_template.md`.

---

## ✅ Resolved 2026-05-07 — orchestrator → synthesizer pivot

At the time subagents could not spawn subagents (lifted in Claude Code v2.1.219; parent fan-out is now policy, CLAUDE.md invariant 6), so the original `event-research-orchestrator` could never fan out. It was replaced by `event-research-synthesizer` (text-in, brief-out); `/event-deep-research` fans out the four specialists from the parent thread. The same day showed the agent registry was session-frozen (agents now hot-reload; CLAUDE.md invariant 7) and that every agent needs a minimal `tools:` line. Record: the Claude Code harness rows of `.claude/references/platform-constraints.md` (the full May 2026 diagnostic is in git history, tag `archive/pre-reset-2026-09-28`).

---

## How the workflows fit together

```
   Calendar invite
        ▼
   Workflow A — /event-deep-research   (parse → triage → 4-agent fan-out → brief → Notion + graph)
        ▼
   pre-event-content skill             (posts · connection notes · questions; Sunday "Upcoming Week" roundup)
        ▼
   Alex reviews drafts in Notion       (inline comments = the voice pass)
        ▼
   [ATTEND EVENT]
        ▼
   Workflow B — /post-event-content    (transcript → post_event_brief → drafts + outreach)
```

---

## Workflow A — `/event-deep-research` ✅ WIRED

The full pre-event research pipeline. Replaces the monolithic `event-research` skill flow with multi-agent fan-out.

### Triggers
- Alex pastes a calendar invite description in chat
- Alex says: "research this event", "deep research on [event]", "run the event pipeline", "do event-research on [event]"
- Alex types `/event-deep-research` followed by invite text

### Required inputs
1. **Event invite text** — pasted invite description, OR natural-language description with cues like "Speaker: Jane Smith, CTO at Acme; Topics: agentic systems, enterprise AI"
2. **(Optional) Stated focus** — e.g., "I'm hunting hiring managers" or "I want to test my POV on agentic systems" — feeds Success Signals tailoring

### Flow

| Step | Where it runs | What happens | Output |
|---|---|---|---|
| 1 | Main conversation | Parse invite into entities (Event/People/Companies/Topics); confirm with Alex | Confirmed entity list |
| 1.5 | Main conversation | Dedup search Notion (5 DBs) + canonicalize names + classify NEW/REFRESH/SKIP per entity, present plan, get approval | Triage plan |
| 2 | Main conversation (parallel fan-out) | Dispatch 4 specialists in parallel from the parent thread (CLAUDE.md invariant 6): `company-researcher`, `person-researcher`, `topic-landscape-analyst`, `competitive-signal-scanner` | 4 specialist returns |
| 2.5 | `event-research-synthesizer` agent (sonnet) | Reconciles cross-references; surfaces verification flags; writes Quick Take, Success Signals, Documentarian Angle; formats brief in Step 3 schema | Assembled brief |
| 3 | Main conversation | Present brief, iterate with Alex | Approved brief |
| 4 | Main conversation decides and builds payloads; the `notion-writer` agent executes them (`notion_payload.py` VALID → `notion-writer` → `notion_readback.py` PASS); CLAUDE.md invariant 5 | Dependency-ordered writes, in four waves: (Companies + Topics) → People → Event → Content Draft per Step 4 of event-research SKILL.md and `notion-schema.md` §Write order | Notion confirmation block + page URLs |
| 5 | Main conversation | HubSpot recurrence check + Companies + Contacts (with associations) + Notes (event name body) | HubSpot confirmation block |
| 6 | Main conversation | Final summary | Summary report |

### Agents involved
- `event-research-synthesizer` (sonnet) — assembles brief from 4 specialist returns; text-in, brief-out; no dispatch capability by design
- `company-researcher` (sonnet) — per-company depth; `tools: WebSearch, WebFetch, Read`
- `person-researcher` (sonnet) — per-person depth + talking points + prioritization signals; `tools: WebSearch, WebFetch, Read`
- `topic-landscape-analyst` (sonnet) — 5-dimension topic research; `tools: WebSearch, WebFetch, Read`
- `competitive-signal-scanner` (sonnet) — cross-company recency, last 60 days; `tools: WebSearch, WebFetch, Read`

All under `.claude/agents/research/`.

### Brief → graph claims (YED-384; manual, parent session, after the brief is approved)
Two extractors run over the same brief and coexist in the graph until the v1-vs-v2 usefulness test (ADR-15) picks one. Neither writes on its own: the `substrate.py` verb re-checks the file against the brief and is the only writer. Always `--dry-run` first.
- **v1 prose:** `prose_extract.py batch --briefs-dir D --out-dir O` → `substrate.py stage-prose --checked O/<brief>.llm.checked.json --manifest D/<brief>/manifest.json`.
- **v2 claimify (ADR-15):** `claim_extract_v2.py batch --briefs-dir D --out-dir O` (Sonnet extracts with multi-span evidence; the Claude judge, `claude-fable-5-2`, labels each claim) → `substrate.py stage-v2 --checked O/<brief>.v2.judged.json --manifest D/<brief>/manifest.json [--dry-run] [--preview-out F]`. A claim the judge marks unsupported is not staged; a verdict that no longer matches the claim's text and spans is ignored. An abstain, an ungrounded claim, or any claim from a judge without a passing ADR-15 audit (parts a and b, last 35 days) is staged with `review_flag = needs_review`, which `approve-claims` never approves (and `--include-prose` covers v1 prose only). Each row also gets `evidence`, the judge record, the freshness v0 lookup and the brief document's `visibility`. Exit codes match stage-prose (2 refused, 3 nothing survives, 7 a different v2 run is already staged; pass `--replace`).

### Notion writes (5 DBs, in order)
1. Companies (`d5910dc3-...`) — parallel-safe with Topics
2. Topics (`d61ce9df-...`) — parallel-safe with Companies
3. People (`4a1af67f-...`) — needs Company URLs from #1
4. Events (`9dcbc999-...`) — needs People + Companies + Topics URLs
5. Content Drafts (`6c24c9f5-...`) — needs Event URL; creates the `research_brief` Content Type

### HubSpot writes
1. Companies (recurrence check first; create or refresh — never touch `industry`)
2. Contacts (with company associations; never overwrite email/phone/firstname/lastname)
3. Notes (event name as body, attached per contact — primary event-tracking mechanism)

### Where the methodology lives
- **Multi-step orchestration shape:** [.claude/commands/event-deep-research.md](commands/event-deep-research.md)
- **Per-step research/write methodology:** [.claude/skills/event-research/SKILL.md](skills/event-research/SKILL.md) — read this for actual property schemas, write semantics, gotchas
- **Methodology references:** plugin skills `alex:research-brief-blueprint`, `alex:market-scenario-modeler` (the lines topic-landscape-analyst uses are inlined in its agent file), `alex:insights-repository-kit`, `alex:market-signal-tracker`, `alex:battlecard-library`. The project copies were removed 2026-09-28.

### Common follow-ons
After A completes, the natural next moves:
- **Pre-event content** → invoke `pre-event-content` skill (it pulls the brief from Notion)
- **Step 7 retro** (after attending) → see Workflow B

### Failure modes
- Subagent returns thin output → re-invoke just that one with deeper scope
- Orchestrator times out → split: 2 specialists at a time, then merge
- Triage plan disagreement post-hoc → re-invoke specific subagent with corrected path
- Notion schema validation error → trust the API error text; verify with `notion-fetch` on the data_source URL

---

## Workflow B — Post-Event

- **B — `/post-event-content`** ✅ WIRED (Supercut-anchored since 2026-09-28, manual upload before that; `post_event_brief` first-class artifact added 2026-05-28). The day-to-day post-event flow. Supercut transcript (Step 2A; audio file or paste as fallbacks; `.claude/references/supercut.md`) → `transcript-conditioning` (Step 3.5) → **`post_event_brief` synthesis (Step 3.7 — the data store / short-term memory)** → `content-correspondent` drafts Tier 1 comment + Tier 2 primary post (pre→post bridge) + Tier 2 alternate + bucket-sorted outreach DMs → creative directions → drafts written to Notion; the creative is made later, once Alex directs it (`visual-briefs.md` → *Finishing a waiting draft*); writes run from the parent thread (subagents lack claude.ai connectors). The brief is the post-event mirror of the pre-event `research_brief`; every downstream draft references it in its body. Granola auto-fetch path retained but DISABLED (app nonoperational on Alex's device).

### Retired scaffolds
`/post-event-synthesis` (Workflow B's chained version), `/weekly-recap` (Workflow C) and `/voice-pass` (Workflow D) were deleted 2026-09-27 — see the note under the status table. The individual pieces they would have chained (`transcript-analysis`, `objection-mining`, `pattern-synthesis`) remain callable on their own; `commercial-insight-generator` and `voice-editor` were pruned from this repo 2026-09-28 (source copies live in `alex-agents-skills`).

---

## How to rerun any workflow

Each workflow has the same anatomy in its command file:
1. Trigger (when to run)
2. Required inputs (what to provide)
3. Step-by-step flow (where each step runs)
4. Agents involved
5. Where the methodology lives
6. Failure modes

If a workflow goes sideways:
1. Check the command file in `.claude/commands/<workflow>.md`
2. Check the agent contract in `.claude/agents/<category>/<agent>.md`
3. Check the underlying skill in `.claude/skills/<skill>/SKILL.md`
4. Check `.claude/references/notion-schema.md` for schema and CLAUDE.md §3 for DB IDs

The command file is the orchestration shape. The skill is the methodology. The agent is the role contract. They compose; if one drifts from the others, fix the drift.

---

## Quick reference — all imported assets

### Skills imported from alex-agents-skills (Tier 1)

**Transcript intelligence** (`.claude/skills/transcript-intelligence/`):
- `transcript-analysis/` — extract from sales/event transcripts
- `objection-mining/` — friction signal extraction

**Removed 2026-09-28** (verbatim copies of `alex:*` plugin skills): `company-deep-research/`, `content-quality/`, `icp-research/`, `cold-email/`, `research-methodology/`, `copywriting/`, `brand-storytelling/` (`pre-event-content` now loads `alex:brand-storytelling`, `alex:message-architecture`, `alex:cold-email-personalization`). Archived to `docs/archive/skills/`: `marketing-autoresearch/` (pre-event optimization pass retired), `project-ideation/`. Use the plugin versions (`alex:battlecard-library`, `alex:market-signal-tracker`, `alex:exec-briefing`, `alex:voice-guidelines`, `alex:persona-development`, `alex:account-qualification`, `alex:copy-frameworks`, `alex:personalization-engine`, `alex:sequence-architecture`).

### Agents imported

**Research** (`.claude/agents/research/`):
- *Custom (built for Workflow A):* `event-research-synthesizer`, `company-researcher`, `person-researcher`, `topic-landscape-analyst`, `competitive-signal-scanner`, `knowledge-conditioning`
- *Job-search lens:* none. `/interview-prep` reuses the four specialists above and synthesizes in the parent (`dossier-synthesizer` archived 2026-09-28 to `docs/archive/agents/`).

**Content** (`.claude/agents/content/`):
- `field-guide-renderer`

**Ops** (`.claude/agents/ops/`):
- `notion-writer`: the one agent that writes to Notion (CLAUDE.md invariant 5)

**Pruned 2026-09-28** (0 dispatches in 30 days; byte-identical source copies live in `alex-agents-skills`): `insights-research-director`, `qualitative-field-lead`, `quant-insights-architect`, `market-insights-director`, `win-loss-analyst`, `battlecard-program-manager`, `voice-editor`, `copy-strategist`, `conversion-copywriter`, `cold-email-specialist`, `commercial-insight-generator`, `reframe-architect`, `mobilizer-mapper`, and the project copy of `systems-analyst` (use `alex:systems-analyst`).

### Commands imported (in addition to the workflow commands)

None remain; the five imported commands were pruned 2026-09-28 (see the status table note).

### References

`.claude/references/`: see the "Where things live" table in CLAUDE.md §3. Removed 2026-09-28 at 0–1 callers: `research-analyst-prompt`, `pipeline-operations-guide` (duplicated this file), `stack-readme`, `systems-thinking-workflow`, `postgres-glossary`, `sdk-runtime-constraints` (folded into `platform-constraints.md`); `portfolio-tracker` moved with `project-ideation` to `docs/archive/skills/`.

---

## What's NOT here (intentionally — Tier 2 deferred) — RECORD: bring in when a use case warrants; no issue (2026-09-18)

Per Alex's decision (2026-05-04): Tier 2 imports skipped this round. Includes:
- `positioning-messaging`, `launch-marketing`, `media-relations` (GTM Marketing)
- `value-story-framework`, `exec-briefing` (Enterprise Sales)
- `partnership-bd`
- `business-intelligence/*`, `statistical-analyst/`

Bring in later when use cases warrant.

## What's NOT here (intentionally — automation deferred)

The 2026-05-04 hooks/scheduled-task ideas (intake-count nudges, auto voice pass, "just got back from" prompt, Sunday auto-recap) were dropped with YED-198 on 2026-09-27. Reintroduce one only when a named friction motivates it.

---

*Partial refresh 2026-07-11 — added the "Commands added since" table (the doc had drifted ~2 months behind; the MI Engine, signal scanners, judge/rigor layer, and market-research suite were all missing). The four-workflow body below is unchanged and still accurate.*

*Status note (2026-09-18): the 2026-05-07 orchestrator→synthesizer pivot and its "VALIDATION PENDING" caveat are SUPERSEDED — Workflow A has run end-to-end in fresh sessions dozens of times since (e.g. the 2026-08-25 and 2026-09-12 batches). The four-workflow body above is the rerun manual; per-command specs in `.claude/commands/` are authoritative where they differ. Registry-freeze constraint is recorded in `platform-constraints.md`.*
