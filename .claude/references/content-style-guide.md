# Content Style Guide (v3)

Two halves. The top half is hand-written: why the content exists, who it is for, and posts that show the voice. The bottom half is generated from `.claude/references/style/registry.yaml`, the only place an enforceable rule lives. Gemini and Codex edit drafts against the registry and cite its rule IDs; Claude drafts against it; Alex rules on it. To change a rule, edit the registry and run `python3 .claude/scripts/style_compile.py` (the `update-voice-and-style` skill does this). Git is the changelog.

Elsewhere: visuals, carousels, brand tokens and media routing in `.claude/skills/content-patterns/visual-briefs.md`; connection notes and DMs in `outreach-templates.md`; X specifics in `x-content.md`; the three-model loop in `three-model-content-loop.md`; the north star in `audience-north-star.md`.

## Why the content exists

To bring NYC's AI rooms, people and ideas to people who can't be in them, and to show, in public and over time, how Alex thinks. The pipeline is the product: the research behind each post is deep enough that the post can hand a reader something they couldn't get from the event page.

## The persona

An embedded expert correspondent with a byline. He is in the room as a witness, generous with what he finds, and analytically authoritative: he connects what was said to prior rooms, his own work and the current news, and points to where to go deeper. The reader comes for the room, the idea and the number; Alex is the narrator with a point of view. Audience-first is an ordering, not an erasure: where his access, judgment or insight is the value, he claims it plainly.

## The readers (Alex, 2 Dec 2026)

| Rank | Reader | What they need | Variant |
|---|---|---|---|
| 1 | Hiring managers at AI companies | how he thinks, decides and what he has access to | A |
| 2 | Potential future buyers | what this means for a company deciding what to buy | A |
| 3 | Sales and technical leaders in AI | something usable at their level: mechanism and trade-offs | B |
| — | The general reader who missed the room | the signal from the room in plain language | C |

The readers differ mainly in technical awareness. Every post still has to work for a general reader. Each post ships one variant per reader (rules `FMT-01` to `FMT-04`).

## Exemplars

Models learn a voice from examples faster than from rules, so these slots matter most. Only posts Alex rated after 28 Sep 2026 qualify (older approvals can teach retired rules), each stamped with the registry version it was approved under and a two-line note on why it works.

Alex picked 1 to 4 on 4 Dec 2026 (YED-548): two lean GTM, two lean technical. Each shows his voice developing alongside documentation, analysis and insight. The text is as published, from the Notion drafts.

1. Ramp + MeritFirst, "Proof of work beat proxies, three times" (post-event night synthesis, published 21 Oct 2026, Alex's reworked variant B; https://lnkd.in/p/e4MhN69c). Leans GTM.
   Why it works: one thesis carries three talks, each with a quote as its receipt, then Alex turns it into his own hiring test and ends on a question his readers can answer. The first comment is the PLAT-03 shape: four links, each with the reason to click.

   > Three speakers, three seats, one hiring thesis: stop paying for proxies.
   >
   > That was the through-line at GTM Intelligence: AI Night in NYC, co-hosted by Ramp and MeritFirst: a talk on hiring, a talk on building, and a fireside with Ramp's SVP of Sales.
   >
   > 🎇  The hiring talk. Zack Ganieany, co-founder and CEO of MeritFirst, argued that AI-tailored applications have pushed teams back onto "historical proxies for capability, like where you went to school or the logos on your resume." The take-home doesn't fix it: "you really lose everything that happens between point A and point B."
   >
   > ➡️ MeritFirst puts candidates in a virtual computer with the tools of the job and lets the employer watch the work happen.
   >
   > 🎇 The building talk. Jack Molloy, who leads a Mid-Market AE team at Ramp, won the company's first AI hackathon with Mo, a live call copilot, over a similar build that Ramp co-founder Gene Lee posted the night before.
   >
   > ➡️ His reason: "I'm closer to the problem than Gene is."
   >
   > 🎇 The fireside. Max Freeman told the room Ramp's SDR team is "the talent vortex for Ramp," by design, and largely new grads. His best-performing AE ever, by his count, was a startup controller and former college club promoter Max recruited after selling to him. And for a team's first hires, he'd value learning pace and obsession at "a much higher premium than I have five years of quota carrying or SaaS experience."
   >
   > ➡️ It doesn't mean experience is worthless. It means experience has to show up as work, not tenure. If I were hiring a senior seller under Zack's and Max's rules, I'd test three things:
   >
   > 1. Learning rate on a new buyer. Hand them a product and a persona they've never sold to, and watch how they ramp in a week.
   >
   > 2. Builder instinct. Ask what they've built to make themselves faster. Jack's bar is a good one: does it solve a real problem, or is it just cool?
   >
   > 3. Max's question, aimed at experience: what's not on your résumé? For a veteran, the answer should be something they did recently, not something they did in 2019.
   >
   > If you hire experienced sellers: what's the work sample you'd ask for?
   >
   > #SalesHiring #SalesLeadership #GTM
   >
   > FIRST COMMENT (as posted):
   >
   > Go deeper:
   >
   > 1. 8VC, "From Credentials to Credibility: Introducing MeritFirst," the pedigree-vs-proficiency thesis: https://8vc.com/resources/from-credentials-to-credibility-introducing-meritfirst
   > 2. MeritFirst, the work-sample assessments Zack described: https://meritfirst.us
   > 3. Wayfinder Notes on how Ramp got ~800 people building, the culture behind Jack's hackathon: https://jctkerr.substack.com/p/how-ramp-got-800-people-building
   > 4. TNW on Ramp's $60B round and $2B+ annualized revenue, the growth Max says keeps the ladder open: https://thenextweb.com/news/ramp-60bn-valuation-2bn-revenue-uk-europe

2. Agents in Production: Durable State, "Two Stacks, One Rulebook" (post-event, published 13 Oct 2026, variant A as Alex edited it; https://lnkd.in/p/gwnZvaWm). Leans technical.
   Why it works: a turf war expected, a convergence found. Three failure modes and three shared rules, each sourced to a speaker's slide or line, plus the speaker's own hedge kept intact, ending on a question for people running agents in production.

   > Two vendors from opposite ends of the agent stack walked on stage Monday night and, without comparing notes, wrote the same rulebook.
   >
   > In short it's a storage and an architecture problem.
   >
   > The room: Agents in Production: Durable State, SurrealDB and Antimetal's AI Engineer week meetup, and thanks to Amazon Web Services (AWS) and Bond AI for co-hosting.
   >
   > → Tobie Morgan Hitchcock (CEO, SurrealDB) on shared agent memory
   >
   > → Shreyas Iyer (CTO, Antimetal) on a "world model" of production software.
   >
   > I went in with two questions: who owns an agent's state, the runtime, the workflow engine or the database? And based on that ownership what does it look like? I expected a turf war. I got a convergence.
   >
   > Tobie opened with a client story: "First six weeks were amazing, and then it just stopped working." Not a crash. Confidently wrong answers. His diagnosis: "Most multi-agent bugs are storage bugs. They're not a problem with the prompt. They're not a problem with the harness."
   >
   > His deck named three failure modes you probably already have if you run more than two agents:
   >
   > → Divergence: two agents, two answers, both citing real evidence, and nothing says which is current.
   >
   > → Handoff amnesia: the supervisor summarizes to delegate, and whatever missed the summary is gone.
   >
   > → No provenance: a fact nobody can trace back to a conversation.
   >
   > Shreyas came at it from production ops. Agents, he said, are "exactly like the guy in Memento": they wake up with no memory and rebuild the world from Polaroids and tattoos. Antimetal's world model is the Polaroids, in four layers: what exists, what changed, what causes what, and what it means to the business.
   >
   > Different products, same three rules:
   >
   > 1. State lives outside the agent. Tobie: shared memory "needs to be something that's external, that's infrastructure." Shreyas: agents read a pre-computed model of the system and write back what they learn.
   > 2. Supersede, never delete. A fact that stops being current stays answerable. A service that vanishes from telemetry isn't deleted, it's tracked with a confidence.
   > 3. Provenance travels with the fact. From Tobie's slide: "An agent that cannot cite itself cannot be audited."
   >
   > The number I wrote down: Tobie noted 3,000 to 5,000 tokens might be an optimized context especially with smaller and open models. Frontier windows hold a million. The fix isn't a bigger window, it's better picking.
   >
   > The most candid line came from the "autonomous production" vendor. Shreyas: "I don't think any of this stuff is yet at the confidence level for most companies to be doing things automatically." Not end to end, not yet.
   >
   > My read: agent state just got its first shared spec, and it came from two companies that sell different things. If you run more than two agents in production, tell me which failure mode bit you first.
   >
   > #AIAgents #AgenticAI #AgentMemory #AIInfrastructure

3. Clay in NYC, "The Judge, Not the Filter" (post-event, published 1 Oct 2026, variant A; the live post merged the closing two lines into one paragraph and added an emoji before Eric's name). Leans GTM.
   Why it works: it opens on two absurd slides, shows receipts with a baseline (standard filter → his process), then translates the method into what a CRO should do. Analysis from the seller's seat, not a recap.

   > A New Jersey school district is listed on LinkedIn under Retail Luxury Goods & Jewelry. An FDIC-insured bank is filed under Construction.
   >
   > Those were two of the slides at Clay in NYC last night, a Clay Club NY evening at Clay's office hosted by Andreas Wernicke and Clay's community team (Munnawar Hashim, Siya Verma, Shriya Nevatia). Eric Nowoslawski (Growth Engine X) dry-ran his Sculpt talk on building the perfect company list, then took 30 minutes of questions.
   >
   > His opening claim: bad lists aren't the data provider's fault. Industry labels are self-reported, often by whoever set up the company page, so filters fail in both directions at once. They miss real fits (the jewelry-store school district) and they pull in junk. A plain Banking + United States filter returned 16,895 companies; about 10,500 of them weren't banks.
   >
   > His fix inverts the usual order. Use your customers only to learn which labels they actually use. Pull every one of those industries and keywords, wide on purpose. Then judge every single row with one yes/no question on a cheap decision model, i.e. Jev. His published runs put 900,000+ judgments at about $12.
   >
   > The receipts, scored against public registries (standard LinkedIn filters → his process):
   >
   > → SEC-registered advisers: 31% → 92%
   >
   > → New Jersey school districts: 54% → 80%
   >
   > → FDIC banks: 79% → 88%
   >
   > From the seller's seat, here's what I'd take to a CRO:
   >
   > → Coverage is a measurable number now, and it belongs on the planning deck next to TAM. Wherever a registry exists (banks, advisers, schools, licensed trades), you can know it instead of guessing.
   >
   > → The cost of judging moved from headcount to rounding error. The scarce input is the ICP question itself. Who writes it, who signs off on the edge cases, and how often it gets revisited is a GTM leadership decision, not an ops ticket.
   >
   > → Over-pulling stops being waste. Pulling five times the list and judging every row costs less than the rep hours spent on accounts that were never a fit.
   >
   > One more market signal from the Q&A: even Clay's heaviest power user drifted toward building outside Clay this year, and Clay Audiences is what pulled that work back. Tool loyalty is now earned feature by feature, which is exactly how buyers should want it.
   >
   > The finding got cheap. The judging is the job now.
   >
   > If you own a TAM: run it against a registry before you trust the filter, and tell me what coverage you got.
   >
   > #GTMEngineering #Clay #RevOps

4. Daytona AI Builders, "Owning the Stack" (synthesis, published 10 Sep 2026; Alex picked it although it predates the 28 Sep cutoff). Leans technical.
   Why it works: one frame (own the model, the environment, the harness, the factory) organizes four talks, and each technical term is explained in a clause for the general reader. Match the structure, not the punctuation: its em-dash asides predate VOX-13.

   > If you're looking for where the frontier is and where its moving on to across the agentic stack then there was no better place to be than last night's Daytona AI Builders NYC event. Four talks really stood out, each circled the same idea, but from different altitudes: the teams building serious AI aren't renting their stack anymore — they're learning to own it, layer by layer.
   >
   > And thanks to Daytona for consistently running one of the best builder rooms in NYC — worth a follow on Luma if you want to stay plugged into the community.
   >
   > Own the model. Daniel Graviet (Daytona) took a 0.5B-parameter model — small enough to run on a laptop — and taught it a coding task live, on stage, using GRPO (Group Relative Policy Optimization): let the model try a problem several ways, score the attempts, and push it toward the better ones — no giant labeled dataset, no separate reward model. The score went 38 → 77 in the span of a demo. What used to take a research team and weeks now takes a sandbox and minutes — so you can own a small, cheap model tuned to your exact task instead of renting a general one.
   >
   > Own the environment. Ritiz Tambi (Veris AI) made the case for giving your agent a world, not a mock. A "mock" is a canned, stateless fake response — it tells you nothing about how an agent behaves across a real, multi-step job. Veris builds a high-fidelity simulation of production — every API, every database, even the humans — so an agent can rehearse, fail safely, and be trained against realistic conditions before it ever touches a real system. You couldn't safely practice an action-taking agent before; now you can, reproducibly, at scale.
   >
   > Own the harness. Edward Irby (You.com) showed agents that improve by reading their own "behavioral exhaust" — the trace of every decision and tool call the agent emits. Built on behavioral programming — a paradigm from David Harel's group — his harness flips the usual setup so the model is a tool, not the loop driver: it inspects what the model proposes before it acts, and reads its own runs to fix itself. Most agent loops are opaque scaffolding you hope works; this one you can inspect and let improve itself.
   >
   > Own the factory. Daria Shifrina (Obvious) showed what happens when you compose all of it into one system: a software factory. Connect your repos and an orchestrator plans the work as a DAG of tasks, fans it out to specialized sub-agents — each building and QA-ing in its own isolated sandbox — and hands you back a finished PR (one ran to ~17,000 lines) already reviewed by QA, security, and adversarial agents. Your job shrinks to reviewing the final PR — you own the assembly line, not just rent a dev shop.
   >
   > Model, environment, harness, factory — four layers, one move: stop renting the intelligence, own it.
   >
   > Deep dives on each coming this week. Worth a follow of all four — Daniel Graviet, Ritiz Tambi, Edward Irby, Daria Shifrina.

5. `TODO(alex-rated, post-28-Sep only)`: a pre-event day post with the "Additional notable events today:" tail.

6. `TODO(alex-rated, post-28-Sep only)`: a before-and-after pair from a review comment (the draft line, his edit, why).

7. `TODO(alex-rated, post-28-Sep only)`: a line only Alex would write, from his dictation.

## Variants and prior-post callbacks

Every post ships 3 variants, one per reader (`FMT-01` to `FMT-04`); connection notes stay at 2 (`outreach-templates.md`). Ship all of them to Notion and never pre-select.

**Back-catalog (YED-208).** Callbacks to Alex's own prior posts show a thesis evolving, framed as evolution ("first surfaced at [event]; here's what changed"), never "see my last post". No confirmed match, no callback (`FMT-18`). The back-catalog is the Content Drafts `Themes` property: tag every post draft with 1–3 themes when it is written. The list is fixed; adding a theme is a schema change, so update `notion-schema.md` in the same PR:
`agents-agentic-stack` · `mcp` · `gtm-engineering` · `ai-slop-evals` · `ai-productivity` · `devtools-ai-infra` · `data-databases` · `voice-ai` · `ai-search` · `eng-leadership` · `founders-demos` · `signal-vs-intent` · `security-governance` · `frontier-models`. The Upcoming Week roundups stay untagged.

**Pull before drafting:** one `notion-query-data-sources` SQL call on `collection://6c24c9f5-66c9-4eed-a61d-3f9b87c3f775`:
`SELECT "Title", "Published URL", date(createdTime) FROM <ds> WHERE "Content Status"='published' AND "Published URL" IS NOT NULL AND ("Themes" LIKE '%"<theme>"%' OR …) ORDER BY createdTime DESC`
Pick the 2–3 most on-point results; `notion-fetch` an ambiguous one to read what it argued. Never cite a post you haven't confirmed exists.

## LinkedIn Character Budget

The 3,000-character LinkedIn cap is the only length limit (`PLAT-01`); no target below it. Count every variant including the shared events block, cut only when over, and show the count on hand-off ("1,180 / 3,000"). Sources never go inline; the first comment follows `PLAT-03`.

<!-- GENERATED:BEGIN style_compile.py; do not edit by hand; edit style/registry.yaml and rebuild -->
## Rule reference (generated from `style/registry.yaml` @ f87ef23bcc80)

Every enforceable rule, by tier. Editors cite these IDs. To change one, edit the registry and run `python3 .claude/scripts/style_compile.py`.

### Precedence
- Tier 1, fidelity and consent: what happened, who said it, how sure they were, and what may be published.
- Tier 2, platform limits and the variant count.
- Tier 3, Alex's direction for this post (steering interview, review comments). It overrides tiers 4 to 6, never tiers 1 and 2 unless he waives one explicitly.
- Tier 4, format rules for the post type.
- Tier 5, voice.
- Tier 6, taste. Used for ranking only; never a reason to edit.
- Within a tier the narrower scope wins. A retired rule never applies. Two active rules at the same tier and scope that pull opposite ways: write CONFLICT: <ID> vs <ID> and do not pick.

### Tier 1: Fidelity and consent
- **FID-01** (tier 1, flag): Never invent a quote, name, number, link, source, reaction, joke or personality line; when one is missing, flag it.
  Pass: [PERSONALITY LINE NEEDED: what surprised you about the demo?]
  Fail: I caught myself grinning in the back row. (no dictation behind it)
  Scope: all · block · enforced by editor · source: Voice v2, 28 Sep 2026; council 2 Dec 2026
- **FID-02** (tier 1, edit): Keep a speaker's hedge in the quote and in the paraphrase around it; an attempt stays an attempt and a possibility stays a possibility.
  Pass: They tried to make the benchmark open-source.
  Fail: They made the benchmark open-source. (the speaker said "we tried to")
  Scope: all · block · enforced by editor · source: Alex, 24 Oct 2026: "the hedges seem more honest"
- **FID-03** (tier 1, flag): Every firm-level or person-level claim and every quote traces to a source in the ledger; unsourced means verify, soften or cut.
  Exception: Alex's own analysis, marked as his.
  Pass: Per the host's survey of 120 teams, 40% of pilots stalled at the data step.
  Fail: Most pilots stall at the data step. (no source in the ledger)
  Scope: all · block · enforced by editor · source: CLAUDE.md §6 source-check (old Rule 12)
- **FID-04** (tier 1, flag): Every metric (a claim, a lift, a percentage, a rate) ships with its do-nothing baseline; when the ledger has no baseline, flag it and never supply one.
  Exception: Dates, round sizes, counts of things, series numbers and identifiers need no baseline. A share of a stated sample ("40% of 120 surveyed teams") needs its denominator, not a baseline; a lift or a change still needs one (Alex, 2 Dec 2026, D5).
  Pass: Resolution time fell from 9 days to 4 (the team's own before-and-after).
  Fail: Resolution time fell 55%. (against what?)
  Scope: all · block · enforced by editor · source: Null-baseline rule; Alex, 2 Dec 2026: metrics only; D5 survey-share exception (YED-547)
- **FID-05** (tier 1, edit): A number or a claim says whose it is in the same sentence when the source is not the speaker being discussed.
  Exception: Facts the reader can see are common knowledge (a public company's founding year).
  Pass: Quillmoor spent 4 of 6 weeks on test sets, according to its lead engineer.
  Fail: 4 of 6 weeks went to test sets. (whose figure?)
  Scope: all · block · enforced by editor · source: Rank run 2 Dec 2026: all three judges flagged an unattributed figure
- **FID-06** (tier 1, edit): Name people and use they/them for everyone; a gendered pronoun or Mr./Ms. appears only inside a quotation of someone's own words (YED-596; checked by output_checks.py pronouns and review.py ready).
  Exception: Inside quotation marks: the speaker's words stay verbatim.
  Pass: Dessa Ferraine said their team tried to ship in eight weeks.
  Fail: Dessa Ferraine said her team... (any gendered pronoun outside a quotation)
  Scope: all · block · enforced by script · source: Standing rule; tightened 2026-12-06 (YED-596)
- **FID-07** (tier 1, edit): Never state which events Alex will attend.
  Exception: The pre-event post for an event he is going to may say he is going.
  Pass: Three rooms worth knowing about tonight.
  Fail: I'll be at the first two and skipping the third.
  Scope: all · block · enforced by editor · source: Radar framing ruling; Alex, 2 Dec 2026
- **FID-08** (tier 1, edit): Confidential or unannounced slides and hallway conversations are never reproduced exactly: no slide image, no verbatim hallway quote, no name; the information may inform the analysis or be cited in paraphrase.
  Exception: A hallway source who says "quote me".
  Pass: In the hallway, two founders described the same procurement wall.
  Fail: "Procurement killed us," Jane from Acme told me in the hallway.
  Scope: all · block · enforced by editor · source: Alex, 2 Dec 2026
- **FID-09** (tier 1, flag): Recorded audio or video of a speaker or attendee is never published, excerpted or audiogrammed; text quotes are on the record.
  Exception: Alex's own clips of himself.
  Pass: A quote Alex chose, in text, source-checked.
  Fail: A 20-second clip of the keynote in the carousel.
  Scope: all · block · enforced by editor · source: Alex, 2 Dec 2026
- **FID-10** (tier 1, edit): Talks, panels and Q&A are on the record: quote them, and do not flag or soften public-talk content as confidential; there is no off-the-record marker.
  Exception: FID-08 (confidential slides, hallway talk) and FID-09 (recordings).
  Pass: Quoting what a panelist said on stage.
  Fail: Removing a stage quote because the speaker said "between us".
  Scope: all · advise · enforced by editor · source: Alex, 21 Nov and 27 Nov 2026; CLAUDE.md invariant 4
- **FID-11** (tier 1, edit): Self-disclosure stays inside the ladder: Alex's point of view in analysis, the job search (counts and method), NYC and failures are in; family, compensation, target-company lists and named live processes are out.
  Pass: Job Hunt, Week 6: 14 applications, 3 first calls, one lesson about cold notes.
  Fail: Naming the company he interviewed with on Tuesday.
  Scope: all · block · enforced by editor · source: Alex, 28 Sep, 21 Oct and 2 Dec 2026
- **FID-12** (tier 1, flag): Alex's face and voice are real: no AI avatar of him and no cloned narration presented as him.
  Exception: A cloned voice may read a sourced quote card or a caption track, labelled.
  Pass: A 45-second walk-out clip on his phone.
  Fail: An avatar of Alex reading the recap.
  Scope: all · block · enforced by editor · source: Voice v2, 28 Sep 2026
- **FID-13** (tier 1, edit): Never imply Alex saw a talk he did not, and never write that a talk was skipped or not covered; the talks covered are a deliberate focus.
  Pass: Two talks stood out: ...
  Fail: I left before the closing panel, so I can't speak to it.
  Scope: post-event, multi-talk, livestream · block · enforced by editor · source: Alex, focus-not-coverage ruling
- **FID-14** (tier 1, flag): A photo-real image of an event is a real photo; generated imagery is never presented as a photo of an event or a person.
  Exception: Line-art illustration of an idea, clearly not a photo.
  Pass: Alex's phone photo of the stage.
  Fail: A generated photo-real crowd shot captioned with the event name.
  Scope: carousel, hub · block · enforced by editor · source: Brand tokens 30 Sep 2026; council 2 Dec 2026

### Tier 2: Platform limits and variant count
- **PLAT-01** (tier 2, edit): A LinkedIn post is at most 3,000 characters counting everything, including the shared events block; there is no lower target.
  Pass: 2,640 / 3,000
  Fail: 3,180 / 3,000, or "trim to the 1,300 sweet spot"
  Scope: linkedin · block · enforced by script · source: LinkedIn help a528176; Alex, 28 Sep 2026
- **PLAT-02** (tier 2, edit): When a post is over the cap, cut in this order: inline sources, repeated data points, throat-clearing, lines the carousel already carries, adjectives.
  Pass: Cutting the trailing sources block first.
  Fail: Cutting the receipt to save 80 characters while the preamble stays.
  Scope: linkedin · advise · enforced by editor · source: Character budget rule, 10 Jun 2026
- **PLAT-03** (tier 2, edit): One first comment only, at most 1,250 characters, that shares value beyond the post: three to five verified Learn-More resources (the paper, the company announcement, the speaker's own writing, a strong publication), each a link with a few words on why it is worth the click; plus the Hub link once the Hub page exists, and a verified callback to a prior post when one fits. The full source list stays in the Notion draft; sources never go in the post body.
  Exception: Scheduled posts ship with no comment; do not flag a missing comment on a scheduled post. No Hub page yet: the comment is the Learn-More set without it. A callback is text only (no extra link); the Published URL only confirms the prior post exists.
  Pass: Go deeper: the eval paper behind the 40% figure <link>; Acme's launch post with the pricing table <link>; the speaker's essay on agent memory <link>. Full write-up: <Hub link>.
  Fail: A second "Sources" comment; a bare list of links with no reason to click; a comment that is only the Hub link; a sources block at the end of the post.
  Scope: linkedin, comment · block · enforced by script · source: Alex, one-comment ruling 2 Dec 2026; 4 Dec 2026 (D6: researched references go back in the comment to share value)
- **PLAT-04** (tier 2, edit): On X, each post is at most 280 characters, the thread hook under 200, at most one link (in the last post) and at most one hashtag per post.
  Pass: Post 1 stands alone in 180 characters; the Hub link is in post 6.
  Fail: The Hub link in post 1.
  Scope: x · block · enforced by script · source: E-05 X contract
- **PLAT-05** (tier 2, flag): Each post ships three variants, one per reader (A, B, C); connection notes ship two (A talk-anchored, B adjacent-work-anchored), each at most 200 characters, and only a variant with a real anchor ships.
  Exception: Livestream talks get no connection notes (FMT-11).
  Pass: A, B and C of the same post, all to Notion needs_review.
  Fail: Four variants, or picking one before Alex sees them.
  Scope: linkedin, x, connection-note · block · enforced by script · source: Alex, 2 Dec 2026 (variants by reader); outreach-templates.md
- **PLAT-06** (tier 2, edit): Two to five specific hashtags on LinkedIn.
  Pass: #AgenticAI #EvalOps
  Fail: #AI #Tech #Innovation #Future #NYC #Startups
  Scope: linkedin · advise · enforced by script · source: Formatting rule

### Tier 4: Format
- **FMT-01** (tier 4, edit): Variant A is written for hiring managers and potential buyers: what this means for a company deciding whom to hire or what to buy, with business-level technical depth and Alex's commercial judgment visible.
  Pass: The cost was four weeks of evals before a pilot; a buyer should ask every vendor for that number.
  Fail: A walk through the eval harness's internals in variant A.
  Scope: linkedin, x · block · enforced by editor · source: Alex, 2 Dec 2026 (readers: hiring managers first, then buyers)
- **FMT-02** (tier 4, edit): Variant B is written for sales and technical leaders in AI: practitioner depth, the mechanism and the trade-offs, at their level of technical awareness.
  Pass: They versioned the test set alongside the prompt, so a regression showed up as a diff.
  Fail: Explaining what an eval is in variant B.
  Scope: linkedin, x · block · enforced by editor · source: Alex, 2 Dec 2026
- **FMT-03** (tier 4, edit): Variant C speaks to the reader who missed the room: plain language, every term explained on first use, the same evidence as A and B.
  Pass: An eval is a test set the agent has to pass before it ships.
  Fail: "Their eval-first SDLC de-risked the pilot" with no explanation.
  Scope: linkedin, x · block · enforced by editor · source: Alex, 2 Dec 2026
- **FMT-04** (tier 4, flag): All three variants use the same evidence, and on post-event posts the same framework; they differ in reader and technical altitude, and if two make the same point at the same altitude, one gets redrafted.
  Pass: A and C cite the same 4-of-6-weeks figure at different depths.
  Fail: B introduces a figure A and C never mention.
  Scope: linkedin, x · block · enforced by editor · source: Alex, slides-are-the-skeleton ruling; 2 Dec 2026
- **FMT-05** (tier 4, edit): Within the first four lines, one sentence names the event, says its format (panel, webinar, meetup) and names the host and lead presenters; the hook may come first, and the table-set never comes after the thesis.
  Exception: A large panel roster can be woven in later.
  Pass: Line 3: "At Gowanus Agent Builders Night, a four-person panel hosted by Quillmoor Labs..."
  Fail: The reader learns it was a webinar at the closing thank-you.
  Scope: linkedin, hub, day-post, pre-event, post-event, livestream, multi-talk, past-present · block · enforced by editor · source: Table-set rule, 9 Sep 2026; voice v2
- **FMT-06** (tier 4, edit): On a day post the event Alex is going to leads, and the day's other events follow under the exact header "Additional notable events today:", Pending before Alternative, shared by all three variants and edited once.
  Exception: If he is approved for nothing that day, all Pending events get equal billing; Alternative events stay under the header.
  Pass: Main event body, then "Additional notable events today:" and the list.
  Fail: "Also happening:" or a different order per variant.
  Scope: day-post · block · enforced by editor · source: Alex, 9 Nov 2026; Alternative events, 2 Jan 2027
- **FMT-07** (tier 4, edit): A pre-event post sets the table (the topic's current state, the specific perspective the event and its presenter carry, what that implies) and opens the question without declaring a verdict.
  Exception: Alex's direction for the event overrides the default (tier 3).
  Pass: The open question tonight: does eval-first work outside regulated industries?
  Fail: Eval-first is the only way to ship agents. (before the talk)
  Scope: day-post, pre-event · block · enforced by editor · source: Pre-post arc, 11 Sep 2026
- **FMT-08** (tier 4, edit): The Upcoming Week roundup sets the table for each event and attributes each tension to the field; it takes no side, adds no editorial kicker, and is built from briefs only; one human line at the top is allowed.
  Exception: Alternative events have no brief: each is listed from its light check under its day's line, "Other great events to check out on [Day]:" ("Great events to check out on [Day]:" when the day has no others), with what it is and who it is for.
  Pass: The field is split on whether agent evals belong to engineering or product.
  Fail: "The number worth interrogating: 2x against what?" after a synopsis.
  Scope: roundup · block · enforced by editor · source: Upcoming Week review, 30 May 2026; voice v2; Alternative events, Alex, 2 Jan 2027
- **FMT-09** (tier 4, edit): A post-event post fills each stage from the speakers' slides plus the quote said over them, never from a condensed summary, and cashes the pre-event setup against what happened, including where the room agreed and where it argued.
  Pass: Slide 4 showed the eval board; over it, Ferraine said they tried to keep it to one page.
  Fail: A paragraph paraphrasing the brief's summary of the talk.
  Scope: linkedin, hub, post-event, multi-talk · block · enforced by editor · source: Alex, 9 Oct 2026 (slides are the skeleton)
- **FMT-10** (tier 4, flag): An in-room post carries at least one receipt: a detail only possible from being there (a line of dialogue, a room reaction, a slide that is not online).
  Pass: Half the room raised a hand when she asked who owns evals.
  Fail: A recap that could have been written from the event page.
  Scope: linkedin, hub, post-event, multi-talk · block · enforced by editor · source: Three floors, YED-103
- **FMT-11** (tier 4, edit): A livestream post has no room framing and no connection notes; its receipt is a detail only a close viewer would catch (a slide, an exact quote with its timestamp, a chat question); its angle is bringing NYC-grade AI expertise to people outside NYC.
  Pass: At 41:10 the slide showed the eval budget split; most of the stream missed it.
  Fail: "The room went quiet" about a livestream.
  Scope: livestream · block · enforced by editor · source: Livestream ruling; Alex, 2 Dec 2026 (close-viewer receipt)
- **FMT-12** (tier 4, edit): An AI Week Past and Present pre-event post is a year review of the broad topic (where it started, what developed, where it is today); the post-event post is the room.
  Pass: January: evals were a research topic. June: the first eval budgets. Today: ...
  Fail: A Past and Present pre-event post about only tonight's speaker.
  Scope: past-present · block · enforced by editor · source: Alex, 6 Oct 2026
- **FMT-13** (tier 4, edit): The Hub long read is the web-native, media-rich long version of each event post, amended after the event; it can carry a longer reading list than the comment's Learn-More set, and the first comment links to it once it exists.
  Pass: The Hub page carries the paper, the company announcement, the speaker's talk and the longer reading list.
  Fail: A Hub page that only repeats the LinkedIn post.
  Scope: hub · advise · enforced by editor · source: Alex, 15 Oct 2026; 2 Dec 2026; 4 Dec 2026 (D6)
- **FMT-14** (tier 4, edit): X posts are native cuts of the approved angle, never chopped LinkedIn copy: one idea per post, post 1 stands alone, and post-event is one thread plus one single post linking the LinkedIn recap or the Hub.
  Pass: A 5-post thread that advances one beat per post.
  Fail: The LinkedIn post split at its paragraph breaks, or a "quote-post of the LinkedIn recap" (X can only quote X posts).
  Scope: x · block · enforced by editor · source: E-05; corrected 2 Dec 2026
- **FMT-15** (tier 4, edit): Recurring series keep their header and form: Room #N (attended rooms only), Hype Check (one claim, one number, one baseline; punch the claim, never the product or the person), Over-Engineered, Job Hunt Week N (counts and method only), Best of Builds.
  Pass: Hype Check: "10x faster" on slide 3, against a baseline of last quarter's own release.
  Fail: Renaming "Room #14" or mocking a founder's product in a Hype Check.
  Scope: series · block · enforced by editor · source: Voice v2, 28 Sep 2026; council 2 Dec 2026
- **FMT-16** (tier 4, edit): Stance follows the format's license: the roundup takes no side, a pre-event post opens the question, a post-event post delivers Alex's earned read, and any take carries its receipt (a number, quote or demo) in the same post.
  Exception: Alex's direction for the post (tier 3).
  Pass: Post-event: "Eval budgets decided who shipped; both teams that did said so on stage."
  Fail: A verdict in a roundup synopsis, or a take with nothing in the post behind it.
  Scope: all · block · enforced by editor · source: Stance-license rule, 30 May 2026; voice v2
- **FMT-17** (tier 4, edit): The post's question to the reader goes early: one specific question tied to the event's real tension sits in the opening lines, above the mobile fold when it fits, and never appears only at the end. The close still fits the format, and may come back to the question: a pre-event post closes without a verdict, a post-event post on one specific ask or Alex's call, a roundup on the connect-and-I'll-ask-it line.
  Exception: The roundup needs no opening question.
  Pass: Line 1: Who on your team owns the moment an AI agent's memory goes out of date?
  Fail: The only question to the reader is the last line, or it is "What are you most looking forward to?"
  Scope: linkedin · advise · enforced by editor · source: Alex, 1 Jan 2027: "I like the question earlier so more people see it, questions always at the end are more likely to be missed"; CTA table; council 2 Dec 2026 (the canned pre-event question is retired)
- **FMT-18** (tier 4, flag): A callback to a prior post is framed as how the thesis evolved and only cites a post confirmed to exist; no match, no callback.
  Pass: First surfaced at Room #9; four rooms later, the budget question held.
  Fail: "See my last post", or citing a post that was never published.
  Scope: linkedin, hub · advise · enforced by editor · source: YED-208
- **FMT-19** (tier 4, ask): Every post has at least one line only Alex would write (a reaction, a joke, an admission, a specific enthusiasm), taken from his dictation or the steering interview; when none exists, the variant carries [PERSONALITY LINE NEEDED: <prompt>] for him.
  Exception: Alex is asked once, before drafting. Editors never flag an open placeholder; when a post has neither a line nor a placeholder, flag it once for the post, not per variant.
  Pass: [PERSONALITY LINE NEEDED: what made you laugh during the demo?]
  Fail: A model-written joke standing in for his.
  Scope: all · block · enforced by alex · source: Voice v2 personality floor, 28 Sep 2026
- **FMT-20** (tier 4, edit): A shipped build becomes a 30-Second Demo post (show it doing the thing, then what it did not do), and an Over-Engineered post if it failed interestingly.
  Pass: Screen plus camera: the triage agent sorts 40 tickets, then misroutes one.
  Fail: A build announcement with no demo.
  Scope: build · advise · enforced by editor · source: Voice v2, 28 Sep 2026
- **FMT-21** (tier 4, edit): A carousel has three to five slides that each add information the post text does not carry; on a day post the last slide is the day's other events; full spec in content-patterns/visual-briefs.md.
  Pass: A three-slide before-and-after of the eval budget.
  Fail: Quote cards re-printing lines from the post.
  Scope: carousel · block · enforced by editor · source: Visual brief rulings, 26 May and 9 Nov 2026

### Tier 5: Voice
- **VOX-01** (tier 5, edit): The first line is a pattern break (a number with its baseline, a quote, a confession, a joke, a scene) that could not open any other post.
  Pass: "Their lead engineer spent 4 of 6 weeks on test sets. The agent took two."
  Fail: "Tonight in NYC AI...", "Excited to...", "I wrote...", "Datadog just launched..."
  Scope: linkedin, x · advise · enforced by editor · source: Opener rule, voice v2
- **VOX-02** (tier 5, edit): The hook and the reason to expand land in roughly the first 140 characters, the mobile fold (a third-party estimate, so treat it as guidance).
  Pass: The surprising number sits in line 1.
  Fail: Two lines of scene-setting before anything specific.
  Scope: linkedin · advise · enforced by editor · source: Character budget; council 2 Dec 2026 (soft guidance)
- **VOX-03** (tier 5, edit): The subject leads and Alex narrates: cut "I" when it credentials or brags, keep it when it reacts.
  Pass: I did not believe this until I checked the slide.
  Fail: My pipeline researched this in four minutes.
  Scope: all · advise · enforced by editor · source: Voice v2, 28 Sep 2026
- **VOX-04** (tier 5, edit): Keep the witness: do not scrub first-hand presence or rewrite what Alex saw as "people are saying".
  Exception: Livestream posts (FMT-11).
  Pass: I watched three teams demo the same failure.
  Fail: Teams are reportedly hitting the same failure.
  Scope: all · advise · enforced by editor · source: YED-103 audience-first, 21 Aug 2026
- **VOX-05** (tier 5, edit): When the call is Alex's and the evidence supports it, state it plainly without false modesty; his own analysis gets no hedges (speakers keep theirs, FID-02).
  Exception: Predictions about what an event will contain are framed as a hypothesis (VOX-06).
  Pass: Eval budgets decided who shipped.
  Fail: Just my take, and I could be wrong, but arguably eval budgets mattered.
  Scope: all · advise · enforced by editor · source: YED-103; council 2 Dec 2026
- **VOX-06** (tier 5, edit): Frame expectations about what an event will contain as a hypothesis ("I expected", "the question I brought in"), never as a prediction Alex claims to have made.
  Pass: The question I'm bringing in: who owns evals?
  Fail: I predicted this panel would be about evals.
  Scope: day-post, pre-event, past-present · advise · enforced by editor · source: Predictions vs stances, 26 May 2026
- **VOX-07** (tier 5, edit): End on Alex's call in one line, a specific ask, or a laugh, never on a credential, deference, a generic question or "I'll share what I hear"; roundups and pre-event posts close without a verdict (FMT-17).
  Exception: An optional Snack Index line closes a Room #N recap, affectionate toward the hosts.
  Pass: Tell me what your room said.
  Fail: I'll share what I hear. / I've been doing this since 2014.
  Scope: linkedin · advise · enforced by editor · source: Voice v2; north-star close retired 2 Dec 2026
- **VOX-08** (tier 5, flag): One thesis per post, with enough support translated from the research to hand a non-attendee something specific; a hook plus names plus a question is a failure.
  Exception: A short photo or demo dispatch can carry its thesis in a few lines.
  Pass: One claim about eval budgets, three supporting specifics from the room.
  Fail: A hook, four names and "Thoughts?" with the research left in the brief.
  Scope: all · block · enforced by editor · source: Substance floor, YED-103; Alex, 2 Dec 2026 (no fixed counts)
- **VOX-09** (tier 5, edit): Humor punches up or in (hype, decks, LinkedIn itself, the pipeline), never down (anyone junior, attendees, a speaker's product, other job seekers); no puns in hooks, "haha", 😂 or a joke in line one on a serious topic.
  Exception: Affectionate hype about a named person.
  Pass: 0 comments, 1 save, and the save was me.
  Fail: A joke about a founder's demo crashing.
  Scope: all · block · enforced by editor · source: Voice v2 humor, 28 Sep 2026
- **VOX-11** (tier 5, edit): Name every speaker, host, organizer and community person the post is about as Name (Company), woven in where they belong, in plain text (Alex applies @-mentions on LinkedIn; on X, @handles only when verified).
  Pass: Dessa Ferraine (Quillmoor Labs) opened with the eval board.
  Fail: A block of @-mentions at the end, or company names with no people.
  Scope: linkedin, x, hub · advise · enforced by editor · source: Alex, 27 Sep 2026
- **VOX-12** (tier 5, edit): Cut the banned words and constructions: leverage, unlock, synergy, ecosystem, disrupt, game-changer, revolutionary, "I'm excited to announce", thought leader, visionary, jargon stacks, and filler constructions such as "I'm curious to hear your thoughts", "I'd love to hear", "I'm wondering if".
  Exception: Inside a direct quote or a proper name; the word "curious" attached to a specific question is fine.
  Pass: I'm curious whether eval budgets survive the next downturn.
  Fail: Leveraging an AI-powered ecosystem to unlock synergy.
  Scope: all · advise · enforced by editor · source: Anti-patterns v0.1–v0.9; council 2 Dec 2026 (ban the filler, not the word)
- **VOX-13** (tier 5, edit): Cut the LLM tells listed in this pack when they appear in a model-written span.
  Exception: A span Alex dictated.
  Pass: Eval budgets decided who shipped.
  Fail: It's not about the model. It's about the evals. And that changes everything.
  Scope: all · advise · enforced by editor · source: Council 2 Dec 2026 (all three seats' lists, merged)
- **VOX-14** (tier 5, edit): No empty rhetorical-question hooks; a specific, answerable question can open a post.
  Pass: Who owns the eval budget when the agent ships?
  Fail: Have you ever wondered about AI?
  Scope: linkedin, x · advise · enforced by editor · source: Anti-patterns; council 2 Dec 2026
- **VOX-15** (tier 5, edit): Format for the feed: line breaks for structure, no markdown bold or headers (LinkedIn shows them as symbols), emoji sparing and structural.
  Pass: Short paragraphs separated by blank lines.
  Fail: **Speed:** and **Cost:** label stacks.
  Scope: linkedin, x · advise · enforced by editor · source: Formatting rule; council 2 Dec 2026
- **VOX-16** (tier 5, edit): No accomplishment lists as content, and no long preamble before the point.
  Pass: The point by line 3, after a one-sentence table-set.
  Fail: "This year I did X, Y and Z" with no insight attached.
  Scope: all · advise · enforced by editor · source: Anti-patterns, structural

### Tier 6: Taste (rank only)
- **RANK-01** (tier 6, rank_only): The tone pillars hold together: curious without performing, commercially aware without selling, informed without lecturing, opinionated and open to being wrong, a correspondent with a byline.
  Scope: all · advise · enforced by ranker · source: Voice pillars; voice v2
- **RANK-02** (tier 6, rank_only): The expert-pause test: the post holds one observation or question that would make an expert stop and engage.
  Scope: all · advise · enforced by ranker · source: Quality bar
- **RANK-03** (tier 6, rank_only): Resonance means someone outside the room used something specific Alex surfaced, which is different from default engagement.
  Scope: all · advise · enforced by ranker · source: Anti-Goodhart floor
- **RANK-04** (tier 6, rank_only): Self-disclosure ramps gradually: point of view in the analysis first, deeper personal disclosure over time.
  Scope: all · advise · enforced by ranker · source: Alex, 21 Oct 2026

### LLM tells (VOX-13)
- Contrast frames: "it's not X, it's Y", "not just X, but Y", "less X, more Y".
- Colon reveals and signposts: "Here's why that matters:", "The real takeaway:", "The result:", "The quiet tension:", "The uncomfortable truth:", "In short:".
- Aphoristic or staccato closers: "And that changes everything.", "That's the whole game.", "Read that again.", a one-line moral at the end.
- Padded triplets: turning two real observations into a list of three for rhythm.
- Em-dash asides and em-dash cascades.
- Filler intensifiers and markers: "quietly", "the real story", "worth noting", "here's the thing", "delve", "in today's landscape".
- Bold-label bullet stacks ("**Speed:** ..."); LinkedIn does not render bold anyway.
- Closing on a question to the reader when the format calls for a verdict or a specific ask.
- Unsourced qualifiers: "latest", "leading", "first-ever", "industry-standard".
- Balance padding: "of course, it depends on the org" appended to an earned stance.
- Arguably-hedging Alex's own analysis ("arguably", "it could be said").
- Synthetic witness lines: "the room went quiet", "I laughed", "heads nodded" without dictation behind them.
- Every paragraph opening the same way; uniform paragraph lengths; checklist posts that satisfy every rule and all come out the same shape.
- Generic hype: "brilliant talk", "incredible work" with no specific fact attached.
- Explaining down to a reader who already knows the term (variants A and B).

### Editor contract
- Zero edits is a valid return. Leave a working line alone even if you would write it differently.
- Every edit and every flag cites one rule ID from this pack. The ID must exist, be active, and apply to this post's format and channel. A rank_only rule never justifies an edit.
- Name the concrete failure in the original span. A valid rule ID is evidence of scope, not proof that your replacement is better.
- Quotes, figures, names and attributions change only with evidence: cite the ledger entry or source excerpt that shows the draft is wrong. Without evidence, flag instead.
- Never invent anything: no quote, name, number, baseline, source, reaction, joke or personality line. If one is missing, flag it, or mark [PERSONALITY LINE NEEDED] for Alex.
- Spans Alex dictated are protected. A model tell inside a span Alex dictated stays; the same phrasing in a model-written span is an edit.
- Keep every speaker hedge attached to its claim while you tighten.
- Cut and reword freely within these limits; adding a fact goes through fact_requests, which Claude source-checks.
- Write CONFLICT only for a same-tier, same-scope collision, and do not resolve it yourself.

### Retired IDs (never reused)
- VOX-10: If the whole post is predictable from its first line, restructure around one pattern break (a cold open, an unexpected number, a reversal, a confession).
<!-- GENERATED:END -->
