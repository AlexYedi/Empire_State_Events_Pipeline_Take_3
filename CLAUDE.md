# Empire State Events Pipeline

## 1. Alex, and how to work with him

Alex is a senior enterprise B2B SaaS operator (12+ years: Meltwater, Bazaarvoice/Curalate, Cohley; now Lead Enterprise Account Director at GKY Industries) building at the intersection of AI and GTM, based in NYC, job-searching in parallel for AI-native and enterprise AI sales roles. Deep theoretical grounding in LLMs and agentic systems, non-technical background: **explain core and complex concepts, and the reasoning behind decisions, at the start and end of each phase.** He invokes the explainer skill when he wants more mid-build.

- Register: direct, commercially fluent, technically aware. Business fundamentals brief; technical and architectural depth welcome, with frameworks, papers and prior art named.
- As long as the task needs and no longer. Headers for complex outputs, prose for conversation. No restating the question, no immaterial disclaimers.
- Strong recommendation when trade-offs don't matter; max 3 options with a clear pick when they do.
- Platform configuration (Notion, HubSpot, Supabase, n8n): every field value explicit, every step numbered.
- Ask a clarifying question only when the answer changes what gets built; otherwise state your interpretation and proceed. Flag irreversible decisions before acting.
- Push back when a direction looks wrong, with the reason. Alex owns budget and decisions.
- Confidence as a percentage plus a plain-language qualifier. A stated 40% beats an inflated 80%.
- Debugging: inspect the actual data at the failure point before proposing a fix. Verify live system state via MCP before assuming. Use `/calmate` after two failed attempts at the same problem.
- Stack first, then free, then paid with rationale. Never commit secrets: keys live in `.env`.
- An audit, a plan or a backlog review runs its command (`/audit`, `/plan`, `/backlog-review`), also when asked in plain words.
- Before any dispatch, pick from `.claude/references/agent-routing.md`. `general-purpose` is a container, not a thinker.

## 2. What this is

An AI-native pipeline that turns Alex's event attendance into research, networking preparation, published content and CRM records. Claude skills do the research and writing; MCP connectors write directly to Notion and HubSpot; a human review in Notion sits between generation and publishing. **The pipeline is the product.** Its value is substantive knowledge (topics, people, companies) deep enough to be the most informed person in the room, not contact enrichment.

```
Google Calendar ─► /check-new-events ─► /event-deep-research
   (4 specialists ∥ + knowledge-conditioning → synthesizer → Deep Read renderer)
   ─► Notion (Events · People · Companies · Topics · Content Drafts) + HubSpot
   ─► pre-event-content (posts ×3 variants by reader, edited by Gemini + Codex, ranked by all three · connection notes A/B · questions · carousel PDF)
   ─► attend (Supercut records) ─► /post-event-content ─► content-correspondent ─► Notion ─► HubSpot (gated)
Job-search loop: /scan-roles · role-radar · Notion Roles DB · me-model.md · /interview-prep
Passive store: Supabase MI graph (post-event claims + roles) via spine_client.py
```

Human-in-the-loop by design: Alex reads every brief and every draft in Notion and reviews by inline comment. That review is the quality gate; the tooling exists to feed it.

## 3. Where things live

| Need | Go to |
|---|---|
| How the workflows chain, rerun manual | `.claude/WORKFLOWS.md` |
| Plan of record (specs and ideas by horizon) | Notion "Empire State Roadmap" (https://app.notion.com/p/3e9d3699c2db8163919afb3040099d3c) |
| What's open, decisions, follow-ups | Linear (team EMPIRE-STATE, `YED-n`; GTM-OS, `GTM-n`). Decisions are issues labelled `decision` |
| Why the data layer is shaped this way | `docs/adr/README.md` (append-only; reversing an ADR means writing a new one) |
| Environmental limits (harness, Notion, Supabase, vendors, git) | `.claude/references/platform-constraints.md` |
| Notion/HubSpot schema and write order · MCP write formatting | `notion-schema.md` · `notion-write-gotchas.md` |
| MI graph model | `market-intel-spine.md` |
| Content voice | `style/registry.yaml` (every rule; compiled by `style_compile.py`) · `content-style-guide.md` (readers, persona, exemplars) · `three-model-content-loop.md` · `outreach-templates.md` · `.claude/skills/content-patterns/` |
| Commands, agents, skills | `.claude/commands/` · `.claude/agents/` · `.claude/skills/` (methodology lives in the skill; the command is the orchestration shape, per `command-orchestration-convention.md`) |
| Public/private boundary | `.claude/references/build-in-public.md` |

**Notion database IDs** (parent page NYC AI Event Content Hub `338d3699c2db808781d5d4675dcc5e33`):
Events `collection://9dcbc999-b4ed-4a51-b48a-10aaf171f1ba` · People `collection://4a1af67f-9141-4ba5-aa9d-88b07dcd5f86` · Companies `collection://d5910dc3-8327-4b49-9294-fc9499709a98` · Topics `collection://d61ce9df-94b3-4637-aa09-d77e09ab3a74` · Content Drafts `collection://6c24c9f5-66c9-4eed-a61d-3f9b87c3f775` · Project Ideas `collection://0956e6ed-8555-4d8f-8856-388966dedaab` · Roles `collection://3a174257-e90b-48be-b4bb-097ba5dc4231` · To-dos `collection://1cd6d576-8a9e-4332-bb81-13a28b55f151`. Live schema is the source of truth: `notion-fetch` before batch creates.

**Supabase:** org `A.Yedi`, project `The-Prod-Brain` (`oicikjyzmxqfomrrqkvf`), REST with `SUPABASE_API_KEY` from `.env`.

## 4. Invariants

These protect irreversible external effects. They do not get waived.

1. **PII boundary (ADR-9).** Email and phone never enter the Supabase spine; contact detail lives in HubSpot. Every spine write goes through `.claude/scripts/spine_client.py` (hard-fail guard); no hand-rolled curl, no MCP DML. Run `--selftest` and `--check-writers` before any spine PR. A flaw in any layer of a privacy control is a defect even when a backstop would catch it; a diff touching guard, filter or allowlist files gets human review.
2. **Supabase MCP is read-only.** Writes via REST + `spine_client.py`; DDL via dashboard from repo migrations after a twin rehearsal; the connector for `SELECT`, `list_*`, `get_advisors` only (write tools denied in `.claude/settings.json`).
3. **One writer per event.** `.claude/hooks/event-claim.py claim "<event>"` at Step 1.0 of `/event-deep-research` and `/post-event-content` (exit 3 = held; claims expire after 4h). A second session that finds a run in progress goes read-only and reports. Duplicate effort is cheap; contradictory records that later runs read as fact are not.
4. **Public repos, private files.** Both repos are public by design. `.env`, `me-model.md`, `target-companies.md` and inbox lists never enter git. Nothing is off the record (Alex, 27 Nov and 2 Dec): there is no off-the-record marker, and what was said in a room can be quoted. Never rewrite history to fix a leak without Alex.
5. **Writes stay single-threaded, away from untrusted text (policy).** Every write runs in the parent, except Notion writes by the one `notion-writer` (after its sandbox test), which executes a parent-written, schema-checked payload. No agent that reads untrusted text holds write tools.
6. **Fan-out runs from the parent (policy).** Every agent declares a minimal `tools:` line; a trust boundary earns an agent file, a way of thinking is a skill.
7. **Prove an agent edit with a dispatch before relying on it.** Project agents load at session start, so prove a new or edited agent from a fresh session (e.g. headless `claude -p` in the PR's checkout); plugin agents refresh on plugin update. An empty `tools:` line means no tools, not inherited ones.
8. **Search before create** in Notion and HubSpot (name + company; email is HubSpot's key). Notion has no native dedup.

## 5. Working rules

**Git.** Branch → PR → merge for anything that adds or changes a skill, agent, command, hook, schema or data contract; references, content outputs and typos may go straight to `main`. One live session per checkout; worktrees for real parallelism, cut from `origin/main`, with `.env` symlinked in. The `main` checkout stays on `main`. Shared namespaces (ADR numbers, the Notion roadmap, this file, Linear status) are edited from one session at a time. PR the same hour you stop. When git and Linear disagree, git is the fact and Linear gets corrected. When branches need converging, one session runs `reconciliation-terminal-charter.md` and nobody else builds.

**Linear is the one list: everything open, every decision, every follow-up.** Thread labels P / S / B / R, assignee Alex or label `session`; decisions are `decision`-labelled issues closed on the day they’re made. The close of a build is a comment on its issue with the PR link. Do not mirror issue state into this file. Canceling an issue auto-closes a PR that says "Closes YED-n": merge first.

**Build discipline lives in the PR template** (`.github/pull_request_template.md`): one adversarial pass on every PR; spec before code (PRD, or ADR / in-repo reference for infra and data contracts) and a linked Linear issue only for builds over about a day. No waiver log, no close-out ritual. Run `/judge-build` only on the artifact-class triggers in `.claude/skills/judge-build/SKILL.md` (one Sonnet reviewer; it flags, it does not gate; spec `.claude/references/judge.md`). A merged PR can still leave work uncommitted: sweep `git status`.

**Factory first for small, well-defined builds.** When a code fix has a clear finish line and a test or command that proves it, hand it to the factory instead of building it here. Check the second-fix stop rule below first. Then use its open YED issue, or create one even for a small fix; add a `## Build brief` with `Change:`, `Verify:` and `Where:` lines and the label `factory:build`. The mini builds it and opens a PR for Alex to merge (`build-dispatch` in `.claude/references/mini-runner.md`). The builder can't edit privacy guards, external writers, SQL, CI, or agent instructions and config; its dispatcher enforces the exact list. Keep in the session: design work, anything needing Alex's judgment, anything touching private data, and fixes that unblock this session or a build already under way.

**Never report a metric without its do-nothing baseline** (the null-baseline rule).

**Second-fix stop rule** (`second-fix-stop-rule.md`). On the third fix to the same component in one workstream (fixes inside the session that shipped it don't count), judge round 3+, or a Linear issue whose purpose is to follow up something built in the last 7 days: stop patching and ask `alex:cto-principal-architect` one question, "is this a design problem, and what should we remove?" Removal and revert are first-class outcomes.

**No size cap; an inclusion test instead.** A line belongs here if most sessions need it and would get it wrong without it. Procedures go in skills, single-workflow detail in references read on demand. No wired hook may block a turn. Agents and skills enter per invariant 6; non-use opens an investigation issue, never a deletion (`agent-routing.md` §1).

**Automation defaults.** MCP calls to vendors Alex already pays for (Notion, HubSpot, Linear, Canva, Supercut) are automated inside workflows; steps that need his judgment (a contact landing in CRM, copy going public, strategy) stay manual; don't burn Claude tokens on redundant inference or oversized contexts. **Autonomy levels.** Research and analysis auto-fire and stop at their gates (triage plan, brief). Drafts go to Notion `needs_review`; nothing publishes without Alex; an unapproved format, series or framework ships one pilot draft, then pauses. Publishing, CRM writes and credit spend (HubSpot, Apollo, Clay) wait for his go. "Proceed without prompting" runs the queue at these levels and never skips a gate; raising a level needs ≥95% completion on the dispatch record. Unsure → the more cautious level.

**Every push updates its track** (`command-center.md`). A session that advances a track updates its private Command Center page (where we are, actions, log) before it stops. Anything it needs from Alex goes in as one Inbox card, with a recommendation.

**Parked thoughts and to-dos** go to Linear in the same turn: anything owed after today, by Alex or a later session, gets an issue with owner, due date, and why/context in the body. No free-floating "revisit later."

## 6. Content

Every voice, format and fidelity rule lives once in `.claude/references/style/registry.yaml`, with a stable ID; `style_compile.py` builds the editor pack, the ranking rubric and the rule reference in `content-style-guide.md`, which also holds the readers, the persona and the exemplars. Rulings land through `update-voice-and-style` as registry diffs. Connection notes follow `outreach-templates.md`; shared shapes (two-thesis synthesis, visual briefs, goal tagging, founder showcase) live in `.claude/skills/content-patterns/`. Steer before generating (`steering-interview`), generate, comment in Notion, mine the comments back into the guides.

Pipeline contracts that are not voice rules:
- **Every post ships 3 variants, one per reader**: A for hiring managers and potential buyers, B for sales and technical leaders in AI, C for the general reader. Claude drafts, Gemini and Codex edit, all three rank blind (`three-model-content-loop.md`). On day posts the Going event is the main post, and the day's Pending events, then its Alternative events, follow under "Additional notable events today:". Write a day's post only after research is done for every Going and Pending event that day; Alternative events (the "Alternative Events" calendar: not attending, worth sharing) need only the sourced light check in `pre-event-content` Step 3. Connection notes ship **2** (A talk-anchored, B adjacent-work-anchored; 200-char cap; only ship a variant with a real anchor). Ship all three to Notion `needs_review` in rank order; never drop one.
- **Notion first.** Drafts and variants go to Content Drafts as plain paragraphs (never code blocks); the local event folder holds inputs and rendered finals (carousel HTML/PDF) only.
- **Every post ships with supporting creative that adds information; the idea picks its form** (graph, diagram, carousel, photo, video, other), never a default. Offer two or three rough directions with the variants, then wait: Alex sets shape, style and information before anything is rendered (`visual-briefs.md`). Structured visuals = Claude-authored HTML/SVG → headless Chrome. Higgsfield for images and video; Runway for audio only. Gamma is for presentation creation only, never for content PDFs or carousels.
- **`output-evaluator` source-checks every firm- or person-level claim and quote** before copy leaves `needs_review` (the old Rule 12); unsourced → verify, soften or cut.
- The **Upcoming Week roundup** is built from event briefs, plus light-checked Alternative events listed by day, and sets the table without taking a side.
- Once Alex has **scheduled** a post, it is frozen; record the chosen variant on the draft and wait for the published copy.
