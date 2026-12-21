#!/usr/bin/env python3
"""ats_pull.py — role-radar Step 1 as code: registry → ATS boards → projected, title-filtered TSV (YED-255).

Replaces the "5–6 companies per distillation subagent" fan-out, which spent model tokens running curl | jq.
Zero tokens: the raw boards (0.5–12 MB) never enter a model's context. What stays with the model (Step 3)
is judgment: reading each passing role's JD for mechanism (book vs own-the-funnel, IC vs manager, territory).

  ats_pull.py [--registry .claude/references/target-companies.md] [--only Anthropic,Runway]
              [--out roles.tsv] [--jd-dir DIR] [--floor N | --me-model PATH] [--any-location] [--selftest]

TSV columns: company vendor key title url location posted updated remote comp_text comp_verdict comp_figure comp_rule
  key      = {vendor}:{id} — the Step 2 natural key (Workable: shortcode)
  location = default filter NYC + Remote (US); a multi-location string passes if any part matches
  posted   = true posted date (Ashby/Lever/Workable); EMPTY for Greenhouse (updated_at is last-modified, not posted)
  comp_*   = comp_gate.py verdict WITHOUT the emerging-seller flag (a JD judgment): re-run comp_gate --emerging in
             Step 3 when the JD is pitched at an emerging seller.
--jd-dir writes one plain-text JD per passing row ({key}.txt, ':' → '_') for the Step 3 mechanism read.
stderr ends with the gap line Step 4 must report: "N companies returned 0 rows … · M errored … · K excluded … ·
comp gate: ON|OFF", then the unmatched-titles block: in-location titles that hit NEITHER the keep- nor the drop-list
(the blind spot that hid Ramp's Activation Managers until 2026-10-11; ADR-12 #3), narrowed to titles that sound
commercial and aren't a known non-seller family (SDR/BDR, ops, enablement, people, finance). Skim it each scan; a title
that should be in becomes a keep-list ruling. Struck-through registry companies (~~Harvey~~) are skipped, not fetched.
Exit 0 on a completed run (gaps included), 2 on bad args, 3 when the registry can't be parsed.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(__file__))
import comp_gate  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
REGISTRY = os.path.join(ROOT, ".claude", "references", "target-companies.md")
UA = "Mozilla/5.0 (role-radar ats_pull)"
ENDPOINT = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{t}/jobs?content=true",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{t}?includeCompensation=true",
    "lever": "https://api.lever.co/v0/postings/{t}?mode=json",
    "workable": "https://apply.workable.com/api/v1/widget/accounts/{t}?details=true",
}
# Title filter — mirrors role-radar SKILL.md Step 1 (keep-list, then the drop-list WINS; no protected set).
KEEP = re.compile(r"Customer Success|\bCSM\b|Account Manager|Account Director|Account Executive|Engagement Manager|"
                  r"Sales Director|Sales Lead|Sales Leader|Enterprise Sales Director|VP,? Sales|Head of Sales|"
                  r"Growth Strategist|Growth Account|Growth AE|Scaled Growth|Named Account|Client Director|"
                  r"Client Partner|Relationship Manager|Activation Manager", re.I)   # Activation = CS with a book (2026-10-11)
DROP = re.compile(r"Engineer|Developer|Designer|Scientist|Researcher|Recruiter|Accountant|Controller|Counsel|"
                  r"Marketing Manager|Product Manager|Program Manager|Content|Brand|Demand Gen|"
                  r"Technical Account Manager|"
                  r"\bFinance\b|FP&A|Accounting|Treasury|Payroll|Procurement|Spend Management|\bERP\b|"   # finance / resource
                  r"Financial Services|\bFinServ\b", re.I)   # planning roles and FS territories OUT (2026-10-11)
# Unmatched-titles surfacing (ADR-12 #3) — display only, never changes which rows pass. A title neither list rules on
# is shown when it sounds commercial and is not a known non-seller family (SDR/BDR, ops, enablement, people, finance…).
COMMERCIAL = re.compile(r"customer|account|client|sales|revenue|partner|growth|business|onboarding|activation|success|"
                        r"commercial|\bGTM|go-to-market|deal|expansion|renewal|adoption|implementation|deployment|"
                        r"relationship", re.I)
QUIET = re.compile(r"development rep|\bSDR\b|\bBDR\b|operations|\bops\b|enablement|compensation|people|talent|recruit|"
                   r"finance|marketing|analyst|associate|specialist|coordinator|intern|counsel|legal|security|policy|"
                   r"support|safeguard|systems|payroll|\btax\b|treasury|data", re.I)
COMP_LINE = re.compile(r"[^.\n]*\$\s*\d[\d,]*(?:\.\d+)?\s*[kK]?[^.\n]*")
# Location default = NYC + Remote (US) (SKILL Inputs). Multi-location strings pass when ANY part matches;
# an empty location passes (unknown is not a reject). --any-location turns the filter off.
LOC_US = re.compile(r"New York|\bNYC\b|Brooklyn|Manhattan|United States|North America|Americas", re.I)
LOC_US_CASE = re.compile(r"\bNY\b|\bUSA?\b|\bU\.S\.(?:A\.)?")            # case-sensitive: never the word "us"
REMOTE = re.compile(r"Remote|Anywhere", re.I)
NON_US = re.compile(r"Europe|\bEU\b|EMEA|APAC|LATAM|\bUK\b|United Kingdom|London|Germany|Berlin|France|Paris|"
                    r"Spain|Ireland|Dublin|Netherlands|Amsterdam|Poland|Israel|India|Canada|Toronto|Mexico|Brazil|"
                    r"Australia|Japan|Tokyo|Singapore|Korea|Seoul|Austria|Italy|Milan|Rome|Portugal|Lisbon|Denmark|Copenhagen|"
                    r"Sweden|Stockholm|Norway|Finland|Switzerland|Zurich|Belgium|Czech|Prague|Romania|\bDACH\b|"
                    r"Nordics|New Zealand|Bangalore|Bengaluru|Pune|Hyderabad|Asia|Africa|Argentina|Colombia|Chile|"
                    r"Philippines|China|Hong Kong|Taiwan|Indonesia|Vietnam|Vancouver|Montreal|Sydney|Melbourne", re.I)
# A JD sentence counts as comp only when it talks about pay, and not about customers' money.
COMP_KW = re.compile(r"salary|\bpay\b|compensation|\bOTE\b|on[- ]target|\bbase\b|earnings|commission", re.I)
NOT_COMP = re.compile(r"\bspend\b|revenue|\bARR\b|funding|raised|valuation|deal size|contract value|\bACV\b|budget", re.I)
COLS = ["company", "vendor", "key", "title", "url", "location", "posted", "updated", "remote",
        "comp_text", "comp_verdict", "comp_figure", "comp_rule"]


def parse_registry(md: str) -> list[dict]:
    """Rows of the '## Company → ATS registry' table: | Company | ATS | `token` |."""
    m = re.search(r"^## Company → ATS registry.*?$(.*?)(?=^##+ )", md, re.S | re.M)
    if not m:
        return []
    out = []
    for line in m.group(1).splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 3 and cells[1].lower() in ENDPOINT:
            tok = re.search(r"`([^`]+)`", cells[2])
            name = re.sub(r"[*~]", "", cells[0]).strip()
            if tok:
                out.append({"company": name, "vendor": cells[1].lower(), "token": tok.group(1),
                            "excluded": "~~" in cells[0]})
    return out


def keep_location(loc: str) -> bool:
    """NYC + Remote (US). `loc` may join several locations with "|" (primary + secondaries, YED-650).
    1. Any part naming NYC or the US passes.
    2. Otherwise a posting that names a non-US place anywhere drops, so "London | Remote" and
       "Remote, Austria" drop: a bare "Remote" tag next to a foreign office is not a US-remote role.
    3. Otherwise any remote part passes ("Remote-Friendly (Travel Required) | San Francisco, CA",
       "Texas Remote"). Empty = unknown, passes."""
    if not loc.strip():
        return True
    parts = re.split(r"[|;/]| or ", loc)
    if any(LOC_US.search(p) or LOC_US_CASE.search(p) for p in parts):
        return True
    if NON_US.search(loc):
        return False
    return any(REMOTE.search(p) for p in parts)


def keep_title(title: str) -> bool:
    return bool(KEEP.search(title)) and not DROP.search(title)


def unmatched_title(title: str) -> bool:
    """Neither list ruled on it, it sounds commercial, and it isn't a known non-seller family. Coverage gaps hide here."""
    return (not KEEP.search(title) and not DROP.search(title)
            and bool(COMMERCIAL.search(title)) and not QUIET.search(title))


def _plain(s: str | None) -> str:
    s = s or ""
    for _ in range(3):          # Greenhouse double-escapes (&amp;mdash;) — decode until stable
        u = html.unescape(s)
        if u == s:
            break
        s = u
    s = re.sub(r"<(br|/p|/li|/h\d)[^>]*>", "\n", s, flags=re.I)
    return re.sub(r"[ \t]+", " ", re.sub(r"<[^>]+>", " ", s)).strip()


def _locations(primary, extra) -> str:
    """Primary location plus every secondary one, " | "-joined and de-duplicated in order (YED-650).
    keep_location splits on "|", so a role listed "San Francisco" first and "New York City" second
    passes. Before this, every vendor kept only the primary, which hid NYC-eligible roles at companies
    that list SF first (Perplexity: 9 of 11 GTM roles, 2026-12-20)."""
    if not isinstance(extra, (list, tuple)):
        extra = [extra]
    seen, out = set(), []
    for loc in [primary, *extra]:
        for part in (loc.split("|") if isinstance(loc, str) else []):
            part = part.strip()
            if part and part.lower() not in seen:
                seen.add(part.lower())
                out.append(part)
    return " | ".join(out)


def project(vendor: str, data) -> list[dict]:
    """Raw board JSON → [{id,title,url,location,posted,updated,remote,jd,comp_src}]."""
    rows = []
    if vendor == "greenhouse":
        for j in data.get("jobs", []):
            rows.append({"id": j.get("id"), "title": j.get("title", ""), "url": j.get("absolute_url", ""),
                         "location": _locations((j.get("location") or {}).get("name", ""),
                                                  [o.get("name") for o in j.get("offices") or [] if isinstance(o, dict)]),
                         "posted": "",
                         "updated": (j.get("updated_at") or "")[:10], "remote": "", "jd": _plain(j.get("content")),
                         "comp_src": ""})
    elif vendor == "ashby":
        for j in data.get("jobs", []):
            if not j.get("isListed", True):
                continue
            comp = (j.get("compensation") or {}).get("compensationTierSummary") or ""
            rows.append({"id": j.get("id"), "title": j.get("title", ""), "url": j.get("jobUrl", ""),
                         "location": _locations(j.get("location"), [s.get("location") for s in j.get("secondaryLocations") or []
                                                                    if isinstance(s, dict)]),
                         "posted": (j.get("publishedAt") or "")[:10],
                         "updated": "", "remote": str(bool(j.get("isRemote"))).lower(),
                         "jd": j.get("descriptionPlain") or _plain(j.get("descriptionHtml")), "comp_src": comp})
    elif vendor == "lever":
        for j in data:
            ms = j.get("createdAt")
            posted = time.strftime("%Y-%m-%d", time.gmtime(ms / 1000)) if isinstance(ms, (int, float)) else ""
            rng = j.get("salaryRange") or {}
            usd_year = rng.get("currency", "USD") == "USD" and rng.get("interval", "per-year-salary") == "per-year-salary"
            comp = f"${rng['min']:,} - ${rng['max']:,}" if usd_year and rng.get("min") and rng.get("max") else ""
            rows.append({"id": j.get("id"), "title": j.get("text", ""), "url": j.get("hostedUrl", ""),
                         "location": _locations((j.get("categories") or {}).get("location", ""),
                                                  (j.get("categories") or {}).get("allLocations") or []),
                         "posted": posted,
                         "updated": "", "remote": "", "jd": j.get("descriptionPlain") or _plain(j.get("description")),
                         "comp_src": comp})
    elif vendor == "workable":
        for j in data.get("jobs", []):
            rows.append({"id": j.get("shortcode"), "title": j.get("title", ""), "url": j.get("shortlink", ""),
                         "location": _locations(f"{j.get('city') or ''} {j.get('country') or ''}".strip(),
                                                  [f"{x.get('city') or ''} {x.get('country') or ''}".strip()
                                                   for x in j.get("locations") or [] if isinstance(x, dict)]),
                         "posted": j.get("published_on") or "", "updated": "",
                         "remote": str(bool(j.get("telecommuting"))).lower(), "jd": _plain(j.get("description")),
                         "comp_src": ""})
    return rows


def comp_text(row: dict) -> str:
    """Structured comp field first; else the first JD sentence carrying a $ amount that parses as comp."""
    if row["comp_src"]:
        return row["comp_src"]
    for m in COMP_LINE.finditer(row["jd"]):
        sent = m.group(0)
        if COMP_KW.search(sent) and not NOT_COMP.search(sent) and comp_gate.parse_comp(sent):
            return m.group(0).strip()[:240]
    return ""


def fetch(vendor: str, token: str) -> object:
    url = ENDPOINT[vendor].format(t=token)
    last = None
    for timeout in (30, 60):   # retry once with a longer timeout (SKILL Failure modes)
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except Exception as e:  # noqa: BLE001 — every failure is reported by name, never swallowed
            last = e
    raise RuntimeError(f"{type(last).__name__}: {last}")


def run(entries: list[dict], floor: int | None, jd_dir: str | None,
        any_location: bool = False) -> tuple[list[dict], list[str], list[str], int, list[str], list[dict]]:
    """Returns (rows, empty, errored, scanned, unmatched, board_stats).

    board_stats carries per-board UNFILTERED posting counts and status — the pulse's roles_open is
    this count (title-filtered counts would make roles_open ≡ gtm_roles, a review finding). Names in
    board_stats go to the --summary file only, which the Action deletes; --quiet logs carry counts."""
    out, empty, errored, scanned, unmatched, stats = [], [], [], 0, [], []
    for e in entries:
        if e["excluded"]:      # struck through in the registry (e.g. ~~Harvey~~): every role auto-rejects on company fit
            continue
        try:
            raw = project(e["vendor"], fetch(e["vendor"], e["token"]))
        except Exception as err:  # noqa: BLE001
            errored.append(f"{e['company']} ({e['vendor']}/{e['token']}: {err})")
            stats.append({"company": e["company"], "postings": 0, "status": "error"})
            continue
        scanned += len(raw)
        stats.append({"company": e["company"], "postings": len(raw),
                      "status": "zero" if not raw else "ok"})
        for r in raw:
            if not (any_location or keep_location(r["location"])):
                continue
            if not keep_title(r["title"]):
                if unmatched_title(r["title"]):
                    unmatched.append(f"{e['company']}: {r['title'].strip()}")
                continue
            key = f"{e['vendor']}:{r['id']}"
            ct = comp_text(r)
            g = comp_gate.gate(comp_gate.parse_comp(ct), floor) if floor else {"verdict": "", "figure": "", "rules": []}
            out.append({"company": e["company"], "vendor": e["vendor"], "key": key, "title": r["title"],
                        "url": r["url"], "location": r["location"], "posted": r["posted"], "updated": r["updated"],
                        "remote": r["remote"], "comp_text": ct, "comp_verdict": g["verdict"],
                        "comp_figure": g["figure"] if g["figure"] is not None else "", "comp_rule": "; ".join(g["rules"])})
            if jd_dir:
                with open(os.path.join(jd_dir, key.replace(":", "_") + ".txt"), "w", encoding="utf-8") as fh:
                    fh.write(f"{r['title']} @ {e['company']}\n{r['url']}\n\n{r['jd']}\n")
    return out, empty, errored, scanned, sorted(set(unmatched)), stats


def _tsv(v) -> str:
    return str(v).replace("\t", " ").replace("\n", " ")


def selftest() -> int:
    ok, n = 0, 0

    def check(name, cond):
        nonlocal ok, n
        n += 1; ok += bool(cond)
        print(f"  {'✓' if cond else '✗'} {name}")

    reg = parse_registry("## Company → ATS registry (x)\n\n| Company | ATS | Token / board |\n|---|---|---|\n"
                         "| Anthropic | greenhouse | `anthropic` |\n| ***Higgsfield AI*** | ashby | `higgsfieldai` |\n"
                         "| ~~Harvey~~ | ashby | `harvey` |\n| Hugging Face | workable | `huggingface` |\n\n### Next\n"
                         "| Flourish | ashby | `Flourish` |\n")
    check("registry: 4 rows from the registry section only", len(reg) == 4)
    check("registry: markdown stripped from names", reg[1]["company"] == "Higgsfield AI")
    check("registry: struck-through company flagged excluded", reg[2]["excluded"] and not reg[0]["excluded"])
    for t, want in [("Enterprise Sales Director", True), ("Engagement Manager, DaaS", True),
                    ("Strategic Account Executive", True), ("Growth Marketing Manager", False),
                    ("Senior Backend Engineer (Growth)", False), ("Technical Account Manager", False),
                    ("Solutions Engineer", False), ("Customer Success Manager, Enterprise", True),
                    ("Customer Activation Manager | Enterprise", True),
                    ("Enterprise Customer Activation Manager | Bill Pay & Procurement", False),
                    ("Account Executive, Financial Services", False), ("Strategic Finance, GTM", False),
                    ("Account Director, FP&A Solutions", False)]:
        check(f"title filter: {t!r} → {'keep' if want else 'drop'}", keep_title(t) == want)
    # Real titles (Ramp Ashby board, 2026-10-11; Ramp itself is cut, the titles still pin the Activation keep rule).
    ramp = ["Customer Activation Manager | Enterprise", "Customer Activation Manager | Mid-Market",
            "Customer Activation Manager | Scaled", "Customer Activation Manager | Strategic Enterprise",
            "Senior Customer Activation Manager | Scaled", "Enterprise Customer Activation Manager | Bill Pay & Procurement ",
            "Senior Customer Activation Manager | Partnerships ", "Customer Activation Manager | Commercial ",
            "Procurement Product Activation Manager"]
    check("title filter: real Activation titles kept unless they name a finance product",
          all(keep_title(t) != ("Procurement" in t) for t in ramp))
    check("unmatched: a title neither list rules on is surfaced", unmatched_title("Customer Onboarding Lead"))
    check("unmatched: a deliberately dropped title is not", not unmatched_title("Solutions Engineer"))
    check("unmatched: a known non-seller family is quiet", not unmatched_title("Sales Development Representative"))
    gh = project("greenhouse", {"jobs": [{"id": 7, "title": "AE", "absolute_url": "u", "location": {"name": "NYC"},
                                           "updated_at": "2026-09-30T00:00:00Z", "content": "&lt;p&gt;Pay $180K – $220K OTE&lt;/p&gt;"}]})
    check("greenhouse: posted EMPTY, updated kept", gh[0]["posted"] == "" and gh[0]["updated"] == "2026-09-30")
    check("greenhouse: comp found in escaped-HTML JD", comp_gate.parse_comp(comp_text(gh[0])).get("high") == 220_000)
    lv = project("lever", [{"id": "a", "text": "AM", "hostedUrl": "u", "createdAt": 1790000000000, "categories": {}}])
    for loc, want in [("San Francisco, CA | New York City, NY", True), ("Remote - US", True), ("London, UK", False),
                      ("", True), ("Berlin", False), ("Remote - Germany", False), ("Remote, EU", False),
                      ("Remote", True), ("Join us in Austin", False),
                      # YED-650: real secondary-location strings (Higgsfield, Verkada boards, 2026-12-20)
                      ("Remote, Austria", False), ("Portugal, remote", False), ("Denmark Remote", False),
                      ("New Zealand Remote", False), ("US - Remote", True), ("Remote - Canada | Remote - US", True),
                      ("Fully Remote", True), ("U.S. (Remote)", True),
                      # review of YED-650 (live strings): must keep / must drop
                      ("Remote-Friendly (Travel Required) | San Francisco, CA", True), ("Texas Remote", True),
                      ("Remote (Austin, TX)", True), ("100% Remote", True), ("London | Remote", False),
                      ("Pune or Bangalore, India | Remote", False), ("Amsterdam | Remote", False)]:
        check(f"location filter: {loc!r} → {'keep' if want else 'drop'}", keep_location(loc) == want)
    gh2 = project("greenhouse", {"jobs": [{"id": 8, "title": "CSM", "absolute_url": "u", "location": {"name": "NYC"},
                  "content": "&lt;p&gt;Annual Salary: $121,840 &amp;mdash; $165,000 USD&lt;/p&gt;"}]})
    c2 = comp_gate.parse_comp(comp_text(gh2[0]))
    check("greenhouse: double-escaped &mdash; range parses as a range, labelled base", c2.get("low") == 121_840 and
          c2.get("high") == 165_000 and c2.get("label") == "base")
    fp = project("greenhouse", {"jobs": [{"id": 9, "title": "CSM", "absolute_url": "u", "location": {"name": "NYC"},
                 "content": "Manage accounts ranging from ~$100K to $10M+ in annual spend. Our Series C raised $250M."}]})
    check("comp: customer spend / funding amounts are not pay", comp_text(fp[0]) == "")
    lv2 = project("lever", [{"id": "b", "text": "AM", "hostedUrl": "u", "categories": {},
                             "salaryRange": {"currency": "GBP", "interval": "per-year-salary", "min": 90000, "max": 120000}}])
    check("lever: non-USD salaryRange is not passed off as $", lv2[0]["comp_src"] == "")
    check("lever: createdAt epoch-ms → ISO date", re.fullmatch(r"\d{4}-\d{2}-\d{2}", lv[0]["posted"]) is not None)
    wk = project("workable", {"jobs": [{"shortcode": "ABC123", "title": "AM", "shortlink": "u", "published_on": "2026-09-29"}]})
    check("workable: shortcode is the id", wk[0]["id"] == "ABC123")
    ab = project("ashby", {"jobs": [{"id": "x", "title": "AE", "isListed": False}, {"id": "y", "title": "AE", "jobUrl": "u",
                                     "publishedAt": "2026-09-28T10:00:00Z", "compensation": {"compensationTierSummary": "$210K – $250K • Offers Commission"}}]})
    check("ashby: unlisted jobs skipped, structured comp used", len(ab) == 1 and comp_text(ab[0]).startswith("$210K"))
    # YED-650 golden case: Perplexity's Ashby board (2026-12-20) lists NYC roles as SECONDARY locations.
    ab2 = project("ashby", {"jobs": [{"id": "p1", "title": "Enterprise Account Manager", "location": "San Francisco",
                                      "secondaryLocations": [{"location": "Austin"}, {"location": "New York City"}]},
                                     {"id": "p2", "title": "Founding Account Executive, EMEA", "location": "London",
                                      "secondaryLocations": []}]})
    check("ashby: secondary locations joined", ab2[0]["location"] == "San Francisco | Austin | New York City")
    check("ashby: SF-first role with NYC secondary passes the location filter", keep_location(ab2[0]["location"]))
    check("ashby: London-only role still drops", not keep_location(ab2[1]["location"]))
    gh3 = project("greenhouse", {"jobs": [{"id": 10, "title": "AE", "absolute_url": "u", "location": {"name": "San Francisco, CA"},
                  "offices": [{"name": "San Francisco, CA"}, {"name": "New York City, NY"}]}]})
    check("greenhouse: office list joined, duplicates dropped", gh3[0]["location"] == "San Francisco, CA | New York City, NY")
    lv3 = project("lever", [{"id": "c", "text": "AE", "hostedUrl": "u",
                             "categories": {"location": "San Francisco", "allLocations": ["San Francisco", "New York"]}}])
    check("locations: duplicate parts inside a joined primary are dropped",
          _locations("Remote-Friendly | San Francisco, CA", ["San Francisco, CA"]) == "Remote-Friendly | San Francisco, CA")
    check("locations: a non-list extra is one location, not characters", _locations("SF", "New York") == "SF | New York")
    wk2 = project("workable", {"jobs": [{"shortcode": "W2", "title": "AE", "city": "Paris", "country": "France",
                                         "locations": [{"city": "New York", "country": "United States"}]}]})
    check("workable: locations[] joined", wk2[0]["location"] == "Paris France | New York United States")
    check("lever: allLocations joined", lv3[0]["location"] == "San Francisco | New York" and keep_location(lv3[0]["location"]))
    print(f"selftest: {ok}/{n} ats_pull cases pass")
    return 0 if ok == n else 1


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--registry", default=REGISTRY); ap.add_argument("--only")
    ap.add_argument("--out"); ap.add_argument("--jd-dir"); ap.add_argument("--floor", type=int)
    ap.add_argument("--me-model", help="path to me-model.md for the OTE floor (gitignored; absent in worktrees)")
    ap.add_argument("--quiet", action="store_true",
                    help="counts-only stderr: never company names or titles (public-repo log hygiene)")
    ap.add_argument("--summary", help="write per-board stats JSON here (company names — not for logs/artifacts)")
    ap.add_argument("--any-location", action="store_true"); ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    try:
        entries = parse_registry(open(a.registry, encoding="utf-8").read())
    except OSError as e:
        print(f"ats_pull: registry unreadable: {e}", file=sys.stderr); return 3
    if not entries:
        print(f"ats_pull: no registry rows parsed from {a.registry} — heading or table shape drifted", file=sys.stderr)
        return 3
    if a.only:
        want = {s.strip().lower() for s in a.only.split(",")}
        missing = want - {e["company"].lower() for e in entries}
        if missing:
            print(f"ats_pull: --only names not in the registry: {', '.join(sorted(missing))}", file=sys.stderr)
        entries = [e for e in entries if e["company"].lower() in want]
        if not entries:
            return 2
    floor = a.floor
    if floor is None:
        try:
            floor = comp_gate.read_floor(a.me_model) if a.me_model else comp_gate.read_floor()
        except (OSError, ValueError) as e:
            print(f"ats_pull: no OTE floor ({e}); comp columns left blank", file=sys.stderr)
    if a.jd_dir:
        os.makedirs(a.jd_dir, exist_ok=True)
    rows, empty, errored, scanned, unmatched, stats = run(entries, floor, a.jd_dir, a.any_location)
    lines = ["\t".join(COLS)] + ["\t".join(_tsv(r[c]) for c in COLS) for r in rows]
    if a.out:
        try:
            open(a.out, "w", encoding="utf-8").write("\n".join(lines) + "\n")
        except OSError as e:
            print(f"ats_pull: cannot write --out {a.out}: {e}", file=sys.stderr); return 3
    else:
        print("\n".join(lines))
    if a.summary:
        try:
            with open(a.summary, "w", encoding="utf-8") as fh:
                json.dump({"boards": len(entries), "errored": len(errored), "companies": stats}, fh, indent=1)
        except OSError as e:
            print(f"ats_pull: cannot write --summary {a.summary}: {e}", file=sys.stderr); return 3
    print(f"ats_pull: {len(entries)} boards · {scanned} roles scanned · {len(rows)} passed the title filter",
          file=sys.stderr)
    excluded = [e["company"] for e in entries if e["excluded"]]
    if a.quiet:   # counts only — company names and titles never reach the (public) Action log
        print(f"ats_pull: counts-only — {len(empty)} zero-row · {len(errored)} errored · "
              f"{len(excluded)} excluded · {len(unmatched)} unmatched · "
              f"comp gate: {'ON' if floor else 'OFF — no floor, comp_verdict blank'}", file=sys.stderr)
        return 0
    print(f"ats_pull: {len(empty)} companies returned 0 rows: {', '.join(empty) or '—'} · "
          f"{len(errored)} errored: {'; '.join(errored) or '—'} · {len(excluded)} excluded (struck through): "
          f"{', '.join(excluded) or '—'} · comp gate: {'ON' if floor else 'OFF — no floor, comp_verdict blank'}",
          file=sys.stderr)
    # ADR-12 V2 trigger: still over 50 once the first backlog is ruled on = too long to skim; the labelled-eval set is due.
    print(f"ats_pull: {len(unmatched)} unmatched titles (in-location, commercial, neither keep nor drop; skim for misses)"
          + (" · ADR-12 trigger: over 50, too long to skim" if len(unmatched) > 50 else "") + ":", file=sys.stderr)
    for t in unmatched:
        print(f"  {t}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
