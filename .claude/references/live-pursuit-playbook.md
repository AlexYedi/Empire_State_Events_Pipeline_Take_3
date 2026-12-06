# Live Pursuit playbook: the job search run as a sales motion

Moved from the gtm-os Hub's retired D10 "Live Pursuit" area (YED-585, 6 Dec 2026). The source is
`AlexYedi/gtm-os-hub` `content/curriculum/live-pursuit.ts`, which stays in that repo unchanged.

This file holds the **method only**. Target companies, contacts, process state, comp figures and
stories stay private:
- the Notion Roles DB and CRM;
- `me-model.md` and `target-companies.md`, both gitignored;
- the dossier pages in Notion.

**Scope.** Only the part of D10 the Job-Search Engine didn't already cover. The commercial interview
drills that the Hub's post-Clay modules reuse stay in the Hub as skill training. Those nine units
are `d10-cr-discovery`, `d10-cr-demo`, `d10-cr-deal-walkthrough`, `d10-cr-ai-fluency`, `d10-cr-qbr`,
`d10-cr-renewal-save`, `d10-cr-book-review`, `d10-th-signal-precision` and `d10-th-inbound-funnel`.
`mock-interviewer` rehearses them against a real dossier.

## Where each moved unit lives now

| D10 unit(s) | Home in this repo |
|---|---|
| `d10-mm-icp`, `d10-mm-tiering` | `me-model.md` §1.5 Target-Role ICP, `target-companies.md`, and role-radar's `icp_score` |
| `d10-ev-dossier`, `d10-rd-reverse` | `interview-prep-dossier` (4-axis dossier, likely rounds, curiosity questions); run with `/interview-prep` |
| `d10-ev-mock`, `d10-rd-behavioral`, `d10-rd-frustrated-rep`, `d10-rd-portfolio-defense`, `d10-rd-commercial` | `mock-interviewer` (9 round scripts, same 7 scoring dimensions, failure path first) |
| `d10-mm-pipeline`, `d10-op-pipeline-review` | §1 below (the Roles DB is the pipeline) |
| `d10-pos-proof-map`, `d10-pos-pitch`, `d10-pf-writeups`, `d10-pf-runbook`, `d10-pf-demo` | §2 below |
| `d10-sig-watchlist`, `d10-bc-map`, `d10-bc-warm-paths` | §3 below |
| `d10-out-field-play`, `d10-out-event-vip`, `d10-out-sequence`, `d10-out-artifact-gift` | §4 below (field plays build on `event-research`) |
| `d10-ev-meddpicc` | §5 below |
| `d10-rd-story-bank`, `d10-rd-failure-path`, `d10-rd-case`, `d10-cr-number`, `d10-cr-why-commercial` | §6 below |
| `d10-th-outbound-reply`, `d10-th-campaign-60`, `d10-th-icp-agent-eval`, `d10-cr-work-sample` | §7 below |
| `d10-cl-timing`, `d10-cl-negotiation`, `d10-cl-90day` | §8 below |
| `d10-cap-offer` | §9 below |

**Rubric for every unit (`RUBRIC_PURSUIT`):**
- *Novice*: done once, from a template. The output exists, but nothing downstream reads it.
- *Practitioner*: done on live accounts and logged in the pipeline, and it changed a next step (a meeting, an intro, a stage move).
- *Expert*: repeatable and measured against a baseline. It could be handed to a rep as a play and defended in a sales-leadership interview.

## 1. The pipeline and the weekly forecast call

- **Stages:** Target → Engaged → Screening → Interviewing → Final → Offer → Closed. Every live process is one row, and none may be without a named next step and a date.
- **Weekly review:** each process's stage, next step, date and risk; coverage against target; and what moved since last week (the baseline).
- **Win/loss:** every process that closes, won or lost, gets a note on the same template. The notes are rolled up monthly and fed back into the ICP and the pitch.

## 2. Positioning and proof

- **Proof map.** A hiring manager is measured on pipeline, win rate, ramp time and forecast accuracy. Map every artifact (shipped systems, published work, closed deals) to the metric it moves for them. The gaps show what to build next.
- **The pitch.** A 90-second version, plus the 2-minute "why me, why now, why you" tailored to one account. Record it and self-review it.
- **Proof that leads with the number.** The most common rejection is a strong build told backwards, as architecture. For each system cover the situation, what you built, the alternatives, the constraints, and what happened afterwards, including where it fell short. Open with the before/after number and how much of the change you'd defend as yours. Say what you *decided* and what you deliberately didn't automate.
  - Strongest format first: something they can click → the diagram → a recorded two-minute walkthrough → the written appendix.
- **Handoff runbook (one page).** Owner, inputs, failure modes, how you find out it broke, who gets told, and the cost at 3× volume. Write it for the ops person who inherits the system. If you can't name an owner, that is the finding.
- **Demo.** 2–5 minutes covering the problem, the click-through and the number. One take after two practice runs. Name tools only after the business problem is on screen.

## 3. Signals, buying committee, warm paths

- **Watchlist.** Track the signals that open a hiring window: funding, a new sales leader, open reqs in your segment, a launch into a new market, an event they host. Review Tier 1 weekly, and tie each signal type to a play.
- **Buying committee per Tier-1 account:**
  - champion: the hiring manager;
  - economic buyer: the skip-level (the CEO at Series A–B, a CRO or COO later);
  - influencers: peers already doing a slice of the role;
  - gatekeeper: the recruiter;
  - connector: someone one or two degrees from any of these.
- **Warm-path sprint.** Find a connector for at least half of Tier 1 and make the intro asks. Sources are former colleagues, alumni and people you meet in rooms. The hard part is asking.

## 4. Multi-threaded outreach

Lead with value, run three threads per account, and log every touch.
- **Field play.** At an event the account hosts or speaks at, walk in with an account plan: who, why, and the one ask. Build the plan from the `event-research` brief, and log follow-ups the same day.
- **Event to pipeline.**
  - Before: a VIP shortlist of the 5–10 people worth a personal invite, each with a reason.
  - After: score everyone you met against the ICP, and load the top tier into the CRM with a next step and a date. Every CRM write is approved by Alex.
- **Sequence.** Three people per account, three touches each, value first.
- **Artifact gift.** Something built on or for their product or market (a teardown, a working prototype, a POV on their market), shipped to the hiring manager. It beats a resume.

## 5. MEDDPICC on every live process

Fill it in after each conversation; the gaps become the next call's questions.
- **Metrics:** what the role is measured on.
- **Economic buyer:** who signs the offer.
- **Decision criteria:** what they're testing for.
- **Decision process:** the loop and the timeline.
- **Paper process:** comp approval and levels.
- **Identify pain:** why the role is open now.
- **Champion:** who is pushing for you.
- **Competition:** other candidates and internal options.

## 6. Interview stories and drills

- **Story bank.** 8–10 stories keyed to the seven scoring dimensions, which are the same as `mock-interviewer`'s. Each needs the before/after number, the share of the change that was yours, and what you chose not to automate. Keep the stories themselves private. Every one must survive "what was the number, and how much of that is yours?"
- **Failure-path one-pagers** for three systems: inputs → sources → rules → what fails → what gets written back. Each should be explainable in three minutes without naming a tool.
- **Case drills.** Two classic cases answered live, 20 minutes each: a 30% reply-rate drop, and doubling pipeline without adding headcount. Name both external levers (new data) and internal ones (routing delays, handoffs).
- **The number.** In sixty seconds: quota, attainment, rank, and how much of the growth was yours versus organic, checked against your own records. If you carried no formal quota, state the commercial number you did own and say so plainly.
- **"Why a commercial seat, not engineering?"** Sixty seconds. The systems are how you sell more and keep more, not where you're headed next. Say what you want to be measured on. Builds told as tooling read as flight risk; builds told as "how I sell more" read as leverage.
- **Answer shape for any story:** the situation in one sentence → the number before → what you decided, and what you refused to build → what happened, with the number after → what you'd do differently. Under two minutes, then let them pull a thread.

## 7. Take-homes and work samples

**The playbook:**
1. Diagnose above the brief first. Check the ICP and targeting before optimising the leak you were pointed at.
2. Ship a usable v1 fast.
3. Reserve the last fifth of the time for what you left out and where it breaks.
4. Deliver in the graded format: a one-page executive summary, 3–5 recommendations and 1–2 experiments.
5. Name external and internal levers.
6. Record the walkthrough, and practise it first. It takes the longest.

**Drills:**
- An outbound reply-rate analysis: segment, timing and sequence drop-off.
- A 60-minute campaign build from messy lists: dedupe, reconcile disqualification history, map signals to messages, choose breadth versus depth. Spend the first 10 minutes on targeting, where potential = list size × readiness to convert × value per conversion.
- An inbound ICP agent with a reason a rep can check, plus its eval set.
- A product-built work sample: a success plan or kickoff for a hypothetical customer, built in the employer's product where possible, with a walkthrough of 7 minutes or less.

Always ask whether AI may be used in the take-home or live round, and say what you used.

## 8. Close: timing, negotiation, ramp

- **Timing.** Sequence the Tier-1 processes so finals land within the same two weeks, so offers can be compared rather than accepted in isolation.
- **Comp floors, bands and verdicts are not restated here.** `.claude/scripts/comp_gate.py` is the one executable copy of the comp rules, and the dossier's research-sourced band governs. This section is negotiation method only.
- **Negotiation plan, written before the first offer:** walk-away, alternatives, every comp component, and the non-cash asks.
  - Anchor on public pay-transparency ranges for the exact title and location, and confirm whether a range is base or OTE.
  - Commercial levers beyond the number: pay mix, ramp length, a guaranteed or non-recoverable draw, reduced quota during ramp, when accelerators start, and the quality of the book or territory you inherit.
  - Commercial comp is a plan, not a salary: OTE, the pay mix, quota as a multiple of OTE, the ramp, and the accelerators.
- **30/60/90 plan** for each finalist role, used in the final round. It makes the first quarter the last interview.

## 9. Capstone

A signed offer from a Tier-1 or Tier-2 account, with the pursuit written up as a case study. Method and metrics may be public; names stay private.

## Public sources (verified 2026-10-11/12 when first authored)

- How to hire a GTM Engineer (hiring guide, three public take-homes): https://thegtme.com/p/how-to-hire-a-gtm-engineer
- How to break into GTM Engineering: https://newsletter.gtmengineering.ai/p/how-to-break-into-gtm-engineering
- GTM Engineer Search interview prep, case studies, portfolio review, portfolio, questions to ask: https://www.gtmengineersearch.com/gtm-engineer-interview-prep/
- a16z, hiring salespeople: https://a16z.com/through-the-looking-glass-hiring-sales-people/
- The Bridge Group, 2026 AE models, motions and metrics: https://www.bridgegroupinc.com/research/2026-ae-models-motions-metrics
- Zapier, raising the AI-fluency bar in hiring: https://zapier.com/blog/raising-ai-fluency-bar-in-hiring/
