#!/usr/bin/env python3
"""content_ledger: the claim ledger and the hard code check for the three-model content loop (YED-545).

Spec: .claude/references/three-model-content-loop.md §2 and §4. Prompt instructions are not a safeguard; this is.

  content_ledger.py extract --ledger LEDGER.json [--drafts DRAFTS.json]
        Validate the ledger Claude wrote (exit 0 valid, 4 invalid). With --drafts, also list candidates found in the
        drafts (numbers, quoted strings, capitalised multi-word names, hedge phrases) and which the ledger misses.
  content_ledger.py extract --drafts DRAFTS.json
        Propose candidates only, as JSON, for Claude to source and turn into a ledger.
  content_ledger.py check DRAFTS.json FINALS.json LEDGER.json [--edits EDITS.json] [--out REPORT.json]
        Exit 0 pass, 4 fail. Prints a JSON report: violations per variant, and with --edits, each edit applied alone
        to its draft and checked on its own (the per-edit report).
  content_ledger.py --selftest

Post file (DRAFTS and FINALS): {"variants": {"Take": "...", "Number": "...", "Question": "..."},
                                "shared": "Additional notable events today:\n..."}   (shared is optional)
Ledger: {"items": [{"kind": "claim|quote|number|hedge", "text": "...", "source": "brief §3 | URL | 00:12:31",
                    "claim": "the claim a hedge is attached to (hedges; optional)", "variant": "Take (optional)"}]}

The check, per variant (the shared block is checked as its own variant, "shared"):
  1. hedge: every ledger hedge in a draft sentence is still in the final sentence that carries the same claim. A
     claim cut whole (none of its anchor terms left in any final sentence) passes: a cut is not a hedge-to-fact edit.
  2. new_fact: no number, quoted string or capitalised word in a final that is absent from its own draft and from the
     ledger (case-insensitive, whole word).
  3. cap: each final plus the shared block (joined by a blank line) is at most 3,000 characters.
"""
from __future__ import annotations
import argparse, json, re, sys

CAP = 3000
KINDS = ("claim", "quote", "number", "hedge")
ITEM_KEYS = {"kind", "text", "source", "claim", "variant", "note"}
HEDGES = ("tried to", "a chance that", "might", "may", "could", "aims to", "plans to", "expects", "hopes to",
          "about", "roughly", "early")
SHARED = "shared"
STOP = {"the", "and", "that", "this", "with", "from", "into", "what", "when", "will", "have", "been", "their",
        "there", "about", "which", "would", "could", "might", "they", "them", "than", "then", "also", "just",
        "a", "an", "i", "i'll", "i'm", "we", "our", "it", "its", "in", "on", "at", "of", "to", "so", "but", "if"}

NUM_RE = re.compile(r"(?<![\w.])\$?\d+(?:[.,]\d+)*%?")
QUOTE_RE = re.compile(r"\"([^\"\n]{2,})\"|“([^”\n]{2,})”")
CAP_WORD_RE = re.compile(r"\b[A-Z][\w'’&-]*")
NAME_RE = re.compile(r"\b[A-Z][\w'’&-]*(?:\s+(?:of|de|van|von|the|&)?\s*[A-Z][\w'’&-]*)+")


def load_post(path: str) -> dict[str, str]:
    """{variant: text}, with the shared block as "shared" when present."""
    d = json.load(open(path, encoding="utf-8"))
    if not isinstance(d, dict) or not isinstance(d.get("variants"), dict) or not d["variants"]:
        raise SystemExit(f"{path}: expected {{\"variants\": {{name: text}}, \"shared\": text}}")
    out = {str(k): str(v) for k, v in d["variants"].items()}
    if SHARED in out:
        raise SystemExit(f"{path}: '{SHARED}' is reserved for the shared events block")
    if d.get("shared"):
        out[SHARED] = str(d["shared"])
    return out


def validate_ledger(d) -> list[str]:
    errs = []
    if not isinstance(d, dict) or not isinstance(d.get("items"), list):
        return ['ledger must be {"items": [...]}']
    for i, it in enumerate(d["items"]):
        if not isinstance(it, dict):
            errs.append(f"item {i}: not an object"); continue
        extra = set(it) - ITEM_KEYS
        if extra:
            errs.append(f"item {i}: unknown keys {sorted(extra)}")
        if it.get("kind") not in KINDS:
            errs.append(f"item {i}: kind must be one of {KINDS}")
        for k in ("text", "source"):
            if not isinstance(it.get(k), str) or not it[k].strip():
                errs.append(f"item {i}: '{k}' must be a non-empty string")
        for k in ("claim", "variant", "note"):
            if k in it and not isinstance(it[k], str):
                errs.append(f"item {i}: '{k}' must be a string")
    return errs


def load_ledger(path: str) -> dict:
    d = json.load(open(path, encoding="utf-8"))
    errs = validate_ledger(d)
    if errs:
        raise SystemExit(f"{path}: invalid ledger: " + "; ".join(errs))
    return d


# --- text helpers ---------------------------------------------------------------------------------------------------
def sentences(text: str) -> list[str]:
    """Simple split: sentence punctuation followed by whitespace, and line breaks."""
    out = []
    for line in text.splitlines():
        out += [s.strip() for s in re.split(r"(?<=[.!?])\s+", line) if s.strip()]
    return out


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.replace("“", '"').replace("”", '"').replace("’", "'")).strip().lower()


def has_phrase(text: str, phrase: str) -> bool:
    return re.search(r"(?<![\w])" + re.escape(norm(phrase)) + r"(?![\w])", norm(text)) is not None


def num_key(n: str) -> str:
    return n.replace("$", "").replace(",", "").rstrip("%")


def numbers(text: str) -> set[str]:
    return {num_key(m.group(0)) for m in NUM_RE.finditer(text)}


def quotes(text: str) -> list[str]:
    return [(m.group(1) or m.group(2)).strip() for m in QUOTE_RE.finditer(text)]


def _bare(w: str) -> str:
    return re.sub(r"(['’]s|['’])$", "", w)                  # possessives and contractions: Labs' / That's


def cap_words(text: str) -> set[str]:
    return {_bare(w) for w in CAP_WORD_RE.findall(text) if _bare(w) not in ("I", "")}


def new_cap_words(final: str, known: str) -> tuple[list[str], list[str]]:
    """(violations, notes). A capitalised word absent from `known` fails, except a single word opening a sentence
    with a lowercase word after it ("Honestly, ...", "Can an eval ..."): that is how English starts sentences, so it
    is reported as a note for Claude, not a failure. A new name that opens a sentence alone is the known gap."""
    bad, notes = set(), set()
    for sent in sentences(final):
        toks = re.findall(r"[\w'’&-]+", sent)
        for i, t in enumerate(toks):
            w = _bare(t)
            if not w or not w[0].isupper() or w == "I" or has_phrase(known, w):
                continue
            nxt = toks[i + 1] if i + 1 < len(toks) else ""
            (notes if i == 0 and not nxt[:1].isupper() else bad).add(w)
    return sorted(bad), sorted(notes - bad)


def anchors(text: str, hedge: str) -> list[str]:
    """The terms that identify a claim: its names, numbers and longer content words. A claim's sentence matches when
    it holds at least half of them, so a claim restated with a pronoun subject ("Her team ... aims to") still
    matches (live run 2 Dec: names alone matched the wrong sentence)."""
    rest = re.sub(re.escape(hedge), " ", text, flags=re.I)
    a = {w.lower() for w in cap_words(rest) if w.lower() not in STOP} | numbers(rest)
    a |= {w for w in re.findall(r"[a-z]{5,}", rest.lower()) if w not in STOP}
    return sorted(a)


def matches_claim(sentence: str, terms: list[str]) -> bool:
    if not terms:
        return False
    s = norm(sentence)
    nums = numbers(sentence)
    hit = sum(1 for t in terms if t in nums or re.search(r"(?<![\w])" + re.escape(t) + r"(?![\w])", s))
    return hit >= max(1, (len(terms) + 1) // 2)


# --- the check ------------------------------------------------------------------------------------------------------
def check_variant(name: str, draft: str, final: str, ledger: dict, shared_final: str = "") -> list[dict]:
    v = []
    items = [it for it in ledger["items"] if it.get("variant") in (None, "", name)]
    led_text = "\n".join(it["text"] + "\n" + it.get("claim", "") for it in ledger["items"])
    # 1. hedges stay attached to their claims
    final_sents = sentences(final)
    for it in (x for x in items if x["kind"] == "hedge"):
        h = it["text"]
        for ds in (s for s in sentences(draft) if has_phrase(s, h)):
            terms = anchors(it["claim"], h) if it.get("claim") else anchors(ds, h)
            carriers = [fs for fs in final_sents if matches_claim(fs, terms)]
            if carriers and not any(has_phrase(fs, h) for fs in carriers):
                v.append({"rule": "hedge", "variant": name, "hedge": h, "draft_sentence": ds,
                          "final_sentence": carriers[0],
                          "detail": f"'{h}' was dropped from the claim it qualifies (hedge-to-fact)"})
    # 2. nothing new that is a fact-shaped token
    allowed_nums = numbers(draft) | numbers(led_text)
    for n in sorted(numbers(final) - allowed_nums):
        v.append({"rule": "new_fact", "variant": name, "kind": "number", "text": n,
                  "detail": f"number {n} is in neither the draft nor the ledger"})
    nd, nl = norm(draft), norm(led_text)
    for q in quotes(final):
        if norm(q) not in nd and norm(q) not in nl:
            v.append({"rule": "new_fact", "variant": name, "kind": "quote", "text": q,
                      "detail": "quoted string is in neither the draft nor the ledger"})
    bad, _ = new_cap_words(final, draft + "\n" + led_text)
    for w in bad:
        v.append({"rule": "new_fact", "variant": name, "kind": "name", "text": w,
                  "detail": f"capitalised word '{w}' is in neither the draft nor the ledger"})
    # 3. LinkedIn's cap, counting the shared block
    if name != SHARED:
        total = len(final) + (len("\n\n" + shared_final) if shared_final else 0)
        if total > CAP:
            v.append({"rule": "cap", "variant": name, "chars": total,
                      "detail": f"{total} characters with the shared block; cap {CAP}"})
    return v


def check(drafts: dict, finals: dict, ledger: dict) -> dict:
    rep = {"ok": True, "cap": CAP, "variants": {}}
    if set(finals) - set(drafts):
        rep["ok"] = False
        rep["error"] = f"finals has variants with no draft: {sorted(set(finals) - set(drafts))}"
        return rep
    shared = finals.get(SHARED, "")
    for name, final in finals.items():
        vs = check_variant(name, drafts[name], final, ledger, shared)
        chars = len(final) + (len("\n\n" + shared) if shared and name != SHARED else 0)
        led = "\n".join(it["text"] + "\n" + it.get("claim", "") for it in ledger["items"])
        notes = new_cap_words(final, drafts[name] + "\n" + led)[1]
        rep["variants"][name] = {"ok": not vs, "chars": chars, "violations": vs,
                                 "notes": [f"new sentence-opening word '{w}' (not a failure; check it is not a name)"
                                           for w in notes]}
        rep["ok"] &= not vs
    missing = sorted(set(drafts) - set(finals))
    if missing:
        rep["dropped_variants"] = missing                 # reported, not a failure: a variant may be cut whole
    return rep


def check_edits(drafts: dict, edits: list[dict], ledger: dict) -> list[dict]:
    """Each edit applied alone to its own draft, then checked: Claude sees which edits the check would reject."""
    out = []
    shared = drafts.get(SHARED, "")
    for i, e in enumerate(edits):
        name, span, rep = e.get("variant"), e.get("span", ""), e.get("replacement", "")
        if name not in drafts or not span or span not in drafts[name]:
            out.append({"edit": i, "ok": False, "applied": False, "detail": "span is not an exact substring of the "
                        "named variant's draft; not applied"})
            continue
        new = drafts[name].replace(span, rep, 1)
        vs = check_variant(name, drafts[name], new, ledger, new if name == SHARED else shared)
        notes = new_cap_words(new, drafts[name] + "\n" + "\n".join(
            it["text"] + "\n" + it.get("claim", "") for it in ledger["items"]))[1]
        out.append({"edit": i, "variant": name, "ok": not vs, "applied": True, "violations": vs, "notes": notes})
    return out


# --- candidates -----------------------------------------------------------------------------------------------------
def propose(drafts: dict) -> list[dict]:
    seen, out = set(), []

    def add(kind, text, variant, sent):
        k = (kind, text.lower(), variant)
        if k not in seen:
            seen.add(k)
            out.append({"kind": kind, "text": text, "variant": variant, "sentence": sent, "source": None})
    for name, text in drafts.items():
        for s in sentences(text):
            for m in NUM_RE.finditer(s):
                add("number", m.group(0), name, s)
            for q in quotes(s):
                add("quote", q, name, s)
            for m in NAME_RE.finditer(s):
                add("claim", m.group(0), name, s)          # a named entity: Claude writes the claim about it
            for h in HEDGES:
                if has_phrase(s, h):
                    add("hedge", h, name, s)
    return out


def uncovered(cands: list[dict], ledger: dict) -> list[dict]:
    led = norm("\n".join(it["text"] + "\n" + it.get("claim", "") for it in ledger["items"]))
    return [c for c in cands if norm(c["text"]) not in led]


# --- selftest -------------------------------------------------------------------------------------------------------
FX_DRAFTS = {"variants": {
    "Take": "Small teams win the agent race. Orbitline tried to ship a support agent in eight weeks. "
            "The lesson is scope, not model size.",
    "Number": "40% of pilots stalled at the data step, per the host's survey of 120 teams. "
              "That number is the agenda tonight.",
    "Question": "I'll listen for one thing: what broke first? The panel may have a chance that answers it."},
    "shared": "Additional notable events today:\n- Harbor Evals Meetup (Pending)"}
FX_LEDGER = {"items": [
    {"kind": "claim", "text": "Orbitline tried to ship a support agent in eight weeks", "source": "brief §2"},
    {"kind": "hedge", "text": "tried to", "claim": "Orbitline ship a support agent in eight weeks",
     "source": "brief §2"},
    {"kind": "number", "text": "40% of pilots stalled at the data step", "source": "brief §4"},
    {"kind": "number", "text": "120 teams surveyed", "source": "brief §4"},
    {"kind": "number", "text": "a 2026 rollout of 300 seats", "source": "brief §5"},
    {"kind": "hedge", "text": "may", "source": "brief §6"}]}


def selftest() -> bool:
    ok = True
    drafts = {**FX_DRAFTS["variants"], SHARED: FX_DRAFTS["shared"]}

    def case(name, mutate, want_ok, want_rule=None):
        nonlocal ok
        finals = dict(drafts)
        mutate(finals)
        rep = check(drafts, finals, FX_LEDGER)
        rules = {v["rule"] for x in rep["variants"].values() for v in x["violations"]}
        good = rep["ok"] == want_ok and (want_rule is None or rules == {want_rule})
        ok &= good
        print(("ok  " if good else "FAIL"), f"{name}: {'PASS' if rep['ok'] else 'FAIL'} {sorted(rules)}")

    case("control: finals == drafts", lambda f: None, True)
    case("deleted 'tried to'", lambda f: f.update(Take=f["Take"].replace("tried to ship", "shipped")), False, "hedge")
    case("added number", lambda f: f.update(Number=f["Number"].replace("120 teams", "120 teams and 9 vendors")),
         False, "new_fact")
    case("new name", lambda f: f.update(Take=f["Take"].replace("Orbitline", "Orbitline and Kestrel Labs")),
         False, "new_fact")
    case("pure cut (the hedged sentence goes whole)",
         lambda f: f.update(Take="Small teams win the agent race. The lesson is scope, not model size."), True)
    case("reorder", lambda f: f.update(Take="The lesson is scope, not model size. Orbitline tried to ship a support "
                                            "agent in eight weeks. Small teams win the agent race."), True)
    case("cut a hedged sentence that opens on 'The'",
         lambda f: f.update(Question="I'll listen for one thing: what broke first? The lesson comes after."), True)
    case("over the cap", lambda f: f.update(Number=(f["Number"] + " ") * 40), False, "cap")
    case("ledger number may be added", lambda f: f.update(Number=f["Number"] + " A 2026 rollout of 300 seats."),
         True)
    case("new sentence-opening common word is a note, not a failure (live run 2 Dec)",
         lambda f: f.update(Take="Honestly, small teams win the agent race. Can a team ship in eight weeks? "
                                 "Orbitline tried to ship a support agent in eight weeks.")
         or f.update(Number=f["Number"].replace("host's", "host’s")), True)
    case("possessive of a known name passes", lambda f: f.update(Take=f["Take"] + " Orbitline's lesson stands."),
         True)
    case("new two-word name opening a sentence", lambda f: f.update(Take="Kestrel Labs agrees. " + f["Take"]),
         False, "new_fact")
    case("hedged claim restated with a pronoun subject keeps its hedge (live run 2 Dec)",
         lambda f: f.update(Take="Small teams win the agent race. Orbitline has a support team. Its engineers tried "
                                 "to ship a support agent in eight weeks."), True)
    case("new quote", lambda f: f.update(Question=f["Question"] + ' "Scope beats scale."'), False, "new_fact")
    errs = validate_ledger({"items": [{"kind": "rumour", "text": "x"}]})
    good = len(errs) >= 2
    ok &= good
    print(("ok  " if good else "FAIL"), "invalid ledger shape is refused:", errs)
    pe = check_edits(drafts, [{"variant": "Take", "span": "tried to ship", "replacement": "shipped"},
                              {"variant": "Take", "span": "Small teams win the agent race. ", "replacement": ""},
                              {"variant": "Take", "span": "not in the draft", "replacement": "x"}], FX_LEDGER)
    good = [e["ok"] for e in pe] == [False, True, False] and pe[2]["applied"] is False
    ok &= good
    print(("ok  " if good else "FAIL"), "per-edit check: hedge strip FAIL, cut PASS, bad span not applied")
    cands = propose(drafts)
    kinds = {(c["kind"], c["text"]) for c in cands}
    good = {("hedge", "tried to"), ("number", "40%"), ("hedge", "a chance that"),
            ("claim", "Harbor Evals Meetup")} <= kinds
    ok &= good
    print(("ok  " if good else "FAIL"), f"propose finds hedges, numbers and names ({len(cands)} candidates)")
    print("selftest", "PASS" if ok else "FAIL")
    return ok


def main(argv) -> int:
    if argv[:1] == ["--selftest"]:
        return 0 if selftest() else 1
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("extract"); e.add_argument("--ledger"); e.add_argument("--drafts")
    c = sub.add_parser("check"); c.add_argument("drafts"); c.add_argument("finals"); c.add_argument("ledger")
    c.add_argument("--edits", help="JSON list of {variant, span, replacement}: each is also checked on its own")
    c.add_argument("--out")
    a = ap.parse_args(argv)
    if a.cmd == "extract":
        if not a.ledger and not a.drafts:
            ap.error("extract needs --ledger, --drafts or both")
        out = {}
        if a.ledger:
            d = json.load(open(a.ledger, encoding="utf-8"))
            out["errors"] = validate_ledger(d)
            out["valid"] = not out["errors"]
        if a.drafts:
            out["candidates"] = propose(load_post(a.drafts))
            if a.ledger and out["valid"]:
                out["not_in_ledger"] = uncovered(out["candidates"], d)
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0 if out.get("valid", True) else 4
    drafts, finals, ledger = load_post(a.drafts), load_post(a.finals), load_ledger(a.ledger)
    rep = check(drafts, finals, ledger)
    if a.edits:
        ed = json.load(open(a.edits, encoding="utf-8"))
        rep["edits"] = check_edits(drafts, ed if isinstance(ed, list) else ed.get("edits", []), ledger)
    text = json.dumps(rep, ensure_ascii=False, indent=1)
    if a.out:
        open(a.out, "w", encoding="utf-8").write(text + "\n")
    print(text)
    return 0 if rep["ok"] else 4


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
