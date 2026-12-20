#!/usr/bin/env python3
"""
rehearse_0033.py: prove migration 0033 (match_claims_hybrid reaches its HNSW + GIN indexes, id last tie-breaker;
YED-452 + YED-432) before Alex pastes it into prod (invariant 2).

Twin connection, refusal logic, ACL snapshot, guard probes and SET ROLE probes are IMPORTED from rehearse_0030.py; the
schema + reader fingerprint and the commented-block parser from rehearse_0024.py; the twin's 0024 parity substitution
(claim_current froze the pre-0026 column list on prod) from rehearse_0032.py; the prod read-only guard (YED-312:
begin read only -> show -> server-side assert -> query -> rollback) from topic_intel_compute.py. Nothing is copied.

THE ORACLE. 0033 is a pure performance rewrite plus YED-432's tie-breaks, so the reference is the 0024 body itself
with exactly YED-432's edits (id appended to the dense and keyword windows, their LIMIT orderings and the final ORDER
BY; each asserted to apply once): an exact scan over claim_current, no index reachable. Gate 3 requires the new function's
output to EQUAL the oracle's, row for row, all 19 columns, in order, on all fixture calls. The installed 0024
function is compared too (the plan's literal gate: same top-match_count ids after applying the (score, asserted_at, id)
tie-break to both); any difference there must also be a difference between 0024 and the oracle, i.e. a tie order
that 0024 never fixed. A recall miss raises hnsw.ef_search in the function's SET clause; the gate is never loosened.

Gates, --execute (twin; the twin ends as found):
  0  as found      snapshot Z (rehearse_0024 fingerprint + rehearse_0030 ACLs); staging/0033_rollback.sql equals the
                   migration's ROLLBACK block; PART 1 refuses the as-found twin (0010 function, no is_retired)
  P  parity setup  0024 verbatim except the one claim_current substitution (rehearse_0032.twin_0024)
  1  snapshot A    step 0 + catalog; step 1 negative control (the 4 gated rows read f, the rest t); the old function's
                   and the oracle's results on the fixture calls; anon / authenticated denied EXECUTE
  2  apply         the migration verbatim ('postflight OK'); re-apply is a no-op ('already applied', fn rows equal);
                   step 1 every row t; step 0 differs from A in exactly fn/body_md5, fn/shape, fn/config
  3  parity        new == oracle on all 20 calls (all columns, in order); old vs new after the tie-break; zero
                   email_signal rows in the new output wherever the old had none (q16, q17, q18 gated)
  4  plans         EXPLAIN (ANALYZE, BUFFERS) of the new body as a generic-plan prepared statement (how a SQL function
                   is planned): the HNSW arm executes on every unfiltered call and never on a filtered one; GIN returns
                   rows on the keyword-heavy calls; no temp blocks; no trusted pool order. And the installed function,
                   called as service_role, moves idx_scan on claim_embedding_hnsw by >= the unfiltered call count. Latency reported,
                   not gated (twin size differs; real numbers come from prod pg_stat_statements deltas)
  5  eligibility   the inline predicate agrees with claim_current.is_retired on every claim; then, inside a rolled-back
                   transaction, planted retired / revived / public_ok claims (deprecated, expired, contradicted,
                   contradicted-then-confirmed, confirmed-then-contradicted, future valid_to) leave the agreement at 0
                   rows and new == oracle on q01, q17, q18 with the plants in place
  6  grants        anon / authenticated EXECUTE denied (42501); service_role allowed
  7  rollback      staging/0033_rollback.sql -> step 0 fn rows equal snapshot A; the old function's results equal gate 1
  8  teardown      0024 rollback (same twin substitution) -> rehearse_0024 fingerprint + canonical ACLs equal Z

--prod-readonly: gates 3, 4 (plans only) and 5 (agreement only) on prod, every statement inside one guarded read-only
transaction per call, new body and oracle as prepared statements. Nothing is installed or written.

Usage:
  python3 supabase/scripts/rehearse_0033.py                    # dry run: static checks, no connection
  python3 supabase/scripts/rehearse_0033.py --prod-readonly    # parity on prod data, read-only
  python3 supabase/scripts/rehearse_0033.py --execute          # full twin rehearsal
  python3 supabase/scripts/rehearse_0033.py --teardown-only    # recovery after a failed --execute
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rehearse_0024 as r24  # noqa: E402
import rehearse_0030 as r30  # noqa: E402
import rehearse_0032 as r32  # noqa: E402
from topic_intel_compute import RO_ASSERT, read_only_verdict  # noqa: E402

SUPA, REPO = r30.SUPA, r30.REPO
MIGRATION = os.path.join(SUPA, "migrations", "0033_hybrid_reaches_indexes.sql")
VERIFY = os.path.join(SUPA, "staging", "0033_verify.sql")
ROLLBACK = os.path.join(SUPA, "staging", "0033_rollback.sql")
FIXTURE = os.path.join(SUPA, "fixtures", "0033_parity_queries.json")
SIG = "public.match_claims_hybrid(vector,text,integer,integer,integer,uuid[],text[],text[],text[])"
ARGS = ["query_embedding", "query_text", "match_count", "candidate_n", "rrf_k", "filter_entity_ids", "filter_statuses",
        "filter_tiers", "filter_visibility"]
PTYPES = "vector, text, integer, integer, integer, uuid[], text[], text[], text[]"
OLD_MD5 = "f119bbaa9c27b8888ed5cd441258a392"
GATED_STEP1 = ["body_is_0033", "legs_read_claim_not_claim_current", "eligibility_inline_three_legs", "config_iterative_scan"]
STEP0_CHANGES = {"fn\tbody_md5", "fn\tshape", "fn\tconfig"}
ELIGIBILITY = ("not (c.rank = 'deprecated' or (c.valid_to is not null and c.valid_to <= now()) or (select cv.outcome "
               "from public.claim_verification cv where cv.claim_id = c.id order by cv.checked_at desc, cv.id desc "
               "limit 1) is not distinct from 'contradicted')")
AGREE_SQL = (f"select count(*) from public.claim c join public.claim_current cc on cc.id = c.id "
             f"where ({ELIGIBILITY}) is distinct from (not cc.is_retired)")
# YED-432's three edits to the 0024 body: the oracle.
ORACLE_EDITS = [
    ("row_number() over (order by embedding <=> query_embedding) as r",
     "row_number() over (order by embedding <=> query_embedding, id) as r"),
    ("order by embedding <=> query_embedding limit candidate_n",
     "order by embedding <=> query_embedding, id limit candidate_n"),
    ("row_number() over (order by ts_rank_cd(tsv, websearch_to_tsquery('english', query_text)) desc) as r",
     "row_number() over (order by ts_rank_cd(tsv, websearch_to_tsquery('english', query_text)) desc, id) as r"),
    ("order by ts_rank_cd(tsv, websearch_to_tsquery('english', query_text)) desc limit candidate_n",
     "order by ts_rank_cd(tsv, websearch_to_tsquery('english', query_text)) desc, id limit candidate_n"),
    ("order by f.score desc, b.asserted_at desc nulls last\n",
     "order by f.score desc, b.asserted_at desc nulls last, b.id\n"),
]
COLS = ["id", "claim_text", "claim_type", "quote", "locator", "provenance_tier", "confidence", "status", "metadata",
        "document_id", "event_id", "asserted_at", "dense_rank", "keyword_rank", "rrf_score", "review_flag",
        "last_check_outcome", "is_overdue", "visibility"]
I_ID, I_TIER, I_AT, I_DR, I_KR, I_SCORE = 0, 5, 11, 12, 13, 14


# ------------------------------------------------------------------------------------------------ static pieces
def fn_body(path: str) -> str:
    src = open(path, encoding="utf-8").read()
    i = src.index("create or replace function public.match_claims_hybrid(")
    a = src.index("as $function$", i) + len("as $function$")
    return src[a:src.index("$function$;", a)]


def oracle_body() -> str:
    b = fn_body(r24.MIGRATION)
    for old, new in ORACLE_EDITS:
        if b.count(old) != 1:
            sys.exit(f"oracle: expected exactly one occurrence of {old!r} in the 0024 body, found {b.count(old)}")
        b = b.replace(old, new)
    return b


def rollback_from_migration() -> str:
    src = open(MIGRATION, encoding="utf-8").read()
    m = re.search(r"^-- ROLLBACK-BEGIN\n(.*?)^-- ROLLBACK-END$", src, re.S | re.M)
    if not m:
        sys.exit("no ROLLBACK-BEGIN..ROLLBACK-END block in the migration")
    return "\n".join(ln[3:] if ln.startswith("-- ") else ln[2:] for ln in m.group(1).splitlines()) + "\n"


def rollback_file() -> str:
    return "".join(ln for ln in open(ROLLBACK, encoding="utf-8").readlines() if not ln.startswith("-- "))


def parametrize(body: str) -> str:
    for i, a in enumerate(ARGS, 1):
        body = re.sub(rf"\b{a}\b", f"${i}", body)
    return body


def prepare(name: str, body: str) -> str:
    return f"prepare {name}({PTYPES}) as {parametrize(body).strip().rstrip(';')};\n"


def verify_statements() -> list[str]:
    text = "\n".join(ln for ln in open(VERIFY, encoding="utf-8").read().splitlines() if not ln.lstrip().startswith("--"))
    return [s.strip() for s in re.split(r";\s*\n", text) if s.strip()]


# ------------------------------------------------------------------------------------------------ runners
def parse_csv(out: str) -> list[list[str]]:
    return [r for r in csv.reader(io.StringIO(out)) if r]


class Twin:
    name = "twin"

    def csv(self, sql: str) -> list[list[str]]:
        return parse_csv(r30.psql(["-q", "--csv", "-t"], stdin=self.wrap(sql)).stdout)

    def text(self, sql: str) -> str:
        return r30.psql(["-q", "-tA"], stdin=self.wrap(sql)).stdout

    @staticmethod
    def wrap(sql: str) -> str:
        """One transaction per call (SET LOCAL needs one); statements that open their own simply nest (a warning)."""
        return "begin;\n" + sql + "\nrollback;\n"


class ProdReadOnly:
    """Every call: one psql process, one transaction: begin read only -> show -> assert -> sql -> rollback."""
    name = "prod (read-only)"

    def __init__(self) -> None:
        dsn = r30.ENV.get("MI_DB_DSN") or os.environ.get("MI_DB_DSN") or sys.exit("MI_DB_DSN not set (.env)")
        pw = r30.ENV.get("MARKET_INTEL_SUPABASE_DB_PASSWORD") or sys.exit("MARKET_INTEL_SUPABASE_DB_PASSWORD not set")
        user = re.match(r"postgres(?:ql)?://([^:]+):", dsn).group(1)
        host, rest = dsn.rsplit("@", 1)[1].split(":", 1)
        port, db = rest.split("/", 1)
        if r30.PROD_REF not in user:
            sys.exit("REFUSED: MI_DB_DSN is not the prod project")
        self.conn = f"host={host} port={port} user={user} dbname={db} sslmode=require"
        self.env = {**os.environ, "PGPASSWORD": pw}

    def _run(self, sql: str, fmt: list[str]) -> str:
        argv = [r30.PSQL, self.conn, "-X", "-q", "-t", *fmt, "-v", "ON_ERROR_STOP=1",
                "-c", "begin read only;", "-c", "show transaction_read_only;", "-c", RO_ASSERT,
                "-c", sql, "-c", "rollback;"]
        p = subprocess.run(argv, capture_output=True, text=True, env=self.env)
        if p.returncode != 0:
            sys.exit(f"prod read-only call failed (nothing written):\n{p.stderr.strip()[-1500:]}")
        first, _, rest = p.stdout.partition("\n")
        if not read_only_verdict(first):
            sys.exit(f"read-only guard: SHOW transaction_read_only returned {first!r}; results discarded")
        return rest

    def csv(self, sql: str) -> list[list[str]]:
        return parse_csv(self._run(sql, ["--csv"]))

    def text(self, sql: str) -> str:
        return self._run(sql, ["-A"])


# ------------------------------------------------------------------------------------------------ calls
def lit(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, list):
        return "array[" + ",".join(lit(x) for x in v) + "]::" + ("uuid[]" if v and re.fullmatch(r"[0-9a-f-]{36}", str(v[0])) else "text[]")
    if isinstance(v, int):
        return str(v)
    return "'" + str(v).replace("'", "''") + "'"


def load_calls(db) -> list[dict]:
    doc = json.load(open(FIXTURE, encoding="utf-8"))
    names = {(t, n) for c in doc["calls"] for t, n in c["args"].get("filter_entity_names", [])}
    found = {}
    if names:
        sql = " union all ".join(f"select '{t}', name, id::text from public.{t} where name = {lit(n)}" for t, n in names)
        for t, n, i in db.csv(sql + ";"):
            found.setdefault((t, n), i)
    calls = []
    for c in doc["calls"]:
        a = dict(c["args"])
        kw_min = a.pop("kw_min_hits", None)
        ents = a.pop("filter_entity_names", None)
        emb = c["embedding"]
        if emb == "target:email_signal_claim":       # resolved here, never written to the fixture or printed
            got = db.csv("select embedding::text from public.claim_current where provenance_tier = 'email_signal' and "
                         "not is_retired and status in ('approved','candidate') and embedding is not null order by id limit 1;")
            if not got:
                sys.exit(f"{c['id']}: no eligible email_signal claim on {db.name}; the probe would be vacuous")
            emb_lit = got[0][0]
        else:
            emb_lit = "[" + ",".join(repr(x) for x in emb) + "]"
        ids = None
        if ents:
            ids = [found[tuple(e)] for e in ents if tuple(e) in found]
            miss = [e[1] for e in ents if tuple(e) not in found]
            if miss:
                print(f"    INFO {c['id']}: entity names not on {db.name}: {miss}")
            if not ids:   # fall back to the two most claim-linked entities, so the filter still bites
                ids = [r[0] for r in db.csv("select entity_id::text from public.claim_entity group by 1 "
                                             "order by count(*) desc, 1 limit 2;")]
                print(f"    INFO {c['id']}: using the 2 most claim-linked entities instead")
        vals = {"query_embedding": emb_lit, "query_text": c["query_text"],
                "match_count": a.get("match_count", 20), "candidate_n": a.get("candidate_n", 40),
                "rrf_k": a.get("rrf_k", 60), "filter_entity_ids": ids,
                "filter_statuses": a.get("filter_statuses", ["approved", "candidate"]),
                "filter_tiers": a.get("filter_tiers"), "filter_visibility": a.get("filter_visibility")}
        calls.append({"id": c["id"], "shape": c["shape"], "vals": vals, "kw_min_hits": kw_min})
    return calls, doc.get("email_signal_gated", [])


def arglist(v: dict) -> list[str]:
    out = []
    for a in ARGS:
        x = v[a]
        if a == "query_embedding":
            out.append(f"'{x}'::vector")
        elif a == "filter_entity_ids":
            out.append("null::uuid[]" if x is None else "array[" + ",".join(f"'{i}'" for i in x) + "]::uuid[]")
        elif a in ("filter_statuses", "filter_tiers", "filter_visibility"):
            out.append("null::text[]" if x is None else "array[" + ",".join(lit(i) for i in x) + "]::text[]")
        elif a == "query_text":
            out.append("null::text" if x is None else lit(x))
        else:
            out.append("null::integer" if x is None else str(int(x)))
    return out


def run_variant(db, calls: list[dict], variant: str, prelude: str = "", suffix: str = "") -> dict:
    """variant: 'fn' (the installed function) or the name of a prepared statement in prelude. -> {call id: rows}."""
    sql = [prelude]
    for c in calls:
        sql.append(f"select '#CALL', '{c['id']}';")
        if variant == "fn":
            named = ", ".join(f"{a} => {v}" for a, v in zip(ARGS, arglist(c["vals"])))
            sql.append(f"select * from public.match_claims_hybrid({named});")
        else:
            sql.append(f"execute {variant}({', '.join(arglist(c['vals']))});")
    sql.append(suffix)
    out, cur = {}, None
    for r in db.csv("\n".join(sql)):
        if len(r) == 2 and r[0] == "#CALL":
            cur = r[1]
            out[cur] = []
        elif r and r[0].startswith("#"):          # a probe marker after the last call closes it
            cur = None
        elif cur is not None and len(r) == len(COLS):
            out[cur].append(r)
        elif cur is not None:
            sys.exit(f"{variant} {cur}: unexpected row with {len(r)} columns (want {len(COLS)}); refusing to compare")
    return out


EF_OVERRIDE: int | None = None   # --ef-search N: try a value read-only before it goes in the migration's SET clause


def generic(names_bodies: list[tuple[str, str]]) -> str:
    """The new body's function-level SET clauses become SET LOCAL here (read from the migration, so they cannot drift)."""
    sets = dict(fn_sets())
    if EF_OVERRIDE:
        sets["hnsw.ef_search"] = str(EF_OVERRIDE)
    return ("deallocate all;\nset local plan_cache_mode = force_generic_plan;\n"
            + "".join(f"set local {k} = '{v}';\n" for k, v in sets.items())
            + "".join(prepare(n, b) for n, b in names_bodies))


def fn_sets() -> list[tuple[str, str]]:
    src = open(MIGRATION, encoding="utf-8").read()
    head = src[src.index("create or replace function public.match_claims_hybrid("):]
    head = head[:head.index("as $function$")]
    return [(k, v) for k, v in re.findall(r"^set (hnsw\.\w+) to '([^']+)'$", head, re.M)]


def canon(rows: list[list[str]]) -> list[str]:
    """0024's own order with id appended: (rrf_score desc, asserted_at desc nulls last, id)."""
    at_desc = sorted(rows, key=lambda r: r[I_ID])
    at_desc.sort(key=lambda r: r[I_AT] or "", reverse=True)      # asserted_at desc (ISO text sorts as time)
    at_desc.sort(key=lambda r: r[I_AT] == "")                      # nulls last
    at_desc.sort(key=lambda r: -float(r[I_SCORE]))                 # score desc (stable sorts compose)
    return [r[I_ID] for r in at_desc]


# ------------------------------------------------------------------------------------------------ gates
def tie_proof(db, call: dict, old_rows: list, orc_rows: list) -> tuple[bool, str]:
    """Prove that the installed 0024 output and the oracle differ only in WHICH of several equal-valued claims took a
    slot: at every dense rank both outputs show, the claim there has the same exact distance; at every keyword rank, the
    same ts_rank_cd; and within each output, ranks are monotone in those values. Then the only freedom left is the tie
    order 0024 never fixed (YED-432), not what is retrieved."""
    v = call["vals"]
    qt = "null::text" if v["query_text"] is None else lit(v["query_text"])
    ids = {r[I_ID] for r in old_rows} | {r[I_ID] for r in orc_rows}
    idl = ",".join(f"'{i}'" for i in sorted(ids))
    vals = {i: (d, k) for i, d, k in db.csv(
        f"select id::text, (embedding <=> '{v['query_embedding']}'::vector)::text, "
        f"coalesce(case when tsv @@ websearch_to_tsquery('english', {qt}) then "
        f"ts_rank_cd(tsv, websearch_to_tsquery('english', {qt}))::text end, '') from public.claim where id in ({idl});")}

    def by_rank(rows, col, which):
        return {int(r[col]): vals[r[I_ID]][which] for r in rows if r[col]}

    bad = [] if len(old_rows) == len(orc_rows) and old_rows else [f"row counts differ ({len(old_rows)} vs {len(orc_rows)})"]
    compared = 0
    for col, which, name, sign in ((I_DR, 0, "dense", 1), (I_KR, 1, "keyword", -1)):
        a, b = by_rank(old_rows, col, which), by_rank(orc_rows, col, which)
        shared = sorted(set(a) & set(b))
        compared += len(shared)
        bad += [f"{name} rank {r}: {a[r]} vs {b[r]}" for r in shared if a[r] != b[r]]
        for m in (a, b):
            seq = [float(m[r]) * sign for r in sorted(m)]
            bad += [f"{name} ranks not monotone in value"] if seq != sorted(seq) else []
    bad += [] if compared else ["no shared rank to compare"]
    return not bad, (f"same value at every shared rank ({compared} ranks compared): tie order only"
                     if not bad else "NOT a tie order: " + "; ".join(bad[:3]))


def gate_parity(db, calls, old: dict, orc: dict, new: dict, gated: list[str], label: str, runner=None) -> bool:
    ok = True
    print(f"[3] parity on {label}: new == oracle (all 19 columns, in order); old vs new after the tie-break")
    n_pub = int(db.csv("select count(*) from public.claim_current where visibility = 'public_ok' and not is_retired;")[0][0])
    tot_rows = tot_kw = literal = 0
    for c in calls:
        i = c["id"]
        n, o, x = new.get(i, []), orc.get(i, []), old.get(i)
        may_be_empty = c["vals"]["filter_visibility"] == ["public_ok"] and n_pub == 0
        same = n == o and (bool(n) or may_be_empty)
        kw = sum(1 for r in n if r[I_KR])
        tot_rows += len(n)
        tot_kw += kw
        line = f"{i} rows {len(n):>3} (kw-hits {kw:>3}) {c['shape'][:62]}"
        if not n and not may_be_empty:
            line += " | EMPTY output (non-empty required)"
        if c.get("kw_min_hits"):
            qt = lit(c["vals"]["query_text"])
            hits = int(db.csv(f"select count(*) from public.claim_current c where c.tsv @@ websearch_to_tsquery('english', {qt}) "
                              f"and c.status = any({arglist(c['vals'])[6]}) and not c.is_retired;")[0][0])
            good = hits >= c["kw_min_hits"]
            line += f" | keyword matches on target {hits} (need >= {c['kw_min_hits']}: LIMIT cut exercised) {'ok' if good else 'TOO FEW'}"
            same &= good
        if x is not None:
            ids_old, ids_new = canon(x), [r[I_ID] for r in n]
            if ids_old == ids_new:
                literal += 1
                line += " | old: same ids"
            else:
                good, why = tie_proof(db, c, x, o)
                line += f" | old: {why}"
                same &= good
        print(f"    {'PASS' if same else 'FAIL'} {line}")
        if n != o:
            for k, (a, b) in enumerate(zip(n, o)):
                if a != b:
                    print(f"      first diff at row {k + 1}: new id {a[I_ID][:8]} dr {a[I_DR]} kr {a[I_KR]} score {a[I_SCORE]}"
                          f" | oracle id {b[I_ID][:8]} dr {b[I_DR]} kr {b[I_KR]} score {b[I_SCORE]}")
                    break
        ok &= same
    print(f"  {'PASS' if ok else 'FAIL'} parity: {len(calls)} calls, {tot_rows} rows, {tot_kw} with a keyword rank; "
          f"literal id parity with the installed 0024 function on {literal}/{len(calls)}, every other call a proven tie order")
    eok = True
    for i in gated:
        en = sum(1 for r in new.get(i, []) if r[I_TIER] == "email_signal")
        eo = sum(1 for r in (old.get(i) if old.get(i) is not None else orc.get(i, [])) if r[I_TIER] == "email_signal")
        v = next(c["vals"] for c in calls if c["id"] == i)
        excluded = ((v["filter_tiers"] is not None and "email_signal" not in v["filter_tiers"])
                    or v["filter_visibility"] == ["public_ok"])
        good = en == 0 if excluded else not (eo == 0 and en > 0)
        print(f"    {'PASS' if good else 'FAIL'} {i}: email_signal rows new {en}, old {eo}")
        eok &= good
    probe = next((c for c in calls if c["vals"]["query_embedding"] and c["id"] == "q23"), None)
    if probe is not None and runner is not None:
        ctl = {**probe, "vals": {**probe["vals"], "filter_tiers": None}}
        got = runner([ctl])[probe["id"]]
        n_es = sum(1 for r in got if r[I_TIER] == "email_signal")
        good = n_es >= 1 and not any(r[I_TIER] == "email_signal" for r in new.get("q23", []))
        print(f"    {'PASS' if good else 'FAIL'} q23 control: the same call WITHOUT filter_tiers returns {n_es} email_signal rows "
              f"(the filter bites); with it, {sum(1 for r in new.get('q23', []) if r[I_TIER] == 'email_signal')}")
        eok &= good
    print(f"  {'PASS' if eok else 'FAIL'} email_signal: zero in the new output wherever the old had none ({', '.join(gated)}), "
          f"and the q23 control proves the gated call would have found some")
    return ok and eok


def gate_plans(db, calls, label: str) -> bool:
    print(f"[4] plans on {label}: generic-plan prepared statements (how a SQL function is planned), EXPLAIN ANALYZE BUFFERS")
    pre = generic([("new33", fn_body(MIGRATION)), ("old24", fn_body(r24.MIGRATION))])
    sql = [pre]
    for c in calls:
        for v in ("old24", "new33", "new33"):         # new33 twice: the second is the warm figure
            sql.append(f"select '#PLAN {c['id']} {v}';")
            sql.append(f"explain (analyze, buffers) execute {v}({', '.join(arglist(c['vals']))});")
    out = db.text("\n".join(sql))
    plans, cur = {}, None
    for line in out.splitlines():
        if line.startswith("#PLAN "):
            cur = tuple(line.split()[1:3])
            plans.setdefault(cur, []).append([])
        elif cur:
            plans[cur][-1].append(line)
    ok = True
    hn = gin = tmp = 0
    kw_calls = [c for c in calls if c.get("kw_min_hits")]
    t_old, t_new = [], []

    def executed(plan: str, node: str) -> int:
        """Rows the node actually returned (-1 if absent or never executed): a plan-string match is not evidence."""
        m = re.search(re.escape(node) + r"[^\n]*?\(actual time=[\d.]+\.\.[\d.]+ rows=(\d+)", plan)
        return int(m.group(1)) if m else -1

    routed = [c for c in calls if not exact_route(c)]
    for c in calls:
        o = "\n".join(plans[(c["id"], "old24")][0])
        n1, n2 = ("\n".join(p) for p in plans[(c["id"], "new33")])
        h = executed(n2, "Index Scan using claim_embedding_hnsw")
        hn += (h > 0) if c in routed else (h == -1 and "claim_embedding_hnsw" in n2)   # filtered: present, never executed
        tmp += bool(re.search(r"Presorted Key: [^\n]*\bdist\b", n2))   # a trusted ann order, whatever the alias
        if c in kw_calls:
            gin += executed(n2, "Bitmap Index Scan on claim_tsv_gin") > 0
        tmp += bool(re.search(r"temp (read|written)=", n1 + n2))
        t_old.append(float(re.search(r"Execution Time: ([\d.]+)", o).group(1)))
        t_new.append(float(re.search(r"Execution Time: ([\d.]+)", n2).group(1)))
        print(f"    {c['id']} {'exact' if exact_route(c) else 'ann  '} old {t_old[-1]:>9.1f} ms{' TEMP' if re.search(r'temp (read|written)=', o) else ''} | new {t_new[-1]:>7.1f} ms"
              f" hnsw rows {executed(n2, 'Index Scan using claim_embedding_hnsw')}, gin rows {executed(n2, 'Bitmap Index Scan on claim_tsv_gin')}")
    good = hn == len(calls) and gin == len(kw_calls) and bool(kw_calls) and tmp == 0
    print(f"  {'PASS' if good else 'FAIL'} routing: HNSW executed on all {len(routed)} unfiltered calls and never executed on "
          f"the {len(calls) - len(routed)} filtered ones ({hn}/{len(calls)} as intended); GIN returned rows on "
          f"{gin}/{len(kw_calls)} keyword-heavy calls; calls with temp blocks or a trusted pool order: {tmp}")
    srt = sorted(t_new)
    print(f"  INFO latency ({label}, reported not gated): old sum {sum(t_old):.0f} ms, median {sorted(t_old)[len(t_old)//2]:.1f};"
          f" new sum {sum(t_new):.0f} ms, median {srt[len(srt)//2]:.1f}, max {srt[-1]:.1f}")
    sample = "\n".join(plans[(calls[0]["id"], "new33")][1])
    print("  plan (new, " + calls[0]["id"] + ", warm):\n      " + "\n      ".join(sample.splitlines()[:60]))
    return ok and good


def exact_route(c: dict) -> bool:
    """Mirror of the migration's route: ann only when no entity / visibility / tier filter, statuses include
    'approved', and candidate_n <= 500 (NULL anywhere -> exact)."""
    v = c["vals"]
    ann = (v["filter_entity_ids"] is None and v["filter_visibility"] is None and v["filter_tiers"] is None
           and v["candidate_n"] is not None and v["candidate_n"] <= 500
           and v["filter_statuses"] is not None and "approved" in v["filter_statuses"])
    return not ann


def agreement(db) -> int:
    return int(db.csv(AGREE_SQL + ";")[0][0])


# ------------------------------------------------------------------------------------------------ main
def static_checks() -> bool:
    ok = True
    if rollback_file() != rollback_from_migration():
        print("  FAIL staging/0033_rollback.sql differs from the migration's ROLLBACK block")
        ok = False
    import hashlib
    rb = rollback_from_migration()
    a = rb.index("as $function$") + len("as $function$")
    md5 = hashlib.md5(rb[a:rb.index("$function$;", a)].encode()).hexdigest()
    print(f"  {'PASS' if md5 == OLD_MD5 else 'FAIL'} rollback body md5 {md5} (0024 = {OLD_MD5}); rollback file == block: "
          f"{rollback_file() == rollback_from_migration()}")
    ok &= md5 == OLD_MD5
    nb = fn_body(MIGRATION)
    good = nb.count(ELIGIBILITY) == 3
    print(f"  {'PASS' if good else 'FAIL'} migration body holds the eligibility expression exactly three times (ann, exact, kw)")
    ok &= good
    oracle_body()
    print(f"  PASS oracle = 0024 body + {len(ORACLE_EDITS)} YED-432 edits, each applied once")
    if len(verify_statements()) != 2:
        print("  FAIL verify file must hold exactly 2 statements")
        ok = False
    return ok


def step0(db) -> dict:
    return {f"{r[0]}\t{r[1]}": r[2] for r in db.csv(verify_statements()[0] + ";") if r[0] == "fn"}


def step1(db) -> dict:
    return {r[0]: r[1] for r in db.csv(verify_statements()[1] + ";")}


def prod_readonly() -> int:
    db = ProdReadOnly()
    print(f"prod read-only: {db.conn.split()[0]} as {db.conn.split()[2]} (every call: begin read only, asserted, rolled back)")
    calls, gated = load_calls(db)
    s0 = step0(db)
    print(f"    fn/shape {s0.get('fn' + chr(9) + 'shape')}, body md5 {s0.get('fn' + chr(9) + 'body_md5')}")
    if s0.get("fn\tshape") != "0024":
        print("  prod is not at the 0024 shape: the read-only parity run compares against the installed function only before the paste")
    pre = generic([("new33", fn_body(MIGRATION)), ("orc", oracle_body())])
    print(f"    running the {len(calls)} fixture calls: installed function, oracle, new body ...")
    old = run_variant(db, calls, "fn")
    orc = run_variant(db, calls, "orc", prelude=pre)
    new = run_variant(db, calls, "new33", prelude=pre)
    ok = gate_parity(db, calls, old, orc, new, gated, "prod data (read-only)",
                     runner=lambda cs: run_variant(db, cs, "new33", prelude=pre))
    ok &= gate_plans(db, calls, "prod (read-only)")
    n = agreement(db)
    print(f"[5] eligibility\n  {'PASS' if n == 0 else 'FAIL'} inline predicate vs claim_current.is_retired: {n} claims differ")
    z = int(db.csv("select count(*) from public.claim where embedding is not null and vector_norm(embedding) = 0;")[0][0])
    print(f"  {'PASS' if z == 0 else 'FAIL'} zero-norm embeddings (invisible to a cosine HNSW index): {z}")
    ok &= n == 0 and z == 0
    print(f"\nPROD READ-ONLY 0033: {'PASS' if ok else 'FAIL'} (nothing written; every transaction rolled back)")
    return 0 if ok else 1


PLANT_SQL = """
update public.claim set rank = 'deprecated' where id = '{t1}';
update public.claim set valid_to = now() - interval '1 day', valid_from = least(valid_from, now() - interval '2 days') where id = '{t2}';
insert into public.claim_verification (claim_id, outcome, method, checked_at, run_id) values ('{t3}', 'contradicted', 'human', now() - interval '1 hour', 'rehearse_0033');
insert into public.claim_verification (claim_id, outcome, method, checked_at, run_id) values ('{t4}', 'contradicted', 'human', now() - interval '2 days', 'rehearse_0033'), ('{t4}', 'confirmed', 'human', now() - interval '1 day', 'rehearse_0033');
insert into public.claim_verification (claim_id, outcome, method, checked_at, run_id) values ('{t5}', 'confirmed', 'human', now() - interval '2 days', 'rehearse_0033'), ('{t5}', 'contradicted', 'human', now() - interval '1 day', 'rehearse_0033');
update public.claim set valid_to = now() + interval '1 day', valid_from = least(valid_from, now() - interval '2 days') where id = '{t6}';
update public.claim set visibility = 'public_ok' where id in ('{t4}', '{t6}', '{t1}');
"""


def gate_behaviour(db, calls, orc_a: dict) -> bool:
    print("[5] eligibility: agreement on every claim, then planted retired / revived / public_ok claims (rolled back)")
    n = agreement(db)
    ok = n == 0
    print(f"  {'PASS' if ok else 'FAIL'} inline predicate vs claim_current.is_retired: {n} claims differ (as found)")
    top = [r[I_ID] for r in orc_a["q01"][:6]]
    if len(top) < 6:
        print("  FAIL q01 returned fewer than 6 rows; cannot plant")
        return False
    t = dict(zip(["t1", "t2", "t3", "t4", "t5", "t6"], top))
    sub = [c for c in calls if c["id"] in ("q01", "q17", "q18")]
    pre = "begin;\n" + PLANT_SQL.format(**t) + generic([("orc", oracle_body())])
    probe = (f"select '#AGREE', ({AGREE_SQL});\n"
             f"select '#RETIRED', (select count(*) from public.claim_current where is_retired and id in "
             f"('{t['t1']}','{t['t2']}','{t['t3']}','{t['t5']}'))::text || '/' || "
             f"(select count(*) from public.claim_current where not is_retired and id in ('{t['t4']}','{t['t6']}'))::text;\n")
    orc = run_variant(db, sub, "orc", prelude=pre, suffix=probe + "rollback;")
    new = run_variant(db, sub, "fn", prelude=pre, suffix=probe + "rollback;")
    raw = db.csv(pre + probe + "rollback;")
    agree = next(r[1] for r in raw if r[0] == "#AGREE")
    ret = next(r[1] for r in raw if r[0] == "#RETIRED")
    good = agree == "0" and ret == "4/2"
    print(f"  {'PASS' if good else 'FAIL'} with plants: agreement {agree} claims differ; claim_current retired/kept = {ret} "
          f"(want 4/2: deprecated, expired, contradicted, confirmed-then-contradicted retired; contradicted-then-confirmed "
          f"and future valid_to kept)")
    ok &= good
    for c in sub:
        i = c["id"]
        same = new[i] == orc[i]
        ids = {r[I_ID] for r in new[i]}
        gone = [k for k in ("t1", "t2", "t3", "t5") if t[k] in ids]
        kept = [k for k in ("t4", "t6") if t[k] in ids]
        extra = ""
        if i == "q01":
            extra = f"; retired plants present {gone or 'none'}, kept plants present {kept}"
            same &= not gone and len(kept) == 2
        if i == "q18":
            extra = f"; public_ok rows {sorted(k for k in t if t[k] in ids)} (want t4, t6; t1 is public_ok but deprecated)"
            same &= sorted(k for k in t if t[k] in ids) == ["t4", "t6"]
        print(f"    {'PASS' if same else 'FAIL'} {i} new == oracle with plants ({len(new[i])} rows){extra}")
        ok &= same
    left = db.csv("select count(*) from public.claim_verification where run_id = 'rehearse_0033';")[0][0]
    print(f"  {'PASS' if left == '0' else 'FAIL'} plants rolled back (rehearse_0033 verification rows left: {left})")
    return ok and left == "0"


def denials(db) -> bool:
    call = "select count(*) from public.match_claims_hybrid((select embedding from public.claim where embedding is not null order by id limit 1), null, 5)"
    got = {r: r30.as_role(r, call) for r in ("anon", "authenticated", "service_role")}
    for k, v in got.items():
        print(f"    {k:<14} {v}")
    ok = got["anon"] == "err 42501" and got["authenticated"] == "err 42501" and got["service_role"].startswith("ok ")
    print(f"  {'PASS' if ok else 'FAIL'} EXECUTE: anon / authenticated denied (42501), service_role allowed")
    return ok


def hnsw_scans(db) -> tuple[int, int]:
    r = db.csv("select (select idx_scan from pg_stat_user_indexes where indexrelname = 'claim_embedding_hnsw'), "
               "(select idx_scan from pg_stat_user_indexes where indexrelname = 'claim_tsv_gin');")[0]
    return int(r[0]), int(r[1])


def fn_state(db) -> str:
    return db.csv(f"select coalesce((select case when md5(prosrc) = '{OLD_MD5}' then '0024' when prosrc like "
                  f"'%-- 0033: legs on public.claim%' then '0033' else 'other' end from pg_proc where oid = "
                  f"to_regprocedure('{SIG}')), 'absent');")[0][0]


def teardown(db, rb24: str) -> bool:
    """0033 rollback, then the 0024 rollback (twin substitution); refuses any state it does not recognise."""
    st = fn_state(db)
    if st not in ("0033", "0024", "absent"):
        print(f"  REFUSED teardown: match_claims_hybrid is in an unrecognised state ({st}); changing nothing. Inspect by hand.")
        return False
    if st == "0033":
        good, _ = r30.run_sql(ROLLBACK, "0033 rollback (staging file)", tag="0033")
        if not good or fn_state(db) != "0024":
            print("  REFUSED teardown: the 0033 rollback did not restore the 0024 body; not running the 0024 rollback")
            return False
    if db.csv("select exists (select 1 from pg_attribute where attrelid = 'public.claim_current'::regclass "
              "and attname = 'is_retired');")[0][0] == "t":
        cols = [r[0] for r in db.csv("select attname from pg_attribute where attrelid = 'public.claim_current'"
                                     "::regclass and attnum > 0 and not attisdropped order by attnum;")][:-5]
        good, _ = r30.run_sql(r32.twin_0024(rb24, cols, "0024 ROLLBACK"), "0024 rollback (twin substitution)",
                              is_file=False, tag="0024")
        return good
    return True


def provenance() -> None:
    import hashlib
    head = subprocess.run(["git", "-C", REPO, "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "-C", REPO, "status", "--porcelain", "--", "supabase", ":!supabase/evidence"],
                           capture_output=True, text=True).stdout.strip()
    print(f"provenance: commit {head}{' (UNCOMMITTED changes under supabase/: not evidence)' if dirty else ''}; "
          f"0033 body md5 {hashlib.md5(fn_body(MIGRATION).encode()).hexdigest()}; fixture calls "
          f"{len(json.load(open(FIXTURE, encoding='utf-8'))['calls'])}")


def gate_snapshot_a(db, pre_block: str):
    """Gate 1: snapshot A, negative control, the old function's and the oracle's results. -> (ok, calls, gated, A0, old_a, orc_a)"""
    print("[1] snapshot A, negative control, old + oracle results")
    calls, gated = load_calls(db)
    A0, A1 = step0(db), step1(db)
    for k, v in A1.items():
        print(f"    {v} {k}")
    ok = all(A1.get(k) == "f" for k in GATED_STEP1) and all(v == "t" for k, v in A1.items() if k not in GATED_STEP1)
    print(f"  {'PASS' if ok else 'FAIL'} negative control: the {len(GATED_STEP1)} gated step-1 rows read f, the other "
          f"{len(A1) - len(GATED_STEP1)} read t")
    ok &= r30.guard_probe(None, pre_block, "PART 1 passes on the 0024-parity twin", "preflight OK: PRE state", True)
    es = db.csv("select count(*) from public.claim_current where provenance_tier = 'email_signal' and not is_retired "
                "and status in ('approved','candidate');")[0][0]
    print(f"    eligible email_signal claims on the twin: {es} (natural data, nothing seeded)")
    old_a = run_variant(db, calls, "fn")
    orc_a = run_variant(db, calls, "orc", prelude=generic([("orc", oracle_body())]))
    ok &= denials(db)
    return ok, calls, gated, A0, old_a, orc_a


def gate_apply(db, A0: dict) -> tuple[bool, bool]:
    """Gate 2: apply, idempotent re-apply, verify step 1 and step 0. -> (ok, installed_and_verified)"""
    print("[2] apply 0033, re-apply, verify")
    good, n = r30.run_sql(MIGRATION, "apply", tag="0033")
    good &= any("postflight OK" in x for x in n)
    B0 = step0(db)
    good2, n2 = r30.run_sql(MIGRATION, "re-apply", tag="0033")
    noop = good2 and any("already applied" in x for x in n2) and step0(db) == B0
    print(f"  {'PASS' if good else 'FAIL'} apply ('postflight OK'); {'PASS' if noop else 'FAIL'} re-apply is a no-op "
          f"('already applied', fn rows identical)")
    S1 = step1(db)
    for k, v in S1.items():
        print(f"    {'ok ' if v == 't' else 'BAD'} {k}")
    g = bool(S1) and all(v == "t" for v in S1.values())
    print(f"  {'PASS' if g else 'FAIL'} step 1: {sum(v == 't' for v in S1.values())}/{len(S1)} ok")
    d = r30.diff(A0, B0)
    g2 = set(d) == STEP0_CHANGES
    print(f"  {'PASS' if g2 else 'FAIL'} step 0 changed in exactly {sorted(STEP0_CHANGES)}: {sorted(d)}")
    r30.print_diff(d)
    return good and noop and g and g2, good and g


def gate_idx_delta(db, calls) -> bool:
    """Gate 4b: the INSTALLED function, called as service_role, moves idx_scan on the HNSW index."""
    h0, g0 = hnsw_scans(db)
    body = ["begin;", "set local role service_role;"]
    for c in calls:
        named = ", ".join(f"{x} => {v}" for x, v in zip(ARGS, arglist(c["vals"])))
        body.append(f"select count(*) from public.match_claims_hybrid({named});")
    body += ["rollback;", "select pg_stat_force_next_flush();"]
    db.csv("\n".join(body))
    time.sleep(2)
    h1, g1 = hnsw_scans(db)
    n_ann = sum(1 for c in calls if not exact_route(c))
    g = h1 - h0 >= n_ann
    print(f"  {'PASS' if g else 'FAIL'} the installed function, as service_role on {len(calls)} calls ({n_ann} unfiltered "
          f"-> HNSW arm): idx_scan claim_embedding_hnsw {h0} -> {h1} (+{h1 - h0}), claim_tsv_gin {g0} -> {g1} (+{g1 - g0})")
    return g


def gate_rollback(db, calls, A0: dict, old_a: dict) -> bool:
    """Gate 7: the staging rollback restores the 0024 fn rows and the old results."""
    print("[7] rollback (staging/0033_rollback.sql)")
    good, _ = r30.run_sql(ROLLBACK, "rollback", tag="0033")
    C0 = step0(db)
    d = r30.diff(A0, C0)
    print(f"  {'PASS' if good and not d else 'FAIL'} step 0 fn rows equal snapshot A (shape {C0.get('fn' + chr(9) + 'shape')})")
    r30.print_diff(d)
    old_c = run_variant(db, calls, "fn")
    same = all(canon(old_c[c["id"]]) == canon(old_a[c["id"]]) and sorted(old_c[c["id"]]) == sorted(old_a[c["id"]])
               for c in calls)
    print(f"  {'PASS' if same else 'FAIL'} old function results reproduced on all {len(calls)} calls "
          f"(same rows, same canonical order)")
    return good and not d and same


def twin_gates(db, pre_block: str) -> bool:
    """Gates 1-7 on the twin at the 0024 shape. The caller tears down whatever this leaves."""
    ok, calls, gated, A0, old_a, orc_a = gate_snapshot_a(db, pre_block)
    if not ok:
        return False
    good, installed = gate_apply(db, A0)
    ok &= good
    if not installed:
        return False
    new_b = run_variant(db, calls, "fn")
    ok &= gate_parity(db, calls, old_a, orc_a, new_b, gated, "the twin", runner=lambda cs: run_variant(db, cs, "fn"))
    ok &= gate_plans(db, calls, "the twin")
    ok &= gate_idx_delta(db, calls)
    ok &= gate_behaviour(db, calls, orc_a)
    print("[6] grants")
    ok &= denials(db)
    ok &= gate_rollback(db, calls, A0, old_a)
    return ok


def parse_args():
    ap = argparse.ArgumentParser()
    ap.add_argument("--execute", action="store_true")
    ap.add_argument("--prod-readonly", action="store_true")
    ap.add_argument("--teardown-only", action="store_true")
    ap.add_argument("--ef-search", type=int, help="with --prod-readonly: override hnsw.ef_search for the new body")
    a = ap.parse_args()
    global EF_OVERRIDE
    if a.ef_search:
        if not a.prod_readonly:
            sys.exit("--ef-search is a read-only experiment: use it with --prod-readonly")
        EF_OVERRIDE = a.ef_search
    for f in (MIGRATION, VERIFY, ROLLBACK, FIXTURE, r24.MIGRATION):
        if not os.path.exists(f):
            sys.exit(f"missing {f}")
    return a


def main() -> int:
    a = parse_args()
    provenance()
    print("[static]")
    if not static_checks():
        return 1
    if a.prod_readonly:
        return prod_readonly()
    r30.refuse_non_twin()
    r24.refuse_non_twin()
    db = Twin()
    src24 = r24.read_migration()
    rb24 = r24.commented_block(src24, "ROLLBACK")
    pre_block = r30.block(MIGRATION, "PART 1", "pre")
    print(f"twin {r30.TWIN_HOST} as {r30.TWIN_USER}")
    if a.teardown_only:
        return 0 if teardown(db, rb24) else 1
    if not a.execute:
        print("dry run: no connection. Use --prod-readonly or --execute.")
        return 0

    print("[0] as found: snapshot Z")
    Z, Zacl = r24.snapshot(), r30.snapshot()
    print(f"    rehearse_0024 fingerprint keys {len(Z)} | ACL keys {len(Zacl)} | match_claims_hybrid: {fn_state(db)}")
    ok = r30.guard_probe(None, pre_block, "PART 1 refuses the as-found twin", "0033 preflight", False)
    cols = r32.claim_current_cols()
    print(f"    claim_current as found: {len(cols)} claim columns + the 0023 tail")
    if not ok:
        return 1

    print("[P] parity setup (twin-only): 0024 verbatim except `select c.*,` -> the as-found claim_current columns")
    good, _ = r30.run_sql(r32.twin_0024(src24, cols, "0024"), "apply 0024 (twin substitution)", is_file=False, tag="0024")
    good &= fn_state(db) == "0024"
    print(f"  {'PASS' if good else 'FAIL'} twin at the 0024 shape (match_claims_hybrid body md5 = {OLD_MD5})")
    if not good:
        print("  run --teardown-only")
        return 1

    try:
        ok &= twin_gates(db, pre_block)
    finally:
        print("[8] teardown: 0024 rollback (twin substitution) -> twin as found")
        torn = teardown(db, rb24)
    if not torn:
        print("  FAIL teardown errored: twin NOT as found (run --teardown-only, then inspect)")
        return 1
    d = r24.gated_diff(Z, r24.snapshot())
    print(f"  {'PASS' if not d else 'FAIL'} rehearse_0024 fingerprint equals snapshot Z ({len(Z)} keys)")
    r24.print_diff(d)
    ok &= not d
    d = r30.diff(r30.canon_only(Zacl), r30.canon_only(r30.snapshot()))
    print(f"  {'PASS' if not d else 'FAIL'} canonical ACLs, defaults, policies and view options equal snapshot Z")
    r30.print_diff(d)
    ok &= not d
    print(f"\nREHEARSAL 0033: {'PASS' if ok else 'FAIL'} (twin left as found)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
