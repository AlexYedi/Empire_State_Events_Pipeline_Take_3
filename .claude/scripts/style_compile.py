#!/usr/bin/env python3
"""style_compile: build the editor pack, the ranking rubric and the generated half of the style guide from the rule
registry (YED-546).

  python3 .claude/scripts/style_compile.py                      build every generated output
  python3 .claude/scripts/style_compile.py --check              exit 1 if any output is stale or the registry invalid
  python3 .claude/scripts/style_compile.py --pack --format day-post --channel linkedin    print one sliced pack
  python3 .claude/scripts/style_compile.py --stats              pack sizes (characters, estimated tokens)
  python3 .claude/scripts/style_compile.py --selftest

`.claude/references/style/registry.yaml` is the only hand-edited rule source. It is a strict YAML subset (every string
double-quoted with JSON escapes, tag lists as [a, b]), parsed here without PyYAML so CI needs nothing extra.
Every output is stamped with the registry's sha256 (first 12 hex), and edits cite rule IDs from it.
"""
from __future__ import annotations
import argparse, hashlib, json, os, re, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
STYLE_DIR = os.path.join(ROOT, ".claude", "references", "style")
REGISTRY = os.path.join(STYLE_DIR, "registry.yaml")
PACK_OUT = os.path.join(STYLE_DIR, "editor-pack.md")
RUBRIC_OUT = os.path.join(STYLE_DIR, "rank-rubric.md")
GUIDE = os.path.join(ROOT, ".claude", "references", "content-style-guide.md")
GEN_BEGIN = "<!-- GENERATED:BEGIN style_compile.py; do not edit by hand; edit style/registry.yaml and rebuild -->"
GEN_END = "<!-- GENERATED:END -->"

CHANNELS = ("linkedin", "x", "hub", "comment", "carousel", "connection-note")
FORMATS = ("day-post", "pre-event", "post-event", "livestream", "multi-talk", "roundup", "past-present", "build",
           "series")
FAMILY_TIER = {"FID": 1, "PLAT": 2, "FMT": 4, "VOX": 5, "RANK": 6}
FIELDS = ("id", "tier", "scope", "force", "action", "enforced_by", "rule", "exception", "pass", "fail", "source",
          "status")
ENUMS = {"force": ("block", "advise"), "action": ("edit", "flag", "ask", "rank_only"),
         "enforced_by": ("script", "editor", "ranker", "alex"), "status": ("active", "retired")}
TIER_NAME = {1: "Fidelity and consent", 2: "Platform limits and variant count", 4: "Format", 5: "Voice",
             6: "Taste (rank only)"}


class RegistryError(Exception):
    pass


# ---- the YAML subset ----
def _scalar(v: str, n: int):
    v = v.strip()
    if v.startswith('"'):
        try:
            return json.loads(v)
        except json.JSONDecodeError as e:
            raise RegistryError(f"line {n}: bad quoted string ({e.msg})")
    if v.startswith("["):
        if not v.endswith("]"):
            raise RegistryError(f"line {n}: unclosed list")
        inner = v[1:-1].strip()
        return [x.strip() for x in inner.split(",")] if inner else []
    if re.fullmatch(r"-?\d+", v):
        return int(v)
    if re.fullmatch(r"[A-Za-z0-9_.-]+", v):
        return v
    raise RegistryError(f"line {n}: unquoted value {v!r}; quote every string")


def parse(text: str) -> dict:
    """Top-level `key: value` and `key:` followed by `  - "string"` items or `  - k: v` maps (continued at 4 spaces)."""
    out, key, item = {}, None, None
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        ind = len(line) - len(line.lstrip(" "))
        body = line.strip()
        if ind == 0:
            m = re.fullmatch(r"([a-z_]+):(.*)", body)
            if not m:
                raise RegistryError(f"line {n}: expected 'key: value'")
            key, item = m.group(1), None
            if key in out:
                raise RegistryError(f"line {n}: duplicate key {key}")
            out[key] = _scalar(m.group(2), n) if m.group(2).strip() else []
        elif body.startswith("- "):
            if key is None or not isinstance(out[key], list):
                raise RegistryError(f"line {n}: list item outside a list")
            rest = body[2:].strip()
            m = re.fullmatch(r"([a-z_]+):(.*)", rest)
            if m and not rest.startswith('"'):
                item = {m.group(1): _scalar(m.group(2), n)}
                out[key].append(item)
            else:
                item = None
                out[key].append(_scalar(rest, n))
        else:
            m = re.fullmatch(r"([a-z_]+):(.*)", body)
            if not m or item is None:
                raise RegistryError(f"line {n}: continuation without a map item")
            if m.group(1) in item:
                raise RegistryError(f"line {n}: duplicate field {m.group(1)}")
            item[m.group(1)] = _scalar(m.group(2), n)
    return out


def validate(reg: dict) -> list[str]:
    errs, seen = [], set()
    for k in ("version", "precedence", "editor_contract", "llm_tells", "rank_rubric", "rules"):
        if k not in reg:
            errs.append(f"missing top-level key {k}")
    for r in reg.get("rules", []):
        rid = r.get("id", "?")
        for f in FIELDS:
            if f not in r:
                errs.append(f"{rid}: missing field {f}")
        if rid in seen:
            errs.append(f"{rid}: duplicate rule ID")
        seen.add(rid)
        m = re.fullmatch(r"([A-Z]+)-(\d{2})", str(rid))
        if not m or m.group(1) not in FAMILY_TIER:
            errs.append(f"{rid}: ID must be FAMILY-NN with family in {sorted(FAMILY_TIER)}")
        elif r.get("tier") != FAMILY_TIER[m.group(1)]:
            errs.append(f"{rid}: tier {r.get('tier')} does not match its family (tier {FAMILY_TIER[m.group(1)]})")
        for f, allowed in ENUMS.items():
            if f in r and r[f] not in allowed:
                errs.append(f"{rid}: {f}={r[f]!r} not in {allowed}")
        sc = r.get("scope")
        if not isinstance(sc, list) or not sc:
            errs.append(f"{rid}: scope must be a non-empty tag list")
        else:
            for t in sc:
                if t != "all" and t not in CHANNELS + FORMATS:
                    errs.append(f"{rid}: unknown scope tag {t!r}")
        if r.get("tier") == 6 and r.get("action") != "rank_only":
            errs.append(f"{rid}: tier 6 rules are rank_only")
        if r.get("action") == "rank_only" and r.get("tier") != 6:
            errs.append(f"{rid}: rank_only is for tier 6")
        if not str(r.get("rule", "")).strip():
            errs.append(f"{rid}: empty rule text")
    return errs


def load(path: str = REGISTRY) -> tuple[dict, str]:
    raw = open(path, encoding="utf-8").read()
    reg = parse(raw)
    errs = validate(reg)
    if errs:
        raise RegistryError("; ".join(errs))
    return reg, hashlib.sha256(raw.encode()).hexdigest()[:12]


# ---- scope ----
def applies(rule: dict, fmt: str | None = None, channel: str | None = None) -> bool:
    tags = rule["scope"]
    if "all" in tags:
        return True
    ch = [t for t in tags if t in CHANNELS]
    fm = [t for t in tags if t in FORMATS]
    if channel and ch and channel not in ch:
        return False
    if fmt and fm and fmt not in fm:
        return False
    return True


def active(reg: dict, fmt=None, channel=None, tiers=None):
    return [r for r in reg["rules"] if r["status"] == "active" and (tiers is None or r["tier"] in tiers)
            and applies(r, fmt, channel)]


def check_citation(reg: dict, rule_id: str, fmt=None, channel=None, purpose: str = "edit") -> str | None:
    """None when the citation is valid; otherwise why not. purpose 'edit' needs action edit or flag; 'flag' also
    accepts ask."""
    r = next((x for x in reg["rules"] if x["id"] == rule_id), None)
    if r is None:
        return f"unknown rule ID {rule_id!r}"
    if r["status"] != "active":
        return f"{rule_id} is retired"
    if r["action"] == "rank_only":
        return f"{rule_id} is rank_only and never justifies an edit"
    ok = ("edit", "flag") if purpose == "edit" else ("edit", "flag", "ask")
    if r["action"] not in ok:
        return f"{rule_id} has action {r['action']}, not {'/'.join(ok)}"
    if not applies(r, fmt, channel):
        return f"{rule_id} does not apply to format={fmt} channel={channel}"
    return None


# ---- renderers ----
def _stamp(sha: str, what: str, fmt=None, channel=None) -> str:
    sl = f" · format={fmt}" if fmt else ""
    sl += f" · channel={channel}" if channel else ""
    return f"<!-- {what} · generated by style_compile.py from style/registry.yaml @ {sha}{sl} -->"


def _rule_block(r: dict, examples: bool = True) -> str:
    L = [f"- **{r['id']}** (tier {r['tier']}, {r['action']}): {r['rule']}"]
    if r["exception"]:
        L.append(f"  Exception: {r['exception']}")
    if examples and r["pass"]:
        L.append(f"  Pass: {r['pass']}")
    if examples and r["fail"]:
        L.append(f"  Fail: {r['fail']}")
    return "\n".join(L)


def filled_exemplars(guide: str) -> list[str]:
    """The numbered items under `## Exemplars` in content-style-guide.md that Alex has filled in (TODO slots are
    skipped). Examples teach a voice faster than rules, so the editors must actually see them (G6, 4 Dec)."""
    m = re.search(r"^## Exemplars\n(.*?)(?=^## |^<!-- GENERATED:BEGIN|\Z)", guide, re.S | re.M)
    if not m:
        return []
    items = re.split(r"(?m)^\d+\.\s+", m.group(1))[1:]
    return [i.strip() for i in items if i.strip() and not i.strip().startswith("`TODO")]


def editor_pack(reg: dict, sha: str, fmt=None, channel=None, guide: str | None = None) -> str:
    L = [_stamp(sha, "EDITOR PACK", fmt, channel), f"# Editor pack · registry {sha}", "",
         "Cite rule IDs from this pack only. Precedence (top wins):"]
    L += [f"- {p}" for p in reg["precedence"]]
    L += ["", "## Editor contract"] + [f"- {c}" for c in reg["editor_contract"]]
    for t in (1, 2, 4, 5):
        rs = active(reg, fmt, channel, tiers=(t,))
        if rs:
            L += ["", f"## Tier {t}: {TIER_NAME[t]}"] + [_rule_block(r) for r in rs]
    L += ["", "## LLM tells (VOX-13)"] + [f"- {x}" for x in reg["llm_tells"]]
    if guide is None:
        guide = open(GUIDE, encoding="utf-8").read() if os.path.exists(GUIDE) else ""
    ex = filled_exemplars(guide) if channel != "x" else []   # LinkedIn exemplars would teach X long form
    if ex:
        L += ["", "## Exemplars (Alex-approved posts; match this voice, never copy their facts)"]
        L += [f"{n}. {e}" for n, e in enumerate(ex, 1)]
    return "\n".join(L) + "\n"


def gate_rules(reg: dict, fmt=None, channel=None) -> list[dict]:
    """The rules whose break is a blocking flag: tier 1 and 2, force block, applying to this format and channel. The
    one definition, used by the ranking rubric and by review.py when it sorts edit-pass flags (review X3, X5)."""
    return [r for r in active(reg, fmt, channel, tiers=(1, 2)) if r["force"] == "block"]


def _line(r: dict) -> str:
    return f"- {r['id']}: {r['rule']}" + (f" Exception: {r['exception']}" if r["exception"] else "")


def rank_rubric(reg: dict, sha: str, fmt=None, channel=None) -> str:
    """Gate: force-block tier 1 and 2 rules for this format and channel, each with its exception (PLAT-03: a
    scheduled post has no comment). Advisory tier 1 and 2 rules go to the judgment section: a miss lowers a rank and
    is never a blocking flag (review X5)."""
    L = [_stamp(sha, "RANK RUBRIC", fmt, channel), f"# Ranking rubric · registry {sha}", ""]
    L += [f"- {x}" for x in reg["rank_rubric"]]
    gate = gate_rules(reg, fmt, channel)
    L += ["", "## Gate rules (tier 1 and 2, force block; a break is a blocking_flag)"] + [_line(r) for r in gate]
    adv = [r for r in active(reg, fmt, channel, tiers=(1, 2)) if r not in gate]
    L += ["", "## Judgment (advisory tier 1 and 2 rules; a miss lowers a rank, never a blocking_flag)"]
    L += [_line(r) for r in adv]
    L += ["", "## Taste (tier 6, for near-ties)"] + [_line(r) for r in active(reg, fmt, channel, tiers=(6,))]
    return "\n".join(L) + "\n"


def guide_generated(reg: dict, sha: str) -> str:
    L = [GEN_BEGIN, f"## Rule reference (generated from `style/registry.yaml` @ {sha})", "",
         "Every enforceable rule, by tier. Editors cite these IDs. To change one, edit the registry and run "
         "`python3 .claude/scripts/style_compile.py`.", "", "### Precedence"]
    L += [f"- {p}" for p in reg["precedence"]]
    for t in (1, 2, 4, 5, 6):
        rs = active(reg, tiers=(t,))
        if not rs:
            continue
        L += ["", f"### Tier {t}: {TIER_NAME[t]}"]
        for r in rs:
            L.append(_rule_block(r) + f"\n  Scope: {', '.join(r['scope'])} · {r['force']} · enforced by "
                     f"{r['enforced_by']} · source: {r['source']}")
    L += ["", "### LLM tells (VOX-13)"] + [f"- {x}" for x in reg["llm_tells"]]
    L += ["", "### Editor contract"] + [f"- {c}" for c in reg["editor_contract"]]
    retired = [r for r in reg["rules"] if r["status"] == "retired"]
    if retired:
        L += ["", "### Retired IDs (never reused)"] + [f"- {r['id']}: {r['rule']}" for r in retired]
    L.append(GEN_END)
    return "\n".join(L) + "\n"


def splice_guide(guide_text: str, gen: str) -> str:
    """Replace the generated block (or append one) and leave the hand-written text around it untouched."""
    if GEN_BEGIN in guide_text and GEN_END in guide_text:
        a = guide_text.index(GEN_BEGIN)
        b = guide_text.index(GEN_END) + len(GEN_END)
        rest = guide_text[b:].lstrip("\n")
        return guide_text[:a] + gen + ("\n" + rest if rest else "")
    return guide_text.rstrip("\n") + "\n\n" + gen


def outputs(reg: dict, sha: str) -> dict[str, str]:
    guide = open(GUIDE, encoding="utf-8").read() if os.path.exists(GUIDE) else ""
    return {PACK_OUT: editor_pack(reg, sha), RUBRIC_OUT: rank_rubric(reg, sha),
            GUIDE: splice_guide(guide, guide_generated(reg, sha))}


def build() -> str:
    reg, sha = load()
    for p, t in outputs(reg, sha).items():
        open(p, "w", encoding="utf-8").write(t)
    return sha


def check() -> list[str]:
    try:
        reg, sha = load()
    except (RegistryError, OSError) as e:
        return [f"registry: {e}"]
    probs = []
    for p, t in outputs(reg, sha).items():
        cur = open(p, encoding="utf-8").read() if os.path.exists(p) else None
        if cur != t:
            probs.append(f"stale: {os.path.relpath(p, ROOT)} (run style_compile.py)")
    return probs


def stats(reg: dict, sha: str) -> str:
    L = [f"registry {sha}: {len(active(reg))} active rules"]
    full = editor_pack(reg, sha)
    L.append(f"  editor pack (all formats): {len(full):,} chars, ~{len(full) // 4:,} tokens")
    for f in FORMATS:
        p = editor_pack(reg, sha, f, "linkedin" if f not in ("build",) else None)
        L.append(f"  editor pack {f}/linkedin: {len(p):,} chars, ~{len(p) // 4:,} tokens")
    rb = rank_rubric(reg, sha)
    L.append(f"  rank rubric: {len(rb):,} chars, ~{len(rb) // 4:,} tokens")
    return "\n".join(L)


# ---- selftest ----
def selftest() -> bool:
    ok = True

    def c(name, cond):
        nonlocal ok
        ok &= bool(cond)
        print(("ok  " if cond else "FAIL"), name)

    good = '''version: 3
precedence:
  - "p"
editor_contract:
  - "c"
llm_tells:
  - "t"
rank_rubric:
  - "r"
rules:
  - id: "FID-01"
    tier: 1
    scope: [all]
    force: "block"
    action: "edit"
    enforced_by: "editor"
    rule: "Keep hedges, \\"tried to\\" stays."
    exception: ""
    pass: "a"
    fail: "b"
    source: "s"
    status: "active"
  - id: "FMT-06"
    tier: 4
    scope: [day-post, linkedin]
    force: "block"
    action: "edit"
    enforced_by: "script"
    rule: "Day post header."
    exception: ""
    pass: ""
    fail: ""
    source: "s"
    status: "active"
  - id: "RANK-01"
    tier: 6
    scope: [all]
    force: "advise"
    action: "rank_only"
    enforced_by: "ranker"
    rule: "Taste."
    exception: ""
    pass: ""
    fail: ""
    source: "s"
    status: "active"
'''
    reg = parse(good)
    c("parse: quoted string with escapes", reg["rules"][0]["rule"] == 'Keep hedges, "tried to" stays.')
    c("parse: flow list and int", reg["rules"][1]["scope"] == ["day-post", "linkedin"] and reg["rules"][1]["tier"] == 4)
    c("validate: clean registry", validate(reg) == [])
    bad = good.replace('id: "FMT-06"', 'id: "FID-01"')
    c("validate: duplicate ID caught", any("duplicate rule ID" in e for e in validate(parse(bad))))
    c("validate: tier/family mismatch caught", any("does not match its family" in e
                                                  for e in validate(parse(good.replace("tier: 4", "tier: 5")))))
    c("validate: unknown scope tag caught", any("unknown scope tag" in e
                                               for e in validate(parse(good.replace("[day-post, linkedin]",
                                                                                    "[day-post, tiktok]")))))
    try:
        parse("version: 3\nrules:\n  - id: FID-01 extra words\n"); c("parse: unquoted prose refused", False)
    except RegistryError:
        c("parse: unquoted prose refused", True)
    c("scope: day-post rule applies to day-post/linkedin", applies(reg["rules"][1], "day-post", "linkedin"))
    c("scope: day-post rule skips post-event", not applies(reg["rules"][1], "post-event", "linkedin"))
    c("scope: day-post rule skips x", not applies(reg["rules"][1], "day-post", "x"))
    c("cite: valid edit citation", check_citation(reg, "FID-01", "post-event", "linkedin") is None)
    c("cite: unknown ID refused", "unknown" in (check_citation(reg, "VOX-99") or ""))
    c("cite: rank_only refused", "rank_only" in (check_citation(reg, "RANK-01") or ""))
    c("cite: out-of-scope refused", "does not apply" in (check_citation(reg, "FMT-06", "post-event", "linkedin") or ""))
    pack = editor_pack(reg, "abc123", "post-event", "linkedin")
    c("pack: stamped with sha", "@ abc123" in pack and "format=post-event" in pack)
    c("pack: slices out the day-post rule", "FMT-06" not in pack and "FID-01" in pack)
    c("pack: never carries rank_only rules", "RANK-01" not in pack)
    rb = rank_rubric(reg, "abc123", "post-event", "linkedin")
    c("rubric: gate lists only force-block rules for the post's format and channel",
      "FID-01" in rb.split("## Judgment")[0] and "FMT-06" not in rb and "format=post-event" in rb)
    g = guide_generated(reg, "abc123")
    c("guide: splice replaces only the generated block",
      splice_guide("# Head\nhand text\n\n" + g + "\n## Tail\n", guide_generated(reg, "def456")).count(GEN_BEGIN) == 1
      and "hand text" in splice_guide("# Head\nhand text\n", g))
    # the real registry
    try:
        real, sha = load()
        c("real registry: parses and validates", True)
        c("real registry: every family present", {r["id"].split("-")[0] for r in real["rules"]} >= set(FAMILY_TIER))
        c("real registry: no rule text carries an em dash", not any("—" in r["rule"] for r in real["rules"]))
        rb = rank_rubric(real, sha, "day-post", "linkedin")
        gate = rb.split("## Gate rules")[1].split("## Judgment")[0]
        judged = rb.split("## Judgment")[1].split("## Taste")[0]
        plat03 = next((l for l in gate.splitlines() if l.startswith("- PLAT-03:")), "")
        c("X5: a scheduled LinkedIn post with no comment is no gate entry (PLAT-03 keeps its exception)",
          "Scheduled posts ship with no comment" in plat03)
        c("X5: a hashtag-count miss is no gate entry (PLAT-06 is advisory: judgment section only)",
          "PLAT-06" not in gate and "PLAT-06" in judged)
        c("X5: a LinkedIn day post's gate has no X rule; an X post's gate has no LinkedIn cap",
          "PLAT-04" not in rb and "PLAT-04" in rank_rubric(real, sha, "pre-event", "x")
          and "PLAT-01" not in rank_rubric(real, sha, "pre-event", "x").split("## Judgment")[0])
        c("X5: gate_rules is force block only", all(r["force"] == "block" for r in gate_rules(real, "day-post",
                                                                                                "linkedin")))
        c("real registry: day-post pack carries FMT-06, post-event pack does not",
          "FMT-06" in editor_pack(real, sha, "day-post", "linkedin")
          and "FMT-06" not in editor_pack(real, sha, "post-event", "linkedin"))
    except (RegistryError, OSError) as e:
        c(f"real registry: {e}", False)
    g = ("## Exemplars\n\nIntro.\n\n1. `TODO(alex-rated)`: slot.\n2. A real post: \"Four rooms later...\" Why: receipts.\n"
         "\n<!-- GENERATED:BEGIN x -->\n## Rule reference\n1. not an exemplar\n")
    c("G6: filled exemplars are extracted; TODO slots and the generated section are not",
      filled_exemplars(g) == ['A real post: "Four rooms later..." Why: receipts.'])
    reg_ = parse(good) if "parse" in globals() else None
    if reg_ is not None:
        c("G6: the editor pack carries filled exemplars", "Four rooms later" in editor_pack(reg_, "s", guide=g))
        c("G6: an X editor pack carries no LinkedIn exemplar",
          "Four rooms later" not in editor_pack(reg_, "s", channel="x", guide=g))
        c("G6: no filled exemplar, no exemplar section", "## Exemplars" not in editor_pack(reg_, "s", guide="## Exemplars\n1. `TODO`\n"))
    print("selftest", "PASS" if ok else "FAIL")
    return ok


def main(argv) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--stats", action="store_true")
    ap.add_argument("--pack", action="store_true", help="print one editor pack to stdout")
    ap.add_argument("--format", choices=FORMATS)
    ap.add_argument("--channel", choices=CHANNELS)
    a = ap.parse_args(argv)
    if a.selftest:
        return 0 if selftest() else 1
    if a.check:
        probs = check()
        for p in probs:
            print(p)
        print("check:", "PASS" if not probs else "FAIL")
        return 0 if not probs else 1
    if a.pack or a.stats:
        reg, sha = load()
        print(stats(reg, sha) if a.stats else editor_pack(reg, sha, a.format, a.channel), end="" if a.pack else "\n")
        return 0
    sha = build()
    print(f"built from registry {sha}: {', '.join(os.path.relpath(p, ROOT) for p in (PACK_OUT, RUBRIC_OUT, GUIDE))}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
