#!/usr/bin/env python3
"""results_view — what came of each event: post, variant, creative, notes, replies, result, next decision (YED-631, 642).

Notion Content Drafts is the record. This script READS it (REST, GET/query only) plus Alex's weekend LinkedIn export,
and prepares writes; it never writes to Notion, the graph or HubSpot itself.

  sync [--since YYYY-MM-DD]            read posts, notes and briefs from Notion; give each page one stable id
  view [--from D] [--to D]             the weekly view; also saved as view-<today>.md beside the snapshot
  people EVENT                         the follow-up list: everyone with a note for that event and where it stands
  record NAME --as WHAT [--on D] [--event E] [--note TEXT]
                                       Alex said "sent X the note" / "X replied": finds the page and prints the one
                                       Notion update the session then makes. WHAT: sent, replied, meeting,
                                       opportunity, no_reply, not_sent
  set ID [url=…] [variant=A] [next=…]  three facts no source holds: which exported post this page is (only when the
                                       view says it cannot tell), the variant used, the next decision
  grades --confirmed ID=hit|partial|miss …
                                       after Alex confirms: a notion_payload.py file and a tag_outcome_write.py file
  --selftest                           offline

Stable id = the writer payload key (`draft:<event-slug>:<kind>[:<person>]`), the same key fact_check_log.py uses. It is
looked up in the run manifests, else built the same way, then kept in ids.json: once given, it never changes. A variant
is the id plus `:A`.

Post numbers come only from the export files (.claude/.state/linkedin-exports/<date>/*.xlsx, newest folder first); a
number no file holds stays blank. Posts are matched on the LinkedIn id, or on the address text when exactly one exported
post has it. Anything else is listed as unmatched, never guessed.
Yardsticks (docs/archive/post-performance, September 2026): pre-event = impressions against the median 386, post-event =
engagements against the median 6. hit >= 1.25x, partial 0.75-1.25x, miss below. These are SUGGESTED results; only Alex
confirms one. The graph copy holds numbers about posts only: no note, name or reply ever goes in it.

State: .claude/.state/results/ in the MAIN checkout (gitignored; it holds people's names). Exit: 0 ok, 2 refused.
"""
from __future__ import annotations
import argparse
import datetime
import glob
import json
import os
import re
import statistics
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import notion_export as nx  # noqa: E402  (REST transport, paging, contact-safe property access)
from event_slug import event_slug  # noqa: E402

POSTS = {"linkedin_post_pre": ("pre", "impressions", 386), "linkedin_post_post": ("post", "engagements", 6)}
NOTES = ("linkedin_dm_speaker", "linkedin_dm_host")
BRIEFS = ("research_brief", "post_event_brief")
SETTLE_DAYS = {"pre": 7, "post": 21}     # younger than this, a result is shown as early
# what Alex says -> (Outcome, Content Status to set or None)
RESULTS = {"sent": ("pending", "published"), "replied": ("partial", "published"), "meeting": ("hit", "published"),
           "opportunity": ("hit", "published"), "no_reply": ("miss", "published"), "not_sent": ("na", None)}
FACTS = ("url", "variant", "next")
NOTE_TITLE = re.compile(r"^(Connection Note|Follow-up)\s+[—-]+\s+(.+?)\s+re:", re.I)
XL = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


class Refused(Exception):
    """Bad input or an ambiguous match: say why, change nothing."""


# ---- files ----------------------------------------------------------------------------------
def state_root() -> str:
    if os.environ.get("RESULTS_STATE_ROOT"):
        return os.environ["RESULTS_STATE_ROOT"]
    git = subprocess.run(["git", "-C", HERE, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                         capture_output=True, text=True, check=True).stdout.strip()
    return os.path.join(os.path.dirname(git), ".claude", ".state")


def path(name: str) -> str:
    return os.path.join(state_root(), "results", name)


def load(name: str, default):
    try:
        with open(path(name), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def save(name: str, data) -> str:
    p = path(name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    text = data if isinstance(data, str) else json.dumps(data, indent=1, ensure_ascii=False, sort_keys=True)
    with open(p + ".tmp", "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(p + ".tmp", p)
    return p


def bare(page_id: str) -> str:
    return page_id.replace("-", "")


# ---- Notion ---------------------------------------------------------------------------------
def prop_text(page: dict, name: str) -> str:
    v = nx.public_props(page).get(name) or {}
    return nx.plain(v.get("rich_text")) if v.get("type") == "rich_text" else (v.get("url") or "")


def relations(page: dict, name: str) -> list[str]:
    return [r["id"] for r in (nx.public_props(page).get(name) or {}).get("relation") or []]


def draft(page: dict, event: dict) -> dict:
    title = nx.prop_title(page)
    who = NOTE_TITLE.match(title)
    return {"page_id": page["id"], "title": title, "type": nx.prop_select(page, "Content Type"),
            "status": nx.prop_select(page, "Content Status"), "phase": nx.prop_select(page, "Event Phase"),
            "goal": nx.prop_select(page, "Goal"), "target": prop_text(page, "Target"),
            "outcome": nx.prop_select(page, "Outcome"), "outcome_value": prop_text(page, "Outcome Value"),
            "url": prop_text(page, "Published URL"), "created": page["created_time"],
            "person": who.group(2) if who else None, "follow_up": bool(who and who.group(1).lower() == "follow-up"),
            "event": event["name"], "event_id": event["id"], "event_date": event["date"]}


def fetch(nc, since: str) -> list[dict]:
    kinds = [{"property": "Content Type", "select": {"equals": t}} for t in (*POSTS, *NOTES, *BRIEFS)]
    body = {"filter": {"and": [{"timestamp": "created_time", "created_time": {"on_or_after": since}}, {"or": kinds}]}}
    events: dict[str, dict] = {"": {"name": "(no event)", "id": None, "date": None}}
    out = []
    for page in nx.paged(nc, "POST", f"/databases/{nx.CONTENT_DRAFTS_DB}/query", body):
        ref = (relations(page, "Event") or [""])[0]
        if ref not in events:
            e = nc.call("GET", f"/pages/{ref}")
            events[ref] = {"name": nx.prop_title(e), "id": ref, "date": nx.prop_date(e, "Event Date")}
        out.append(draft(page, events[ref]))
    return sorted(out, key=lambda d: (d["created"], d["page_id"]))


# ---- stable ids -----------------------------------------------------------------------------
def manifest_keys() -> dict[str, str]:
    """page id -> the shortest `draft:` key a writer run stored for it (longer ones name a later edit)."""
    out: dict[str, str] = {}

    def walk(node):
        for k, v in node.items() if isinstance(node, dict) else ():
            if k.startswith("draft:") and isinstance(v, dict) and v.get("page_id"):
                p = bare(v["page_id"])
                if p not in out or (len(k), k) < (len(out[p]), out[p]):
                    out[p] = k
            walk(v)
    for f in sorted(glob.glob(os.path.join(state_root(), "notion-manifests", "*.json"))):
        try:
            with open(f, encoding="utf-8") as fh:
                walk(json.load(fh))
        except ValueError:
            print(f"skipped an unreadable manifest: {os.path.basename(f)}", file=sys.stderr)
    return out


def assign_ids(drafts: list[dict], ids: dict[str, str], keys: dict[str, str]) -> dict[str, str]:
    """ids is page id -> stable id. Existing entries are never touched; a clash gets :2, :3 in creation order."""
    ids, used = dict(ids), set(ids.values())
    for d in drafts:
        p = bare(d["page_id"])
        if p in ids:
            continue
        kind = ("follow_up" if d["follow_up"] else "connection_note") if d["type"] in NOTES else d["type"]
        person = f":{event_slug(d['person'])}" if d["person"] else ""
        base = keys.get(p) or f"draft:{event_slug(d['event'])}:{kind}{person}"
        new, n = base, 1
        while new in used:
            n += 1
            new = f"{base}:{n}"
        ids[p] = new
        used.add(new)
    return ids


# ---- the LinkedIn export --------------------------------------------------------------------
def sheets(f: str) -> dict[str, list[list[str]]]:
    """Every sheet as rows of strings, column positions kept."""
    with zipfile.ZipFile(f) as z:
        names = z.namelist()
        shared = []
        if "xl/sharedStrings.xml" in names:
            shared = ["".join(t.text or "" for t in si.iter(XL + "t")) for si in ET.fromstring(z.read("xl/sharedStrings.xml"))]
        titles = [s.get("name") for s in ET.fromstring(z.read("xl/workbook.xml")).find(XL + "sheets")]
        files = sorted((n for n in names if re.match(r"xl/worksheets/sheet\d+\.xml$", n)),
                       key=lambda n: int(re.search(r"\d+", n)[0]))
        return {t: [cells(r, shared) for r in ET.fromstring(z.read(p)).iter(XL + "row")] for t, p in zip(titles, files)}


def cells(row, shared: list[str]) -> list[str]:
    out: dict[int, str] = {}
    for c in row:
        col = 0
        for ch in re.match(r"[A-Z]+", c.get("r"))[0]:
            col = col * 26 + ord(ch) - 64
        v = c.find(XL + "v")
        text = "".join(t.text or "" for t in c.iter(XL + "t")) if c.get("t") == "inlineStr" else (v.text if v is not None else "")
        out[col - 1] = shared[int(text)] if c.get("t") == "s" and text else (text or "")
    return [out.get(i, "") for i in range(max(out, default=-1) + 1)]


def num(s: str | None) -> int | None:
    s = (s or "").replace(",", "").strip()
    return int(float(s)) if re.fullmatch(r"\d+(\.0+)?", s) else None


def iso(us: str) -> str:
    return datetime.datetime.strptime(us.strip(), "%m/%d/%Y").date().isoformat()


def read_posts(book: dict[str, list[list[str]]], read_on: str) -> dict[str, dict]:
    """Post rows from any sheet with a 'Post URL' header: the full table, and the two side-by-side top lists."""
    out: dict[str, dict] = {}
    for rows in book.values():
        head = next((i for i, r in enumerate(rows) if "Post URL" in r), None)
        if head is None:
            continue
        starts = [i for i, h in enumerate(rows[head]) if h == "Post URL"] + [len(rows[head])]
        for a, b in zip(starts, starts[1:]):
            for r in rows[head + 1:]:
                row = dict(zip(rows[head][a:b], r[a:b]))
                if not row.get("Post URL"):
                    continue
                parts = [num(row.get(k)) for k in ("Reactions", "Comments", "Reposts", "Saves")]
                eng = num(row.get("Engagements"))
                if eng is None and None not in parts[:3]:
                    eng = sum(parts[:3])
                new = {"url": row["Post URL"], "date": iso(row["Post Publish Date"]), "creative": row.get("Post type"),
                       "impressions": num(row.get("Impressions")), "engagements": eng, "parts": parts, "read_on": read_on}
                old = out.setdefault(new["url"], new)
                old.update({k: v for k, v in new.items() if old.get(k) in (None, [None] * 4) and v is not None})
    return out


def exported() -> dict[str, dict]:
    """Newest export wins per post. In one folder the per-post file is read before the aggregate file."""
    out: dict[str, dict] = {}
    for folder in sorted(glob.glob(os.path.join(state_root(), "linkedin-exports", "20*")), reverse=True):
        merged: dict[str, dict] = {}
        for f in sorted(glob.glob(os.path.join(folder, "*.xlsx")), key=lambda f: "aggregate" in os.path.basename(f).lower()):
            for url, p in read_posts(sheets(f), os.path.basename(folder)).items():
                have = merged.setdefault(url, p)
                have.update({k: v for k, v in p.items() if have.get(k) in (None, [None] * 4) and v is not None})
        for url, p in merged.items():
            out.setdefault(url, p)
    return out


def post_id(url: str) -> str | None:
    m = re.search(r"\d{19}", url or "")
    return m[0] if m else None


def address_text(url: str) -> str | None:
    m = re.search(r"/posts/[^_/]+_(.+?)-(?:ugcPost|share|activity)-\d{19}", url or "")
    return m[1] if m else None


def match(url: str, posts: dict[str, dict]) -> dict | None:
    for key in (post_id, address_text):
        want = key(url)
        hits = [p for p in posts.values() if want and key(p["url"]) == want]
        if len(hits) == 1:
            return hits[0]
    return None


# ---- the view -------------------------------------------------------------------------------
def suggest(d: dict, p: dict, today: str) -> dict:
    phase, metric, median = POSTS[d["type"]]
    value = p[metric]
    age = (datetime.date.fromisoformat(p["read_on"]) - datetime.date.fromisoformat(p["date"])).days
    ratio = None if value is None else value / median
    grade = None if ratio is None else "hit" if ratio >= 1.25 else "partial" if ratio >= 0.75 else "miss"
    return {"metric": metric, "value": value, "median": median, "ratio": ratio, "grade": grade,
            "early": age < SETTLE_DAYS[phase], "age": age}


def note_state(d: dict) -> str:
    """Where a note stands, from the page alone. No record = unknown, never 'not sent'."""
    if d["outcome"] == "na":
        return "not sent"
    if d["outcome"] in ("partial", "hit"):
        return "replied"
    if d["outcome"] == "miss":
        return "no reply"
    return "sent" if d["status"] == "published" else "unknown"


def note_counts(notes: list[dict]) -> str:
    if not notes:
        return "none drafted"
    s = [note_state(d) for d in notes]
    sent = sum(x in ("sent", "replied", "no reply") for x in s)
    parts = [f"{len(s)} drafted", f"{sent} sent", f"{s.count('replied')} replied"]
    return ", ".join(parts + [f"{s.count(k)} {k}" for k in ("not sent", "unknown") if k in s])


def joined(drafts: list[dict], ids: dict, facts: dict, posts: dict) -> list[tuple[dict, str, dict | None]]:
    out = []
    for d in drafts:
        if d["type"] in POSTS and d["status"] != "archived":
            i = ids[bare(d["page_id"])]
            out.append((d, i, match(facts.get(i, {}).get("url") or d["url"], posts)))
    return out


def clip(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").replace("|", "/").strip()


def view(drafts, ids, facts, posts, start: str, end: str, today: str) -> str:
    rows = [(d, i, p) for d, i, p in joined(drafts, ids, facts, posts) if p and start <= p["date"] <= end]
    rows.sort(key=lambda r: (r[2]["date"], r[1]))
    lines = [f"# Results, {start} to {end}", "",
             "| Event | Post | Variant | Creative | Impressions | React/comm/repost/save | Against typical | Result | Next decision |",
             "|---|---|---|---|---|---|---|---|---|"]
    for d, i, p in rows:
        s, f = suggest(d, p, today), facts.get(i, {})
        ratio = "no number" if s["ratio"] is None else f"{s['ratio']:.2f}x ({s['value']} against {s['median']} {s['metric']})"
        result = d["outcome"] if d["outcome"] in ("hit", "partial", "miss") else \
            "no number" if not s["grade"] else f"{s['grade']} suggested" + (f", early ({s['age']} days)" if s["early"] else "")
        parts = "/".join("?" if x is None else str(x) for x in p["parts"])
        imp = "" if p["impressions"] is None else p["impressions"]
        lines.append(f"| {clip(d['event'])} | {p['date']} {POSTS[d['type']][0]} | {f.get('variant') or 'not recorded'} | "
                     f"{p['creative'] or '?'} | {imp} | {parts} | {ratio} | {result} | {clip(f.get('next')) or 'open'} |")
    shown = {d["event_id"] for d, _, _ in rows} | {d["event_id"] for d in drafts if d["type"] in NOTES
                                                  and start <= (d["event_date"] or "") <= end}
    lines += ["", "| Event | Notes |", "|---|---|"]
    for e in sorted(shown, key=lambda e: next((d["event_date"] or "" for d in drafts if d["event_id"] == e), "")):
        mine = [d for d in drafts if d["event_id"] == e]
        lines.append(f"| {clip(mine[0]['event'])} | {note_counts([d for d in mine if d['type'] in NOTES])} |")
    creative: dict[str, list[int]] = {}
    for _, _, p in rows:
        if p["impressions"] is not None:
            creative.setdefault(p["creative"] or "?", []).append(p["impressions"])
    lines += ["", "Impressions by creative: " + "; ".join(
        f"{k} median {statistics.median(v):g} (n={len(v)})" for k, v in sorted(creative.items())) + "."]
    graded = sum(d["outcome"] in ("hit", "partial", "miss") for d, _, _ in rows)
    lines.append(f"Confirmed results: {graded} of {len(rows)}. Baseline without this view: 0.")
    used = {p["url"] for _, _, p in joined(drafts, ids, facts, posts) if p}
    lost = [p for p in posts.values() if start <= p["date"] <= end and p["url"] not in used]
    blind = [i for d, i, p in joined(drafts, ids, facts, posts) if not p and d["status"] == "published"
             and start <= (d["event_date"] or d["created"][:10]) <= end]
    if lost:
        lines += ["", "Exported posts with no Notion page matched (fix: set ID url=…):"] + [f"- {p['date']} {p['url']}" for p in lost]
    if blind:
        lines += ["", "Published in Notion, not found in the export:"] + [f"- {i}" for i in blind]
    return "\n".join(lines) + "\n"


# ---- people ---------------------------------------------------------------------------------
def notes_for(drafts: list[dict], event: str | None) -> list[dict]:
    want = event_slug(event)
    return [d for d in drafts if d["type"] in NOTES and d["person"] and d["status"] != "archived"
            and want in event_slug(d["event"])]


def people(drafts: list[dict], event: str) -> str:
    notes = notes_for(drafts, event)
    names = {d["event"] for d in notes}
    if len(names) != 1:
        raise Refused(f"'{event}' matches {len(names)} events with notes" + (": " + "; ".join(sorted(names)) if names else ""))
    lines = [f"{names.pop()}: {note_counts(notes)}"]
    for n, d in enumerate(notes, 1):
        kind = "follow-up" if d["follow_up"] else "note"
        lines.append(f"{n}. {d['person']} ({kind}): {note_state(d)}" + (f" | {clip(d['outcome_value'])}" if d["outcome_value"] else "")
                     + f" | https://app.notion.com/p/{bare(d['page_id'])}")
    return "\n".join(lines)


def record(drafts: list[dict], name: str, what: str, on: str, event: str | None, note: str) -> dict:
    """The one Notion update for what Alex said. Exact words of a reply are not needed; contact detail is refused."""
    if what not in RESULTS:
        raise Refused(f"--as must be one of {', '.join(RESULTS)}")
    words = set(event_slug(name).split("-")) - {""}
    hits = [d for d in notes_for(drafts, event) if words and words <= set(event_slug(d["person"]).split("-"))]
    if what != "sent" and len(hits) > 1:       # a reply belongs to the note that was sent
        hits = [d for d in hits if d["status"] == "published"] or hits
    if len(hits) != 1:
        raise Refused(f"'{name}' matches {len(hits)} notes" + "".join(
            f"\n  {d['person']} at {d['event']} ({'follow-up' if d['follow_up'] else 'note'})" for d in hits))
    d, contacts = hits[0], [0]
    outcome, status = RESULTS[what]
    new = f"{what.replace('_', ' ').capitalize()} {on}" + (f": {note.strip()}" if note.strip() else "")
    nx.clean_text(new, contacts)
    if contacts[0]:
        raise Refused("the note holds an email or phone number; leave it out")
    if new in d["outcome_value"]:
        raise Refused(f"already recorded: {new}")
    if what == "sent" and note_state(d) in ("replied", "no reply"):
        raise Refused(f"{d['person']} is already past sent: {d['outcome_value']}")
    props = {"Outcome": outcome, "Outcome Value": " · ".join(x for x in (d["outcome_value"], new) if x),
             "date:Outcome Date:start": on, "date:Outcome Date:is_datetime": 0}
    if status:
        props["Content Status"] = status
    return {"page_id": d["page_id"], "person": d["person"], "event": d["event"], "properties": props}


# ---- confirmed results ----------------------------------------------------------------------
def grades(drafts, ids, facts, posts, confirmed: dict[str, str], today: str) -> tuple[dict, dict, list[dict]]:
    """(Notion payload, graph outcomes file, pages to register). Every number comes from the export."""
    rows = {i: (d, p) for d, i, p in joined(drafts, ids, facts, posts)}
    ops, outcomes, docs = [], [], []
    for i, grade in confirmed.items():
        if grade not in ("hit", "partial", "miss"):
            raise Refused(f"{i}: the result must be hit, partial or miss")
        d, p = rows.get(i) or (None, None)
        if not p:
            raise Refused(f"{i}: " + ("no exported post is matched to it" if d else "no such post id"))
        s = suggest(d, p, today)
        if s["value"] is None:
            raise Refused(f"{i}: the export has no {s['metric']} for it")
        if d["goal"] not in ("reach", "engagement", "hybrid"):
            raise Refused(f"{i}: its Goal in Notion is {d['goal'] or 'empty'}; a post needs reach, engagement or hybrid")
        parts = "/".join("?" if x is None else str(x) for x in p["parts"])
        number = (f"[LinkedIn] {p['impressions'] if p['impressions'] is not None else '?'} impressions, {parts} "
                  f"reactions/comments/reposts/saves, {s['ratio']:.2f}x the median {s['median']} {s['metric']}; "
                  f"{p['creative'] or 'creative ?'}; day {s['age']}")
        f = facts.get(i, {})
        props = {"Outcome": grade, "Outcome Value": number + (f" · Variant {f['variant']}" if f.get("variant") else "")
                 + (f" · Next: {f['next']}" if f.get("next") else ""),
                 "date:Outcome Date:start": p["read_on"], "date:Outcome Date:is_datetime": 0}
        if d["status"] != "published":
            props["Content Status"] = "published"
        if not d["url"]:
            props["Published URL"] = p["url"]
        ops.append({"key": f"{i}:result", "op": "update", "page_id": d["page_id"], "properties": props})
        outcomes.append({"notion_page_id": d["page_id"], "goal": d["goal"], "outcome": grade, "outcome_date": p["read_on"],
                         "source": "linkedin_native", "target": f"1.25x the median {s['median']} {s['metric']}",
                         "outcome_value": number, "source_type": "linkedin_post"})
        docs.append({"notion_page_id": d["page_id"], "title": d["title"], "doc_date": p["date"], "event_id": d["event_id"]})
    payload = {"run": f"results-{today}", "manifest": os.path.join(state_root(), "notion-manifests", f"results-{today}.json"),
               "allowed_page_ids": [o["page_id"] for o in ops], "operations": ops}
    return payload, {"outcomes": outcomes}, docs


def set_facts(ids: dict, facts: dict, i: str, pairs: list[str]) -> dict:
    if i not in ids.values():
        raise Refused(f"no such id: {i}")
    new = dict(facts.get(i, {}))
    for pair in pairs:
        k, eq, v = pair.partition("=")
        if k not in FACTS or not eq:
            raise Refused(f"expected one of {', '.join(k + '=' for k in FACTS)}, got '{pair}'")
        if k == "url" and not post_id(v):
            raise Refused("url needs the full address of the post from the export")
        new[k] = v.strip()
    return {**facts, i: new}


def main(argv: list[str]) -> int:
    if argv[:1] == ["--selftest"]:
        return 0 if selftest() else 1
    today = datetime.date.today().isoformat()
    ap = argparse.ArgumentParser(description="What came of each event.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("sync").add_argument("--since", default="2026-11-25")
    v = sub.add_parser("view")
    v.add_argument("--from", dest="start", default=(datetime.date.today() - datetime.timedelta(days=35)).isoformat())
    v.add_argument("--to", dest="end", default=today)
    sub.add_parser("people").add_argument("event")
    r = sub.add_parser("record")
    r.add_argument("name")
    r.add_argument("--as", dest="what", required=True)
    r.add_argument("--on", default=today)
    r.add_argument("--event")
    r.add_argument("--note", default="")
    s = sub.add_parser("set")
    s.add_argument("id")
    s.add_argument("pairs", nargs="+")
    sub.add_parser("grades").add_argument("--confirmed", nargs="+", required=True)
    a = ap.parse_args(argv)
    try:
        return run(a, today)
    except (Refused, nx.NotionError) as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 2


def run(a, today: str) -> int:
    ids, facts = load("ids.json", {}), load("facts.json", {})
    if a.cmd == "sync":
        from notion_readback import load_token
        token = load_token()
        if not token:
            raise Refused("no Notion token found")
        drafts = fetch(nx.Notion(token), a.since)
        ids = assign_ids(drafts, ids, manifest_keys())
        save("ids.json", ids)
        save("drafts.json", {"read_on": today, "since": a.since, "drafts": drafts})
        print(f"{len(drafts)} pages since {a.since}: " + ", ".join(
            f"{sum(d['type'] in k for d in drafts)} {n}" for n, k in (("posts", POSTS), ("notes", NOTES), ("briefs", BRIEFS))))
        return 0
    snap = load("drafts.json", None)
    if not snap:
        raise Refused("run sync first")
    drafts = snap["drafts"]
    if snap["read_on"] != today:
        print(f"Notion was last read on {snap['read_on']}; run sync for today's state", file=sys.stderr)
    if a.cmd == "view":
        text = view(drafts, ids, facts, exported(), a.start, a.end, today)
        print(text + f"\nsaved: {save(f'view-{today}.md', text)}")
    elif a.cmd == "people":
        print(people(drafts, a.event))
    elif a.cmd == "record":
        print(json.dumps(record(drafts, a.name, a.what, datetime.date.fromisoformat(a.on).isoformat(), a.event, a.note),
                         indent=1, ensure_ascii=False))
    elif a.cmd == "set":
        save("facts.json", set_facts(ids, facts, a.id, a.pairs))
        print(f"saved for {a.id}")
    else:
        confirmed = dict(c.rpartition("=")[::2] for c in a.confirmed)
        payload, outcomes, docs = grades(drafts, ids, facts, exported(), confirmed, today)
        print("Notion:", save(f"payload-{today}.json", payload))
        print("Graph: ", save(f"outcomes-{today}.json", outcomes))
        for d in docs:
            print(f"Register if new: substrate.py register-content-doc --source-type linkedin_post --notion-page-id "
                  f"{bare(d['notion_page_id'])} --title {json.dumps(d['title'], ensure_ascii=False)} --doc-date {d['doc_date']} "
                  f"--produced-by tag-outcome" + (f" --event-id {d['event_id']}" if d["event_id"] else ""))
    return 0


# ---- selftest: offline, a fake Notion and a real .xlsx built here ------------------------------
def _xlsx(f: str, name: str, rows: list[list[str]]) -> None:
    ns = XL.strip("{}")
    body = "".join(f'<row r="{n}">' + "".join(f'<c r="{chr(65 + i)}{n}" t="inlineStr"><is><t>{c}</t></is></c>'
                                              for i, c in enumerate(r) if c) + "</row>" for n, r in enumerate(rows, 1))
    with zipfile.ZipFile(f, "w") as z:
        z.writestr("xl/workbook.xml", f'<workbook xmlns="{ns}"><sheets><sheet name="{name}"/></sheets></workbook>')
        z.writestr("xl/worksheets/sheet1.xml", f'<worksheet xmlns="{ns}"><sheetData>{body}</sheetData></worksheet>')


class _FakeNotion:
    def __init__(self, pages, events):
        self.pages, self.events = pages, events

    def call(self, method, path_, body=None):
        return {"results": self.pages, "has_more": False} if method == "POST" else self.events[path_.split("/")[-1]]


def _uuid(n: int) -> str:
    return f"00000000-0000-0000-0000-{n:012x}"


def _page(n: int, title: str, kind: str, **p) -> dict:
    props = {"Title": {"type": "title", "title": [{"plain_text": title}]},
             "Event": {"type": "relation", "relation": [{"id": "ev"}]}, "Email": {"type": "email", "email": "x"}}
    for k, v in {"Content Type": kind, "Content Status": "needs_review", **p}.items():
        props[k] = {"type": "url", "url": v} if k == "Published URL" else \
            {"type": "rich_text", "rich_text": [{"plain_text": v}]} if k in ("Target", "Outcome Value") else \
            {"type": "select", "select": {"name": v}}
    return {"id": _uuid(n), "created_time": f"2026-12-0{n}T10:00:00Z", "properties": props}


def _refuses(fn) -> bool:
    try:
        fn()
    except Refused:
        return True
    return False


def selftest() -> bool:
    checks = []

    def ok(name, cond):
        checks.append(bool(cond))
        print(("  ✓ " if cond else "  ✗ ") + name)
    U = "https://www.linkedin.com/posts/a_"
    ids19 = [str(7533609934714892288 + n) for n in range(6)]
    event = {"properties": {"Event Name": {"type": "title", "title": [{"plain_text": "Agent Night"}]},
                            "Event Date": {"type": "date", "date": {"start": "2026-12-01"}}}}
    pages = [_page(1, "Agent Night pre", "linkedin_post_pre", **{"Content Status": "published", "Goal": "reach",
                                                                "Published URL": f"{U}agents-activity-{ids19[0]}-x"}),
             _page(2, "Agent Night post", "linkedin_post_post", Goal="engagement"),
             _page(3, "Connection Note — Ana Ruiz re: Agent Night", "linkedin_dm_speaker"),
             _page(4, "Connection Note — Ana Park re: Agent Night", "linkedin_dm_host"),
             _page(5, "Follow-up — Ana Ruiz re: Agent Night", "linkedin_dm_speaker"),
             _page(6, "Agent Night pre v2", "linkedin_post_pre")]
    old = os.environ.get("RESULTS_STATE_ROOT")
    with tempfile.TemporaryDirectory() as d:
        os.environ["RESULTS_STATE_ROOT"] = d
        try:
            drafts = fetch(_FakeNotion(pages, {"ev": event}), "2026-11-25")
            ok("a contact property never reaches the snapshot", "Email" not in json.dumps(drafts))
            os.makedirs(os.path.join(d, "notion-manifests"))
            with open(os.path.join(d, "notion-manifests", "m.json"), "w") as f:
                json.dump({"ops": {"draft:agent-night:linkedin_post_post:1:edit": {"page_id": f"{2:032x}"},
                                   "draft:agent-night:linkedin_post_post:1": {"page_id": f"{2:032x}"}}}, f)
            ids = assign_ids(drafts, {}, manifest_keys())
            pre, post = ids[f"{1:032x}"], ids[f"{2:032x}"]
            ok("the writer's own key is the id; its shortest form wins", post == "draft:agent-night:linkedin_post_post:1")
            ok("without a manifest the same shape is built", pre == "draft:agent-night:linkedin_post_pre"
               and ids[f"{3:032x}"] == "draft:agent-night:connection_note:ana-ruiz"
               and ids[f"{5:032x}"] == "draft:agent-night:follow_up:ana-ruiz")
            ok("two pages never share an id", ids[f"{6:032x}"] == pre + ":2" and len(set(ids.values())) == 6)
            ok("an id never changes once given", assign_ids(drafts[::-1], ids, {bare(drafts[0]["page_id"]): "draft:x:y"}) == ids)

            folder = os.path.join(d, "linkedin-exports", "2027-01-02")
            os.makedirs(folder)
            head = ["Post URL", "Post Publish Date", "Post type", "Impressions", "Reactions", "Comments", "Reposts", "Saves"]
            _xlsx(os.path.join(folder, "posts.xlsx"), "P", [head,
                  [f"{U}agents-ugcPost-{ids19[1]}-y", "12/1/2026", "Document", "1,293", "4", "2", "0", "0"],
                  [f"{U}recap-ugcPost-{ids19[2]}-y", "12/2/2026", "Text", "158", "5", "2", "1", "0"],
                  [f"{U}recap-ugcPost-{ids19[3]}-y", "12/9/2026", "Text", "90", "", "", "", ""]])
            _xlsx(os.path.join(folder, "aggregate.xlsx"), "TOP", [["Maximum"], [],
                  ["Post URL", "Post Publish Date", "Engagements", "", "Post URL", "Post Publish Date", "Impressions"],
                  [f"{U}only-ugcPost-{ids19[4]}-y", "12/3/2026", "9", "", f"{U}only-ugcPost-{ids19[4]}-y", "12/3/2026", "700"],
                  [f"{U}agents-ugcPost-{ids19[1]}-y", "12/1/2026", "99", "", "", "", ""]])
            posts = exported()
            by = {post_id(u): p for u, p in posts.items()}
            ok("a post missing from the post file is taken from the aggregate file",
               by[ids19[4]]["impressions"] == 700 and by[ids19[4]]["engagements"] == 9)
            ok("the post file wins where both have a number", by[ids19[1]]["engagements"] == 6 and by[ids19[1]]["impressions"] == 1293)
            ok("a missing number stays missing, never 0", by[ids19[3]]["engagements"] is None)
            ok("a different LinkedIn id still matches on one address text", match(drafts[0]["url"], posts) is by[ids19[1]])
            ok("the same address text on two posts is not guessed", match(f"{U}recap-activity-{ids19[5]}-z", posts) is None)
            ok("a short link matches nothing", match("https://lnkd.in/p/abc", posts) is None)

            facts = set_facts(ids, {}, post, [f"url={by[ids19[2]]['url']}", "variant=B", "next=try text | again"])
            out = view(drafts, ids, facts, posts, "2026-12-01", "2026-12-31", "2027-01-02")
            ok("the view shows both posts with their sources joined", "3.35x (1293 against 386 impressions) | hit suggested" in out
               and "| B | Text | 158 | 5/2/1/0 | 1.33x (8 against 6 engagements) | hit suggested | try text / again |" in out)
            ok("exported posts with no page are listed", out.count("\n- 2026-12-0") == 2)
            ok("an unrecorded note counts as unknown, not as unsent", "3 drafted, 0 sent, 0 replied, 3 unknown" in out)
            late = {u: {**p, "read_on": "2026-12-05"} for u, p in posts.items()}
            ok("a young result is marked early", "early (4 days)" in view(drafts, ids, facts, late, "2026-12-01", "2026-12-31", "2026-12-05"))

            ok("one name on two notes is refused, not guessed", _refuses(lambda: record(drafts, "Ana", "sent", "2026-12-02", None, ""))
               and _refuses(lambda: record(drafts, "Ana Ruiz", "sent", "2026-12-02", None, "")))
            got = record(drafts, "Park", "sent", "2026-12-02", "agent night", "")
            ok("sent = published, outcome pending, dated", got["page_id"] == _uuid(4) and got["properties"]["Content Status"] == "published"
               and got["properties"]["Outcome"] == "pending" and got["properties"]["Outcome Value"] == "Sent 2026-12-02")
            sent = [{**x, "status": "published", "outcome": "pending", "outcome_value": "Sent 2026-12-02"}
                    if x["page_id"] == _uuid(3) else x for x in drafts]
            got = record(sent, "Ana Ruiz", "replied", "2026-12-04", None, "open to coffee")
            ok("a reply lands on the note that was sent and keeps its history", got["page_id"] == _uuid(3)
               and got["properties"]["Outcome Value"] == "Sent 2026-12-02 · Replied 2026-12-04: open to coffee")
            ok("not sent is recorded without marking it published",
               "Content Status" not in record(drafts, "Park", "not_sent", "2026-12-02", None, "")["properties"])
            ok("an email in the note is refused", _refuses(lambda: record(drafts, "Park", "replied", "2026-12-02", None, "ana@example.com")))
            ok("the follow-up list names everyone once per page", people(sent, "agent").count("https://") == 3
               and "1. Ana Ruiz (note): sent" in people(sent, "agent"))

            payload, graph, docs = grades(drafts, ids, facts, posts, {pre: "hit", post: "partial"}, "2027-01-02")
            second = payload["operations"][1]["properties"]
            ok("Notion gets the result, the variant, the next step and the missing link", second["Outcome"] == "partial"
               and "Variant B" in second["Outcome Value"] and "Next: try text" in second["Outcome Value"]
               and second["Published URL"] == by[ids19[2]]["url"] and second["Content Status"] == "published")
            ok("the graph file holds post numbers only", "try text" not in json.dumps(graph) and "Ana" not in json.dumps(graph)
               and graph["outcomes"][1]["outcome_value"].startswith("[LinkedIn] 158 impressions"))
            import notion_payload
            import tag_outcome_write
            ok("both files pass their own validators", not notion_payload.problems(payload)
               and not tag_outcome_write.validate(graph["outcomes"], datetime.date(2027, 1, 2)))
            ok("an unmatched or unknown post cannot be graded", _refuses(lambda: grades(drafts, ids, {}, posts, {post: "hit"}, "2027-01-02"))
               and _refuses(lambda: grades(drafts, ids, facts, posts, {"draft:no": "hit"}, "2027-01-02"))
               and _refuses(lambda: grades(drafts, ids, facts, posts, {pre: "great"}, "2027-01-02")))
        finally:
            os.environ.pop("RESULTS_STATE_ROOT", None)
            if old:
                os.environ["RESULTS_STATE_ROOT"] = old
    print(f"selftest: {sum(checks)}/{len(checks)} pass")
    return all(checks)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
