#!/usr/bin/env python3
"""claim_regrade.py: put the 30 Dec web-grounding verdicts onto the 212 'unsupported' claims (YED-684).

Reads a manifest with one row per claim. Alex's ruling (30 Dec) gives each row one action:
  restore   fully grounded: approved + judge_verdict 'supported'; re-pointed at the page that supports it
  correct   partly supported: as restore, and claim_text becomes the corrected text (re-embedded)
  skip      contradicted or not found: status and verdict untouched, only the reason is recorded
  hold      source conflict to settle by hand: as skip

Change lists (YED-697, YED-578, YED-653, YED-512). A manifest may also be an object: {"run": name, "rows": [...]}, plus
"judge_model" and "ground_spec" when a row writes a verdict. Each row then names the values it was written against in
"prior" (status, judge_verdict, provenance_tier), and five more actions exist:
  speaker   set locator.speaker, and link the person (claim_entity asserted_by) when person_id is given
  retier    move to new_tier and store source_url on the claim
  reject    status rejected, with the keys substrate.py reject-claims writes
  demote    approved back to candidate; the verdict stays as it is
  fail      the check failed: judge_verdict 'unsupported', and an approved claim goes back to candidate
Every row needs a "note" with its evidence or reason; it is stored in metadata.change_list with the run name.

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
  * --revert restores the prior values, removes the person links this run added (the only DELETE here, one exact link
    at a time, from the run's own revert file), and leaves alone any row someone changed since. After an interrupted run there are two revert files: revert
    the newest first. substrate.py's own --revert verbs undo a status or tier, but not the URL or the person link.
  * Every write goes through spine_client.write (ADR-9 guard). claim_key is left as is: it identifies the original
    ledger line, so re-staging that brief still matches this row and does not insert the old text again.

Usage (an interpreter with sentence-transformers is needed only when --apply has 'correct' rows):
  .venv/bin/python .claude/scripts/claim_regrade.py --manifest <manifest.json>            # dry run
  .venv/bin/python .claude/scripts/claim_regrade.py --manifest <manifest.json> --apply
  .venv/bin/python .claude/scripts/claim_regrade.py --revert <revert-file.json>
  .venv/bin/python .claude/scripts/claim_regrade.py --selftest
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
from substrate import TIERS, rejection_patch  # noqa: E402

RUN = "claim-grounding-20261230"
JUDGE_MODEL = "web-ground-2026-12-30"
GROUND_SPEC = ("web-ground-2026-12-30: fetch the cited page first, then at most one search and two more fetches; "
               "supported needs a quote from a fetched page (quote extracted by the fetch tool's model, not "
               "verbatim-checked); partly supported claims are rewritten to the supported part only, and may rest on "
               "the fetched page without an extracted quote")
GROUND_HASH = hashlib.sha256(GROUND_SPEC.encode()).hexdigest()
GROUND_ACTIONS = ("restore", "correct", "skip", "hold")
LIST_ACTIONS = ("speaker", "retier", "reject", "demote", "fail")
ACTIONS = GROUND_ACTIONS + LIST_ACTIONS
# A bare-list manifest is the 30 Dec run.
LEGACY = {"run": RUN, "judge_model": JUDGE_MODEL, "ground_hash": GROUND_HASH}
LEGACY_PRIOR = {"status": "candidate", "judge_verdict": "unsupported"}
PRIOR_KEYS = {"status", "judge_verdict", "provenance_tier"}
COLS = ("status", "provenance_tier", "reviewed_at", "claim_text", "judge_verdict", "judge_model", "judge_prompt_hash", "judged_at", "locator", "metadata",
        "embedding", "embedding_model")
# What a write compares with the row it read. The embedding and judged_at are left out: no script updates them alone.
MATCH = ("claim_text", "status", "provenance_tier", "judge_verdict", "review_flag", "locator", "metadata")
UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
CHUNK = 50
# created_at is this run's own stamp, so the revert can only ever match a link this run inserted.
LINK_COLS = ("claim_id", "entity_type", "entity_id", "role", "created_at")


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _row_problem(m: dict, cfg: dict, seen: set) -> str | None:
    cid, act, url = str(m.get("id") or ""), m.get("action"), str(m.get("source_url") or "")
    web = url.startswith(("https://", "http://"))
    if not UUID.fullmatch(cid):
        return "bad id"
    if cid in seen:
        return "duplicate id"
    if act not in ACTIONS:
        return "unknown action"
    if not m.get("original_claim"):
        return "no original_claim"
    if cfg is not LEGACY and (not isinstance(m.get("prior"), dict) or "status" not in m["prior"]
                              or set(m["prior"]) - PRIOR_KEYS):
        return "prior must name status, and only " + ", ".join(sorted(PRIOR_KEYS))
    if act in ("restore", "correct", "fail") and not cfg.get("ground_hash"):
        return "the manifest needs judge_model and ground_spec to write a verdict"
    if act in LIST_ACTIONS and (cfg is LEGACY or not str(m.get("note") or "").strip()):
        return "needs a note, and a manifest with a run name"
    if act in ("restore", "correct") and not web:
        return "no source_url"
    if act == "restore" and not str(m.get("quote") or "").strip():
        return "no quote"
    if act == "correct" and not str(m.get("new_claim") or "").strip():
        return "no new_claim"
    if act == "correct" and m["new_claim"].strip() == m["original_claim"].strip():
        return "new_claim equals original_claim"
    if act == "speaker" and (not str(m.get("speaker") or "").strip() or not m.get("evidence")
                             or (m.get("person_id") and not UUID.fullmatch(str(m["person_id"])))):
        return "speaker needs a name, evidence lines, and a valid person_id if one is given"
    allowed = {"reject": ("approved", "candidate"), "demote": ("approved",), "fail": ("approved", "candidate")}.get(act)
    if allowed and m["prior"]["status"] not in allowed:
        return f"{act} needs prior.status {' or '.join(allowed)}"
    if act == "retier" and (m.get("new_tier") not in TIERS or m["new_tier"] == "email_signal"
                            or "provenance_tier" not in m["prior"] or m["prior"]["provenance_tier"] == "email_signal"):
        return "retier needs prior.provenance_tier and a new_tier, neither email_signal"
    if act == "retier" and m["new_tier"] == "web_verified" and not web:
        return "web_verified needs a source_url"
    return None


def load_manifest(path: str) -> tuple[dict, list[dict]]:
    """(the run's settings, the rows). A bare list is the 30 Dec grounding run."""
    doc = json.load(open(path, encoding="utf-8"))
    cfg, rows = (LEGACY, doc) if isinstance(doc, list) else (dict(doc), doc.get("rows") or [])
    bad, seen = [], set()
    if cfg is not LEGACY:
        cfg.pop("rows", None)
        if not str(cfg.get("run") or "").strip() or cfg["run"] == RUN:
            bad.append("the manifest needs its own run name")
        if cfg.get("judge_model") and cfg.get("ground_spec"):
            cfg["ground_hash"] = hashlib.sha256(cfg["ground_spec"].encode()).hexdigest()
    for i, m in enumerate(rows):
        why = _row_problem(m, cfg, seen)
        seen.add(str(m.get("id") or ""))
        if why:
            bad.append(f"row {i} ({m.get('id') or '?'}): {why}")
    if bad or not rows:
        sys.stderr.write("claim_regrade: bad manifest: " + ("; ".join(bad[:5]) or "empty") + "\n")
        raise SystemExit(2)
    return cfg, rows


def fetch(ids: list[str]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for i in range(0, len(ids), CHUNK):
        _, rows = sc.req("GET", f"/claim?id=in.({','.join(ids[i:i + CHUNK])})&select=id,review_flag,{','.join(COLS)}",
                         raise_on_error=True)
        out.update({r["id"]: r for r in rows})
    return out


def fetch_links(ids: list[str]) -> dict[str, set[str]]:
    """claim id -> the people it is already attributed to."""
    out: dict[str, set[str]] = collections.defaultdict(set)
    for i in range(0, len(ids), CHUNK):
        _, rows = sc.req("GET", f"/claim_entity?claim_id=in.({','.join(ids[i:i + CHUNK])})&entity_type=eq.person"
                         "&role=eq.asserted_by&select=claim_id,entity_id", raise_on_error=True)
        for r in rows:
            out[r["claim_id"]].add(r["entity_id"])
    return out


def unknown_people(ids: set[str]) -> set[str]:
    ids_, found = sorted(ids), set()
    for i in range(0, len(ids_), CHUNK):
        _, rows = sc.req("GET", f"/person?id=in.({','.join(ids_[i:i + CHUNK])})&select=id", raise_on_error=True)
        found |= {r["id"] for r in rows}
    return ids - found


def stale(m: dict, row: dict | None) -> str | None:
    """Why the row is no longer the one the manifest judged, or None."""
    if row is None:
        return "not found"
    if row["claim_text"] != m["original_claim"]:
        return "claim_text changed"
    for col, want in (m.get("prior") or LEGACY_PRIOR).items():
        if row[col] != want:
            return f"{'verdict' if col == 'judge_verdict' else col} is {row[col]}"
    if m["action"] == "speaker" and (row["locator"] or {}).get("speaker"):
        return "a speaker is stored already"
    if m["action"] in ("restore", "correct") and row["provenance_tier"] == "email_signal":
        return "email_signal rows are never approved here"
    if m["action"] == "retier" and "retiered_prior_tier" in (row["metadata"] or {}):
        return "already re-tiered once: its first tier would be lost"
    if row.get("review_flag") or (row["metadata"] or {}).get("do_not_publish"):
        return "flagged for review or do_not_publish"
    return None


def record_key(m: dict) -> str:
    return "web_ground" if m["action"] in GROUND_ACTIONS else "change_list"


def record(m: dict, cfg: dict) -> dict:
    if m["action"] in LIST_ACTIONS:
        return {"run": cfg["run"], "action": m["action"], "note": m["note"].strip(),
                **{k: m[k] for k in ("evidence", "where", "source_url") if m.get(k)}}
    return {"method": "web_ground", "source_url": m.get("source_url"), "quote": m.get("quote"),
            "quote_is_model_extracted": True, "note": m.get("note"), "run": cfg["run"], "action": m["action"],
            **({"hold_reason": m["hold_reason"]} if m.get("hold_reason") else {})}


def list_patch(m: dict, row: dict, cfg: dict, md: dict, now: str) -> dict:
    """build_patch for the change-list actions. Keys match substrate.py's demote-, retier- and reject-claims."""
    act, note = m["action"], m["note"].strip()
    loc = dict(row["locator"] or {})
    if act == "speaker":
        return {"locator": {**loc, "speaker": m["speaker"].strip()}, "metadata": md}
    if act == "reject":
        return rejection_patch(row["status"], note, md, now)
    if act == "retier":
        md.update(retiered_prior_tier=row["provenance_tier"], retiered_reason=note, retiered_at=now)
        patch = {"provenance_tier": m["new_tier"], "metadata": md}
        if m.get("source_url"):
            shown = loc.get("url") or md.get("url")
            if shown and shown != m["source_url"]:
                md["prior_url"] = shown
            md["url"] = loc["url"] = m["source_url"]
            patch["locator"] = loc
        return patch
    patch = {"metadata": md}
    if row["status"] == "approved":
        md.update(demoted_prior_status="approved", demoted_prior_reviewed_at=row["reviewed_at"], demoted_reason=note,
                  demoted_at=now)
        patch.update(status="candidate", reviewed_at=None)
    if act == "fail":
        patch.update(judge_verdict="unsupported", judge_model=cfg["judge_model"], judge_prompt_hash=cfg["ground_hash"],
                     judged_at=now)
    return patch


def build_patch(m: dict, row: dict, now: str, cfg: dict = LEGACY) -> dict:
    """The columns to set, without the embedding. Pure."""
    md, act = dict(row["metadata"] or {}), m["action"]
    md[record_key(m)] = record(m, cfg)
    if act in LIST_ACTIONS:
        return list_patch(m, row, cfg, md, now)
    if act in ("skip", "hold"):
        return {"metadata": md}
    patch = {"status": "approved", "judge_verdict": "supported", "judge_model": cfg["judge_model"],
             "judge_prompt_hash": cfg["ground_hash"], "judged_at": now}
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
    if col in ("judged_at", "reviewed_at"):
        return dt.datetime.fromisoformat(a.replace("Z", "+00:00")) == dt.datetime.fromisoformat(b.replace("Z", "+00:00"))
    if col == "embedding":
        x, y = json.loads(a), json.loads(b)
        return len(x) == len(y) and all(abs(i - j) < 1e-5 for i, j in zip(x, y, strict=True))
    return a == b


def holds(row: dict, values: dict) -> bool:
    return all(same(c, row[c], v) for c, v in values.items())


def still_done(m: dict, row: dict, cfg: dict = LEGACY) -> bool:
    """The row carries exactly this decision, and nobody has changed the outcome since."""
    act, prior, loc = m["action"], m.get("prior") or LEGACY_PRIOR, row["locator"] or {}
    if row["metadata"][record_key(m)] != record(m, cfg):
        return False
    if act in LIST_ACTIONS:
        want = {**prior, **{"retier": {"provenance_tier": m.get("new_tier")}, "reject": {"status": "rejected"},
                            "demote": {"status": "candidate"},
                            "fail": {"status": "candidate", "judge_verdict": "unsupported"}}.get(act, {})}
        return (row["claim_text"] == m["original_claim"] and all(row[c] == v for c, v in want.items())
                and (act != "speaker" or loc.get("speaker") == m["speaker"].strip())
                and (act != "retier" or not m.get("source_url") or loc.get("url") == m["source_url"]))
    status, verdict = ("approved", "supported") if act in ("restore", "correct") else (
        prior.get("status"), prior.get("judge_verdict", row["judge_verdict"]))
    return ((row["status"], row["judge_verdict"]) == (status, verdict)
            and row["claim_text"] == (m["new_claim"].strip() if act == "correct" else m["original_claim"])
            and (act in ("skip", "hold") or (row["locator"] or {}).get("url") == m["source_url"]))


def plan(manifest: list[dict], now: str, cfg: dict = LEGACY
         ) -> tuple[list[tuple[dict, dict]], list[dict], collections.Counter, list[str]]:
    """(rows to write with their patches, person links to add, counts, problems). Reads only."""
    current = fetch([m["id"] for m in manifest])
    talk = [m for m in manifest if m["action"] == "speaker"]
    linked = fetch_links([m["id"] for m in talk])
    nobody = unknown_people({m["person_id"] for m in talk if m.get("person_id")})
    n, problems, todo, links = collections.Counter(), [], [], []
    for m in manifest:
        row = current.get(m["id"])
        who = m.get("person_id") if m["action"] == "speaker" else None
        others = linked.get(m["id"], set()) - {who}
        if m["action"] == "speaker" and (others or who in nobody):
            n["stale"] += 1
            problems.append(f"{m['id']}: " + ("already attributed to another person" if others else "unknown person_id"))
            continue
        link = [{"claim_id": m["id"], "entity_type": "person", "entity_id": who, "role": "asserted_by",
                 "created_at": now}] \
            if who and who not in linked.get(m["id"], set()) else []
        done = ((row or {}).get("metadata") or {}).get(record_key(m))
        if done:
            if still_done(m, row, cfg):
                n["already"] += 1
                links += link                        # a run that died between the row and its link finishes here
            else:
                n["stale"] += 1
                problems.append(f"{m['id']}: already regraded, but the row or the decision differs now")
            continue
        why = stale(m, row)
        if why:
            n["stale"] += 1
            problems.append(f"{m['id']}: {why}")
            continue
        patch = build_patch(m, row, now, cfg)
        try:
            sc.guard("claim", patch, op="update")
        except sc.PIIViolation as e:
            n["guard_refused"] += 1
            problems.append(f"{m['id']}: guard: {e}")
            continue
        n[m["action"]] += 1
        n["repointed"] += m["action"] in ("restore", "correct") and "locator" in patch
        n["no_quote"] += m["action"] == "correct" and not m.get("quote")
        todo.append((row, patch))
        links += link
    return todo, links, n, problems


def save_revert(revert_dir: str, todo: list[tuple[dict, dict]], links: list[dict], now: str, cfg: dict) -> None:
    path = os.path.join(revert_dir, f"revert-{sc.REF}-{now.replace(':', '')}.json")
    with open(path, "x", encoding="utf-8") as f:
        json.dump({"run": cfg["run"], "target": sc.REF, "written_at": now, "links": links,
                   "rows": [{"id": row["id"], "before": {c: row[c] for c in p},
                             "after": {**{c: row[c] for c in MATCH}, **p}} for row, p in todo]},
                  f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    print(f"revert file: {path}")


def regrade(manifest: list[dict], revert_dir: str, *, apply: bool, cfg: dict = LEGACY) -> int:
    now = _now()
    todo, links, n, problems = plan(manifest, now, cfg)
    shown = GROUND_ACTIONS if cfg is LEGACY else ACTIONS
    print(f"{'' if apply else 'DRY-RUN '}claim_regrade on {sc.REF}: " + " / ".join(f"{n[a]} {a}" for a in shown)
          + (f" · person links {len(links)}" if cfg is not LEGACY else "")
          + f" · re-pointed {n['repointed']} · corrected without a quote {n['no_quote']} · already done {n['already']}"
          f" · stale {n['stale']} · guard refusals {n['guard_refused']}")
    for p in problems:
        print(f"  ! {p}")
    if problems:
        print("refused: nothing was written")
        return 3
    if not apply or not (todo or links):
        return 0
    texts = [p for _, p in todo if "claim_text" in p]
    if texts:                                        # before the revert file: a missing model stops the run clean
        vecs, model = embed([p["claim_text"] for p in texts])
        for p, v in zip(texts, vecs, strict=True):
            p["embedding"], p["embedding_model"] = v, model
            sc.guard("claim", p, op="update")        # the completed patch, still before the first write
    for link in links:
        sc.guard("claim_entity", link)
    save_revert(revert_dir, todo, links, now, cfg)
    done = linked = 0
    try:
        for row, p in todo:
            write_one(row, p)
            done += 1
        for link in links:
            sc.write("claim_entity", [link], raise_on_error=True)
            linked += 1
    finally:
        print(f"wrote {done} of {len(todo)} rows" + (f" and {linked} of {len(links)} person links" if links else ""))
    return 0


def revert(path: str) -> int:
    doc = json.load(open(path, encoding="utf-8"))
    if not doc.get("run") or doc.get("target") != sc.REF:
        sys.stderr.write(f"claim_regrade: {path} is for run {doc.get('run')} on {doc.get('target')}, not on {sc.REF}\n")
        return 2
    left = set()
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
            left.add(r["id"])
            print(f"  ! {r['id']}: changed or gone since the run, left alone")
    for k in doc.get("links") or []:
        if k["claim_id"] not in left:
            sc.req("DELETE", "/claim_entity?" + "&".join(f"{c}=eq.{urllib.parse.quote(k[c])}" for c in LINK_COLS),
                   raise_on_error=True)
            n["links"] += 1
    print(f"revert on {sc.REF}: {n['reverted']} reverted · {n['not applied']} already at prior values · "
          f"{n['changed']} left alone"
          + (f" · {n['links']} person links cleared" if doc.get("links") else ""))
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
            "provenance_tier": "web_verified", "reviewed_at": None,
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
        self.links, self.fail_links = [], False

    def send(self, method, path, data, headers, timeout, reuse):
        table, _, qs = path.lstrip("/").partition("?")
        query = dict(urllib.parse.parse_qsl(qs))
        query.pop("select", None)
        if table == "person":
            return 200, json.dumps([{"id": i} for i in query["id"][4:-1].split(",") if i in _PEOPLE])
        if table == "claim_entity":
            if method == "GET":
                return 200, json.dumps([k for k in self.links if k["claim_id"] in query["claim_id"]])
            if method == "DELETE":
                self.links = [k for k in self.links if any(k.get(c) != v[3:] for c, v in query.items())]
                return 204, ""
            if self.fail_links:
                return 500, "boom"
            self.links += json.loads(data)
            return 201, data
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
        for c in ("judged_at", "reviewed_at"):       # as Postgres renders a timestamptz
            row[c] = row[c] and row[c].replace("Z", "+00:00")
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


_PEOPLE = (_uid(91), _uid(92))
_CFG = {"run": "list-1", "judge_model": "web-x", "ground_hash": "b" * 64}


def _list_rows(db):
    """Five claims in the states the change lists meet, and a manifest with one action each."""
    fh = {"provenance_tier": "first_hand", "judge_verdict": None, "judge_model": None, "judge_prompt_hash": None,
          "judged_at": None, "status": "approved", "reviewed_at": "2026-11-12T00:00:00+00:00", "metadata": {"keep": 1}}
    db.rows[_uid(1)].update(fh, locator={"section": "thesis", "speaker": None})
    db.rows[_uid(2)].update(fh, locator={"section": "stat bank", "speaker": None})
    db.rows[_uid(3)].update(fh)
    db.rows[_uid(4)].update(status="approved", judge_verdict="abstain", reviewed_at="2026-11-12T00:00:00+00:00")
    db.rows[_uid(5)].update(status="approved", judge_verdict="abstain", reviewed_at="2026-11-12T00:00:00+00:00")
    was = {"status": "approved", "provenance_tier": "first_hand", "judge_verdict": None}
    return [_man(1, "speaker", prior=was, speaker="Ann Lee", person_id=_uid(91), evidence=["the exact words"], where="1:02"),
            _man(2, "retier", prior=was, new_tier="web_verified"), _man(3, "reject", prior=was),
            _man(4, "demote", prior={"status": "approved", "judge_verdict": "abstain"}),
            _man(5, "fail", prior={"status": "approved", "judge_verdict": "abstain"})]


def _cases_list(ok, db, new_dir):
    import copy
    ms, td = _list_rows(db), new_dir()
    before = copy.deepcopy(db.rows)
    rc, out = _run(regrade, ms, td, apply=False, cfg=_CFG)
    ok("list, dry run: counts every action and the links, writes nothing",
       rc == 0 and "1 speaker / 1 retier / 1 reject / 1 demote / 1 fail · person links 1" in out and not db.patches
       and not db.links and not os.listdir(td))
    rc, _ = _run(regrade, ms, td, apply=True, cfg=_CFG)
    r1, r2, r3, r4, r5 = (db.rows[_uid(i)] for i in range(1, 6))
    ok("speaker: name, evidence and person link stored; status, tier and text untouched",
       rc == 0 and r1["locator"] == {"section": "thesis", "speaker": "Ann Lee"} and r1["status"] == "approved"
       and r1["provenance_tier"] == "first_hand" and r1["claim_text"] == before[_uid(1)]["claim_text"]
       and r1["metadata"]["change_list"]["evidence"] == ["the exact words"]
       and [(k["claim_id"], k["entity_id"], k["role"]) for k in db.links] == [(_uid(1), _uid(91), "asserted_by")])
    ok("retier: new tier and url, prior tier kept, still approved",
       r2["provenance_tier"] == "web_verified" and r2["locator"]["url"] == "https://acme.example/new"
       and r2["metadata"]["retiered_prior_tier"] == "first_hand" and r2["status"] == "approved")
    ok("reject: substrate's own keys", r3["status"] == "rejected" and r3["metadata"]["prior_status"] == "approved")
    ok("demote keeps the verdict; fail writes one with this run's judge",
       r4["status"] == r5["status"] == "candidate" and r4["judge_verdict"] == "abstain"
       and (r5["judge_verdict"], r5["judge_model"], r5["judge_prompt_hash"]) == ("unsupported", "web-x", "b" * 64)
       and r4["metadata"]["demoted_prior_status"] == "approved")
    n = len(db.patches)
    rc, out = _run(regrade, ms, td, apply=True, cfg=_CFG)
    ok("list, second apply: nothing left to do", rc == 0 and "already done 5" in out and len(db.patches) == n
       and len(db.links) == 1)
    rc, out = _run(revert, os.path.join(td, os.listdir(td)[0]))
    ok("list, revert: every row exact and the link gone",
       rc == 0 and db.rows == before and not db.links and "1 person links cleared" in out)
    td, db.fail_links = new_dir(), True
    rc, out = _run(regrade, ms[:1], td, apply=True, cfg=_CFG)
    db.fail_links = False
    rc2, _ = _run(regrade, ms[:1], new_dir(), apply=True, cfg=_CFG)   # its own folder: revert files never overwrite
    ok("a run that dies before the link is finished by a re-run",
       rc == "RuntimeError" and "0 of 1 person links" in out and rc2 == 0 and len(db.links) == 1)
    db.reset()
    ms, td = _list_rows(db), new_dir()
    db.fail_after = 0
    _run(regrade, ms[:1], td, apply=True, cfg=_CFG)          # dies before its first row
    db.fail_after = None
    other = {"claim_id": _uid(1), "entity_type": "person", "entity_id": _uid(91), "role": "asserted_by", "created_at": "x"}
    db.links = [other]                                       # someone else adds the same link
    _run(revert, os.path.join(td, os.listdir(td)[0]))
    ok("a revert never deletes a link somebody else added", db.links == [other])
    for label, change in (("already re-tiered", lambda: db.rows[_uid(2)]["metadata"].update(retiered_prior_tier="reference")),
                          ("another speaker stored", lambda: db.rows[_uid(1)]["locator"].update(speaker="Bo")),
                          ("linked to someone else", lambda: db.links.append({"claim_id": _uid(1), "entity_id": _uid(92)})),
                          ("tier moved", lambda: db.rows[_uid(1)].update(provenance_tier="model_inferred")),
                          ("unknown person", lambda: ms[0].update(person_id=_uid(77)))):
        db.reset()
        ms, td = _list_rows(db), new_dir()
        change()
        ok(f"list: {label} refuses the whole run", _run(regrade, ms, td, apply=True, cfg=_CFG)[0] == 3 and not db.patches)
    db.reset()
    db.rows[_uid(1)]["provenance_tier"] = "email_signal"
    ok("an email_signal row is never approved", _run(regrade, [_man(1, "restore")], new_dir(), apply=True)[0] == 3
       and not db.patches)
    good = {"run": "x", "rows": ms}
    for label, doc in (("no run name", {"rows": ms}), ("a verdict without a judge", good),
                       ("no prior", {"run": "x", "rows": [{**ms[2], "prior": None}]}),
                       ("no reason", {"run": "x", "rows": [{**ms[2], "note": " "}]}),
                       ("web tier without url", {"run": "x", "rows": [{**ms[1], "source_url": None}]}),
                       ("into the mail tier", {"run": "x", "rows": [{**ms[1], "new_tier": "email_signal"}]}),
                       ("reject a rejected row", {"run": "x", "rows": [{**ms[2], "prior": {"status": "rejected"}}]}),
                       ("demote a candidate", {"run": "x", "rows": [{**ms[3], "prior": {"status": "candidate"}}]}),
                       ("speaker without evidence", {"run": "x", "rows": [{**ms[0], "evidence": []}]}),
                       ("a list action in a bare list", [ms[2]])):
        p = os.path.join(td, "m.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        ok(f"list manifest: {label} -> exit 2", _run(load_manifest, p)[0] == 2)
    with open(p, "w", encoding="utf-8") as f:
        json.dump({**good, "judge_model": "web-x", "ground_spec": "how it was checked"}, f)
    ok("list manifest: a complete one loads", _run(load_manifest, p)[0][0]["run"] == "x")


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
                               (_cases_refused, new_dir), (_cases_list, new_dir)):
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
    cfg, rows = load_manifest(a.manifest)
    return regrade(rows, os.path.dirname(os.path.abspath(a.manifest)), apply=a.apply, cfg=cfg)


if __name__ == "__main__":
    sys.exit(main())
