export const meta = {
  name: 'event-research-fanout',
  description: '/event-deep-research Steps 2 + 2.5: four research specialists in parallel, then the synthesizer',
  whenToUse: 'Only from /event-deep-research after Alex approves the triage plan (Step 1.5) and Step 1.7 has run. Read-only: no Notion, HubSpot or spine writes.',
  phases: [
    { title: 'Research', detail: 'mail-only contact lookup, then company, person, topic and signal specialists in parallel; one deeper retry for a thin return' },
    { title: 'Synthesize', detail: 'event-research-synthesizer builds the Scan head and the Evidence Set' },
  ],
}

// Why a workflow: the fan-out was four Agent calls the parent assembled by hand each run.
// Here the dispatch shape is fixed in code, every specialist return is schema-checked, and the Evidence Ledger is
// rendered by code in the one bullet form Step 4.2's parser expects (the 2026-09-27 run where every specialist
// emitted tables and the graph write found 0 admissible rows can't recur). The parent still owns the run
// (invariant 6): it launches this after the triage gate and gets back only the synthesizer's two blocks plus the
// rendered specialist returns. Every agent here is read-only; nothing in this script writes anywhere.
//
// args (built by the parent at Step 2; see the command):
// {
//   event: { name, date },                       // date YYYY-MM-DD
//   verbatim_source: "<the VERBATIM SOURCE block, unedited>",
//   focus: "<Alex's stated focus or ''>",
//   triage_plan: "<the approved triage plan, as text>",
//   prior_pack: "<Step 1.7 Prior-Context Pack, or '' for a first-touch event>",
//   specialists: {
//     company: { entities: "<entity list + triage path per entity, or ''>", prior: "<Companies cards or ''>" },
//     person:  { entities: "...", prior: "<People cards>" },
//     topic:   { entities: "...", prior: "<Topic cards>" },
//     signal:  { entities: "<ALL companies, SKIP included>", prior: "<Graph Signals + Continuity Ledger>" }
//   }
//   contacts: [{ kind: "person"|"company", name, company?, domain? }]   // every Person and Company in the plan, hosts
//                                                                      // and speakers first; [] only when none
//   // Mail-derived lines in any `prior` are withheld from the specialists in code (withholdMail, YED-670).
// }

const A = args || {}
if (!A.event || !A.event.name || !A.verbatim_source || !A.specialists) {
  throw new Error('event-research-fanout: args need event.name, verbatim_source and specialists (see the header)')
}

if (!Array.isArray(A.contacts) || A.contacts.some(c => !c || !['person', 'company'].includes(c.kind) || !String(c.name || '').trim())) {
  throw new Error('event-research-fanout: args.contacts must list every Person and Company in the plan as {kind, name} ([] when there are none)')
}

const CONTACT_SCHEMA = {
  type: 'object',
  properties: {
    gmail_ok: { type: 'boolean', description: 'true only if the Gmail tools were available and every search you ran returned without an error' },
    complete: { type: 'boolean', description: 'true only if every entity was searched, no result page was cut off, and no entity was left undecided' },
    lines: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          entity: { type: 'string', description: 'The name exactly as given' },
          kind: { type: 'string', enum: ['person', 'company'] },
          state: { type: 'string', enum: ['warm', 'open thread', 'cold outbound, no reply', 'cold outbound, replied', 'introduced', 'dormant'] },
          messages: { type: 'integer', description: 'Messages you saw across the counting threads' },
          last_date: { type: 'string', description: 'YYYY-MM-DD of the most recent one' },
        },
        required: ['entity', 'kind', 'state', 'messages', 'last_date'],
        additionalProperties: false,
      },
    },
  },
  required: ['gmail_ok', 'complete', 'lines'],
  additionalProperties: false,
}

const SPECIALISTS = [
  { key: 'company', agentType: 'company-researcher', label: 'company-researcher',
    scope: 'Every Company entity below that needs research (NEW, REFRESH, or FRAME-ONLY).' },
  { key: 'person', agentType: 'person-researcher', label: 'person-researcher',
    scope: 'Every Person entity below that needs research (NEW or REFRESH).' },
  { key: 'topic', agentType: 'topic-landscape-analyst', label: 'topic-landscape-analyst',
    scope: 'Every Topic entity below (NEW, REFRESH, or APPEND-CURRENT-EVENTS-ONLY). Topics never get a full SKIP.' },
  { key: 'signal', agentType: 'competitive-signal-scanner', label: 'competitive-signal-scanner',
    scope: 'ALL companies below, including SKIP ones: market signals from the last 60 days.' },
]

const TIERS = ['web-verified', 'email-signal', 'notion-prior', 'inference']

const SPECIALIST_SCHEMA = {
  type: 'object',
  properties: {
    report: { type: 'string', description: 'Your full prose return per your agent contract: findings per entity, the historical spine (lineage / founding-funding-evolution arc / career arc, with dates), and the mechanism + jargon material for the novice on-ramp. Do NOT put the Evidence Ledger here.' },
    ledger: {
      type: 'array',
      description: 'The Evidence Ledger: one row per specific, recent or contestable claim, for every entity you researched.',
      items: {
        type: 'object',
        properties: {
          entity: { type: 'string', description: 'Exact entity name as given in your entity list' },
          claim: { type: 'string', description: 'The claim in 15 words or fewer: one fact per row, no date (that goes in date) and no publisher name (that goes in source). For web-verified rows, code later fetches url and re-derives the claim and its verbatim quote from the page text (YED-495), so cite the page that states the fact.' },
          tier: { type: 'string', enum: TIERS },
          source: { type: 'string', description: 'Site or source name' },
          url: { type: 'string', description: 'Full URL. Mandatory for web-verified; empty string only for email-signal without a public URL, notion-prior or inference.' },
          date: { type: 'string', description: 'YYYY-MM-DD of the source' },
        },
        required: ['entity', 'claim', 'tier', 'source', 'url', 'date'],
      },
    },
    thin: { type: 'boolean', description: 'true if you could not find enough to cover your entities properly' },
  },
  required: ['report', 'ledger', 'thin'],
}

// YED-498: the Evidence Set is five required fields, one per Deep-Read section. Code joins them under the canonical
// '### <Section>' headings (EVIDENCE_SECTIONS), so deep_read_slices.py can split on exact headings. Free-typed headings
// drifted ('### → Primer/Landscape', 2026-11-22) and every slice silently fell back to the whole set.
const EVIDENCE_SECTIONS = [
  ['frame', 'The Frame', 'a short synthesis pointer: the room, state of the field, why now, what Alex walks out able to discuss'],
  ['primer', 'Primer / Landscape', "every topic's lineage, mechanism, 5-dimension facts and that topic's Evidence Ledger"],
  ['companies', 'Companies', "every company's Value Frame (first), historical spine, developments, headwinds and Evidence Ledger, plus relevant signal-scanner rows"],
  ['people', 'People', "every researched person's career arc, POV, recent activity and Evidence Ledger"],
  ['cross_event', 'Cross-Event Threads', "the Prior-Context Pack's Continuity Ledger and Graph Signals (URL-tagged), plus recurring-entity notes"],
]
const EVIDENCE_EMPTY = '(none researched)'
const SYNTH_SCHEMA = {
  type: 'object',
  properties: {
    scan_head: { type: 'string', description: 'The Scan head, exactly as your contract defines it: Quick Take, People at-a-glance, Questions to ask, Success Signals, Verification Flags.' },
    ...Object.fromEntries(EVIDENCE_SECTIONS.map(([k, title, what]) => [k, { type: 'string',
      description: `Evidence Set, ${title} section: ${what}. URL-carrying; keep every ##### Evidence Ledger — <Entity Name> heading and bullet verbatim. No ### heading of your own. Empty string if nothing was researched for this section.` }])),
  },
  required: ['scan_head', ...EVIDENCE_SECTIONS.map(([k]) => k)],
}
// A '### ' line inside a body is demoted to '#### ' so only code-written headings sit at the split level.
function renderEvidenceSet(s) {
  const clean = body => String(body || '').trim().replace(/^### /gm, '#### ')
  return ['## Evidence Set (for the Deep Read render — do not display to Alex as brief content)', '',
    ...EVIDENCE_SECTIONS.map(([k, title]) => `### ${title}\n${clean(s[k]) || EVIDENCE_EMPTY}\n`)].join('\n')
}

// <mail-withhold>
// YED-670, ADR-21: no mail-derived text reaches an agent that holds web tools. A page such an agent fetches can
// carry instructions, and WebFetch can put anything in its context into a URL.
//
// The mail lookup is its own agent (correspondence-reader: Gmail read tools only) run from this script. Its reply
// goes to contactLines below and nowhere else: not to the parent, the specialists or the synthesizer. contactLines
// keeps checked fields, writes each line itself, and the section is added to the Scan head after synthesis.
//
// withholdMail is the net under that: a Notion page or an earlier brief may mention a thread. It drops any line
// that reads as mail-derived with everything nested under it (deeper indentation, through blank lines), and a
// mail-derived heading with its whole section. test_fanout_mail_withhold.py runs this script with stubbed agents.
const MAIL_LINE = /\bgmail\b|mail\.google\.com|\bemail[- ]signal\b|\brelationship state\b|\bcorrespondence\b|\bprior contact\b|^\s*[-*] (?:Person|Company) · |\b(?:e-?mail|thread)s? (?:thread|from|to|with|re:)|\b(?:e-?mailed|inbox)\b/i
function withholdMail(text) {
  const kept = []
  let withheld = 0, under = -1, section = 0
  for (const line of String(text || '').split('\n')) {
    const indent = line.match(/^\s*/)[0].length
    const blank = !line.trim()
    const level = (line.match(/^(#{1,6})\s/) || ['', ''])[1].length
    if (section && !(level && level <= section)) { if (!blank) withheld++; continue }
    section = 0
    if (under >= 0 && (blank || indent > under)) { if (!blank) withheld++; continue }
    under = -1
    if (MAIL_LINE.test(line)) { withheld++; if (level) section = level; else under = indent; continue }
    kept.push(line)
  }
  return { text: kept.join('\n'), withheld }
}
const CONTACT_STATES = ['warm', 'open thread', 'cold outbound, no reply', 'cold outbound, replied', 'introduced', 'dormant']
const CONTACT_KINDS = { person: 'Person', company: 'Company' }
// asked: [{kind, name}] from the parent. reply: the reader's object, or null when it died or was skipped.
// Only the asked name, a fixed state, a count and a date are ever written, so message text has no way through.
function contactLines(asked, reply, eventDate) {
  if (!reply || reply.gmail_ok !== true || !Array.isArray(reply.lines)) return { status: 'failed', lines: [], rejected: 0 }
  const names = new Map(asked.map(a => [`${a.kind}|${String(a.name).trim().toLowerCase()}`, String(a.name).replace(/\s+/g, ' ').trim()]))
  const lines = [], seen = new Set()
  let rejected = 0
  for (const r of reply.lines) {
    const key = r && `${r.kind}|${String(r.entity).trim().toLowerCase()}`
    const ok = r && typeof r.kind === 'string' && typeof r.entity === 'string' && names.has(key) && !seen.has(key) && CONTACT_STATES.includes(r.state)
      && Number.isInteger(r.messages) && r.messages > 0 && r.messages < 10000
      && /^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$/.test(r.last_date) && (!eventDate || r.last_date <= eventDate)
    if (!ok) { rejected++; continue }
    seen.add(key)
    lines.push(`- ${CONTACT_KINDS[r.kind]} · ${names.get(key)}: ${r.state}; at least ${r.messages} message${r.messages === 1 ? '' : 's'}; most recent ${r.last_date}`)
  }
  return { status: rejected || reply.complete !== true ? 'incomplete' : 'ok', lines, rejected }
}
// The Scan-head section. Empty only when a complete lookup found nothing: silence must mean "checked, none".
function contactSection(c) {
  if (c.status === 'ok' && !c.lines.length) return ''
  const note = {
    ok: '',
    incomplete: '⚠️ The mail lookup was incomplete. Someone missing here may still have been in touch with Alex.',
    failed: '⚠️ The mail lookup did not run. Prior contact is UNKNOWN for everyone at this event; check before a cold open.',
  }[c.status]
  return ['## Prior contact', note, ...c.lines,
    c.lines.length ? 'A Person line means re-engage, not a cold open. A Company line means someone there, not necessarily anyone in this room.' : '',
  ].filter(Boolean).join('\n')
}
// </mail-withhold>

function block(title, body) { return body && String(body).trim() ? `### ${title}\n${String(body).trim()}\n` : '' }

function specialistPrompt(s, slice, deeper) {
  return [
    `Event: ${A.event.name} (${A.event.date || 'date unknown'}). You are the ${s.label} in the /event-deep-research Step 2 fan-out.`,
    '',
    '### (1) VERBATIM SOURCE: the source of truth',
    'Read every line. Derive findings from THIS text; the framing below is supplementary, not a replacement.',
    '"""',
    A.verbatim_source,
    '"""',
    '',
    block(`(2–3) Your entities and their triage paths. ${s.scope}`, slice.entities),
    block("(5) Alex's stated focus", A.focus),
    block('(6) Your slice of the Prior-Context Pack', slice.prior
      ? `${slice.prior}\n\nTreat KNOWN as starting context and STALE / UNVERIFIED as leads to refresh or verify with web search. Never restate UNVERIFIED as fact.`
      : ''),
    'Return per your agent contract, through the StructuredOutput tool: the prose return in `report`, and the Evidence Ledger as structured rows in `ledger` (the parent renders them; do not also write a ledger table or bullets in `report`). Every web-verified row carries the full URL of the page that states its fact; one fact per row; keep dates and publisher names out of the claim text (they go in `date` and `source`). Do not write quotes: code fetches each cited URL after the run and re-derives the quote from the page text (YED-495).',
    deeper ? `\nThis is a DEEPER second pass: your first return was thin (${deeper}). Go broader on sources (company blog, filings, press, podcasts, GitHub, conference talks) and cover every entity in your list.` : '',
  ].filter(Boolean).join('\n')
}

// Deterministic checks, in code: what counts as thin, and which ledger rows are admissible.
function audit(slice, r) {
  if (!r) return { thin: 'no return', admissible: [], dropped: [] }
  const admissible = [], dropped = []
  for (const row of r.ledger || []) {
    const words = String(row.claim || '').trim().split(/\s+/).filter(Boolean).length
    if (row.tier === 'web-verified' && !/^https?:\/\//.test(row.url || '')) dropped.push({ row, why: 'web-verified without a URL' })
    else if (!/^\d{4}-\d{2}-\d{2}$/.test(row.date || '')) dropped.push({ row, why: 'date not YYYY-MM-DD' })
    else if (row.tier === 'email-signal') dropped.push({ row, why: 'email-signal: a web specialist has no mailbox; verify the lead on the web (ADR-21)' })
    else if (words === 0 || words > 15) dropped.push({ row, why: `claim is ${words} words` })
    else admissible.push(row)
  }
  let thin = ''
  if (r.thin) thin = 'specialist flagged its own return as thin'
  else if (String(r.report || '').length < 1500) thin = `report is ${String(r.report || '').length} chars`
  else if (admissible.length === 0) thin = 'no admissible ledger rows'
  return { thin, admissible, dropped }
}

// Step 4.2's contract: `##### Evidence Ledger — <Entity Name>` then one bullet per row, exactly this shape.
function renderLedger(rows) {
  const byEntity = new Map()
  for (const row of rows) {
    if (!byEntity.has(row.entity)) byEntity.set(row.entity, [])
    byEntity.get(row.entity).push(row)
  }
  // One line per row: a newline inside a field would split the row and the parser would drop it.
  const one = v => String(v || '').replace(/\s+/g, ' ').trim()
  return [...byEntity.entries()].map(([entity, rs]) =>
    `##### Evidence Ledger — ${one(entity)}\n` +
    rs.map(r => `- claim: ${one(r.claim)} | tier: ${r.tier} | source: ${one(r.source)} | url: ${one(r.url)} | date: ${r.date}`).join('\n')
  ).join('\n\n')
}

phase('Research')
const active = SPECIALISTS.filter(s => {
  const slice = A.specialists[s.key]
  return slice && String(slice.entities || '').trim()
})
const skipped = SPECIALISTS.filter(s => !active.includes(s)).map(s => s.label)
if (skipped.length) log(`No entities for: ${skipped.join(', ')}; not dispatched.`)

// The mail lookup runs first and alone. It doubles as the stale-session check: agents load at session start, so a
// session without correspondence-reader still has the OLD researchers, which hold Gmail beside web tools. Starting
// an agent that is not loaded throws, and the run stops before any researcher is dispatched.
let contact = { status: 'ok', lines: [], rejected: 0 }
if (A.contacts.length) {
  let reply
  try {
    reply = await agent(`Look up prior correspondence for these entities, in this order. Return through the StructuredOutput tool.\n${JSON.stringify({ entities: A.contacts })}`,
      { label: 'correspondence-reader', phase: 'Research', agentType: 'correspondence-reader', schema: CONTACT_SCHEMA })
  } catch (e) {
    throw new Error('event-research-fanout: correspondence-reader could not start. If this session began before YED-670 merged, its researchers still hold Gmail: start a fresh session and run again. Do not use the hand-run fallback here.')
  }
  contact = contactLines(A.contacts, reply, A.event.date)
  if (contact.status !== 'ok') log(`Mail lookup ${contact.status}: ${contact.lines.length} lines kept, ${contact.rejected} rejected. The Scan head says so.`)
}

// Every specialist holds web tools, so every slice goes through withholdMail before it is dispatched.
const mailWithheld = {}
const sliceFor = s => {
  const raw = A.specialists[s.key]
  const w = withholdMail(raw.prior)
  if (w.withheld) mailWithheld[s.label] = w.withheld
  return { ...raw, prior: w.text }
}

// Barrier on purpose: the synthesizer needs all four returns together.
const results = await parallel(active.map(s => async () => {
  const slice = sliceFor(s)
  let r = await agent(specialistPrompt(s, slice), { label: s.label, phase: 'Research', agentType: s.agentType, schema: SPECIALIST_SCHEMA })
  let a = audit(slice, r)
  let retried = false
  if (a.thin) {
    log(`${s.label}: thin (${a.thin}); one deeper pass`)
    retried = true
    const r2 = await agent(specialistPrompt(s, slice, a.thin), { label: `${s.label} (deeper)`, phase: 'Research', agentType: s.agentType, schema: SPECIALIST_SCHEMA })
    const a2 = audit(slice, r2)
    if (r2 && (!r || a2.admissible.length >= a.admissible.length)) { r = r2; a = a2 }
  }
  if (!r) return { s, failed: true, retried }
  return { s, retried, thin: a.thin, report: r.report, admissible: a.admissible, dropped: a.dropped }
}))

const done = results.filter(Boolean).filter(x => !x.failed)
const failed = results.filter(Boolean).filter(x => x.failed).map(x => x.s.label)
  .concat(results.map((x, i) => x ? null : active[i].label).filter(Boolean))
if (!done.length) throw new Error(`event-research-fanout: every specialist failed (${failed.join(', ')})`)

const specialistText = done.map(x =>
  `## ${x.s.label} return\n\n${x.report.trim()}\n\n${renderLedger(x.admissible)}`
).join('\n\n---\n\n')

phase('Synthesize')
const pack = withholdMail(A.prior_pack)   // the synthesizer's Evidence Set is staged to the graph
if (pack.withheld) mailWithheld['event-research-synthesizer'] = pack.withheld
const synth = await agent([
  `Event: ${A.event.name} (${A.event.date || 'date unknown'}). You are the event-research-synthesizer at /event-deep-research Step 2.5.`,
  '', '### Raw invite (VERBATIM SOURCE)', '"""', A.verbatim_source, '"""', '',
  block('Approved triage plan', A.triage_plan),
  block("Alex's stated focus", A.focus),
  block('Step 1.7 Prior-Context Pack (Continuity Ledger and Graph Signals especially)', pack.text),
  failed.length ? `### Missing specialists\n${failed.join(', ')} failed and returned nothing. Say so in Verification Flags.\n` : '',
  '### Specialist returns (each ends with its Evidence Ledger in the canonical bullet form)',
  specialistText,
  '',
  'Return through the StructuredOutput tool: `scan_head`, then the Evidence Set as five fields (`frame`, `primer`, `companies`, `people`, `cross_event`), one per Deep-Read section. Code adds the section headings, so write none of your own. Keep every `##### Evidence Ledger — <Entity Name>` heading and bullet exactly as given; Step 4.2 parses them.',
].filter(Boolean).join('\n'), { label: 'event-research-synthesizer', phase: 'Synthesize', agentType: 'event-research-synthesizer', schema: SYNTH_SCHEMA })

if (!synth) throw new Error('event-research-fanout: the synthesizer returned nothing; specialist returns are in the journal')

const dropped = done.flatMap(x => x.dropped.map(d => `${x.s.label} · ${d.row.entity} · ${d.why}: ${d.row.claim}`))

// YED-480, YED-679: a deterministic net under the pronoun rule (names and they/them in all brief prose). Lists every
// gendered pronoun in the Scan head and specialist prose with context, so the parent rewrites each to the name or
// they/them now, not at review time. `Pronouns:` lines and pronoun ledger rows are skipped: those are where a
// sourced pronoun belongs. It flags, it does not rewrite (a quote or a reference to Alex is legitimate).
const pronounHome = /^\s*(?:[-*]\s*)?\**Pronouns:|^\s*-\s*claim:.*\bpronouns\b/i
const pronounFlags = [['scan_head', synth.scan_head], ...done.map(x => [x.s.label, x.report])].flatMap(([where, t]) => {
  const prose = String(t || '').split('\n').map(l => pronounHome.test(l) ? '' : l).join('\n')
  return [...prose.matchAll(/\b(he|his|him|himself|she|her|hers|herself)\b/gi)].map(m =>
    `${where} · …${prose.slice(Math.max(0, m.index - 70), m.index + 30).replace(/\s+/g, ' ')}…`)
}).slice(0, 60)
if (pronounFlags.length) log(`${pronounFlags.length} gendered pronouns in brief prose to rewrite as the name or they/them, unless quoted (audit.pronoun_flags)`)
const withheldTotal = Object.values(mailWithheld).reduce((a, b) => a + b, 0)
if (withheldTotal) log(`${withheldTotal} mail-derived lines withheld from agent prompts (audit.mail_lines_withheld)`)
if (dropped.length) log(`${dropped.length} ledger rows dropped as inadmissible (listed in audit.dropped)`)

return {
  event: { name: A.event.name, date: A.event.date || '' },   // research_run.py finds the saved run by this (YED-689)
  // What it ran on, so a later session can tell whether the saved research still fits. No pack text and no contacts.
  inputs: { verbatim_source: A.verbatim_source, triage_plan: A.triage_plan || '', focus: A.focus || '',
    entities: Object.fromEntries(SPECIALISTS.map(s => [s.key, (A.specialists[s.key] || {}).entities || ''])) },
  scan_head: [String(synth.scan_head).trim(), contactSection(contact)].filter(Boolean).join('\n\n'),
  evidence_set: renderEvidenceSet(synth),
  // Step 4.2a fallback when the Evidence Set lost its ledger headings: write this instead.
  specialist_returns: specialistText,
  audit: {
    dispatched: active.map(s => s.label),
    not_dispatched: skipped,
    failed,
    retried: done.filter(x => x.retried).map(x => x.s.label),
    still_thin: done.filter(x => x.thin).map(x => `${x.s.label}: ${x.thin}`),
    ledger_rows: Object.fromEntries(done.map(x => [x.s.label, x.admissible.length])),
    dropped,
    pronoun_flags: pronounFlags,
    mail_lines_withheld: mailWithheld,
    contact_lookup: { status: contact.status, lines: contact.lines.length, rejected: contact.rejected },
  },
}
