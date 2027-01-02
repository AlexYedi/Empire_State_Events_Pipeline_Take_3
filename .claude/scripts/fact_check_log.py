#!/usr/bin/env python3
"""fact_check_log — keep every output-evaluator verdict, and count them by month (YED-698).

The evaluator is read-only and its findings used to live only in a chat reply. The parent runs this after each
dispatch. It reads the evaluator's own saved reply, so nobody retypes a verdict.

  fact_check_log.py add --draft ID --mode quote|source --agent AGENT_ID      # the id the Agent tool returned
  fact_check_log.py add --draft ID --mode quote|source --report R.md --model MODEL_ID    # from a file instead
      [--replace RUN]       # this report corrects RUN, which then stops counting
  fact_check_log.py settle --run RUN --item N[,N…] --as fixed|cut|kept|verified|passed [--note T]
  fact_check_log.py open [--draft ID]            # what nobody has settled yet, with its run and item number
  fact_check_log.py count [--month YYYY-MM]      # by month, mode and model
  fact_check_log.py --selftest                   # offline

--draft is the draft's key in the Notion payload: `draft:<event-slug>:<content-type>[:<n>]`. --mode is used for a row
whose code belongs to neither mode; otherwise the code decides, so one reply covering both modes is logged once.
What happened to a fail: fixed (copy changed) · cut (claim removed) · kept (Alex kept the copy, which does not say the
evaluator was wrong) · verified (checked, and the copy was right: a false alarm). A row whose code is not in the
evaluator's list is stored as `unread` and stays open until someone settles it; `passed` is for an unread row that
turns out to be a pass.

The log is `.claude/.state/fact-checks/verdicts.jsonl` in the MAIN checkout (gitignored), also when run from a
worktree. Append-only: settle and --replace add rows, they never edit one. Adding the same reply twice changes nothing.
Exit codes: 0 ok · 2 bad input, nothing written · 3 written, but something needs a look (it prints what and why).
The count cannot see what the evaluator missed: only Alex's blind labels can (YED-430).
"""
from __future__ import annotations
import argparse
import collections
import datetime
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
QUOTE, SOURCE = (("VERBATIM", "SLIDE", "NOT-A-QUOTE", "PARAPHRASE-AS-QUOTE", "MISATTRIBUTED", "UNVERIFIABLE"),
                 ("CITED", "FROM-ROOM", "ALEX-VIEW", "EMAIL-SIGNAL", "UNSOURCED", "CONTRADICTED"))
FAIL = QUOTE[3:] + SOURCE[3:]
OUTCOMES = ("fixed", "cut", "kept", "verified", "passed")
CODE = re.compile(r"(?<![A-Z-])(NOT\s+)?(" + "|".join(sorted(QUOTE + SOURCE, key=len, reverse=True)) + r")(?![A-Z-])", re.I)
PLAIN = re.compile(r"\W*(PASS|FAIL)\b", re.I)    # a bare pass or fail counts only at the start of the cell
STATED = re.compile(r"Verdict:?\W*(?:(PASS)\b|FAIL\W*(\d+))", re.I)
HEADS = ("code", "result", "verdict", "p/f", "call")    # the column that holds the code, best first
DRAFT = re.compile(r"^[a-z_]+:[a-z0-9-]+(:[A-Za-z0-9_.-]+)*$")


def log_path() -> str:
    if os.environ.get("FACT_CHECK_LOG"):
        return os.environ["FACT_CHECK_LOG"]
    git = subprocess.run(["git", "-C", HERE, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                         capture_output=True, text=True, check=True).stdout.strip()
    return os.path.join(os.path.dirname(git), ".claude", ".state", "fact-checks", "verdicts.jsonl")


def cells(line: str) -> list[str]:
    return [c.replace("\\|", "|").strip() for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]


def read_code(cell: str) -> tuple[str, str]:
    """(code, pass|fail|unread). Any fail code in the cell wins over a pass code; "not verbatim" is unread."""
    found = [(m.group(2).upper(), bool(m.group(1))) for m in CODE.finditer(cell)]
    fails = [c for c, negated in found if c in FAIL and not negated]
    plain = PLAIN.match(cell)
    if fails:
        return fails[0], "fail"
    if plain and plain.group(1).upper() == "FAIL":
        return "FAIL", "fail"
    if any(negated for _, negated in found) or not (found or plain):
        return cell[:80], "unread"
    return (found[0][0] if found else "PASS"), "pass"


def pick(row: list[tuple[str, str]], *heads: str) -> str:
    return next((cell for head, cell in row if head.startswith(heads)), "")


def parse(report: str) -> list[dict]:
    """Every row of every findings table, numbered from 1 in reading order."""
    items, head, at = [], None, 0
    for line in report.splitlines():
        if not line.lstrip().startswith("|"):
            head = None
            continue
        row = cells(line)
        if head is None:                                   # the first line of a table is its header
            head = [re.sub(r"[*_`]", "", c).strip().lower() for c in row]
            at = next((head.index(h) for h in HEADS if h in head), -1)
            continue
        if at < 0 or all(re.fullmatch(r":?-+:?", c) for c in row):
            continue
        code, verdict = read_code(row[at]) if at < len(row) else ("", "unread")
        rest = [(h, c) for i, (h, c) in enumerate(zip(head, row)) if i != at]
        what = [c for i, (h, c) in enumerate(zip(head, row)) if i != at and c
                and h != "#" and not h.startswith(("evidence", "direction", "fix", "note", "minimal"))]
        items.append({"n": len(items) + 1, "item": " · ".join(what), "code": code, "verdict": verdict,
                      "evidence": pick(rest, "evidence"), "direction": pick(rest, "direction", "fix", "call", "note", "minimal")})
    return items


def stated_fails(report: str) -> int | None:
    """The fails the reply itself claims, summed over its verdict lines; None when no line is readable."""
    said = [int(m.group(2) or 0) for m in STATED.finditer(report)]
    return sum(said) if said else None


def from_agent(agent: str, home: str | None = None) -> tuple[str, str, str]:
    """(reply, exact model id, UTC date) from the saved transcript of one output-evaluator dispatch."""
    agent = agent.removeprefix("agent-")
    if not re.fullmatch(r"[A-Za-z0-9]+", agent):
        raise ValueError(f"not an agent id: {agent!r}")
    hits = glob.glob(os.path.join(home or os.path.expanduser("~"), ".claude/projects/*/*/subagents", f"agent-{agent}.jsonl"))
    if len(hits) != 1:
        raise ValueError(f"{len(hits)} saved transcripts for agent {agent}; pass --report and --model instead")
    with open(hits[0][:-6] + ".meta.json", encoding="utf-8") as f:
        kind = json.load(f).get("agentType")
    if kind != "output-evaluator":
        raise ValueError(f"agent {agent} is {kind!r}, not output-evaluator")
    reply = model = day = ""
    handed = False
    with open(hits[0], encoding="utf-8") as f:
        for line in f:
            r = json.loads(line) if line.strip() else {}
            if r.get("type") != "assistant" or r["message"].get("model") in (None, "<synthetic>"):
                continue
            for b in r["message"].get("content") or []:
                back = b.get("input", {}).get("message") if b.get("name") == "SubagentHandback" else None
                text = back or (b.get("text") if b.get("type") == "text" and not handed else None)
                if text:
                    reply, model, day, handed = text, r["message"]["model"], r.get("timestamp", "")[:10], bool(back) or handed
    if not reply:
        raise ValueError(f"agent {agent} has no reply yet")
    return reply, model, day


def read(path: str) -> list[dict]:
    try:
        with open(path, encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]
    except FileNotFoundError:
        return []


def append(path: str, rows: list[dict]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


def live(rows: list[dict]) -> list[dict]:
    """Verdict rows of runs not replaced, each with `outcome`: its latest settle, else open, or None on a pass."""
    gone = {r["run"] for r in rows if r["kind"] == "void"}
    settled = {(r["run"], r["n"]): r["outcome"] for r in rows if r["kind"] == "settle"}
    return [{**r, "outcome": None if r["verdict"] == "pass" else settled.get((r["run"], r["n"]), "open")}
            for r in rows if r["kind"] == "verdict" and r["run"] not in gone]


def add(path: str, draft: str, mode: str, report: str, model: str, day: str, replace: str | None = None) -> int:
    if not DRAFT.match(draft):
        raise ValueError(f"--draft must be a payload key like draft:<event-slug>:linkedin_post_pre, got {draft!r}")
    if not model or model in ("opus", "sonnet", "haiku", "fable"):
        raise ValueError("--model must be the exact model id, not an alias")
    datetime.date.fromisoformat(day)
    items, old = parse(report), read(path)
    if not items:
        raise ValueError("no findings table in this reply; nothing written. Copy its findings into a file as a table "
                         "with the columns Item, Code, Evidence, Direction, then add that with --report and --model")
    if replace and replace not in {r["run"] for r in live(old)}:
        raise ValueError(f"--replace: no live run {replace}")
    run = hashlib.sha256(f"{draft}\0{report}".encode()).hexdigest()[:10]
    if any(r["run"] == run for r in old):
        print(f"run {run} is already in the log; nothing added")
        return 0
    said = stated_fails(report)
    got = sum(it["verdict"] != "pass" for it in items)
    for it in items:
        it["mode"] = "quote" if it["code"] in QUOTE else "source" if it["code"] in SOURCE else mode
    append(path, ([{"kind": "void", "run": replace, "by": run, "date": day}] if replace else [])
           + [{"kind": "verdict", "run": run, "date": day, "draft": draft, "model": model, "stated_fails": said, **it}
              for it in items])
    print(f"run {run}: {len(items)} items, {got} to settle -> {path}")
    for it in items:
        if it["verdict"] != "pass":
            print(f"  {it['n']}. {it['verdict']} · {it['code']} · {it['item'][:110]}")
    look = []
    if any(it["verdict"] == "unread" for it in items):
        look.append("a row marked unread has a code this script does not know; read it and settle it like a fail, or "
                    "--as passed")
    if said is None:
        look.append("the reply states no fail count to compare with; compare the list above with the reply")
    elif said != got:
        look.append(f"the reply states {said} fail(s), {got} listed above; if one is missing, put the full findings "
                    f"table in a file and add it with --report --model --replace {run}")
    for o in look:
        print(f"CHECK BY HAND: {o}", file=sys.stderr)
    return 3 if look else 0


def settle(path: str, run: str, ns: list[int], outcome: str, note: str) -> None:
    rows = {r["n"]: r for r in live(read(path)) if r["run"] == run and r["verdict"] != "pass"}
    bad = [n for n in ns if n not in rows or (outcome == "passed" and rows[n]["verdict"] != "unread")]
    if bad:
        raise ValueError(f"run {run}: cannot settle {bad} as {outcome}; to settle: {sorted(rows)}")
    today = datetime.date.today().isoformat()
    append(path, [{"kind": "settle", "run": run, "n": n, "outcome": outcome, "date": today, "note": note} for n in ns])
    for n in ns:
        print(f"{outcome}: {run} {n} · {rows[n]['code']} · {rows[n]['item'][:110]}")


def count(rows: list[dict], month: str | None = None) -> str:
    groups = collections.defaultdict(list)
    for r in live(rows):
        if not month or r["date"].startswith(month):
            groups[(r["date"][:7], r["mode"], r["model"])].append(r)
    if not groups:
        return "no verdicts logged" + (f" in {month}" if month else "")
    out = ["| Month | Mode | Model | Drafts | Checks | Items | Flagged | Evaluator right (fixed or cut) | Kept by Alex "
           "| False alarm | Open | of which unread |", "|" + "---|" * 12]
    right = still = 0
    for (mo, mode, model), rs in sorted(groups.items()):
        o = collections.Counter(r["outcome"] for r in rs)
        good = o["fixed"] + o["cut"]
        right, still = right + good, still + o["open"]
        unread = sum(r["verdict"] == "unread" and r["outcome"] == "open" for r in rs)
        out.append(f"| {mo} | {mode} | {model} | {len({r['draft'] for r in rs})} | {len({r['run'] for r in rs})} | {len(rs)} "
                   f"| {good + o['kept'] + o['verified'] + o['open']} | {good} | {o['kept']} | {o['verified']} | {o['open']} | {unread} |")
    return "\n".join(out + ["", f"Baseline, no check: every item passes, so the {right} confirmed problem(s) would have gone "
                            f"out; {still} flag(s) not settled yet. A draft checked twice counts twice. Misses are not "
                            "here: the log only sees what the evaluator flagged."])


SAMPLE = """## Verdict: FAIL 2 (UNSOURCED 1, CONTRADICTED 1)

| # | Item (variant) | Code | Evidence | Direction |
|---|---|---|---|---|
| 1 | A: "first room" | **UNSOURCED** | none \\| searched | Soften |
| 2 | B: $5 | CONTRADICTED by the price page | says $6 | Fix |
| 3 | C: price | CITED | https://example.com | — |
| 4 | Rule list | PASS (absent) | — | — |

Passes, short form:

| Item | Code | Evidence |
|---|---|---|
| "a line" | VERBATIM | 04:24 |

| Other | Table |
|---|---|
| UNSOURCED | not a finding |
"""


def selftest() -> bool:
    def one(cell: str, head: str = "Code") -> list[tuple[str, str]]:
        return [(i["code"], i["verdict"]) for i in parse(f"| Item | {head} |\n|---|---|\n| x | {cell} |")]

    items = parse(SAMPLE)
    checks = [
        ("every findings table is read, other tables are not", len(items) == 5),
        ("bold, suffixed and PASS codes", [i["code"] for i in items] == ["UNSOURCED", "CONTRADICTED", "CITED", "PASS", "VERBATIM"]),
        ("fail and pass split", [i["verdict"] for i in items] == ["fail", "fail", "pass", "pass", "pass"]),
        ("escaped pipe stays in its cell", items[0]["evidence"] == "none | searched" and items[0]["direction"] == "Soften"),
        ("an unknown code is unread, never a pass", one("OVERSTATED") == [("OVERSTATED", "unread")]
         and one("see the first fail row")[0][1] == "unread"),
        ("a fail code anywhere in the cell wins", one("CITED; figure CONTRADICTED") == [("CONTRADICTED", "fail")]),
        ("'not verbatim' is not a pass", one("NOT VERBATIM")[0][1] == "unread"),
        ("lower-case pass, and a table headed Result", one("pass") == [("PASS", "pass")] == one("pass", "Result")),
        ("NOT-A-QUOTE is not read as PARAPHRASE-AS-QUOTE", one("NOT-A-QUOTE") == [("NOT-A-QUOTE", "pass")]),
        ("stated count, two verdicts summed", stated_fails(SAMPLE) == 2 and stated_fails("**Verdict: PASS.** all") == 0
         and stated_fails("Verdict: PASS\nVerdict: FAIL 2") == 2 and stated_fails("**Verdict: FAIL** (x)") is None),
    ]

    def refused(fn) -> bool:
        try:
            fn()
        except ValueError:
            return True
        return False

    with tempfile.TemporaryDirectory() as d:
        p, key = os.path.join(d, "s", "v.jsonl"), "draft:demo-night:linkedin_post_pre"
        out, sys.stdout, err, sys.stderr = sys.stdout, open(os.devnull, "w"), sys.stderr, open(os.devnull, "w")
        try:
            def log(text: str, mode: str = "source", **k) -> int:
                return add(p, key, mode, text, "claude-x-1", "2026-12-10", **k)

            first, again, other_mode = log(SAMPLE), log(SAMPLE), log(SAMPLE, "quote")
            n, modes = len(read(p)), [r["mode"] for r in read(p)]
            run = read(p)[0]["run"]
            for n_, how in ((1, "fixed"), (2, "kept"), (2, "verified")):
                settle(p, run, [n_], how, "")
            line = next(ln for ln in count(read(p), "2026-12").splitlines() if "| source |" in ln)
            odd = SAMPLE.replace("**UNSOURCED**", "OVERSTATED").replace("FAIL 2", "FAIL 3")
            short = log(odd)
            bad_run = read(p)[-1]["run"]
            shown = count(read(p), "2026-12")
            settle(p, bad_run, [1], "passed", "")
            settled = [r["outcome"] for r in live(read(p)) if r["run"] == bad_run][:2]
            fixed = log(odd + "| 9 | late | UNSOURCED | | |\n", replace=bad_run)
            gone = bad_run not in {r["run"] for r in live(read(p))}
            quiet = log(SAMPLE.replace("FAIL 2 ", "FAIL "))
            bad = [refused(lambda: settle(p, run, [3], "fixed", "")), refused(lambda: settle(p, run, [1], "passed", "")),
                   refused(lambda: add(p, "my draft", "source", SAMPLE, "claude-x-1", "2026-12-10")),
                   refused(lambda: add(p, key, "source", SAMPLE + " ", "opus", "2026-12-10")),
                   refused(lambda: log("Looks fine.")), refused(lambda: log(SAMPLE + "  ", replace="nope"))]
            sub = os.path.join(d, ".claude/projects/p/s/subagents")
            os.makedirs(sub)
            for a, kind in (("a1", "output-evaluator"), ("a2", "reviewer")):
                json.dump({"agentType": kind}, open(os.path.join(sub, f"agent-{a}.meta.json"), "w"))
                with open(os.path.join(sub, f"agent-{a}.jsonl"), "w") as f:
                    for c in ({"type": "text", "text": "reading"}, {"type": "tool_use", "name": "SubagentHandback", "input": {"message": SAMPLE}},
                              {"type": "text", "text": "done"}):
                        f.write(json.dumps({"type": "assistant", "timestamp": "2026-12-10T18:00:00Z", "message": {"model": "claude-x-1", "content": [c]}}) + "\n")
            got, other = from_agent("agent-a1", d), refused(lambda: from_agent("a2", d))
        finally:
            sys.stdout, sys.stderr = out, err
        checks += [
            ("a reply is logged once, whatever mode is passed", first == again == other_mode == 0 and n == 5),
            ("the code decides the mode", modes == ["source"] * 4 + ["quote"]),
            ("the last settle wins; right and false alarm split", "| 4 | 2 | 1 | 0 | 1 | 0 | 0 |" in line),
            ("an unread row is kept, counted open and exits 3", short == 3 and "| 4 | 1 | 0 | 1 | 2 | 1 |" in shown),
            ("an unread row can be settled as passed", settled == ["passed", "open"]),
            ("--replace takes the old run out of the count", gone and fixed in (0, 3)),
            ("no readable fail count exits 3", quiet == 3),
            ("refused: settling a pass, passing a fail, a bad draft id, a model alias, no table, an unknown run", all(bad)),
            ("month filter", count(read(p), "2026-11") == "no verdicts logged in 2026-11"),
            ("reply, model and date come from the saved dispatch", got == (SAMPLE, "claude-x-1", "2026-12-10")),
            ("another agent's reply is refused", other),
        ]
    for name, ok in checks:
        print(("  ✓ " if ok else "  ✗ ") + name)
    print(f"selftest: {sum(v for _, v in checks)}/{len(checks)} pass")
    return all(v for _, v in checks)


def main() -> int:
    if sys.argv[1:] == ["--selftest"]:
        return 0 if selftest() else 1
    ap = argparse.ArgumentParser(description="log and count output-evaluator verdicts")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add")
    a.add_argument("--draft", required=True)
    a.add_argument("--mode", required=True, choices=("quote", "source"))
    src = a.add_mutually_exclusive_group(required=True)
    src.add_argument("--agent")
    src.add_argument("--report")
    a.add_argument("--model")
    a.add_argument("--replace", metavar="RUN", help="an earlier run this report corrects")
    a.add_argument("--date", default=datetime.date.today().isoformat(), help="with --report only")
    s = sub.add_parser("settle")
    s.add_argument("--run", required=True)
    s.add_argument("--item", required=True)
    s.add_argument("--as", dest="outcome", required=True, choices=OUTCOMES)
    s.add_argument("--note", default="")
    o = sub.add_parser("open")
    o.add_argument("--draft")
    c = sub.add_parser("count")
    c.add_argument("--month")
    x = ap.parse_args()
    path = log_path()
    try:
        if x.cmd == "add":
            if x.agent:
                report, model, day = from_agent(x.agent)
            else:
                with open(x.report, encoding="utf-8") as f:
                    report, model, day = f.read(), x.model, x.date
            return add(path, x.draft, x.mode, report, model, day, x.replace)
        if x.cmd == "settle":
            settle(path, x.run, [int(n) for n in x.item.split(",")], x.outcome, x.note)
        elif x.cmd == "open":
            rows = [r for r in live(read(path)) if r["outcome"] == "open" and x.draft in (None, r["draft"])]
            print("\n".join(f"{r['run']} {r['n']} · {r['draft']} · {r['code']} · {r['item'][:110]}" for r in rows) or "nothing open")
        else:
            print(count(read(path), x.month))
    except (ValueError, OSError) as e:
        print(f"fact_check_log: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
