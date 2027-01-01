#!/usr/bin/env python3
"""Mechanical check for a Prior-Context Pack's `## Aimed Questions` section (YED-217).

Turns "every question is traceable to a carried claim" from an eyeball call into a
repeatable one. For each question it checks:
  1. ANCHOR  — the Anchor line quotes the claim, and every quoted fragment (split on
               the "…" elision) appears word-for-word in the raw pull (--raw). The raw
               pull is the source of truth: cards paraphrase, so without --raw it falls
               back to the pack outside the Aimed Questions section. A claim id
               (c:xxxxxxxx) cited on the question must exist in the raw pull.
               Anchors over 25 words WARN (spec: ≤25, elide with …).
  2. TRUST   — a KNOWN/STALE/UNVERIFIED tag is present.
  3. TARGET  — the target is a name from the verbatim invite, or the room / the format.
  4. SHAPE   — a non-KNOWN question must not open with a premise ("Given that…").
And once for the section:
  5. ROOMS   — if the pack carries `From earlier rooms` lines with claim ids, at least one
               question is anchored on one of them, or a "No earlier-room question: <why>" line
               says why not (YED-683: a pack carried 10 such lines and aimed 0 of 6 questions).
               If the pack dropped them all, the ids come from the raw pull's FROM EARLIER ROOMS
               block. This is a floor for the pack, not a count per speaker.

Matching compares words, not typography (punctuation, quote style, emphasis are
dropped), so a curly-vs-straight quote never fails a real anchor — but an inserted,
dropped, or changed word does.

Usage:
  check_aimed_questions.py PACK.md --invite INVITE.txt [--raw RAW.md]
  check_aimed_questions.py --selftest    # proves it catches 5 planted defect classes + the silent-zero case
Exit 0 = all pass · 1 = at least one failure · 2 = no Aimed Questions section.
"""
import argparse
import re
import sys

PREMISE = re.compile(r"^\s*(given that|given|since|because|now that|as)\b", re.I)
TRUST = re.compile(r"(KNOWN|STALE|UNVERIFIED)")
QUOTE = re.compile(r"[\"“](.+?)[\"”](?=\s*(?:[,.;:—–+-]|combined|from|$))")
ELISION = re.compile(r"…|\.\.\.")


def norm(s):
    s = re.sub(r"[^\w\s]", " ", s.lower())
    return re.sub(r"\s+", " ", s).strip()


def fragments(anchor_line):
    """Normalized word-runs from every quoted span on the Anchor line, split on elisions."""
    spans = QUOTE.findall(anchor_line)
    frags = [norm(f) for sp in spans for f in ELISION.split(sp)]
    return [f for f in frags if len(f.split()) >= 3], sum(len(sp.split()) for sp in spans)


def split_section(pack):
    m = re.search(r"^## Aimed Questions.*?$", pack, re.M)
    if not m:
        return None, pack
    rest = pack[m.end():]
    nxt = re.search(r"^## ", rest, re.M)
    body = rest[: nxt.start()] if nxt else rest
    outside = pack[: m.start()] + (rest[nxt.start():] if nxt else "")
    return body, outside


CID = re.compile(r"\bc:[0-9a-f]{8}\b")


def room_ids(outside):
    """Claim ids on the pack's `From earlier rooms` lines: that heading's section, to the next heading at its level
    or above (so its thread sub-headings are included)."""
    ids = set()
    for m in re.finditer(r"^(#{2,6}) .*from earlier rooms.*$", outside, re.M | re.I):
        rest = outside[m.end():]
        nxt = re.search(r"^#{1,%d} " % len(m.group(1)), rest, re.M)
        ids |= set(CID.findall(rest[: nxt.start()] if nxt else rest))
    return ids


NO_ROOM_Q = re.compile(r"no earlier-room questions?\s*\**\s*[:—–-]\s*\**[ \t]*[^\s*]", re.I)


def raw_room_ids(raw_text):
    """Claim ids in the raw pull's `FROM EARLIER ROOMS` block: its bullets, to the first line that is neither."""
    m = re.search(r"^FROM EARLIER ROOMS\b.*$", raw_text or "", re.M)
    if not m:
        return set()
    ids = set()
    for line in raw_text[m.end():].split("\n")[1:]:
        if line.strip() and not re.match(r"\s*-\s", line):
            break
        ids |= set(CID.findall(line))
    return ids


def rooms_problem(body, outside, items, raw_text=None):
    """(line to print, is it a failure)."""
    rooms = room_ids(outside) or raw_room_ids(raw_text)
    if not rooms:
        return "earlier rooms: no lines with claim ids in this pack or its raw pull", False
    anchors = [" ".join(l for l in it["lines"] if "**Anchor" in l) for it in items]
    used = sum(bool(rooms & set(CID.findall(a))) for a in anchors)
    line = f"earlier rooms: {used} of {len(items)} questions are anchored on one of the {len(rooms)} claims"
    if used:
        return line, False
    if any(NO_ROOM_Q.search(l) for l in body.splitlines()):
        return line + ", with the spec's explanation line: valid", False
    return (f"FAIL: {line}. Aim at least one, or end the section with 'No earlier-room question: <why>'"), True


def parse(body):
    """Return question dicts; targets come from `### → X` headers."""
    target, items, cur = None, [], None
    for line in body.splitlines():
        h = re.match(r"^###\s*→?\s*(.+)$", line)
        if h:
            target = h.group(1).strip()
            continue
        if re.match(r"^\s*-\s*\*\*Q", line):
            cur = {"target": target, "lines": [line]}
            items.append(cur)
        elif cur is not None and line.strip():
            cur["lines"].append(line)
    return items


SELFTEST_INVITE = "Speakers: Dale Seo (Sr Software Engineer, Apollo GraphQL), Dan Boerner (Head of Customer Advocacy)."
SELFTEST_RAW = """- Monolithic MCP servers don't scale organizationally (Yak). [first_hand · 2026-07-28] c:eaa3504a
- Managed MCP removes the self-host tax. Google offers managed MCP for its DBs. [first_hand · 2026-05-27] c:1fdbd097
"""
SELFTEST_GOOD = """## Aimed Questions
### → Dale Seo, Sr Software Engineer
- **Q:** Does "monolithic servers don't scale organizationally" hold for GraphOS, or is one server fine at this size?
  - **Anchor:** "Monolithic MCP servers don't scale organizationally" — from Topic: MCP at Enterprise Scale · c:eaa3504a
  - **Trust:** `STALE` `[first_hand · 2026-07-28]`
### → The room
- **Q:** Is anyone here self-hosting MCP, and would a managed server change that?
  - **Anchor:** "Managed MCP removes the self-host tax." — from Topic: MCP at Enterprise Scale · c:1fdbd097
  - **Trust:** `KNOWN` `[first_hand · 2026-05-27]`
- **Q:** Does one managed server stay one server once several teams want in?
  - **Anchor:** "Managed MCP removes the self-host tax." — Topic · c:1fdbd097 + "Monolithic MCP servers don't scale organizationally" — Topic · c:eaa3504a
  - **Trust:** `STALE` `[first_hand · 2026-05-27]`
"""
# A pack with two carried room lines, one under a thread sub-heading; the good questions cite only other claims.
SELFTEST_ROOMS = """## Continuity Ledger
### From earlier rooms
- [approved] Lee (Acme), Some Night: gates come off c:aaaaaaaa
#### Thread: cost
- [approved] Kim (Beta), Other Night: Managed MCP removes the self-host tax. c:1fdbd097
### Other
- not a room line c:eaa3504a
"""
SELFTEST_ONLY_CARD = SELFTEST_GOOD.split("### → The room")[0]
SELFTEST_ID_IN_WHY = SELFTEST_ONLY_CARD + "  - **Why this target:** echoes c:1fdbd097\n"
SELFTEST_RAW_ROOMS = SELFTEST_RAW + "\nFROM EARLIER ROOMS (graph)\n- [approved] Lee (Acme): gates come off c:aaaaaaaa\n"
SELFTEST_ZERO_OK = "## Aimed Questions\n- No aimed questions — no carried claim met the bar.\n"
SELFTEST_ZERO_BAD = "## Aimed Questions\n\n## Audit\n"
# Each bad question plants exactly one defect class; all must FAIL.
SELFTEST_BAD = """## Aimed Questions
### → Dale Seo, Sr Software Engineer
- **Q:** Given that monolithic MCP servers don't scale organizationally, how did you split GraphOS?
  - **Anchor:** "Monolithic MCP servers don't scale organizationally" — from Topic · c:eaa3504a
  - **Trust:** `UNVERIFIED`
- **Q:** Why is managed better?
  - **Anchor:** "Google offers managed MCP for its own DBs" — from Topic · c:1fdbd097
  - **Trust:** `KNOWN`
- **Q:** How many teams own it?
  - **Anchor:** "Monolithic MCP servers don't scale organizationally" — from Topic · c:deadbeef
  - **Trust:** `KNOWN`
### → Jane Nobody, CEO
- **Q:** What's your vision for agents?
  - **Anchor:** "Monolithic MCP servers don't scale organizationally" — from Topic
  - **Trust:** `KNOWN`
### → The room
- **Q:** Does anyone run more than one MCP server?
  - **Anchor:** "Monolithic MCP servers don't scale organizationally" — from Topic
"""


def selftest():
    import os
    import tempfile

    d = tempfile.mkdtemp()
    paths = {}
    for name, text in {"invite": SELFTEST_INVITE, "raw": SELFTEST_RAW,
                       "good": SELFTEST_GOOD, "bad": SELFTEST_BAD,
                       "zero_ok": SELFTEST_ZERO_OK, "zero_bad": SELFTEST_ZERO_BAD,
                       "rooms_used": SELFTEST_ROOMS + SELFTEST_GOOD,
                       "rooms_ignored": SELFTEST_ROOMS + SELFTEST_ONLY_CARD,
                       "rooms_why": SELFTEST_ROOMS + SELFTEST_ONLY_CARD
                       + "\nNo earlier-room question: neither line fits the agenda.\n",
                       "rooms_bare": SELFTEST_ROOMS + SELFTEST_ONLY_CARD + "\nNo earlier-room question:\n- next line\n",
                       "rooms_plural": SELFTEST_ROOMS + SELFTEST_ONLY_CARD + "\n- **No earlier-room questions:** none fit.\n",
                       "rooms_id_in_why": SELFTEST_ROOMS + SELFTEST_ID_IN_WHY,
                       "only_card": SELFTEST_ONLY_CARD, "raw_rooms": SELFTEST_RAW_ROOMS,
                       "rooms_zero": SELFTEST_ROOMS + SELFTEST_ZERO_OK}.items():
        paths[name] = os.path.join(d, name)
        open(paths[name], "w").write(text)
    import contextlib
    import io
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        good = run(paths["good"], paths["invite"], paths["raw"])
        bad = run(paths["bad"], paths["invite"], paths["raw"])
        zero_ok = run(paths["zero_ok"], paths["invite"], paths["raw"])
        zero_bad = run(paths["zero_bad"], paths["invite"], paths["raw"])
        rooms = [run(paths[k], paths["invite"], paths["raw"])
                 for k in ("rooms_used", "rooms_ignored", "rooms_why", "rooms_bare", "rooms_zero", "rooms_plural", "rooms_id_in_why")]
        rooms.append(run(paths["only_card"], paths["invite"], paths["raw_rooms"]))   # the pack dropped the section
    out = buf.getvalue()
    n_fail = out.count("[FAIL]")
    ok = good == 0 and bad == 1 and n_fail == 5 and zero_ok == 0 and zero_bad == 1 and rooms == [0, 1, 0, 1, 1, 0, 1, 1]
    print(out if not ok else "", end="")
    print(f"selftest: good exit={good} (want 0, incl. a two-anchor question) · bad exit={bad} (want 1) · "
          f"planted defects caught {n_fail}/5 · zero+explained={zero_ok} (want 0) · "
          f"zero+silent={zero_bad} (want 1) · rooms used/ignored/explained/bare/zero/plural/id-in-why/dropped={rooms} (want [0, 1, 0, 1, 1, 0, 1, 1]) → {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pack", nargs="?")
    ap.add_argument("--invite", help="file holding the VERBATIM SOURCE text")
    ap.add_argument("--raw", help="raw pull the pack was conditioned from (source of truth)")
    ap.add_argument("--selftest", action="store_true", help="prove the checker catches planted defects")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not (a.pack and a.invite):
        ap.error("PACK and --invite are required (or use --selftest)")
    return run(a.pack, a.invite, a.raw)


def run(pack_path, invite_path, raw_path):
    pack = open(pack_path).read()
    invite = norm(open(invite_path).read())
    raw_text = open(raw_path).read() if raw_path else None

    body, outside = split_section(pack)
    if body is None:
        print("NO SECTION: pack has no '## Aimed Questions' section")
        return 2
    source = norm(raw_text) if raw_text is not None else norm(outside)
    source_name = "raw pull" if raw_text is not None else "pack"
    items = parse(body)
    if not items:
        if "no aimed questions" in body.lower():
            print("ZERO QUESTIONS, with the spec's explanation line: valid")
            line, bad = rooms_problem(body, outside, items, raw_text)
            print(line)
            return 1 if bad else 0
        print("FAIL: zero questions and no 'No aimed questions — …' explanation line (spec requires it)")
        return 1

    fails = 0
    for i, it in enumerate(items, 1):
        block = "\n".join(it["lines"])
        q = re.sub(r"^\s*-\s*\*\*Q:?\*\*:?\s*", "", it["lines"][0]).strip()
        problems, warns = [], []

        aline = next((l for l in it["lines"] if "**Anchor" in l), "")
        frags, nwords = fragments(aline)
        if not frags:
            problems.append("no quoted anchor")
        for f in frags:
            if f not in source:
                problems.append(f"anchor text not in {source_name}: '{f[:80]}'")
        if nwords > 25:
            warns.append(f"anchor is {nwords} words (spec: <=25, elide with …)")
        for cid in re.findall(r"\bc:[0-9a-f]{8}\b", block):
            if raw_text is not None and cid not in raw_text:
                problems.append(f"claim id {cid} not in raw pull")

        tline = next((l for l in it["lines"] if "**Trust" in l), "")
        tm = TRUST.search(tline)
        trust = tm.group(1) if tm else None
        if not trust:
            problems.append("no trust tag")

        tgt = (it["target"] or "").lower()
        if "room" in tgt or "format" in tgt:
            kind = "room/format"
        else:
            name = norm(re.split(r"[,(—–]", it["target"] or "")[0])
            kind = "named" if name and name in invite else None
            if not kind:
                problems.append(f"target '{it['target']}' not named in invite")

        if trust and trust != "KNOWN" and PREMISE.match(q):
            problems.append(f"{trust} anchor but premise-shaped wording")

        fails += bool(problems)
        print(f"[{'FAIL' if problems else 'PASS'}] Q{i} → {it['target']} ({kind or '?'}, {trust or '?'}): {q[:100]}")
        for p in problems:
            print(f"        - {p}")
        for w in warns:
            print(f"        ~ warn: {w}")

    print(f"\n{len(items) - fails}/{len(items)} pass")
    line, bad = rooms_problem(body, outside, items, raw_text)
    print(line)
    return 1 if fails or bad else 0


if __name__ == "__main__":
    sys.exit(main())
