# The Cold Outbound Field Manual

*A synthesis of 10 videos (playlist PLWb1WWxobZQ8), mapped onto the GTM engineer learning track and read through the lens of a full-stack enterprise GTM professional.*

Compiled 20 Dec 2026. Study notes; derived summary of public videos, transcripts not included.

---

## How to read this

**Who is speaking.** Nine of the ten videos are Eric Nowoslawski, founder of Growth Engine X (also known as Cold Outbound, coldoutbound.com). Eric was an early Clay contractor in 2023, describes his agency as Clay's largest user, and says it sends roughly 8 million cold emails a month for about 50 customers. Video 9 is a masterclass that Alex Hormozi (Acquisition.com) gave to Eric, Enzo and Instantly's founders.

**Bias to discount.** Eric sells cold-email services and is or was affiliated with Clay. Several videos promote Clay features, a free Clay template and his own agency, and Video 3 discloses free access to one data vendor. His results (positive replies a day, reply rates, CAC drops) are self-reported, with no do-nothing baseline. Treat every number as a practitioner's anecdote, not a benchmark.

**Caption caveat.** These are YouTube auto-captions, so vendor names are sometimes garbled. Where the spelling is uncertain it is marked *[sp?]*. Prices are as stated in late 2026 and will drift.

**Structure.**
- **Part I:** the master model, the one frame everything else hangs on.
- **Part II:** the playbook by discipline (infrastructure, list, signals, offer, copy, testing, AI-native operations, sales handoff). Each chapter closes with *Where it lives in the track* and *Enterprise lens*.
- **Part III:** the crosswalk. Every element mapped to a Clay University course or certification step, to the FDE layers, and to the skills and agents already in your stack.
- **Part IV:** video-by-video notes.
- Transcripts are not stored in this repo (third-party content); each video is linked in Part IV.

---

# Part I — The master model

## 1. The three-bucket diagnosis (Video 4)

Every cold-email result traces back to one of three things, and you diagnose them in this order:

1. **Infrastructure:** how the email is sent (domains, inboxes, warm-up, deliverability).
2. **List:** who receives it (sourcing, filtering, segmenting).
3. **Offer:** what you say (campaign strategy, offer, copy).

> "Email deliverability and list building is very much a hard science… everything that you need to be working on is framing your offer."

The rule: check that the inboxes are healthy and the list is right, and then put all your effort into the offer. Most people skip straight to rewriting copy while the real cause is a dead inbox or a bad list.

**Hormozi's ordering (Video 9) agrees:** the list is still king. "If you hit a terrible list it doesn't matter how good everything else is." His biggest response-rate breakthrough was the lead magnet, but the list comes before anything else.

## 2. Work on the top of the funnel first (Video 9)

Hormozi's constraint rule: imagine adding the same fixed percentage to every stage of the funnel, then work on the stage where that produces the biggest absolute gain. For outbound, that is almost always the response rate. Going from 1% to 3% triples the throughput of everything after it.

## 3. Campaigns work fast or not at all (Video 4)

- Don't judge a campaign before **1,000 sends**.
- 1,000 sends with **zero** positive replies: kill it.
- 1,000 sends with **one or more** positive replies: scale to **3,000** before you decide.
- "Outbound takes 12 months" is true of the whole revenue motion: booking, no-shows, sales process. It is not true of positive replies, which should come quickly. If they don't, change the offer radically.

---

# Part II — The playbook

## Chapter 1. Sending infrastructure and deliverability

### 1.1 The five-level inbox health check (Video 4)

Most people stop at level 2. Eric says levels 4 and 5 are where his edge is.

| Level | Test | Kill rule |
|---|---|---|
| 1 | **Warm-up reputation score** (in Instantly or Smartlead) | Suspicious below 99–100%. Pull the inbox automatically at about 92%. |
| 2 | **Seed-inbox placement test:** send to vendor-controlled seed inboxes and read inbox-vs-spam placement | Directional only. Seed inboxes have never marked anything as spam, so they don't behave like humans. |
| 3 | **Real reply rate per inbox and domain:** an automated Friday job compares this week with two weeks ago | **≥100 sends and under 1% reply rate → cancel it and remove it** |
| 4 | **Auto-responder seed list:** harvest the "this inbox is no longer monitored" auto-replies from every campaign into your own seed list (Eric has about 10,000). Send to them and count the bounce-backs. | You should get about an 80% auto-response rate; **kill the inbox below 60%** |
| 5 | **Real positive behaviour:** run a naturally high-response campaign from the same inboxes (candidate sourcing, partnership outreach). This builds genuine positive engagement and gives you a known-good baseline. | When the "always works" campaign drops on an inbox, that inbox is sick |

### 1.2 Capacity and insurance
- **Send about 30 emails per inbox per day.** For 3,000 a day you need about 100 active inboxes.
- **Hold about 50% extra capacity as warming "insurance" inboxes** (50 for every 100 active). When an active inbox fails, cancel it and promote one from insurance, so you never stop sending.
- **Hypertide's free domain warm-up (beta):** the vendor warms domains for free. You start Google Workspace billing only when you promote one, and it goes live in 24–48 hours. This replaces the cost of the insurance pool. Vendor feature, as reported.

### 1.3 Domains
- **Never send cold email from your main domain.** Losing email on your core domain is a much bigger risk than a lookalike domain looking slightly odd.
- **Domain forwarding** (go.company.com → company.com): some blacklist providers have started flagging it. Eric says Google states it ignores third-party blacklists. Optional mitigation: point sending domains at a cheap microsite (Claude Code plus Railway) instead of forwarding.

### 1.4 Monitoring and alarms
- Spam tests daily, reply rates weekly, auto-responder test on Saturdays, a high-response campaign always running.
- **Sudden-drop alarm:** if a domain falls from, say, 1.5% to 0.2%, investigate the same day. The usual causes are (a) **a spam trap was hit** (check yesterday's sends with a premium verifier and pull the domain) or (b) **content fingerprinting**.
- **Spintax** fights fingerprinting. Use **word-level** spintax: tell the model "word-level spintax" or it will only swap one word. Spin the greetings, transitions, **signature and unsubscribe line** too. Eric's anecdote: one campaign went from 0.3% to 1.2% reply rate the same day spintax was added.
- **Automate all of it** with Claude Code or Codex skills and scheduled jobs. Eric literally suggests pasting the transcript into Claude and asking how to automate these checks.

**Where it lives in the track:** Clay University · *Email Sequencer* (sending and sequencing) · *Automated Outbound* · Outbound certification, **Build** step. FDE layer 8, *Evals and observability* (health metrics, alarms, kill rules).
**Enterprise lens:** an enterprise seller rarely runs the inbox fleet, but knowing the kill rules lets you audit an SDR org or an agency. Ask a vendor "what is your level-3 kill rule and your insurance ratio?" Deliverability is also a governance topic at enterprise customers (DMARC, brand risk), so speak to it as risk management.

---

## Chapter 2. List building and sourcing

### 2.1 Start from where the buyer shows up (Videos 4, 5, 8)

Work backwards: where does this buyer leave a footprint?

| Source family | When to use it | Tools named | Pros | Cons |
|---|---|---|---|---|
| **LinkedIn-based databases** | SaaS, finance, professional services: about 80% of lists | Clay, Prospeo *[sp? "Prospect.io/Prospector"]*, Blitz API, a Sales Navigator scraper (HarvestAPI on Apify) | High fidelity; people have a reason to keep their titles current | Stale at scale; no private profiles; **industry is self-reported** (a banking SaaS company tags itself "banking") |
| **Lookalike tools** | Niche categories with no LinkedIn industry (fintech, "peptide manufacturers") | Ocean.io, DiscoLike (indexes every HTTPS site, not just LinkedIn) | Fast, good for niches | The tool can't tell *why* you gave it an example: Clay as a SaaS company? PLG? a data platform? You must add and exclude keywords and review by hand |
| **Google Maps** | Local businesses (roofers, HVAC, gyms, restaurants) | scraper.tech, a RapidAPI Maps scraper (about $100/mo for 3M requests), OpenMap, D7 Lead Finder | Easy, cheap, great for SMB | Hard to find the contact or owner; **always clean the output** (airports and churches show up in "roofing") |
| **Custom scraping** | Directories, associations, chambers of commerce, government data, boards | Claude Code, Codex, Cursor; the Instant Data Scraper Chrome extension | "Hidden gold": few competitors email these people | You have to find the directory; manual setup; small lists (you may need about 8 directories for a month of volume) |
| **AI agents / AI search** | Ultra-niche TAMs that live on no platform | Exa, Parallel (entity search about $5 per 1,000), Manus | Finds what nothing else can | Most expensive. Pair with a coding agent that keeps searching **and watches a budget cap** |

### 2.2 The company waterfall (Videos 3, 5, 6)

**Start with the highest-fidelity data, clean it with AI, and only then fill the gaps with expensive AI search.**

1. Pull the LinkedIn-based or Maps-based universe.
2. Clean it with cheap AI (homepage text plus a small model).
3. Fill the gaps with AI search tools (Exa, Parallel, Ocean, DiscoLike) for companies that have a website but aren't on LinkedIn or Maps.

### 2.3 The fan-out-then-judge list builder (Video 3; open-sourced by Eric as a Claude skill)

The core insight: **self-reported industries are wrong**, so don't filter narrowly. Pull everything that could possibly fit, then let a cheap model judge.

1. **Seed** from the customer's do-not-contact list (closed-won, closed-lost, open pipeline): these are proven fits.
2. **Profile the seeds:** which industries they self-tag, which keywords vendors attach to them (Prospeo API).
3. **Expand with lookalikes:** Prospeo lookalike, Exa "find similar", Parallel entity search.
4. **Pull the whole universe:** any industry that appeared even once, any keyword that matched even once (for example "peptide", "CDMO", "GLP-1 manufacturing"). Restrict by headcount and geography.
5. **Merge** into one database.
6. **Judge** every row with a very cheap model (GPT-5 Nano via the batch API).
7. **Homepage audit** of the survivors, then a **scorecard gate** against the ICP definition.
8. **Enrich** what's left.

Eric's result: about 55,000 candidates → 70 verified peptide manufacturers. Trusting the vendor's filter alone would have given 32. He estimates about 85% TAM coverage. The demo figures are his own and unverified.

### 2.4 Contact finding beyond LinkedIn (Video 5)
- Old options: LinkedIn, or a generic email scraped from the website.
- New option: AI search (Exa, Parallel) plus Google-style lookups (OpenWeb Ninja) to name the owner of a small business that has no LinkedIn presence.

### 2.5 Email finding economics (Video 4)
- About **60–70% of emails can be guessed**: try the common permutations (first@, first.last@, flast@, and so on) and check them with a cheap verifier that handles catch-all domains (LeadMagic). That costs about 6 verification credits.
- Pay a finder (LeadMagic finder, Prospeo, and similar) **only for the remaining ~30%**: unusual formats or catch-all domains.
- **Price benchmark:** if you pay more than about **2¢ per contact including company data**, you're overpaying. Company data is "basically free": People Data Labs publishes a free LinkedIn company dataset, and Maps scraping is cheap.

### 2.6 Choosing a vendor without guessing (Video 4)
- **The Sales Navigator ground-truth test:** have an AI build a Sales Navigator search URL for the niche, scrape it live (HarvestAPI, about $0.004 a lookup), then compare each vendor's coverage against that live list. Every vendor ultimately draws on LinkedIn, so the live scrape is the yardstick.
- **Buy each vendor for one job.** Eric's stack: Blitz API (closest to LinkedIn, plus unlimited job data), Prospeo (best out-of-the-box company filters), Quick and Rich *[sp?]* (local businesses and website-directory contacts not on LinkedIn), GetLead(s) *[sp?]* (bulk download plus mobile numbers). Test whether three vendors get you 90% coverage before you buy a fifth.

### 2.7 The data-market inflection (Video 3)
Unlimited-data vendors (about $500/mo flat for some) mean you may not need an all-in-one database. Eric cancelled Apollo **mainly on price**. Apollo still fits non-technical sales teams that want activity tracking and sequencing in one place.

**Where it lives in the track:** Clay University · *TAM Sourcing* · *Audiences* · *Limitless Research* · *CRM Enrichment* · *Clay 101*; Outbound certification, **Brief** and **Build** steps. FDE layer 5, *Data and retrieval* (waterfalls, dedup, entity resolution), and layer 4, *Inference and serving* (batch API, cheap models).
**Enterprise lens:** enterprise TAMs are finite named accounts, so the work moves from *finding* companies to *mapping buying committees* inside known ones. The fan-out-then-judge pattern still applies to account *segmentation* (a "bank with a wealth-management arm" is not a LinkedIn industry). The do-not-contact seed list is just your CRM's closed-won set: the same move as an ICP built from closed-won analysis.

---

## Chapter 3. Signals and triggers

### 3.1 How to score any signal (Video 7)
Three criteria:
- **Effectiveness:** does finding it actually mean they need to buy?
- **Accessibility:** is the data cheap and easy to get?
- **Scalability:** how many companies qualify each day?

### 3.2 Eric's tier list (Video 7)

| Tier | Signal | How to use it |
|---|---|---|
| **S** | **Custom trigger:** the moment specific to *your* business (a new negative Google review for a reputation-management firm; satellite imagery of cracked parking lots for a paving company, credited to Jordan Crawford) | Build it yourself; it's proprietary intelligence. "Nothing beats custom triggers." |
| **S** | **New in role** | Tried and true; every platform has it; constantly refreshing |
| **S** | **Lookalike companies of your case studies** | "I ran outbound for Clay. You compete with Clay. Want the same?" |
| **A** | **General growth** (headcount +1% in 6 months, web traffic, followers, job posting) | **Filter, don't mention.** Eric's first list for a new customer is often just "headcount grew 1% or more in 6 months". |
| **A** | **Competitor movements** (site, ads, landing pages, UGC) | Everyone wants to hear what competitors are doing (a newsletter-service campaign got Anthropic to reply by mentioning OpenAI) |
| **A** | **Customer complaints** (theirs or competitors', on G2, Trustpilot, Google) | Connect the complaint to your fix. Don't gloat. |
| **A** | **Job *description* mining** (not the job post) | Mine the JD for the problems and activities they need done ("ABM", "cold calling") and for tech they use that you integrate with or displace |
| **A** | **Tech stack** (BuiltWith, Wappalyzer, JDs) | Displace, integrate, **or filter for sophistication** (a Triblio or Clearbit install says a lot about the motion) |
| **A** | **Website visitors** (de-anonymized) | **Never say you saw them on your site.** Score them like any cold lead; drop anyone you wouldn't otherwise email (the "CEO's wife" incident) |
| **A** | **Social activity** (posts, engagement, competitor follows) | Use as a filter; never mention it |
| **B** | Department growth | Accessible and scalable, weakly predictive |
| **B** | Marketing-channel intelligence (ads volume, posting cadence) | A proxy for "trying to grow" |
| **B** | Lawsuits and compliance | Let time pass; don't be predatory |
| **C** | Pricing change (of a competitor) | Great email when you can find their customers, but a one-off |
| **C** | **Funding** | **Banned from the copy** at Eric's agency ("congrats on the raise"). Filter only. |
| **C** | Search-visibility gaps | S-tier only for SEO or AEO sellers |
| **D** | M&A / PE activity | Low coverage, unstructured data; acquirer says "we've solved it", target says "they decide now" |
| **D** | Layoffs / cost-cutting | "If they lay people off… they're not buying anything." |
| **D** | Product launch | Timing is always late; what you want is *pre*-launch, which you can't see |

### 3.3 Two meta-rules
1. **Filter with signals more often than you mention them.** Funding, growth, social activity and website visits are filters; the copy stays about the prospect's problem.
2. **Smaller, sharper micro-campaigns** have the highest reply rates (Video 2's live Reddit-thread signal). Run them *alongside* a volume baseline campaign; they don't replace it.

**Where it lives in the track:** Clay University · *Signals & ABM* · *AI-Powered GTM Automation* (Claygent for custom signals) · *How to Use HG Insights in Clay* (tech-install signals); Outbound and Inbound certifications, **Build** step (website-visitor workflows sit in *Automated Inbound*).
**Enterprise lens:** at enterprise scale a signal informs *account prioritization and timing* across a buying committee; it is not the hook of one email. The A/S tiers map directly onto your enterprise triggers: new exec in role, tech-stack displacement, job-description mining for strategic initiatives, competitor moves. M&A is D-tier for SMB cold email, but for a strategic enterprise seller post-merger integration can be a real initiative, so don't import the D grade without thinking.

---

## Chapter 4. The offer

### 4.1 Five pillars of a cold-traffic offer (Videos 1, 4; Eric's two versions merged)
The more pillars you stack, the better:
1. **Make-money offer.** If it's save-time or save-money, it has to be a *categorical* change (80–90%). Nobody moves on email for 10%.
2. **Precise targeting with data:** relevant signals (only the restaurants whose Google Maps photos show bad parking lots).
3. **Highly relevant case study:** "a credit union with a wealth-management division", not "a bank".
4. **An easy, low-commitment next step.** The dental example: free sample instead of a demo; reported CAC of $40 against $300 on Facebook form fills.
5. **A new mechanism:** something they can't Google or ask ChatGPT. Reframe bookkeeping as tax strategy: "the IRS sent one return to 20 firms and got 19 different strategies back".

### 4.2 Three components of a great cold email (Video 10)
Can be used alone or stacked:
1. **Problem sniffing:** public evidence that *this* company has *this* problem, which you can fix. (A G2 one-star review complaining about the CSV import → pitch a CSV-import tool.)
2. **Extremely relevant social proof:** the case study of a near-twin company. "Outrunning the bear": you only need to beat the other emails in their inbox.
3. **A lead magnet so good they can't say no:** the catch-all for everyone who can't do 1 or 2.

Plus a "part 4": **brand.** Prospects look you up. Eric had a prospect chase *him* months after a campaign because of his content.

### 4.3 Lead-magnet design (Videos 1, 9, 10)
- **Value test (Hormozi):** "Something your competitors charge for that you give away for free." Information lead magnets (webinars, "normally $2,497" courses) are overdone and read as fluff.
- **Best type (Hormozi):** **give away a portion of the service** that solves a specific problem ("let me speed up your load times; you'll see the conversion lift; want to keep it?").
- **Where to find it:** list the hundred little things you do in onboarding. Peel off the one that is high-value and fast, and operationalize it. You'd do it during onboarding anyway.
- **Value-vs-effort map (Video 10):** aim for *high value to them, low effort for you*. Get there through **your economies of scale** (Eric already pays for unlimited data, so 5,000 ICP leads costs him nothing) and **your insight** (a workflow that's hard for them is copy-paste for you).
- **Eric's own lead magnets:** 5,000 free ICP leads; lookalike lists of your best case-study customers; a free automated Clearbit-visitor campaign; a free job-change-tracking workflow (a UserGems-style play). Each is something the market charges for.
- **Rule 1: tie the lead magnet to a call (Video 1).** The B2B chocolate company: "can I send you a gift card?" got replies and zero meetings. "On a call I can show you the platform by sending you chocolate" got fewer replies, and nearly all of them booked.
- **Rule 2: test the message before you build the magnet (Video 1).** Teams have spent two engineering weeks on a magnet nobody wanted. If people bite, say it takes 3–4 days, build it, then automate it.
- **Operationalize it (Hormozi):** a Loom-audit CTA beat a book-a-call CTA about 4:1 for one client (reported by a host). Templatize it, write the SOP, and at scale give delivery to a separate team ("one guy just makes Looms all day").
- **Enterprise version (Hormozi, on a $5M, 9-month cycle):** find the one step common to every customer engagement. Give away a vanilla, white-label **80%** version. To convince a skeptical client, run a side-by-side ("my way at no cost; if it wins, we switch").

### 4.4 The gauntlet: testing the offer (Video 1)
Write 3–5 variations of the offer, the problem and the solution, and run them through three buckets in order. **Stop at the first bucket that books meetings.**

1. **Bucket 1, the direct ask:** "We help [type] achieve [goal] in [time] without [risk]. Want to meet?"
2. **Bucket 2, a lead magnet tied to a call.** Follow both rules above.
3. **Bucket 3, pay for the meeting:** randomly add a $50, $100 or $200 gift card. This sizes the cost of a meeting and diagnoses the offer: **if a one-sentence email offering $100 for a call still gets no yes, you have an offer problem.** Try new lists, copy and magnets before committing to bucket 3.

Format: a one- or two-sentence email isolates the reaction to the value proposition (people read it in the notification preview). The 3–4 sentence, under-80-word version also works but is noisier to interpret.

**Where it lives in the track:** Clay University · *Automated Outbound* · Outbound certification, **Brief** step (offer and ICP) and **Interview** step (defending the strategy). FDE layer 10, *Product, GTM and market*.
**Enterprise lens:** this is the Challenger "commercial teaching" muscle in a different shape. Pillar 5 (new mechanism) *is* the reframe; pillar 3 (near-twin case study) is the tailored proof; the 80% white-label give is a pilot or proof-of-value. The gauntlet is the outbound version of testing a value hypothesis before committing a POC budget.

---

## Chapter 5. Copy and personalization

- **Personalization = what you'd say after 10 minutes of real research.** Never "loved your website" or "saw you've been CEO for 2 years" (Video 4).
- **Don't criticize their brand.** "Your website stinks" emails backfire. Prefer evidence that's neutral or positive. Eric preferred Fable's version (a Reddit thread *asking about* the brand with no answer from them, while competitors get mentioned) over Opus's version (a customer *complaining*) (Video 2).
- **One-to-one must look one-to-one (Hormozi).** "The best way to get someone to ignore one-to-one communication is to make it look like one-to-many." Don't port ad copy into email: a nightclub and a library call for different clothes.
- **Use exact numbers, not ranges (Hormozi's roast):** "our average gym signs up 17.3 members in the first 30 days", not "20–30 members".
- **The open-hook voicemail (Hormozi):** "Hey, this is John, I'm calling about Burger King [their competitor]. Give me a call back." It probably works in email too.
- **Images aren't automatically bad:** test them. If 40 people see the email and 2 reply, that beats 70 seeing it and none replying (Video 4).
- **Email 1 gets about 99% of positive replies,** except when it doesn't; Eric has one customer where email 2 still wins after the two were swapped (Video 4).
- **Spintax everything** (Chapter 1).

**Where it lives in the track:** *Email Sequencer* · *Automated Outbound* · *AI-Powered GTM Automation* (Claygent-written first lines). Your `cold-email-personalization`, `sequence-architecture` and `copy-frameworks` skills.
**Enterprise lens:** at enterprise, the "10 minutes of research" bar rises to an account plan. The same rule holds: specific evidence and a near-twin proof, never flattery.

---

## Chapter 6. Testing and measurement

- **Always be testing; don't trust gurus, Eric included** (Video 4). Your industry may break his rules.
- **Volume thresholds:** 1,000 and 3,000 sends (Part I).
- **Agentic auto-research loop (Video 5):** a daily or weekly agent reads campaign data (which titles, industries and sizes respond; which messages; what they reply) and sends you a report to spot-check.
- **Claude or Codex as thought partner:** feed it last week's results, sales-call transcripts and contacts, and ask what to try next.
- **Evaluate in control order:** deliverability (levels 1–5 healthy?), then the list (eyeball it; Clay can analyze it), then the offer and copy.

**Where it lives in the track:** FDE layer 8, *Evals and observability* · Clay University · *Automated Outbound*. Your `single-variable-experiments`, `experiment-design-kit`, `ai-evals` skills.
**Enterprise lens:** enterprise volumes are too small for 1,000-send tests, so the testing unit becomes *message-market fit per segment, across a quarter*, with win-rate and stage conversion as the metrics. The diagnostic order (infrastructure, list, offer) still holds.

---

## Chapter 7. The AI-native GTM engineering stack

### 7.1 Six shifts since early 2026 (Video 5)
1. **Company waterfall sourcing:** LinkedIn → Maps → AI search, orchestrated by a coding agent.
2. **Contact waterfall:** beyond LinkedIn and generic website emails, using AI search and SERP APIs.
3. **Agentic cron jobs:** scheduled agents that handle edge cases themselves. Examples: "find 5 companies a day hiring their first GTM engineer"; daily reply-rate and bounce checks; Slack alerts.
4. **Goal mode for GTM:** give the agent a goal plus a pass/fail completion criterion ("not done until every database is checked, the CSV compiled and the columns normalized"). Eric's recipe: plan, have the agent ask 10–15 clarifying questions, have it write a pass/fail definition of done, review that, then run.
5. **Auto-research on campaigns** (Chapter 6).
6. **Open-source leverage:** Browser Use Harness (browser automation, for example checking whether a store collects sales tax correctly as a problem-sniffing signal); a local open-weight model (Gemma 4 12B, as stated) for custom variables; an HTML-to-text library instead of paid scrapers; DIY technology detection, since tech detection is just "look in the HTML".

### 7.2 Claude Code + Clay: the division of labour (Video 6)
- **Claude Code does bulk work that is cheap or free and never seen by prospects.** Merge LinkedIn and Maps data, scrape SEC filings and directories, homepage text via HTML-to-text, a local Gemma model for classification (has a "book a demo" CTA? pricing tiers, lowest and highest $/mo, free trial, enterprise tier?), sales and marketing headcount via Blitz API. Store it all in **Supabase**.
- **Clay does everything prospect-facing.** Nightly batch at about 2 AM: Supabase → webhooks → Clay (about a million requests a night, respecting rate limits) → Claygent writes the final-mile line (for example a bottom-of-funnel question a sincere buyer would ask) → QA → Smartlead.
- **Why not vibe-code the whole thing:** "Every time you vibe code an orchestration layer, one, it breaks… or two… an edge case… turns into a mistake in the campaign." You need **observability and human QA on anything prospect-facing.**
- **Example campaign:** 12,000 sends → 37 positive replies (about 0.31%; no baseline given).
- Eric open-sourced a browser-automation repo that builds Clay tables. He expects Clay's native workflow builder to replace it (heard as "terracotta" *[sp?]*).

### 7.3 Model routing (Video 2)
Live test: Fable 5.2, Opus 5.5 and Haiku 5.5 each one-shot a Reddit-marketing (AEO) campaign through the Clay CLI and workflows.
- **Haiku:** wide list (7 industries, 200–5,000 staff), generic news signal. Okay, but not tied to Reddit.
- **Opus:** gated on open social, community, SEO or influencer roles, plus a live complaint thread. Better, but critical in tone. Picked the best-fit titles; validated with ZeroBounce.
- **Fable:** tighter ICP (Reddit in the JD or tech stack), signal-strength scoring, enriched the company before running Claygent, **held** no-signal leads instead of sending them, double email lookup, free LeadMagic validation inside Clay. Strongest copy: an unanswered thread *about* the brand where competitors get recommended.
- **Early results:** about 300 sends per arm; 2 positive replies on the Fable arm. That's a tiny sample: directional at best.
- **Takeaway:** **the frontier model as strategist and planner, a cheaper model as executor** (Clay CLI calls, table building, pushing to the sequencer).

### 7.4 Cost hacks
- Batch-API nano models for classification.
- Rent a GPU (vast.ai) once AI spend passes about $2,000/mo.
- Local open-weight models for per-row variables.
- The Clay Audiences plan includes unlimited search, so filtering costs no credits (vendor claim).

**Where it lives in the track:** Clay University · *Clay MCP for Ops* · *Clay MCP for Reps* · *Functions* · *Clay in ChatGPT* · *AI-Powered GTM Automation* · *Audiences*. FDE layers 7 (*Agents and orchestration*: goal mode, cron agents, planner/executor routing), 4 (*Inference and serving*: local Gemma, batch APIs, GPU rental), 5 (*Data and retrieval*: Supabase as staging store), 8 (*Evals and observability*: QA gates on prospect-facing output) and 9 (*Safety*: the human gate).
**Enterprise lens:** this chapter is the GTM-engineer job description, and the clearest overlap with your own Empire State architecture: cheap bulk work outside the customer path, a gated and reviewed path for anything external, Supabase as the store, planner/executor model routing. You can talk about this from experience, not theory.

---

## Chapter 8. After the positive reply: lead nurture and the sales team (Video 9)

### 8.1 Four pillars of lead nurture (Hormozi; from Alan, an Acquisition.com portfolio company running about 4,000 appointments a day, analyzed by an ML specialist)
1. **Availability:** by far the biggest driver of throughput. Offer more days out and more hours a day. **Offer 15-minute slot increments even for 60-minute calls**, because the meeting is perceived as shorter. More days out lowers the individual show rate but raises total shows. That's a trade-off between rep utilization and funnel throughput.
2. **Speed to contact:** both on opt-in and *throughout* the back-and-forth.
3. **Volume of follow-up:** about 3 touches a day over 5 days at minimum; double-dial plus text.
4. **Personalization, including channel:** reach them everywhere (SMS, DMs, email), then **move the conversation to whichever channel they answer on.** Use a unified inbox. ("I wouldn't respond to my own mother on email.")

Show rate on Acquisition.com calls is reportedly **100% even two weeks out**, because value was delivered before the call.

### 8.2 Building the sales team
- **When the founder steps back from selling:** around 4–5 reps. Promote a sales *lead* to *manager* only if they like developing people. Natural "killers" usually make terrible managers.
- **Hiring from outside:** match the **type of sale** (transactional vs. six-month SaaS) before the industry.
- **"Script is God":** reward script adherence as much as outcomes, or more. Don't pay commission on off-script closes, because they create false positives and bad habits. Change the script as a team and split-test it.
- **The manager's job is enforcing standards;** team culture is the manager's responsibility.

### 8.3 Strategy notes
- **Customer selection is the biggest lever:** PE deal-sourcing beats SMB SEO over a 36-month horizon, even with an 18-month wait for the first dollar.
- **Core Four:** you can probably reach seven or eight figures on one channel. Content plus cold outreach, and content plus paid, combine well.
- **Brand matters more in a low-trust environment.**
- **Splitting co-founder equity:** complementary skills (product/delivery, operations/leadership, marketing/sales), minimal overlap, alignment on ambition decided up front.

**Where it lives in the track:** Clay University · *Automated Inbound* (speed to lead, routing) · Inbound certification, **Build** step. Your `building-sales-team`, `sales-compensation`, `winning-by-design-sales-excellence-framework` skills.
**Enterprise lens:** the nurture pillars are a velocity-motion playbook, but *availability* and *channel preference* carry over to enterprise exec scheduling (EA-friendly slots, multi-threading). "Script is God" translates to a message-discipline and talk-track standard for an enterprise team: MEDDPICC as the script for qualification.

---

# Part III — The crosswalk

## A. Clay University course map (the live GTM track)

| Clay University course | What this playlist adds | Chapters |
|---|---|---|
| Clay 101 | The three-bucket diagnosis; Clay as the prospect-facing control layer | I.1, 7.2 |
| TAM Sourcing | Five list-source families; company waterfall; fan-out-then-judge; Sales Nav ground-truth vendor test | 2.1–2.6 |
| Audiences | Unlimited-search filtering; growth signals as filters; the 1%-headcount-growth first list | 2.2, 3.2 |
| Limitless Research | Claygent problem-sniffing; JD mining; custom triggers; homepage-plus-small-model classification | 3.2, 4.2, 7.2 |
| Signals & ABM | Signal scoring rubric; the S–D tier list; filter-don't-mention; micro-campaigns | 3 |
| CRM Enrichment | Email permutation-first waterfall; 2¢/contact benchmark; buy each vendor for one job | 2.5–2.6 |
| How to Use HG Insights in Clay | Tech-stack signals: displace, integrate, sophistication filter | 3.2 |
| AI-Powered GTM Automation | Claygent final-mile lines; model routing; agentic cron jobs | 7 |
| Automated Outbound | Gauntlet; five pillars; three components; 1k/3k thresholds | I.3, 4, 6 |
| Email Sequencer | Spintax; signature and unsubscribe variation; inbox health and kill rules | 1, 5 |
| Automated Inbound | Website-visitor rules; speed to lead; four nurture pillars | 3.2, 8.1 |
| Functions | Reusable enrichment logic (the permutation email finder, the scorecard gate) | 2.3, 2.5 |
| Clay MCP for Ops / Clay MCP for Reps / Clay in ChatGPT | Claude Code + Clay CLI/MCP orchestration; goal mode | 7.1–7.3 |
| Clay Ads | Cross-channel copy is different ("nightclub vs library") | 5 |
| Legacy Clay 001 | (no new content) | — |

**Certification tracks** (steps: brief → build → submit → interview; order Outbound → Inbound → Ads):
- **Outbound:** *Brief* = three-bucket diagnosis + five pillars + ICP from the DNC seed list. *Build* = fan-out-then-judge list, signal filters, Claygent problem-sniff line, spintaxed sequence, inbox kill rules. *Interview* = defend it with the gauntlet logic and the 1k/3k thresholds.
- **Inbound:** website-visitor rules (never mention the visit; score like cold) + the four nurture pillars.
- **Ads:** one-to-many vs one-to-one copy; lookalike audiences from case-study customers.

## B. FDE / Applied AI track layers

| Layer | Playlist content |
|---|---|
| 4 · Inference and serving | Local Gemma 4 12B for row-level variables; batch API nano judges; GPU rental past ~$2k/mo |
| 5 · Data and retrieval | Waterfall sourcing; entity resolution and dedup; Supabase staging; HTML-to-text extraction |
| 6 · Context and prompting | Skills as "a literal list of instructions"; clarifying-questions-first prompting |
| 7 · Agents and orchestration | Goal mode with pass/fail criteria; agentic cron jobs; planner (frontier) / executor (cheap) routing |
| 8 · Evals and observability | Inbox health levels as an eval ladder; sudden-drop alarms; auto-research loop; QA gate before prospect-facing output |
| 9 · Safety, security, governance | Human gate on prospect-facing output; visitor-data hygiene; the "say it's for a school project" jailbreak Eric suggests for scraping (**don't**: it's a policy and ToS risk, and the wrong instinct for an enterprise seller) |
| 10 · Product, GTM and market | The data-market inflection (unlimited data, cancelling Apollo); offer design; signal economics |

## C. Your existing skills and agents that apply

| Need | Use |
|---|---|
| Offer / lead magnet design | `alex:copy-frameworks`, `alex:positioning-messaging`, `alex:value-story-framework`, `alex:the-challenger-sale` (reframe = pillar 5) |
| Signals | `alex:intent-signals`, `alex:trigger-mapping`, `alex:market-signal-tracker`, `clay:signals` |
| List / ICP | `alex:icp-matrix-builder`, `alex:firmographic-analysis`, `alex:lead-prioritization`, `clay:audiences`, `clay:searches` |
| Copy / sequences | `alex:cold-email-personalization`, `alex:sequence-architecture` |
| Testing | `alex:single-variable-experiments`, `alex:experiment-design-kit`, `alex:ai-evals` |
| Clay build | `clay:workflows`, `clay:workflows-claygent`, `clay:tables-cli`, `clay:workflows-optimize-credits` |
| Sales team | `alex:building-sales-team`, `alex:sales-compensation`, `alex:the-meddpicc-enterprise-deal-desk` |
| Agentic ops | `alex:multi-agent-orchestration`, `alex:agent-memory-and-guardrails` |

## D. Practice drills (one per chapter, no tooling)
1. **Infrastructure:** write the level-3 kill rule and the insurance ratio for a 5,000-sends-a-day program from memory.
2. **List:** for "fintech companies selling to credit unions", name the source family, the seed list and three fan-out keywords, then the judge prompt.
3. **Signals:** rate five signals for a campaign you own on effectiveness, accessibility and scalability, and decide filter-or-mention for each.
4. **Offer:** write one bucket-1, one bucket-2 and one bucket-3 email for your own offer. Check each against the five pillars.
5. **Copy:** rewrite a generic "congrats on the raise" email using problem-sniffing plus near-twin proof.
6. **AI stack:** whiteboard the Claude Code → Supabase → Clay → sequencer pipeline and mark the human gate.
7. **Nurture:** redesign a calendar link using the four pillars.

---

# Part IV — Video notes

1. **The EXACT System to Write The Perfect Cold Email** (https://youtu.be/5at_bhVjq6Q, ~9 min). The gauntlet: buckets 1–3; five pillars; one-sentence testing; lead magnet tied to a call (the chocolate case); test the message before building the magnet; gift-card offer diagnosis.
2. **I Made Fable & Opus & Haiku Build The Same Cold Email Campaign** (https://youtu.be/d3V-yys0aK8, ~11 min). Model bake-off through the Clay CLI; planner/executor routing; micro-campaign vs. volume trade-off; don't criticize the brand.
3. **I cancelled Apollo.io and built this Claude skill instead** (https://youtu.be/aq5r3_CMh-s, ~13 min). The data-market inflection; fan-out-then-judge list builder; vendor roles; affiliate disclosures.
4. **Give Me 25 Minutes and I'll Give You 7 Years of Cold Email Advice** (https://youtu.be/H-dot6onaIw, ~25 min). Three buckets; five-level deliverability; insurance inboxes; spintax; Sales Nav ground-truth test; email-permutation economics; 2¢ benchmark; cold-traffic offer; 1k/3k thresholds; always test.
5. **The NEW Way to Generate Leads in 2026** (https://youtu.be/SmCodMPSDlE, ~10 min). Six shifts: company waterfall, contact waterfall, agentic cron, goal mode, auto-research, open source.
6. **Claude Code + Clay.com Destroys Any Marketing Team** (https://youtu.be/m_ypRhwJakw, ~11 min). Division of labour; Supabase staging; local Gemma enrichment; nightly Clay batch; QA on anything prospect-facing; 12k sends → 37 positive replies.
7. **I Ranked the Best Buying Signal in 2026** (https://youtu.be/hxolLxHiydg, ~19 min). Effectiveness, accessibility and scalability rubric; the S–D tier list; filter-don't-mention.
8. **How to Choose the Right Way to Build Any Lead List** (https://youtu.be/PxosIYH8HKI, ~15 min). Five sourcing methods with pros and cons; the lookalike ambiguity problem; custom directories as hidden gold.
9. **$100M Cold Outreach Masterclass with Alex Hormozi, Enzo Carasso, and the Instantly Founders** (https://youtu.be/cU7nYFnQNSA, ~35 min). Open-hook voicemail; one-to-one vs one-to-many; portion-of-service lead magnets; enterprise 80% white-label give; four nurture pillars; script is God; list is king; customer selection; co-founder equity.
10. **Crafting Cold Emails that Get Responses Framework** (https://youtu.be/iNyVpZVDMjs, ~21 min). Define the perfect customer to avoid the worst ones; problem sniffing; extremely relevant social proof; lead magnets on the value-vs-effort map; economies of scale and insight; brand as part 4.

---

## Open questions to verify before you cite anything publicly
- Vendor names marked *[sp?]* (Prospeo vs "Prospect.io/Prospector"; Quick and Rich; GetLead(s); "terracotta").
- Every price (GetLead $500/mo, Parallel $5/1k, HarvestAPI $0.004, RapidAPI Maps $100 for 3M, LeadMagic validation).
- Every performance number (spintax 0.3→1.2%; dental CAC $300→$40; Acquisition.com 100% show rate; 4:1 Loom audit). All are self-reported and have no baseline.
- Per CLAUDE.md, `output-evaluator` source-checks any firm- or person-level claim before it appears in public copy.
