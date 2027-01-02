#!/usr/bin/env python3
"""content_ledger: the claim ledger and the hard code check for the three-model content loop (YED-545).

Spec: .claude/references/three-model-content-loop.md §2 and §4. Prompt instructions are not a safeguard; this is.

  content_ledger.py extract --ledger LEDGER.json [--drafts DRAFTS.json]
        Validate the ledger Claude wrote (exit 0 valid, 4 invalid). With --drafts, also list candidates found in the
        drafts (numbers, quoted strings, capitalised multi-word names, hedge phrases) and which the ledger misses.
  content_ledger.py extract --drafts DRAFTS.json
        Propose candidates only, as JSON, for Claude to source and turn into a ledger.
  content_ledger.py check DRAFTS.json FINALS.json LEDGER.json [--channel linkedin|x [--x-mode standalone|thread]]
                          [--edits EDITS.json] [--out REPORT.json]
        Exit 0 pass, 4 fail. Prints a JSON report: violations per variant, and with --edits, each edit applied alone
        to its draft and checked on its own (the per-edit report).
  content_ledger.py comment [--text COMMENT.txt] --scheduled yes|no [--verified-link URL ...] [--hub URL]
                            [--verified-callback TEXT ...]
        The first-comment handoff check (PLAT-03, FMT-18). Exit 4 when a scheduled post has a comment, the comment is
        over 1,250 characters, it does not carry 3 to 5 Learn-More links each passed as --verified-link and each with
        a few words on why it is worth the click, or any other sentence is not a short header ("Go deeper:") or a
        callback passed as --verified-callback (confirmed against a published post). --hub adds the Hub link when
        the Hub page exists.
  content_ledger.py --selftest

Post file (DRAFTS and FINALS): {"variants": {"A": "...", "B": "...", "C": "..."},
                                "shared": "Additional notable events today:\n..."}   (shared is optional)
Ledger: {"items": [{"kind": "claim|quote|number|hedge", "text": "...", "source": "brief §3 | URL | 00:12:31",
                    "claim": "the claim a hedge is attached to (hedges; optional)", "variant": "A (optional)"}]}

The check, per variant (the shared block is checked as its own variant, "shared"):
  0. variants: the finals are exactly A, B and C, each nonempty (PLAT-05), plus the optional shared block.
  1. hedge: every ledger hedge in a draft sentence is still in EACH final sentence that carries the same claim, and in
     the same clause as the claim's anchors (clauses split on ", but", "; ", " while ", " although ", " though "): a
     hedge moved to another clause qualifies something else (round 2 X2). A hedge whose clause holds only some of
     the anchors is ambiguous: a blocking review note (`blocking_notes`), which review.py ready turns into a flag
     that needs a disposition. One hedged sentence does not clear a second that states the claim as fact (review
     X1, 2 Dec). An unhedged sentence that matches the claim only partly is ambiguous: a review note, not a
     failure, when another sentence keeps the hedge. A claim cut whole (none of its anchor terms left in any final
     sentence) passes: a cut is not a hedge-to-fact edit.
  2. new_fact: no number, quoted string or capitalised word in a final that is absent from its own draft and from the
     ledger (case-insensitive, whole word). Numbers keep their unit: 40, 40% and $40 are different numbers. A quoted
     string must match a direct quote already in the draft or a ledger item of kind quote, exactly or as a
     whole-word excerpt that drops no negation before it in the same clause (not, no, never, n't, an attached
     un-/in- prefix): "available" is not an excerpt of "not available" or "unavailable" (round 2 X3). The same
     words as unquoted prose don't count (review X2).
  3. cap, by channel (round 2 X4). linkedin: each final plus the shared block (joined by a blank line) is at most
     3,000 characters. x: --x-mode is required; a standalone final is one post of at most 280 characters; a thread
     splits into posts on numbered markers ("1/" at a line start) or else on blank lines, each at most 280, and
     output_checks.py's X checks run on the posts (the hook under 200 applies only to thread post 1).
  4. style, report only (YED-688): `style_notes` lists an unfilled [PLACEHOLDER], a banned word or filler phrase
     (VOX-12), markdown bold or a header (VOX-15) and the literal tells a pattern can see (VOX-13), each with its
     rule id. It never changes `ok` or the exit code: Alex may have dictated the span, and code cannot tell.
"""
from __future__ import annotations
import argparse, json, os, re, sys

CAP = 3000
X_CAP = 280
CHANNELS = ("linkedin", "x")
X_MODES = ("standalone", "thread")
COMMENT_CAP = 1250
KINDS = ("claim", "quote", "number", "hedge")
ITEM_KEYS = {"kind", "text", "source", "claim", "variant", "note"}
HEDGES = ("tried to", "a chance that", "might", "may", "could", "aims to", "plans to", "expects", "hopes to",
          "about", "roughly", "early")
SHARED = "shared"
REQUIRED = ("A", "B", "C")
STRONG = 0.75            # share of a claim's anchor terms above which an unhedged match is a failure, not a note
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
    """The number with its unit kept: '$40', '40%' and '40' are three different keys (review X2)."""
    core = n.replace("$", "").replace(",", "").rstrip("%")
    return ("$" if n.startswith("$") else "") + core + ("%" if n.endswith("%") else "")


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


def claim_hits(sentence: str, terms: list[str]) -> int:
    s = norm(sentence)
    nums = numbers(sentence)
    return sum(1 for t in terms if t in nums or re.search(r"(?<![\w])" + re.escape(t) + r"(?![\w])", s))


QUALIFIERS = HEDGES + ("either", "or", "maybe", "perhaps", "possibly", "likely", "a sign")


def standalone(sentence: str, hedge: str) -> bool:
    """The sentence is the hedge and nothing else ("I don't know which yet.", "Maybe.")."""
    rest = re.sub(r"(?<![\w])" + re.escape(norm(hedge)) + r"(?![\w])", " ", norm(sentence))
    return has_phrase(sentence, hedge) and not re.findall(r"[a-z0-9]+", rest)


def matches_claim(sentence: str, terms: list[str]) -> bool:
    return bool(terms) and claim_hits(sentence, terms) >= max(1, (len(terms) + 1) // 2)


CLAUSE_RE = re.compile(r",\s+but\s+|;\s+|\s+while\s+|,?\s+although\s+|,?\s+though\s+", re.I)


def clauses(sentence: str) -> list[str]:
    return [c for c in CLAUSE_RE.split(sentence) if c.strip()]


def hedge_attachment(sentence: str, hedge: str, terms: list[str]) -> str:
    """'attached' (the hedge shares a clause with the claim's anchors), 'ambiguous' (its clause holds some anchors,
    fewer than a match), or 'detached' (no clause with the hedge holds any anchor, or no hedge at all). Round 2 X2:
    "Quillmoor will ship a claims agent, but pricing might change." keeps 'might' and every anchor, in two clauses."""
    hc = [c for c in clauses(sentence) if has_phrase(c, hedge)]
    if any(matches_claim(c, terms) for c in hc):
        return "attached"
    if any(claim_hits(c, terms) for c in hc):
        return "ambiguous"
    return "detached"


NEGATIONS = {"not", "no", "never", "nor", "cannot", "neither", "without"}


def excerpt_of(q: str, known: str) -> bool:
    """q equals a known quote, or is a whole-word excerpt of it that drops no negation: none of NEGATIONS (or a word
    ending n't) between the start of q's clause and q, and no attached un-/in- prefix (round 2 X3)."""
    q, k = norm(q), norm(known)
    if not q:
        return False
    if q == k:
        return True
    for m in re.finditer(r"(?<![\w])" + re.escape(q) + r"(?![\w])", k):
        before = k[:m.start()]
        if re.search(r"(?:\b(?:un|in|non)-)$", before):
            continue
        clause = re.split(r"[.;:!?,—–]", before)[-1]
        words = re.findall(r"[\w']+", clause)
        if any(w in NEGATIONS or w.endswith("n't") for w in words):
            continue
        return True
    return False


NUMBERED_RE = re.compile(r"^\s*\d+/\s*", re.M)


def x_posts(text: str, mode: str) -> list[str]:
    """A standalone final is one post. A thread splits on numbered markers ("1/" at a line start) when it has them,
    else on blank lines (round 2 X4)."""
    if mode == "standalone":
        return [text.strip()] if text.strip() else []
    if NUMBERED_RE.search(text):
        parts = NUMBERED_RE.split(text)
        heads = NUMBERED_RE.findall(text)
        lead = parts[0].strip()
        posts = [(h.strip() + " " + p.strip()).strip() for h, p in zip(heads, parts[1:])]
        return ([lead] if lead else []) + posts
    return [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]


def x_findings(name: str, text: str, mode: str) -> list[dict]:
    """output_checks.py's X checks on one final variant (PLAT-04): post_length is the cap rule, the rest rule x."""
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    import output_checks as oc
    rep = oc.check_x_posts(x_posts(text, mode), mode)
    out = []
    for f in rep["findings"]:
        if f["check"] == "post_length":
            n = rep["posts"][f["post"] - 1]["chars"]
            out.append({"rule": "cap", "variant": name, "post": f["post"], "chars": n,
                        "detail": f"X post {f['post']}: {n} characters; cap {X_CAP}"})
        else:
            out.append({"rule": "x", "variant": name, "post": f.get("post"), "check": f["check"],
                        "detail": f["detail"]})
    return out


def publishable(post: dict[str, str]) -> dict[str, str]:
    """{variant: the text that would go out}: the variant, then the shared events block after a blank line. The one
    definition of what PLAT-01 counts; review.py rank shows and counts exactly this (review X6)."""
    shared = post.get(SHARED, "")
    return {k: v + ("\n\n" + shared if shared else "") for k, v in post.items() if k != SHARED}


def variant_set_error(post: dict[str, str]) -> str | None:
    """None when the post has exactly A, B and C, each nonempty (PLAT-05; review X7)."""
    names = sorted(k for k in post if k != SHARED)
    empty = [k for k in REQUIRED if k in post and not post[k].strip()]
    if names != list(REQUIRED) or empty:
        return (f"a post ships exactly variants A, B and C, each nonempty; got {names}"
                + (f" (empty: {empty})" if empty else ""))
    return None


def direct_quotes(text: str, ledger: dict) -> list[str]:
    """Direct quotes a final may carry: quotes already in the draft, and ledger items of kind quote."""
    out = [norm(q) for q in quotes(text)]
    for it in ledger["items"]:
        if it["kind"] == "quote":
            out += [norm(q) for q in quotes(it["text"])] or [norm(it["text"].strip("\"“”' "))]
    return out


# --- style patterns (report only) -----------------------------------------------------------------------------------
# The literal part of each registry rule. What editors mostly cut under VOX-13 is padding, which no pattern sees.
STYLE = (
    ("PLACEHOLDER", re.compile(r"\[PERSONALITY LINE NEEDED[^\]]*\]?|\[(?=[^\[\]\n]{0,200}[A-Z]{3})[^\[\]\n]{1,200}\](?!\()|#\[N\]")),
    ("VOX-12", re.compile(r"\b(?:leverag(?:e[sd]?|ing)|unlock(?:s|ed|ing)?|synerg(?:y|ies)|ecosystems?|disrupt(?:s|ed|ing|ive)?"
                          r"|game[- ]chang(?:er|ers|ing)|revolutionary|visionary|thought leaders?|i['’]m excited to announce"
                          r"|i['’]m curious to hear your thoughts|i['’]d love to hear|i['’]m wondering if)\b", re.I)),
    ("VOX-13", re.compile(r"—|\b(?:here['’]s why that matters|the real takeaway|the quiet tension|the uncomfortable truth"
                          r"|that changes everything|that['’]s the whole game|read that again|worth noting|here['’]s the thing"
                          r"|delv(?:e[sd]?|ing)|in today['’]s landscape|it could be said|arguably)\b", re.I)),
    ("VOX-15", re.compile(r"\*\*[^*\n]+\*\*|^#{1,6} .*$", re.M)),
)


def style_notes(text: str) -> list[dict]:
    """[{rule, text, at}] in reading order; the two wording rules skip direct quotes (both rules exempt them)."""
    prose = QUOTE_RE.sub(lambda m: " " * len(m.group()), text)
    out = [{"rule": rule, "text": m.group().strip(), "at": m.start()} for rule, rx in STYLE
           for m in rx.finditer(prose if rule in ("VOX-12", "VOX-13") else text)]
    return sorted(out, key=lambda n: n["at"])


# --- the check ------------------------------------------------------------------------------------------------------
def check_variant(name: str, draft: str, final: str, ledger: dict, shared_final: str = "",
                  notes: list | None = None, channel: str = "linkedin", x_mode: str | None = None,
                  blocking: list | None = None) -> list[dict]:
    v, notes = [], (notes if notes is not None else [])
    blocking = blocking if blocking is not None else []
    items = [it for it in ledger["items"] if it.get("variant") in (None, "", name)]
    led_text = "\n".join(it["text"] + "\n" + it.get("claim", "") for it in ledger["items"])
    # 1. hedges stay attached to their claims
    final_sents = sentences(final)
    draft_sents = sentences(draft)
    for it in (x for x in items if x["kind"] == "hedge"):
        h = it["text"]
        for i, ds in enumerate(draft_sents):
            if not has_phrase(ds, h):
                continue
            if standalone(ds, h):                          # X10: "I don't know which yet." qualifies the sentence
                if i == 0:                                 # before it; nothing before it, nothing to attach to
                    continue
                q = draft_sents[i - 1]
                terms = anchors(q, h)
                quals = [w for w in QUALIFIERS if has_phrase(q, w)]

                def hedged(fs, _h=h):                      # carried when the hedge sentence follows it directly
                    j = final_sents.index(fs)
                    return j + 1 < len(final_sents) and standalone(final_sents[j + 1], _h) \
                        and has_phrase(final_sents[j + 1], _h)
            else:
                terms = anchors(it["claim"], h) if it.get("claim") else anchors(ds, h)
                quals = []

                def hedged(fs, _h=h, _t=terms):          # round 2 X2: the hedge sits in the claim's own clause
                    return hedge_attachment(fs, _h, _t) != "detached"
            carriers = [fs for fs in final_sents if matches_claim(fs, terms)]
            if not standalone(ds, h):
                for fs in carriers:
                    if hedge_attachment(fs, h, terms) == "ambiguous":
                        blocking.append({"rule": "hedge_attachment", "variant": name, "hedge": h,
                                         "final_sentence": fs, "detail": f"'{h}' sits in a clause holding only part "
                                         "of the claim it qualifies: check it still qualifies that claim"})
            for fs in (x for x in carriers if quals and hedged(x)):
                lost = [w for w in quals if not has_phrase(fs, w)]
                if lost:                                   # the hedge stayed, the sentence it qualifies hardened
                    v.append({"rule": "hedge", "variant": name, "hedge": h, "draft_sentence": q,
                              "final_sentence": fs, "detail": f"the sentence '{h}' qualifies lost {lost}: it now "
                              "states a stronger claim"})
            bare = [fs for fs in carriers if not hedged(fs)]
            if not bare:
                continue
            if len(bare) == len(carriers):                 # no sentence keeps the hedge: hedge-to-fact
                bad = bare
            else:                                          # one keeps it; each other carrier is judged on its own
                bad = [fs for fs in bare if claim_hits(fs, terms) >= STRONG * len(terms)]
                notes += [f"'{fs}' partly matches the hedged claim ('{h}') without the hedge; check it does not "
                          "state that claim as fact" for fs in bare if fs not in bad]
            for fs in bad:
                v.append({"rule": "hedge", "variant": name, "hedge": h, "draft_sentence": ds,
                          "final_sentence": fs,
                          "detail": f"'{h}' was dropped from the claim it qualifies (hedge-to-fact)"})
    # 2. nothing new that is a fact-shaped token
    allowed_nums = numbers(draft) | numbers(led_text)
    for n in sorted(numbers(final) - allowed_nums):
        v.append({"rule": "new_fact", "variant": name, "kind": "number", "text": n,
                  "detail": f"number {n} is in neither the draft nor the ledger"})
    known_q = direct_quotes(draft, ledger)
    for q in quotes(final):
        if not any(excerpt_of(q, k) for k in known_q):
            v.append({"rule": "new_fact", "variant": name, "kind": "quote", "text": q,
                      "detail": "quoted string matches no direct quote in the draft and no ledger quote item"})
    bad, _ = new_cap_words(final, draft + "\n" + led_text)
    for w in bad:
        v.append({"rule": "new_fact", "variant": name, "kind": "name", "text": w,
                  "detail": f"capitalised word '{w}' is in neither the draft nor the ledger"})
    # 3. the channel's cap: LinkedIn counts the shared block; X counts each post and runs the X checks
    if name != SHARED:
        full = final + ("\n\n" + shared_final if shared_final else "")
        if channel == "x":
            v += x_findings(name, full, x_mode)
        elif len(full) > CAP:
            v.append({"rule": "cap", "variant": name, "chars": len(full),
                      "detail": f"{len(full)} characters with the shared block; cap {CAP}"})
    return v


def _channel(channel: str, x_mode: str | None) -> None:
    if channel not in CHANNELS:
        raise SystemExit(f"--channel must be one of {CHANNELS}")
    if channel == "x" and x_mode not in X_MODES:
        raise SystemExit(f"--channel x needs --x-mode {'|'.join(X_MODES)}")


def check(drafts: dict, finals: dict, ledger: dict, channel: str = "linkedin", x_mode: str | None = None) -> dict:
    _channel(channel, x_mode)
    rep = {"ok": True, "channel": channel, "x_mode": x_mode if channel == "x" else None,
           "cap": X_CAP if channel == "x" else CAP, "variants": {}}
    bad = variant_set_error(finals)
    if bad:
        rep["ok"] = False
        rep["error"] = "finals: " + bad
        return rep
    if set(finals) - set(drafts):
        rep["ok"] = False
        rep["error"] = f"finals has variants with no draft: {sorted(set(finals) - set(drafts))}"
        return rep
    shared = finals.get(SHARED, "")
    full = publishable(finals)
    for name, final in finals.items():
        hnotes, block = [], []
        vs, pre = split_pre_existing(
            check_variant(name, drafts[name], final, ledger, shared, hnotes, channel, x_mode, block),
            check_variant(name, drafts[name], drafts[name], ledger, drafts.get(SHARED, ""), None, channel, x_mode))
        chars = len(full.get(name, final))
        led = "\n".join(it["text"] + "\n" + it.get("claim", "") for it in ledger["items"])
        notes = new_cap_words(final, drafts[name] + "\n" + led)[1]
        rep["variants"][name] = {"ok": not vs, "chars": chars, "violations": vs, "pre_existing": pre,
                                 "notes": [f"new sentence-opening word '{w}' (not a failure; check it is not a name)"
                                           for w in notes] + hnotes, "blocking_notes": block,
                                 "style_notes": style_notes(final)}
        rep["ok"] &= not vs
    missing = sorted(set(drafts) - set(finals))
    if missing:
        rep["dropped_variants"] = missing                 # reported, not a failure: a variant may be cut whole
    return rep


def _vkey(x: dict) -> tuple:
    return (x["rule"], x.get("hedge"), x.get("final_sentence"), x.get("kind"), x.get("text"))


def split_pre_existing(found: list[dict], baseline: list[dict]) -> tuple[list[dict], list[dict]]:
    """(introduced, pre_existing). X10: a hedge failure the draft already has (the draft checked against itself)
    is reported once as pre_existing and never counted against an edit or the finals. The cap always counts."""
    base = {}
    for x in baseline:
        if x["rule"] == "hedge":
            base[_vkey(x)] = base.get(_vkey(x), 0) + 1
    new, pre = [], []
    for x in found:                                    # counted: a second copy of a draft failure is new
        k = _vkey(x)
        if base.get(k, 0) > 0:
            base[k] -= 1; pre.append(x)
        else:
            new.append(x)
    return new, pre


def check_edits(drafts: dict, edits: list[dict], ledger: dict, channel: str = "linkedin",
                x_mode: str | None = None) -> list[dict]:
    """Each edit applied alone to its own draft, then checked: Claude sees which edits the check would reject.
    Failures the draft already has are pre_existing, reported once and never attributed to an edit."""
    _channel(channel, x_mode)
    out = []
    shared = drafts.get(SHARED, "")
    baseline = {n: check_variant(n, t, t, ledger, shared, None, channel, x_mode) for n, t in drafts.items()}
    for i, e in enumerate(edits):
        name, span, rep = e.get("variant"), e.get("span", ""), e.get("replacement", "")
        if name not in drafts or not span or span not in drafts[name]:
            out.append({"edit": i, "ok": False, "applied": False, "detail": "span is not an exact substring of the "
                        "named variant's draft; not applied"})
            continue
        new = drafts[name].replace(span, rep, 1)
        vs = check_variant(name, drafts[name], new, ledger, new if name == SHARED else shared, None, channel, x_mode)
        draft_cap = [x for x in baseline[name] if x["rule"] == "cap"]
        if draft_cap and len(new) <= len(drafts[name]):        # over the cap already; this edit didn't add to it
            vs = [x for x in vs if x["rule"] != "cap"]
        vs, _ = split_pre_existing(vs, baseline[name])
        notes = new_cap_words(new, drafts[name] + "\n" + "\n".join(
            it["text"] + "\n" + it.get("claim", "") for it in ledger["items"]))[1]
        out.append({"edit": i, "variant": name, "ok": not vs, "applied": True, "violations": vs, "notes": notes})
    pre = {n: b for n, b in baseline.items() if [x for x in b if x["rule"] in ("hedge", "cap")]}
    if pre and out:                                    # reported once, on the first record, never per edit
        out[0]["pre_existing"] = pre
    return out


# --- the first comment (PLAT-03, FMT-18; round 2 X7) ---------------------------------------------------------------
URL_RE = re.compile(r"https?://\S+")


LEARN_MIN, LEARN_MAX = 3, 5
WHY_MIN_WORDS = 3


def _url(u: str) -> str:
    return u.rstrip(".,;:)]>\"'")


def comment_check(text: str, scheduled: bool, verified: list[str] = (), links: list[str] = (),
                  hub: str | None = None) -> list[str]:
    """Problems with a first comment, [] when it may ship. Scheduled posts ship with no comment. Otherwise the comment
    carries three to five Learn-More links, each passed in `links` (Claude opened it and it says what the line
    claims) and each on a line that says in a few words why it is worth the click; plus `hub`, the Hub link, when the
    Hub page exists; plus, only when Claude confirmed the prior post exists, a callback passed in `verified`. A short
    header line ending in a colon ("Go deeper:") is allowed; every other sentence fails. At most 1,250 characters
    (PLAT-03, D6 4 Dec 2026)."""
    text = (text or "").strip()
    if scheduled:
        return ["a scheduled post ships with no comment (PLAT-03): LinkedIn can't schedule one"] if text else []
    errs = []
    if len(text) > COMMENT_CAP:
        errs.append(f"the comment is {len(text)} characters; cap {COMMENT_CAP} (PLAT-03)")
    ok_links = {_url(u) for u in links if u.strip()}
    hub = _url(hub) if hub else None
    found = [_url(u) for u in URL_RE.findall(text)]
    learn = [u for u in found if u != hub]
    if not LEARN_MIN <= len(learn) <= LEARN_MAX:
        errs.append(f"the comment carries {len(learn)} Learn-More links; it needs {LEARN_MIN} to {LEARN_MAX} "
                    "verified resources (PLAT-03)")
    if len(learn) != len(set(learn)):
        errs.append("a Learn-More link appears twice (PLAT-03)")
    if hub and found.count(hub) > 1:
        errs.append("the Hub link appears more than once (PLAT-03)")
    for u in learn:
        if u not in ok_links:
            errs.append(f"{u[:80]} is not a verified link: pass it as --verified-link only after opening it "
                        "(PLAT-03)")
    ok_cb = [norm(v) for v in verified if v.strip()]
    for line in (l.strip() for l in text.splitlines()):
        if not line:
            continue
        if URL_RE.search(line):
            why = URL_RE.sub("", line).strip(" -*\u2022:\u2013")
            if _url(URL_RE.search(line).group(0)) != hub and len(why.split()) < WHY_MIN_WORDS:
                errs.append(f"'{line[:80]}' is a bare link: say in a few words why it is worth the click (PLAT-03)")
            continue
        if line.endswith(":") and len(line) <= 40:
            continue
        for s in sentences(line):
            if not any(norm(s) in v for v in ok_cb):
                errs.append(f"'{s[:80]}' is not a verified callback or a link line (FMT-18: no match, no callback)")
    return errs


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
    "A": "Small teams win the agent race. Orbitline tried to ship a support agent in eight weeks. "
            "The lesson is scope, not model size.",
    "B": "40% of pilots stalled at the data step, per the host's survey of 120 teams. "
              "That number is the agenda tonight.",
    "C": "I'll listen for one thing: what broke first? The panel may have a chance that answers it."},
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
    case("deleted 'tried to'", lambda f: f.update(A=f["A"].replace("tried to ship", "shipped")), False, "hedge")
    st = ("**Speed:** we leverage it — “unlock the ecosystem,” they said.\n## Head\n[PERSONALITY LINE NEEDED: why?] "
          "Room #[N]. #VoiceAI [docs](https://x.example) [1] [the AI one]")
    got = [(n["rule"], n["text"]) for n in style_notes(st)]
    want = [("VOX-15", "**Speed:**"), ("VOX-12", "leverage"), ("VOX-13", "—"), ("VOX-15", "## Head"),
            ("PLACEHOLDER", "[PERSONALITY LINE NEEDED: why?]"), ("PLACEHOLDER", "#[N]")]
    rep = check({**drafts, "A": drafts["A"] + "\n\nwe leverage it"}, {**drafts, "A": drafts["A"] + "\n\nwe leverage it"}, FX_LEDGER)
    good = got == want and rep["ok"] and [n["rule"] for n in rep["variants"]["A"]["style_notes"]] == ["VOX-12"]
    ok &= good
    print(("ok  " if good else "FAIL"), "YED-688: style patterns are reported with their rule, skip quotes, never fail the check")
    case("added number", lambda f: f.update(B=f["B"].replace("120 teams", "120 teams and 9 vendors")),
         False, "new_fact")
    case("new name", lambda f: f.update(A=f["A"].replace("Orbitline", "Orbitline and Kestrel Labs")),
         False, "new_fact")
    case("pure cut (the hedged sentence goes whole)",
         lambda f: f.update(A="Small teams win the agent race. The lesson is scope, not model size."), True)
    case("reorder", lambda f: f.update(A="The lesson is scope, not model size. Orbitline tried to ship a support "
                                            "agent in eight weeks. Small teams win the agent race."), True)
    case("cut a hedged sentence that opens on 'The'",
         lambda f: f.update(C="I'll listen for one thing: what broke first? The lesson comes after."), True)
    case("over the cap", lambda f: f.update(B=(f["B"] + " ") * 40), False, "cap")
    case("ledger number may be added", lambda f: f.update(B=f["B"] + " A 2026 rollout of 300 seats."),
         True)
    case("new sentence-opening common word is a note, not a failure (live run 2 Dec)",
         lambda f: f.update(A="Honestly, small teams win the agent race. Can a team ship in eight weeks? "
                                 "Orbitline tried to ship a support agent in eight weeks.")
         or f.update(B=f["B"].replace("host's", "host’s")), True)
    case("possessive of a known name passes", lambda f: f.update(A=f["A"] + " Orbitline's lesson stands."),
         True)
    case("new two-word name opening a sentence", lambda f: f.update(A="Kestrel Labs agrees. " + f["A"]),
         False, "new_fact")
    case("hedged claim restated with a pronoun subject keeps its hedge (live run 2 Dec)",
         lambda f: f.update(A="Small teams win the agent race. Orbitline has a support team. Its engineers tried "
                                 "to ship a support agent in eight weeks."), True)
    case("new quote", lambda f: f.update(C=f["C"] + ' "Scope beats scale."'), False, "new_fact")
    case("X1: a hedged sentence does not clear a second that states the claim as fact",
         lambda f: f.update(A=f["A"] + " Orbitline shipped a support agent in eight weeks."), False, "hedge")
    case("X2: an unquoted paraphrase that gains quotation marks",
         lambda f: f.update(A=f["A"].replace("The lesson is scope, not model size.",
                                             'The lesson is "scope, not model size."')), False, "new_fact")

    def own(name, d, fin, led, want_ok, want_rule=None, want_note=False):
        nonlocal ok
        rep = check(d, fin, led)
        rules = {v["rule"] for x in rep["variants"].values() for v in x["violations"]}
        notes = [n for x in rep["variants"].values() for n in x["notes"]]
        good = (rep["ok"] == want_ok and (want_rule is None or rules == {want_rule})
                and (not want_note or any("partly matches" in n for n in notes)))
        ok &= good
        print(("ok  " if good else "FAIL"), f"{name}: {'PASS' if rep['ok'] else 'FAIL'} {sorted(rules)}"
              f"{' ' + rep['error'] if rep.get('error') else ''}")
    three = {"A": "Small teams win.", "B": "40 of 120 pilots stalled at the data step.", "C": "Scope first."}
    led40 = {"items": [{"kind": "number", "text": "40 of 120 pilots stalled", "source": "brief §4"}]}
    own("X2: '40 of 120' becomes '40% of 120' (units are kept)", three,
        {**three, "B": "40% of 120 pilots stalled at the data step."}, led40, False, "new_fact")
    own("X2: '$40' is not '40'", three, {**three, "B": "$40 of 120 pilots stalled at the data step."}, led40,
        False, "new_fact")
    qd = {**three, "A": 'Small teams win. Ferraine said "evals bought us fewer incidents" on stage.'}
    own("X2: a trimmed direct quote from the draft still passes", qd,
        {**qd, "A": 'Small teams win. Ferraine said "fewer incidents" on stage.'}, led40, True)
    led_q = {"items": led40["items"] + [{"kind": "quote", "text": "\"Scope beats scale.\"", "source": "00:12:31"},
                                        {"kind": "claim", "text": "Data quality decides pilots", "source": "brief §4"}]}
    own("X2: a ledger quote item may be quoted", three, {**three, "C": 'Scope first. "Scope beats scale."'},
        led_q, True)
    own("X2: a ledger claim (prose) may not be quoted", three,
        {**three, "C": 'Scope first. "Data quality decides pilots."'}, led_q, False, "new_fact")
    hd = {**three, "A": "Orbitline tried to ship a support agent in eight weeks. Small teams win."}
    own("X1: a partial unhedged match beside a hedged one is a review note, not a failure", hd,
        {**hd, "A": hd["A"] + " Orbitline built a support agent last year."}, FX_LEDGER, True,
        want_note=True)
    own("X7: two variants are rejected", three, {k: three[k] for k in ("A", "B")}, led40, False)
    own("X7: four variants are rejected", {**three, "D": "Extra."}, {**three, "D": "Extra."}, led40, False)
    own("X7: an empty variant is rejected", three, {**three, "C": " "}, led40, False)
    # X10 (live run 2 Dec): a whole-sentence hedge qualifies the sentence before it; real BwB variant A text
    import os
    bwb = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "content_loop",
                                      "bwb_variant_a.json"), encoding="utf-8"))
    ba = bwb["A"]
    bd = {"A": ba, "B": "Agents hold write access.", "C": "Ramp built its own."}
    bl = {"items": [bwb["hedge"]]}
    q = ("That's either the right wedge against a build-it-yourself buyer, or a sign the moat sits somewhere other "
         "than the code.")
    own("X10b: the real draft checked against itself passes (the hedge sentence follows its claim)", bd, bd, bl, True)
    own("X10b: deleting the hedge sentence fails", bd, {**bd, "A": ba.replace(" I don't know which yet.", "")},
        bl, False, "hedge")
    own("X10b: the qualified sentence hardened into a stronger claim fails, hedge kept",
        bd, {**bd, "A": ba.replace(q, "That's the right wedge against a build-it-yourself buyer.")}, bl, False,
        "hedge")
    own("X10b: X1 holds: a separate categorical restatement fails though the hedge sentence stays", bd,
        {**bd, "A": ba + " Open code is the right wedge against a build-it-yourself buyer; the moat sits somewhere "
         "other than the code."}, bl, False, "hedge")
    pe = check_edits(bd, [{"variant": "A", "span": "The lineup is the interesting part. ", "replacement": ""}], bl)
    good = pe[0]["ok"] and not pe[0].get("pre_existing")
    ok &= good
    print(("ok  " if good else "FAIL"), "X10b: an edit that never touches the hedged sentence passes (live run: was "
          "'LEDGER FAIL: hedge dropped')")
    dd = {**drafts, "A": drafts["A"] + " Orbitline shipped a support agent in eight weeks."}
    pe = check_edits(dd, [{"variant": "A", "span": "Small teams win the agent race. ", "replacement": ""},
                          {"variant": "A", "span": "tried to ship", "replacement": "shipped"}], FX_LEDGER)
    rep = check(dd, dd, FX_LEDGER)
    good = (pe[0]["ok"] and len(pe[0].get("pre_existing", {}).get("A", [])) == 1 and "pre_existing" not in pe[1]
            and pe[1]["ok"] is False and rep["ok"] and len(rep["variants"]["A"]["pre_existing"]) == 1)
    ok &= good
    print(("ok  " if good else "FAIL"), "X10a: a failure already in the draft is pre_existing, reported once, never "
          "charged to an edit; an edit that adds one still fails")
    errs = validate_ledger({"items": [{"kind": "rumour", "text": "x"}]})
    good = len(errs) >= 2
    ok &= good
    print(("ok  " if good else "FAIL"), "invalid ledger shape is refused:", errs)
    pe = check_edits(drafts, [{"variant": "A", "span": "tried to ship", "replacement": "shipped"},
                              {"variant": "A", "span": "Small teams win the agent race. ", "replacement": ""},
                              {"variant": "A", "span": "not in the draft", "replacement": "x"}], FX_LEDGER)
    good = [e["ok"] for e in pe] == [False, True, False] and pe[2]["applied"] is False
    ok &= good
    print(("ok  " if good else "FAIL"), "per-edit check: hedge strip FAIL, cut PASS, bad span not applied")
    cands = propose(drafts)
    kinds = {(c["kind"], c["text"]) for c in cands}
    good = {("hedge", "tried to"), ("number", "40%"), ("hedge", "a chance that"),
            ("claim", "Harbor Evals Meetup")} <= kinds
    ok &= good
    print(("ok  " if good else "FAIL"), f"propose finds hedges, numbers and names ({len(cands)} candidates)")
    ok &= round2_selftest()
    print("selftest", "PASS" if ok else "FAIL")
    return ok


def round2_selftest() -> bool:
    """Round 2 review (2 Dec): X2 hedge clause, X3 negation-safe excerpts, X4 X channel, X7 first comment. Each case
    is caught on its own, so an old API that raises is a failing case, not a crash."""
    import contextlib, io, tempfile
    ok = True
    td = tempfile.mkdtemp(prefix="ledger-r2-")

    def case(name, fn):
        nonlocal ok
        try:
            good = bool(fn())
        except BaseException as e:  # noqa: BLE001
            good, name = False, f"{name} (raised {type(e).__name__}: {str(e)[:60]})"
        ok &= good
        print(("ok  " if good else "FAIL"), name)

    def cli(*argv):
        with contextlib.redirect_stdout(io.StringIO()):
            try:
                return main(list(argv))
            except SystemExit as e:
                return e.code if isinstance(e.code, int) else 2

    def files(drafts, finals, ledger):
        n = len(os.listdir(td))
        paths = [os.path.join(td, f"{n}-{k}.json") for k in ("d", "f", "l")]
        for pth, obj in zip(paths, ({"variants": drafts}, {"variants": finals}, ledger)):
            json.dump(obj, open(pth, "w"))
        return paths
    base = {"A": "Small teams win.", "B": "Scope first.", "C": "Read the room."}
    # X2: a hedge moved to another clause no longer qualifies its claim
    qd = {**base, "A": "Quillmoor might ship a claims agent."}
    ql = {"items": [{"kind": "hedge", "text": "might", "source": "brief §2"}]}
    case("X2: the hedged draft checked against itself passes",
         lambda: cli("check", *files(qd, qd, ql)) == 0)
    case("X2: 'might' moved to a ', but' clause about pricing exits 4",
         lambda: cli("check", *files(qd, {**qd, "A": "Quillmoor will ship a claims agent, but pricing might change."},
                                ql)) == 4)
    case("X2: a hedge kept in the claim's own clause beside another clause passes",
         lambda: cli("check", *files(qd, {**qd, "A": "Quillmoor might ship a claims agent, but pricing is open."}, ql)) == 0)
    ad = {**base, "A": "Quillmoor might ship a claims agent this quarter."}
    rep = check(ad, {**ad, "A": "Quillmoor will ship a claims agent, but the quarter might slip."}, ql)
    case("X2: a hedge whose clause holds part of the claim is a blocking review note, not a pass in silence",
         lambda: rep["ok"] and rep["variants"]["A"]["blocking_notes"]
         and rep["variants"]["A"]["blocking_notes"][0]["rule"] == "hedge_attachment")
    # X3: an excerpt may not drop a negation
    for known in ("not available", "unavailable", "never available", "isn't available", "un-available"):
        led = {"items": [{"kind": "quote", "text": f'"{known}"', "source": "00:10:00"}]}
        case(f"X3: '\"available\"' from '\"{known}\"' exits 4",
             lambda: cli("check", *files(base, {**base, "B": 'Scope first. "available"'}, led)) == 4)
    qd3 = {**base, "A": 'Small teams win. Ferraine said "evals bought us fewer incidents" on stage.'}
    case("X3: the legitimate trim ('fewer incidents') still passes",
         lambda: cli("check", *files(qd3, {**qd3, "A": 'Small teams win. Ferraine said "fewer incidents" on stage.'},
                             {"items": []})) == 0)
    case("X3: a word-internal match ('incident' inside 'incidents') exits 4",
         lambda: cli("check", *files(qd3, {**qd3, "A": 'Small teams win. Ferraine said "incident" on stage.'},
                             {"items": []})) == 4)
    # X4: the X channel
    xs = {"A": "s" * 200, "B": "short post", "C": "another short post"}
    empty = {"items": []}

    def xcheck(a_text, mode):
        d = {**xs, "A": a_text}
        return cli("check", *files(d, d, empty), "--channel", "x", "--x-mode", mode)
    case("X4: a 200-char standalone X post passes", lambda: xcheck("s" * 200, "standalone") == 0)
    case("X4: a 280-char standalone X post passes", lambda: xcheck("s" * 280, "standalone") == 0)
    case("X4: a 281-char standalone X post exits 4", lambda: xcheck("s" * 281, "standalone") == 4)
    case("X4: a thread hook of 200 chars exits 4", lambda: xcheck("s" * 200 + "\n\nsecond post", "thread") == 4)
    case("X4: an oversized later thread post exits 4", lambda: xcheck("short hook\n\n" + "s" * 281, "thread") == 4)
    case("X4: numbered markers split a thread (2/ oversized exits 4; a valid 1/ 2/ thread passes)",
         lambda: xcheck("1/ short hook\n2/ " + "s" * 281, "thread") == 4
         and xcheck("1/ short hook\n2/ second post\n3/ third post", "thread") == 0)
    case("X4: --channel x without --x-mode is refused", lambda: cli("check", *files(xs, xs, empty), "--channel", "x") != 0)
    case("X4: linkedin keeps the 3,000 cap (a 281-char post passes)",
         lambda: cli("check", *files({**xs, "A": "s" * 281}, {**xs, "A": "s" * 281}, empty)) == 0)
    # X7: the first comment
    def comment(text, scheduled, *extra):
        pth = os.path.join(td, f"c{len(os.listdir(td))}.txt")
        open(pth, "w").write(text)
        return cli("comment", "--text", pth, "--scheduled", scheduled, *extra)
    hub_url = "https://hub.example/room-12"
    hub = "Full write-up: " + hub_url
    L = ["https://arxiv.org/abs/2601.00001", "https://acme.example/blog/launch", "https://speaker.example/essay",
         "https://pub.example/report", "https://more.example/six"]
    lm = "\n".join(f"- The paper behind the eval numbers, part {i}: {u}" for i, u in enumerate(L[:3], 1))
    cb = "First surfaced at Room #9; four rooms later, the budget question held."

    def ok3(*extra):
        return [*extra, *sum((["--verified-link", u] for u in L), [])]
    case("X7: a scheduled post with a comment exits 4", lambda: comment(lm, "yes") == 4)
    case("X7: a scheduled post with no comment passes", lambda: comment("", "yes") == 0)
    case("X7: three verified Learn-More links with a why each pass (no Hub page yet)",
         lambda: comment("Go deeper:\n" + lm, "no", *ok3()) == 0)
    case("X7: Learn-More plus the Hub link plus a verified callback pass",
         lambda: comment(lm + "\n" + hub + "\n" + cb, "no", *ok3("--hub", hub_url, "--verified-callback", cb)) == 0)
    case("X7: the Hub link alone exits 4 (the comment carries the Learn-More set)",
         lambda: comment(hub, "no", "--hub", hub_url) == 4)
    case("X7: two Learn-More links exit 4", lambda: comment("\n".join(lm.splitlines()[:2]), "no", *ok3()) == 4)
    case("X7: six Learn-More links exit 4",
         lambda: comment(lm + "\n" + "\n".join(f"- Also worth reading here: {u}" for u in L[3:] + ["https://x.example/7"]),
                         "no", *ok3("--verified-link", "https://x.example/7")) == 4)
    case("X7: an unverified link exits 4", lambda: comment(lm, "no", "--verified-link", L[0], "--verified-link", L[1]) == 4)
    case("X7: a bare link with no why exits 4",
         lambda: comment(lm + "\n" + L[3], "no", *ok3()) == 4)
    case("X7: an unverified callback exits 4", lambda: comment(lm + "\n" + cb, "no", *ok3()) == 4)
    case("X7: a comment over 1,250 characters exits 4",
         lambda: comment(lm + "\n" + cb * 20, "no", *ok3("--verified-callback", cb * 20)) == 4)
    case("X7: a manual post with no comment exits 4 (the Learn-More set is the comment)",
         lambda: comment("", "no") == 4)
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
    c.add_argument("--channel", default="linkedin", choices=CHANNELS)
    c.add_argument("--x-mode", choices=X_MODES, help="required with --channel x")
    m = sub.add_parser("comment", help="the first-comment handoff check (PLAT-03)")
    m.add_argument("--text", help="the comment exactly as it would be posted (omit or empty: no comment)")
    m.add_argument("--scheduled", required=True, choices=("yes", "no"))
    m.add_argument("--verified-callback", action="append", default=[],
                   help="a callback sentence confirmed against a published post (repeatable)")
    m.add_argument("--verified-link", action="append", default=[],
                   help="a Learn-More URL Claude opened and confirmed (repeatable; 3 to 5 in the comment)")
    m.add_argument("--hub", help="the Hub long-read URL, when the Hub page exists")
    a = ap.parse_args(argv)
    if a.cmd == "comment":
        text = open(a.text, encoding="utf-8").read() if a.text else ""
        errs = comment_check(text, a.scheduled == "yes", a.verified_callback, a.verified_link, a.hub)
        print(json.dumps({"ok": not errs, "chars": len(text.strip()), "scheduled": a.scheduled == "yes",
                          "problems": errs}, ensure_ascii=False, indent=1))
        return 4 if errs else 0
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
    rep = check(drafts, finals, ledger, a.channel, a.x_mode)
    if a.edits:
        ed = json.load(open(a.edits, encoding="utf-8"))
        rep["edits"] = check_edits(drafts, ed if isinstance(ed, list) else ed.get("edits", []), ledger, a.channel,
                                   a.x_mode)
    text = json.dumps(rep, ensure_ascii=False, indent=1)
    if a.out:
        open(a.out, "w", encoding="utf-8").write(text + "\n")
    print(text)
    return 0 if rep["ok"] else 4


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
