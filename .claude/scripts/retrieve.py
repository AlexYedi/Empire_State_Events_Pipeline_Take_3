#!/usr/bin/env python3
"""retrieve — the ONE retrieval interface over the Knowledge Substrate (ADR-10; YED-170).

Spec: docs/archive/notes/knowledge-substrate-architecture-2026-09-18.md §3.1–3.3, as amended by
docs/archive/notes/knowledge-substrate-review-2026-09-18.md (findings 5 + 6). W1 ships ONE lens (`event`);
the other lenses are six weights each and land once this one has proven out on a real brief (A/B).
Called by /event-deep-research Step 1.7a (event-research SKILL.md: `--lens event --seed …`) for the
Prior-Context Pack's graph pull; it is ADR-10 D4's one retrieval path (Amendment 1: the job-search lens).

    .venv/bin/python .claude/scripts/retrieve.py --lens event --seed seed.json [--budget-tokens 6000]
                     [--out pack.md] [--json] [--log-usage event --usage-document <documents.uuid>]
    .venv/bin/python .claude/scripts/retrieve.py --ask "<question>" [--before YYYY-MM-DD] [--exclude-event UUID]...
                     [--exclude-document UUID]... [--budget-tokens 6000] [--json]
                     [--log-usage brief|content --usage-document <documents.uuid>]
                     (YED-567: no seeds; Rooms vs Web and earlier analysis; usage logs the room claims printed, nothing else)
    .venv/bin/python .claude/scripts/retrieve.py --selftest      (offline: job-lens isolation + company lens + usage, YED-149/260/262)

seed.json: {"entities": [{"type": "person|company|topic", "name": "...", "notion_page_id": "..."}],
            "text": "<VERBATIM invite / question>", "focus": "<Alex's stated focus>", "window_days": 365,
            "event_title": "<event title, verbatim>"}   # YED-262/498: binds the usage sidecar to this event;
                                                         # retrieve.py slugs it with event_slug.py, nobody hand-types it

What it does (for every lens):
  1 resolve seed entities (notion_page_id, else exact name) — unresolved names are REPORTED, never guessed
  2 relational pull — RPC entity_neighborhood (0010); before 0010 lands, a REST fallback serves the
    events + roster half from today's tables and the audit line says so
  3 semantic pull — embed `text` locally (bge-small, the pinned doc_chunks model) -> RPC
    match_claims_hybrid (dense ∪ keyword, reciprocal-rank fusion); approved + candidate, never rejected
  4 score each claim once: w_sem·semantic + w_rel·relational + w_rec·recency + w_prov·provenance
    + w_conf·confidence + w_use·utility — w_use = 0 in every lens (ADR-10 decision 5)
  5 fill a TOKEN budget in score order (not a row count); list the cut tail by title
  6 emit the Context Pack (Continuity Ledger · People/Company/Topic cards · Claims · Audit); every
    claim line carries [tier · status · date] c:<8> so later usage can be traced. The pack is PRIVATE (Alex and the
    synthesizer read it); an email_signal line also carries `[private: email_signal]` (ADR-16, YED-459) so it stays
    traceable if it flows on into a brief, and output-evaluator fails any public copy built on it
LOUD FAILURE (exit 5): the graph holds claims for these entities but the pack kept none — the
"filled substrate silently stops being read" failure the review named (finding 6). Never a shrug.

The `company` lens (YED-260; spec of record docs/prd-company-dossier.md §4) adds the missing person
hop on top of the same pull/score/budget path: person.company_id = seed -> their asserted_by/about
claims, plus first-hand claims whose text names the company (whole words only, kept only when the
claim's event also involves the company or a person at the company is linked — §9 mitigation).
Company-specific claims are ordered first, room context after; the weights are the only knob (ADR-10).

Usage logging (YED-262): `--log-usage event --usage-document <documents.id>` writes one `claim_usage`
row per kept claim through spine_client (ADR-9) — the read loop closing the loop. Read-before-write
against the unique (claim_id, document_id) pair, so a re-run of the same pack is a no-op. Best-effort
but LOUD: the result lands on the audit line (`usage=logged N | not logged (<reason>) | failed (code)`);
a write failure prints to stderr and never fails the pack itself. Without --usage-document the audit
says why nothing was logged — the caller attributes usage once the consuming document id is known.
Every --out run also writes `<out>.usage.json` (kept claim ids + lens + timestamp; ids only, never claim
text), which `substrate.py stage-research --usage-from` logs once the research_brief document exists.
"""
from __future__ import annotations
import argparse, datetime as dt, json, math, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from spine_client import q, req, write  # noqa: E402  (write: YED-262 claim_usage, the one write path)
from substrate import JOB_LENS_KINDS, norm_text, pid_variants  # noqa: E402
from event_slug import event_slug  # noqa: E402
import public_tiers  # noqa: E402  (ADR-16: the pack is private; email_signal lines carry [private: email_signal])

ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))

LENSES = {  # the weights ARE the lens. w_use is 0 everywhere until >=20 outcome rows (decision 5)
    "event": {"sem": .30, "rel": .35, "rec": .15, "prov": .10, "conf": .10, "use": 0.0, "budget": 6000},
    # company (YED-260, docs/prd-company-dossier.md §4): relational + provenance up, semantic down —
    # the pack is a documented graph walk (people at the company, then text-named first-hand claims),
    # so provenance/relational carry it and the semantic rank is a tiebreaker, not the spine.
    "company": {"sem": .10, "rel": .40, "rec": .10, "prov": .25, "conf": .15, "use": 0.0, "budget": 6000},
}
PROV = {"first_hand": 1.0, "web_verified": .9, "email_signal": .7, "notion_prior": .6, "reference": .5,
        "model_inferred": .3}
HALF_LIFE_DAYS = 90
# claim_usage.consumer — pinned to the check constraint (0009, widened by 0022; --selftest asserts the tuple)
USAGE_CONSUMERS = ("event", "content", "job", "ideation", "dev", "brief", "published")
USAGE_BATCH = 80


def tokens(s: str) -> int:
    return math.ceil(len(s) / 4)


CLAIM_COLS = ("id,claim_text,claim_type,provenance_tier,confidence,asserted_at,event_id,"
              "document_id,status,metadata,quote")
# metadata.source_check -> what a reader must know (YED-653). No key = stored before the check, or staged without it.
SOURCE_FLAG = {"supported": [], "overstated": ["overstated: use the speaker's line"],
               "reworded": ["reworded: use the speaker's line"], "not_found": ["not found in the transcript"],
               "not_checkable": ["not in the transcript: from a slide or our own reading"],
               "speaker_conflict": ["speaker in doubt"]}


def source_flags(c: dict) -> list[str]:
    """Pure. A room claim's transcript check; nothing for other tiers."""
    if c.get("provenance_tier") != "first_hand":
        return []
    return SOURCE_FLAG.get((c.get("metadata") or {}).get("source_check"), ["wording unchecked"])


def get(path: str):
    st, body = req("GET", path)
    return body if st == 200 else None


def rpc(name: str, args: dict):
    st, body = req("POST", f"/rpc/{name}", args)
    return (st, body)


def follow_tombstone(t: str, row: dict | None, depth: int = 5) -> dict | None:
    """YED-47 spec item 3: a seed that names a soft-merged row (metadata.merged_into) resolves to its live
    target, so the pack is built around the surviving entity. Read path: a dangling target is left as-is
    (the producer's resolver fails loud; retrieval degrades quietly and the probe reports it)."""
    while row and (row.get("metadata") or {}).get("merged_into") and depth:
        nxt = get(f"/{t}?id=eq.{q(row['metadata']['merged_into'])}&select=id,name,metadata&limit=1") or []
        if not nxt:
            break
        row, depth = nxt[0], depth - 1
    return row


def resolve(seed: list[dict]) -> tuple[list[dict], list[str]]:
    table = {"person": "person", "company": "company", "topic": "topic"}
    found, missing = [], []
    for e in seed:
        t = table.get(e.get("type"))
        if not t:
            missing.append(f"{e.get('type')}:{e.get('name')}")
            continue
        row = None
        v = pid_variants(e.get("notion_page_id"))
        if v:
            rows = get(f"/{t}?notion_page_id=in.({','.join(q(x) for x in v)})&select=id,name,metadata&limit=1") or []
            row = follow_tombstone(t, rows[0]) if rows else None
        if not row and e.get("name"):
            rows = get(f"/{t}?name=ilike.{q(e['name'])}&select=id,name,metadata&limit=5") or []
            rows = [follow_tombstone(t, r) for r in rows if norm_text(r["name"]) == norm_text(e["name"])]
            rows = list({r["id"]: r for r in rows}.values())          # a tombstone + its target count once
            row = rows[0] if len(rows) == 1 else None
        if row:
            found.append({"type": t, "id": row["id"], "name": row["name"]})
        else:
            missing.append(f"{t}:{e.get('name') or e.get('notion_page_id')}")
    return found, missing


def neighborhood(ids: list[str], since: str | None) -> tuple[dict, str]:
    st, body = rpc("entity_neighborhood", {"seed_ids": ids, "since": since})
    if st == 200 and isinstance(body, dict):
        return body, "rpc"
    # REST fallback (0010 not applied yet): events + roster from today's tables; no claims/docs
    links = get(f"/event_entity?entity_id=in.({','.join(ids)})&select=event_id") or []
    eids = sorted({l["event_id"] for l in links})
    events = []
    if eids:
        flt = f"&event_date=gte.{since}" if since else ""
        flt += f"&kind=not.in.({','.join(JOB_LENS_KINDS)})"      # YED-149: the job lens never fills the ledger
        events = get(f"/event?id=in.({','.join(eids)}){flt}&select=id,title,kind,event_date,source,url"
                     f"&order=event_date.desc&limit=60") or []
    edges = []
    if events:
        ee = get(f"/event_entity?event_id=in.({','.join(e['id'] for e in events)})"
                 f"&select=event_id,entity_type,entity_id,role") or []
        names = {}
        for t in ("person", "company", "topic"):
            want = sorted({r["entity_id"] for r in ee if r["entity_type"] == t})
            for i in range(0, len(want), 80):
                for r in get(f"/{t}?id=in.({','.join(want[i:i + 80])})&select=id,name") or []:
                    names[r["id"]] = r["name"]
        edges = [{**r, "name": names.get(r["entity_id"])} for r in ee]
    # hiring=[] (not None): this path already excluded the job lens in its query, so there is nothing to count here —
    # isolate_job_lens must not label it "client-side, counts partial" (judge, 2026-09-27).
    return ({"events": events, "edges": edges, "documents": [], "claims": [], "hiring": [], "_hiring_path": "rest-fallback"},
            "rest-fallback (0010 not applied)")


def claim_layer_live() -> bool:
    st, _ = req("GET", "/claim?select=id&limit=1")
    return st == 200


def fetch_claims(ids: list[str]) -> list[dict]:
    """Claim rows by id (chunked), excluding rejected. Empty ids -> no call."""
    out: list[dict] = []
    for i in range(0, len(ids), 80):
        out += get(f"/claim?id=in.({','.join(ids[i:i + 80])})&status=neq.rejected&select={CLAIM_COLS}") or []
    return out


# YED-520: claims the page judge could not stand behind. 'unsupported' = the source page does not say it;
# 'abstain' = the page could not be read, so nobody checked. Neither RPC returns judge_verdict, so one batched GET
# looks it up for whatever a pack is about to use. The rule is the verdict, not a list of ids, so claims judged later
# are covered too. Reversible: nothing is written, and --include-doubtful puts them back, labelled.
DOUBTFUL_VERDICTS = ("abstain", "unsupported")
NOT_DOUBTFUL = f"(judge_verdict.is.null,judge_verdict.not.in.({','.join(DOUBTFUL_VERDICTS)}))"     # PostgREST or=


def doubt_verdicts(ids) -> tuple[dict[str, str], set[str]]:
    """Network. ({claim id: verdict} for the doubtful ones, ids whose lookup failed)."""
    ids = sorted({str(i) for i in ids if i})
    doubt: dict[str, str] = {}
    unchecked: set[str] = set()
    for i in range(0, len(ids), 80):
        chunk = ids[i:i + 80]
        try:
            rows = get(f"/claim?id=in.({','.join(chunk)})&judge_verdict=in.({','.join(DOUBTFUL_VERDICTS)})"
                       f"&select=id,judge_verdict")
        except Exception as e:                      # spine_client raises after its own transient retries
            sys.stderr.write(f"retrieve: judge_verdict lookup -> {type(e).__name__}\n")
            rows = None
        if rows is None:
            unchecked |= set(chunk)
        else:
            doubt.update({str(r["id"]): r["judge_verdict"] for r in rows})
    return doubt, unchecked


def hold_doubtful(claims: list[dict], include: bool = False) -> tuple[list[dict], int, str]:
    """Drop the doubtful claims (or, with include, keep them marked `_doubt` so they render '⚠ unverified').
    A failed lookup never passes as clean: those claims stay, marked, and the token turns on the pack banner.
    Returns (claims, held count, audit token)."""
    doubt, unchecked = doubt_verdicts(c["id"] for c in claims)
    out = []
    for c in claims:
        cid = str(c["id"])
        if cid in doubt and not include:
            continue
        out.append({**c, "_doubt": True} if cid in doubt or cid in unchecked else c)
    held = len(claims) - len(out)
    if unchecked:
        return out, held, f"doubtful: CHECK FAILED ({len(unchecked)} claims unchecked, labelled unverified), {held} held"
    return out, held, f"doubtful: {len(doubt)} included, labelled" if include else f"doubtful: {held} held"


def name_pattern(name: str) -> re.Pattern:
    """PRD §9 (common-word names): a company name matches as whole words only, case-insensitive,
    whitespace-normalized — 'Seek' matches 'what Seek announced', never 'seeking' or 'Seekr'."""
    words = [re.escape(w) for w in name.split() if w]
    return re.compile(r"(?<![A-Za-z0-9])" + r"\s+".join(words) + r"(?![A-Za-z0-9])", re.I)


def text_match_qualifies(claim: dict, name: str, nb_event_ids: set[str], person_claim_ids: set[str]) -> bool:
    """PRD §4 text pull with the §9 mitigation: the whole-word name match counts only when the claim's
    event also involves the company (in the seed neighborhood) or a person at the company is linked —
    a text match alone is never enough. Pure."""
    if not name_pattern(name).search(claim.get("claim_text") or ""):
        return False
    return claim.get("event_id") in nb_event_ids or claim.get("id") in person_claim_ids


def prioritize_company(ranked: list[dict], company_specific: set[str]) -> list[dict]:
    """PRD §4 ordering: company-specific claims first, room context from the same events after.
    ranked arrives score-sorted; stable bucket concatenation keeps score order inside each bucket."""
    return ([c for c in ranked if c["id"] in company_specific]
            + [c for c in ranked if c["id"] not in company_specific])


def company_hop(found: list[dict], nb: dict) -> tuple[list[dict], set[str], list[dict]]:
    """YED-260 — the missing hop (PRD §4, evidenced §6): the `event` lens kept 28 company-relevant
    claims but 0 of the 8 people at the company. This pulls, for the company seeds:
      1 people at the company (person.company_id = seed),
      2 the claims those people asserted (asserted_by) or are about,
      3 first-hand claims whose text names a seed company (whole words + §9 mitigation).
    Returns (extra claims, company-specific claim ids, company people). Company-specific covers the
    person-hop and text pulls PLUS claims already linked directly to a seed company. No DDL, no writer.
    Pure when `found` holds no company (returns empty without touching the network)."""
    cos = [f for f in found if f["type"] == "company"]
    if not cos:
        return [], set(), []
    co_ids = [c["id"] for c in cos]
    direct: set[str] = set()
    for i in range(0, len(co_ids), 80):
        direct |= {r["claim_id"] for r in get(f"/claim_entity?entity_id=in.({','.join(co_ids[i:i + 80])})"
                                              f"&entity_type=eq.company&select=claim_id") or []}
    people: list[dict] = []
    for i in range(0, len(co_ids), 80):
        people += get(f"/person?company_id=in.({','.join(co_ids[i:i + 80])})&select=id,name,title") or []
    person_ids = sorted({p["id"] for p in people if p.get("id")})
    person_claims: set[str] = set()
    for i in range(0, len(person_ids), 80):
        person_claims |= {r["claim_id"] for r in
                          get(f"/claim_entity?entity_id=in.({','.join(person_ids[i:i + 80])})&entity_type=eq.person"
                              f"&role=in.(asserted_by,about)&select=claim_id") or []}
    extra: dict[str, dict] = {}
    for c in fetch_claims(sorted(person_claims - direct)):      # nb claims arrive separately; skip doubles
        extra[c["id"]] = {**c, "_direct": True, "_person_hop": True}
    nb_ev = {e["id"] for e in nb.get("events", [])}
    for co in cos:
        rows = get(f"/claim?claim_text=ilike.{q('*' + co['name'] + '*')}&provenance_tier=eq.first_hand"
                   f"&status=neq.rejected&select={CLAIM_COLS}&order=asserted_at.desc&limit=200") or []
        for c in rows:
            if c["id"] in extra or c["id"] in direct:
                continue
            if text_match_qualifies(c, co["name"], nb_ev, person_claims):
                extra[c["id"]] = {**c, "_text_match": co["name"]}
    return list(extra.values()), direct | set(extra), [p for p in people if p.get("id")]


# YED-572: match_claims_hybrid feeds query_text to websearch_to_tsquery as a parameter, and the function is not
# inlinable (SET search_path), so the tsquery is re-parsed for every candidate row. Cost grows with text length:
# ~0.8 s at <=90 chars, 7-8 s for a 2,376-char seed, then Postgres 57014 (statement timeout) -> HTTP 500. The
# embedding keeps the full text; only the keyword half gets a short, operator-free word list.
KW_STOP = frozenset(("a an and are as at be but by for from has have how in into is it its of on or our so that the "
                     "their them they this to was we were what when where which who why will with you your not no "
                     "can do does about over than then there these those i me my").split())   # "or" is an operator
KW_WORDS = (12, 6)                 # first try, then the retry; the last rung is dense-only (query_text null)
# YED-573: websearch_to_tsquery needs EVERY word in one claim, so a natural question matches almost nothing. With the
# switch on, the words are joined with `or`. OFF by default: it changes which claims rank. Alex decides the default.
KW_OR_ENV = "RETRIEVE_KEYWORD_OR"  # "1" turns it on for one process


def keyword_or() -> bool:
    return os.environ.get(KW_OR_ENV) == "1"


def keyword_text(text: str, n: int, any_word: bool = False) -> str | None:
    """Pure. First n distinct content words, lowercased, no punctuation (so no websearch operators: quotes, a
    leading '-', 'or'). None when nothing is left, which the RPC treats as no keyword branch.
    any_word joins them with the websearch `or` operator (YED-573)."""
    out: list[str] = []
    for w in re.findall(r"[a-z0-9]+", (text or "").lower()):
        if len(w) > 1 and w not in KW_STOP and w not in out:
            out.append(w)
            if len(out) == n:
                break
    return (" or " if any_word else " ").join(out) or None


def hybrid(vec: str, text: str, args: dict, rpc_fn=None) -> tuple[list[dict] | None, list[tuple[str, object]]]:
    """Network (via rpc_fn). The retry ladder: keyword text at KW_WORDS[0] words, then KW_WORDS[1], then dense-only.
    Returns (rows or None if every rung failed, [(rung, status)] per attempt) so callers can print every status."""
    rpc_fn = rpc_fn or rpc
    any_word = keyword_or()
    rungs = [(f"kw{n}{'-or' if any_word else ''}", keyword_text(text, n, any_word)) for n in KW_WORDS]
    rungs.append(("dense-only", None))
    attempts: list[tuple[str, object]] = []
    for rung, qt in rungs:
        try:
            st, body = rpc_fn("match_claims_hybrid", {**args, "query_embedding": vec, "query_text": qt})
        except Exception as e:                      # spine_client raises after its own transient retries
            st, body = type(e).__name__, None
        attempts.append((rung, st))
        if st == 200 and isinstance(body, list):
            return body, attempts
        sys.stderr.write(f"retrieve: match_claims_hybrid {rung} -> {st} {str(body)[:160]}\n")
    return None, attempts


def semantic_audit(attempts: list[tuple[str, object]], rows: list | None) -> str:
    """Pure. One audit token: ok on the first rung; RETRIED when a keyword retry worked; FAILED when only the
    dense-only rung (or nothing) answered, because the pack then lacks its keyword half or its whole semantic half."""
    trail = ", ".join(f"{r}→{s}" for r, s in attempts)
    n = len(rows) if rows is not None else 0
    if rows is None:
        return f"semantic: FAILED (rpc {trail}) n=0, no semantic half"
    if len(attempts) == 1:
        return f"semantic: ok (rpc {trail}) n={n}"
    if attempts[-1][0] == "dense-only":
        fails = [str(s) for _, s in attempts[:-1]]
        what = f"{fails[0]} ×{len(fails)}" if len(set(fails)) == 1 else ", ".join(fails)
        return f"semantic: FAILED (rpc {what}, dense-only fallback n={n}) [{trail}]"
    return f"semantic: RETRIED (rpc {trail}) n={n}"


def degraded_banner(tokens_: list[str]) -> str | None:
    """Pure. The pack's first line when any semantic pull FAILED (dense-only fallback or nothing). RETRIED is not
    degraded: the keyword half still ran. Exit code is unchanged; the banner is the signal."""
    bad = [t for t in tokens_ if t.startswith(("semantic: FAILED", "doubtful: CHECK FAILED"))]
    return f"> ⚠ Graph search degraded: {'; '.join(bad)}. Treat this pack as partial." if bad else None


def semantic_claims(text: str, ids: list[str], n: int) -> tuple[list[dict], str]:
    from dockb_common import embed_query, vec_literal
    rows, attempts = hybrid(vec_literal(embed_query(text)), text, {"match_count": n, "filter_entity_ids": None})
    return rows or [], semantic_audit(attempts, rows)


def score_claims(claims: list[dict], seed_ids: set[str], nb_event_ids: set[str], w: dict) -> list[dict]:
    """sem comes from the claim's own match_claims_hybrid rank (`_sem_rank`, set at merge time), never from its
    position in the merged dict, where neighbourhood claims sit first (YED-567: a big neighbourhood used to push
    every semantic hit's rank down)."""
    now = dt.datetime.now(dt.timezone.utc)
    n_sem = max(sum(1 for c in claims if c.get("_sem_rank")), 1)
    for c in claims:
        sem = 1 - (c["_sem_rank"] - 1) / n_sem if c.get("_sem_rank") else 0.0
        rel = 1.0 if c.get("_direct") else 0.5 if c.get("event_id") in nb_event_ids else 0.0
        when = c.get("asserted_at")
        age = (now - dt.datetime.fromisoformat(when.replace("Z", "+00:00"))).days if when else 365
        rec = 0.5 ** (max(age, 0) / HALF_LIFE_DAYS)
        c["_score"] = round(w["sem"] * sem + w["rel"] * rel + w["rec"] * rec
                            + w["prov"] * PROV.get(c.get("provenance_tier"), .5)
                            + w["conf"] * float(c.get("confidence") or .5) + w["use"] * 0.0, 4)
    return sorted(claims, key=lambda c: -c["_score"])


def isolate_job_lens(nb: dict, seed_companies: dict[str, str]) -> tuple[dict, list[dict], str]:
    """YED-149 (Alex, option 1): job-lens kinds never reach a brief's ledger — the seed companies get one COUNT line
    each instead ("Harvey — 6 tracked roles"), and applications/interviews appear nowhere. Migration 0011 does this
    server-side (before the `limit`, so roles can't crowd events out) and returns `hiring`; before 0011 lands the
    same filter runs here and the counts are partial (only roles that fit under the old limit). Pure."""
    job = {e["id"] for e in nb.get("events", []) if e.get("kind") in JOB_LENS_KINDS}
    hiring = nb.get("hiring")
    path = ("rest-fallback (no hiring counts)" if nb.get("_hiring_path") == "rest-fallback" else
            "rpc (0011)" if hiring is not None else "client-side (0011 not applied: counts partial, crowding possible)")
    if hiring is None:
        per: dict[str, dict] = {}
        roles = {e["id"]: e for e in nb.get("events", []) if e.get("kind") == "role_posted"}
        for x in nb.get("edges", []):
            if x["event_id"] in roles and x["entity_type"] == "company" and x["entity_id"] in seed_companies:
                h = per.setdefault(x["entity_id"], {"company_id": x["entity_id"], "name": seed_companies[x["entity_id"]],
                                                    "roles": 0, "latest_posted": None})
                h["roles"] += 1
                d = roles[x["event_id"]].get("event_date")
                h["latest_posted"] = max(filter(None, (h["latest_posted"], d)), default=None)
        hiring = list(per.values())
    kept = {**nb, "events": [e for e in nb.get("events", []) if e["id"] not in job],
            "edges": [x for x in nb.get("edges", []) if x["event_id"] not in job],
            "claims": [c for c in nb.get("claims", []) if c.get("event_id") not in job]}
    return kept, hiring, path


def hiring_lines(hiring: list[dict]) -> list[str]:
    out = []
    for h in sorted(hiring, key=lambda r: (-int(r.get("roles") or 0), r.get("name") or "")):
        tiers = " ".join(f"{t}:{h[k]}" for t, k in (("A", "tier_a"), ("B", "tier_b"), ("C", "tier_c")) if h.get(k))
        latest = f", latest posted {str(h['latest_posted'])[:10]}" if h.get("latest_posted") else ""
        out.append(f"- **{h['name']}** — {h['roles']} tracked role{'s' if int(h['roles']) != 1 else ''}"
                   f"{f' ({tiers})' if tiers else ''}{latest}")
    return out


def build_pack(seed: dict, lens: str, budget: int, include_doubtful: bool = False) -> tuple[str, dict, int]:
    w = LENSES[lens]
    found, missing = resolve(seed.get("entities", []))
    ids = [f["id"] for f in found]
    since = None
    if seed.get("window_days"):
        since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=int(seed["window_days"]))).strftime("%Y-%m-%dT00:00:00Z")
    nb, mode = neighborhood(ids, since) if ids else ({"events": [], "edges": [], "documents": [], "claims": []}, "no seeds")
    nb, hiring, job_path = isolate_job_lens(nb, {f["id"]: f["name"] for f in found if f["type"] == "company"})
    live = claim_layer_live()
    claims = {c["id"]: {**c, "_direct": True} for c in nb.get("claims", [])}
    company_specific: set[str] = set()
    company_people: list[dict] = []
    if lens == "company":                          # YED-260: the person hop + text pull (PRD §4)
        extra, company_specific, company_people = company_hop(found, nb)
        for c in extra:
            claims.setdefault(c["id"], c)
    sem_line = "semantic: skipped (" + ("no seed text" if live else "claims layer not live") + ")"
    if live and seed.get("text"):
        sem_rows, sem_line = semantic_claims(seed["text"], ids, 30)
        for r, c in enumerate(sem_rows, 1):
            claims.setdefault(c["id"], c)["_sem_rank"] = r     # its own hybrid rank, kept on a neighbourhood claim too
    nb_ev = {e["id"] for e in nb["events"]}
    usable, held, doubt_line = hold_doubtful(list(claims.values()), include_doubtful)     # YED-520
    ranked = score_claims(usable, set(ids), nb_ev, w)
    if lens == "company":                          # PRD §4: company-specific first, room context after
        ranked = prioritize_company(ranked, company_specific)
    ev_by_id = {e["id"]: e for e in nb["events"]}

    # ---- sections -------------------------------------------------------------------------------
    seed_names = {f["id"]: f["name"] for f in found}
    lines = [f"# Context Pack — lens: {lens}", ""]
    ledger = ["## Continuity Ledger — prior occasions involving the seeds", ""]
    for e in nb["events"]:
        hits = [f"{seed_names[x['entity_id']]} ({x['role']})" for x in nb["edges"]
                if x["event_id"] == e["id"] and x["entity_id"] in seed_names]
        ledger.append(f"- {str(e.get('event_date') or '')[:10]} · {e['kind']} · **{e['title']}** — {', '.join(hits)} "
                      f"[source: {e.get('source')}]")
    people: dict[str, dict] = {}
    for x in nb["edges"]:
        if x["entity_type"] == "person" and x.get("name"):
            p = people.setdefault(x["entity_id"], {"name": x["name"], "seen": []})
            ev = ev_by_id.get(x["event_id"])
            if ev:
                p["seen"].append(f"{str(ev.get('event_date') or '')[:10]} {ev['title'][:48]} ({x['role']})")
    if lens == "company":      # YED-260: people at the company get cards even without a shared occasion
        for p in company_people:
            if p["id"] not in people and p["id"] not in seed_names:
                people[p["id"]] = {"name": p["name"], "seen": [], "title": p.get("title"),
                                   "_company_roster": True}
    cards = ["## People — seeds and returning faces", ""]
    for pid, p in sorted(people.items(), key=lambda kv: (-len(kv[1]["seen"]), kv[1]["name"])):
        if pid in seed_names or len(p["seen"]) >= 2 or p.get("_company_roster"):
            title = f" ({p['title']})" if p.get("title") else ""
            seen = (f" — seen at {len(p['seen'])}: " + "; ".join(p["seen"][:4]) if p["seen"]
                    else " — person at the company (no shared occasion in this pack)")
            cards.append(f"- **{p['name']}**{title}{seen}")
    topics: dict[str, set] = {}
    for x in nb["edges"]:
        if x["entity_type"] == "topic" and x.get("name"):
            topics.setdefault(x["name"], set()).add(x["event_id"])
    tcards = ["## Topics recurring across these occasions", ""] + [
        f"- {name} — {len(evs)} occasions" for name, evs in sorted(topics.items(), key=lambda kv: -len(kv[1]))[:15]]

    hire = (["## Hiring at seed companies — job lens, counts only", ""] + hiring_lines(hiring)) if hiring else []

    # ---- claims under the token budget ------------------------------------------------------------
    used = sum(tokens("\n".join(s)) for s in (ledger, cards, tcards, hire))
    # entity_neighborhood returns metadata but not quote: fetch the speaker's line where the wording needs it (YED-653)
    bare = [c["id"] for c in ranked if not c.get("quote") and "use the speaker's line" in str(source_flags(c))]
    said = {r["id"]: r.get("quote") for i in range(0, len(bare), 80)
            for r in get(f"/claim?id=in.({','.join(bare[i:i + 80])})&select=id,quote") or []}

    def render(c: dict) -> str:
        line = c.get("quote") or said.get(c["id"])
        flag = ((" ⚠ do-not-publish" if (c.get("metadata") or {}).get("do_not_publish") else "")
                + (" ⚠ unverified" if c.get("_doubt") else "")
                + "".join(f" ⚠ {f}" for f in source_flags(c))
                + (f' · said: "{line}"' if line and "use the speaker's line" in str(source_flags(c)) else "")
                + public_tiers.private_tag(c.get("provenance_tier")))
        ev = ev_by_id.get(c.get("event_id"))
        where = f" — {ev['title'][:40]}" if ev else ""
        return (f"- {c['claim_text']}{where} [{c.get('provenance_tier')} · "
                f"{'unreviewed' if c.get('status') == 'candidate' else c.get('status')} · "
                f"{str(c.get('asserted_at') or '')[:10]}]{flag} c:{str(c['id'])[:8]}")

    # Two-pass fill. Pass 1: <=3 claims per source so one long brief cannot crowd out other sources.
    # Pass 2: spend the remaining budget in score order. (Acceptance run 2026-09-18: a one-source
    # neighborhood kept 3/46 claims at 352/6000 tokens under a hard cap — diversity must not starve depth.)
    kept, deferred, cut = [], [], []
    kept_ids: list[str] = []                       # YED-262: what a read kept, so usage can be logged
    per_src: dict[str, int] = {}
    for c in ranked:
        src = c.get("document_id") or c.get("event_id") or "none"
        line = render(c)
        if per_src.get(src, 0) >= 3:
            deferred.append((c, line))
            continue
        if used + tokens(line) > budget:
            cut.append(c)
            continue
        per_src[src] = per_src.get(src, 0) + 1
        used += tokens(line)
        kept.append(line)
        kept_ids.append(c["id"])
    for c, line in deferred:
        if used + tokens(line) > budget:
            cut.append(c)
            continue
        used += tokens(line)
        kept.append(line)
        kept_ids.append(c["id"])
    cl = ["## Claims (scored)", ""] + (kept or ["- (none)"])
    if cut:
        cl += ["", f"_Cut for budget/diversity: {len(cut)} more claims._"]

    audit = {"lens": lens, "mode": mode, "claims_layer": "live" if live else "not migrated (S1a pending)",
             "seeds_resolved": len(found), "seeds_unresolved": missing, "events": len(nb["events"]),
             "edges": len(nb["edges"]), "claims_candidates": len(ranked), "claims_kept": len(kept),
             "claims_cut": len(cut), "tokens": used, "budget": budget,
             "hiring_companies": len(hiring), "job_lens_filter": job_path, "kept_claim_ids": kept_ids,
             "semantic": sem_line, "doubtful_held": held, "doubtful": doubt_line}
    if lens == "company":
        audit["company_specific"] = len(company_specific)
        audit["company_people"] = len(company_people)
    audit_line = (f"AUDIT · lens={lens} · seeds={len(found)} resolved/{len(missing)} unresolved · "
                  f"events={audit['events']} · claims {len(kept)} kept/{len(cut)} cut · docs={len(nb.get('documents', []))} · "
                  f"tokens {used}/{budget} · graph={mode} · claims-layer={audit['claims_layer']} · "
                  f"job-lens filter={job_path} · {sem_line} · {doubt_line}")
    if lens == "company":
        audit_line += f" · company-specific={len(company_specific)} · company-people={len(company_people)}"
    lines += [f"_{audit_line}_", ""]
    if missing:
        lines += [f"**Unresolved seeds (reported, not guessed):** {', '.join(missing)}", ""]
    lines += ledger + [""] + cards + [""] + tcards + [""] + (hire + [""] if hire else []) + cl + [""]

    # ---- loud failure (review finding 6) --------------------------------------------------------
    rc = 0
    if live and ids and not kept:
        ev_ids = list(nb_ev)
        # Probe for claims the pack should have kept: with the filter on, a doubtful claim is not one of them (YED-520)
        ev_f, ent_f = (("", "claim_id") if include_doubtful else
                       (f"&or={NOT_DOUBTFUL}", f"claim_id,claim!inner(id)&claim.or={NOT_DOUBTFUL}"))
        has = 0
        if ev_ids:
            has += len(get(f"/claim?event_id=in.({','.join(ev_ids)})&status=neq.rejected{ev_f}&select=id&limit=1") or [])
        has += len(get(f"/claim_entity?entity_id=in.({','.join(ids)})&select={ent_f}&limit=1") or [])
        if has:
            rc = 5
            lines.insert(2, "> ⚠️ **RETRIEVAL FAILURE** — the graph holds claims for these entities but this pack "
                            "kept none. Do not proceed as if there were no prior knowledge; investigate "
                            "(embedding model mismatch? RPC error? budget too small?).\n")
        elif held:
            lines += [f"_All {held} graph claims retrieved for these entities are unverified, so none is shown "
                      f"(YED-520)._", ""]
    banner = degraded_banner([sem_line, doubt_line])
    if banner:
        lines[:0] = [banner, ""]
    return "\n".join(lines), {**audit, "audit_line": audit_line}, rc


# ---- ask mode (YED-567): a question, no entity seeds ----------------------------------------------
# Content and build questions have no seed, so the event/company lenses can't serve them. --ask runs one unscoped
# match_claims_hybrid pull, splits it into what was said in a room (first_hand) and what the web says (every other
# tier, PROV order), and hydrates each kept claim with its event, speaker and quote. Read-only unless the caller
# passes --log-usage: then one claim_usage row per ROOM claim printed (the block the workflows consume), through the
# same log_usage loop as the lenses. Recency weight is 0 here: the order is match_claims_hybrid's own fused rank.
ASK_TOP_ROOM = 8               # relevance cut-off per block, after the filters: top N room claims by fused rank
                               # (Alex, 2026-12-05: every claim he ticked in the replay gate sat in its pack's top 5)
ASK_COUNTS = (200, 400)        # match_count, then one retry when too few room claims survive the filters
ASK_MIN_ROOM = ASK_TOP_ROOM    # retry only when the room block did not fill; above the cut a retry adds nothing
ASK_ROOM_SHARE = .75           # the room block may spend this share of the budget; web gets the rest
ASK_WEB_MAX = 10               # the web block stays short
ASK_TOP_WEB = 30               # ... and top N web claims (before the ASK_WEB_MAX render cap). Per block so web
                               # volume can't crowd room claims out of a shared window


def claim_day(c: dict) -> str:
    """YYYY-MM-DD the claim was said (asserted_at), else when it landed (created_at); '' if neither."""
    return str(c.get("asserted_at") or c.get("created_at") or "")[:10]


def ask_filter(rows: list[dict], before: str | None, exclude_events: set[str],
               job_events: set[str], exclude_docs: frozenset[str] | set[str] = frozenset()) -> tuple[list[dict], dict]:
    """Pure. Drop rejected claims, excluded events, excluded documents, job-lens events (YED-149) and, with --before,
    anything said on or after that day (leak-free replays). A claim with no date at all fails --before closed.
    --exclude-document exists because a pre-event brief's claims are staged with no event row (ADR-10 D9), so
    --exclude-event cannot stop a brief's own claims echoing back into its re-run. Returns (kept, drops)."""
    kept, drops = [], {"rejected": 0, "excluded_event": 0, "excluded_document": 0, "job_lens": 0, "not_before": 0}
    for c in rows:
        if c.get("status") == "rejected":
            drops["rejected"] += 1
        elif c.get("event_id") in exclude_events:
            drops["excluded_event"] += 1
        elif c.get("document_id") and str(c["document_id"]) in exclude_docs:
            drops["excluded_document"] += 1
        elif c.get("event_id") in job_events:
            drops["job_lens"] += 1
        elif before and not (claim_day(c) and claim_day(c) < before):
            drops["not_before"] += 1
        else:
            kept.append(c)
    return kept, drops


def relevance_cut(rows: list[dict], top: int) -> tuple[list[dict], int]:
    """Pure. Keep the top `top` rows by fused rank (_sem_rank). Applied per block AFTER the filters, so a --before
    replay still gets a full window and the 400 retry can bring new room claims into it. Returns (kept, cut count)."""
    ranked = sorted(rows, key=lambda c: c.get("_sem_rank") or 10 ** 9)
    return ranked[:top], max(len(ranked) - top, 0)


def partition(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """Pure. Room = first_hand; web = every other tier, ordered by PROV weight then rank (stable).
    Takes raw claim rows (provenance_tier) or hydrated ones (tier)."""
    tier = lambda c: c.get("tier") or c.get("provenance_tier")
    room = [c for c in rows if tier(c) == "first_hand"]
    web = sorted((c for c in rows if tier(c) != "first_hand"), key=lambda c: -PROV.get(tier(c), .5))
    return room, web


def claim_flags(c: dict) -> list[str]:
    """Pure. The same markers the pack renderer uses: metadata.do_not_publish and the ADR-16 private tier tag.
    visibility is not flagged: every claim is 'private' today (no reader filters on it yet, spine_client ALLOW note)."""
    out = ["do-not-publish"] if (c.get("metadata") or {}).get("do_not_publish") else []
    out += ["unverified"] if c.get("_doubt") else []
    out += source_flags(c)
    tag = public_tiers.private_tag(c.get("provenance_tier")).strip()
    return out + ([tag.strip("[]")] if tag else [])


def chunked_get(table: str, col: str, ids, select: str, extra: str = "") -> list[dict]:
    ids = sorted({str(i) for i in ids if i})
    out: list[dict] = []
    for i in range(0, len(ids), 80):
        out += get(f"/{table}?{col}=in.({','.join(ids[i:i + 80])}){extra}&select={select}") or []
    return out


def ask_search(question: str, before: str | None, exclude_events: set[str],
               exclude_docs: frozenset[str] | set[str] = frozenset(),
               include_doubtful: bool = False) -> tuple[list[dict], dict, dict]:
    """Network. Pull, filter, retry once if the room block is thin. Returns (kept rows in rank order, events by id,
    search audit). created_at + source_quote are not in the RPC's return shape, so one batched GET adds them."""
    from dockb_common import embed_query, vec_literal
    vec = vec_literal(embed_query(question))
    extra: dict[str, dict] = {}
    events: dict[str, dict] = {}
    tries = []
    for n in ASK_COUNTS:
        # candidate_n caps BOTH the dense and keyword lists (default 40), so it rises with match_count
        body, attempts = hybrid(vec, question, {"match_count": n, "candidate_n": n, "filter_entity_ids": None})
        hits = body or []
        st = 200 if body is not None else attempts[-1][1]
        for r in chunked_get("claim", "id", {h["id"] for h in hits} - set(extra), "id,created_at,source_quote"):
            extra[r["id"]] = r
        for e in chunked_get("event", "id", {h.get("event_id") for h in hits} - set(events),
                             "id,title,event_date,kind"):
            events[e["id"]] = e
        rows = [{**h, **extra.get(h["id"], {}), "_sem_rank": i} for i, h in enumerate(hits, 1)]
        job = {i for i, e in events.items() if e.get("kind") in JOB_LENS_KINDS}
        kept, drops = ask_filter(rows, before, exclude_events, job, exclude_docs)
        kept, drops["doubtful"], doubt_line = hold_doubtful(kept, include_doubtful)     # before the cuts (YED-520)
        room_c, web_c = partition(kept)
        room_c, drops["cut_room"] = relevance_cut(room_c, ASK_TOP_ROOM)
        web_c, drops["cut_web"] = relevance_cut(web_c, ASK_TOP_WEB)
        kept = sorted(room_c + web_c, key=lambda c: c["_sem_rank"])
        room = len(room_c)                                 # the retry counts room claims after the room cut
        tries.append({"match_count": n, "rpc_status": st, "hits": len(hits), "room": room, "drops": drops,
                      "rpc_attempts": [list(a) for a in attempts], "semantic": semantic_audit(attempts, body),
                      "doubtful": doubt_line})
        if room >= ASK_MIN_ROOM or st != 200:
            break
    return kept, events, {"tries": tries}


def hydrate(claims: list[dict], events: dict[str, dict]) -> list[dict]:
    """Network (3 batched GETs at most). Event title/date, the asserted_by speaker and their company. No link ->
    'speaker unlinked' beside the locator's speaker text when the extractor recorded one, else 'unattributed (room)'
    (YED-576: a room fact or slide line nobody was credited with)."""
    ab = chunked_get("claim_entity", "claim_id", {c["id"] for c in claims}, "claim_id,entity_id",
                     "&role=eq.asserted_by&entity_type=eq.person")
    speaker_of: dict[str, str] = {}
    for r in ab:
        speaker_of.setdefault(r["claim_id"], r["entity_id"])
    people = {p["id"]: p for p in chunked_get("person", "id", set(speaker_of.values()), "id,name,company_id")}
    cos = {c["id"]: c["name"] for c in chunked_get("company", "id", {p.get("company_id") for p in people.values()},
                                                   "id,name")}
    out = []
    for c in claims:
        p = people.get(speaker_of.get(c["id"]))
        loc = c.get("locator") if isinstance(c.get("locator"), dict) else {}
        ev = events.get(c.get("event_id")) or {}
        quote, qkind = (c.get("quote"), "speaker") if c.get("quote") else (c.get("source_quote"), "source")
        out.append({"id": str(c["id"]), "text": c.get("claim_text"), "status": c.get("status"),
                    "tier": c.get("provenance_tier"), "sem_rank": c.get("_sem_rank"),
                    "speaker": p["name"] if p else None, "speaker_id": p["id"] if p else None,
                    "speaker_hint": None if p else loc.get("speaker"),
                    "company": cos.get(p.get("company_id")) if p else None,
                    "quote": quote or None, "quote_kind": qkind if quote else None, "locator": c.get("locator"),
                    "event_id": c.get("event_id"), "event_title": ev.get("title"),
                    "event_date": str(ev.get("event_date") or "")[:10] or None, "said_on": claim_day(c) or None,
                    "visibility": c.get("visibility"), "flags": claim_flags(c)})
    return out


def who(h: dict) -> str:
    if h["speaker"]:
        return f"{h['speaker']} ({h['company'] or 'company unlinked'})"
    return f"speaker unlinked (locator: {h['speaker_hint']})" if h["speaker_hint"] else "unattributed (room)"


def ask_line(h: dict, room: bool) -> str:
    q_ = f' — "{h["quote"]}"' if h["quote"] else ""
    flags = "".join(f" ⚠ {f}" for f in h["flags"])
    if room:
        return f"- [{h['status']}] {who(h)}: {h['text']}{q_} c:{h['id'][:8]}{flags}"
    where = f" ({h['event_title'][:40]}, {h['event_date']})" if h["event_title"] else ""
    tier = f"{h['tier']} · our earlier analysis" if h["tier"] == "model_inferred" else h["tier"]   # YED-576
    return f"- [{h['status']} · {tier}] {h['text']}{q_}{where} c:{h['id'][:8]}{flags}"


def coverage(room: list[dict]) -> dict:
    """Pure. Breadth of the room block (not convergence: N people saying it is not N people agreeing)."""
    days = sorted(d for d in (h["event_date"] or h["said_on"] for h in room) if d)
    return {"room_claims": len(room),
            "speakers": len({h["speaker_id"] or f"hint:{h['speaker_hint']}" for h in room
                             if h["speaker_id"] or h["speaker_hint"]}),
            "companies": len({h["company"] for h in room if h["company"]}),
            "events": len({h["event_id"] for h in room if h["event_id"]}),
            "date_range": [days[0], days[-1]] if days else None}


def ask_fill(room: list[dict], web: list[dict], budget: int) -> tuple[list[dict], list[dict], int]:
    """Pure. Rank order within each block; the room block may spend ASK_ROOM_SHARE of the budget, the web block
    takes what is left (at most ASK_WEB_MAX lines). Returns (room kept, web kept, cut count)."""
    used, keep_r, keep_w, cut = 0, [], [], 0
    for h in room:
        t = tokens(ask_line(h, True))
        if used + t > budget * ASK_ROOM_SHARE:
            cut += 1
            continue
        used += t
        keep_r.append(h)
    for h in web:
        t = tokens(ask_line(h, False))
        if len(keep_w) >= ASK_WEB_MAX or used + t > budget:
            cut += 1
            continue
        used += t
        keep_w.append(h)
    return keep_r, keep_w, cut


def by_event(room: list[dict]) -> list[dict]:
    """Pure. Room claims grouped by event; groups ordered by their best-ranked claim (fork 3), rank order inside.
    The date stays on each heading."""
    groups: dict[str, list[dict]] = {}
    for h in room:
        groups.setdefault(h["event_id"] or "", []).append(h)
    best = lambda c: c.get("sem_rank") or 10 ** 9
    out = [{"event_id": k or None, "title": g[0]["event_title"], "date": g[0]["event_date"] or g[0]["said_on"],
            "best_rank": best(min(g, key=best)), "claims": sorted(g, key=best)} for k, g in groups.items()]
    return sorted(out, key=lambda g: g["best_rank"])


def render_ask(question: str, filt: dict, room: list[dict], web: list[dict], cov: dict, audit_line: str) -> str:
    """Pure. Markdown: header, Coverage, Rooms (by event, best-ranked event first; rank order inside), Web and
    earlier analysis (YED-576: model_inferred = our own earlier synthesis, labelled as such),
    audit."""
    excl, excl_d = len(filt["exclude_events"]), len(filt.get("exclude_documents") or [])
    head = (f"# Ask: \"{question}\" · before {filt['before'] or 'any date'} · {excl} event{'s' if excl != 1 else ''} "
            f"excluded · {excl_d} document{'s' if excl_d != 1 else ''} excluded · {len(room)} room / {len(web)} web claims")
    dr = f"{cov['date_range'][0]} → {cov['date_range'][1]}" if cov["date_range"] else "no dates"
    lines = [head, "", f"**Coverage:** {cov['room_claims']} room claims · {cov['speakers']} speakers · "
             f"{cov['companies']} companies · {cov['events']} events · {dr}", "", "## Rooms", ""]
    for g in by_event(room):
        lines += [f"### {g['title'] or '(no event)'} · {g['date'] or 'undated'}"]
        lines += [ask_line(h, True) for h in g["claims"]] + [""]
    if not room:
        lines += ["- (no room claims)", ""]
    lines += ["## Web and earlier analysis", ""] + ([ask_line(h, False) for h in web] or ["- (none)"]) + ["", f"_{audit_line}_"]
    return "\n".join(lines)


def ask(question: str, before: str | None, exclude_events: list[str], budget: int,
        exclude_documents: list[str] = (), usage: tuple[str, str] | None = None,
        include_doubtful: bool = False) -> tuple[str, dict]:
    """usage = (consumer, documents.uuid): log the room claims this call printed as claim_usage (YED-567 wiring).
    Web-block claims are never logged: the workflows hand only the room block on."""
    excl = {str(e) for e in exclude_events}
    excl_d = frozenset(str(d) for d in exclude_documents)
    rows, events, srch = ask_search(question, before, excl, excl_d, include_doubtful)
    room_all, web_all = partition(hydrate(rows, events))      # hydrate first: line length sets the budget fill
    room, web, cut = ask_fill(room_all, web_all, budget)
    cov = coverage(room)
    t = srch["tries"]
    used = sum(tokens(ask_line(h, True)) for h in room) + sum(tokens(ask_line(h, False)) for h in web)
    drops = t[-1]["drops"]
    usage_res = log_usage([h["id"] for h in room], usage[1], usage[0]) if usage else None
    audit_line = (f"AUDIT · mode=ask · room hits " + ", ".join(f"{x['room']}@{x['match_count']}" for x in t)
                  + f" (stopped at match_count={t[-1]['match_count']}, {t[-1]['hits']} hits, rpc {t[-1]['rpc_status']})"
                  + " · " + "; ".join(f"@{x['match_count']} {x['semantic']}" for x in t) + f" · {t[-1].get('doubtful', 'doubtful: n/a')}"
                  + f" · dropped: {drops['not_before']} not-before, {drops['excluded_event']} excluded-event, "
                  f"{drops['excluded_document']} excluded-document, "
                  f"{drops['job_lens']} job-lens, {drops['rejected']} rejected, {drops.get('doubtful', 0)} doubtful, {drops['cut_room']} room beyond top-{ASK_TOP_ROOM}, {drops['cut_web']} web beyond top-{ASK_TOP_WEB} · kept {len(room)} room/{len(web)} web, "
                  f"{cut} cut · tokens {used}/{budget} · recency weight 0 · "
                  + (f"usage={usage_res} (consumer {usage[0]}, room claims only)" if usage
                     else "read-only (no usage logged)"))
    filt = {"before": before, "exclude_events": sorted(excl), "exclude_documents": sorted(excl_d)}
    data = {"question": question, "filters": filt, "coverage": cov,
            "rooms": by_event(room), "web": web,
            "audit": {"tries": t, "kept_room": len(room), "kept_web": len(web), "cut": cut, "tokens": used,
                      "budget": budget, "usage": usage_res, "audit_line": audit_line}}
    md = render_ask(question, filt, room, web, cov, audit_line)
    banner = degraded_banner([x["semantic"] for x in t] + [t[-1].get("doubtful", "")])
    return (f"{banner}\n\n{md}" if banner else md), data


# ---- usage logging (YED-262)-------------------------------------------------------------------

def usage_plan(kept_ids: list[str], document_id: str | None, existing: set[str],
               consumer: str) -> tuple[list[dict], str | None]:
    """Pure. claim_usage rows to log for one pack read -> (rows, skip_reason). Read-before-write:
    kept claims already linked to this document are dropped (unique (claim_id, document_id)), so a
    re-run is a no-op. A missing attribute is a REPORTED skip, never a guessed document id."""
    if not document_id:
        return [], "no --usage-document (attribute once the consuming document id is known)"
    if not kept_ids:
        return [], "no kept claims"
    rows = [{"claim_id": cid, "document_id": document_id, "consumer": consumer}
            for cid in kept_ids if cid not in existing]
    if not rows:
        return [], "already logged for this document"
    return rows, None


def sidecar_event(seed: dict) -> str | None:
    """YED-498. The event the sidecar is bound to: the seed's raw `event_title`, slugged by the one shared slugger,
    so it always matches stage-research's check. A legacy seed's `event` (a slug or Notion page id) still works."""
    if seed.get("event_title"):
        return event_slug(seed["event_title"]) or None
    return seed.get("event") or None


def sidecar_warning(seed: dict) -> str | None:
    """Pure. The warning main() prints when the sidecar would be bound to no event, else None."""
    if sidecar_event(seed):
        return None
    return "  ⚠️ seed has no `event` — Step 4.2b will refuse this sidecar (usage NOT LOGGED)"


def usage_sidecar(kept_ids: list[str], lens: str, now: str, event: str | None) -> dict:
    """Pure. The `<out>.usage.json` body: kept claim ids (deduped, order kept), lens, the event it was pulled
    for (the seed's `event`: the event slug or Notion page id) and a timestamp — IDS ONLY, never claim text.
    stage-research refuses a sidecar bound to another event, another lens, or older than 12 h (YED-262 review)."""
    return {"claim_ids": list(dict.fromkeys(str(c) for c in kept_ids)), "lens": lens, "event": event,
            "generated_at": now}


# Idempotent at the database too, not only by read-before-write: a concurrent writer that lands the same
# (claim_id, document_id) between our read and our POST is skipped by Postgres, never a 409 that fails the batch.
# guard_body reads the table from before the '?', so the PII guard still checks these rows as claim_usage.
USAGE_WRITE_PATH = "claim_usage?on_conflict=claim_id,document_id"
USAGE_PREFER = "resolution=ignore-duplicates,return=minimal"


def log_usage(kept_ids: list[str], document_id: str, consumer: str, *, get_fn=None, write_fn=None) -> str:
    """Write claim_usage via spine_client (ADR-9; on the allowlist). Best-effort but LOUD: the
    outcome lands on the audit line either way, a failure prints to stderr, and the pack itself
    never fails because logging did. get_fn / write_fn are injectable so substrate.py stage-research
    reuses this exact loop (with its Graph.get) instead of a second copy."""
    get_fn, write_fn = get_fn or get, write_fn or write
    existing_rows = get_fn(f"/claim_usage?document_id=eq.{q(document_id)}&select=claim_id&limit=2000")
    existing = {r["claim_id"] for r in (existing_rows or [])}
    rows, skip = usage_plan(kept_ids, document_id, existing, consumer)
    if skip:
        return f"not logged ({skip})"
    written = 0
    for i in range(0, len(rows), USAGE_BATCH):
        code, _body = write_fn(USAGE_WRITE_PATH, rows[i:i + USAGE_BATCH], prefer=USAGE_PREFER)
        if code not in (200, 201):
            print(f"  ⚠️ claim_usage write failed ({code}) at rows {i}..{i + USAGE_BATCH} — usage NOT "
                  f"logged; the pack is unaffected. Re-run with the same --usage-document to retry "
                  f"(read-before-write skips what landed).", file=sys.stderr)
            return f"failed ({code})"
        written += len(rows[i:i + USAGE_BATCH])
    return f"logged {written}"


def _main_sidecar_check() -> tuple[str, bool]:
    """main() end to end with build_pack faked (no network): what --out ACTUALLY writes next to the pack."""
    import contextlib, io, shutil, tempfile
    g, real = globals(), build_pack
    tmp = tempfile.mkdtemp(prefix="yed262_")
    seed, out = os.path.join(tmp, "seed.json"), os.path.join(tmp, "demo-night.context-pack.md")
    with open(seed, "w", encoding="utf-8") as f:
        json.dump({"entities": [], "text": "x", "event": "demo-night"}, f)
    g["build_pack"] = lambda s, lens, budget, **k: ("# pack\n- Soxton raised $4M c:00000000", {
        "kept_claim_ids": ["00000000-0000-4000-9000-000000000001"], "audit_line": "AUDIT"}, 0)
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            rc = main(["--seed", seed, "--out", out])
        side = json.load(open(out + ".usage.json", encoding="utf-8"))
    except Exception:
        rc, side = -1, {}
    finally:
        g["build_pack"] = real
        shutil.rmtree(tmp, ignore_errors=True)
    good = (rc == 0 and set(side) == {"claim_ids", "lens", "event", "generated_at"}
            and side["claim_ids"] == ["00000000-0000-4000-9000-000000000001"] and side["lens"] == "event"
            and side["event"] == "demo-night" and "Soxton" not in json.dumps(side))
    return ("main --out: the sidecar written has exactly {claim_ids, lens, event, generated_at}, ids only", good)


def _doubtful_checks() -> list[tuple[str, bool]]:
    """YED-520 exclusion test: the event lens, the company lens (person hop + text pull included) and --ask, end to
    end over a stubbed network. Every flagged id stays out, every control stays in; then the two ways back in."""
    def row(i: str, tier: str) -> dict:
        return {"id": f"{i}0000000-0", "claim_text": f"Acme claim {i}", "claim_type": "fact", "provenance_tier": tier,
                "confidence": .7, "asserted_at": "2026-11-01T00:00:00Z", "event_id": "e1", "document_id": f"doc-{i}",
                "status": "approved", "metadata": {}}
    # a/b arrive by neighbourhood, c/d/1/2 by semantic search, e/f by the person hop, 3/4 only by the text pull
    rows = {i: row(i, "first_hand" if i in "1234" else "web_verified") for i in "abcdef1234"}
    verdict = {"b": "abstain", "d": "unsupported", "f": "unsupported", "2": "abstain", "4": "abstain", "a": "supported"}
    good, bad = {"a", "c", "e", "1", "3"}, {"b", "d", "f", "2", "4"}

    def run(fn, lookup_ok=True, only=None, missed=False):
        import types
        have = {i: r for i, r in rows.items() if only is None or i in only}

        def pick(ids: str) -> list[dict]:
            return [have[i] for i in ids if i in have]

        def flagged(path: str) -> list[dict]:
            return [{"id": rows[i]["id"], "judge_verdict": v} for i, v in verdict.items()
                    if v in DOUBTFUL_VERDICTS and rows[i]["id"] in path]
        routes = [                     # (substring of the path, reply); first match wins
            ("/rpc/entity_neighborhood", lambda p: {
                "events": [{"id": "e1", "kind": "attended", "title": "Demo", "event_date": "2026-11-01"}],
                "edges": [], "documents": [], "claims": pick("ab"), "hiring": []}),
            ("/rpc/match_claims_hybrid", lambda p: pick("cd12")),
            ("judge_verdict=in.", flagged),
            ("/company?name", lambda p: [{"id": "co1", "name": "Acme", "metadata": {}}]),
            ("/person?company_id", lambda p: [{"id": "p1", "name": "Ana", "title": "CTO"}]),
            ("entity_type=eq.person&role=in", lambda p: [{"claim_id": r["id"]} for r in pick("ef")]),
            ("/claim?claim_text=ilike", lambda p: pick("34")),
            # the empty-pack probes: unfiltered they always find the doubtful claims, filtered only a `missed` one
            ("/claim?event_id=in", lambda p: [{"id": "z"}] if missed or NOT_DOUBTFUL not in p else []),
            ("/claim_entity?entity_id=in", lambda p: [{"claim_id": "z"}] if missed or NOT_DOUBTFUL not in p else []),
            ("select=id,claim_text", lambda p: pick("ef")),
            ("select=id,quote", lambda p: [{"id": rows["a"]["id"], "quote": "maybe, in our case"}]),
        ]

        def fake_req(method, path, body=None, **kw):
            if "judge_verdict=in." in path and not lookup_ok:
                return 500, None
            return 200, next((reply(path) for key, reply in routes if key in path), [])
        g, real_req, real_dc = globals(), req, sys.modules.get("dockb_common")
        sys.modules["dockb_common"] = types.SimpleNamespace(embed_query=lambda t: [0.0], vec_literal=lambda v: "[0]")
        g["req"] = fake_req
        try:
            return fn()
        finally:
            g["req"] = real_req
            sys.modules.pop("dockb_common", None)
            if real_dc is not None:
                sys.modules["dockb_common"] = real_dc
    seed = {"entities": [{"type": "company", "name": "Acme"}], "text": "acme agents"}

    def shown(text: str) -> set[str]:
        return {i for i in rows if f"Acme claim {i}" in text}

    def labelled(text: str) -> set[str]:
        return shown("\n".join(ln for ln in text.splitlines() if "⚠ unverified" in ln))

    def pack(lens: str, **k):
        return lambda: build_pack(seed, lens, 6000, **k)
    ev, ev_a, _ = run(pack("event"))
    co, co_a, _ = run(pack("company"))
    ak, ak_d = run(lambda: ask("acme agents", None, [], 6000))
    inc, _, _ = run(pack("company", include_doubtful=True))
    ak_inc, _ = run(lambda: ask("acme agents", None, [], 6000, include_doubtful=True))
    down, down_a, _ = run(pack("event"), lookup_ok=False)
    ak_down, ak_down_d = run(lambda: ask("acme agents", None, [], 6000), lookup_ok=False)
    old = rows["a"]
    rows["a"] = {**old, "provenance_tier": "first_hand", "metadata": {"source_check": "overstated"}}
    over, _, _ = run(pack("event"))
    rows["a"] = {**old, "provenance_tier": "first_hand"}
    unchecked, _, _ = run(pack("event"))
    rows["a"] = old
    only_bad, _, rc_bad = run(pack("event"), only=bad)
    miss, _, rc_miss = run(pack("event"), only={"d"}, missed=True)
    return [
        ("doubtful (YED-520): event lens keeps every control and no flagged claim, ids included",
         shown(ev) == {"a", "c", "1"} and ev_a["doubtful_held"] == 3 and "doubtful: 3 held" in ev_a["audit_line"]
         and {k[0] for k in ev_a["kept_claim_ids"]} == {"a", "c", "1"}),
        ("doubtful: company lens too, person hop and text pull included",
         shown(co) == good and co_a["doubtful_held"] == 5 and not labelled(co)),
        ("doubtful: --ask too, held before the relevance cut and counted",
         shown(ak) == {"c", "1"} and "2 doubtful" in ak_d["audit"]["audit_line"]),
        ("doubtful: --include-doubtful puts exactly the flagged claims back, each labelled unverified",
         shown(inc) == good | bad and labelled(inc) == bad and labelled(ak_inc) == {"d", "2"}),
        ("doubtful: a failed verdict lookup is loud: claims stay, all labelled, partial-pack banner on",
         shown(down) == {"a", "b", "c", "d", "1", "2"} == labelled(down) and "CHECK FAILED" in down.splitlines()[0]
         and "CHECK FAILED" in down_a["doubtful"]),
        ("doubtful: the same failure on --ask reaches the markdown banner and the audit line that --json and stderr carry",
         "CHECK FAILED (4 claims unchecked" in ak_down.splitlines()[0]
         and "CHECK FAILED (4 claims unchecked" in ak_down_d["audit"]["audit_line"] and labelled(ak_down) == set("cd12")),
        ("source check (YED-653): the event pack marks an overstated room claim, with what was said, and an unchecked one",
         any("Acme claim a" in ln and "⚠ overstated" in ln and 'said: "maybe, in our case"' in ln for ln in over.splitlines())
         and any("Acme claim a" in ln and "⚠ wording unchecked" in ln for ln in unchecked.splitlines())),
        ("doubtful: a pack left empty only by this filter says so and is not a retrieval failure",
         rc_bad == 0 and "are unverified, so none is shown" in only_bad and "RETRIEVAL FAILURE" not in only_bad),
        ("doubtful: one doubtful hit does not hide a real retrieval failure (a sound claim exists but was not pulled)",
         rc_miss == 5 and "RETRIEVAL FAILURE" in miss and "so none is shown" not in miss),
    ]


def selftest() -> bool:
    """Offline (no network): the job-lens isolation contract (YED-149)."""
    nb = {"events": [{"id": "e1", "kind": "attended", "title": "Demo Night", "event_date": "2026-09-01"},
                     {"id": "r1", "kind": "role_posted", "title": "AE — Harvey", "event_date": "2026-09-20"},
                     {"id": "r2", "kind": "role_posted", "title": "CSM — Harvey", "event_date": "2026-09-22"},
                     {"id": "a1", "kind": "application", "title": "Applied — Harvey", "event_date": "2026-09-23"}],
          "edges": [{"event_id": i, "entity_type": "company", "entity_id": "co1", "role": "subject", "name": "Harvey"}
                    for i in ("e1", "r1", "r2", "a1")],
          "claims": [{"id": "c1", "event_id": "a1"}, {"id": "c2", "event_id": "e1"}], "documents": []}
    kept, hiring, path = isolate_job_lens(nb, {"co1": "Harvey"})
    rpc_kept, rpc_hiring, rpc_path = isolate_job_lens({**nb, "hiring": [{"name": "Harvey", "roles": 6, "tier_a": 2,
                                                                          "tier_b": 4, "latest_posted": "2026-09-22"}]}, {})
    checks = [
        ("no job-lens kind in the ledger", [e["id"] for e in kept["events"]] == ["e1"]),
        ("job-lens edges + claims dropped", {x["event_id"] for x in kept["edges"]} == {"e1"}
         and [c["id"] for c in kept["claims"]] == ["c2"]),
        ("client-side count: roles only, never applications", hiring == [{"company_id": "co1", "name": "Harvey", "roles": 2,
                                                                          "latest_posted": "2026-09-22"}]),
        ("client-side path is labelled partial", path.startswith("client-side")),
        ("rpc hiring wins + labelled", rpc_path == "rpc (0011)" and rpc_hiring[0]["roles"] == 6),
        ("count line format", hiring_lines(rpc_hiring) == ["- **Harvey** — 6 tracked roles (A:2 B:4), latest posted 2026-09-22"]),
        ("no seed company -> no hiring lines", isolate_job_lens(nb, {})[1] == []),
        ("rest-fallback path is labelled as such, never 'partial'",
         isolate_job_lens({**nb, "hiring": [], "_hiring_path": "rest-fallback"}, {"co1": "Harvey"})[2]
         == "rest-fallback (no hiring counts)"),
    ]
    # ---- company lens (YED-260) — pure helpers on inline fixtures, no network --------------------
    w_ev, w_co = LENSES["event"], LENSES["company"]
    ranked = [{"id": "a", "_score": .9}, {"id": "b", "_score": .8}, {"id": "c", "_score": .7}]
    checks += [
        ("company lens: rel+prov up, sem down, w_use still 0 (ADR-10 decision 5)",
         w_co["rel"] > w_ev["rel"] and w_co["prov"] > w_ev["prov"] and w_co["sem"] < w_ev["sem"]
         and w_co["use"] == 0),
        ("company lens: weights still sum to 1", abs(sum(v for k, v in w_co.items() if k != "budget") - 1) < 1e-9),
        ("name_pattern: whole words only, case-insensitive, multi-space ok",
         bool(name_pattern("Seek").search("what Seek announced"))
         and not name_pattern("Seek").search("seeking")
         and not name_pattern("Seek").search("Seekr builds")
         and bool(name_pattern("Veris AI").search("when  VERIS   ai  shipped"))),
        ("text_match_qualifies: event overlap or person link required (PRD §9)",
         text_match_qualifies({"claim_text": "Seek ships X", "id": "t1", "event_id": "e1"}, "Seek", {"e1"}, set())
         and text_match_qualifies({"claim_text": "Seek ships X", "id": "t1", "event_id": None}, "Seek", set(), {"t1"})
         and not text_match_qualifies({"claim_text": "Seek ships X", "id": "t1", "event_id": None},
                                      "Seek", {"e1"}, set())
         and not text_match_qualifies({"claim_text": "Seeking teams", "id": "t1", "event_id": "e1"},
                                      "Seek", {"e1"}, set())),
        ("prioritize_company: specific first, score order kept in each bucket",
         [c["id"] for c in prioritize_company(ranked, {"b"})] == ["b", "a", "c"]),
        ("company_hop: no company seed -> empty, no network", company_hop([], {}) == ([], set(), [])),
        ("usage: consumers pinned to the check constraint (0009 + 0022's brief, published)",
         USAGE_CONSUMERS == ("event", "content", "job", "ideation", "dev", "brief", "published")),
        ("usage: no --usage-document is a reported skip, never a guessed id",
         usage_plan(["c1"], None, set(), "event")[1].startswith("no --usage-document")),
        ("usage: no kept claims is a reported skip", usage_plan([], "d1", set(), "event")[1] == "no kept claims"),
        ("usage: rows carry exactly the allowed claim_usage keys",
         usage_plan(["c1", "c2"], "d1", set(), "event")[0]
         == [{"claim_id": "c1", "document_id": "d1", "consumer": "event"},
             {"claim_id": "c2", "document_id": "d1", "consumer": "event"}]),
        ("usage: read-before-write — already-logged claims dropped (idempotent re-run)",
         usage_plan(["c1", "c2"], "d1", {"c1"}, "event") == ([{"claim_id": "c2", "document_id": "d1",
                                                                  "consumer": "event"}], None)
         and usage_plan(["c1"], "d1", {"c1"}, "event") == ([], "already logged for this document")),
        ("usage sidecar (YED-498): a seed's raw event_title is slugged by the shared slugger; legacy event still works",
         sidecar_event({"event_title": "Demo & Night", "event": "ignored"}) == "demo-and-night"
         and sidecar_event({"event": "420d3699c2db81ff"}) == "420d3699c2db81ff" and sidecar_event({}) is None),
        ("usage sidecar warning: a seed with only event_title is not warned",
         sidecar_warning({"event_title": "Demo Night"}) is None),
        ("usage sidecar warning: a seed with only legacy event is not warned",
         sidecar_warning({"event": "demo-night"}) is None),
        ("usage sidecar warning: a seed with neither is warned",
         "seed has no `event`" in (sidecar_warning({}) or "")),
        ("usage sidecar: ids + lens + event + timestamp ONLY — no claim text, deduped in order",
         usage_sidecar(["c2", "c1", "c2"], "event", "2026-11-05T00:00:00Z", "demo-night")
         == {"claim_ids": ["c2", "c1"], "lens": "event", "event": "demo-night", "generated_at": "2026-11-05T00:00:00Z"}),
        ("usage: the write is idempotent at the database (on_conflict on the unique pair + ignore-duplicates)",
         USAGE_WRITE_PATH == "claim_usage?on_conflict=claim_id,document_id" and "ignore-duplicates" in USAGE_PREFER),
    ]
    # ---- YED-567: rank fix + ask mode — pure helpers on inline fixtures, no network ------------------
    w_sem = {"sem": 1.0, "rel": 0.0, "rec": 0.0, "prov": 0.0, "conf": 0.0, "use": 0.0}
    def sem_top(n_nb: int) -> float:
        nb_ = [{"id": f"n{i}", "_direct": True} for i in range(n_nb)]
        sem_ = [{"id": f"s{i}", "_sem_rank": i} for i in range(1, 31)]
        return {c["id"]: c["_score"] for c in score_claims(nb_ + sem_, set(), set(), w_sem)}["s1"]
    both = score_claims([{"id": "x", "_direct": True, "_sem_rank": 2}, {"id": "y", "_sem_rank": 1}], set(), set(), w_sem)
    d = lambda i, ev=None, tier="first_hand", st="approved", at=None, ca=None, md=None: {
        "id": i, "event_id": ev, "provenance_tier": tier, "status": st, "asserted_at": at, "created_at": ca,
        "metadata": md or {}}
    rows = [d("a", "e1", at="2026-11-02T00:00:00+00:00"), d("b", "e2", at="2026-11-25T00:00:00+00:00"),
            d("c", "e3", ca="2026-11-01T09:00:00+00:00"), d("u", "e1"), d("x", "eX", at="2026-10-01T00:00:00+00:00"),
            d("j", "ej", at="2026-10-01T00:00:00+00:00"), d("r", "e1", st="rejected", at="2026-10-01T00:00:00+00:00")]
    kept_f, drops_f = ask_filter(rows, "2026-11-20", {"eX"}, {"ej"})
    part_r, part_w = partition([d("w1", tier="reference"), d("f1"), d("w2", tier="web_verified"),
                                d("m1", tier="email_signal"), d("f2")])
    hyd = lambda i, ev, date, sp=None, hint=None, co=None, tier="first_hand", rk=None: {
        "id": i + "0000000-x", "text": f"claim {i}", "status": "approved", "tier": tier, "speaker": sp, "sem_rank": rk,
        "speaker_id": sp and f"p-{sp}", "speaker_hint": hint, "company": co, "quote": None, "event_id": ev,
        "event_title": f"Event {ev}", "event_date": date, "said_on": date, "flags": []}
    rm = [hyd("a", "e1", "2026-11-02", sp="Ana", co="Visdom", rk=3), hyd("b", "e2", "2026-11-10", hint="Bo", rk=5),
          hyd("c", "e1", "2026-11-02", sp="Ana", co="Visdom", rk=1), hyd("d", "e3", "2026-09-01", rk=2)]
    cut_rows = [{"id": f"k{i}", "_sem_rank": i} for i in (70, 3, 61, 1, 60, 2)]
    cut_kept, cut_n = relevance_cut(cut_rows, top=3)
    def fake_search(hits, exclude_docs=frozenset()):
        """ask_search on a fake RPC (same hits at every match_count) and no hydration GETs. -> (kept, srch)."""
        g, saved = globals(), {k: globals()[k] for k in ("rpc", "chunked_get", "doubt_verdicts")}
        import types
        fake_dc = types.SimpleNamespace(embed_query=lambda t: [0.0], vec_literal=lambda v: "[0]")
        real_dc = sys.modules.get("dockb_common")
        sys.modules["dockb_common"] = fake_dc
        g["rpc"], g["chunked_get"] = (lambda name, args: (200, hits)), (lambda *a, **k: [])
        g["doubt_verdicts"] = lambda ids: ({}, set())
        try:
            kept_, _, srch = ask_search("q", None, set(), exclude_docs)
        finally:
            g.update(saved)
            if real_dc is not None:
                sys.modules["dockb_common"] = real_dc
            else:
                sys.modules.pop("dockb_common", None)
        return kept_, srch
    def block_case():
        """ask_search's per-block cut: 100 web hits ranked 1..100, then 70 room hits 101..170."""
        hits = ([{"id": f"w{i}", "provenance_tier": "web_verified", "status": "approved"} for i in range(1, 101)]
                + [{"id": f"r{i}", "provenance_tier": "first_hand", "status": "approved"} for i in range(1, 71)])
        kept_, srch = fake_search(hits)
        d_ = srch["tries"][-1]["drops"]
        return kept_, srch["tries"][-1]["room"], {"cut_room": d_["cut_room"], "cut_web": d_["cut_web"]}, len(srch["tries"])
    block_kept, block_room, block_cuts, block_tries = block_case()
    room_hit = lambda i, doc=None: {"id": f"r{i}", "provenance_tier": "first_hand", "status": "approved",
                                    "document_id": doc}
    _, thin_srch = fake_search([room_hit(i) for i in range(1, 6)])
    # the brief's own 3 claims rank 1..3; excluding its document lets r4..r11 fill the top 8
    ex_kept, ex_srch = fake_search([room_hit(i, "doc-own" if i <= 3 else "doc-other") for i in range(1, 21)],
                                   frozenset({"doc-own"}))
    def ask_usage_case(usage):
        """ask() end to end with search + hydration faked and spine reads/writes captured: what usage writes."""
        g = globals()
        saved = {k: g[k] for k in ("ask_search", "hydrate", "get", "write")}
        writes: list = []
        rows_ = ([{"id": f"room-{i}", "provenance_tier": "first_hand", "_sem_rank": i} for i in (1, 2)]
                 + [{"id": "web-1", "provenance_tier": "web_verified", "_sem_rank": 3}])
        g["ask_search"] = lambda *a, **k: (rows_, {}, {"tries": [{"match_count": 200, "rpc_status": 200, "hits": 3,
                                                                   "room": 2, "semantic": "semantic: ok (rpc kw12→200) n=3",
                                                                   "drops": {"not_before": 0, "excluded_event": 0,
                                                                             "excluded_document": 0, "job_lens": 0,
                                                                             "rejected": 0, "cut_room": 0, "cut_web": 0}}]})
        g["hydrate"] = lambda claims, events: [hyd("x", None, "2026-11-01", tier=c["provenance_tier"],
                                                   rk=c["_sem_rank"]) | {"id": c["id"]} for c in claims]
        g["get"] = lambda path: []
        g["write"] = lambda path, rows, prefer=None: (writes.append((path, rows, prefer)) or (201, None))
        try:
            md, data = ask("q", None, [], 6000, [], usage)
        finally:
            g.update(saved)
        return data["audit"], writes
    use_audit, use_writes = ask_usage_case(("brief", "doc-brief"))
    ro_audit, ro_writes = ask_usage_case(None)
    def argv_rejected(argv) -> bool:
        import contextlib, io
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                main(argv)
        except SystemExit as e:
            return e.code == 2
        return False
    md_ = render_ask("q", {"before": None, "exclude_events": []}, rm, [], coverage(rm), "AUDIT")
    mi_r, mi_w = partition([d("mi", tier="model_inferred"), d("f9")])           # YED-576: retiered analysis
    md_mi = render_ask("q", {"before": None, "exclude_events": []}, rm,
                       [hyd("m", "e1", "2026-11-02", tier="model_inferred"), hyd("v", None, None, tier="web_verified")],
                       coverage(rm), "AUDIT")
    many_w = [hyd(f"w{i}", None, None, tier="web_verified") for i in range(30)]
    fr, fw, fcut = ask_fill(rm, many_w, 6000)
    checks += [
        ("rank fix: neighbourhood size can't push down the semantic rank (0 vs 50 nb claims ahead -> same sem)",
         sem_top(0) == sem_top(50) == 1.0),
        ("rank fix: a neighbourhood claim keeps its own semantic rank (rank 1 > rank 2, insertion order ignored)",
         {c["id"]: c["_score"] for c in both}["y"] > {c["id"]: c["_score"] for c in both}["x"] > 0),
        ("ask --before: asserted_at < day kept, created_at used when asserted_at is null, undated fails closed",
         [c["id"] for c in kept_f] == ["a", "c"] and drops_f["not_before"] == 2),
        ("ask --exclude-event + job-lens events + rejected are dropped and counted",
         drops_f == {"rejected": 1, "excluded_event": 1, "excluded_document": 0, "job_lens": 1, "not_before": 2}),
        ("ask: no --before keeps undated claims", [c["id"] for c in ask_filter([d("u", "e1")], None, set(), set())[0]]
         == ["u"]),
        ("ask partition: room = first_hand only; web = every other tier, PROV order",
         [c["id"] for c in part_r] == ["f1", "f2"] and [c["id"] for c in part_w] == ["w2", "m1", "w1"]),
        ("ask flags: do_not_publish and email_signal kept but flagged; plain claim unflagged",
         claim_flags(d("z", tier="web_verified", md={"do_not_publish": True})) == ["do-not-publish"]
         and claim_flags(d("z", tier="email_signal")) == ["private: email_signal"]
         and claim_flags(d("z", tier="web_verified")) == []),
        ("ask flags (YED-653): a room claim is flagged until checked; only 'supported' clears it",
         claim_flags(d("z")) == ["wording unchecked"] and claim_flags(d("z", md={"source_check": "supported"})) == []
         and claim_flags(d("z", md={"source_check": "overstated"})) == ["overstated: use the speaker's line"]),
        ("ask render: event groups ordered by best-ranked claim (not date), date on each heading; locator hint shown",
         md_.index("### Event e1 · 2026-11-02") < md_.index("### Event e3 · 2026-09-01")
         < md_.index("### Event e2 · 2026-11-10")
         and "speaker unlinked (locator: Bo)" in md_ and "Ana (Visdom): claim a" in md_),
        ("ask labels (YED-576): no speaker and no locator hint -> 'unattributed (room)'; 'speaker unlinked' is gone "
         "from that case",
         "] unattributed (room): claim d" in md_ and "speaker unlinked:" not in md_),
        ("ask (YED-576): a model_inferred claim leaves Rooms, renders under 'Web and earlier analysis' with an honest "
         "tier label; web tiers unchanged; no 'Web says' heading",
         [c["id"] for c in mi_r] == ["f9"] and [c["id"] for c in mi_w] == ["mi"]
         and "## Web and earlier analysis" in md_mi and "## Web says" not in md_mi
         and "[approved · model_inferred · our earlier analysis] claim m" in md_mi
         and "[approved · web_verified] claim v" in md_mi
         and md_mi.index("## Rooms") < md_mi.index("## Web and earlier analysis") < md_mi.index("claim m")),
        ("ask ordering: claims inside a group in rank order; group best_rank carried in JSON",
         [h["id"][0] for h in by_event(rm)[0]["claims"]] == ["c", "a"]
         and [g["best_rank"] for g in by_event(rm)] == [1, 2, 5]
         and md_.index("claim c") < md_.index("claim a")),
        ("ask relevance cut: top N by fused rank kept in rank order, the rest counted",
         [c["id"] for c in cut_kept] == ["k1", "k2", "k3"] and cut_n == 3
         and relevance_cut(cut_rows[:2], top=60) == ([cut_rows[1], cut_rows[0]], 0)
         and (ASK_TOP_ROOM, ASK_TOP_WEB) == (8, 30)),
        ("ask relevance cut is per block: 100 web claims ranked ahead can't push room claims out (room top 8)",
         block_room == 8 and block_cuts == {"cut_room": 62, "cut_web": 70}
         and [c["id"] for c in block_kept][:3] == ["w1", "w2", "w3"]),
        ("ask retry: a full top-8 room block stops at the first match_count; a thin one retries once",
         block_tries == 1 and len(thin_srch["tries"]) == 2 and ASK_MIN_ROOM == ASK_TOP_ROOM),
        ("ask --exclude-document: an event-less brief's own claims are dropped and counted; the rest still fill top 8",
         ex_srch["tries"][-1]["drops"]["excluded_document"] == 3
         and [c["id"] for c in ex_kept] == [f"r{i}" for i in range(4, 12)]
         and [c["id"] for c in ask_filter([d("n", None) | {"document_id": None}, d("o", None) | {"document_id": "X"}],
                                          None, set(), set(), frozenset({"X"}))[0]] == ["n"]),
        ("ask --log-usage: one claim_usage row per ROOM claim printed (never web), consumer + doc as passed, guarded path",
         len(use_writes) == 1 and use_writes[0][0] == USAGE_WRITE_PATH and use_writes[0][2] == USAGE_PREFER
         and use_writes[0][1] == [{"claim_id": "room-1", "document_id": "doc-brief", "consumer": "brief"},
                                  {"claim_id": "room-2", "document_id": "doc-brief", "consumer": "brief"}]
         and use_audit["usage"] == "logged 2"
         and use_audit["audit_line"].endswith("usage=logged 2 (consumer brief, room claims only)")),
        ("ask without --log-usage writes nothing and says read-only",
         ro_writes == [] and ro_audit["usage"] is None and ro_audit["audit_line"].endswith("read-only (no usage logged)")),
        ("ask args: --log-usage needs --usage-document; --exclude-document is --ask only; content/brief accepted",
         argv_rejected(["--ask", "q", "--log-usage", "brief"])
         and argv_rejected(["--seed", "s.json", "--exclude-document", "d1"])
         and argv_rejected(["--ask", "q", "--log-usage", "nope", "--usage-document", "d1"])
         and {"brief", "content"} <= set(USAGE_CONSUMERS)),
        ("ask coverage: room claims · speakers (linked + locator) · companies · events · date range",
         coverage(rm) == {"room_claims": 4, "speakers": 2, "companies": 1, "events": 3,
                          "date_range": ["2026-09-01", "2026-11-10"]} and "**Coverage:** 4 room claims" in md_),
        ("ask fill: web block capped at ASK_WEB_MAX, room kept whole when it fits",
         len(fr) == 4 and len(fw) == ASK_WEB_MAX and fcut == 30 - ASK_WEB_MAX),
    ]
    # ---- YED-572: keyword-safe query text + the retry ladder + loud audit — fake rpc, no network --------------
    def fake(statuses):
        seen: list = []
        def f(name, args):
            seen.append(args["query_text"])
            s = statuses[len(seen) - 1]
            if isinstance(s, Exception):
                raise s
            return (s, [{"id": "h1"}, {"id": "h2"}]) if s == 200 else (s, '{"code":"57014"}')
        return f, seen
    q88 = "shipping AI agents to production safely: governance, guardrails and evals around coding agents"
    saved = os.environ.pop(KW_OR_ENV, None)             # the switch must not change what these fixtures mean
    f1, s1 = fake([500, 200]);            r1, a1 = hybrid("[0]", q88, {"match_count": 5}, rpc_fn=f1)
    f2, s2 = fake([500, 500, 200]);       r2, a2 = hybrid("[0]", q88, {"match_count": 5}, rpc_fn=f2)
    f3, _ = fake([500, 500, 500]);        r3, a3 = hybrid("[0]", q88, {"match_count": 5}, rpc_fn=f3)
    f4, _ = fake([TimeoutError("t"), 200]); r4, a4 = hybrid("[0]", q88, {}, rpc_fn=f4)
    try:
        f5, s5 = fake([200]); _, a5 = hybrid("[0]", q88, {}, rpc_fn=f5)
        os.environ[KW_OR_ENV] = "1"
        f6, s6 = fake([500, 200]); _, a6 = hybrid("[0]", q88, {}, rpc_fn=f6)
    finally:
        os.environ.pop(KW_OR_ENV, None)
        if saved is not None:
            os.environ[KW_OR_ENV] = saved
    checks += [
        ("kw OR switch: off by default (words need all to match, rung kw12); on -> joined with or, rung says so",
         a5 == [("kw12", 200)] and " or " not in s5[0] and a6 == [("kw12-or", 500), ("kw6-or", 200)]
         and s6[1] == "shipping or ai or agents or production or safely or governance"),
        ("kw OR text: a literal 'or' in the question is dropped, one word has no operator, nothing left -> None",
         keyword_text("this or that evals", 12, True) == "evals" and keyword_text("the of", 12, True) is None
         and keyword_text("evals or guardrails", 12, True) == "evals or guardrails"),
        ("kw text: punctuation and operators gone, stopwords dropped, deduped, capped at n words",
         keyword_text(q88, 12) == "shipping ai agents production safely governance guardrails evals around coding"
         and keyword_text('"quoted" -negated this or that', 12) == "quoted negated"
         and keyword_text(q88, 6) == "shipping ai agents production safely governance"
         and keyword_text("the of: and, ...", 12) is None and keyword_text("", 6) is None),
        ("kw text: a 2,376-char seed collapses to <=12 words", len((keyword_text("word " * 50 + "x" * 2300, 12)
                                                                    or "").split()) <= 12),
        ("ladder: 500 then 200 -> retried with the 6-word text, rows returned, both statuses kept",
         r1 == [{"id": "h1"}, {"id": "h2"}] and a1 == [("kw12", 500), ("kw6", 200)]
         and s1 == [keyword_text(q88, 12), keyword_text(q88, 6)]),
        ("ladder: 500 x2 -> dense-only rung sends query_text null", a2[-1] == ("dense-only", 200) and s2[-1] is None
         and len(r2) == 2),
        ("ladder: every rung fails -> None, three statuses; an exception counts as a failed rung",
         r3 is None and [s for _, s in a3] == [500, 500, 500] and a4 == [("kw12", "TimeoutError"), ("kw6", 200)]),
        ("audit: ok / RETRIED / FAILED dense-only / FAILED none are distinct and carry every status",
         semantic_audit([("kw12", 200)], [1] * 30) == "semantic: ok (rpc kw12→200) n=30"
         and semantic_audit(a1, r1) == "semantic: RETRIED (rpc kw12→500, kw6→200) n=2"
         and semantic_audit(a2, r2) == "semantic: FAILED (rpc 500 ×2, dense-only fallback n=2) "
                                       "[kw12→500, kw6→500, dense-only→200]"
         and semantic_audit(a3, r3) == "semantic: FAILED (rpc kw12→500, kw6→500, dense-only→500) n=0, no semantic half"),
        ("banner: FAILED (dense-only or none) -> one partial-pack line carrying the token; ok / RETRIED -> none",
         degraded_banner([semantic_audit(a2, r2)]) == "> ⚠ Graph search degraded: " + semantic_audit(a2, r2)
         + ". Treat this pack as partial."
         and degraded_banner(["semantic: ok (rpc kw12→200) n=200", semantic_audit(a3, r3)]).count("FAILED") == 1
         and degraded_banner([semantic_audit(a1, r1), "semantic: ok (rpc kw12→200) n=30"]) is None
         and degraded_banner(["semantic: skipped (no seed text)"]) is None),
    ]
    checks += [_main_sidecar_check()] + _doubtful_checks()
    for name, good in checks:
        print(f"  {'✓' if good else '✗'} {name}")
    fail = sum(1 for _, g in checks if not g)
    print(f"selftest: {len(checks) - fail}/{len(checks)} pass")
    return fail == 0


def main(argv: list[str]) -> int:
    if "--selftest" in argv:
        return 0 if selftest() else 1
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--lens", choices=sorted(LENSES), default="event")
    ap.add_argument("--seed")
    ap.add_argument("--ask", help="a question; no entity seeds (YED-567). Read-only unless --log-usage is passed")
    ap.add_argument("--exclude-event", action="append", default=[], help="--ask: drop claims from this event uuid")
    ap.add_argument("--exclude-document", action="append", default=[],
                    help="--ask: drop claims from this documents.uuid (a staged pre-event brief has no event row)")
    ap.add_argument("--before", type=lambda s: dt.date.fromisoformat(s).isoformat(),
                    help="--ask: only claims said before YYYY-MM-DD (asserted_at, else created_at)")
    ap.add_argument("--include-doubtful", action="store_true",
                    help="put back claims the page judge marked unsupported or abstain, labelled unverified (YED-520)")
    ap.add_argument("--budget-tokens", type=int)
    ap.add_argument("--out")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--log-usage", choices=USAGE_CONSUMERS,
                    help="log kept claims as claim_usage rows (YED-262), e.g. --log-usage event")
    ap.add_argument("--usage-document",
                    help="documents.id the pack fed; required with --log-usage (claim_usage FK)")
    a = ap.parse_args(argv)
    if a.log_usage and not a.usage_document:
        ap.error("--log-usage needs --usage-document <documents.id> — claim_usage requires the "
                 "consuming document; without it the audit line will say 'not logged'")
    if a.ask:
        if a.seed or a.out:
            ap.error("--ask takes no --seed or --out (prints to stdout)")
        md, data = ask(a.ask, a.before, a.exclude_event, a.budget_tokens or LENSES["event"]["budget"],
                       a.exclude_document, (a.log_usage, a.usage_document) if a.log_usage else None,
                       include_doubtful=a.include_doubtful)
        print(json.dumps(data, indent=1) if a.json else md)
        print(data["audit"]["audit_line"], file=sys.stderr)
        return 0
    if a.exclude_event or a.exclude_document or a.before:
        ap.error("--exclude-event / --exclude-document / --before apply to --ask only")
    if not a.seed:
        ap.error("--seed is required (or use --ask \"<question>\")")
    seed = json.load(open(a.seed, encoding="utf-8"))
    pack, audit, rc = build_pack(seed, a.lens, a.budget_tokens or LENSES[a.lens]["budget"],
                                 include_doubtful=a.include_doubtful)
    if a.log_usage:
        audit["usage"] = log_usage(audit["kept_claim_ids"], a.usage_document, a.log_usage)
        audit["audit_line"] += f" · usage={audit['usage']}"
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(pack)
        print(f"pack -> {a.out}")
        side = a.out + ".usage.json"          # YED-262: always, so Step 4.2 can log usage once the doc id exists
        try:
            now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            with open(side, "w", encoding="utf-8") as f:
                json.dump(usage_sidecar(audit["kept_claim_ids"], a.lens, now, sidecar_event(seed)), f)
            print(f"usage sidecar -> {side} ({len(audit['kept_claim_ids'])} claim ids)")
            warning = sidecar_warning(seed)
            if warning:
                print(warning, file=sys.stderr)
        except OSError as e:
            print(f"  ⚠️ usage sidecar NOT written ({e}) — Step 4.2 will report usage NOT LOGGED", file=sys.stderr)
    else:
        print(pack)
    print(audit["audit_line"], file=sys.stderr)
    if a.json:
        print(json.dumps(audit))
    if rc == 5:
        print("RETRIEVAL FAILURE (exit 5): claims exist for these entities but none were kept.", file=sys.stderr)
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
