#!/usr/bin/env python3
"""claim_regrade.py: put the 30 Dec web-grounding verdicts onto the 212 'unsupported' claims (YED-684).

Reads a manifest with one row per claim. Alex's ruling (30 Dec) gives each row one action:
  restore   fully grounded: approved + judge_verdict 'supported'; re-pointed at the page that supports it
  correct   partly supported: as restore, and claim_text becomes the corrected text (re-embedded)
  skip      contradicted or not found: status and verdict untouched, only the reason is recorded
  hold      source conflict to settle by hand: as skip

Where the grounding record goes: metadata.web_ground, NOT the evidence column. The database accepts only an array of
{para_idx, quote} spans there (CHECK claim_evidence_shape, 0023), so a {method, source_url, note, ...} object is
refused. source_quote stays unset: these quotes came through a summarising fetch tool and are not verbatim-checked.

judge_prompt_hash: CHECK claim_judge_record_complete needs one with every verdict. Keeping the November hash would
credit that prompt with this verdict, so the row gets the sha256 of GROUND_SPEC (the quote-match-v1 convention).
substrate.PAGE_JUDGES does not list it, so this hash never opens the inherited-approval gate for other claims.

Safety:
  * Dry run by default: reads the rows, builds and guards every patch, writes nothing.
  * --apply checks EVERY row first (text, status and verdict still as the manifest saw them; guard passes) and refuses
    the whole run on any mismatch. Then it writes a revert file beside the manifest, then patches one row at a time.
  * Each PATCH also matches on the text, status, verdict, review flag, locator and metadata just read, so an edit
    to any of them made in between is never overwritten: the PATCH matches no row and the run stops.
  * A row already carrying this same decision is skipped, so an interrupted run can be re-run. A different decision
    for a row already regraded is refused; revert first.
  * --revert restores the prior values, and leaves alone any row someone changed since.
  * Every write goes through spine_client.write (ADR-9 guard). claim_key is left as is: it identifies the original
    ledger line, so re-staging that brief still matches this row and does not insert the old text again.

Usage (an interpreter with sentence-transformers is needed only when --apply has 'correct' rows):
  .venv/bin/python .claude/scripts/claim_regrade.py --manifest <manifest.json>            # dry run
  .venv/bin/python .claude/scripts/claim_regrade.py --manifest <manifest.json> --apply
  .venv/bin/python .claude/scripts/claim_regrade.py --revert <revert-file.json>
  python3 .claude/scripts/claim_regrade.py --selftest
Exit codes: 0 done · 1 selftest failure · 2 bad input · 3 refused before any write · 4 revert left changed rows alone
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import hashlib
import json
import os
import re
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import spine_client as sc  # noqa: E402

RUN = "claim-grounding-20261230"
JUDGE_MODEL = "web-ground-2026-12-30"
GROUND_SPEC = ("web-ground-2026-12-30: fetch the cited page first, then at most one search and two more fetches; "
               "supported needs a quote from a fetched page (quote extracted by the fetch tool's model, not "
               "verbatim-checked); partly supported claims are rewritten to the supported part only, and may rest on "
               "the fetched page without an extracted quote")
GROUND_HASH = hashlib.sha256(GROUND_SPEC.encode()).hexdigest()
ACTIONS = ("restore", "correct", "skip", "hold")
COLS = ("status", "claim_text", "judge_verdict", "judge_model", "judge_prompt_hash", "judged_at", "locator", "metadata",
        "embedding", "embedding_model")
# What a write compares with the row it read. The embedding and judged_at are left out: no script updates them alone.
MATCH = ("claim_text", "status", "judge_verdict", "review_flag", "locator", "metadata")
UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
CHUNK = 50


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_manifest(path: str) -> list[dict]:
    rows = json.load(open(path, encoding="utf-8"))
    bad, seen = [], set()
    for i, m in enumerate(rows):
        cid, act = str(m.get("id") or ""), m.get("action")
        why = ("bad id" if not UUID.fullmatch(cid) else "duplicate id" if cid in seen
               else "unknown action" if act not in ACTIONS else "no original_claim" if not m.get("original_claim")
               else "no source_url" if act in ("restore", "correct")
               and not str(m.get("source_url") or "").startswith(("https://", "http://"))
               else "no quote" if act == "restore" and not str(m.get("quote") or "").strip()
               else "no new_claim" if act == "correct" and not str(m.get("new_claim") or "").strip()
               else "new_claim equals original_claim" if act == "correct"
               and m["new_claim"].strip() == m["original_claim"].strip() else None)
        seen.add(cid)
        if why:
            bad.append(f"row {i} ({cid or '?'}): {why}")
    if bad or not rows:
        sys.stderr.write("claim_regrade: bad manifest: " + ("; ".join(bad[:5]) or "empty") + "\n")
        raise SystemExit(2)
    return rows


def fetch(ids: list[str]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for i in range(0, len(ids), CHUNK):
        _, rows = sc.req("GET", f"/claim?id=in.({','.join(ids[i:i + CHUNK])})&select=id,review_flag,{','.join(COLS)}",
                         raise_on_error=True)
        out.update({r["id"]: r for r in rows})
    return out


def stale(m: dict, row: dict | None) -> str | None:
    """Why the row is no longer the one the manifest judged, or None."""
    if row is None:
        return "not found"
    if row["claim_text"] != m["original_claim"]:
        return "claim_text changed"
    if row["status"] != "candidate":
        return f"status is {row['status']}"
    if row["judge_verdict"] != "unsupported":
        return f"verdict is {row['judge_verdict']}"
    if row.get("review_flag") or (row["metadata"] or {}).get("do_not_publish"):
        return "flagged for review or do_not_publish"
    return None


def ground_record(m: dict) -> dict:
    return {"method": "web_ground", "source_url": m.get("source_url"), "quote": m.get("quote"),
            "quote_is_model_extracted": True, "note": m.get("note"), "run": RUN, "action": m["action"],
            **({"hold_reason": m["hold_reason"]} if m.get("hold_reason") else {})}


def build_patch(m: dict, row: dict, now: str) -> dict:
    """The columns to set, without the embedding. Pure."""
    md, act = dict(row["metadata"] or {}), m["action"]
    md["web_ground"] = ground_record(m)
    if act in ("skip", "hold"):
        return {"metadata": md}
    patch = {"status": "approved", "judge_verdict": "supported", "judge_model": JUDGE_MODEL,
             "judge_prompt_hash": GROUND_HASH, "judged_at": now}
    loc = dict(row["locator"] or {})
    old = [u for u in (loc.get("url"), md.get("url")) if u != m["source_url"]]
    if old:
        md["prior_url"] = old[0] or old[-1]
        loc["url"] = md["url"] = m["source_url"]
        patch["locator"] = loc
    if act == "correct":
        md["original_claim_text"] = row["claim_text"]
        patch["claim_text"] = m["new_claim"].strip()
    return {**patch, "metadata": md}


def embed(texts: list[str]) -> tuple[list[str], str]:
    """Vectors exactly as substrate.Graph.embed makes them (local bge-small), plus the model name."""
    from dockb_common import EMBED_MODEL, embed_passages, vec_literal
    return [vec_literal(v) for v in embed_passages(texts)], EMBED_MODEL


def write_one(row: dict, patch: dict) -> None:
    """PATCH one row, only if it is still the row that was read (compare-and-set)."""
    match = [f"id=eq.{row['id']}"]
    for col in MATCH:
        v = row[col]
        text = json.dumps(v, ensure_ascii=False) if isinstance(v, dict) else v
        match.append(f"{col}=is.null" if v is None else f"{col}=eq.{urllib.parse.quote(text, safe='')}")
    _, rows = sc.write("claim", patch, patch_filter="&".join([*match, "select=id"]), raise_on_error=True)
    if len(rows or []) != 1:
        raise RuntimeError(f"claim {row['id']} changed after it was read; stopped (not overwritten)")


def same(col: str, a, b) -> bool:
    """Equal up to how the database renders a timestamp ('Z' / '+00:00') or a float4 vector."""
    if a is None or b is None:
        return a is b
    if col == "judged_at":
        return dt.datetime.fromisoformat(a.replace("Z", "+00:00")) == dt.datetime.fromisoformat(b.replace("Z", "+00:00"))
    if col == "embedding":
        x, y = json.loads(a), json.loads(b)
        return len(x) == len(y) and all(abs(i - j) < 1e-5 for i, j in zip(x, y, strict=True))
    return a == b


def holds(row: dict, values: dict) -> bool:
    return all(same(c, row[c], v) for c, v in values.items())


def still_done(m: dict, row: dict) -> bool:
    """The row carries exactly this decision, and nobody has changed the outcome since."""
    act = m["action"]
    status, verdict = ("approved", "supported") if act in ("restore", "correct") else ("candidate", "unsupported")
    return (row["metadata"]["web_ground"] == ground_record(m) and (row["status"], row["judge_verdict"]) == (status, verdict)
            and row["claim_text"] == (m["new_claim"].strip() if act == "correct" else m["original_claim"])
            and (status == "candidate" or (row["locator"] or {}).get("url") == m["source_url"]))


def plan(manifest: list[dict], now: str) -> tuple[list[tuple[dict, dict]], collections.Counter, list[str]]:
    """(rows to write with their patches, counts, problems). Reads only."""
    current = fetch([m["id"] for m in manifest])
    n, problems, todo = collections.Counter(), [], []
    for m in manifest:
        row = current.get(m["id"])
        done = ((row or {}).get("metadata") or {}).get("web_ground")
        if done:
            if still_done(m, row):
                n["already"] += 1
            else:
                n["stale"] += 1
                problems.append(f"{m['id']}: already regraded, but the row or the decision differs now")
            continue
        why = stale(m, row)
        if why:
            n["stale"] += 1
            problems.append(f"{m['id']}: {why}")
            continue
        patch = build_patch(m, row, now)
        try:
            sc.guard("claim", patch, op="update")
        except sc.PIIViolation as e:
            n["guard_refused"] += 1
            problems.append(f"{m['id']}: guard: {e}")
            continue
        n[m["action"]] += 1
        n["repointed"] += "locator" in patch
        n["no_quote"] += m["action"] == "correct" and not m.get("quote")
        todo.append((row, patch))
    return todo, n, problems


def save_revert(revert_dir: str, todo: list[tuple[dict, dict]], now: str) -> None:
    path = os.path.join(revert_dir, f"revert-{sc.REF}-{now.replace(':', '')}.json")
    with open(path, "x", encoding="utf-8") as f:
        json.dump({"run": RUN, "target": sc.REF, "written_at": now,
                   "rows": [{"id": row["id"], "before": {c: row[c] for c in p},
                             "after": {**{c: row[c] for c in MATCH}, **p}} for row, p in todo]},
                  f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    print(f"revert file: {path}")


def regrade(manifest: list[dict], revert_dir: str, *, apply: bool) -> int:
    now = _now()
    todo, n, problems = plan(manifest, now)
    print(f"{'' if apply else 'DRY-RUN '}claim_regrade on {sc.REF}: " + " / ".join(f"{n[a]} {a}" for a in ACTIONS)
          + f" · re-pointed {n['repointed']} · corrected without a quote {n['no_quote']} · already done {n['already']}"
          f" · stale {n['stale']} · guard refusals {n['guard_refused']}")
    for p in problems:
        print(f"  ! {p}")
    if problems:
        print("refused: nothing was written")
        return 3
    if not apply or not todo:
        return 0
    texts = [p for _, p in todo if "claim_text" in p]
    if texts:                                        # before the revert file: a missing model stops the run clean
        vecs, model = embed([p["claim_text"] for p in texts])
        for p, v in zip(texts, vecs, strict=True):
            p["embedding"], p["embedding_model"] = v, model
            sc.guard("claim", p, op="update")        # the completed patch, still before the first write
    save_revert(revert_dir, todo, now)
    done = 0
    try:
        for row, p in todo:
            write_one(row, p)
            done += 1
    finally:
        print(f"wrote {done} of {len(todo)} rows")
    return 0


def revert(path: str) -> int:
    doc = json.load(open(path, encoding="utf-8"))
    if doc.get("run") != RUN or doc.get("target") != sc.REF:
        sys.stderr.write(f"claim_regrade: {path} is for run {doc.get('run')} on {doc.get('target')}, "
                         f"not {RUN} on {sc.REF}\n")
        return 2
    current, n = fetch([r["id"] for r in doc["rows"]]), collections.Counter()
    for r in doc["rows"]:
        row = current.get(r["id"])
        if row and holds(row, r["after"]):
            write_one(row, r["before"])
            n["reverted"] += 1
        elif row and holds(row, r["before"]):
            n["not applied"] += 1
        else:
            n["changed"] += 1
            print(f"  ! {r['id']}: changed or gone since the run, left alone")
    print(f"revert on {sc.REF}: {n['reverted']} reverted · {n['not applied']} already at prior values · "
          f"{n['changed']} left alone")
    return 4 if n["changed"] else 0


# --------------------------------------------------------------------------- selftest (offline)
# The real req / write / guard path runs; only the socket call and the embedder are replaced.
def _uid(i):
    return f"00000000-0000-4000-8000-{i:012d}"


def _man(i, action, **kw):
    return {"id": _uid(i), "action": action, "original_claim": f"Acme: claim {i}", "new_claim": None, "note": "n",
            "source_url": "https://acme.example/new", "quote": "a quote", "hold_reason": None, **kw}


def _db_row(i):
    return {"id": _uid(i), "claim_text": f"Acme: claim {i}", "status": "candidate", "judge_verdict": "unsupported",
            "judge_model": "m-0", "judge_prompt_hash": "a" * 64, "judged_at": "2026-11-19T21:06:00+00:00",
            "locator": {"url": "https://acme.example/old", "section": "s"}, "review_flag": None,
            "metadata": {"url": "https://acme.example/old", "keep": 1}, "embedding": "[0.1]", "embedding_model": "bge"}


_MS = [_man(1, "restore"), _man(2, "restore", source_url="https://acme.example/old"),
       _man(3, "correct", new_claim="Acme: fixed 3"), _man(4, "skip", source_url=None, quote=None),
       _man(5, "hold", hold_reason="conflict")]


class _FakeDB:
    """In-memory stand-in for the REST endpoint: honours the PATCH filters and re-renders timestamps."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.rows, self.patches = {_uid(i): _db_row(i) for i in range(1, 6)}, []
        self.fail_after = self.before_patch = None

    def send(self, method, path, data, headers, timeout, reuse):
        query = dict(urllib.parse.parse_qsl(path.split("?", 1)[1]))
        query.pop("select")
        if method == "GET":
            return 200, json.dumps([self.rows[i] for i in query["id"][4:-1].split(",") if i in self.rows])
        if self.fail_after is not None and len(self.patches) >= self.fail_after:
            return 500, "boom"
        if self.before_patch:
            self.before_patch(self.rows)
        row = self.rows.get(query["id"][3:])
        for col, cond in query.items():
            want = None if cond == "is.null" else json.loads(cond[3:]) if col in ("metadata", "locator") else cond[3:]
            if row is None or row[col] != want:
                return 200, "[]"
        body = json.loads(data)
        self.patches.append((row["id"], body))
        row.update(body)
        row["judged_at"] = row["judged_at"].replace("Z", "+00:00")
        return 200, json.dumps([{"id": row["id"]}])


def _run(fn, *a, **k):
    import contextlib
    import io
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            rc = fn(*a, **k)
        except (RuntimeError, SystemExit, sc.PIIViolation) as e:
            rc = e.code if isinstance(e, SystemExit) else type(e).__name__
    return rc, buf.getvalue()


def _cases_apply(ok, db, td):
    rc, out = _run(regrade, _MS, td, apply=False)
    ok("dry run: counts by action, no write, no revert file",
       rc == 0 and "2 restore / 1 correct / 1 skip / 1 hold" in out and not db.patches and not os.listdir(td))
    rc, _ = _run(regrade, _MS, td, apply=True)
    r1, r2, r3, r4, r5 = (db.rows[_uid(i)] for i in range(1, 6))
    ok("restore: approved, supported, full judge record with this method's own hash",
       rc == 0 and r1["status"] == "approved" and r1["judge_verdict"] == "supported"
       and r1["judge_model"] == JUDGE_MODEL and r1["judge_prompt_hash"] == GROUND_HASH != "a" * 64)
    ok("re-point: both urls move, the old one is kept, other keys survive",
       r1["locator"] == {"url": "https://acme.example/new", "section": "s"} and r1["metadata"]["keep"] == 1
       and r1["metadata"]["url"] == "https://acme.example/new"
       and r1["metadata"]["prior_url"] == "https://acme.example/old")
    ok("same url: locator not written, no prior_url",
       "prior_url" not in r2["metadata"] and not any("locator" in b for c, b in db.patches if c == _uid(2)))
    ok("correct: new text and vector, original text kept",
       r3["claim_text"] == "Acme: fixed 3" and r3["embedding"] == "[13.5]"
       and r3["metadata"]["original_claim_text"] == "Acme: claim 3" and r1["embedding"] == "[0.1]")
    ok("skip and hold: only metadata is written",
       all(set(b) == {"metadata"} for c, b in db.patches if c in (_uid(4), _uid(5)))
       and r4["status"] == r5["status"] == "candidate" and r4["judge_verdict"] == "unsupported"
       and r5["metadata"]["web_ground"]["hold_reason"] == "conflict")
    ok("never writes evidence, source_quote, quote or claim_key",
       not any({"evidence", "source_quote", "quote", "claim_key"} & set(b) for _, b in db.patches))
    files, n = os.listdir(td), len(db.patches)
    rc, out = _run(regrade, _MS, td, apply=True)
    ok("second apply: all already done, no write, no second revert file",
       rc == 0 and "already done 5" in out and len(db.patches) == n and os.listdir(td) == files)
    for label, i, kw in (("action", 4, {"action": "restore"}), ("new text", 2, {"new_claim": "Acme: other"}),
                         ("source", 0, {"source_url": "https://acme.example/3"})):
        rc, _ = _run(regrade, [{**m, **(kw if j == i else {})} for j, m in enumerate(_MS)], td, apply=True)
        ok(f"re-run with a changed {label} is refused, not counted as done", rc == 3 and len(db.patches) == n)
    r1["status"] = "rejected"
    ok("re-run after a later rejection is refused, not counted as done",
       _run(regrade, _MS, td, apply=True)[0] == 3 and len(db.patches) == n)


def _cases_revert(ok, db, td):
    import copy
    before = copy.deepcopy(db.rows)
    _run(regrade, _MS, td, apply=True)
    rv = os.path.join(td, os.listdir(td)[0])
    after = copy.deepcopy(db.rows)
    for i, col, val in ((2, "status", "rejected"), (1, "claim_text", "x"), (1, "review_flag", "disputed"),
                        (3, "embedding", "[9.9]"), 
                        (1, "judged_at", "2027-02-01T00:00:00+00:00")):
        db.rows = copy.deepcopy(after)
        db.rows[_uid(i)][col] = val
        rc, _ = _run(revert, rv)
        ok(f"revert: a later edit to {col} alone is left alone (exit 4), the rest restored exactly",
           rc == 4 and db.rows[_uid(i)][col] == val and all(db.rows[k] == before[k] for k in before if k != _uid(i)))
    db.rows = copy.deepcopy(after)
    rc, _ = _run(revert, rv)
    rc2, out = _run(revert, rv)
    ok("revert restores every row; a second revert is a no-op",
       rc == rc2 == 0 and db.rows == before and "0 reverted · 5 already" in out)
    real, sc.REF = sc.REF, "otherproject"
    rc, _ = _run(revert, rv)
    sc.REF = real
    ok("revert refuses a file from another database", rc == 2)


def _cases_interrupted(ok, db, new_dir):
    import copy
    td, before = new_dir(), copy.deepcopy(db.rows)
    db.fail_after = 2
    rc, out = _run(regrade, _MS, td, apply=True)
    changed, db.fail_after = db.rows != before, None
    rc2, _ = _run(revert, os.path.join(td, os.listdir(td)[0]))
    ok("failure mid-run: loud, and the revert file already covers it",
       rc == "RuntimeError" and "wrote 2 of 5" in out and changed and rc2 == 0 and db.rows == before)
    for col, val in (("status", "rejected"), ("review_flag", "disputed"), ("metadata", {"do_not_publish": True}),
                     ("claim_text", "x"), ("locator", {"url": "https://acme.example/else"})):
        db.reset()
        db.before_patch = lambda rows, c=col, v=val: rows[_uid(1)].update({c: v})
        rc, _ = _run(regrade, _MS, new_dir(), apply=True)
        ok(f"an edit to {col} between read and write survives; the run stops",
           rc == "RuntimeError" and db.rows[_uid(1)][col] == val and not db.patches)


def _cases_refused(ok, db, new_dir):
    for label, change in (("text edited", {"claim_text": "x"}), ("already approved", {"status": "approved"}),
                          ("re-judged", {"judge_verdict": "abstain"}), ("flagged", {"review_flag": "disputed"}),
                          ("do_not_publish", {"metadata": {"do_not_publish": True}})):
        db.reset()
        db.rows[_uid(5)].update(change)
        td = new_dir()
        rc, _ = _run(regrade, _MS, td, apply=True)
        ok(f"stale row ({label}) refuses the whole run before any write",
           rc == 3 and not db.patches and not os.listdir(td))
    db.reset()
    td, real = new_dir(), sc.guard

    def refusing(table, row, *, op="insert"):
        if row["metadata"]["web_ground"]["note"] == "contact detail" or "embedding" in row:
            raise sc.PIIViolation("stub refusal")
        return real(table, row, op=op)
    sc.guard = refusing
    try:
        rc2, _ = _run(regrade, _MS, td, apply=True)
        rc, out = _run(regrade, [*_MS[:4], _man(5, "hold", note="contact detail")], td, apply=True)
    finally:
        sc.guard = real
    ok("guard refusal refuses the whole run before any write",
       rc == 3 and "guard refusals 1" in out and not db.patches and not os.listdir(td))
    ok("a guard refusal on the re-embedded patch stops before any write", rc2 == "PIIViolation" and not db.patches)
    ok("missing row refuses", _run(regrade, [_man(9, "skip")], td, apply=True)[0] == 3)
    db.rows[_uid(1)]["locator"]["url"] = "https://acme.example/new"
    _run(regrade, [_man(1, "restore")], td, apply=True)
    md = db.rows[_uid(1)]["metadata"]
    ok("urls that disagreed are both set, the displaced one kept",
       md["url"] == "https://acme.example/new" and md["prior_url"] == "https://acme.example/old")
    for label, rows in (("duplicate id", [_man(1, "skip")] * 2), ("unknown action", [_man(1, "approve")]),
                        ("correct without new text", [_man(1, "correct")]),
                        ("correct with the same text", [_man(1, "correct", new_claim="Acme: claim 1 ")]), ("empty", []),
                        ("restore without url", [_man(1, "restore", source_url=None)]),
                        ("restore without quote", [_man(1, "restore", quote=" ")])):
        p = os.path.join(td, "m.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump(rows, f)
        ok(f"manifest: {label} -> exit 2", _run(load_manifest, p)[0] == 2)


def selftest() -> bool:
    import tempfile
    results, db, g = [], _FakeDB(), globals()
    saved = (sc._send, sc._KEY, g["embed"], sc._TELEMETRY_ON)

    def ok(name, cond):
        results.append(bool(cond))
        print(f"  {'✓' if cond else '✗'} {name}")

    try:
        sc._send, sc._KEY = db.send, "offline"
        sc.telemetry(False)
        g["embed"] = lambda texts: ([f"[{len(t)}.5]" for t in texts], "bge")
        with tempfile.TemporaryDirectory() as root:
            def new_dir():
                return tempfile.mkdtemp(dir=root)
            for cases, arg in ((_cases_apply, new_dir()), (_cases_revert, new_dir()), (_cases_interrupted, new_dir),
                               (_cases_refused, new_dir)):
                db.reset()
                cases(ok, db, arg)
    finally:
        sc._send, sc._KEY, g["embed"] = saved[:3]
        sc.telemetry(saved[3])
    print(f"claim_regrade selftest: {sum(results)}/{len(results)} pass")
    return all(results)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    what = ap.add_mutually_exclusive_group(required=True)
    what.add_argument("--manifest", help="one row per claim: id, action, original_claim, source_url, ...")
    what.add_argument("--revert", metavar="FILE", help="restore the prior values from a revert file (writes)")
    what.add_argument("--selftest", action="store_true")
    ap.add_argument("--apply", action="store_true", help="write (default is a dry run)")
    a = ap.parse_args(argv)
    if a.selftest:
        return 0 if selftest() else 1
    if a.revert:
        return revert(a.revert)
    if not a.apply:
        sc.telemetry(False)
    return regrade(load_manifest(a.manifest), os.path.dirname(os.path.abspath(a.manifest)), apply=a.apply)


if __name__ == "__main__":
    sys.exit(main())
