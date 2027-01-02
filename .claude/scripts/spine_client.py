#!/usr/bin/env python3
"""spine_client — the ONE write path to the Market-Intelligence spine (ADR-9, YED-81).

Every Supabase REST write in this repo goes through `req()` (or `write()`), and every POST/PATCH
body is checked by `guard()` BEFORE it leaves the machine. The guard is hard-fail: a violation
raises PIIViolation (exit 2) naming field · tier rule · fix. There is no in-run override.

ADR-9 tier 2 (the spine) holds professional-public identity only. Concretely:
  * a column may be SET only if it is in ALLOW[table]; ANY column may be NULLED (nulling is
    always safe — it is how the email migration runs through this same guard);
  * email / phone columns are forbidden on every table;
  * every string value AND every nested dict key is scanned — recursively through dicts/lists (`metadata`,
    `evidence`, `locator` jsonb included) — for email and phone patterns;
  * rows sourced from the inbox (source starts with `inbox_miner`) carry a tier-0 backstop:
    `metadata.sender_domain` / `metadata.from_domain` must not match `inbox-denylist.md`.

Reads (GET) and `/rpc/` calls pass through unguarded — they write nothing.

Refusal telemetry (YED-320): every refusal appends one JSON line to `.claude/.state/pii-refusals.jsonl`
(gitignored) naming the rule, never the value, then raises exactly as before; every 50th clean row
that req() is about to send records its scan time. Best effort: a telemetry failure is swallowed and
the refusal still raises. Off switch: SPINE_TELEMETRY=off, or spine_client.telemetry(False).

Usage from scripts:      from spine_client import req, write, q, PIIViolation
CLI (see spine_write.py) python3 .claude/scripts/spine_write.py <table> --json '{...}'
Self-test:               python3 .claude/scripts/spine_client.py --selftest   (51 cases)
Repo check (AC2):        python3 .claude/scripts/spine_client.py --check-writers

Conventions preserved from the six writers this replaced: (status, parsed_json) return shape;
`prefer=` header; 30s default timeout (pass timeout=60 for doc-KB); `raise_on_error=True` gives
dockb's raise-on-HTTPError semantics. Exit codes: 2 = PIIViolation, 1 = selftest/check failure.
"""
from __future__ import annotations
import fnmatch, http.client, json, os, re, ssl, sys, time, urllib.error, urllib.parse, urllib.request

REF = "oicikjyzmxqfomrrqkvf"
BASE = f"https://{REF}.supabase.co/rest/v1"
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
ENV = os.path.join(ROOT, ".env")
DENYLIST_PATH = os.path.join(ROOT, ".claude", "references", "inbox-denylist.md")
SELF = os.path.abspath(__file__)


class PIIViolation(Exception):
    """A write that ADR-9 forbids. Message = field · tier rule · fix. Exit code 2."""
    exit_code = 2


# ---------------------------------------------------------------------------
# ADR-9 tier-2 allowlists — the columns a producer may SET. Keep in sync with
# market-intel-schema.sql + doc-kb-schema.sql + doc-kb-migration-b1.sql. Adding a table = one row.
# ---------------------------------------------------------------------------
_MI_COMMON = {"notion_page_id", "source", "relevance_score", "last_engaged_at", "engagement_count",
              "metadata", "created_at", "updated_at"}
ALLOW: dict[str, set[str]] = {
    "company": {"id", "name", "description", "website", "industry", "funding_stage", "company_type",
                "linkedin_url"} | _MI_COMMON,
    # person: professional-public identity ONLY. No email. No phone. (ADR-9 decision 1, 2026-09-13)
    "person": {"id", "name", "title", "company_id", "linkedin_url", "bio", "role_context"} | _MI_COMMON,
    "topic": {"id", "name", "description",
              # YED-304 W1: cluster assignment columns (ADR-9: none is contact PII)
              "cluster_id", "cluster_assignment_confidence", "cluster_assigned_by"} | _MI_COMMON,
    "event": {"id", "title", "kind", "event_date", "description", "url", "source", "confidence",
              "notion_page_id", "metadata", "created_at", "updated_at",
              "signal_type"},   # YED-307 / migration 0016: hiring_pulse · paper · model_release · news · partnership · layoff
    # --- migration 0016 (ADR-13, PR #274): market-lens tables. topic_cluster_membership is deliberately ABSENT:
    # its only writer is the topic_membership_sync trigger; a direct write would race it (one-open-row rule).
    # target_tier mirrors the PRIVATE target list: DB-only, never exposed by mi_slice (ADR-13 F1).
    "company_segment_history": {"segment_id", "company_id", "stage", "industry", "headcount_band", "hq_metro",
                                "target_tier", "valid_from", "valid_to", "source", "created_at"},
    "lane_run": {"run_id", "lane", "started_at", "finished_at", "status", "items_seen", "items_written",
                 "items_refused", "credits_spent", "error"},
    # lane_registry deliberately NOT allowlisted: `active` gates the freshness alarm, so a producer must not be
    # able to switch its own monitor off (or rename a lane). Every lane_registry change ships as a migration.
    "event_entity": {"id", "event_id", "entity_type", "entity_id", "role", "created_at"},
    "documents": {"id", "title", "author", "source_type", "blob_key", "sha256", "word_count",
                  "embedding_model", "notion_page_id", "ingested_at",
                  # ADR-10 S1a (0009): documents generalized to every artifact with a body
                  "event_id", "external_ref", "doc_date", "version", "supersedes_id", "is_current",
                  "produced_by", "visibility", "metadata"},
    "doc_chunks": {"id", "document_id", "chunk_index", "content", "embedding", "token_count",
                   "locator", "created_at"},
    "doc_claims": {"id", "document_sha256", "claim_key", "claim_text", "claim_type", "locator", "quote",
                   "proposed_entities", "confidence", "extractor", "extractor_model", "lane", "status",
                   "promoted_event_id", "created_at", "reviewed_at"},
    # --- ADR-10 S1a (0009) — the Knowledge Substrate claim layer ---------------------------------
    # claim: utility_score / use_count / last_used_at are deliberately ABSENT. ADR-10 decision 5:
    # nothing ranks on usage until >=20 outcome rows exist, so no producer may set those columns.
    # The rule is enforced here, in code, not left to prose. `tsv` is generated (never written).
    "claim": {"id", "source_key", "claim_key", "claim_text", "claim_type", "quote", "locator",
              "proposed_entities", "document_id", "event_id", "provenance_tier", "confidence",
              "asserted_at", "status", "extractor", "extractor_model", "lane", "embedding",
              "embedding_model", "metadata", "created_at", "reviewed_at",
              # migration 0023 (ADR-15 d2/d4/d7/d8/d11; YED-384); writer: substrate.py stage-v2. 0024 moved
              # match_claims_hybrid, entity_neighborhood and mi.fact onto claim_current, so a non-default rank /
              # review_flag is read correctly (d7 prerequisite met). visibility is NOT yet filtered by any reader
              # (match_claims_hybrid's filter_visibility defaults to null; no caller passes it), so 'public_ok'
              # protects nothing until an L5 renderer does (d11). DB PII CHECKs exist on evidence and
              # freshness_reason only; judge_model has none, so this guard's scan is its only PII check.
              "evidence", "judge_verdict", "judge_model", "judge_prompt_hash", "judged_at", "rank", "review_flag",
              "valid_from", "valid_to", "freshness_class", "freshness_conf", "freshness_reason", "next_check_at",
              "visibility",
              # 0026 (#391 follow-up): the source page's own words behind a claim. Free text: scanned in full,
              # never in DECLARED_IDS; the DB backs it with a no_contact_pii_v2 CHECK.
              "source_quote", "source_quote_fetched_at"},  # 0026 CHECK claim_source_quote_paired: set together
    # 0023 tables (Alex, 2 Jan 2027), opened together with their first writers: record-checks in substrate.py (YED-410)
    # and claim_label.py (YED-430). All three are INSERT_ONLY (below), and the row id and time columns are left out on
    # purpose: the DB fills them, so no writer can overwrite a row by id or date a check into the future, where it would
    # outrank every later one. Free text is scanned; the DB backs only note and source_url with no_contact_pii CHECKs.
    "claim_verification": {"claim_id", "outcome", "method", "source_url", "source_document_id", "checker_model",
                           "run_id", "note"},
    "claim_label": {"claim_id", "sample_run", "stratum", "inclusion_prob", "label", "useful", "labeler", "note"},
    # judge_audit takes part b rows only (see _audit_rule). Stage-v2 trusts a judge once parts a AND b have passed, so
    # while part a stays shut here no writer can complete that pair.
    "judge_audit": {"run_date", "part", "n", "hits", "bound", "threshold", "passed", "judge_model",
                    "judge_prompt_hash", "batch", "confirms_audit_id"},
    "claim_entity": {"claim_id", "entity_type", "entity_id", "role", "created_at"},
    "claim_relation": {"id", "from_claim_id", "to_claim_id", "relation", "method", "confidence", "created_at"},
    "document_entity": {"document_id", "entity_type", "entity_id", "role", "created_at"},
    "artifact_outcome": {"document_id", "goal", "target", "outcome", "outcome_value", "outcome_date",
                         "source", "updated_at"},
    # 0036 (YED-628): usage receipts. destination is free text (`<system>:<id>`): scanned in full, never in
    # DECLARED_IDS; the DB backs it with a no_contact_pii_v2 CHECK. stage / role are CHECK-enumerated in the DB.
    "claim_usage": {"id", "claim_id", "document_id", "consumer", "used_at", "stage", "destination", "role"},
    # --- lane 2 company_signals + lane 4 feeds (migration 0020, live in prod): raw public-news staging.
    # No person rows, no entity edges; source_key is the canonical-URL sha256. Free text (title, summary,
    # metadata) is scanned by the PII guard like every other row. Approved by Alex 2026-12-20 (YED-628 d4).
    "feed_items": {"source_key", "company", "feed_url", "url", "title", "published", "summary",
                   "kind", "signal_type_guess", "fetched_at", "metadata", "created_at"},
    # --- migration 0022 (YED-384): identity + discovery-loop ledger. entity_alias.alias_norm is generated
    # (never written). alias and sweep_query.template are the free-text columns; the PII scan covers them.
    "entity_alias": {"id", "entity_type", "entity_id", "alias", "source", "confidence", "created_at"},
    "sweep_query": {"query_id", "kind", "theme_id", "template", "seed_event_id", "seed_claim_id", "iso_week",
                    "lane_run_id", "status", "items_returned", "items_written", "items_used", "searches",
                    "created_at", "last_run_at"},
}
# Evidence logs: a row may be added, never changed, replaced or deleted through this client. Editing one could turn a
# failed audit into a pass or hide it, and the row guard cannot see which row an edit would hit.
INSERT_ONLY = {"claim_verification", "claim_label", "judge_audit"}
PART_B_MAX = 0.08          # ADR-15 d4b: the false-pass bound a judge must stay under
# Forbidden on EVERY table, regardless of allowlist — contact PII never enters the spine.
FORBIDDEN_COLUMNS = {"email", "e_mail", "phone", "phone_number", "mobile", "telephone"}

# Patterns scanned over every string value. Phone requires separators or a leading +/( so that
# 10-digit integers (unix timestamps, ids) never false-positive. The optional leading-1 prefix
# (S-04 A2, YED-183) catches leading-country-code US numbers while the guard lookbehind still
# applies to the whole number, so `1-` after a word char or `.` cannot slip through.
# Third alternative (YED-309): international with separators — `+CC`, an optional `(0)` trunk, then
# 2–5 digit groups split by space/dot/dash. The lookahead counts 7–15 digits across the whole
# separated run (so `+3 4 5` and `+12.50` pass); the tail guard refuses a stop before another
# `sep+digit`, so over-long dotted runs (`+1.2.3.4.5.6.7`) pass too. A leading `+` stays mandatory:
# separator-less 10-digit numbers remain OUT of the shared regex (A3, YED-183); the Python-only bare-digit rule
# (pii_normalize._bare_digit_spans) covers them in L1/L2. Carried byte-for-byte by the DB backstop (migration 0025
# public.no_contact_pii_v2; pii-db-check.sql), and check_pii_regex_parity.py enforces it.
# YED-392 rework: the separator class is [\s.\-‐-―−·・/] (Unicode hyphens and dashes, minus, middle dots, slash)
# so no upstream dash list is needed; the paren and middle separators are optional, as in (555)123-0100 and
# 555-1230100; new alternatives cover the UK mobile 07700 900123, the FR 06 12 34 56 78, wa.me/<digits> and tel:.
#
# EMAIL_RE (YED-324 rework): a negated-delimiter form, so every script's local part and IDN domain matches without
# enumerating scripts: Vietnamese, Armenian, Thai and Cyrillic all match; `sold 10@3.50`, `x.com/@handle` and
# `a@b.c1` do not. The TLD is 2+ ASCII letters or 2+ non-ASCII characters. Quotes are written \x22 \x27 so the
# literal stays one r"..." string for the parity checker; Python re and Postgres ARE read the same escapes, and
# `\s` inside a bracket is legal in both. The leading lookbehind (start at a delimiter or the string start) does
# not change WHICH strings match: a match inside a run of non-delimiters extends back to the run's start. It
# stops Python re from retrying every position of a long run: without it, 100k chars of 'a' took 17.7s (ReDoS).
EMAIL_RE = re.compile(r"(?<![^\s@<>()\[\]{}\x22\x27,;:/\\])[^\s@<>()\[\]{}\x22\x27,;:/\\]+@[^\s@<>()\[\]{}\x22\x27,;:/\\]+\.(?:[A-Za-z]{2,}|[^\x01-\x7f]{2,})")
PHONE_RE = re.compile(
    r"(?<![\w.+-])(?:1[\s.\-\u2010-\u2015\u2212\u00B7\u30FB/])?(?:\+\d{1,3}[\s.\-\u2010-\u2015\u2212\u00B7\u30FB/]?)?(?:\(\d{3}\)[\s.\-\u2010-\u2015\u2212\u00B7\u30FB/]?|\d{3}[\s.\-\u2010-\u2015\u2212\u00B7\u30FB/])\d{3}[\s.\-\u2010-\u2015\u2212\u00B7\u30FB/]?\d{4}(?![\w])"   # 555-123-4567, (555)123-0100, 555-1230100
    r"|(?<![\w.])\+\d{10,15}(?![\w])"                                                          # +15551234567 — E.164 compact
    r"|(?<![\w.+-])\+(?=\d(?:(?:[\s.\-\u2010-\u2015\u2212\u00B7\u30FB/]?\(0\))?[\s.\-\u2010-\u2015\u2212\u00B7\u30FB/]?\d){6,14}(?![\s.\-\u2010-\u2015\u2212\u00B7\u30FB/]?\d))"   # +44 20 7946 0958 — intl, YED-309
    r"\d{1,3}(?:[\s.\-\u2010-\u2015\u2212\u00B7\u30FB/]?\(0\)[\s.\-\u2010-\u2015\u2212\u00B7\u30FB/]?|[\s.\-\u2010-\u2015\u2212\u00B7\u30FB/])\d{1,8}(?:[\s.\-\u2010-\u2015\u2212\u00B7\u30FB/]\d{1,8}){1,4}(?![\w]|[\s.\-\u2010-\u2015\u2212\u00B7\u30FB/]\d)"   # ...incl. +44 (0)20 7946 0958
    r"|(?<![\w.+-])07\d{3}[\s.\-\u2010-\u2015\u2212\u00B7\u30FB/]\d{6}(?![\w]|[\s.\-\u2010-\u2015\u2212\u00B7\u30FB/]\d)"   # UK mobile 07700 900123
    r"|(?<![\w.+-])0[1-9](?:[\s.\-\u2010-\u2015\u2212\u00B7\u30FB/]\d{2}){4}(?![\w]|[\s.\-\u2010-\u2015\u2212\u00B7\u30FB/]\d)"   # FR 06 12 34 56 78
    r"|[Ww][Aa]\.[Mm][Ee]/\+?\d{7,15}(?!\d)"                                                    # wa.me/15551230100
    r"|(?<![\w])[Tt][Ee][Ll]:\+?[\s.\-\u2010-\u2015\u2212\u00B7\u30FB/()]{0,2}\d(?:[\s.\-\u2010-\u2015\u2212\u00B7\u30FB/()]{0,2}\d){6,14}"   # tel:+1-555-123-0100 (parens balanced: pii_guard_watch counts them)
)
# Bot / no-reply addresses are not personal data (git trailers surface them in generated artifacts).
EMAIL_ALLOWLIST_RE = re.compile(r"^(?:noreply|no-reply|donotreply)@|@users\.noreply\.github\.com$", re.I)


# ---------------------------------------------------------------------------
# Refusal telemetry (YED-320, measuring the YED-319 decision). Best effort and never in the way: the
# record is built and written inside try/except, then PIIViolation raises with the same message as
# before. NEVER the value: regex rules record only a shape (digit -> 9, letter -> a, <=40 chars) and
# two booleans computed in memory (prose_hint, asset_code); `table` and the top-level column are
# recorded only when allowlisted, every nested key becomes `*` (list indices kept), else `<unlisted>`.
# Single-threaded like req(): _BATCH, _OK_ROWS and _COUNT_OK are plain module state.
# ---------------------------------------------------------------------------
TELEMETRY_PATH = os.path.join(ROOT, ".claude", ".state", "pii-refusals.jsonl")
OK_SAMPLE_EVERY = 50             # every Nth clean row req() sends records {"rule":"ok_sample","scan_ms",…} (F6)
_BATCH = 1                       # rows in the body being guarded; guard_body sets it, a direct guard() call is 1
_OK_ROWS = 0
_COUNT_OK = False                # True only while req() guards the body it is about to send
_TELEMETRY_ON = True
# Classifiers for the watcher's precision triggers (pii_guard_watch.py builds its SQL from these lists).
PROSE_UNITS = ("usd", "eur", "gbp", "k", "m", "bn", "b", "x", "pp", "bps", "pts", "percent", "pct", "ms", "sec",
               "gb", "mb", "tb", "km", "kg", "users", "people", "customers")
PROSE_WORDS = ("revenue", "growth", "grew", "delta", "up", "down", "shares", "users", "arr", "mrr", "yoy", "qoq",
               "increase", "decrease", "rose", "fell", "gain", "loss")
_PROSE_AFTER_RE = re.compile(r"[%$\u20ac\u00a3\u00a5]|\b(?:" + "|".join(PROSE_UNITS) + r")\b", re.I)
_PROSE_BEFORE_RE = re.compile(r"\b(?:" + "|".join(PROSE_WORDS) + r")\b", re.I)
_ALL_THREES_RE = re.compile(r"\+\d{1,3}(?:[\s.]\d{3})+")
EMAIL_ASSET_CODE_RE = re.compile(r"\.(png|jpe?g|gif|svg|webp|ico|css|js|mjs|ts|tsx|py|rb|go|json|ya?ml|toml|md|pdf"
                                 r"|mp4|mov|zip|lock)$|@[0-9]+x\.|@[0-9]+(\.[0-9]+)+|^git@"
                                 r"|@(example|test|domain|email)\.(com|org|net)$", re.I)


def telemetry(enabled: bool = True) -> None:
    """Switch refusal telemetry for this process (selftests and dry runs: telemetry(False)).
    SPINE_TELEMETRY=off in the environment switches it off as well. Never affects the guard."""
    global _TELEMETRY_ON
    _TELEMETRY_ON = bool(enabled)


def _telemetry_on() -> bool:
    return _TELEMETRY_ON and os.environ.get("SPINE_TELEMETRY", "").strip().lower() not in ("off", "0", "false", "no")


def _label_table(table: str) -> str:
    return table if table in ALLOW else "<unlisted>"


def _label_col(table: str, col) -> str:
    """A top-level column name is recorded only from the fixed vocabularies (ALLOW / FORBIDDEN_COLUMNS)."""
    c = str(col).lower()
    return c if c in ALLOW.get(table, ()) or c in FORBIDDEN_COLUMNS else "<unlisted>"
_PHONE_ALTS: tuple[str, list] | None = None   # (pattern, compiled alternatives): labelling only, never matching


def split_alternatives(pattern: str) -> list[str]:
    """Split a regex source on its TOP-LEVEL `|` (paren depth 0, outside [...], unescaped). The parts
    joined with `|` are the pattern exactly; the selftest pins that, so labels can never drift."""
    parts, depth, in_class, start, i = [], 0, False, 0, 0
    while i < len(pattern):
        c = pattern[i]
        if c == "\\":
            i += 2
            continue
        if in_class:
            in_class = c != "]"
        elif c == "[":
            in_class = True
            i += 2 if pattern[i + 1:i + 3] == "^]" else 1 if pattern[i + 1:i + 2] == "]" else 0  # leading ] is literal
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        elif c == "|" and depth == 0:
            parts.append(pattern[start:i])
            start = i + 1
        i += 1
    parts.append(pattern[start:])
    return parts


def _phone_rule(s: str, start: int, pattern: str | None = None) -> str:
    """Which PHONE_RE alternative matched at `start`: the first one that matches there (re's own order)."""
    global _PHONE_ALTS
    pattern = pattern or PHONE_RE.pattern
    if _PHONE_ALTS is None or _PHONE_ALTS[0] != pattern:
        _PHONE_ALTS = (pattern, [re.compile(p) for p in split_alternatives(pattern)])
    for i, alt in enumerate(_PHONE_ALTS[1], 1):
        if alt.match(s, start):
            return f"phone_alt{i}"
    return "phone_unlabelled"


def _shape(s: str) -> str:
    return "".join("9" if c.isdigit() else "a" if c.isalpha() else c for c in s)[:40]


def _record(rec: dict) -> None:
    try:
        if not _telemetry_on():
            return
        os.makedirs(os.path.dirname(TELEMETRY_PATH), exist_ok=True)
        with open(TELEMETRY_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, sort_keys=True) + "\n")
    except Exception:
        pass                         # telemetry never blocks, weakens or replaces a refusal


def _prose_hint(text: str, span) -> bool:
    """Numeric-prose context of a phone match (the watcher's F1 classifier), computed in memory."""
    hit = text[span[0]:span[1]]
    return bool(_PROSE_AFTER_RE.search(text[span[1]:span[1] + 12])
                or _PROSE_BEFORE_RE.search(text[max(0, span[0] - 20):span[0]])
                or _ALL_THREES_RE.fullmatch(hit))


def _refuse(rule: str, table: str, path: str, msg: str, *, text: str | None = None, span=None, t0=None):
    """Record one refusal (best effort), then raise PIIViolation(msg), the exact exception as before.
    `path` arrives already masked (see _label_col / _walk_masked)."""
    try:
        if _telemetry_on():
            argv = getattr(sys, "argv", None) or [""]
            rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "table": _label_table(table),
                   "rule": rule, "path": path, "batch_size": _BATCH, "caller": os.path.basename(argv[0] or "")}
            if text is not None and span is not None:
                hit = text[span[0]:span[1]]
                if rule == "phone":
                    rec["rule"] = _phone_rule(text, span[0])
                    rec["prose_hint"] = _prose_hint(text, span)
                else:
                    rec["asset_code"] = bool(EMAIL_ASSET_CODE_RE.search(hit))
                rec["shape"] = _shape(hit)
            if t0 is not None:
                rec["scan_ms"] = round((time.perf_counter() - t0) * 1000, 3)
            _record(rec)
    except Exception:
        pass
    raise PIIViolation(msg)


# ---------------------------------------------------------------------------
# Tier-0 backstop: the inbox denylist (skip-list). Parsed from the human-readable markdown so the
# boundary stays a single, auditable file. Exact domains, subdomain suffixes, and `*` globs.
# ---------------------------------------------------------------------------
def load_denylist(path: str = DENYLIST_PATH) -> tuple[set[str], list[str]]:
    """(domains, globs) for the tier-0 backstop. Delegates to inbox_boundary — the ONE parser of
    inbox-denylist.md (YED-161) — and falls back to the inline parser only if that module is absent."""
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from inbox_boundary import load_denylist as _full
        d = _full(path)
        return set(d.domains), list(d.globs)
    except ImportError:
        pass
    exact: set[str] = set()
    globs: list[str] = []
    if not os.path.exists(path):
        return exact, globs
    text = open(path, encoding="utf-8").read()
    for tok in re.findall(r"`([^`\n]+)`", text):
        t = tok.strip().lower()
        if " " in t or "@" in t or "." not in t and "*" not in t:
            continue                      # prose, exact senders, or bare words like `docusign`
        if "*" in t:
            globs.append(t if "." in t or t.startswith("*") else t)
        else:
            exact.add(t.lstrip("."))
    return exact, globs


def domain_denylisted(host: str, deny: tuple[set[str], list[str]] | None = None) -> bool:
    if not host:
        return False
    host = host.lower().strip()
    exact, globs = deny if deny is not None else load_denylist()
    if host in exact or any(host.endswith("." + d) for d in exact):
        return True
    return any(fnmatch.fnmatch(host, g) for g in globs)


# ---------------------------------------------------------------------------
# The guard
# ---------------------------------------------------------------------------
def _scanned_scalar(value):
    """The string a non-dict, non-list value is scanned as: strings as-is, integers of 10+ digits as their digits
    (a phone stored as a JSON number), everything else None."""
    if isinstance(value, str):
        return value
    if isinstance(value, int) and not isinstance(value, bool) and abs(value) >= 10 ** 9:
        return str(value)
    return None


def _walk(value, path=""):
    """Yield (path, string) for every string inside a nested dict/list/scalar: string values, 10+ digit integers,
    and nested dict keys (a contact can be a key). A key yields at `<path>.<key>` so its text never lands in a
    refusal message."""
    s = _scanned_scalar(value)
    if s is not None:
        yield path, s
    elif isinstance(value, dict):
        for k, v in value.items():
            if path:
                yield f"{path}.<key>", str(k)
            yield from _walk(v, f"{path}.{k}" if path else str(k))
    elif isinstance(value, (list, tuple)):
        for i, v in enumerate(value):
            yield from _walk(v, f"{path}[{i}]")


def _walk_masked(value, path: str, masked: str):
    """_walk with a telemetry-safe twin path: same traversal and the same `path` as _walk(row) yields,
    plus `masked`, where every dict key below the top-level column is `*` and list indices are kept."""
    s = _scanned_scalar(value)
    if s is not None:
        yield path, masked, s
    elif isinstance(value, dict):
        for k, v in value.items():
            yield f"{path}.<key>", f"{masked}.*", str(k)
            yield from _walk_masked(v, f"{path}.{k}", f"{masked}.*")
    elif isinstance(value, (list, tuple)):
        for i, v in enumerate(value):
            yield from _walk_masked(v, f"{path}[{i}]", f"{masked}[{i}]")


# YED-392 (reworked): the normalized second layer. Two contracts, each tested alone against
# fixtures/pii_probe_corpus.jsonl (check_pii_corpus.py):
#   L3 form (shared with the DB, migration 0025 no_contact_pii_v2): pii_normalize.l3_form = default-ignorables
#     stripped, NFKC, UTS-46 dots, the closed set of '@' spellings. EMAIL_RE / PHONE_RE run on it.
#   Full form (Python only): pii_normalize.normalize = L3 plus general entity / percent decoding and the
#     obfuscation word forms. EMAIL_RE / PHONE_RE run on it, and a bare 10+ digit run outside URLs / ids refuses.
# The bare-digit rule skips a field ONLY when (table, path) is declared in DECLARED_IDS AND the value fully matches
# the declared shape: a declared sha256 holding 5551230100 still refuses, and an undeclared wa_id / phone_id /
# cell_ref / *url* is scanned like prose. Seeded from the 2026-11-18 read-only shadow scan (claim.source_key,
# claim.claim_key, event.metadata.ats_key, documents.sha256 refused 3,040 real rows without an exemption) plus the
# id and timestamp columns. Paths drop list indices; `*` in a path is fnmatch (it spans dots). Declarations only
# ever relax the Python-only bare-digit rule; EMAIL_RE / PHONE_RE still run on every declared field.
ID_SHAPES = {
    "uuid": re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}|[0-9a-fA-F]{32}"),
    "sha256": re.compile(r"[0-9a-f]{64}"),
    # Unix seconds or ms between 2001-09-09 and 2033-05-18: a leading 1, which no NANP area code has.
    "epoch": re.compile(r"1\d{9}(?:\d{3})?"),
    "url": re.compile(r"https?://[^\s<>\x22\x27]+"),
    # role-radar's natural key {ats_vendor}:{ats_job_id} (substrate.role_manifest enforces the vendor list).
    "ats_key": re.compile(r"(?:greenhouse|ashby|lever|workable):[A-Za-z0-9-]{1,64}"),
}
DECLARED_IDS = {
    ("claim", "source_key"): "sha256",
    ("claim", "claim_key"): "sha256",
    ("claim", "judge_prompt_hash"): "sha256",          # YED-451 (#391) judge record
    ("judge_audit", "judge_prompt_hash"): "sha256",    # YED-430, same hash
    ("doc_claims", "claim_key"): "sha256",
    ("doc_claims", "document_sha256"): "sha256",
    ("documents", "sha256"): "sha256",
    ("feed_items", "source_key"): "sha256",          # canonical-URL sha256 (YED-628): hex can carry 10+ digit runs
    ("event", "metadata.ats_key"): "ats_key",
    ("*", "id"): "uuid",
    ("*", "*_id"): "uuid",
    ("*", "url"): "url",
    ("*", "*_url"): "url",
    ("*", "*_at"): "epoch",
    ("*", "*_ts"): "epoch",
    ("*", "*.ts"): "epoch",
}


def _declared_id(table: str, path: str, s: str) -> bool:
    """True when (table, path) is declared AND s has a declared shape for it."""
    p = re.sub(r"\[\d+\]", "", path)
    return any(t in (table, "*") and fnmatch.fnmatchcase(p, pat) and ID_SHAPES[shape].fullmatch(s)
               for (t, pat), shape in DECLARED_IDS.items())


def _scan_normalized(table: str, path: str, masked: str, s: str, t0) -> None:
    # pii_normalize imports EMAIL_RE / PHONE_RE from this module, so it is imported lazily (a top-level import is
    # circular). Any import failure refuses as PIIViolation, so it fails closed AND reaches telemetry.
    try:
        import pii_normalize                # sys.path already holds this directory
    except Exception:
        _refuse("normalizer_unavailable", table, masked,
                f"{table}.{path}: the normalized PII layer (pii_normalize) failed to import · ADR-9 fails closed · "
                f"fix: restore .claude/scripts/pii_normalize.py", t0=t0)
    n = s
    for n in (pii_normalize.l3_form(s), pii_normalize.normalize(s)):
        if n == s:                          # the raw layer already read an unchanged copy
            continue
        for m in EMAIL_RE.finditer(n):
            if not EMAIL_ALLOWLIST_RE.search(m.group(0)):
                _refuse("email_normalized", table, masked,
                        f"{table}.{path} contains an obfuscated email address (it decodes to one) · ADR-9 tier 2: "
                        f"contact PII never enters the spine · fix: drop it from the producer",
                        text=n, span=m.span(), t0=t0)
        m = PHONE_RE.search(n)
        if m:
            _refuse("phone_normalized", table, masked,
                    f"{table}.{path} contains an obfuscated phone number (it decodes to one) · ADR-9 tier 2: "
                    f"contact PII never enters the spine · fix: drop it from the producer",
                    text=n, span=m.span(), t0=t0)
    if not _declared_id(table, path, s):    # n is now the full Python copy
        spans = pii_normalize._bare_digit_spans(n)
        if spans:
            _refuse("bare_digits", table, masked,
                    f"{table}.{path} contains a bare 10+ digit run outside a URL or id (a separator-less phone "
                    f"number) · ADR-9 tier 2 · fix: drop it, or declare the identifier in spine_client.DECLARED_IDS",
                    text=n, span=spans[0], t0=t0)


def _scan_pii(row: dict, table: str) -> None:
    global _OK_ROWS
    t0 = time.perf_counter()
    for col, value in row.items():          # == _walk(row): a top-level key's path is str(key)
        for path, masked, s in _walk_masked(value, str(col), _label_col(table, col)):
            for m in EMAIL_RE.finditer(s):
                if not EMAIL_ALLOWLIST_RE.search(m.group(0)):
                    _refuse("email", table, masked,
                            f"{table}.{path} contains an email address · ADR-9 tier 2: contact PII never enters "
                            f"the spine · fix: drop it from the producer (contact detail belongs in HubSpot)",
                            text=s, span=m.span(), t0=t0)
            m = PHONE_RE.search(s)
            if m:
                _refuse("phone", table, masked,
                        f"{table}.{path} contains a phone number · ADR-9 tier 2: contact PII never enters the "
                        f"spine · fix: drop it from the producer (contact detail belongs in HubSpot)",
                        text=s, span=m.span(), t0=t0)
            _scan_normalized(table, path, masked, s, t0)
    if _COUNT_OK:                           # only rows req() is about to send count as writes
        try:
            _OK_ROWS += 1
            if _OK_ROWS % OK_SAMPLE_EVERY == 0:
                _record({"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "rule": "ok_sample",
                         "table": _label_table(table), "scan_ms": round((time.perf_counter() - t0) * 1000, 3)})
        except Exception:
            pass                            # a clean row is never blocked by telemetry


def _audit_rule(table: str, row: dict) -> None:
    """What the evidence logs accept. Values the DB would fill in by itself must be said out loud."""
    if table == "claim_label" and not row.get("labeler"):
        _refuse("claim_label_labeler", table, _label_col(table, "labeler"),
                "claim_label needs an explicit labeler · the DB default is 'alex', so a label that leaves it out would "
                "read as Alex's · fix: name who labelled")
    if table != "judge_audit":
        return
    if row.get("part") != "b":
        _refuse("judge_audit_part", table, _label_col(table, "part"),
                "judge_audit takes only part 'b' rows (the score from Alex's blind labels) · a part 'a' row would let "
                "the judge's pipeline certify itself (ADR-15) · fix: open part a with its own writer, reviewed then")
    limit = row.get("threshold")
    if isinstance(limit, bool) or not isinstance(limit, (int, float)) or not 0 <= limit <= PART_B_MAX:
        _refuse("judge_audit_threshold", table, _label_col(table, "threshold"),
                f"judge_audit part b needs a threshold of at most {PART_B_MAX} (ADR-15 d4b) · a looser one passes any judge")


def _insert_only(method: str, path: str, prefer: str | None) -> None:
    """Refuse anything but a plain insert on the evidence logs: PATCH, PUT, DELETE, an upsert, or any query string."""
    table, _, query = path.strip("/").partition("?")
    table = urllib.parse.unquote(table).strip("/").lower()
    if method == "GET" or table not in INSERT_ONLY:
        return
    if method != "POST" or query or "merge-duplicates" in (prefer or "").lower():
        _refuse("insert_only", table, "",
                f"{table} is insert-only: {method}{' with a filter' if query else ''} refused · an edit could turn a "
                f"failed audit into a pass · fix: add a new row instead")


def guard(table: str, row: dict, *, op: str = "insert") -> dict:
    """Validate one row for `table`. Returns the row unchanged or raises PIIViolation."""
    table = table.strip("/").split("?")[0]
    if not isinstance(row, dict):
        _refuse("body_type", table, "", f"{table}: body must be a JSON object per row · got {type(row).__name__}")
    if table not in ALLOW:
        _refuse("no_allowlist", table, "",
                f"{table}: no ADR-9 allowlist for this table (fail-closed) · fix: add its columns to "
                f"spine_client.ALLOW after checking the schema for PII")
    for col, val in row.items():
        c = col.lower()
        if val is None:
            continue                       # nulling any column is always permitted
        if c in FORBIDDEN_COLUMNS:
            _refuse("forbidden_column", table, _label_col(table, col),
                    f"{table}.{col} is a contact-PII column · ADR-9 tier 2: email/phone never enter the "
                    f"spine · fix: remove the field; store contact detail in HubSpot")
        if c not in ALLOW[table]:
            _refuse("not_allowlisted", table, _label_col(table, col),
                    f"{table}.{col} is not an allowlisted column for {op} · ADR-9: only known professional "
                    f"fields may be set · fix: use an allowlisted column or extend ALLOW[{table!r}] deliberately")
    _audit_rule(table, row)
    _scan_pii(row, table)
    src = str(row.get("source") or "")
    if src.startswith("inbox_miner"):
        # YED-324 item 2: a missing denylist used to load as empty sets, so every inbox row passed tier 0 unchecked.
        if not os.path.exists(DENYLIST_PATH):
            _refuse("inbox_denylist_missing", table, _label_col(table, "source"),
                    f"{table}: an inbox_miner row needs .claude/references/inbox-denylist.md, which is missing · "
                    f"ADR-9 tier 0 fails closed · fix: restore the denylist (gitignored: copy or symlink it from "
                    f"the main checkout), then re-run")
        deny = load_denylist(DENYLIST_PATH)
        meta = row.get("metadata") or {}
        for key in ("sender_domain", "from_domain", "domain"):
            host = meta.get(key) if isinstance(meta, dict) else None
            if host and domain_denylisted(str(host), deny):
                _refuse("inbox_denylist", table, f"metadata.{key}",
                        f"{table}.metadata.{key}={host!r} is on inbox-denylist.md · ADR-9 tier 0: never "
                        f"enters · fix: the scan should have skipped this thread (YED-161)")
    return row


def guard_body(path: str, body) -> None:
    """Guard a request body for a write to `path` (table or table?filter). Lists = batch of rows."""
    table = path.strip("/").split("?")[0]
    if re.fullmatch(r"rpc/\w+", table):      # a function name only: `rpc/../<table>` is a table write, so it is guarded
        return
    global _BATCH
    rows = body if isinstance(body, list) else [body]
    _BATCH = len(rows)
    try:
        for r in rows:
            guard(table, r)
    finally:
        _BATCH = 1


# ---------------------------------------------------------------------------
# HTTP — the shape every writer used, preserved.
# ---------------------------------------------------------------------------
_KEY: str | None = None


def load_key(env_path: str = ENV) -> str:
    global _KEY
    if _KEY:
        return _KEY
    k = os.environ.get("SUPABASE_API_KEY")
    if not k and os.path.exists(env_path):
        with open(env_path) as f:
            for line in f:
                if line.startswith("SUPABASE_API_KEY="):
                    k = line.split("=", 1)[1].strip().strip('"').strip("'")
                    break
    if not k:
        sys.exit("FATAL: SUPABASE_API_KEY not in .env — refusing to proceed (no silent no-op).")
    _KEY = k
    return k


def q(v) -> str:
    """URL-encode a filter value (PostgREST)."""
    return urllib.parse.quote(str(v), safe="")


# Transient-failure retry (YED-205 acceptance run, 2026-09-27). A stage-research run is ~250 sequential
# REST calls; one multi-second network stall anywhere used to kill the whole run (3 of 4 attempts on the
# Shortlist run died on a single `urlopen ... timed out`). Only requests that are safe to repeat are
# retried: a plain-insert POST that timed out may already have landed, so it still fails loud.
REQ_RETRIES = 3                  # total attempts
REQ_BACKOFF = (1.0, 3.0)         # seconds before attempt 2, 3
# ssl.SSLError is a plain OSError (not a ConnectionError): without it a TLS drop on a reused socket escaped as a raw
# traceback (judge, 2026-09-27). urllib used to wrap these into URLError for us; http.client does not.
_TRANSIENT = (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException, ssl.SSLError)

# Persistent connection (YED-149 diagnosis, 2026-09-27, measured): ~10% of FRESH TCP connects from Alex's network
# hang on the SYN — to every host, not just Supabase — and each hang cost the full 30s timeout. One urllib connection
# per call turned a 200-role dry run (455 calls) into ~24 min, 93% of it stalls; over one reused connection the same
# calls took 65s with 0 stalls. So retry-safe calls (GET / set-PATCH / upsert) reuse ONE keep-alive connection, and a
# dropped one is closed and rebuilt by the retry loop. A NON-retryable call (plain insert, /rpc/) always gets its own
# fresh connection, exactly as before: if a reused socket died mid-send we could not know whether the insert landed.
CONNECT_TIMEOUT = 10             # a stalled SYN now costs 10s once, not 30s per call
# Single-threaded by design: every caller is a sequential CLI loop in the parent thread (fan-out never writes).
# _CONN is shared module state with no lock — do not call req() from threads without adding one.


class NotSent(ConnectionError):
    """The connection never opened, so not one byte of the request left this machine. Retrying is safe for ANY
    method, including a plain insert: nothing can have landed (first live backfill died on exactly this, 2026-09-27)."""
_CONN: http.client.HTTPSConnection | None = None


def _drop_conn() -> None:
    global _CONN
    if _CONN is not None:
        try:
            _CONN.close()
        except Exception:
            pass
    _CONN = None


def _send(method: str, path: str, data, headers: dict, timeout: int, reuse: bool) -> tuple[int, str]:
    """One HTTP exchange -> (status, body text). Every connect-time failure is raised as NotSent; a failure after
    connect raises the underlying _TRANSIENT error (or a non-transient one, which req() does not retry).
    The only socket code in this file; the retry selftest stubs it, the lifecycle selftest drives it with a fake
    HTTPSConnection."""
    global _CONN
    host = f"{REF}.supabase.co"

    def _open():
        c = http.client.HTTPSConnection(host, 443, timeout=min(timeout, CONNECT_TIMEOUT))
        try:
            c.connect()
        except OSError as e:     # ANY connect failure — SYN stall, DNS (gaierror), TLS handshake, no route — sent nothing
            c.close()
            raise NotSent(f"connect failed before sending: {type(e).__name__}: {e}") from e
        return c

    def _exchange(c):
        c.sock.settimeout(timeout)
        c.request(method, "/rest/v1" + path, body=data, headers=headers)
        resp = c.getresponse()
        return resp.status, resp.read().decode()

    if not reuse:
        conn = _open()
        try:
            return _exchange(conn)
        finally:
            conn.close()
    # YED-464: http.client sets sock to None when the server ends a keep-alive (Connection: close, idle reap), and
    # `conn.sock.settimeout` then raised AttributeError, which req() does not retry. Nothing has been sent on a
    # socketless connection, so it is reopened for any method.
    if _CONN is not None and getattr(_CONN, "sock", None) is None:
        _drop_conn()
    reused = _CONN is not None
    if not reused:
        _CONN = _open()
    try:
        return _exchange(_CONN)
    except Exception as e:
        _drop_conn()
        # A reused socket the peer already closed fails as a ConnectionError. Bytes may have left, so only a GET is
        # reopened and re-sent here, once; PATCH / upsert fall back to req()'s retry policy, unchanged.
        if not (reused and method == "GET" and isinstance(e, ConnectionError)):
            raise
    _CONN = _open()
    try:
        return _exchange(_CONN)
    except Exception:
        _drop_conn()
        raise


def _retryable(method: str, path: str, prefer: str | None) -> bool:
    """Idempotent-by-construction only: GET, PATCH (set-to-value), and upsert POSTs (`resolution=` in Prefer).
    /rpc/ is excluded — an rpc may write. Everything else repeats nothing."""
    if path.startswith("/rpc/"):
        return False
    if method in ("GET", "PATCH"):
        return True
    return method == "POST" and "resolution=" in (prefer or "")


def req(method: str, path: str, body=None, prefer: str | None = None, *, timeout: int = 30,
        raise_on_error: bool = False, extra_headers: dict | None = None):
    """(status, parsed_json_or_text). Every POST/PATCH/PUT body is guarded (except /rpc/ paths).
    There is deliberately NO parameter that disables the guard — judge finding 2026-09-13."""
    global _COUNT_OK
    method = method.upper()
    sent_prefer = " ".join([prefer or ""] + [str(v) for k, v in (extra_headers or {}).items() if k.lower() == "prefer"])
    _insert_only(method, path, sent_prefer)
    if method in ("POST", "PATCH", "PUT") and body is not None:
        _COUNT_OK = True                 # telemetry only: the rows about to be sent are the "writes" (F6)
        try:
            guard_body(path, body)
        finally:
            _COUNT_OK = False
    key = load_key()
    headers = {"apikey": key, "Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    if prefer:
        headers["Prefer"] = prefer
    if extra_headers:
        headers.update(extra_headers)
    data = json.dumps(body).encode() if body is not None else None
    retryable = _retryable(method, path, prefer)
    attempts = REQ_RETRIES           # a non-retryable call still retries a NotSent failure (see NotSent), nothing else
    for attempt in range(1, attempts + 1):
        try:
            code, txt = _send(method, path, data, headers, timeout, reuse=retryable)
            if code >= 400:                            # a real HTTP answer: never retried
                if raise_on_error:
                    raise RuntimeError(f"Supabase {method} {path} -> {code}: {txt[:500]}")
                return code, txt
            return code, (json.loads(txt) if txt else None)
        except _TRANSIENT as e:                        # no answer at all: stall / reset / dropped socket
            # A non-retryable call may have landed unless nothing was sent: fail loud on the first stall, as before.
            giving_up = attempt >= attempts or (not retryable and not isinstance(e, NotSent))
            if giving_up:
                sys.stderr.write(f"req: gave up after {attempt} attempt(s) on {method} {path[:90]} — {type(e).__name__}: "
                                 f"{str(e)[:120]}. Nothing after this call ran; a re-run is idempotent (upserts "
                                 f"and GETs), and the skipped graph write is reported in the run summary.\n")
                raise
            wait = REQ_BACKOFF[min(attempt, len(REQ_BACKOFF)) - 1]
            sys.stderr.write(f"req: transient {type(e).__name__} ({str(e)[:80]}) on {method} {path[:90]} — "
                             f"retry {attempt}/{attempts - 1} in {wait:g}s\n")
            time.sleep(wait)


def write(table: str, rows, prefer: str | None = "return=representation", *, patch_filter: str | None = None,
          dry_run: bool = False, **kw):
    """Guarded write. POST /table by default; PATCH /table?patch_filter when given."""
    path = f"/{table.strip('/')}" + (f"?{patch_filter}" if patch_filter else "")
    _insert_only("PATCH" if patch_filter else "POST", path, prefer)
    guard_body(path, rows)
    if dry_run:
        return 0, {"dry_run": True, "path": path, "rows": rows if isinstance(rows, list) else [rows]}
    return req("PATCH" if patch_filter else "POST", path, rows, prefer=prefer, **kw)  # guards again: pure + cheap


# ---------------------------------------------------------------------------
# AC2 — repo check: no other Supabase client may exist. YED-595 replaced the regex writer scan (it recognised
# write SHAPES and kept missing them) with spine_boundary.py: a deny-by-default allowlist of the tracked code
# files allowed to reach Supabase, each one T2. `--check-writers` below runs it, so the invariant's command holds.
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Self-test — the living acceptance layer (AC1). Positive AND negative cases.
# ---------------------------------------------------------------------------
# A local 3-alternative fixture: PR #277's PHONE_RE (YED-309), so labelling is proven against the shape
# the guard is about to carry as well as the 2-alternative one on main. Selftest-only; matches nothing live.
_FIXTURE_3ALT = (
    r"(?<![\w.+-])(?:1[\s.-])?(?:\+\d{1,3}[\s.-]?)?(?:\(\d{3}\)|\d{3})[\s.-]\d{3}[\s.-]\d{4}(?![\w])"
    r"|(?<![\w.])\+\d{10,15}(?![\w])"
    r"|(?<![\w.+-])\+(?=\d(?:(?:[\s.-]?\(0\))?[\s.-]?\d){6,14}(?![\s.-]?\d))"
    r"\d{1,3}(?:[\s.-]?\(0\)[\s.-]?|[\s.-])\d{1,8}(?:[\s.-]\d{1,8}){1,4}(?![\w]|[\s.-]\d)"
)


def selftest() -> bool:
    deny = ({"bank.example", "irs.gov"}, ["*.gov", "myhealth*"])
    import tempfile
    g = globals()
    # Every refusal below would append to the real telemetry file: point it at a scratch file instead.
    real_tel, g["TELEMETRY_PATH"] = g["TELEMETRY_PATH"], os.path.join(tempfile.mkdtemp(prefix="spine_selftest_"), "t.jsonl")
    saved_switch = (g["_TELEMETRY_ON"], os.environ.pop("SPINE_TELEMETRY", None))   # telemetry cases need it on
    telemetry(True)
    cases: list[tuple[str, callable, bool]] = []  # (name, thunk, expect_violation)

    def add(name, fn, expect):
        cases.append((name, fn, expect))

    add("person.email set → refuse", lambda: guard("person", {"name": "A", "email": "a@b.com"}), True)
    add("person.phone set → refuse", lambda: guard("person", {"name": "A", "phone": "555-123-4567"}), True)
    add("person.bio containing email → refuse",
        lambda: guard("person", {"name": "A", "bio": "reach me at jane@example.com"}), True)
    # YED-392 / YED-324: obfuscated and non-ASCII contacts (the normalized layer + Unicode-aware EMAIL_RE).
    # Fictional addresses (example.com / .test / пример.рф) and reserved 555-01xx numbers only.
    def _ct(v, **extra):
        return lambda: guard("claim", {"claim_text": v, **extra})
    for v in ("reach dana [at] example [dot] com", "dana (at) example (dot) com", "DANA AT EXAMPLE DOT COM",
              "dana ＠ example.com", "dana＠example.com", "dana&#64;example.com", "dana%40example.com",
              "da\u200bna@exa\u200bmple.com", "иван@пример.рф", "ivan@пример.рф", "иван.петров@example.com",
              "call 555‑123‑0100", "call 555–123–0100", "call 555—123—0100", "call 555−123−0100",
              "call ５５５-１２３-０１００", "call 5551230100", "call +1 555 123 0100", "ref 15551230100 now"):
        add(f"claim.claim_text {v!r} → refuse", _ct(v), True)
    add("claim.metadata nested [at]/[dot] email → refuse",
        lambda: guard("claim", {"claim_text": "x", "metadata": {"note": "jo [at] fakeco [dot] test"}}), True)
    add("claim.metadata bare 10 digits in a prose key → refuse",
        lambda: guard("claim", {"claim_text": "x", "metadata": {"note": "ring 2125550100"}}), True)
    for v in ("raised $5M in 2026, 3x growth", "Q3 2026: 1,200,000 users", "see https://x.com/a/status/1856212345678901234",
              "https://fakeco.test/p/12345678901", "end. Next sentence", "meet at noon", "ARR grew 40% to $120M",
              "id aaaaaaaa000000000000000000000001", "2026-11-04 12:30:45", "Cyrillic name Иван Петров, CEO",
              "x.com/@handle and https://x.com/@handle", "build 1-2-3", "noreply@github.com", "Москва, 2026"):
        add(f"claim.claim_text {v!r} → allow", _ct(v), False)
    # DECLARED_IDS: a field skips the bare-digit rule only when declared AND shaped as declared (YED-392 rework).
    _sha = "0123456789012345678901234567890123456789012345678901234567890abc"
    add("claim.source_key / claim_key sha256 with digit runs → allow (declared sha256)",
        lambda: guard("claim", {"claim_text": "x", "claim_key": _sha, "source_key": _sha}), False)
    add("claim.judge_prompt_hash sha256 with a 10+ digit run → allow (declared sha256, #391 judge record)",
        lambda: guard("claim", {"judge_prompt_hash": _sha}, op="update"), False)
    add("documents.sha256 with digit runs → allow (declared sha256)",
        lambda: guard("documents", {"title": "t", "sha256": _sha}), False)
    add("event.metadata.ats_key greenhouse:4012345678 → allow (declared ats_key)",
        lambda: guard("event", {"title": "t", "kind": "market", "metadata": {"ats_key": "greenhouse:4012345678"}}), False)
    add("claim.metadata.fetched_ts epoch → allow (declared *_ts epoch)",
        lambda: guard("claim", {"claim_text": "x", "metadata": {"fetched_ts": "1763510400"}}), False)
    add("claim.metadata.source_url scheme-less URL with digits → allow (URL span)",
        lambda: guard("claim", {"claim_text": "x", "metadata": {"source_url": "fakeco.test/p/12345678901"}}), False)
    add("declared sha256 holding 5551230100 → refuse (shape mismatch: no exemption)",
        lambda: guard("claim", {"claim_text": "x", "source_key": "5551230100"}), True)
    add("declared epoch holding 5551230100 → refuse (no epoch starts with 5)",
        lambda: guard("claim", {"claim_text": "x", "metadata": {"fetched_ts": "5551230100"}}), True)
    for k in ("wa_id", "phone_id", "cell_ref", "contact_url", "urlish", "tweet_id"):
        add(f"claim.metadata.{k} = 5551230100 → refuse (undeclared or wrong shape: scanned)",
            lambda k=k: guard("claim", {"claim_text": "x", "metadata": {k: "5551230100"}}), True)
    # YED-299: the declared uuid shape is exact. An id one character off in any group is NOT exempt, so a 10+ digit
    # run inside it still refuses (each case kills one group-length mutant of ID_SHAPES['uuid']).
    _g = ["abcdef12", "abcd", "abcd", "abcd", "555123010099"]
    _bad_ids = []
    for gi, (short, long_) in enumerate((("abcdef1", "abcdef123"), ("abc", "abcde"), ("abc", "abcde"), ("abc", "abcde"),
                                         ("55512301009", "5551230100999"))):
        for grp in (short, long_):
            _bad_ids.append("-".join(grp if j == gi else x for j, x in enumerate(_g)))
    _bad_ids += ["5551230100" + "abcdef" * 3 + "abc", "5551230100" + "abcdef" * 3 + "abcde"]     # 31 / 33 hex
    for bid in _bad_ids:
        add(f"claim.metadata.event_id malformed uuid {bid!r} → refuse (YED-299: shape is exact)",
            lambda bid=bid: guard("claim", {"claim_text": "x", "metadata": {"event_id": bid}}), True)
    add("claim.metadata.post_ids[0] bare digits → refuse (undeclared)",
        lambda: guard("claim", {"claim_text": "x", "metadata": {"post_ids": ["5551230100"]}}), True)
    add("claim.metadata integer 5551230100 → refuse (10+ digit integers are scanned)",
        lambda: guard("claim", {"claim_text": "x", "metadata": {"n": 5551230100}}), True)
    add("claim.metadata small integers → allow", lambda: guard("claim", {"claim_text": "x", "metadata": {"n": 123456789}}), False)
    add("claim.metadata email as a dict key → refuse (keys are scanned)",
        lambda: guard("claim", {"claim_text": "x", "metadata": {"dana@example.com": True}}), True)
    add("claim.metadata nested bare-digit key → refuse",
        lambda: guard("claim", {"claim_text": "x", "metadata": {"a": {"5551230100": 1}}}), True)
    for v in ("dana@exa\u200emple.com", "call 555\u200e-123-0100", "dana\u2063@example.com", "dana\u034f@example.com",
              "dana@example\ufe0f.com", "dana\U000e0041@example.com", "nguy\u1ec5n@example.com", "\u0540\u0561\u0575@example.com",
              "\u0e2a\u0e21@example.co.th", "dana@example\u3002com", "dana[@]example.com", "dana&#X0040;example.com",
              "dana&commat example.com", "(555)123-0100", "555-1230100", "555\u00b7123\u00b70100", "+44 20 7946 0958",
              "07700 900123", "06 12 34 56 78", "wa.me/15551230100", "tel:+15551230100"):
        add(f"claim.claim_text {v!r} → refuse (YED-392 review probes)", _ct(v), True)
    for v in ("the team at OpenAI", "the team at openai.com", "Lead at You.com", "CTO at Arlene.io",
              "Blogs at miketoscano.com", "an MCP server at mcp.stacksync.com", "Pets dot com", "ISBN 9780134685991",
              "linkedin.com/in/x-1234567890", "x.com/a/status/1856212345678901234", "sold 10@3.50", "a@b.c1",
              "Nguy\u1ec5n V\u0103n An, CEO", "\u0e2a\u0e21\u0e0a\u0e32\u0e22 \u0e43\u0e08\u0e14\u0e35", "raised $12000000000"):
        add(f"claim.claim_text {v!r} → allow", _ct(v), False)

    def _no_normalizer():
        saved = sys.modules.get("pii_normalize")
        sys.modules["pii_normalize"] = None          # makes `import pii_normalize` raise ImportError
        _clear()
        try:
            guard("claim", {"claim_text": "clean"})
        except PIIViolation:
            if [r.get("rule") for r in _read_tel()] != ["normalizer_unavailable"]:
                _fail("no normalizer_unavailable telemetry record")
            raise
        finally:
            if saved is None:
                sys.modules.pop("pii_normalize", None)
            else:
                sys.modules["pii_normalize"] = saved
    add("pii_normalize import failure → PIIViolation rule normalizer_unavailable (fails closed, reaches telemetry)",
        _no_normalizer, True)
    add("claim.metadata.tweet_id obfuscated email → refuse (id fields skip only the bare-digit rule)",
        lambda: guard("claim", {"claim_text": "x", "metadata": {"tweet_id": "dana [at] example [dot] com"}}), True)
    add("event.metadata nested phone → refuse",
        lambda: guard("event", {"title": "t", "kind": "market", "metadata": {"contact": {"cell": "+1 (555) 123-4567"}}}), True)
    add("event.metadata E.164 compact phone → refuse",
        lambda: guard("event", {"title": "t", "kind": "market", "metadata": {"x": "+15551234567"}}), True)
    # S-04 A2 (YED-183): leading-1 US numbers with dash/dot separators were a verified miss (G3).
    add("event.metadata leading-1 dash phone → refuse",
        lambda: guard("event", {"title": "t", "kind": "market", "metadata": {"x": "1-555-123-4567"}}), True)
    add("event.metadata leading-1 dot phone → refuse",
        lambda: guard("event", {"title": "t", "kind": "market", "metadata": {"x": "1.555.123.4567"}}), True)
    add("event.metadata leading-1 phone in prose → refuse",
        lambda: guard("event", {"title": "t", "kind": "market", "metadata": {"x": "call 1-800-555-0199"}}), True)
    add("event.metadata leading-1 space phone → refuse",
        lambda: guard("event", {"title": "t", "kind": "market", "metadata": {"x": "1 555 123 4567"}}), True)
    add("event.metadata +1 dash phone → refuse",
        lambda: guard("event", {"title": "t", "kind": "market", "metadata": {"x": "+1-555-123-4567"}}), True)
    add("event.metadata parens-area phone → refuse",
        lambda: guard("event", {"title": "t", "kind": "market", "metadata": {"x": "(555) 123-4567"}}), True)
    # YED-309: international-with-separators. These rows test PHONE_RE ALONE (no guard(), no column
    # rules) so the regex layer is proven on its own. Reserved/fictional numbers only: UK Ofcom drama
    # ranges (020 7946 0xxx, 07700 900xxx), AU ACMA fiction ranges (0491 570 xxx, 02 5550 xxxx),
    # FR ARCEP fiction ranges (01 99 00 xx xx, 06 39 98 xx xx); every other number (DE, IN, JP, BR,
    # SG, NL, ES) uses an all-zero subscriber number.
    def _phone(s):
        if PHONE_RE.search(s):
            raise PIIViolation(f"PHONE_RE matched {s!r}")
    for s in ("+44 20 7946 0958", "+33 1 99 00 12 34", "+49 30 00000000", "+91 00000 00000",
              "+44 (0)20 7946 0958", "+44 7700 900982", "+61 491 570 156", "+61.2.5550.1234",
              "+33 6 39 98 12 34", "+81 3-0000-0000", "+55 11 90000-0000", "+65 6000 0000",
              "+31 20 000 0000", "+34 91 000 00 00", "+44 (0) 20 7946 0123", "call +44 20 7946 0958."):
        add(f"PHONE_RE intl {s!r} → match", lambda s=s: _phone(s), True)
    for s in ("2026-11-04", "1.2.3", "192.168.1.10", "1757700000", "550e8400-e29b-41d4-a716-446655440000",
              "+12.50", "+3 4 5", "2024-2026", "YED-309", "+1.2.3.4.5.6.7", "v1.2.3+20261104",
              "2026-11-04T10:00:00+05:30", "+44 20", "+1 2 3 4 5 6 7 8 9 0 1 2 3 4 5 6"):
        add(f"PHONE_RE {s!r} → no match", lambda s=s: _phone(s), False)
    # Regression data: the phone rows of docs/adr/proposals/pii-regex-set.md (T17–T30 caught;
    # phone-relevant N-rows clean). T30 is gap G1 — "missed (accepted)" there, caught since YED-309.
    for s in ("+15551234567", "+1 555 123 4567", "+1-555-123-4567", "+1 (555) 123-4567", "(555) 123 4567",
              "(555) 123-4567", "555-123-4567", "555.123.4567", "555 123 4567", "tel:+15551234567",
              "+1555123456789", "+15551234567.", "+1 (555) 123-4567 (cell)", "+44 20 5555 1234"):
        add(f"PHONE_RE regression {s!r} → match", lambda s=s: _phone(s), True)
    for s in ("1757700000", "ts 1757700000 logged", "https://example.com/pr-1234567", "ticket #1234567 filed",
              "due 2023-10-15 ok", "call 5551234 ext 2", "order 555123456789012345 ok", "at 40.7128, -74.0060",
              "5551234567"):
        add(f"PHONE_RE regression {s!r} → no match", lambda s=s: _phone(s), False)
    # YED-299 layer 1 (mutation pass 2026-11-20): each case kills a mutant that survived the cases above.
    # Docs: docs/evidence/yed-299-mutation-2026-11-20.md. Lower/upper digit bounds and the "a number never starts or
    # ends inside a longer digit run" look-arounds, each per alternative (PHONE_RE alone, no backstop).
    for s in ("tel:5550100", "wa.me/5550100", "+5550100123", "+1 20 7946", "+7 495 000 00 00", "+1555-123-0100",
              "+44 20 7 9 4 6"):
        add(f"PHONE_RE bound {s!r} → match (YED-299)", lambda s=s: _phone(s), True)
    for s in ("delta +123456789 users", "+44 20 79", "wa.me/555010", "tel:555010", "555-123-01005",
              "+1555010012345678", "1+15550100123", "1+44 20 7946 0958", "+44 20 7946 0958 1234", "107700 900123",
              "07700 9001234", "106 39 98 12 34", "06 39 98 12 345", "wa.me/5550100123456789", "1tel:5550100"):
        add(f"PHONE_RE bound {s!r} → no match (YED-299)", lambda s=s: _phone(s), False)
    for v in ("dana@example.р", "dana@users.noreply.github.com"):
        add(f"claim.claim_text {v!r} → allow (YED-299: 1-char non-ASCII TLD; GitHub noreply allowlist)", _ct(v), False)
    # YED-468: gaps G1-G4 are closed by Python-only folds in pii_normalize.heuristics. The shared PHONE_RE stays out
    # of it on purpose (the DB CHECK keeps G2 as a documented out-of-contract gap), so G2 is pinned at both layers:
    # the regex alone does NOT match (kills mutants #38 / #40, which widen the shared regex) and guard() refuses.
    for s in ("+65 60000000", "+33 639981234", "+49.98272 "):
        add(f"PHONE_RE {s!r} → no match (YED-468: G2 stays out of the shared regex)", lambda s=s: _phone(s), False)
    for v in ("call 555-123-0100x12", "+44 20 7946 0958x12", "Tel+44 20 7946 0958", "Mob07700 900123",
              "call 555-123-0100ext.12", "+65 60000000", "+33 639981234", "5 5 5 1 2 3 0 1 0 0", "dana@example. com"):
        add(f"claim.claim_text {v!r} → refuse (YED-468 G1-G4)", _ct(v), True)
    # Must-allow prose. `Follow @handle. Next sentence` kills mutant #186 (SPACED_DOT folding with no space before
    # the dot would turn it into `Follow@handle.Next`).
    for v in ("Q3 2026: 1 2 3", "Room 5 5 5", "version 2. 0", "Series A at 3x. com-like", "Lead at You.com",
              "+1 more", "+30% YoY", "$5M at 3x", "x10", "10x growth", "+20 24 points", "+12 500 users",
              "email us at the booth. Come by", "@handle. Next sentence", "Follow @handle. Next sentence",
              "2026-11-20T10:00:00Z", "ISBN 978-0-306-40615-7"):
        add(f"claim.claim_text {v!r} → allow (YED-468: prose)", _ct(v), False)
    add("claim.metadata integer 1000000000 (exactly 10 digits) → refuse (YED-299: 10**9 is scanned)",
        lambda: guard("claim", {"claim_text": "x", "metadata": {"n": 1000000000}}), True)
    add("claim.metadata.seen_at epoch ms integer → allow (YED-299: declared *_at, 13-digit epoch)",
        lambda: guard("claim", {"claim_text": "x", "metadata": {"seen_at": 1763510400123}}), False)
    add("domain_denylisted('') → False (YED-299)",
        lambda: (_ for _ in ()).throw(PIIViolation("empty host denylisted")) if domain_denylisted("", deny) else None, False)

    def _redos_case():
        """EMAIL_RE's and WORD_FORM's run-start look-behinds are ReDoS guards: without them 20k chars took 0.7s / 1.9s
        (quadratic). The match set is identical either way, so only time can pin them."""
        t0 = time.perf_counter()
        guard("claim", {"claim_text": "a" * 50000})
        if time.perf_counter() - t0 > 1.0:
            raise PIIViolation(f"guard took {time.perf_counter() - t0:.1f}s on a 50k-char run (ReDoS)")
    add("guard on a 50k-char letter run finishes under 1s (YED-299: ReDoS look-behinds)", _redos_case, False)
    add("unknown table → refuse (fail-closed)", lambda: guard("secrets", {"x": 1}), True)
    add("non-allowlisted column set → refuse", lambda: guard("topic", {"name": "t", "owner_ssn": "1"}), True)
    # YED-304 W1: cluster assignment columns on topic
    add("topic cluster assignment row → pass",
        lambda: guard("topic", {"name": "Autonomous agents at trade shows", "cluster_id": "c123",
                                "cluster_assignment_confidence": 0.87, "cluster_assigned_by": "embedding_auto"}), False)
    add("topic unassign (nulling cluster columns) → pass",
        lambda: guard("topic", {"cluster_id": None, "cluster_assignment_confidence": None,
                                "cluster_assigned_by": None}, op="update"), False)
    # YED-304 W1: the new columns are allowed, but PII in them is still refused (allowlist ≠ bypass).
    add("topic cluster_assigned_by email → refuse",
        lambda: guard("topic", {"cluster_assigned_by": "a.b@example.com"}, op="update"), True)
    add("topic cluster_id email → refuse",
        lambda: guard("topic", {"cluster_id": "jane.doe@example.com"}, op="update"), True)
    add("topic cluster_assignment_confidence phone → refuse",
        lambda: guard("topic", {"cluster_assignment_confidence": "+1 (555) 123-4567"}, op="update"), True)
    # YED-307 / 0016: the new tables open their columns, never the PII boundary (each new free-text column probed).
    add("lane_run row → pass", lambda: guard("lane_run", {"lane": "hiring_pulse", "status": "success",
                                                         "items_seen": 40, "items_written": 38}), False)
    add("lane_run error carrying an email → refuse",
        lambda: guard("lane_run", {"lane": "hiring_pulse", "error": "board owner jane.doe@example.com 500"}), True)
    add("lane_run error carrying a phone → refuse",
        lambda: guard("lane_run", {"lane": "hiring_pulse", "error": "call (555) 123-4567"}), True)
    add("company_segment_history source carrying an email → refuse",
        lambda: guard("company_segment_history", {"company_id": "c1", "stage": "seed", "source": "a.b@example.com"}), True)
    add("company_segment_history PII column → refuse",
        lambda: guard("company_segment_history", {"company_id": "c1", "email": "x"}), True)
    add("event signal_type → pass", lambda: guard("event", {"title": "t", "kind": "market", "signal_type": "hiring_pulse"}), False)
    add("company_segment_history clean row → pass",
        lambda: guard("company_segment_history", {"company_id": "c1", "stage": "series_a", "industry": "AI infrastructure",
                                                  "headcount_band": "51-200", "hq_metro": "NYC", "source": "akta"}), False)
    add("company_segment_history industry carrying a phone → refuse (DB CHECK allows digits/dashes)",
        lambda: guard("company_segment_history", {"company_id": "c1", "industry": "Acme 555-123-4567"}), True)
    add("company_segment_history hq_metro carrying a phone → refuse",
        lambda: guard("company_segment_history", {"company_id": "c1", "hq_metro": "NYC (555) 123-4567"}), True)
    add("company_segment_history stage carrying an email → refuse",
        lambda: guard("company_segment_history", {"company_id": "c1", "stage": "a.b@example.com"}), True)
    add("lane_registry active=false → refuse (a producer cannot silence its own alarm)",
        lambda: guard("lane_registry", {"active": False}, op="update"), True)
    add("lane_registry lane rename → refuse",
        lambda: guard("lane_registry", {"lane": "renamed"}, op="update"), True)
    add("topic_cluster_membership direct write → refuse (trigger is the only writer)",
        lambda: guard("topic_cluster_membership", {"topic_id": "t"}), True)
    add("inbox row from denylisted sender_domain → refuse",
        lambda: guard("event", {"title": "t", "kind": "market", "source": "inbox_miner:market",
                                "metadata": {"sender_domain": "alerts.bank.example"}}) if not domain_denylisted("alerts.bank.example", deny) else (_ for _ in ()).throw(PIIViolation("tier 0")), True)
    add("company clean row → pass", lambda: guard("company", {"name": "Veris AI", "website": "https://veris.ai", "linkedin_url": "https://linkedin.com/company/veris"}), False)
    add("person clean row (linkedin ok) → pass",
        lambda: guard("person", {"name": "Ritiz Tambi", "title": "CEO", "linkedin_url": "https://linkedin.com/in/ritiz", "bio": "Founder; talked about agent simulation."}), False)
    add("PATCH nulling email → pass (nulling always allowed)", lambda: guard("person", {"email": None}, op="update"), False)
    add("metadata unix timestamp 1757700000 → pass (declared *.ts / *_at epoch, string and integer)",
        lambda: guard("event", {"title": "t", "kind": "market", "metadata": {"ts": "1757700000", "seen_at": 1757700000}}), False)
    add("metadata integer id 1757700000 → refuse (YED-392: 10+ digit integers are scanned; ids are uuids)",
        lambda: guard("event", {"title": "t", "kind": "market", "metadata": {"id": 1757700000}}), True)
    add("url with /@handle → pass (not an email)",
        lambda: guard("event", {"title": "t", "kind": "market", "url": "https://x.com/@ritiz_tambi/status/1"}), False)
    add("noreply bot address → pass (allowlisted)",
        lambda: guard("event", {"title": "t", "kind": "market", "description": "Co-Authored-By: bot <noreply@anthropic.com>"}), False)
    add("doc_claims clean row → pass",
        lambda: guard("doc_claims", {"document_sha256": "abc", "claim_key": "k", "claim_text": "Static evals grade answers.", "status": "candidate"}), False)
    # ADR-10 S1a — the claim layer
    add("claim clean first-hand row (dates + stats) → pass",
        lambda: guard("claim", {"source_key": "s", "claim_key": "k", "provenance_tier": "first_hand",
                                "claim_text": "Plans flipped between 4 shapes, 1.0 to 173.6 s, on 2026-09-16.",
                                "asserted_at": "2026-09-16T22:00:00Z", "confidence": 0.8,
                                "locator": {"speaker": "Ryan Booz", "timestamp": "00:41:12"}}), False)
    add("claim.utility_score set → refuse (ADR-10 decision 5: no ranking on usage yet)",
        lambda: guard("claim", {"source_key": "s", "claim_key": "k", "claim_text": "x", "utility_score": 0.9}), True)
    add("claim.quote carrying a speaker's email → refuse",
        lambda: guard("claim", {"source_key": "s", "claim_key": "k", "claim_text": "x",
                                "quote": "ping me at ryan@example.com"}), True)
    add("claim.source_quote carrying an email → refuse (0026 column is free text, fully scanned)",
        lambda: guard("claim", {"source_quote": "write to dana@example.com for the deck"}, op="update"), True)
    add("claim.source_quote with an LRM-split phone → refuse",
        lambda: guard("claim", {"source_quote": "call 555\u200e-123-0100"}, op="update"), True)
    add("claim.source_quote clean sentence → pass",
        lambda: guard("claim", {"source_quote": "We cut onboarding from 9 days to 2 (Q3 2026)."}, op="update"), False)
    add("claim.source_quote + source_quote_fetched_at pair → pass (0026 paired CHECK)",
        lambda: guard("claim", {"source_quote": "We cut onboarding from 9 days to 2.",
                                "source_quote_fetched_at": "2026-11-20T18:45:00+00:00"}, op="update"), False)
    add("claim_relation clean row → pass",
        lambda: guard("claim_relation", {"from_claim_id": "a", "to_claim_id": "b", "relation": "contradicts"}), False)
    add("feed_items clean staged row → pass",
        lambda: guard("feed_items", {"source_key": "ab" * 32, "company": "Veris AI",
                                     "feed_url": "https://veris.example/feed",
                                     "url": "https://veris.example/blog/p1",
                                     "title": "Introducing Atlas 2.0", "published": "2026-11-01T00:00:00Z",
                                     "summary": "GA release notes.", "kind": "launch",
                                     "signal_type_guess": None, "fetched_at": "2026-11-04T00:00:00Z",
                                     "metadata": {"canonical_url": "https://veris.example/blog/p1"}}), False)
    add("feed_items.summary carrying a press email → refuse",
        lambda: guard("feed_items", {"source_key": "ab" * 32, "company": "Veris AI",
                                     "summary": "Questions to press@veris.example", "kind": "market",
                                     "signal_type_guess": "news"}), True)
    add("feed_items.source_key sha256 with a 10+ digit run → pass (declared id)",
        lambda: guard("feed_items", {"source_key": "a" + "1234567890" * 6 + "bcd", "company": "Veris AI"}), False)
    add("feed_items.source_key that is NOT a sha256 but carries a phone → refuse",
        lambda: guard("feed_items", {"source_key": "call 2125550100 now", "company": "Veris AI"}), True)
    add("feed_items unknown column (contact) → refuse",
        lambda: guard("feed_items", {"source_key": "ab" * 32, "contact": "x"}), True)
    add("documents our-artifact row (no blob) → pass",
        lambda: guard("documents", {"title": "Brief", "source_type": "research_brief", "sha256": "h",
                                    "external_ref": "notion:3ded3699", "version": 1, "is_current": True}), False)
    # 0022 (YED-384): the two new tables open their columns, never the PII boundary (each free-text column probed).
    # Each refusal must come from the NAMED layer (its message), so a case can't pass on the wrong one: before the
    # ALLOW entries existed, every row here was refused by no_allowlist, which proves nothing about the PII scan.
    def _by(layer: str, fn):
        def run():
            try:
                fn()
            except PIIViolation as e:
                if layer in str(e):
                    raise
                return                         # refused, but by another layer -> reported as a failure
        return run
    EMAIL_L, PHONE_L = "contains an email address", "contains a phone number"
    COL_L, PII_COL_L = "is not an allowlisted column", "is a contact-PII column"
    add("entity_alias clean row → pass",
        lambda: guard("entity_alias", {"entity_type": "company", "entity_id": "c1", "alias": "Elastic N.V.",
                                       "source": "notion", "confidence": 0.9}), False)
    add("entity_alias.alias carrying an email → refuse (email scan)",
        _by(EMAIL_L, lambda: guard("entity_alias", {"entity_type": "person", "entity_id": "p1",
                                                    "alias": "jane.doe@example.com", "source": "notion"})), True)
    add("entity_alias.alias carrying a phone → refuse (phone scan)",
        _by(PHONE_L, lambda: guard("entity_alias", {"entity_type": "person", "entity_id": "p1",
                                                    "alias": "Jane (555) 123-4567", "source": "manual"})), True)
    add("entity_alias.source carrying an email → refuse (email scan)",
        _by(EMAIL_L, lambda: guard("entity_alias", {"entity_type": "company", "entity_id": "c1", "alias": "Acme",
                                                    "source": "ops@acme.example.com"})), True)
    add("entity_alias.alias_norm set → refuse (not allowlisted: generated column, never written)",
        _by(COL_L, lambda: guard("entity_alias", {"entity_type": "company", "entity_id": "c1", "alias": "Acme",
                                                  "alias_norm": "acme", "source": "manual"})), True)
    add("entity_alias email column → refuse (forbidden contact-PII column)",
        _by(PII_COL_L, lambda: guard("entity_alias", {"entity_type": "person", "entity_id": "p1", "alias": "Jane",
                                                      "email": "x"})), True)
    for col in ("email", "e_mail", "phone", "phone_number", "mobile", "telephone"):   # literal: not FORBIDDEN_COLUMNS
        add(f"person.{col} → refuse by the forbidden-column layer itself (YED-299)",
            _by(PII_COL_L, lambda col=col: guard("person", {"name": "A", col: "x"})), True)
    # 0036 (YED-628): the receipt columns open; a destination is scanned like prose.
    cu = {"claim_id": "c1", "document_id": "d1", "consumer": "content"}
    add("claim_usage receipt row (stage, notion destination, role) → pass",
        lambda: guard("claim_usage", {**cu, "stage": "created", "destination": "notion:432d3699c2db81d38827da3632f03288",
                                      "role": "supports"}), False)
    add("claim_usage.destination carrying an email → refuse (email scan)",
        _by(EMAIL_L, lambda: guard("claim_usage", {**cu, "stage": "used_in_conversation",
                                                   "destination": "conversation:jane.doe@example.com"})), True)
    add("claim_usage.destination carrying a phone → refuse (phone scan)",
        _by(PHONE_L, lambda: guard("claim_usage", {**cu, "destination": "conversation:call 555-123-0100"})), True)
    add("sweep_query clean row → pass",
        lambda: guard("sweep_query", {"kind": "room_topic", "theme_id": "t1", "template": "agent evals 28d news",
                                      "seed_event_id": "e1", "iso_week": "2026-W46", "items_returned": 12,
                                      "items_written": 4, "searches": 3, "status": "ran"}), False)
    add("sweep_query.template carrying an email → refuse (email scan)",
        _by(EMAIL_L, lambda: guard("sweep_query", {"kind": "entity", "template": "contact founder@veris.example.com",
                                                   "iso_week": "2026-W46"})), True)
    add("sweep_query.template carrying an intl phone → refuse (phone scan)",
        _by(PHONE_L, lambda: guard("sweep_query", {"kind": "entity", "template": "call +44 20 7946 0958",
                                                   "iso_week": "2026-W46"})), True)
    add("sweep_query page-text column → refuse (not allowlisted: template is the parent's query, never page text)",
        _by(COL_L, lambda: guard("sweep_query", {"kind": "gap", "template": "x", "iso_week": "2026-W46",
                                                 "page_text": "..."})), True)
    # 0023 (YED-384, ADR-15): the 14 claim columns open, never the PII boundary; the three writer-less tables stay shut.
    v2 = {"evidence": [{"para_idx": 3, "quote": "Acme raised a $6M seed in 2024"}], "judge_verdict": "supported",
          "judge_model": "claude-fable-5-2", "judge_prompt_hash": "a" * 64, "judged_at": "2026-11-14T12:00:00Z",
          "rank": "normal", "review_flag": "needs_review", "valid_from": "2026-02-03T00:00:00Z",
          "valid_to": "2026-12-31T00:00:00Z", "freshness_class": "fast_moving", "freshness_conf": 0.7,
          "freshness_reason": "lookup_v0", "next_check_at": "2026-12-14T12:00:00Z", "visibility": "private"}
    base_claim = {"source_key": "s", "claim_key": "k", "claim_text": "Acme raised a $6M seed round in 2024."}
    for col, val in v2.items():
        add(f"claim.{col} (0023) → pass", lambda col=col, val=val: guard("claim", {**base_claim, col: val}), False)
    add("claim v2 row with all 14 0023 columns → pass", lambda: guard("claim", {**base_claim, **v2}), False)
    add("claim.evidence quote carrying an email → refuse (email scan, nested list)",
        _by(EMAIL_L, lambda: guard("claim", {**base_claim, "evidence": [
            {"para_idx": 1, "quote": "Acme Widgets"}, {"para_idx": 2, "quote": "write to dana.fixture@acme.example.com"}]})), True)
    add("claim.evidence quote carrying a phone → refuse (phone scan)",
        _by(PHONE_L, lambda: guard("claim", {**base_claim, "evidence": [{"para_idx": 1, "quote": "call (555) 123-4567"}]})), True)
    add("claim.freshness_reason carrying a phone → refuse (phone scan)",
        _by(PHONE_L, lambda: guard("claim", {**base_claim, "freshness_reason": "asked 555-123-4567"}, op="update")), True)
    add("claim.utility_score still refused beside the 0023 columns (ADR-10 d5 unchanged)",
        _by(COL_L, lambda: guard("claim", {**base_claim, **v2, "utility_score": 0.9})), True)
    # 0023 tables opened for their first writers (YED-410, YED-430). Each layer is tested alone.
    cv = {"claim_id": "c1", "outcome": "confirmed", "method": "web", "source_url": "https://acme.example/news",
          "checker_model": "claude-opus-5-6", "run_id": "market-brief-2027-W02", "note": "the page still says $6M"}
    cl = {"claim_id": "c1", "sample_run": "2027-01-4b", "stratum": "hedge", "inclusion_prob": 0.02,
          "label": "supported", "useful": 1, "labeler": "alex", "note": "reads right"}
    ja = {"run_date": "2027-01-31", "part": "b", "n": 40, "hits": 1, "bound": 0.13, "threshold": 0.08, "passed": False,
          "judge_model": "claude-opus-5-5", "judge_prompt_hash": "a" * 64, "batch": "2027-01-4b"}
    for t, row in (("claim_verification", cv), ("claim_label", cl), ("judge_audit", ja)):
        add(f"{t} clean row → pass", lambda t=t, row=row: guard(t, row), False)
        add(f"{t} column outside the 0023 schema → refuse (not allowlisted)",
            _by(COL_L, lambda t=t, row=row: guard(t, {**row, "contact": "x"})), True)
    for t, row, cols in (("claim_verification", cv, ("note", "source_url", "run_id", "checker_model")),
                         ("claim_label", cl, ("note", "stratum", "sample_run", "labeler")),
                         ("judge_audit", ja, ("batch", "judge_model"))):
        for c in cols:
            add(f"{t}.{c} carrying an email → refuse (email scan)",
                _by(EMAIL_L, lambda t=t, row=row, c=c: guard(t, {**row, c: "dana.fixture@acme.example.com"})), True)
            add(f"{t}.{c} carrying a phone → refuse (phone scan)",
                _by(PHONE_L, lambda t=t, row=row, c=c: guard(t, {**row, c: "call 555-123-4567"})), True)
    add("judge_audit.judge_prompt_hash holding a 10-digit run → pass (declared sha256)",
        lambda: guard("judge_audit", {**ja, "judge_prompt_hash": "ab5551230100" + "c" * 52}), False)
    PART_L = "takes only part 'b' rows"
    add("judge_audit part a → refuse (the judge cannot certify itself)",
        _by(PART_L, lambda: guard("judge_audit", {**ja, "part": "a", "passed": True})), True)
    add("judge_audit part nulled → refuse", _by(PART_L, lambda: guard("judge_audit", {**ja, "part": None})), True)
    for bad in (0.09, 1, None, True, "0.05"):
        add(f"judge_audit threshold {bad!r} → refuse (a looser bar passes any judge)",
            _by("needs a threshold of at most", lambda bad=bad: guard("judge_audit", {**ja, "threshold": bad})), True)
    add("claim_label without a labeler → refuse (the DB default would read as Alex)",
        _by("needs an explicit labeler", lambda: guard("claim_label", {k: v for k, v in cl.items() if k != "labeler"})), True)
    for t, row, col in (("claim_verification", cv, "checked_at"), ("claim_label", cl, "labelled_at"),
                        ("judge_audit", ja, "created_at"), ("claim_verification", cv, "id"), ("judge_audit", ja, "id")):
        add(f"{t}.{col} set by a writer → refuse (the DB fills it)",
            _by(COL_L, lambda t=t, row=row, col=col: guard(t, {**row, col: "2099-01-01"})), True)
    ONLY_L = "is insert-only"
    for what, call in (
            ("PATCH naming part b on a part-a row", lambda: req("PATCH", "/judge_audit?part=eq.a&columns=passed", ja)),
            ("PATCH through write()", lambda: write("judge_audit", ja, patch_filter="id=eq.x")),
            ("dry-run PATCH through write()", lambda: write("judge_audit", ja, patch_filter="id=eq.x", dry_run=True)),
            ("PUT", lambda: req("PUT", "/claim_label", cl)),
            ("DELETE", lambda: req("DELETE", "/claim_verification?id=eq.x")),
            ("upsert by Prefer", lambda: req("POST", "/judge_audit", ja, prefer="resolution=merge-duplicates")),
            ("upsert by extra header", lambda: req("POST", "/judge_audit", ja, extra_headers={"prefer": "resolution=Merge-Duplicates"})),
            ("POST with on_conflict", lambda: req("POST", "/claim_label?on_conflict=id", cl)),
            ("encoded table name", lambda: req("DELETE", "/judge%5Faudit?id=eq.x"))):
        add(f"evidence log: {what} → refuse (insert-only, nothing sent)", _by(ONLY_L, call), True)
    add("rpc/../judge_audit → refuse (a table write dressed as a function call)",
        lambda: guard_body("/rpc/../judge_audit", {**ja, "part": "a"}), True)
    NO_ALLOW_L = "no ADR-9 allowlist for this table"
    add("lane_registry clean row → refuse (still no allowlist: fail-closed)",
        _by(NO_ALLOW_L, lambda: guard("lane_registry", {"lane": "x", "active": False})), True)
    # dict KEYS are scanned too (review 2026-11-14; since #396 inside _walk_masked, which yields every nested key at
    # <path>.<key>): jsonb keys reach the DB as text. Each case must be refused by the email / phone scan.
    add("claim.evidence span with an email as a dict KEY → refuse (key scan)",
        _by(EMAIL_L, lambda: guard("claim", {**base_claim, "evidence": [{"dana@acme-corp.com": "x", "para_idx": 1,
                                                                        "quote": "q"}]})), True)
    add("claim.metadata nested phone as a dict KEY → refuse (key scan)",
        _by(PHONE_L, lambda: guard("claim", {**base_claim, "metadata": {"contacts": {"(555) 123-4567": "cell"}}})), True)
    add("claim.locator / proposed_entities email key → refuse (key scan)",
        _by(EMAIL_L, lambda: guard("claim", {**base_claim, "proposed_entities": [{"jane.doe@example.org": 1}]})), True)
    add("claim.metadata ordinary keys (as_of, time_sensitive, 2026-11-04) → pass",
        lambda: guard("claim", {**base_claim, "metadata": {"as_of": "2024-08", "time_sensitive": False,
                                                            "2026-11-04": {"run": 1}}}), False)
    # YED-451: the 0023 judge record on claim (verdict, model, prompt hash, judged_at) is writable; PII still is not.
    add("claim judge record PATCH (supported, model, sha256, judged_at) → pass",
        lambda: guard("claim", {"judge_verdict": "supported", "judge_model": "claude-opus-5-5",
                                "judge_prompt_hash": "69ec0f7722fdca67198a5b8d9ccb8547d88002e10eac81bc00c9cb6e21e1301a",
                                "judged_at": "2026-11-19T21:06:00Z"}, op="update"), False)
    add("claim.judge_model carrying an email → refuse (email scan)",
        _by(EMAIL_L, lambda: guard("claim", {"judge_verdict": "unsupported", "judge_model": "ops@judge.example.com",
                                             "judge_prompt_hash": "0" * 64, "judged_at": "2026-11-19T21:06:00Z"},
                                   op="update")), True)
    add("claim.judge_verdict carrying a phone → refuse (phone scan)",
        _by(PHONE_L, lambda: guard("claim", {"judge_verdict": "call 555-123-4567"}, op="update")), True)
    add("claim.judge_audit_note (not a 0023 claim column) → refuse (not allowlisted)",
        _by(COL_L, lambda: guard("claim", {"judge_verdict": "supported", "judge_audit_note": "x"}, op="update")), True)
    add("_by: a refusal from the WRONG layer does not count (unknown table refused by no_allowlist, not the scan)",
        lambda: None if _by(EMAIL_L, lambda: guard("not_a_table", {"x": "a@b.co"}))() is None
        else (_ for _ in ()).throw(PIIViolation("x")), False)
    add("batch body guards every row → refuse on 2nd",
        lambda: guard_body("/person", [{"name": "ok"}, {"name": "bad", "email": "x@y.io"}]), True)
    add("rpc path passes through", lambda: guard_body("/rpc/match_doc_chunks", {"query_embedding": [0.1]}), False)
    add("denylist: subdomain suffix + glob", lambda: (_ for _ in ()).throw(PIIViolation("x")) if (domain_denylisted("alerts.bank.example", deny) and domain_denylisted("portal.irs.gov", deny) and domain_denylisted("myhealthplus.com", deny) and not domain_denylisted("veris.ai", deny)) else None, True)

    import inspect
    add("req() exposes NO guard-bypass parameter (judge finding 2026-09-13)",
        lambda: (_ for _ in ()).throw(PIIViolation("bypass param present")) if any("guard" in k for k in inspect.signature(req).parameters) else None, False)

    # Transient retry (2026-09-27): the rule is pinned, and the loop is exercised against a stubbed socket.
    add("retry rule: GET / PATCH / upsert-POST retry; plain POST and /rpc/ do not",
        lambda: None if (_retryable("GET", "/person?x", None) and _retryable("PATCH", "/person?id=eq.1", "return=minimal")
                         and _retryable("POST", "/claim?on_conflict=k", "resolution=ignore-duplicates,return=minimal")
                         and not _retryable("POST", "/person", "return=representation")
                         and not _retryable("POST", "/rpc/match_doc_chunks", "resolution=merge-duplicates"))
        else (_ for _ in ()).throw(PIIViolation("retry rule drifted")), False)

    def _retry_loop_case():
        g = globals()
        calls = {"n": 0}

        def fake_send(method, path, data, headers, timeout, reuse):
            calls["n"] += 1
            calls.setdefault("reuse", []).append(reuse)
            if calls["n"] < 3:
                raise NotSent("connect failed") if calls.get("notsent") else urllib.error.URLError("timed out")
            return 200, "[]"
        saved = (g["REQ_BACKOFF"], g["_send"], g["load_key"])
        g["REQ_BACKOFF"], g["_send"], g["load_key"] = (0, 0), fake_send, (lambda: "test-key")
        try:
            st, body = req("GET", "/person?select=id&limit=1")
            if not (st == 200 and body == [] and calls["n"] == 3):
                raise PIIViolation(f"retry loop drifted: status={st} calls={calls['n']}")
            # Exhausted retries say so in one readable line (YED-228 follow-up), then re-raise the same type.
            import io, contextlib
            calls["n"] = -10                                   # every attempt stalls
            buf = io.StringIO()
            try:
                with contextlib.redirect_stderr(buf):
                    req("GET", "/person?select=id&limit=1")
                raise PIIViolation("exhausted retries did not raise")
            except urllib.error.URLError:
                if "gave up after 3 attempt(s) on GET /person" not in buf.getvalue():
                    raise PIIViolation("exhausted retries raised without the readable 'gave up' line")
            calls["n"] = 0
            calls["n"] = 0
            try:
                req("POST", "/person", [{"name": "Plain Insert"}], prefer="return=representation")
                raise PIIViolation("plain POST retried")     # must NOT reach a 3rd call; must raise on the 1st
            except urllib.error.URLError:
                if calls["n"] != 1:
                    raise PIIViolation(f"plain POST made {calls['n']} calls")
                if calls["reuse"][-1] is not False:
                    raise PIIViolation("plain POST went over the shared keep-alive connection")
            # ...but a plain POST whose connection never opened IS retried: nothing was sent.
            calls["n"], calls["notsent"] = 0, True
            st, _ = req("POST", "/person", [{"name": "Plain Insert"}], prefer="return=representation")
            if not (st == 200 and calls["n"] == 3):
                raise PIIViolation(f"NotSent plain POST not retried: calls={calls['n']}")
        finally:
            g["REQ_BACKOFF"], g["_send"], g["load_key"] = saved
    add("retry loop: 2 stalls then success on GET; plain POST fails on the 1st stall unless nothing was sent",
        _retry_loop_case, False)

    def _send_lifecycle_case():
        """Drives the real _send() with a fake HTTPSConnection: reuse, drop-on-error, fresh-for-non-retryable, and
        every connect-time OSError (DNS, TLS, SYN stall) surfacing as NotSent."""
        import socket
        g, made = globals(), []

        class _R:
            status = 200
            def read(self): return b"[]"

        class _Sock:
            def settimeout(self, t): pass

        class _Conn:
            fail_connect = None
            fail_request = None
            def __init__(self, host, port, timeout=None):
                self.closed, self.sock = False, None
                made.append(self)
            def connect(self):
                if _Conn.fail_connect:
                    raise _Conn.fail_connect
                self.sock = _Sock()
            def request(self, *a, **k):
                if _Conn.fail_request:
                    raise _Conn.fail_request
            def getresponse(self): return _R()
            def close(self): self.closed = True

        saved = (http.client.HTTPSConnection, g["_CONN"])
        http.client.HTTPSConnection, g["_CONN"] = _Conn, None
        try:
            _send("GET", "/x", None, {}, 30, reuse=True)
            _send("GET", "/x", None, {}, 30, reuse=True)
            if len(made) != 1:
                raise PIIViolation(f"keep-alive not reused: {len(made)} connections for 2 GETs")
            _send("POST", "/x", b"{}", {}, 30, reuse=False)
            if len(made) != 2 or not made[-1].closed or g["_CONN"] is not made[0]:
                raise PIIViolation("non-retryable call touched the shared connection or left its own open")
            _Conn.fail_request = ConnectionResetError("reset")
            try:
                _send("GET", "/x", None, {}, 30, reuse=True)
                raise PIIViolation("request failure did not raise")
            except ConnectionResetError:
                if g["_CONN"] is not None or not made[0].closed:
                    raise PIIViolation("a failed shared connection was not dropped")
            _Conn.fail_request = None
            for err in (socket.gaierror(8, "nodename nor servname"), ssl.SSLError(1, "handshake"),
                        TimeoutError("timed out"), OSError(65, "no route")):
                _Conn.fail_connect = err
                try:
                    _send("POST", "/x", b"{}", {}, 30, reuse=False)
                    raise PIIViolation(f"{type(err).__name__} at connect did not raise")
                except NotSent:
                    pass
            _Conn.fail_connect = None
        finally:
            http.client.HTTPSConnection, g["_CONN"] = saved
    add("_send lifecycle: one shared conn, non-retryable isolated + closed, dropped on error, any connect OSError -> NotSent",
        _send_lifecycle_case, False)

    def _send_reopen_case():
        """YED-464: a reused keep-alive whose sock is None (server closed it) is reopened for any method; a reused
        socket that dies mid-request is reopened and re-sent once for GET only, never for PATCH / upsert."""
        g, made = globals(), []

        class _R:
            status = 200
            def read(self): return b"[]"

        class _Sock:
            def settimeout(self, t): pass

        class _Conn:
            stale = 0                        # how many upcoming request() calls fail as a peer-closed socket
            def __init__(self, host, port, timeout=None):
                self.closed, self.sock, self.sent = False, None, 0
                made.append(self)
            def connect(self): self.sock = _Sock()
            def request(self, *a, **k):
                self.sent += 1
                if _Conn.stale:
                    _Conn.stale -= 1
                    raise http.client.RemoteDisconnected("Remote end closed connection without response")
            def getresponse(self): return _R()
            def close(self): self.closed, self.sock = True, None

        saved = (http.client.HTTPSConnection, g["_CONN"])
        http.client.HTTPSConnection, g["_CONN"] = _Conn, None
        try:
            _send("GET", "/x", None, {}, 30, reuse=True)
            for method in ("GET", "PATCH", "POST"):          # server sent Connection: close -> http.client nulls sock
                g["_CONN"].sock = None
                n = len(made)
                if _send(method, "/x", b"{}", {}, 30, reuse=True) != (200, "[]") or len(made) != n + 1:
                    _fail(f"{method} on a socketless keep-alive was not reopened")
                if not made[n - 1].closed or g["_CONN"] is not made[-1]:
                    _fail("the socketless connection was not dropped and replaced")
            _Conn.stale = 1                                  # peer closed the socket we still hold
            n = len(made)
            if _send("GET", "/x", None, {}, 30, reuse=True) != (200, "[]") or len(made) != n + 1:
                _fail("GET on a dead reused socket was not reopened once and re-sent")
            for method in ("PATCH", "POST"):
                _Conn.stale, n = 1, len(made)
                try:
                    _send(method, "/x", b"{}", {}, 30, reuse=True)
                    _fail(f"{method} on a dead reused socket was re-sent inside _send")
                except http.client.RemoteDisconnected:
                    if g["_CONN"] is not None or len(made) != n:
                        _fail(f"{method}: dead socket not dropped, or a new one opened")
                _send("GET", "/x", None, {}, 30, reuse=True)  # fresh conn for the next probe
            _Conn.stale, n, before = 2, len(made), made[-1].sent   # the re-sent GET fails too: raise, no third try
            try:
                _send("GET", "/x", None, {}, 30, reuse=True)
                _fail("a GET failing twice did not raise")
            except http.client.RemoteDisconnected:
                if len(made) != n + 1 or made[n - 1].sent - before + made[n].sent != 2 or g["_CONN"] is not None:
                    _fail("GET was re-sent more than once, or the dead conn was kept")
            _Conn.stale, n = 1, len(made)                     # a FRESH connection that dies is never re-sent inline
            try:
                _send("GET", "/x", None, {}, 30, reuse=True)
                _fail("a fresh connection's failure was retried inside _send")
            except http.client.RemoteDisconnected:
                if len(made) != n + 1:
                    _fail("fresh-connection failure opened a second connection")
        finally:
            _Conn.stale = 0
            http.client.HTTPSConnection, g["_CONN"] = saved
    add("_send YED-464: socketless keep-alive reopened (any method); dead reused socket re-sent once for GET only",
        _send_reopen_case, False)

    def _denylist_missing_case(present: bool, row: dict):
        """Points DENYLIST_PATH at a temp file (written when `present`); never touches the real denylist."""
        d = tempfile.mkdtemp(prefix="spine_denylist_")
        p = os.path.join(d, "inbox-denylist.md")
        if present:
            with open(p, "w", encoding="utf-8") as f:
                f.write("# Inbox denylist\n\n**Status: v1 ACCEPTED**\n\n## Denylisted domains\n\n- `bank.example`\n")

        def run():
            saved_path = g["DENYLIST_PATH"]
            g["DENYLIST_PATH"] = p
            try:
                guard("event", row)
            except PIIViolation as e:
                if not present and str(row.get("source", "")).startswith("inbox_miner") \
                        and "inbox-denylist.md, which is missing" not in str(e):
                    return                   # refused by another layer -> reported as a failure
                raise
            finally:
                g["DENYLIST_PATH"] = saved_path
        return run
    _inbox = {"title": "t", "kind": "market", "source": "inbox_miner:market", "metadata": {"sender_domain": "veris.ai"}}
    add("YED-324: denylist MISSING + inbox_miner row → refuse (inbox_denylist_missing, fails closed)",
        _denylist_missing_case(False, _inbox), True)
    add("YED-324: denylist MISSING + inbox_miner row with no metadata → refuse",
        _denylist_missing_case(False, {"title": "t", "kind": "market", "source": "inbox_miner"}), True)
    add("YED-324: denylist MISSING + non-inbox row → pass (only inbox rows depend on the denylist)",
        _denylist_missing_case(False, {"title": "t", "kind": "market", "source": "akta"}), False)
    add("YED-324: denylist present + inbox row from a clean domain → pass",
        _denylist_missing_case(True, _inbox), False)
    add("YED-324: denylist present + inbox row from a denylisted subdomain → refuse",
        _denylist_missing_case(True, {**_inbox, "metadata": {"sender_domain": "alerts.bank.example"}}), True)

    # --- YED-320 refusal telemetry ------------------------------------------------------------------
    def _fail(why):
        raise PIIViolation(why)        # in a False-expect case, raising = the case fails

    def _read_tel():
        try:
            return [json.loads(x) for x in open(g["TELEMETRY_PATH"], encoding="utf-8")]
        except FileNotFoundError:
            return []

    def _clear():
        open(g["TELEMETRY_PATH"], "w").close()

    def _leaks(rec, value):
        """Any digit (other than the 9 mask) or 3-letter run of `value` in a value-bearing field."""
        text = json.dumps({k: v for k, v in rec.items() if k not in ("ts", "rule", "scan_ms", "batch_size")}).lower()
        digits = {c for c in value if c.isdigit() and c != "9"}
        runs = {w[i:i + 3] for w in re.findall(r"[^\W\d_]+", value.lower()) for i in range(len(w) - 2)}
        return any(d in text for d in digits) or any(r in text for r in runs)

    def _splitter_case():
        live = split_alternatives(PHONE_RE.pattern)
        fx = split_alternatives(_FIXTURE_3ALT)
        if "|".join(live) != PHONE_RE.pattern or len(live) < 3:
            _fail(f"live split drifted ({len(live)} parts)")
        if "|".join(fx) != _FIXTURE_3ALT or len(fx) != 3:
            _fail(f"fixture split drifted ({len(fx)} parts)")
        if split_alternatives(r"a(b|c)|[|(]d|\|e|[]|]f") != ["a(b|c)", "[|(]d", r"\|e", "[]|]f"]:
            _fail("splitter mishandles groups / classes / escapes")
        for text, want in (("call 555-123-4567", "phone_alt1"), ("+15551234567", "phone_alt2"),
                           ("+44 20 7946 0958", "phone_alt3")):
            m = re.search(_FIXTURE_3ALT, text)
            got = _phone_rule(text, m.start(), _FIXTURE_3ALT)
            if got != want:
                _fail(f"{text!r} labelled {got}, want {want}")
        m = PHONE_RE.search("555-123-4567")
        if _phone_rule("555-123-4567", m.start()) != "phone_alt1":
            _fail("live pattern labelling broke")
    add("telemetry: alternative splitter joins back to PHONE_RE exactly (live + 3-alt fixture); labels alt1/2/3",
        _splitter_case, False)

    def _walk_parity_case():
        row = {"bio": "x", "metadata": {"a": {"b": ["p", {"c": "q"}]}, "d": "r"}, "name": "n"}
        twin = [(p, s) for col, v in row.items() for p, _, s in _walk_masked(v, str(col), "m")]
        if twin != list(_walk(row)):
            _fail("the masked walk's paths differ from _walk: refusal messages would change")
        masked = [mk for col, v in row.items() for _, mk, _ in _walk_masked(v, str(col), _label_col("person", col))]
        if masked != ["bio", "metadata.*", "metadata.*.*", "metadata.*.*[0]", "metadata.*.*[1].*", "metadata.*.*[1].*",
                      "metadata.*", "metadata.*", "name"]:
            _fail(f"masked paths {masked}")
    add("telemetry: masked walk yields _walk's exact paths (messages unchanged) and masks every nested key",
        _walk_parity_case, False)

    def _no_value_case():
        g["PHONE_RE"], live_re = re.compile(_FIXTURE_3ALT), g["PHONE_RE"]   # #277 shape, so +44 is refused
        _clear()
        inputs = [("+44 20 7946 0958", "phone_alt3", "+99 99 9999 9999"),
                  ("555-123-4567", "phone_alt1", "999-999-9999"),
                  ("ivan.petrov@yandex.ru", "email", "aaaa.aaaaaa@aaaaaa.aa")]
        try:
            for value, _, _ in inputs:
                try:
                    guard_body("/person", [{"name": "ok"}, {"name": "n", "bio": f"reach me: {value}"}, {"name": "z"}])
                    _fail(f"{value!r} not refused")
                except PIIViolation as e:
                    if value in str(e):
                        _fail("refusal message changed shape")
        finally:
            g["PHONE_RE"] = live_re
        recs = _read_tel()
        if len(recs) != 3:
            _fail(f"{len(recs)} records for 3 refusals")
        base = {"ts", "table", "path", "rule", "batch_size", "caller", "shape", "scan_ms"}
        for (value, rule, shape), r in zip(inputs, recs):
            if set(r) != base | ({"asset_code"} if rule == "email" else {"prose_hint"}):
                _fail(f"unexpected fields {sorted(r)}")
            if (r["rule"], r["shape"], r["table"], r["path"], r["batch_size"]) != (rule, shape, "person", "bio", 3):
                _fail(f"record {r} != {(rule, shape, 'person', 'bio', 3)}")
            if _leaks(r, value) or not isinstance(r["scan_ms"], (int, float)):
                _fail(f"value leaked or scan_ms missing: {r}")
    add("telemetry: refusals of +44 20 7946 0958 / 555-123-4567 / an email record rule + shape, never the value",
        _no_value_case, False)

    def _key_table_leak_case():
        _clear()
        cases = [("person", {"name": "n", "metadata": {"Jane Q Doe (Acme, NYC)": "555-123-4567"}}, "Jane Q Doe (Acme, NYC)",
                  ("person", "metadata.*")),
                 ("person", {"name": "n", "metadata": {"2125550134": "call 555-123-4567"}}, "2125550134",
                  ("person", "metadata.*")),
                 ("person", {"name": "n", "metadata": {"notes": ["a", {"Jane Doe home": "555.123.4567"}]}}, "Jane Doe home",
                  ("person", "metadata.*[1].*")),
                 ("person", {"jane@acme.com": "x"}, "jane@acme.com", ("person", "<unlisted>")),
                 ("jane.doe@acme.com", {"x": 1}, "jane.doe@acme.com", ("<unlisted>", ""))]
        for table, row, secret, _ in cases:
            try:
                guard(table, row)
                _fail(f"{secret!r} case not refused")
            except PIIViolation:
                pass
        recs = _read_tel()
        if len(recs) != len(cases):
            _fail(f"{len(recs)} records for {len(cases)} refusals")
        for (_, _, secret, want), r in zip(cases, recs):
            if (r["table"], r["path"]) != want or _leaks(r, secret):
                _fail(f"key/table leak: {(r['table'], r['path'])} for {secret!r}")
    add("telemetry: a name key, a bare-digit key, a nested key, an email column and an email-as-table never surface",
        _key_table_leak_case, False)

    def _hints_case():
        g["PHONE_RE"], live_re = re.compile(_FIXTURE_3ALT), g["PHONE_RE"]
        _clear()
        try:
            for text in ("revenue up +12 345 678 EUR", "office +44 20 7946 0958", "revenue grew +44 20 7946 0958 last",
                         "+44 20 7946 0958 users", "logo@2x.png", "ivan.petrov@yandex.ru"):
                try:
                    guard("person", {"name": "n", "bio": text})
                except PIIViolation:
                    pass
        finally:
            g["PHONE_RE"] = live_re
        got = [(r["rule"], r.get("prose_hint"), r.get("asset_code")) for r in _read_tel()]
        if got != [("phone_alt3", True, None), ("phone_alt3", False, None), ("phone_alt3", True, None),
                   ("phone_alt3", True, None), ("email", None, True), ("email", None, False)]:
            _fail(f"hints {got}")
    add("telemetry: prose_hint / asset_code booleans classify in memory (numeric prose, asset-shaped email)",
        _hints_case, False)

    def _unwritable_case():
        bad = {"name": "n", "bio": "555-123-4567"}
        want = None
        try:
            guard("person", bad)
        except PIIViolation as e:
            want = str(e)
        saved_path, saved_shape = g["TELEMETRY_PATH"], g["_shape"]
        try:
            g["TELEMETRY_PATH"] = os.path.join(os.devnull, "no", "pii.jsonl")       # cannot be created
            for broken in (False, True):
                if broken:
                    g["_shape"] = lambda s: 1 / 0                                    # telemetry itself throws
                try:
                    guard("person", bad)
                    _fail("refusal lost when telemetry failed")
                except PIIViolation as e:
                    if want is None or str(e) != want:
                        _fail("refusal message changed when telemetry failed")
        finally:
            g["TELEMETRY_PATH"], g["_shape"] = saved_path, saved_shape
    add("telemetry: an unwritable path or a telemetry exception leaves the refusal intact (same message)",
        _unwritable_case, False)

    def _stub_req():
        saved = (g["_send"], g["load_key"])
        g["_send"], g["load_key"] = (lambda *a, **k: (201, "")), (lambda: "test-key")
        return saved

    def _ok_sample_case():
        _clear()
        g["_OK_ROWS"] = 0
        for i in range(OK_SAMPLE_EVERY * 2):
            guard("topic", {"name": f"Clean topic {i}"})                 # guard alone is not a write
        if _read_tel():
            _fail("guard() outside req() wrote ok_sample")
        saved = _stub_req()
        try:
            for i in range(OK_SAMPLE_EVERY * 2 + 1):
                req("POST", "/topic", {"name": f"Clean topic {i}", "description": "agents at trade shows"},
                    prefer="resolution=merge-duplicates")
        finally:
            g["_send"], g["load_key"] = saved
        recs = _read_tel()
        if len(recs) != 2 or any(set(r) != {"ts", "rule", "table", "scan_ms"} or r["rule"] != "ok_sample" for r in recs):
            _fail(f"ok_sample records wrong: {recs}")
    add("telemetry: every 50th clean row req() sends writes one content-free ok_sample; guard()/write() pre-check don't",
        _ok_sample_case, False)

    def _fault_case():
        bad = {"name": "n", "bio": "555-123-4567"}
        try:
            guard("person", bad)
        except PIIViolation as e:
            want = str(e)
        saved_req = _stub_req()
        saved_strf, saved_argv = time.strftime, sys.argv
        try:
            for fault in ("strftime", "argv"):
                if fault == "strftime":
                    def _clock_fault(*a):
                        raise RuntimeError("clock fault")
                    time.strftime = _clock_fault
                else:
                    time.strftime = saved_strf
                    del sys.argv
                g["_OK_ROWS"] = OK_SAMPLE_EVERY - 1                       # the next clean row samples
                st, _ = req("POST", "/topic", {"name": "clean"}, prefer="resolution=merge-duplicates")
                if st != 201:
                    _fail(f"{fault}: a clean row failed")
                try:
                    guard("person", bad)
                    _fail(f"{fault}: refusal lost")
                except PIIViolation as e:
                    if str(e) != want:
                        _fail(f"{fault}: refusal message changed")
        finally:
            time.strftime, sys.argv = saved_strf, saved_argv
            g["_send"], g["load_key"] = saved_req
    add("telemetry: fault injection (strftime raises; no sys.argv) never blocks a clean row or changes a refusal",
        _fault_case, False)

    def _rule_labels_case():
        _clear()
        thunks = [lambda: guard("person", {"email": "x"}), lambda: guard("topic", {"owner_ssn": "1"}),
                  lambda: guard("secrets", {"x": 1}), lambda: guard("person", "not a dict")]
        for t in thunks:
            try:
                t()
            except PIIViolation:
                pass
        got = [(r["rule"], r["table"], r["path"]) for r in _read_tel()]
        if got != [("forbidden_column", "person", "email"), ("not_allowlisted", "topic", "<unlisted>"),
                   ("no_allowlist", "<unlisted>", ""), ("body_type", "person", "")]:
            _fail(f"rule labels {got}")
    add("telemetry: column / table / body-type refusals carry their rule label", _rule_labels_case, False)

    def _switch_case():
        bad = {"name": "n", "bio": "555-123-4567"}
        for off in ("env", "api"):
            _clear()
            if off == "env":
                os.environ["SPINE_TELEMETRY"] = "off"
            else:
                telemetry(False)
            try:
                guard("person", bad)
                _fail("switch weakened the guard")
            except PIIViolation:
                pass
            finally:
                os.environ.pop("SPINE_TELEMETRY", None)
                telemetry(True)
            if _read_tel():
                _fail(f"telemetry written with the {off} switch off")
    add("telemetry: SPINE_TELEMETRY=off and telemetry(False) stop recording, never refusing", _switch_case, False)

    failures = 0
    for name, fn, expect in cases:
        try:
            fn()
            got = False
        except PIIViolation:
            got = True
        ok = got == expect
        failures += 0 if ok else 1
        print(f"  {'✓' if ok else '✗'} {name}")
    g["TELEMETRY_PATH"] = real_tel
    g["_TELEMETRY_ON"] = saved_switch[0]
    if saved_switch[1] is not None:
        os.environ["SPINE_TELEMETRY"] = saved_switch[1]
    n = len(cases)
    print(f"selftest: {n - failures}/{n} guard cases pass")
    return failures == 0


def main(argv: list[str]) -> int:
    if "--selftest" in argv:
        return 0 if selftest() else 1
    if "--check-writers" in argv:   # YED-595: the deny-by-default boundary check (spine_boundary.py)
        import spine_boundary
        return spine_boundary.main([])
    print(__doc__)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except PIIViolation as e:
        print(f"PIIViolation: {e}", file=sys.stderr)
        sys.exit(PIIViolation.exit_code)
