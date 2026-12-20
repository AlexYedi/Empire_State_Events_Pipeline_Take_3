#!/usr/bin/env python3
"""
build_0033_parity_fixture.py: write supabase/fixtures/0033_parity_queries.json, the 20 saved retrieval calls the 0033
rehearsal replays against the old and the new match_claims_hybrid (YED-452, plan step 0.3).

The fixture goes into a PUBLIC repo (invariant 4), so what it may hold is narrow (#519 review, amendment 1):
  * seeds come from EVENT-lens retrieve.py seed files only (public event invites). Never a company-lens or
    /interview-prep seed: JD text, interviewer names and target companies are private job-search context;
  * the invite text itself is NOT stored. Each call stores what retrieve.py actually sends: query_text =
    keyword_text(invite, 12) (the first rung of the YED-572 ladder: 12 lowercased content words) and the embedding of
    the full invite (384 floats, bge-small, normalized). Neither can be turned back into the invite;
  * the other shapes (long seed, ask-mode questions, entity and tier filters) use synthetic text written for this file;
  * entity filters are stored as public company / topic NAMES and resolved to ids on the target DB at run time.

    .venv/bin/python supabase/scripts/build_0033_parity_fixture.py <event-lens seed.json> ... [--out PATH]
"""
from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, ".claude", "scripts"))
from dockb_common import embed_query  # noqa: E402
from retrieve import KW_WORDS, keyword_text  # noqa: E402

OUT = os.path.join(REPO, "supabase", "fixtures", "0033_parity_queries.json")
EVENT_N = 30          # retrieve.py event lens: semantic_claims(text, ids, 30), candidate_n left at its default (40)
NON_EMAIL_TIERS = ["first_hand", "web_verified", "reference", "notion_prior", "model_inferred"]

# Synthetic text, written for this fixture (no seed, no private context).
LONG_SEED = " ".join([
    "This evening session looks at how engineering teams move AI agents from a promising prototype to a dependable",
    "production system. Speakers will cover retrieval augmented generation over vector databases, hybrid search that",
    "fuses dense embeddings with keyword ranking, evaluation harnesses that catch regressions before release, and the",
    "observability stack needed to trace a multi step agent run across tools and model calls. A second panel covers",
    "durable execution: what happens when a model call, an external API or a payment step fails halfway, and how",
    "workflow engines replay state so that nothing is charged twice. Expect a frank discussion of cost, latency and",
    "context window budgets, of when fine tuning beats prompt engineering, and of the open weight models that",
    "enterprise teams now serve on their own infrastructure or on specialised GPU clouds. The closing segment turns to",
    "go to market: how AI native startups price usage based products, how they sell to security conscious buyers in",
    "regulated industries, and what the first sales hire should look like. Founders, engineers, product leaders and",
    "investors working on agent infrastructure, developer tools, data platforms and applied machine learning are",
    "welcome. There will be live demos of coding agents shipping a bounded repository change end to end, a walk",
    "through of a knowledge factory that captures institutional knowledge for agents, and a short talk on how",
    "publishers are adapting as agents become the way readers find and summarise content on the web. Light food and",
    "drinks will be served, and there will be time for questions and networking with the speakers after each panel.",
    "Organisers ask attendees to bring one hard problem from their own stack, whether it is memory for long running",
    "agents, guardrails for tool use, measuring retrieval quality, or convincing a sceptical enterprise buyer that an",
    "autonomous system is safe to deploy, so the group can work through it together in small breakout circles.",
])
ASK_1 = "What did speakers say about evaluating retrieval quality for production RAG systems?"
ASK_2 = "How are enterprise teams deploying AI coding agents, and what slowed adoption?"


def call(cid: str, shape: str, source: str, embed_text: str, query_text: str | None, **args) -> dict:
    return {"id": cid, "shape": shape, "source": source, "query_text": query_text,
            "args": {"match_count": EVENT_N, **args},
            "embedding": [round(x, 7) for x in embed_query(embed_text)]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("seeds", nargs="+", help="event-lens seed.json files (public invites)")
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args()
    seeds = []
    for p in a.seeds:
        d = json.load(open(p, encoding="utf-8"))
        if d.get("lens") not in (None, "event") or not d.get("text"):
            sys.exit(f"REFUSED {p}: not an event-lens seed with invite text")
        slug = d.get("event") or os.path.basename(p).removesuffix(".seed.json")
        seeds.append((slug, d["text"]))
    if len(seeds) < 11:
        sys.exit(f"need 11 event-lens seeds, got {len(seeds)}")
    kw = KW_WORDS[0]
    calls = []
    for i, (slug, text) in enumerate(seeds[:11], 1):            # 1-11: the event lens, first rung, no filter
        calls.append(call(f"q{i:02d}", "event-lens, kw12 rung, no filter", f"event-lens seed: {slug}", text,
                          keyword_text(text, kw)))
    slug, text = seeds[0]
    calls.append(call("q12", "event-lens, dense-only rung (query_text null)", f"event-lens seed: {slug}", text, None))
    calls.append(call("q13", "long seed as query_text (YED-572 shape, ~2.4k chars)", "synthetic", LONG_SEED, LONG_SEED))
    slug, text = seeds[1]
    calls.append(call("q14", "filter_entity_ids (company + topic)", f"event-lens seed: {slug}", text,
                      keyword_text(text, kw), filter_entity_names=[["company", "LangChain"], ["topic", "Context Engineering"]]))
    slug, text = seeds[2]
    calls.append(call("q15", "filter_entity_ids (two companies)", f"event-lens seed: {slug}", text,
                      keyword_text(text, kw), filter_entity_names=[["company", "MongoDB"], ["company", "Temporal"]]))
    calls.append(call("q16", "filter_tiers ['first_hand'] + filter_statuses ['approved']", "synthetic", ASK_1,
                      keyword_text(ASK_1, kw), filter_tiers=["first_hand"], filter_statuses=["approved"]))
    calls.append(call("q17", "filter_tiers = every tier except email_signal; 2-word query_text (keyword-leg heavy, "
                      "many ts_rank_cd ties)", "synthetic", ASK_2, "coding agents", filter_tiers=NON_EMAIL_TIERS))
    calls.append(call("q18", "filter_visibility ['public_ok']", "synthetic", ASK_1, keyword_text(ASK_1, kw),
                      filter_visibility=["public_ok"]))
    calls.append(call("q19", "ask mode, match_count = candidate_n = 200", "synthetic", ASK_1, ASK_1,
                      match_count=200, candidate_n=200))
    calls.append(call("q20", "ask mode retry, match_count = candidate_n = 400", "synthetic", ASK_2, ASK_2,
                      match_count=400, candidate_n=400))
    doc = {
        "purpose": "0033 parity set (YED-452): 20 match_claims_hybrid calls replayed against the 0024 function and "
                   "0033 on the twin. Public content only: event-lens query words, synthetic text, embeddings, public "
                   "entity names. See supabase/scripts/build_0033_parity_fixture.py.",
        "embedding_model": "bge-small (dockb_common.embed_query, normalized, 384 dims)",
        "email_signal_gated": ["q16", "q17", "q18"],
        "calls": calls,
    }
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=1)
        f.write("\n")
    print(f"wrote {a.out}: {len(calls)} calls")
    return 0


if __name__ == "__main__":
    sys.exit(main())
