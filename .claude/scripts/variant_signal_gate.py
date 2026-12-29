#!/usr/bin/env python3
"""variant_signal_gate.py — Eric P1 fact-before-prose + abstain-empty, as code (E-09, YED-220).

The model only turns facts a structured source has already proven into prose — it never
establishes a fact. Each A/B outreach variant must cite its signal: the **source URL from
the research brief's Evidence Set** (the URL-carrying evidence ledger, per event-research
Step 3 / ADR-5), plus the person/topic block it sits in. With no cited signal the variant
field is the EMPTY STRING and nothing ships. Abstain is "", never "N/A", never a hedge.
Dates, counts, and enums are computed in code from the source's machine values.

The cited anchor is verifiable: `gate_variant` checks that the cited URL appears in the
brief's Evidence Set — the same source-check discipline the output evaluator applies to
claims. An invented citation fails the gate exactly like a missing one.

Source: docs/archive/notes/eric-coldoutboundskills-harvest-2026-09-24.md §3 row 1
(coldoutboundskills `clay-playbooks/SKILL.md` rules 2–4). Citation scheme re-pointed from
row ids to Evidence-Set URLs per Alex's PR #243 second-look review (briefs are Notion
pages with sections, not rows with ids — a row-id scheme would force invented citations).

The gate for real notes (YED-671):
  python3 .claude/scripts/variant_signal_gate.py check --notes NOTES.json --evidence EVIDENCE.md
NOTES.json is a list of the notes about to be written, one per variant field:
  [{"field": "Dana Okafor / A", "text": "<the note>", "source_url": "<Evidence Ledger url>"},
   {"field": "Dana Okafor / B", "text": "", "source_url": null}]
EVIDENCE.md is the event's Evidence Set as /event-deep-research Step 4.2a saved it
(.claude/.state/research/<slug>.evidence.md). A URL is citable only when it is the `url:` of a
web-verified Evidence Ledger row there, read by the same parser that stages those rows as claims
(substrate.parse_ledger). Links in the Scan head or in prose, email-signal rows and notion-prior rows
are not citable. The match is exact. Each note must pass `gate_variant` and be at most 200 characters
(PLAT-05). Prints JSON, naming for each shipped note the ledger(s) its URL sits in. Exit 0 = every
note ships or abstains; exit 4 = at least one fails (nothing is written to Notion until it is fixed
or emptied); exit 2 = unreadable input, or an evidence file with no Evidence Ledger rows at all.
`source_quoted: false` on a shipped note means its row has no fetched quote (an unapproved candidate):
the URL is in the ledger, the claim is not yet verified, so open the source before the note goes out.

Regression tests (fixtures only; they prove the gate's logic, not a note):
               python3 .claude/scripts/test_variant_signal_gate.py
Selftest:      python3 .claude/scripts/variant_signal_gate.py --selftest
"""
import argparse
import datetime
import json
import re
import sys

# The abstain value — the ONLY sanctioned representation of an absent variant field.
EMPTY = ""

# Strings that look like an abstain but are not the abstain. Never ship these.
HEDGES = frozenset({
    "n/a", "na", "n.a", "n.a.", "unknown", "unk", "tbd", "tbc",
    "to be determined", "not applicable", "none available", "no signal",
    "-", "--", "—", "?", "todo", "pending",
})


def is_hedge(value):
    """True when value is one of the forbidden placeholder strings (case/period-insensitive)."""
    if not isinstance(value, str):
        return False
    v = value.strip().casefold().rstrip(".! ")
    return v in HEDGES


def evidence_urls(evidence_set):
    """The set of Evidence-Set URLs a variant may cite. Rows are the brief's URL-carrying
    evidence ledger (dicts with a "url" key; may also carry tier/source/date)."""
    try:
        return {r["url"] for r in evidence_set}
    except (TypeError, KeyError) as e:
        raise ValueError(f"evidence_set must be dicts with a 'url' key: {e}") from e


def gate_variant(text, source_url, evidence_set):
    """Verdict for one variant field against the brief's Evidence Set.

    source_url: the Evidence-Set URL the variant was built from (the citation anchor),
    evidence_set: iterable of Evidence-Set row dicts. Returns {"verdict", "reason"}:

    - "ship":    cites a URL present in the Evidence Set and carries prose built from it
    - "abstain": no cited URL and the field is the empty string — correct; ships empty
    - "fail":    no cited URL but the field carries prose or a hedge (nothing ships);
                 cites a URL while the field is empty (citation without output); or cites
                 a URL that is NOT in the Evidence Set — an invented citation is worse
                 than no citation
    """
    cited = source_url in evidence_urls(evidence_set)  # None is never an Evidence-Set URL
    if cited:
        if text is None or text.strip() == "":
            return {"verdict": "fail",
                    "reason": f"cites {source_url!r} but the field is empty — build the prose from the cited source, or drop the citation and abstain"}
        if is_hedge(text):
            return {"verdict": "fail",
                    "reason": f"hedge {text!r} with a citation is still nothing shipped — abstain is the empty string"}
        return {"verdict": "ship", "reason": f"prose built from cited Evidence-Set source {source_url!r}"}
    if text is None or text.strip() == "":
        return {"verdict": "abstain",
                "reason": "no cited Evidence-Set source and the field is the empty string — nothing ships (correct abstain)"}
    if is_hedge(text):
        return {"verdict": "fail",
                "reason": f"hedge {text!r} masquerading as an abstain — abstain is the empty string"}
    return {"verdict": "fail",
            "reason": "prose with no cited Evidence-Set source — the model never establishes a fact; nothing ships"}


def run_variants(variants, evidence_set):
    """Gate a batch of variants. Each is a dict {field, text, source_url}; returns
    [{field, source_url, verdict, reason}] in input order."""
    results = []
    for v in variants:
        res = gate_variant(v["text"], v["source_url"], evidence_set)
        results.append({"field": v["field"], "source_url": v["source_url"], **res})
    return results


def fmt_date(iso_date):
    """Compute the display date from a machine ISO value — never retype dates as prose.
    Absent input → the empty-string abstain."""
    if iso_date is None or iso_date == "":
        return EMPTY
    try:
        d = datetime.date.fromisoformat(str(iso_date))
    except ValueError as e:
        raise ValueError(f"fmt_date: {iso_date!r} is not an ISO date — dates arrive as machine values, never as prose") from e
    return f"{d.strftime('%B')} {d.day}, {d.year}"


def fmt_count(n, singular, plural=None):
    """Compute the display count from a machine integer — never retype counts as prose.
    Absent input → the empty-string abstain."""
    if n is None or n == "":
        return EMPTY
    if isinstance(n, bool) or not isinstance(n, int):
        raise ValueError(f"fmt_count: {n!r} is not an int — counts arrive as machine values, never as prose")
    plural = plural if plural is not None else singular + "s"
    return f"{n:,} {singular if n == 1 else plural}"


def fmt_enum(value, allowed, label="enum"):
    """Validate an enum field against its allowed set — enums arrive as machine values.
    Absent input → the empty-string abstain; out-of-set value raises."""
    if value is None or value == "":
        return EMPTY
    if value not in allowed:
        raise ValueError(f"fmt_{label}: {value!r} is not one of {sorted(allowed)}")
    return value


_NUM_RE = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?")


def unverified_numbers(text, source_row):
    """Numbers stated in prose that the cited source does not back.

    The executable half of fact-before-prose: every number in a variant's prose must
    trace to a machine value in its cited Evidence-Set row (as a number, or as a
    substring of one of the row's string values — "70" traces to "70% of pilots die").
    The row's citation keys ("url", "id") never back numbers: a URL is the anchor, not a
    fact — its digits cannot legitimize prose. Returns the list of untraced number
    tokens; empty list = every number is sourced. Generators run this before shipping;
    the presentation channel's own constants (e.g. the 200-char cap) are the caller's
    business and never pass through here.
    """
    backed = set()
    for k, v in (source_row.items() if isinstance(source_row, dict) else [(None, source_row)]):
        if k in ("url", "id"):
            continue
        if isinstance(v, bool):
            continue
        if isinstance(v, (int, float)):
            backed.add(str(v))
        for tok in _NUM_RE.findall(str(v)):
            backed.add(tok.replace(",", ""))
            backed.add(str(int(float(tok))) if _is_decimal(tok) else tok)
    unverified = []
    for tok in _NUM_RE.findall(text):
        clean = tok.replace(",", "")
        if clean not in backed:
            unverified.append(tok)
    return unverified


def _is_decimal(tok):
    return "." in tok


# --- check: the gate run on the real notes (YED-671) ------------------------

NOTE_CAP = 200          # PLAT-05: LinkedIn free-plan connection-request note limit. Not a flag on purpose.


def check_notes(notes, ledger_rows, cap=NOTE_CAP):
    """Gate every note against the Evidence Ledger rows it may cite, and against the character cap.

    notes: [{field, text, source_url}]. ledger_rows: dicts with "url", "tier" and "entity" (the shape
    substrate.parse_ledger returns); only web_verified rows are citable. Returns {"results", "summary"}.
    A result fails when gate_variant fails or the text is longer than cap. Length is counted on the
    text as given, spaces and punctuation included, in UTF-16 units (the stricter count: an emoji is 2).
    Raises ValueError on a malformed note, so a record that cannot be checked is never reported as passed."""
    citable, quoted = {}, set()
    for r in ledger_rows:
        if r.get("tier") == "web_verified" and r.get("url"):
            citable.setdefault(r["url"], [])
            if r.get("entity") and r["entity"] not in citable[r["url"]]:
                citable[r["url"]].append(r["entity"])
            if r.get("quote"):
                quoted.add(r["url"])
    evidence = [{"url": u} for u in citable]
    results, seen = [], set()
    for i, note in enumerate(notes):
        if not isinstance(note, dict) or set(note) != {"field", "text", "source_url"}:
            raise ValueError(f"note {i}: each note is an object with exactly field, text and source_url")
        field, text, url = note["field"], note["text"], note["source_url"]
        if not isinstance(field, str) or not field.strip():
            raise ValueError(f"note {i}: field names the person and variant, e.g. 'Dana Okafor / A'")
        if field.strip() in seen:
            raise ValueError(f"note {i}: two notes are named {field.strip()!r}; one note per variant field")
        seen.add(field.strip())
        if not isinstance(text, str):
            raise ValueError(f"note {i} ({field}): text must be a string (the empty string to abstain)")
        if url is not None and (not isinstance(url, str) or not url.strip()):
            raise ValueError(f"note {i} ({field}): source_url must be a URL, or null to abstain")
        url = url.strip() if url else None
        res = gate_variant(text, url, evidence)
        chars = len(text.encode("utf-16-le")) // 2
        reasons = [] if res["verdict"] != "fail" else [res["reason"]]
        if chars > cap:
            reasons.append(f"{chars} characters, {chars - cap} over the {cap}-character cap")
        verdict = "fail" if reasons else res["verdict"]
        results.append({"field": field.strip(), "source_url": url, "ledgers": citable.get(url, []),
                        # False: the row has no fetched quote, so it is an unapproved candidate (Step 3.5); open the source
                        "source_quoted": url in quoted if url in citable else None, "chars": chars,
                        "verdict": verdict, "reason": "; ".join(reasons) or res["reason"]})
    count = lambda v: sum(r["verdict"] == v for r in results)      # noqa: E731
    return {"check": "connection_notes", "cap": cap, "results": results,
            "summary": {"notes": len(results), "ship": count("ship"), "abstain": count("abstain"),
                        "fail": count("fail"), "citable_urls": len(citable)}}


def _no_duplicate_keys(pairs):
    """json.load keeps the last of two equal keys; a hidden first "text" would go unchecked."""
    keys = [k for k, _ in pairs]
    dup = sorted({k for k in keys if keys.count(k) > 1})
    if dup:
        raise ValueError(f"duplicate key(s) {dup} in one note")
    return dict(pairs)


def cmd_check(argv):
    p = argparse.ArgumentParser(prog="variant_signal_gate.py check")
    p.add_argument("--notes", required=True, help="JSON list of {field, text, source_url}")
    p.add_argument("--evidence", required=True,
                   help="the event's Evidence Set file (.claude/.state/research/<slug>.evidence.md)")
    a = p.parse_args(argv)
    try:
        import os
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from substrate import parse_ledger      # the parser that stages these rows as claims: one reading of a ledger
        notes = json.load(open(a.notes, encoding="utf-8"), object_pairs_hook=_no_duplicate_keys)
        if not isinstance(notes, list) or not notes:
            raise ValueError("--notes must be a non-empty JSON list")
        rows, skipped = parse_ledger(open(a.evidence, encoding="utf-8").read())
        if not rows and not skipped:        # no ledger row of any tier: the wrong file, so nothing can be checked
            raise ValueError(f"{a.evidence} has no Evidence Ledger rows; is it the event's .evidence.md?")
        out = check_notes(notes, rows)
    except (OSError, ValueError) as e:      # json.JSONDecodeError and UnicodeDecodeError are ValueErrors
        print(f"variant_signal_gate check: {e}", file=sys.stderr)
        return 2
    print(json.dumps(out | {"notes_file": a.notes, "evidence": a.evidence}, indent=1, ensure_ascii=False))
    return 4 if out["summary"]["fail"] else 0


# --- selftest -------------------------------------------------------------

def _selftest():
    evidence = [
        {"url": "https://example.com/dana-agent-keynote",
         "source": "SignalFest keynote abstract",
         "block": "Dana Okafor — person block",
         "fact": "Keynote on evaluation-driven agent rollouts", "date": "2026-11-12"},
        {"url": "https://example.com/dana-pilots-post",
         "source": "LinkedIn post",
         "block": "Dana Okafor — person block",
         "fact": "70% of agent pilots die before production", "date": "2026-10-20"},
    ]
    cases = [
        ("no cited source + prose → fail", "fail",
         gate_variant("Great keynote!", None, evidence)["verdict"]),
        ("no cited source + empty → abstain", "abstain",
         gate_variant(EMPTY, None, evidence)["verdict"]),
        ("no cited source + hedge → fail", "fail",
         gate_variant("N/A", None, evidence)["verdict"]),
        ("hedge dash rejected", "fail",
         gate_variant("—", None, evidence)["verdict"]),
        ("cited Evidence-Set URL + prose → ship", "ship",
         gate_variant("Your SignalFest keynote on agent evaluation — does it survive contact with production?",
                      "https://example.com/dana-agent-keynote", evidence)["verdict"]),
        ("URL not in the Evidence Set → fail", "fail",
         gate_variant("prose", "https://example.com/not-in-brief", evidence)["verdict"]),
        ("cited URL + empty field → fail", "fail",
         gate_variant(EMPTY, "https://example.com/dana-agent-keynote", evidence)["verdict"]),
        ("cited URL + hedge → fail", "fail",
         gate_variant("TBD", "https://example.com/dana-agent-keynote", evidence)["verdict"]),
        ("fmt_date computes from machine value", "November 12, 2026",
         fmt_date("2026-11-12")),
        ("fmt_date absent → empty abstain", EMPTY, fmt_date(None)),
        ("fmt_count computes from machine value", "1 talk", fmt_count(1, "talk")),
        ("fmt_count absent → empty abstain", EMPTY, fmt_count(None, "talk")),
        ("fmt_enum passes an allowed value", "sales_led",
         fmt_enum("sales_led", {"sales_led", "plg", "partner"}, "gtm_motion")),
        ("unverified_numbers flags an unsourced number", ["99"],
         unverified_numbers("70% of pilots die — you said 99%", evidence[1])),
        ("unverified_numbers passes a sourced number", [],
         unverified_numbers("You posted that 70% of agent pilots die", evidence[1])),
        ("URL digits never back prose numbers", ["4042"],
         unverified_numbers("See unit 4042", {"url": "https://example.com/row-4042",
                                              "fact": "no digits in this fact"})),
        ("is_hedge catches TBD", True, is_hedge("TBD")),
    ]
    rows = [{"url": "https://example.com/dana-agent-keynote", "tier": "web_verified", "entity": "Dana Okafor"},
            {"url": "https://example.com/dana-thread", "tier": "email_signal", "entity": "Dana Okafor"}]
    one = lambda text, url: check_notes([{"field": "x", "text": text, "source_url": url}], rows)["results"][0]  # noqa: E731
    cases += [
        ("check: a cited note of 200 characters ships", "ship", one("a" * 200, rows[0]["url"])["verdict"]),
        ("check: a cited note of 201 characters fails", "fail", one("a" * 201, rows[0]["url"])["verdict"]),
        ("check: 199 letters plus one emoji is 201 and fails", "fail",
         one("a" * 199 + "\U0001F680", rows[0]["url"])["verdict"]),
        ("check: a URL in no ledger row fails", "fail", one("Your keynote", "https://example.com/other")["verdict"]),
        ("check: an email-signal row is not citable", "fail", one("Your note to me", rows[1]["url"])["verdict"]),
        ("check: an empty note with no citation abstains", "abstain", one("", None)["verdict"]),
        ("check: the result names the ledger the URL sits in", ["Dana Okafor"], one("Your keynote", rows[0]["url"])["ledgers"]),
    ]
    ok = 0
    for name, want, got in cases:
        passed = want == got
        ok += passed
        print(("  ✓ " if passed else "  ✗ ") + name + ("" if passed else f" — want {want!r}, got {got!r}"))
    print(f"selftest: {ok}/{len(cases)} passed")
    return ok == len(cases)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "check":      # before --selftest: a check never passes on fixtures
        sys.exit(cmd_check(sys.argv[2:]))
    if sys.argv[1:] == ["--selftest"]:
        sys.exit(0 if _selftest() else 1)
    print(__doc__)
    sys.exit(2)
