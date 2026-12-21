#!/usr/bin/env python3
"""tag_outcome_write.py — mirror CONFIRMED /tag-outcome grades into public.artifact_outcome (YED-628, ADR-10).

Notion's Content Drafts row stays the record (tag-outcome Step 4). This is the parent-side step after it: one
artifact_outcome row per graded content document, through spine_client.write only (ADR-9 guard on every row).
Spec: docs/proposals/2026-12-20-ws2-state-check.md ("Consumption receipts"), migration table row 0036.

  python3 .claude/scripts/tag_outcome_write.py --outcomes FILE.json [--dry-run]
  python3 .claude/scripts/tag_outcome_write.py --selftest          (offline; stubbed spine_client.req)

FILE: {"outcomes": [{"notion_page_id": "<Content Drafts page id>", "goal": "reach", "outcome": "hit",
                     "outcome_date": "2026-12-20", "source": "linkedin_native",
                     "target": "500 impressions", "outcome_value": "[LinkedIn] 620 impressions vs 500 target",
                     "source_type": "linkedin_post"}]}
  required   notion_page_id · goal · outcome · outcome_date (the MEASUREMENT date, YYYY-MM-DD, not in the future)
             · source (where the number came from: linkedin_native, hubspot, posthog, alex; stored as
             `tag_outcome:<source>`)
  optional   target · outcome_value · source_type (only to pick between two content documents on one page)

Rules this file keeps:
  * Only confirmed grades are mirrored: hit, partial, miss. `pending` (not yet observable) and `na` (internal goal)
    are reported and skipped, so artifact_outcome counts graded outcomes only (ADR-10 d5's >=20-row gate).
  * Missing metrics stay missing: an absent target / outcome_value is written as null, never as 0 or "".
  * Any invalid row refuses the whole run before anything is read or written (exit 2).
  * A page with no current content `documents` row is skipped and reported with the command that registers it
    (substrate.py register-content-doc); the rest are written. Exit 3 when anything was skipped for that reason.
  * One upsert per row on document_id (the table's primary key): a re-run writes the same values again.
  * Nothing ranks on these rows (ADR-10 d5); the Monday brief only counts them.
Exit codes: 0 ok · 1 write failed · 2 refused (invalid input or PIIViolation) · 3 written, some pages unresolved.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import spine_client  # noqa: E402  (module import: the selftest stubs spine_client.req)
from spine_client import PIIViolation  # noqa: E402

GRADED = ("hit", "partial", "miss")
SKIPPED = ("pending", "na")
GOALS = ("reach", "engagement", "connection", "meeting", "hybrid", "internal", "application", "interview")  # 0009
CONTENT_DOC_TYPES = ("linkedin_post", "carousel", "connection_note")   # substrate.CONTENT_DOC_TYPES
KEYS_REQUIRED = ("notion_page_id", "goal", "outcome", "outcome_date", "source")
KEYS_OPTIONAL = ("target", "outcome_value", "source_type")
SOURCE_RE = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TEXT_MAX = 500
EXIT_WRITE_FAILED, EXIT_REFUSED, EXIT_UNRESOLVED = 1, 2, 3


def pid_variants(pid: str) -> list[str]:
    """Both storage forms of a Notion page id (substrate.pid_variants): undashed 32-hex, dashed 8-4-4-4-12."""
    h = re.sub(r"[^0-9a-f]", "", str(pid).lower().split("?")[0].split("/")[-1])[-32:]
    if len(h) != 32:
        return []
    return [h, f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:]}"]


def _shape_errors(i: int, r: dict) -> list[str]:
    errs = []
    extra = set(r) - set(KEYS_REQUIRED) - set(KEYS_OPTIONAL)
    if extra:
        errs.append(f"row {i}: unknown keys {sorted(extra)}")
    for k in KEYS_REQUIRED:
        if not isinstance(r.get(k), str) or not r[k].strip():
            errs.append(f"row {i}: '{k}' is required")
    for k in ("target", "outcome_value"):
        v = r.get(k)
        if v is not None and (not isinstance(v, str) or len(v) > TEXT_MAX):
            errs.append(f"row {i}: '{k}' must be a string of at most {TEXT_MAX} characters, or absent")
    return errs


def _date_error(i: int, d, today: date) -> str | None:
    if not isinstance(d, str) or not d:
        return None                                   # reported as required by _shape_errors
    if not DATE_RE.match(d):
        return f"row {i}: outcome_date must be YYYY-MM-DD (the measurement date)"
    try:
        return f"row {i}: outcome_date {d} is in the future" if date.fromisoformat(d) > today else None
    except ValueError:
        return f"row {i}: outcome_date {d} is not a date"


def _value_errors(i: int, r: dict, today: date) -> list[str]:
    checks = [
        (r.get("notion_page_id") and not pid_variants(r["notion_page_id"]), "notion_page_id is not a Notion page id"),
        (r.get("goal") and r["goal"] not in GOALS, f"goal must be one of {', '.join(GOALS)}"),
        (r.get("outcome") and r["outcome"] not in GRADED + SKIPPED, f"outcome must be one of {', '.join(GRADED + SKIPPED)}"),
        (r.get("source") and not SOURCE_RE.match(r["source"]),
         "source must be a short slug (linkedin_native, hubspot, posthog, alex)"),
        (r.get("source_type") is not None and r["source_type"] not in CONTENT_DOC_TYPES,
         f"source_type must be one of {', '.join(CONTENT_DOC_TYPES)}"),
    ]
    errs = [f"row {i}: {msg}" for bad, msg in checks if bad]
    d = _date_error(i, r.get("outcome_date"), today)
    return errs + ([d] if d else [])


def validate(rows, today: date) -> list[str]:
    """Every problem in the file, one line each. Empty list = valid."""
    if not isinstance(rows, list) or not rows:
        return ['expected {"outcomes": [ ... ]} with at least one row']
    errs = []
    for i, r in enumerate(rows):
        if not isinstance(r, dict):
            errs.append(f"row {i}: not an object")
            continue
        errs += _shape_errors(i, r) + _value_errors(i, r, today)
    return errs


def resolve(r: dict) -> tuple[str | None, str | None]:
    """(document id, None) or (None, why). GET only."""
    pids = pid_variants(r["notion_page_id"])
    types = [r["source_type"]] if r.get("source_type") else list(CONTENT_DOC_TYPES)
    status, body = spine_client.req(
        "GET", f"/documents?notion_page_id=in.({','.join(pids)})&source_type=in.({','.join(types)})"
               f"&is_current=is.true&select=id,source_type&limit=3")
    if status >= 400:
        return None, f"documents read failed (HTTP {status})"
    docs = body or []
    if not docs:
        return None, ("no current content documents row; register it first: python3 .claude/scripts/substrate.py "
                      f"register-content-doc --source-type linkedin_post --notion-page-id {pids[0]} --title \"…\" "
                      "--doc-date YYYY-MM-DD --produced-by pre-event-content")
    if len(docs) > 1:
        return None, (f"{len(docs)} content documents on this page ({', '.join(d['source_type'] for d in docs)}); "
                      "add source_type to the row")
    return docs[0]["id"], None


def outcome_row(document_id: str, r: dict) -> dict:
    """The artifact_outcome row. target / outcome_value are null when absent: missing stays missing."""
    return {"document_id": document_id, "goal": r["goal"], "outcome": r["outcome"],
            "outcome_date": r["outcome_date"], "source": f"tag_outcome:{r['source']}",
            "target": r.get("target"), "outcome_value": r.get("outcome_value")}


def run(rows, *, dry: bool, today: date) -> tuple[int, list[str]]:
    errs = validate(rows, today)
    if errs:
        return EXIT_REFUSED, [f"REFUSED (nothing read or written): {e}" for e in errs]
    out, written, unresolved = [], 0, 0
    for r in rows:
        tag = f"{pid_variants(r['notion_page_id'])[0][:8]}… {r['outcome']}"
        if r["outcome"] in SKIPPED:
            out.append(f"skip {tag}: {r['outcome']} is not a confirmed grade (Notion keeps it; not mirrored)")
            continue
        doc, why = resolve(r)
        if not doc:
            unresolved += 1
            out.append(f"unresolved {tag}: {why}")
            continue
        row = outcome_row(doc, r)
        try:
            status, body = spine_client.write("artifact_outcome", row, dry_run=dry,
                                              prefer="resolution=merge-duplicates,return=minimal")
        except PIIViolation as e:
            return EXIT_REFUSED, out + [f"REFUSED {tag}: {e}"]
        if status >= 400:
            return EXIT_WRITE_FAILED, out + [f"FAILED {tag}: artifact_outcome write returned HTTP {status}"]
        written += 1
        out.append(f"{'would write' if dry else 'wrote'} {tag} -> artifact_outcome document {doc}")
    out.append(f"artifact_outcome: {written} {'would be written (dry run)' if dry else 'written'} · "
               f"{sum(1 for r in rows if r['outcome'] in SKIPPED)} skipped (pending/na) · {unresolved} unresolved")
    return (EXIT_UNRESOLVED if unresolved else 0), out


def main(argv: list[str]) -> int:
    if argv[:1] == ["--selftest"]:
        return 0 if selftest() else 1
    ap = argparse.ArgumentParser(description="Mirror confirmed /tag-outcome grades into artifact_outcome.")
    ap.add_argument("--outcomes", required=True, help='JSON file: {"outcomes": [...]}')
    ap.add_argument("--dry-run", action="store_true", help="validate, resolve and guard; write nothing")
    ap.add_argument("--today", default=date.today().isoformat(), help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    with open(a.outcomes, encoding="utf-8") as fh:
        doc = json.load(fh)
    rows = doc.get("outcomes") if isinstance(doc, dict) else None
    rc, lines = run(rows, dry=a.dry_run, today=date.fromisoformat(a.today))
    print("\n".join(lines), file=sys.stderr if rc == EXIT_REFUSED else sys.stdout)
    return rc


# ---------------------------------------------------------------------------------------------
# selftest — offline: spine_client.req is stubbed; spine_client.write's guard still runs for real
# ---------------------------------------------------------------------------------------------
def selftest() -> bool:
    checks = []

    def ok(name, cond):
        checks.append((name, bool(cond)))

    page_a, page_b, page_c = "a" * 32, "b" * 8 + "-" + "b" * 4 + "-" + "b" * 4 + "-" + "b" * 4 + "-" + "b" * 12, "c" * 32
    docs = [{"id": "doc-a", "notion_page_id": "a" * 32, "source_type": "linkedin_post"},
            {"id": "doc-b1", "notion_page_id": page_b, "source_type": "linkedin_post"},
            {"id": "doc-b2", "notion_page_id": page_b, "source_type": "carousel"}]
    writes: list = []

    def req(method, path, body=None, prefer=None, **kw):
        if method == "GET":
            m = re.search(r"notion_page_id=in\.\(([^)]*)\)&source_type=in\.\(([^)]*)\)", path)
            pids, types = m.group(1).split(","), m.group(2).split(",")
            return 200, [{"id": d["id"], "source_type": d["source_type"]} for d in docs
                         if d["notion_page_id"] in pids and d["source_type"] in types]
        spine_client.guard_body(path, body)
        writes.append((method, path, body, prefer))
        return 201, None

    today = date(2026, 12, 20)
    good = {"notion_page_id": page_a, "goal": "reach", "outcome": "hit", "outcome_date": "2026-12-19",
            "source": "linkedin_native", "target": "500 impressions", "outcome_value": "[LinkedIn] 620 impressions vs 500 target"}
    real = spine_client.req
    real_tel = spine_client._TELEMETRY_ON          # refusals below are expected: keep them out of the real log
    spine_client.telemetry(False)
    spine_client.req = req
    try:
        rc, lines = run([good], dry=False, today=today)
        ok("a confirmed hit writes one artifact_outcome row, upserted on the primary key",
           rc == 0 and len(writes) == 1 and writes[0][1] == "/artifact_outcome"
           and writes[0][3].startswith("resolution=merge-duplicates"))
        row = writes[0][2] if writes else {}
        ok("the row carries the measurement date and the producer-prefixed source",
           row.get("document_id") == "doc-a" and row.get("outcome_date") == "2026-12-19"
           and row.get("source") == "tag_outcome:linkedin_native" and row.get("goal") == "reach")

        writes.clear()
        bare = {k: v for k, v in good.items() if k not in ("target", "outcome_value")}
        rc, _ = run([bare], dry=False, today=today)
        ok("missing metrics stay missing: target and outcome_value are null, never 0 or ''",
           rc == 0 and writes and writes[0][2]["target"] is None and writes[0][2]["outcome_value"] is None)

        for k in ("source", "outcome_date", "goal", "outcome", "notion_page_id"):
            writes.clear()
            rc, lines = run([{kk: v for kk, v in good.items() if kk != k}], dry=False, today=today)
            ok(f"missing {k} refuses the whole run before any read or write", rc == EXIT_REFUSED and not writes
               and any(f"'{k}' is required" in ln for ln in lines))

        writes.clear()
        rc, lines = run([good, {**good, "outcome_date": "2026-12-25"}], dry=False, today=today)
        ok("a future measurement date refuses the run; the valid row is not written either",
           rc == EXIT_REFUSED and not writes and any("in the future" in ln for ln in lines))
        for bad, why in (({"outcome": "great"}, "outcome must be one of"), ({"goal": "vibes"}, "goal must be one of"),
                         ({"outcome_date": "12/19/2026"}, "YYYY-MM-DD"), ({"source": "LinkedIn Analytics!"}, "short slug"),
                         ({"notion_page_id": "not-a-page"}, "not a Notion page id"),
                         ({"impressions": 620}, "unknown keys"), ({"outcome_value": 620}, "must be a string")):
            writes.clear()
            rc, lines = run([{**good, **bad}], dry=False, today=today)
            ok(f"invalid {sorted(bad)[0]} refuses ({why})", rc == EXIT_REFUSED and not writes
               and any(why in ln for ln in lines))

        writes.clear()
        rc, lines = run([{**good, "outcome": "pending"}, {**good, "notion_page_id": page_c, "goal": "internal",
                                                          "outcome": "na"}], dry=False, today=today)
        ok("pending and na are reported and never mirrored", rc == 0 and not writes
           and sum("not a confirmed grade" in ln for ln in lines) == 2)

        writes.clear()
        rc, lines = run([good, {**good, "notion_page_id": page_c}], dry=False, today=today)
        ok("a page with no documents row is skipped with the register command; the rest are written (exit 3)",
           rc == EXIT_UNRESOLVED and len(writes) == 1 and any("register-content-doc" in ln for ln in lines))

        writes.clear()
        rc, lines = run([{**good, "notion_page_id": page_b}], dry=False, today=today)
        ok("two content documents on one page are ambiguous until source_type is given",
           rc == EXIT_UNRESOLVED and not writes and any("add source_type" in ln for ln in lines))
        rc, _ = run([{**good, "notion_page_id": page_b.replace("-", ""), "source_type": "carousel"}], dry=False, today=today)
        ok("source_type picks the carousel document (undashed page id matches the dashed row)",
           rc == 0 and writes and writes[-1][2]["document_id"] == "doc-b2")

        writes.clear()
        rc, lines = run([{**good, "outcome_value": "[HubSpot] replied from jane.doe@example.com"}], dry=False, today=today)
        ok("an email in outcome_value is refused by the ADR-9 guard (exit 2, nothing written)",
           rc == EXIT_REFUSED and not writes and any("email" in ln for ln in lines))

        writes.clear()
        rc, lines = run([good], dry=True, today=today)
        ok("--dry-run resolves and guards but writes nothing", rc == 0 and not writes
           and any(ln.startswith("would write") for ln in lines))
    finally:
        spine_client.req = real
        spine_client.telemetry(real_tel)

    failed = [n for n, c in checks if not c]
    for n, c in checks:
        print(f"{'ok  ' if c else 'FAIL'} {n}")
    print(f"selftest: {len(checks) - len(failed)}/{len(checks)} passed")
    return not failed


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
