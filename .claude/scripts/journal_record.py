#!/usr/bin/env python3
"""journal_record: check a build-journal decision record's citations, assign its tier, and check the entry.

A decision record (one JSON per day, drafted from `journal_pack.py` output) is EXTRACTIVE (YED-597): each field is
null ("not on record") or a list of {source, quote}, where `source` names a `=== SOURCE <id> ===` block in the day's
pack and `quote` is copied from it. There is no free-text value: the entry is drafted from the quotes themselves,
so nothing can be "verified" that the quotes don't say. Older records with {value, evidence} are read for their
evidence only; the value is ignored and flagged.

The check confirms each quote exists in its source (same normaliser as quote-match-v1, substrate._qm_norm) and marks
the field `cited`. That is all it proves: a quote exists. It is not an entailment check, and the label no longer
claims more (the old "verified" passed 276 of 276 fields and rejected 0, so it measured nothing).

Tier (the council's rule, 5 Dec): a day is a decision memo when trigger, decided_by and (alternatives or tradeoff)
are all cited; otherwise it is a build log.

check-entry: every number, PR id (#N) and issue id (YED-N, GTM-N) in the drafted entry must appear inside a quote
cited for that day. This checks what actually ships.

Record fields: trigger, proposed_by, decided_by, choice, alternatives, tradeoff, result, baseline, open,
influences (list of {what, how_used, evidence}).

    python3 .claude/scripts/journal_record.py check RECORD.json PACK.md     # prints verdicts, writes RECORD.checked.json
    python3 .claude/scripts/journal_record.py check-all RECORDS_DIR PACKS_DIR
    python3 .claude/scripts/journal_record.py check-entry ENTRY.md RECORD.checked.json   # exit 4 on an uncited fact
    python3 .claude/scripts/journal_record.py --selftest
"""
from __future__ import annotations
import json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from substrate import _qm_norm  # noqa: E402  (one definition of "the same words")

FIELDS = ("trigger", "proposed_by", "decided_by", "choice", "alternatives", "tradeoff", "result", "baseline", "open")
MEMO_NEEDS = ("trigger", "decided_by")
MEMO_ONE_OF = ("alternatives", "tradeoff")
SRC_RE = re.compile(r"^=== SOURCE (.+?) ===$", re.M)
MIN_WORDS = 3


def split_pack(text: str) -> dict[str, str]:
    out, marks = {}, list(SRC_RE.finditer(text))
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        out[m.group(1)] = text[m.end():end]
    return out


def check_evidence(ev: list, blocks: dict[str, str]) -> list[dict]:
    """Return each evidence item with ok + reason. The prose block never counts as evidence for itself."""
    res = []
    for e in ev or []:
        src, q = (e or {}).get("source", ""), (e or {}).get("quote", "")
        if src == "prose":
            res.append({**e, "ok": False, "reason": "prose_is_not_evidence"})
        elif src not in blocks:
            res.append({**e, "ok": False, "reason": "unknown_source"})
        elif len(_qm_norm(q).split()) < MIN_WORDS:
            res.append({**e, "ok": False, "reason": "quote_too_short"})
        elif _qm_norm(q) not in _qm_norm(blocks[src]):
            res.append({**e, "ok": False, "reason": "quote_not_in_source"})
        else:
            res.append({**e, "ok": True})
    return res


def _evidence(item) -> tuple[list, bool]:
    """(evidence list, value_ignored) for a new extractive field (a list) or an older {value, evidence} field."""
    if isinstance(item, list):
        return item, False
    if isinstance(item, dict):
        return item.get("evidence") or [], item.get("value") not in (None, "", [])
    return [], False


def check(record: dict, pack: str) -> dict:
    blocks = split_pack(pack)
    out = {"date": record.get("date"), "fields": {}, "influences": [], "values_ignored": []}
    for f in FIELDS:
        ev_in, ignored = _evidence(record.get(f))
        if ignored:
            out["values_ignored"].append(f)
        if not ev_in:
            out["fields"][f] = {"cited": False, "quotes": [], "status": "not_on_record"}
            continue
        ev = check_evidence(ev_in, blocks)
        ok = [e for e in ev if e["ok"]]
        out["fields"][f] = {"cited": bool(ok), "quotes": [e["quote"] for e in ok], "evidence": ev,
                            "status": "cited" if ok else "uncited"}
    for inf in record.get("influences") or []:
        ev = check_evidence(inf.get("evidence"), blocks)
        out["influences"].append({**{k: v for k, v in inf.items() if k != "evidence"}, "evidence": ev,
                                  "cited": any(e["ok"] for e in ev)})
    c = {f for f, x in out["fields"].items() if x["cited"]}
    out["tier"] = "memo" if all(f in c for f in MEMO_NEEDS) and any(f in c for f in MEMO_ONE_OF) else "log"
    out["uncited"] = sorted(f for f, x in out["fields"].items() if x["status"] == "uncited") + \
        [f"influence:{i.get('what','?')}" for i in out["influences"] if not i["cited"]]
    return out


FACT_RE = re.compile(r"(?<![\w#-])(?:#\d+|(?:YED|GTM)-\d+|\d[\d,]*(?:\.\d+)?%?)(?![\w-])")


def check_entry(entry: str, checked: dict) -> list[dict]:
    """Every number, #PR and YED-/GTM- id in the entry must appear inside a cited quote for that day."""
    cited = " ".join(_qm_norm(q) for x in checked.get("fields", {}).values() for q in x.get("quotes", []))
    cited += " " + " ".join(_qm_norm(e["quote"]) for i in checked.get("influences", []) for e in i.get("evidence", [])
                            if e.get("ok"))
    out = []
    for m in FACT_RE.finditer(entry):
        tok = m.group()
        if f" {_qm_norm(tok).strip()} " not in f" {cited} ":     # whole words, same normaliser as the quotes
            out.append({"fact": tok, "context": entry[max(0, m.start() - 50):m.end() + 30].replace("\n", " ")})
    return out


def summary_line(c: dict) -> str:
    v = [f for f, x in c["fields"].items() if x["cited"]]
    ign = f" values_ignored={','.join(c['values_ignored'])}" if c.get("values_ignored") else ""
    return (f"{c['date']}: {c['tier']:4} cited={len(v)}/{len(FIELDS)} "
            f"influences={sum(i['cited'] for i in c['influences'])}/{len(c['influences'])} "
            f"uncited={','.join(c['uncited']) or '-'}{ign}")


def selftest() -> int:
    pack = ("=== SOURCE prose ===\nThe old entry says the gate stalled.\n"
            "=== SOURCE pipeline#7 ===\nWhy: nothing wrote verdicts, so every claim stalled. Alex chose a deterministic check "
            "over a nightly LLM judge. PR #7 cut the queue from 120 to 40.\n")
    rec = {"date": "2026-01-02",
           "trigger": [{"source": "pipeline#7", "quote": "nothing wrote verdicts, so every claim stalled"}],
           "decided_by": [{"source": "pipeline#7", "quote": "Alex chose a deterministic check"}],
           "alternatives": [{"source": "pipeline#7", "quote": "over a nightly LLM judge"}],
           "result": [{"source": "pipeline#7", "quote": "pass rate rose to 90 percent"}],
           "open": [{"source": "prose", "quote": "The old entry says the gate stalled"}],
           "influences": [{"what": "a talk", "evidence": [{"source": "pipeline#9", "quote": "a talk we heard"}]}]}
    c = check(rec, pack)
    old = {"date": "2026-01-02", "result": {"value": "pass rate rose from 40% to 90% after the fix",
                                            "evidence": [{"source": "pipeline#7", "quote": "nothing wrote verdicts"}]}}
    co = check(old, pack)
    good = "Nothing wrote verdicts, so every claim stalled. PR #7 cut the queue from 120 to 40."
    bad = "PR #7 cut the queue from 120 to 40, and the pass rate rose to 90% (YED-12)."
    t = [
        ("memo when trigger, owner and alternative are cited", c["tier"] == "memo"),
        ("a quote not in its source is uncited", c["fields"]["result"]["status"] == "uncited"),
        ("the prose cannot vouch for itself", c["fields"]["open"]["status"] == "uncited"),
        ("an unknown source fails", not c["influences"][0]["cited"]),
        ("empty field is not_on_record", c["fields"]["baseline"]["status"] == "not_on_record"),
        ("drop the alternative -> log", check({**rec, "alternatives": None}, pack)["tier"] == "log"),
        ("case and punctuation do not matter", check_evidence([{"source": "pipeline#7", "quote": "ALEX chose a deterministic-check"}],
                                                              split_pack(pack))[0]["ok"]),
        ("YED-597: an old record's free-text value is ignored and flagged; only its quote is kept",
         co["values_ignored"] == ["result"] and co["fields"]["result"]["quotes"] == ["nothing wrote verdicts"]
         and "value" not in co["fields"]["result"]),
        ("check-entry: facts inside cited quotes pass", check_entry(good, check({**rec, "result": [
            {"source": "pipeline#7", "quote": "PR #7 cut the queue from 120 to 40"}]}, pack)) == []),
        ("check-entry: an invented 90% and an uncited YED id fail; cited #7, 120, 40 pass",
         sorted(x["fact"] for x in check_entry(bad, check({**rec, "result": [
             {"source": "pipeline#7", "quote": "PR #7 cut the queue from 120 to 40"}]}, pack))) == ["90%", "YED-12"]),
    ]
    for name, ok in t:
        print(("  ok  " if ok else "  FAIL ") + name)
    bad_ = [n for n, ok in t if not ok]
    print(f"selftest: {len(t) - len(bad_)}/{len(t)}")
    return 1 if bad_ else 0


def main(argv: list[str]) -> int:
    if not argv or argv[0] == "--selftest":
        return selftest()
    if argv[0] == "check":
        rec, pack = json.load(open(argv[1])), open(argv[2]).read()
        c = check(rec, pack)
        json.dump(c, open(argv[1].replace(".json", ".checked.json"), "w"), indent=2)
        print(summary_line(c))
        return 0
    if argv[0] == "check-all":
        rdir, pdir = argv[1], argv[2]
        for f in sorted(os.listdir(rdir)):
            if f.endswith(".json") and not f.endswith(".checked.json"):
                d = f[:-5]
                p = os.path.join(pdir, f"{d}.md")
                if os.path.exists(p):
                    main(["check", os.path.join(rdir, f), p])
        return 0
    if argv[0] == "check-entry":
        found = check_entry(open(argv[1]).read(), json.load(open(argv[2])))
        for x in found:
            print(f"  ✗ uncited fact {x['fact']!r}: …{x['context']}…")
        print(f"check-entry: {len(found)} uncited fact(s)")
        return 4 if found else 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
