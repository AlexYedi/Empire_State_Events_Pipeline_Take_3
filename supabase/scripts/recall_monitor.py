#!/usr/bin/env python3
"""recall_monitor.py: weekly read-only check that graph search still finds what an exact search finds (YED-646).

match_claims_hybrid (0033) takes its nearest claims from an approximate index (HNSW). It was exact on the day it shipped;
it can drift as the graph grows. This compares the function with itself: the same call with every visibility value passed
as a filter takes the function's exact route, and everything else stays equal.

Queries: the unfiltered calls of the 0033 parity fixture, plus 50 claims sampled by ISO week (the same 50 all week).
Measures, per query:
  recall    share of the exact nearest candidate_n claims that the index route also returns
  overlap   share of the exact final results (keywords fused in) that the index route also returns
Also: the largest group of claims with an identical embedding (a group wider than candidate_n can crowd out others)
and the number of zero-length embeddings (they have no direction, so no distance).

Thresholds (60% confidence, Alex signs off): mean recall >= 0.98, no query below 0.95, mean overlap >= 0.95.
Not seen here: claims with no embedding, and a keyword half that is wrong in both routes. A sampled claim can find itself;
only the fixture calls resemble real questions.

A breach asks for a look; it changes nothing. Every query runs in topic_intel_compute.ro_q's read-only transaction.

Usage:  recall_monitor.py [--json-out F]     exit 0 ok, 3 breach, 1 could not measure
        recall_monitor.py --selftest         offline
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import topic_intel_compute as tic  # noqa: E402

FIXTURE = os.path.join(HERE, "..", "fixtures", "0033_parity_queries.json")
MEAN_RECALL, MIN_RECALL, MEAN_OVERLAP = 0.98, 0.95, 0.95
SAMPLE_N, CAND_N, TOP_N = 50, 40, 20
FILTERS = ("filter_entity_names", "filter_tiers", "filter_visibility", "filter_statuses")


def index_route_calls(doc: dict) -> list[dict]:
    """The fixture calls that use the index: no filter, candidate_n <= 500 (a null one goes exact), a stored embedding."""
    return [c for c in doc["calls"] if isinstance(c["embedding"], list) and (c["args"].get("candidate_n", CAND_N) or 501) <= 500
            and c["args"].get("match_count", TOP_N) and not any(c["args"].get(f) for f in FILTERS)]


def lit(s: str | None) -> str:
    return "null" if s is None else "'" + s.replace("'", "''") + "'"


def pair_sql(src: str, emb: str, text: str, n: str, k: str) -> str:
    """One row per query: id, then four comma-joined id lists (index dense, exact dense, index fused, exact fused)."""
    def ids(q: str, count: str, filt: str) -> str:
        return (f"(select coalesce(string_agg(f.id::text, ','), '-') from public.match_claims_hybrid(query_embedding => {emb}, "
                f"query_text => {q}, match_count => {count}, candidate_n => {n}{filt}) f)")
    every = ", filter_visibility => (select vals from vis)"
    return (f"with vis as materialized (select array_agg(distinct visibility) as vals from public.claim), src as materialized ({src})\n"
            f"select s.id, {ids('null', n, '')}, {ids('null', n, every)}, {ids(text, k, '')}, {ids(text, k, every)} from src s;")


def score(rows: list[list[str]]) -> list[tuple[str, float, float]]:
    """Pure: [(query id, recall, overlap)]. A query whose exact search finds nothing measures nothing: refuse it."""
    out = []
    for qid, *lists in rows:
        a, x, fa, fx = ({i for i in s.split(",") if i != "-"} for s in lists)
        if not x or not fx:
            raise SystemExit(f"recall_monitor: {qid}: the exact search returned nothing; not a measurement")
        out.append((qid, len(a & x) / len(x), len(fa & fx) / len(fx)))
    return out


def verdict(scores: list[tuple[str, float, float]]) -> dict:
    n = len(scores)
    recall, low = sum(s[1] for s in scores) / n, min(scores, key=lambda s: s[1])
    overlap = sum(s[2] for s in scores) / n
    breaches = [m for bad, m in (
        (recall < MEAN_RECALL, f"mean recall {recall:.3f} < {MEAN_RECALL}"),
        (low[1] < MIN_RECALL, f"query {low[0]} recall {low[1]:.3f} < {MIN_RECALL}"),
        (overlap < MEAN_OVERLAP, f"mean overlap {overlap:.3f} < {MEAN_OVERLAP}")) if bad]
    return {"queries": n, "mean_recall": round(recall, 4), "min_recall": round(low[1], 4), "min_recall_query": low[0],
            "mean_overlap": round(overlap, 4), "breaches": breaches}


def measure(run_query=tic.ro_q, today: dt.date | None = None) -> dict:
    y, w, _ = (today or dt.date.today()).isocalendar()
    ready = run_query("select (select count(*) from pg_proc where oid::regproc::text like '%match_claims_hybrid' and prosrc like '%ann%' "
                      "and proconfig::text like '%hnsw.ef_search=1000%'), (select count(*) from pg_index where "
                      "indexrelid = to_regclass('public.claim_embedding_hnsw') and indisvalid);")[0]
    if [int(v) for v in ready] != [1, 1]:
        raise SystemExit(f"recall_monitor: index route missing (function, valid index = {ready}); both searches would be exact")
    nulls = int(run_query("select count(*) from public.claim where visibility is null;")[0][0])
    if nulls:
        raise SystemExit(f"recall_monitor: {nulls} claims have no visibility, so the exact route would miss them; not a measurement")
    fixture, sample = [], []
    for c in index_route_calls(json.load(open(FIXTURE, encoding="utf-8"))):
        emb = "'[" + ",".join(map(repr, c["embedding"])) + "]'::vector"
        a = c["args"]
        fixture.append(pair_sql(f"select {lit(c['id'])} as id", emb, lit(c["query_text"]),
                                str(a.get("candidate_n", CAND_N)), str(a.get("match_count", TOP_N))))
    for part in range(10):                                      # short statements, so none nears a timeout
        src = (f"select * from (select id, embedding, claim_text, row_number() over (order by md5(id::text || '{y}-W{w}')) rn "
               f"from public.claim where embedding is not null and status in ('approved', 'candidate')) z "
               f"where rn <= {SAMPLE_N} and rn % 10 = {part}")
        sample.append(pair_sql(src, "s.embedding", "s.claim_text", str(CAND_N), str(TOP_N)))
    with ThreadPoolExecutor(4) as pool:                         # four connections: a minute or less, 85 s with one
        rows = [row for got in pool.map(run_query, fixture + sample) for row in got]
    n_fix = len(fixture)
    if len(rows) - n_fix != SAMPLE_N or not n_fix:
        raise SystemExit(f"recall_monitor: got {n_fix} fixture and {len(rows) - n_fix} sampled queries; not a measurement")
    extra = run_query("select (select count(*) from public.claim where embedding is not null), (select count(*) from public.claim "
                      "where vector_norm(embedding) = 0), (select max(c) from (select count(*) c from public.claim "
                      "where embedding is not null group by embedding) g);")[0]
    out = {"measured_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "week": f"{y}-W{w:02d}",
           "fixture_queries": n_fix, "sampled_queries": SAMPLE_N, **verdict(score(rows)),
           "embedded_claims": int(extra[0]), "zero_embeddings": int(extra[1]), "largest_identical_group": int(extra[2])}
    if out["zero_embeddings"]:
        out["breaches"].append(f"{out['zero_embeddings']} zero-length embedding(s)")
    if out["largest_identical_group"] > CAND_N:
        out["breaches"].append(f"{out['largest_identical_group']} claims share one embedding (limit {CAND_N})")
    return out


def selftest() -> int:
    n = ok = 0

    def ck(name, cond):
        nonlocal n, ok
        n, ok = n + 1, ok + bool(cond)
        print(f"  [{'PASS' if cond else 'FAIL'}] {name}")

    ids = [f"c{i}" for i in range(40)]
    full, j = ",".join(ids), ",".join
    ck("identical lists score 1.0", score([["q", full, full, full, full]]) == [("q", 1.0, 1.0)])
    ck("order does not matter", score([["q", j(ids[::-1]), full, full, full]])[0][1] == 1.0)
    bad = score([["q", j(ids[:36] + ["z1", "z2", "z3", "z4"]), full, full, full]])
    ck("4 of 40 missed scores 0.9 and breaches the per-query floor", bad[0][1] == 0.9 and len(verdict(bad)["breaches"]) == 2)
    many = score([["a", full, full, full, full]] * 49 + [["b", j(ids[:37]), full, full, full]])
    ck("one bad query in 50 breaches though the mean passes", verdict(many)["mean_recall"] > MEAN_RECALL
       and verdict(many)["breaches"] == ["query b recall 0.925 < 0.95"])
    ck("lost results after fusion breach on their own", verdict(score([["q", full, full, j(ids[:30]), full]]))["breaches"]
       == ["mean overlap 0.750 < 0.95"])
    ck("an empty index result is recall 0, not a crash", score([["q", "-", full, "-", full]]) == [("q", 0.0, 0.0)])
    try:
        score([["q", "-", "-", full, full]])
        ck("an empty exact result is refused", False)
    except SystemExit:
        ck("an empty exact result is refused", True)
    calls = index_route_calls(json.load(open(FIXTURE, encoding="utf-8")))
    ck(f"the fixture gives index-route queries ({len(calls)}), none with a filter", len(calls) >= 10
       and not any(c["args"].get(f) for c in calls for f in FILTERS))
    sql = pair_sql("select 'q' as id", "'[1]'::vector", lit("it's"), "40", "20")
    ck("SQL: two index calls and two exact calls, text escaped", sql.count("match_claims_hybrid(") == 4
       and sql.count("filter_visibility =>") == 2 and "'it''s'" in sql)
    try:
        measure(lambda _sql: [["0", "1"]])
        ck("a missing index route is refused, not scored 1.0", False)
    except SystemExit as e:
        ck("a missing index route is refused, not scored 1.0", "index route missing" in str(e))
    import inspect
    ck("every query goes through the read-only runner by default",
       inspect.signature(measure).parameters["run_query"].default is tic.ro_q)
    print(f"recall_monitor --selftest: {ok}/{n} passed")
    return 0 if ok == n else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--json-out")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.json_out and os.path.exists(a.json_out):
        os.remove(a.json_out)                                   # a failed run must not leave last week's result
    r = measure()
    print(json.dumps(r, indent=1))
    if a.json_out:
        with open(a.json_out, "w", encoding="utf-8") as f:
            json.dump(r, f, indent=1)
    print("recall_monitor: " + ("BREACH: " + "; ".join(r["breaches"]) if r["breaches"] else "ok"))
    return 3 if r["breaches"] else 0


if __name__ == "__main__":
    sys.exit(main())
