#!/usr/bin/env python3
r"""Validate a notion-writer payload before dispatch (YED-259, CLAUDE.md invariant 5).

The parent decides every write; the notion-writer agent only executes this file. A payload that
fails validation is never dispatched. Exit 0 = valid (prints a one-line summary), 1 = invalid
(prints every problem).

Payload shape (JSON):
{
  "run": "<event or batch label>",
  "manifest": "<path to the run manifest .json; created if missing>",
  "allowed_page_ids": ["<uuid>", ...],         # optional; existing pages this run may update (REFRESH targets
                                               # from triage). Pages already in the manifest need not be listed.
  "operations": [
    {
      "key": "<stable id for this write, e.g. company:surrealdb>",   # idempotency key in the manifest
      "op": "create" | "update",
      "parent": {"data_source_id": "<one of the 8 DBs>"} | {"page_id": "<known uuid>"} | null,  # create only; null = private page
      "page_id": "<bare uuid>",                # update only; must be in the manifest or allowed_page_ids
      "dedup": {"query": "<search text>", "match_title": "<exact title>"},  # create into a data source: required
                # a Roles create also needs "match_property": {"name": "Content Hash", "value": "<its Content Hash>"}:
                # role titles repeat across companies, so there a title match alone is not a duplicate (YED-650)
      "properties": { ... },                   # Notion MCP property format (see notion-write-gotchas.md)
      "content": "<markdown body>",            # optional; create only, or update with "replace_content": true
      "content_updates": [{"old_str": "<exact stored text>", "new_str": "<replacement>"}],
                                               # optional; update only: replace a marker-bounded section, or insert
                                               # before a terminal marker the parent wrote at create time
      "alex_provided": true,                   # optional; only when Alex gave the Email / Phone himself (ADR-9)
      "frozen_statuses": ["scheduled", "published"]  # optional; never touch a page whose status is one of these
    }
  ]
}

Markers are ⟦name⟧ / ⟦/name⟧ with hyphenated names (Notion stores them byte-identical). Notion does NOT keep
HTML comments: <!-- x_y --> is stored and fetched back as visible text \<!-- x\_y --> (sandbox 2026-10-24), so a raw
<!-- in any body or anchor is refused.
Body-edit rules (content_updates):
- Bounded: each old_str is >= 20 chars or contains a ⟦marker⟧ (or the escaped legacy form \<!--).
- A section start marker (⟦deep-read: ...⟧, ⟦research-brief⟧) in old_str or new_str must come with its end
  marker (⟦/deep-read⟧, ⟦/research-brief⟧).
- Insert-before (YED-530): old_str exactly a bare section start marker, new_str = new text + that same marker, is
  allowed; the inserted text's own sections must be closed. The inbox refresh uses it once per page to place its
  ⟦since-research⟧ … ⟦/since-research⟧ box above ⟦research-brief⟧, then replaces that box on later runs.
- Legacy pages carry the escaped Deep Read marker \<!-- deep\_read\_rendered: pending --> (JSON:
  "\\<!-- deep\\_read\\_rendered: pending -->") with no end marker: old_str must run from it through the next "## "
  heading, new_str must end on the same heading and write the new ⟦deep-read: ...⟧ … ⟦/deep-read⟧ pair.
- Real newlines only (a literal backslash-n lands as a stray "n", gotcha m).
People pages never get Email / Phone / Phone Number unless "alex_provided": true (ADR-9 tier 1).
Post / connection-note / DM copy (Content Type linkedin_*) is plain paragraphs, never code fences (gotcha p).
Property names must exist in the target database (YED-398), per the snapshot in
.claude/references/notion-property-names.json: a name the database lacks, a read-only property, a bare date name
(write date:<Name>:start) or a missing userDefined: prefix is refused. The target database comes from a create's
parent, else the manifest keys of the updated page, else the op's own key prefix (person:, company:, topic:,
event:, draft:, relink:, project-idea:, todo:, role:). An update whose database cannot be resolved is not
name-checked; notion-writer still checks it against the live schema.

Usage: notion_payload.py <payload.json>
"""
import difflib
import json
import re
import sys
from pathlib import Path

OPS = {"create", "update"}
DATA_SOURCES = {  # CLAUDE.md §3
    "9dcbc999-b4ed-4a51-b48a-10aaf171f1ba": "Events",
    "4a1af67f-9141-4ba5-aa9d-88b07dcd5f86": "People",
    "d5910dc3-8327-4b49-9294-fc9499709a98": "Companies",
    "d61ce9df-94b3-4637-aa09-d77e09ab3a74": "Topics",
    "6c24c9f5-66c9-4eed-a61d-3f9b87c3f775": "Content Drafts",
    "0956e6ed-8555-4d8f-8856-388966dedaab": "Project Ideas",
    "3a174257-e90b-48be-b4bb-097ba5dc4231": "Roles",
    "1cd6d576-8a9e-4332-bb81-13a28b55f151": "To-dos",
}
PEOPLE_DS = "4a1af67f-9141-4ba5-aa9d-88b07dcd5f86"
ROLES_DS = "3a174257-e90b-48be-b4bb-097ba5dc4231"
NATURAL_KEYS = {ROLES_DS: "Content Hash"}  # databases where a title match alone is not a duplicate (YED-650)
DRAFTS_DS = "6c24c9f5-66c9-4eed-a61d-3f9b87c3f775"
PII_PROPS = {"Email", "Phone", "Phone Number"}
COPY_TYPE_PREFIX = "linkedin_"   # Content Drafts copy Alex reviews by inline comment (gotcha p)
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
SECTIONS = {"⟦deep-read:": "⟦/deep-read⟧", "⟦research-brief⟧": "⟦/research-brief⟧",
            "⟦since-research⟧": "⟦/since-research⟧"}   # YED-530: the inbox refresh box above the Scan head
LEGACY_STARTS = {"\\<!-- deep\\_read\\_rendered:": ("⟦deep-read:", "⟦/deep-read⟧")}  # as Notion stores the old comment
MARKER_RE = re.compile(r"⟦[^⟧\n]+⟧")
RAW_COMMENT_RE = re.compile(r"(?<!\\)<!--")
MIN_ANCHOR = 20

# --- E-08: payload truncation check -----------------------------------------
# The 10/18 batch wrote Topic "Current Events" values cut off mid-word ("AI Sales
# Coaches", "Accelerator Ecosystem", "AI for VC Workflows") because a length cut was
# applied upstream. The rule, stated precisely: a text property value looks cut
# mid-word when (a) its length is >= TRUNCATION_CUT_LENGTH — the upstream cut
# observed in that batch, floored at 100 chars so no short legitimate value can
# trip it; (b) after stripping trailing whitespace and closing quotes/brackets,
# its final character is alphanumeric (terminal punctuation — . ! ? … : ; , — or a
# closing symbol after the strip means the sentence was finished).
TRUNCATION_CUT_LENGTH = 100
_TERMINAL_STRIP = " \t\n'\"”’)]}»"


def looks_cut_mid_word(text):
    trimmed = text.rstrip(_TERMINAL_STRIP)
    return len(text) >= TRUNCATION_CUT_LENGTH and trimmed != "" and trimmed[-1].isalnum()


def text_property_values(props):
    """Yield (property_name, content) for every title/rich_text text item in a
    Notion-format properties object."""
    for name, v in props.items():
        if not isinstance(v, dict):
            continue
        for kind in ("title", "rich_text"):
            arr = v.get(kind)
            if not isinstance(arr, list):
                continue
            for item in arr:
                text = item.get("text") if isinstance(item, dict) else None
                content = text.get("content") if isinstance(text, dict) else None
                if isinstance(content, str) and content.strip():
                    yield name, content


def truncation_problems(tag, o):
    """Flag text property values that end mid-word after a length cut (E-08)."""
    out = []
    props = o.get("properties") if isinstance(o.get("properties"), dict) else {}
    for name, val in text_property_values(props):
        if looks_cut_mid_word(val):
            out.append(f"{tag} (key '{o.get('key')}') property '{name}' looks cut mid-word (E-08): "
                       f"length {len(val)} >= {TRUNCATION_CUT_LENGTH} with a final alphanumeric "
                       f"character and no terminal punctuation — value ends: ...{val[-40:]}")
    return out


def norm(pid):
    return str(pid).replace("-", "").lower()


def read_manifest(path):
    """The raw manifest dict. Missing or unreadable manifest = empty."""
    p = Path(path)
    if not p.is_absolute() and not p.exists():
        p = Path(__file__).resolve().parents[2] / p   # repo root
    try:
        m = json.load(open(p))
    except (OSError, ValueError):
        return {}
    return m if isinstance(m, dict) else {}


def load_manifest(path):
    """Manifest entries keyed by normalized page id -> manifest key. Missing manifest = empty."""
    m = read_manifest(path)
    return {norm(v["page_id"]): k for k, v in m.items() if isinstance(v, dict) and v.get("page_id")}


# --- YED-398: property names checked against the live-schema snapshot ----------------------
SCHEMA_FILE = Path(__file__).resolve().parents[1] / "references" / "notion-property-names.json"
READ_ONLY_TYPES = {"created_time", "last_edited_time", "created_by", "last_edited_by", "formula", "rollup",
                   "unique_id"}
DATE_KEY_RE = re.compile(r"^date:(.+):(start|end|is_datetime)$")
KEY_PREFIX_DS = {  # manifest / op key prefix -> data source (CLAUDE.md §3)
    "person": PEOPLE_DS,
    "company": "d5910dc3-8327-4b49-9294-fc9499709a98",
    "topic": "d61ce9df-94b3-4637-aa09-d77e09ab3a74",
    "event": "9dcbc999-b4ed-4a51-b48a-10aaf171f1ba",
    "draft": DRAFTS_DS,
    "relink": DRAFTS_DS,
    "project-idea": "0956e6ed-8555-4d8f-8856-388966dedaab",
    "todo": "1cd6d576-8a9e-4332-bb81-13a28b55f151",
    "role": "3a174257-e90b-48be-b4bb-097ba5dc4231",
}


def load_schema(path=SCHEMA_FILE):
    """{data_source_id: {property name: type}} from the snapshot, or None if it cannot be read."""
    try:
        snap = json.load(open(path))
        return {ds: dict(v["properties"]) for ds, v in snap["data_sources"].items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def key_ds(key):
    return KEY_PREFIX_DS.get(str(key).split(":", 1)[0]) if isinstance(key, str) and ":" in key else None


def target_ds(o, page_keys):
    """The data source an operation writes to, or None when it cannot be resolved offline."""
    parent = o.get("parent")
    if o.get("op") == "create":
        return parent.get("data_source_id") if isinstance(parent, dict) else None
    for k in page_keys.get(norm(o.get("page_id", "")), []):
        if key_ds(k):
            return key_ds(k)
    return key_ds(o.get("key"))


def manifest_page_keys(path):
    """{normalized page id: [manifest keys]} for resolving which database an updated page lives in."""
    out = {}
    for k, v in read_manifest(path).items():
        if isinstance(v, dict) and v.get("page_id"):
            out.setdefault(norm(v["page_id"]), []).append(k)
    return out


def unchecked_ops(p):
    """Keys of property-carrying updates whose database cannot be resolved offline (so not name-checked)."""
    pk = manifest_page_keys(p["manifest"]) if isinstance(p.get("manifest"), str) else {}
    return [str(o.get("key")) for o in p.get("operations") or []
            if isinstance(o, dict) and o.get("op") == "update" and o.get("properties") and not target_ds(o, pk)]


def property_name_problems(tag, o, ds, schema):
    props = o.get("properties")
    if not ds or not isinstance(props, dict) or ds not in schema:
        return []
    known, out = schema[ds], []
    db = DATA_SOURCES.get(ds, ds)
    for k in props:
        m = DATE_KEY_RE.match(k)
        if k in known:
            if known[k] in READ_ONLY_TYPES:
                out.append(f"{tag} property '{k}' is read-only in {db} ({known[k]}); Notion sets it")
            elif known[k] == "date":
                out.append(f"{tag} date property '{k}' must be written as 'date:{k}:start' (and :end / :is_datetime)")
        elif m and known.get(m.group(1)) == "date":
            continue
        elif f"userDefined:{k}" in known:
            out.append(f"{tag} property '{k}' must be written as 'userDefined:{k}' in {db}")
        else:
            near = difflib.get_close_matches(k, list(known), n=1)
            if near and known[near[0]] in READ_ONLY_TYPES:
                hint = f"; the close match '{near[0]}' is read-only ({known[near[0]]}), Notion sets it"
            else:
                hint = f"; did you mean '{near[0]}'?" if near else ""
            out.append(f"{tag} property '{k}' does not exist in {db}{hint} (YED-398; if the database gained it, "
                       f"notion-fetch the schema and add it to {SCHEMA_FILE.name})")
    return out


def plain_value(v):
    """A text property's plain string, from either the bare-string or the rich_text form."""
    if isinstance(v, dict):
        items = v.get("rich_text") if isinstance(v.get("rich_text"), list) else []
        texts = [t["text"] for t in items if isinstance(t, dict) and isinstance(t.get("text"), dict)]
        v = "".join(t["content"] for t in texts if isinstance(t.get("content"), str))
    return v if isinstance(v, str) else ""


def match_property_problems(tag, o, ds):
    """dedup.match_property (YED-650): the natural key for databases whose titles repeat. It must be the
    value the create itself writes, or the writer would compare against a key the new page never carries."""
    d = o.get("dedup") if isinstance(o.get("dedup"), dict) else {}
    m = d.get("match_property")
    need = NATURAL_KEYS.get(ds)
    if m is None:
        return [f"{tag} create needs dedup.match_property on '{need}': titles repeat in this database"] if need else []
    if not isinstance(m, dict) or not all(isinstance(m.get(k), str) and m[k].strip() for k in ("name", "value")):
        return [f"{tag} dedup.match_property needs a non-empty 'name' and 'value'"]
    if need and m["name"] != need:
        return [f"{tag} dedup.match_property must be on '{need}' in this database"]
    props = o.get("properties") if isinstance(o.get("properties"), dict) else {}
    if plain_value(props.get(m["name"])) != m["value"]:
        return [f"{tag} dedup.match_property value differs from the '{m['name']}' this create writes"]
    return []


def last_heading(s):
    lines = [ln for ln in s.rstrip().splitlines() if ln.strip()]
    return lines[-1] if lines and lines[-1].startswith("## ") else None


def insert_before(old, new, start):
    """YED-530: old_str is exactly one section START marker and new_str is new text followed by that same marker,
    so the edit inserts above the section without touching it. The marker still appears once in new_str, at the end;
    any section the inserted text opens is checked on its own (its start needs its end)."""
    if start.endswith(":") or old != start or not new.endswith(start) or new.count(start) != 1:
        return False
    head = new[: -len(start)]
    return all(e in head for s_, e in SECTIONS.items() if s_ in head)


def anchor_problems(tag, j, old, new):
    out = []
    for name, text in (("old_str", old), ("new_str", new)):
        if RAW_COMMENT_RE.search(text):
            out.append(f"{tag} content_updates[{j}] {name} has a raw <!-- comment; Notion stores comments escaped "
                       "(\\<!-- …), so use a ⟦name⟧ marker (or the escaped fetched form for a legacy anchor)")
    if len(old) < MIN_ANCHOR and not MARKER_RE.search(old) and "\\<!--" not in old:
        out.append(f"{tag} content_updates[{j}] old_str is a short anchor with no marker (needs >= {MIN_ANCHOR} chars "
                   "or a ⟦marker⟧)")
    for start, end in SECTIONS.items():
        if insert_before(old, new, start):
            continue
        if start in old and end not in old:
            out.append(f"{tag} content_updates[{j}] old_str has {start} without its end marker {end}")
        if start in new and end not in new:
            out.append(f"{tag} content_updates[{j}] new_str has {start} without its end marker {end}")
    for start, (new_start, new_end) in LEGACY_STARTS.items():
        if start in old:
            bound = last_heading(old)
            if not (bound and last_heading(new) == bound):
                out.append(f"{tag} content_updates[{j}] legacy {start} has no end marker: old_str must run through the "
                           "next ## heading and new_str must end on the same heading")
            if new_start not in new or new_end not in new:
                out.append(f"{tag} content_updates[{j}] legacy replace must write {new_start} … {new_end} in new_str")
    return out


def body_problems(tag, o):
    out = []
    op = o.get("op")
    if "append_content" in o:
        out.append(f"{tag} 'append_content' was removed; use content_updates on a marker written at create time")
    has_cu = "content_updates" in o
    if has_cu and op != "update":
        out.append(f"{tag} content_updates is update-only (a create puts its body in 'content')")
    updates = []
    if has_cu:
        cu = o["content_updates"]
        if not isinstance(cu, list) or not cu:
            out.append(f"{tag} 'content_updates' must be a non-empty list of {{old_str, new_str}}")
        else:
            for j, u in enumerate(cu):
                if not isinstance(u, dict) or not isinstance(u.get("old_str"), str) or not u["old_str"].strip() \
                        or not isinstance(u.get("new_str"), str):
                    out.append(f"{tag} content_updates[{j}] needs a non-empty old_str and a string new_str")
                    continue
                updates.append(u)
                if u["old_str"] == u["new_str"]:
                    out.append(f"{tag} content_updates[{j}] old_str and new_str are identical (no-op)")
                else:
                    out += anchor_problems(tag, j, u["old_str"], u["new_str"])
    if o.get("replace_content") and has_cu:
        out.append(f"{tag} replace_content replaces the whole body; do not combine it with content_updates")
    if isinstance(o.get("content"), str) and RAW_COMMENT_RE.search(o["content"]):
        out.append(f"{tag} content has a raw <!-- comment; Notion stores it as visible escaped text, use a ⟦name⟧ marker")
    texts = [o.get("content")] + [u["new_str"] for u in updates]
    if op == "update" and any(isinstance(t, str) and "\\n" in t for t in texts):
        out.append(f"{tag} update body contains a literal backslash-n; use real newlines (gotcha m)")
    props = o.get("properties") if isinstance(o.get("properties"), dict) else {}
    ctype = props.get("Content Type")
    parent = o.get("parent") if isinstance(o.get("parent"), dict) else {}
    if op == "create" and parent.get("data_source_id") == DRAFTS_DS and not ctype:
        out.append(f"{tag} a Content Drafts create needs a 'Content Type'")
    if isinstance(ctype, str) and ctype.startswith(COPY_TYPE_PREFIX) \
            and any(isinstance(t, str) and "```" in t for t in texts):
        out.append(f"{tag} {ctype} copy contains a code fence; drafts are plain paragraphs (gotcha p)")
    out += truncation_problems(tag, o)
    return out


def problems(p):
    out = []
    if not isinstance(p, dict):
        return ["payload is not a JSON object"]
    for k in ("run", "manifest", "operations"):
        if k not in p:
            out.append(f"missing top-level '{k}'")
    ops = p.get("operations") or []
    if not isinstance(ops, list) or not ops:
        out.append("'operations' must be a non-empty list")
        return out
    allowed = p.get("allowed_page_ids", [])
    if not isinstance(allowed, list):
        out.append("'allowed_page_ids' must be a list of page UUIDs")
        allowed = []
    known = load_manifest(p.get("manifest", "")) if isinstance(p.get("manifest"), str) else {}
    known_ids = set(known) | {norm(a) for a in allowed}
    page_keys = manifest_page_keys(p["manifest"]) if isinstance(p.get("manifest"), str) else {}
    schema = load_schema()
    if schema is None:
        out.append(f"property-name snapshot {SCHEMA_FILE} is missing or unreadable (YED-398); cannot check names")
        schema = {}
    keys = set()
    for i, o in enumerate(ops):
        tag = f"operations[{i}]"
        if not isinstance(o, dict):
            out.append(f"{tag} is not an object")
            continue
        key = o.get("key")
        if not key:
            out.append(f"{tag} missing 'key' (idempotency)")
        elif key in keys:
            out.append(f"{tag} duplicate key '{key}'")
        keys.add(key)
        op = o.get("op")
        if op not in OPS:
            out.append(f"{tag} 'op' must be create or update")
        people = False
        if op == "create":
            parent = o.get("parent", "MISSING")
            if parent == "MISSING":
                out.append(f"{tag} create needs 'parent' (null for a private page)")
            elif isinstance(parent, dict) and "data_source_id" in parent:
                ds = parent["data_source_id"]
                if ds not in DATA_SOURCES:
                    out.append(f"{tag} parent data_source_id '{ds}' is not one of the 8 known databases (CLAUDE.md §3)")
                people = ds == PEOPLE_DS
                d = o.get("dedup") or {}
                if not d.get("query") or not d.get("match_title"):
                    out.append(f"{tag} create into a data source needs dedup.query and dedup.match_title (invariant 8)")
                out += match_property_problems(tag, o, ds)
            elif isinstance(parent, dict) and "page_id" in parent:
                if norm(parent["page_id"]) not in known_ids:
                    out.append(f"{tag} parent page_id is not in the manifest or allowed_page_ids")
        if op == "update":
            pid = o.get("page_id")
            if not pid:
                out.append(f"{tag} update needs 'page_id' (or a manifest entry for its key; parent resolves before dispatch)")
            elif not UUID_RE.match(str(pid).lower()):
                out.append(f"{tag} page_id must be a bare UUID, not a URL (gotcha o)")
            elif norm(pid) not in known_ids:
                out.append(f"{tag} page_id {pid} is not in the manifest or allowed_page_ids")
            else:
                people = known.get(norm(pid), "").startswith("person:")
            if not o.get("properties") and not o.get("content_updates") and not o.get("replace_content"):
                out.append(f"{tag} update has nothing to do (no properties, no content_updates, no replace_content)")
        if isinstance(key, str) and key.startswith("person:"):
            people = True
        if "properties" in o and not isinstance(o["properties"], dict):
            out.append(f"{tag} 'properties' must be an object")
        elif people and o.get("alex_provided") is not True:
            pii = sorted(PII_PROPS & set(o.get("properties") or {}))
            if pii:
                out.append(f"{tag} People page gets {', '.join(pii)} without \"alex_provided\": true (ADR-9 tier 1)")
        if "content" in o and not isinstance(o["content"], str):
            out.append(f"{tag} 'content' must be a string")
        fs = o.get("frozen_statuses")
        if fs is not None and (not isinstance(fs, list) or not all(isinstance(s, str) for s in fs)):
            out.append(f"{tag} 'frozen_statuses' must be a list of status strings")
        out += body_problems(tag, o)
        out += property_name_problems(tag, o, target_ds(o, page_keys), schema)
    return out


# ---------------------------------------------------------------------------
# selftest — pin every rejection branch + one valid payload (E-07)
# ---------------------------------------------------------------------------
def match_property_checks(ck, hits, pay, create_op):
    """YED-650: a role is the same role only when its Content Hash matches, never on title alone."""
    title, key = "Enterprise Account Executive (NYC)", "ashby:selftest-1"

    def role(match, stored=key):
        dedup = {"query": f"{title} Selftest Co", "match_title": title}
        if match is not None:
            dedup["match_property"] = match
        return pay([create_op(key="role:selftest", parent={"data_source_id": ROLES_DS}, dedup=dedup,
                              properties={"Role Title": title, "Content Hash": stored})])

    good = {"name": "Content Hash", "value": key}
    ck("roles: Content Hash dedup accepted", problems(role(good)) == [])
    ck("roles: rich_text form accepted", problems(role(good, {"rich_text": [{"text": {"content": key}}]})) == [])
    ck("roles: malformed rich_text is a mismatch, not a crash",
       hits(role(good, {"rich_text": [{"text": "x"}, {"text": {"content": None}}, "y"]}), "differs from"))
    fallback = f"{title}|Selftest Co"
    ck("roles: non-ATS title|company fallback key accepted",
       problems(role({"name": "Content Hash", "value": fallback}, fallback)) == [])
    both = role(good)
    other = role({"name": "Content Hash", "value": "ashby:selftest-2"}, "ashby:selftest-2")["operations"][0]
    both["operations"].append(dict(other, key="role:selftest-2"))
    ck("roles: two roles sharing a title are both valid creates", problems(both) == [])
    ck("roles: title-only dedup rejected", hits(role(None), "titles repeat in this database"))
    ck("roles: dedup on another property rejected",
       hits(role({"name": "Company", "value": "Selftest Co"}), "must be on 'Content Hash'"))
    ck("roles: key differing from the written value rejected",
       hits(role({"name": "Content Hash", "value": "ashby:other"}), "differs from the 'Content Hash'"))
    ck("roles: blank or malformed match_property rejected",
       hits(role({"name": "Content Hash", "value": " "}), "non-empty") and hits(role("x"), "non-empty"))


def selftest():
    """--selftest: at least one case per rejection branch of problems()/body_problems()/
    anchor_problems(), plus one valid payload end-to-end through main(). Fixtures are
    synthetic and *.example-only; nothing is dispatched, no network, and the only files
    written are tempfiles this function removes."""
    import contextlib
    import io
    import os
    import shutil
    import tempfile

    EV_DS = "9dcbc999-b4ed-4a51-b48a-10aaf171f1ba"  # Events
    good_uuid = "44444444-4444-4444-4444-444444444444"

    checks = []
    TRACKED_VALUES = []  # every fixture text value seen this run — E-08 false-positive measurement

    def ck(name, cond):
        checks.append((name, bool(cond)))

    def hits(p, needle):
        return [e for e in problems(p) if needle in e]

    def create_op(**o):
        op = {"key": "event:selftest", "op": "create",
              "parent": {"data_source_id": EV_DS},
              "dedup": {"query": "Selftest Event", "match_title": "Selftest Event"},
              "properties": {"Event Name": {"title": [{"text": {"content": "Selftest Event"}}]}}}
        op.update(o)
        if isinstance(op["properties"], dict):
            TRACKED_VALUES.extend(v for _, v in text_property_values(op["properties"]))
        return op

    def update_op(**o):
        op = {"key": "update:selftest", "op": "update", "page_id": good_uuid,
              "properties": {"Name": {"rich_text": [{"text": {"content": "Selftest Co"}}]}}}
        op.update(o)
        if isinstance(op["properties"], dict):
            TRACKED_VALUES.extend(v for _, v in text_property_values(op["properties"]))
        return op

    def pay(ops, **o):
        p = {"run": "selftest", "manifest": "selftest-no-such-manifest.json", "operations": ops}
        p.update(o)
        return p

    ck("top-level: non-object payload rejected",
       problems(["nope"]) == ["payload is not a JSON object"])
    for k in ("run", "manifest", "operations"):
        p = pay([create_op()])
        del p[k]
        ck(f"top-level: missing '{k}' rejected", bool(hits(p, f"missing top-level '{k}'")))
    ck("top-level: empty operations rejected",
       bool(hits(pay([], allowed_page_ids=[good_uuid]), "'operations' must be a non-empty list")))
    ck("top-level: allowed_page_ids that is not a list rejected",
       bool(hits(pay([create_op()], allowed_page_ids="x"), "'allowed_page_ids' must be a list")))

    ck("op: unknown op rejected", bool(hits(pay([create_op(op="delete")]), "'op' must be create or update")))
    p = pay([create_op()])
    del p["operations"][0]["key"]
    ck("idempotency: missing key rejected", bool(hits(p, "missing 'key'")))
    ck("idempotency: duplicate key rejected",
       bool(hits(pay([create_op(), create_op(key="event:selftest")]), "duplicate key")))

    p = pay([create_op()])
    del p["operations"][0]["parent"]
    ck("create: missing parent rejected", bool(hits(p, "create needs 'parent'")))
    ck("create: unknown data_source_id rejected",
       bool(hits(pay([create_op(parent={"data_source_id": "not-a-uuid"})]),
                 "not one of the 8 known databases")))
    p = pay([create_op()])
    del p["operations"][0]["dedup"]
    ck("create: missing dedup rejected",
       bool(hits(p, "needs dedup.query and dedup.match_title")))
    match_property_checks(ck, hits, pay, create_op)
    ck("create: parent page_id outside the manifest/allowlist rejected",
       bool(hits(pay([create_op(parent={"page_id": good_uuid})]),
                 "parent page_id is not in the manifest or allowed_page_ids")))

    p = pay([update_op()])
    del p["operations"][0]["page_id"]
    ck("update: missing page_id rejected", bool(hits(p, "update needs 'page_id'")))
    ck("update: URL instead of bare UUID rejected (gotcha o)",
       bool(hits(pay([update_op(page_id="https://notion.so/" + good_uuid)]),
                 "must be a bare UUID")))
    ck("update: page_id outside manifest/allowlist rejected",
       bool(hits(pay([update_op(page_id="33333333-3333-3333-3333-333333333333")], allowed_page_ids=[]),
                 "is not in the manifest or allowed_page_ids")))
    p = pay([update_op()])
    del p["operations"][0]["properties"]
    ck("update: nothing-to-do rejected",
       bool(hits(p, "update has nothing to do")))
    ck("update: properties that are not an object rejected",
       bool(hits(pay([update_op(properties="oops")]), "'properties' must be an object")))
    ck("update: content that is not a string rejected",
       bool(hits(pay([update_op(content=5)]), "'content' must be a string")))
    ck("frozen_statuses: non-list rejected",
       bool(hits(pay([update_op(frozen_statuses="scheduled")]), "'frozen_statuses' must be a list")))

    # PII (ADR-9 tier 1) — three detection routes, plus the alex_provided escape hatch
    pii_prop = {"Email": {"rich_text": [{"text": {"content": "someone@example.com"}}]}}
    ck("PII: People data-source create with Email refused without alex_provided",
       bool(hits(pay([create_op(parent={"data_source_id": "4a1af67f-9141-4ba5-aa9d-88b07dcd5f86"},
                                properties=pii_prop)]), "ADR-9 tier 1")))
    ck("PII: person:-prefixed key with Email refused without alex_provided",
       bool(hits(pay([create_op(key="person:selftest", properties=pii_prop)]), "ADR-9 tier 1")))
    ck("PII: alex_provided=true lets a People page carry Email",
       not hits(pay([create_op(parent={"data_source_id": "4a1af67f-9141-4ba5-aa9d-88b07dcd5f86"},
                               properties=pii_prop, alex_provided=True)]), "ADR-9 tier 1"))

    ck("body: removed append_content refused",
       bool(hits(pay([create_op(append_content="x")]), "'append_content' was removed")))
    ck("body: content_updates on a create refused",
       bool(hits(pay([create_op(content_updates=[{"old_str": "x", "new_str": "y"}])]),
                 "content_updates is update-only")))
    ck("body: empty content_updates refused",
       bool(hits(pay([update_op(content_updates=[])]), "must be a non-empty list")))
    ck("body: content_updates entry without old_str refused",
       bool(hits(pay([update_op(content_updates=[{"old_str": "", "new_str": "y"}])]),
                 "needs a non-empty old_str")))
    ck("body: identical old_str/new_str (no-op) refused",
       bool(hits(pay([update_op(content_updates=[{"old_str": "same text same text same text",
                                                  "new_str": "same text same text same text"}])]),
                 "are identical")))

    # anchor_problems branches
    ck("anchor: raw <!-- in old_str refused",
       bool(hits(pay([update_op(content_updates=[{"old_str": "x " * 20 + " <!--",
                                                  "new_str": "y " * 25}])]),
                 "has a raw <!-- comment")))
    ck("anchor: short old_str with no marker refused",
       bool(hits(pay([update_op(content_updates=[{"old_str": "short",
                                                  "new_str": "short but different"}])]),
                 "short anchor with no marker")))
    ck("anchor: section start without its end marker in old_str refused",
       bool(hits(pay([update_op(content_updates=[
           {"old_str": "⟦deep-read: 2026-10-01⟧ " + "body " * 10, "new_str": "fresh " * 12}])]),
           "old_str has ⟦deep-read: without its end marker")))
    ck("anchor: section start without its end marker in new_str refused",
       bool(hits(pay([update_op(content_updates=[
           {"old_str": "⟦research-brief⟧ old body one two three ⟦/research-brief⟧",
            "new_str": "⟦research-brief⟧ new body one two three four"}])]),
           "new_str has ⟦research-brief⟧ without its end marker")))

    box = "⟦since-research⟧\nInbox read through 2026-12-01 16:00 ET\n⟦/since-research⟧\n\n"
    ck("anchor: inserting a closed section before a bare start marker is accepted (YED-530)",
       not hits(pay([update_op(content_updates=[{"old_str": "⟦research-brief⟧", "new_str": box + "⟦research-brief⟧"}])]),
                "content_updates"))
    ck("anchor: insert-before whose inserted section is unclosed refused",
       bool(hits(pay([update_op(content_updates=[{"old_str": "⟦research-brief⟧",
                                                  "new_str": "⟦since-research⟧ open box " + "⟦research-brief⟧"}])]),
                 "new_str has ⟦since-research⟧ without its end marker")))
    ck("anchor: insert-before that drops the start marker refused",
       bool(hits(pay([update_op(content_updates=[{"old_str": "⟦research-brief⟧", "new_str": box}])]),
                 "old_str has ⟦research-brief⟧ without its end marker")))
    ck("anchor: since-research replace needs both markers",
       bool(hits(pay([update_op(content_updates=[{"old_str": "⟦since-research⟧ old box one two three",
                                                  "new_str": box}])]),
                 "old_str has ⟦since-research⟧ without its end marker")))

    # legacy Deep Read marker: old_str must run through the next ## heading and new_str must
    # end on the same heading with the fresh ⟦deep-read⟧ pair written
    legacy_old = "\\<!-- deep\\_read\\_rendered: pending -->\nLegacy body line one two three four\n\n## Deep Read"
    ck("anchor: legacy marker whose new_str ends on a different heading refused",
       bool(hits(pay([update_op(content_updates=[
           {"old_str": legacy_old,
            "new_str": "⟦deep-read: 2026-10-01⟧\nNew body one two three\n⟦/deep-read⟧\n\n## Other"}])]),
           "must run through the next ## heading")))
    ck("anchor: legacy replace that writes no fresh marker pair refused",
       bool(hits(pay([update_op(content_updates=[
           {"old_str": legacy_old,
            "new_str": "Replacement body one two three four\n\n## Deep Read"}])]),
           "legacy replace must write")))
    ck("anchor: a well-formed legacy replace is accepted",
       not hits(pay([update_op(content_updates=[
           {"old_str": legacy_old,
            "new_str": "⟦deep-read: 2026-10-01⟧\nFresh body one two three\n⟦/deep-read⟧\n\n## Deep Read"}])]),
           "legacy"))

    ck("body: replace_content combined with content_updates refused",
       bool(hits(pay([update_op(replace_content=True,
                                content_updates=[{"old_str": "long enough old_str here",
                                                  "new_str": "long enough new_str here"}])]),
                 "do not combine it with content_updates")))
    ck("body: raw <!-- in content refused",
       bool(hits(pay([create_op(content="<!-- hidden note -->")]), "content has a raw <!-- comment")))
    ck("body: literal backslash-n in an update body refused (gotcha m)",
       bool(hits(pay([update_op(content="line one\\nline two")]), "literal backslash-n")))
    ck("body: Content Drafts create without a Content Type refused",
       bool(hits(pay([create_op(parent={"data_source_id": "6c24c9f5-66c9-4eed-a61d-3f9b87c3f775"})]),
                 "a Content Drafts create needs a 'Content Type'")))
    ck("body: linkedin_* copy with a code fence refused (gotcha p)",
       bool(hits(pay([create_op(parent={"data_source_id": "6c24c9f5-66c9-4eed-a61d-3f9b87c3f775"},
                                properties={"Content Type": "linkedin_post"},
                                content="paragraph one\n```\nfenced\n```")]),
                 "code fence")))

    # E-08: truncation check — a value cut mid-word fails; a complete value of the same
    # length that ends in punctuation passes
    trunc_val = ("AI Sales Coaches " * 10)[:100]
    assert len(trunc_val) == TRUNCATION_CUT_LENGTH and trunc_val[-1].isalnum()
    complete_val = trunc_val[:-1] + "."
    ck("truncation: value cut mid-word after a length cut is flagged (E-08)",
       bool(hits(pay([create_op(key="event:trunc",
                                properties={"Current Events": {"rich_text": [
                                    {"text": {"content": trunc_val}}]}})]), "cut mid-word")))
    ck("truncation: same-length value ending in terminal punctuation passes (E-08)",
       not hits(pay([create_op(key="event:complete",
                               properties={"Current Events": {"rich_text": [
                                   {"text": {"content": complete_val}}]}})]), "cut mid-word"))

    # YED-398: property names checked against the live-schema snapshot
    IDEAS_DS = "0956e6ed-8555-4d8f-8856-388966dedaab"
    idea = dict(parent={"data_source_id": IDEAS_DS}, key="project-idea:selftest",
                dedup={"query": "Selftest Idea", "match_title": "Selftest Idea"})
    ck("names: 'Events' on a Project Ideas create refused, with the 'Event' hint (the 11/11 bug)",
       bool(hits(pay([create_op(properties={"Project Name": "Selftest Idea", "Events": "[]"}, **idea)]),
                 "did you mean 'Event'?")))
    ck("names: the live relation 'Event' on a Project Ideas create passes",
       not hits(pay([create_op(properties={"Project Name": "Selftest Idea", "Event": "[]"}, **idea)]),
                "YED-398"))
    ck("names: a bare date property name refused (write date:<Name>:start)",
       bool(hits(pay([create_op(properties={"Event Date": "2026-11-11"})]), "date:Event Date:start")))
    ck("names: expanded date keys pass",
       not hits(pay([create_op(properties={"date:Event Date:start": "2026-11-11",
                                           "date:Event Date:is_datetime": 0})]), "YED-398"))
    ck("names: a read-only property refused",
       bool(hits(pay([create_op(properties={"Project Name": "Selftest Idea", "date:Created": "x"}, **idea)]),
                 "is read-only")))
    ck("names: Roles 'URL' without its userDefined: prefix refused",
       bool(hits(pay([create_op(parent={"data_source_id": "3a174257-e90b-48be-b4bb-097ba5dc4231"},
                                key="role:selftest", properties={"Role Title": "AE", "URL": "https://x.example"})]),
                 "userDefined:URL")))
    ck("names: an update resolved by its key prefix is checked",
       bool(hits(pay([update_op(key="person:selftest:2026-11-11", properties={"Title": "x"})],
                     allowed_page_ids=[good_uuid]), "does not exist in People")))
    ck("names: an update whose database cannot be resolved is not name-checked",
       not hits(pay([update_op(properties={"Anything": "x"})], allowed_page_ids=[good_uuid]), "YED-398"))
    ck("names: a userDefined: prefix Notion does not use refused (People has a plain 'Name')",
       bool(hits(pay([create_op(parent={"data_source_id": PEOPLE_DS}, key="person:selftest",
                                properties={"userDefined:Name": "x"})]), "does not exist in People")))
    ck("names: a near-miss of a read-only property says read-only, not did-you-mean",
       bool(hits(pay([create_op(properties={"Project Name": "Selftest Idea", "Created": "x"}, **idea)]),
                 "is read-only")))
    ck("names: an unresolvable property update is reported as unchecked",
       unchecked_ops(pay([update_op(properties={"Anything": "x"})])) == ["update:selftest"])
    snap = load_schema()
    ck("names: the snapshot covers all 8 known databases", snap is not None and set(snap) == set(DATA_SOURCES))

    # manifest-resolved people detection: an update to a page the manifest keys as person:*
    tmpdir = tempfile.mkdtemp(prefix="notion_payload_selftest_")
    try:
        person_uuid = "22222222-2222-2222-2222-222222222222"
        manifest_path = os.path.join(tmpdir, "manifest.json")
        with open(manifest_path, "w") as fh:
            json.dump({"person:jane-doe": {"page_id": person_uuid}}, fh)
        p = pay([update_op(key="person:jane-doe", page_id=person_uuid, properties=pii_prop)],
                manifest=manifest_path)
        ck("PII: update to a manifest-keyed person page refused without alex_provided",
           bool(hits(p, "ADR-9 tier 1")))
        p = pay([update_op(key="fix:jane-doe", page_id=person_uuid, properties={"Job Title": "x"})],
                manifest=manifest_path)
        ck("names: an update resolved through the page's manifest key is checked (YED-398)",
           bool(hits(p, "does not exist in People")))

        # the one valid payload, end-to-end through main(): prints VALID and exits 0
        good = pay(
            [create_op(content="A plain body paragraph."),
             update_op()],
            allowed_page_ids=[good_uuid])
        ck("valid payload: problems() is clean", problems(good) == [])
        payload_path = os.path.join(tmpdir, "payload.json")
        with open(payload_path, "w") as fh:
            json.dump(good, fh)
        old_argv = sys.argv
        sys.argv = ["notion_payload.py", payload_path]
        try:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = main()
            out = buf.getvalue()
        finally:
            sys.argv = old_argv
        ck("valid payload: main() exits 0 and prints VALID with the create/update counts",
           code == 0 and out.startswith("VALID: 2 operations (1 create, 1 update)"))
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    fails = [n for n, ok in checks if not ok]
    for n, ok in checks:
        print(f"  {'✓' if ok else '✗'} {n}")
    print(f"selftest: {len(checks) - len(fails)}/{len(checks)} notion-payload cases pass")
    intentional = sum(1 for v in TRACKED_VALUES if looks_cut_mid_word(v))
    false_positives = max(intentional - 2, 0)  # exactly the two intentional E-08 truncation fixtures
    print(f"E-08 false-positive check: {len(TRACKED_VALUES)} fixture text values, "
          f"{intentional} flagged ({false_positives} unintended) — "
          f"false-positive rate {false_positives}/{len(TRACKED_VALUES)}")
    return 0 if not fails else 1


def main():
    if "--selftest" in sys.argv:
        return selftest()
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    try:
        payload = json.load(open(sys.argv[1]))
    except (OSError, ValueError) as e:
        print(f"INVALID: cannot read JSON: {e}")
        return 1
    errs = problems(payload)
    if errs:
        print("INVALID:\n- " + "\n- ".join(errs))
        return 1
    ops = payload["operations"]
    unchecked = unchecked_ops(payload)
    note = (f" · property names NOT checked on {len(unchecked)} update(s) whose database could not be resolved "
            f"({', '.join(unchecked)}); notion-writer checks them live") if unchecked else ""
    print(f"VALID: {len(ops)} operations ({sum(o['op'] == 'create' for o in ops)} create, "
          f"{sum(o['op'] == 'update' for o in ops)} update) · manifest {payload['manifest']}{note}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
