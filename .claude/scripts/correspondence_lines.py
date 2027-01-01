#!/usr/bin/env python3
"""correspondence_lines — turn the correspondence-reader's JSON into the only mail-derived text a research run
carries: one fixed-shape line per entity (YED-670, ADR-21).

`correspondence-reader` holds Gmail read tools and nothing else. It reads untrusted text (anyone can email
Alex), so nothing it writes is trusted as prose. This script keeps four fields and rebuilds each line itself:

  - Person · Priya Ramanathan: warm; 3 messages; most recent 2026-11-22

  entity     must be one of the names the parent asked about (--entities), matched exactly, case ignored
  state      one of STATES; anything else rejects the row
  messages   an integer 1..9999
  last_date  YYYY-MM-DD, a real date, not in the future

No other field is read, so message text, names of third parties and links cannot ride through. The fan-out
workflow checks each line against the same shape again (CORRESPONDENCE_LINE in event-research-fanout.js) and
hands the block to the synthesizer only.

Usage:
  python3 correspondence_lines.py --entities entities.json --reader reader.json [--today YYYY-MM-DD]
      entities.json: [{"kind": "person"|"company", "name": "..."}]
      reader.json:   {"lines": [{"entity": "...", "kind": "...", "state": "...", "messages": 3, "last_date": "..."}]}
      stdout: the block for the workflow's `correspondence` arg ('' when nothing passed).
      stderr: one line per rejected row.  Exit 0 clean, 4 if any row was rejected, 2 on unreadable input,
      5 when the lookup itself failed (the reader set `error`): no lines then means UNKNOWN, not "never emailed".
  python3 correspondence_lines.py --selftest
Stdlib only.
"""
from __future__ import annotations

import datetime
import json
import re
import sys

STATES = ("warm", "open thread", "cold outbound, no reply", "cold outbound, replied", "introduced", "dormant")
KINDS = {"person": "Person", "company": "Company"}
NAME_OK = re.compile(r"^[^:|\n]{1,80}$")
# Must stay the same shape as CORRESPONDENCE_LINE in .claude/workflows/event-research-fanout.js.
LINE = re.compile(r"^- (Person|Company) · [^:|\n]{1,80}: (" + "|".join(re.escape(s) for s in STATES)
                  + r"); [1-9]\d{0,3} messages?; most recent \d{4}-\d{2}-\d{2}$")


def build(entities: list, reader: dict, today: datetime.date) -> tuple[list[str], list[str]]:
    """(lines, rejections). One line per asked entity at most; the first valid row for an entity wins."""
    asked = {}
    for e in entities if isinstance(entities, list) else []:
        if isinstance(e, dict) and e.get("kind") in KINDS and isinstance(e.get("name"), str):
            asked[(e["kind"], e["name"].strip().lower())] = e["name"].strip()
    lines, rejected, seen = [], [], set()
    rows = reader.get("lines") if isinstance(reader, dict) else None
    if not isinstance(rows, list):
        return [], ["reader output has no `lines` list"]
    for i, r in enumerate(rows):
        if not isinstance(r, dict):
            rejected.append(f"row {i}: not an object")
            continue
        key = (r.get("kind"), str(r.get("entity", "")).strip().lower())
        name = asked.get(key)
        if name is None:
            rejected.append(f"row {i}: entity is not one the parent asked about")
            continue
        if not NAME_OK.match(name):
            rejected.append(f"row {i}: entity name cannot be written on one line")
            continue
        if r.get("state") not in STATES:
            rejected.append(f"row {i}: state is not one of the fixed list")
            continue
        n = r.get("messages")
        if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= 9999:
            rejected.append(f"row {i}: messages is not an integer 1..9999")
            continue
        try:
            d = datetime.date.fromisoformat(str(r.get("last_date")))
        except ValueError:
            rejected.append(f"row {i}: last_date is not YYYY-MM-DD")
            continue
        if d > today:
            rejected.append(f"row {i}: last_date is in the future")
            continue
        if key in seen:
            rejected.append(f"row {i}: a second row for the same entity")
            continue
        seen.add(key)
        line = f"- {KINDS[key[0]]} · {name}: {r['state']}; {n} message{'s' if n != 1 else ''}; most recent {d.isoformat()}"
        assert LINE.match(line), line
        lines.append(line)
    return lines, rejected


def lookup_failed(reader: object) -> bool:
    """The reader reports a failed Gmail call in `error`. Its text is never printed: it is model output."""
    return isinstance(reader, dict) and bool(reader.get("error"))


def selftest() -> int:
    today = datetime.date(2027, 1, 1)
    ents = [{"kind": "person", "name": "Priya Ramanathan"}, {"kind": "company", "name": "Ferrule AI"},
            {"kind": "person", "name": "Colon: Name"}]
    good = {"entity": "priya ramanathan", "kind": "person", "state": "warm", "messages": 3, "last_date": "2026-11-22"}
    cases = [
        ("a valid row becomes one line", [good], 1, 0),
        ("extra fields are ignored, not copied", [dict(good, note="ZZPRIVATE codename", subject="ZZPRIVATE")], 1, 0),
        ("an entity the parent did not ask about", [dict(good, entity="Someone Else")], 0, 1),
        ("the right name under the wrong kind", [dict(good, kind="company")], 0, 1),
        ("a free-text state", [dict(good, state="warm; they mentioned ZZPRIVATE")], 0, 1),
        ("messages as a string", [dict(good, messages="3 (see ZZPRIVATE)")], 0, 1),
        ("messages as a boolean", [dict(good, messages=True)], 0, 1),
        ("a date with text after it", [dict(good, last_date="2026-11-22 ZZPRIVATE")], 0, 1),
        ("a date in the future", [dict(good, last_date="2027-03-01")], 0, 1),
        ("a second row for one entity", [good, dict(good, state="dormant")], 1, 1),
        ("a name that cannot sit on one line", [dict(good, entity="Colon: Name")], 0, 1),
        ("a company row", [{"entity": "Ferrule AI", "kind": "company", "state": "cold outbound, replied",
                            "messages": 1, "last_date": "2026-09-05"}], 1, 0),
        ("a row that is not an object", ["- Person · Priya Ramanathan: warm; 3 messages; most recent 2026-11-22"], 0, 1),
        ("no rows", [], 0, 0),
    ]
    bad = 0
    for name, rows, want_lines, want_rej in cases:
        lines, rej = build(ents, {"lines": rows}, today)
        ok = len(lines) == want_lines and len(rej) == want_rej and "ZZPRIVATE" not in "\n".join(lines) \
            and all(LINE.match(x) for x in lines)
        if not ok:
            bad += 1
            print(f"FAIL {name}: lines={lines} rejected={rej}")
    lines, rej = build(ents, {"oops": 1}, today)
    if lines or len(rej) != 1:
        bad += 1
        print("FAIL a reader object with no lines list")
    if not lookup_failed({"lines": [], "error": "gmail unavailable"}) or lookup_failed({"lines": []}):
        bad += 1
        print("FAIL a failed lookup must be told apart from no correspondence")
    total = len(cases) + 2
    print(f"selftest: {total - bad}/{total} passed")
    return 1 if bad else 0


def main(argv: list[str]) -> int:
    if argv[:1] == ["--selftest"]:
        return selftest()
    try:
        opts = dict(zip(argv[::2], argv[1::2]))
        with open(opts["--entities"], encoding="utf-8") as f:
            entities = json.load(f)
        with open(opts["--reader"], encoding="utf-8") as f:
            reader = json.load(f)
        today = datetime.date.fromisoformat(opts["--today"]) if "--today" in opts else datetime.date.today()
    except (KeyError, OSError, ValueError) as e:
        print(f"correspondence_lines: cannot read input ({type(e).__name__}); see the module docstring", file=sys.stderr)
        return 2
    if lookup_failed(reader):
        print("correspondence_lines: LOOKUP FAILED, the reader could not use Gmail. Prior correspondence is unknown "
              "for every entity", file=sys.stderr)
        return 5
    lines, rejected = build(entities, reader, today)
    for r in rejected:
        print(f"rejected: {r}", file=sys.stderr)
    if lines:
        print("\n".join(lines))
    return 4 if rejected else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
