#!/usr/bin/env python3
"""ledger_refetch — re-derive web-verified Evidence Ledger rows from page text that CODE fetched (YED-495).

Why: specialists wrote each row's verbatim quote themselves, from WebFetch, which returns a summary, not the page. A
self-reported quote is not proof, and four rounds of prompt rules moved the staging quote-check pass rate only from
27% to 61% (Madison Avenue, 2026-11-22, 40/66). In YED-493, page text fetched by code and given to an agent with no
tools gave 60/62 passes. This moves the proof into code:

  1 prepare   code parses the ledger rows (substrate.parse_ledger), fetches each cited URL once
              (substrate.fetch_page) and writes the extractor's input: per URL, the page text plus the specialist
              claims that cite it. It also writes that input into ready-to-run copies of the workflow
              (<out>.extract-1.js, -2.js, …), because the page text is too big to pass as `args` by hand (1.6 MB on
              2027-01-01) and the Workflow tool refuses a script over 524,288 bytes (YED-683). It stays a workflow
              so the extractor has no tools and runs on the plan, not on API credits
  2 extract   the `ledger-extract` workflow (.claude/workflows/ledger-extract.js): one no-tools agent per batch of
              pages writes, for each claim, a quote copied from the fetched text and a claim written from that quote,
              or "none". Run every copy prepare wrote
  3 swap      code rewrites the Evidence Set: each extracted row gets the new claim + quote + the fetch stamp; a row
              with no extraction keeps its claim, source, url and date but loses its quote (an unapproved candidate).
              Takes every copy's result; refuses to write if one was left out. A claim whose agent failed is counted
              and treated as "none"

The specialists' claim/url/source/date still say WHAT to fetch; quote_check at staging stays the deterministic gate.
Runs in the parent between the Scan-head approval and Step 4.2a. Network: GET only (fetch_page). No graph, Notion or
HubSpot writes.

  .venv/bin/python .claude/scripts/ledger_refetch.py prepare --evidence <slug>.evidence.md --out <scratch>/<slug>.refetch.json
  (run the Workflow tool once per <slug>.refetch.extract-<n>.js it lists, as scriptPath, with no args)
  .venv/bin/python .claude/scripts/ledger_refetch.py swap --evidence <slug>.evidence.md --prepared <scratch>/<slug>.refetch.json \
      --extracted <each run's output file, in any order> --out <slug>.evidence.md
  .venv/bin/python .claude/scripts/ledger_refetch.py --selftest
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

BATCH_CHARS = 90_000      # page text per extractor agent (Sonnet context, with room for the rules and claims)
PAGE_CAP = 40_000         # chars of one page passed to the extractor; quote_check reads the full page at staging
SCRIPT_CAP = 500_000      # bytes per generated workflow script; the Workflow tool refuses over 524,288
WORKFLOW = os.path.join(HERE, "..", "workflows", "ledger-extract.js")
ARGS_LINE = "const A = args || {}"   # the one line in ledger-extract.js that a generated copy replaces
LEDGER_HEAD = re.compile(r"^##### Evidence Ledger — (.+?)\s*$")


def _fields(line: str) -> dict:
    f = {}
    for part in line[2:].split(" | "):
        k, _, v = part.partition(":")
        f[k.strip()] = v.strip()
    return f


def web_rows(md: str) -> list[dict]:
    """Every '- claim: … | tier: web-verified | … url: http…' bullet under an Evidence Ledger heading, with its line
    number, so swap can rewrite exactly that line."""
    out, entity = [], None
    for i, line in enumerate(md.splitlines()):
        m = LEDGER_HEAD.match(line)
        if m:
            entity = m.group(1)
            continue
        if not line.startswith("- claim:") or not entity:
            continue
        f = _fields(line)
        if f.get("tier") != "web-verified" or not f.get("url", "").startswith(("http://", "https://")):
            continue
        out.append({"rid": f"r{len(out)}", "line": i, "entity": entity, "claim": f.get("claim", ""),
                    "source": f.get("source", ""), "url": f["url"], "date": f.get("date", ""),
                    "quote": f.get("quote", ""), "fetched": f.get("fetched", "")})
    return out


def batches(pages: list[dict]) -> list[list[dict]]:
    out, cur, size = [], [], 0
    for p in pages:
        n = len(p["text"])
        if cur and size + n > BATCH_CHARS:
            out.append(cur)
            cur, size = [], 0
        cur.append(p)
        size += n
    if cur:
        out.append(cur)
    return out


def _embed(batch_list: list[list[dict]]) -> str:
    """ASCII JSON, so no page text can put a control character or a line separator in the script (the Workflow tool
    refuses those). json.dumps leaves DEL as is, so escape it here."""
    return json.dumps({"batches": batch_list}).replace("\x7f", "\\u007f")


def label(template: str, i: int, n: int) -> str:
    """Name each copy, so parallel runs can be told apart."""
    return template if n == 1 else template.replace("name: 'ledger-extract'", f"name: 'ledger-extract-{i}-of-{n}'", 1)


def scripts(template: str, batch_list: list[list[dict]], cap: int = SCRIPT_CAP) -> list[tuple[str, list[str]]]:
    """The workflow with its input written in, as many copies as the size cap needs: [(script, its claim ids)].
    Batches stay whole where they fit, so each agent sees what it would have seen. A batch too big on its own (text
    that escapes to several bytes a character) is split by page."""
    if template.count(ARGS_LINE) != 1:
        raise SystemExit(f"ledger_refetch: expected exactly one `{ARGS_LINE}` in ledger-extract.js; update ARGS_LINE")
    room = cap - len(template.encode()) - 50      # 50: the longer name label() gives each copy
    size = lambda bl: len(_embed(bl))
    units: list[list[dict]] = []
    for b in batch_list:
        if size([b]) <= room:
            units.append(b)
            continue
        cur: list[dict] = []
        for p in b:
            if size([[p]]) > room:
                raise SystemExit(f"ledger_refetch: one page is over the script cap on its own: {p['url']}")
            if cur and size([cur + [p]]) > room:
                units.append(cur)
                cur = []
            cur.append(p)
        units.append(cur)
    groups: list[list[list[dict]]] = []
    for u in units:
        if groups and size(groups[-1] + [u]) <= room:
            groups[-1].append(u)
        else:
            groups.append([u])
    return [(label(template, i, len(groups)).replace(ARGS_LINE, "const A = " + _embed(g)),
             [c["rid"] for b in g for p in b for c in p["claims"]]) for i, g in enumerate(groups, 1)]


def merge_results(results: list[dict], names: list[str] | None = None) -> dict:
    """Join the runs' results. Each is the workflow's result, or the run's output file, which holds it under `result`.
    `missing` is the workflow's own list of claims whose agent returned nothing."""
    rows, missing = [], []
    for i, r in enumerate(results):
        r = r["result"] if isinstance(r.get("result"), dict) else r
        if not isinstance(r.get("rows"), list):
            raise SystemExit(f"ledger_refetch: no `rows` in {names[i] if names else f'result {i + 1}'}; pass each run's "
                             "output file")
        rows += r["rows"]
        missing += r.get("missing") or []
    return {"rows": rows, "missing": missing}


def absent_parts(prepared: dict, extracted: dict) -> list[int]:
    """1-based numbers of the generated scripts whose claims appear nowhere, not even as missing: that run's file was
    not passed."""
    got = {e.get("rid") for e in extracted["rows"]} | set(extracted.get("missing") or [])
    return [i for i, rids in enumerate(prepared.get("parts") or [], 1) if rids and not got & set(rids)]


def prepare(md: str, fetch) -> dict:
    rows = web_rows(md)
    by_url: dict[str, list[dict]] = {}
    for r in rows:
        by_url.setdefault(r["url"], []).append(r)
    pages, failed = [], []
    for url, rs in by_url.items():
        text = fetch(url)
        stamp = __import__("substrate")._utc_stamp()
        if not text:
            failed.append(url)
            continue
        text = " ".join(text.split())[:PAGE_CAP]
        pages.append({"url": url, "fetched": stamp, "text": text,
                      "claims": [{"rid": r["rid"], "entity": r["entity"], "claim": r["claim"]} for r in rs]})
    return {"rows": rows, "fetch_failed": failed,
            "workflow_args": {"batches": batches(pages)},
            "stamps": {p["url"]: p["fetched"] for p in pages}}


def swap(md: str, prepared: dict, extracted: dict) -> tuple[str, dict]:
    """extracted = {"rows": [{"rid", "claim", "quote"} | {"rid", "none": true}, ...]} (the workflow's result)."""
    got = {e["rid"]: e for e in extracted.get("rows", []) if e.get("rid")}
    lines = md.splitlines()
    stats = {"rows": 0, "extracted": 0, "none": 0, "fetch_failed": 0}
    for r in prepared["rows"]:
        stats["rows"] += 1
        e = got.get(r["rid"])
        stamp = prepared["stamps"].get(r["url"])
        if e and not e.get("none") and e.get("quote") and e.get("claim") and stamp:
            stats["extracted"] += 1
            claim, quote, fetched = e["claim"].strip(), e["quote"].strip(), stamp
            lines[r["line"]] = (f"- claim: {claim} | tier: web-verified | source: {r['source']} | url: {r['url']} | "
                                f"date: {r['date']} | quote: {quote} | fetched: {fetched}")
        else:
            stats["fetch_failed" if not stamp else "none"] += 1
            lines[r["line"]] = (f"- claim: {r['claim']} | tier: web-verified | source: {r['source']} | url: {r['url']} | "
                                f"date: {r['date']}")
    return "\n".join(lines) + ("\n" if md.endswith("\n") else ""), stats


def selftest() -> bool:
    md = ("### Companies\n##### Evidence Ledger — Acme\n"
          "- claim: Acme raised $4M | tier: web-verified | source: TC | url: https://a.example/x | date: 2026-10-01 | quote: q | fetched: 2026-11-01T00:00:00Z\n"
          "- claim: Acme hires | tier: web-verified | source: Blog | url: https://b.example/y | date: 2026-10-02\n"
          "- claim: a lead | tier: email-signal | source: Gmail | url: n/a | date: 2026-10-03\n"
          "- claim: gone page | tier: web-verified | source: X | url: https://c.example/z | date: 2026-10-04 | quote: q2 | fetched: 2026-11-01T00:00:00Z\n")
    pages = {"https://a.example/x": "Acme   raised $4 million in seed funding.", "https://b.example/y": "Acme is hiring.",
             "https://c.example/z": None}
    p = prepare(md, lambda u: pages[u])
    ex = {"rows": [{"rid": "r0", "claim": "Acme raised $4 million in seed funding", "quote": "Acme raised $4 million in seed funding."},
                   {"rid": "r1", "none": True}]}
    out, st = swap(md, p, ex)
    L = out.splitlines()
    checks = [
        ("web rows only (email-signal skipped)", [r["rid"] for r in p["rows"]] == ["r0", "r1", "r2"]),
        ("one fetch per URL; a failed fetch is listed", p["fetch_failed"] == ["https://c.example/z"]
         and sum(len(b) for b in p["workflow_args"]["batches"]) == 2),
        ("page text whitespace-normalised for the extractor", p["workflow_args"]["batches"][0][0]["text"].startswith("Acme raised $4")),
        ("extracted row: new claim + quote + CODE's fetch stamp", "quote: Acme raised $4 million in seed funding." in L[2]
         and "fetched: 2026-11-01" not in L[2] and "source: TC | url: https://a.example/x | date: 2026-10-01" in L[2]),
        ("'none' row keeps claim/source/url/date and loses any quote", L[3].endswith("date: 2026-10-02") and "quote:" not in L[3]),
        ("failed-fetch row drops the self-reported quote", "quote:" not in L[5] and "gone page" in L[5]),
        ("non-web rows untouched", L[4] == md.splitlines()[4]),
        ("stats", st == {"rows": 3, "extracted": 1, "none": 1, "fetch_failed": 1}),
    ]
    checks += split_checks(md, p)
    for name, ok in checks:
        print(("  ✓ " if ok else "  ✗ ") + name)
    print(f"selftest: {sum(v for _, v in checks)}/{len(checks)} pass")
    return all(v for _, v in checks)


def split_checks(md: str, p: dict) -> list[tuple[str, bool]]:
    template = open(WORKFLOW, encoding="utf-8").read()
    page = lambda i, text: {"url": f"https://p.example/{i}", "fetched": "t", "text": text,
                            "claims": [{"rid": f"r{i}", "entity": "E", "claim": "c"}]}
    read = lambda s: json.loads(next(l for l in s.splitlines() if l.startswith("const A = "))[len("const A = "):])
    flat = lambda ss: [pg for s, _ in ss for b in read(s)["batches"] for pg in b]
    big = batches([page(i, "x" * 40_000) for i in range(40)])            # 1.6 MB, the 2027-01-01 size
    bs = scripts(template, big)
    dirty = batches([page(0, "a\x1b\x7f\r\u2028`${x}` \"q\" </script> é")])
    ds = scripts(template, dirty)
    wide = batches([page(i, "日" * 30_000) for i in range(6)])           # 6 bytes a character: a batch is over the cap
    ws = scripts(template, wide)
    two = {"rows": p["rows"], "parts": [["r0"], ["r1"]]}
    one = {"rows": [{"rid": "r0", "none": True}]}
    return [
        ("split: every script is under the Workflow tool's limit", all(len(s.encode()) <= SCRIPT_CAP for s, _ in bs + ws)
         and len(bs) > 1),
        ("split: no page lost, repeated or reordered", flat(bs) == [pg for b in big for pg in b]
         and flat(ws) == [pg for b in wide for pg in b]),
        ("split: a batch over the cap once escaped is split by page", len(wide) == 2
         and sum(len(read(s)["batches"]) for s, _ in ws) > 2),
        ("split: nothing fetched, no scripts", scripts(template, []) == []),
        ("split: copies are named apart", "ledger-extract-2-of-" in bs[1][0] and "ledger-extract-1-of-" in bs[0][0]),
        ("split: batches that fit stay whole", [b for s, _ in bs for b in read(s)["batches"]] == big),
        ("split: control characters are escaped, text unchanged", flat(ds)[0]["text"] == dirty[0][0]["text"]
         and not re.search(r"[\x00-\x08\x0b-\x1f\x7f\u2028\u2029]", ds[0][0])),
        ("split: the rest of the workflow is untouched", all(
            [l for l in s.splitlines() if not l.startswith(("const A = ", "  name: "))]
            == [l for l in template.splitlines() if not l.startswith(("const A = ", "  name: "))] for s, _ in bs)),
        ("split: small input is one script", len(scripts(template, p["workflow_args"]["batches"])) == 1),
        ("merge: result files and bare results join", merge_results([{"result": one}, {"rows": [{"rid": "r1"}]}])["rows"]
         == one["rows"] + [{"rid": "r1"}]),
        ("merge: a left-out run is named", absent_parts(two, one) == [2] and absent_parts(two, {"rows": [
            {"rid": "r0"}, {"rid": "r1", "none": True}]}) == []),
        ("merge: a run whose agents all failed is not a left-out run", absent_parts(two, merge_results(
            [one, {"result": {"rows": [], "missing": ["r1"]}}])) == []),
        ("merge: files prepared before the split still swap", absent_parts({"rows": []}, one) == []),
    ]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", nargs="?", choices=["prepare", "swap"])
    ap.add_argument("--evidence")
    ap.add_argument("--out")
    ap.add_argument("--prepared")
    ap.add_argument("--extracted", nargs="+")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return 0 if selftest() else 1
    if not (a.cmd and a.evidence and a.out):
        ap.error("prepare|swap with --evidence and --out (or --selftest)")
    md = open(a.evidence, encoding="utf-8").read()
    if a.cmd == "prepare":
        import substrate
        p = prepare(md, substrate.fetch_page)
        stem = re.sub(r"\.json$", "", a.out)
        made = scripts(open(WORKFLOW, encoding="utf-8").read(), p["workflow_args"]["batches"])
        for old in glob.glob(glob.escape(stem) + ".extract-*.js"):   # a rerun may need fewer
            if re.fullmatch(r"\.extract-\d+\.js", old[len(stem):]):
                os.remove(old)
        p["parts"] = [rids for _, rids in made]
        for i, (text, _) in enumerate(made, 1):
            open(f"{stem}.extract-{i}.js", "w", encoding="utf-8").write(text)
        json.dump(p, open(a.out, "w", encoding="utf-8"), ensure_ascii=False)
        n = sum(len(pg["claims"]) for b in p["workflow_args"]["batches"] for pg in b)
        print(f"prepare: {len(p['rows'])} web rows · {sum(len(b) for b in p['workflow_args']['batches'])} pages fetched · "
              f"{len(p['fetch_failed'])} fetch failed · {n} claims to extract · {len(p['workflow_args']['batches'])} batches")
        for i in range(1, len(made) + 1):
            print(f"run: {os.path.abspath(stem)}.extract-{i}.js")
        if not made:
            print("run: nothing to extract; go straight to swap, without --extracted")
        return 0
    if not a.prepared:
        ap.error("swap needs --prepared")
    prepared = json.load(open(a.prepared, encoding="utf-8"))
    if not a.extracted and prepared["workflow_args"]["batches"]:
        ap.error("swap needs --extracted: every run's output file")
    files = a.extracted or []
    extracted = merge_results([json.load(open(f, encoding="utf-8")) for f in files], files)
    absent = absent_parts(prepared, extracted)
    if absent:
        print(f"swap: NOT WRITTEN. No result for {', '.join(f'extract-{i}.js' for i in absent)}: run it, or pass its "
              "output file to --extracted", file=sys.stderr)
        return 3
    out, st = swap(md, prepared, extracted)
    open(a.out, "w", encoding="utf-8").write(out)
    lost = len(extracted["missing"])
    print("swap: " + " · ".join(f"{k} {v}" for k, v in st.items())
          + (f" · {lost} of the none: agent returned nothing, rerun that script to recover them" if lost else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
