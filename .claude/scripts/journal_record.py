#!/usr/bin/env python3
"""journal_record: check a build-journal decision record against its evidence pack, and assign its tier.

A decision record (one JSON per day, drafted from `journal_pack.py` output) holds the facts the rewritten entry
may state. Every field is either null ("not on record") or carries evidence: a list of {source, quote}, where
`source` names a `=== SOURCE <id> ===` block in the day's pack and `quote` is copied from that block. This script
re-checks every quote with the same normaliser as quote-match-v1 (substrate._qm_norm), so a field survives only if
the record really says it. The rewrite is then allowed to state only verified fields; Alex's confirmations
(`alex_confirmed`) are the one other source, and they are labelled as his recollection on the page.

Tier (the council's rule, 5 Dec): a day is a decision memo when trigger, decided_by and (alternatives or tradeoff)
are all verified; otherwise it is a build log.

Record fields: trigger, proposed_by, decided_by, choice, alternatives, tradeoff, result, baseline, open,
influences (list of {what, how_used, evidence}). Fields with value null need no evidence.

    python3 .claude/scripts/journal_record.py check RECORD.json PACK.md     # prints verdicts, writes RECORD.checked.json
    python3 .claude/scripts/journal_record.py check-all RECORDS_DIR PACKS_DIR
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


def check(record: dict, pack: str) -> dict:
    blocks = split_pack(pack)
    out = {"date": record.get("date"), "fields": {}, "influences": []}
    for f in FIELDS:
        item = record.get(f) or {}
        if item.get("value") in (None, "", []):
            out["fields"][f] = {"value": None, "verified": False, "status": "not_on_record"}
            continue
        ev = check_evidence(item.get("evidence"), blocks)
        ok = any(e["ok"] for e in ev)
        out["fields"][f] = {"value": item["value"], "verified": ok, "evidence": ev,
                            "status": "verified" if ok else "unsupported"}
    for inf in record.get("influences") or []:
        ev = check_evidence(inf.get("evidence"), blocks)
        out["influences"].append({**inf, "evidence": ev, "verified": any(e["ok"] for e in ev)})
    v = {f for f, x in out["fields"].items() if x["verified"]}
    out["tier"] = "memo" if all(f in v for f in MEMO_NEEDS) and any(f in v for f in MEMO_ONE_OF) else "log"
    out["unsupported"] = sorted(f for f, x in out["fields"].items() if x["status"] == "unsupported") + \
        [f"influence:{i.get('what','?')}" for i in out["influences"] if not i["verified"]]
    return out


def summary_line(c: dict) -> str:
    v = [f for f, x in c["fields"].items() if x["verified"]]
    return (f"{c['date']}: {c['tier']:4} verified={len(v)}/{len(FIELDS)} "
            f"influences={sum(i['verified'] for i in c['influences'])}/{len(c['influences'])} "
            f"unsupported={','.join(c['unsupported']) or '-'}")


def selftest() -> int:
    pack = ("=== SOURCE prose ===\nThe old entry says the gate stalled.\n"
            "=== SOURCE pipeline#7 ===\nWhy: nothing wrote verdicts, so every claim stalled. Alex chose a deterministic check "
            "over a nightly LLM judge.\n")
    rec = {"date": "2026-01-02",
           "trigger": {"value": "claims stalled", "evidence": [{"source": "pipeline#7", "quote": "nothing wrote verdicts, so every claim stalled"}]},
           "decided_by": {"value": "Alex", "evidence": [{"source": "pipeline#7", "quote": "Alex chose a deterministic check"}]},
           "alternatives": {"value": "nightly LLM judge", "evidence": [{"source": "pipeline#7", "quote": "over a nightly LLM judge"}]},
           "result": {"value": "made up", "evidence": [{"source": "pipeline#7", "quote": "pass rate rose to 90 percent"}]},
           "open": {"value": "x", "evidence": [{"source": "prose", "quote": "The old entry says the gate stalled"}]},
           "influences": [{"what": "a talk", "evidence": [{"source": "pipeline#9", "quote": "a talk we heard"}]}]}
    c = check(rec, pack)
    t = [
        ("memo when trigger, owner and alternative verify", c["tier"] == "memo"),
        ("an invented result is unsupported", c["fields"]["result"]["status"] == "unsupported"),
        ("the prose cannot vouch for itself", c["fields"]["open"]["status"] == "unsupported"),
        ("an unknown source fails", not c["influences"][0]["verified"]),
        ("empty field is not_on_record", c["fields"]["baseline"]["status"] == "not_on_record"),
        ("drop the alternative -> log", check({**rec, "alternatives": None}, pack)["tier"] == "log"),
        ("case and punctuation do not matter", check_evidence([{"source": "pipeline#7", "quote": "ALEX chose a deterministic-check"}],
                                                              split_pack(pack))[0]["ok"]),
    ]
    for name, ok in t:
        print(("  ok  " if ok else "  FAIL ") + name)
    bad = [n for n, ok in t if not ok]
    print(f"selftest: {len(t) - len(bad)}/{len(t)}")
    return 1 if bad else 0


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
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
