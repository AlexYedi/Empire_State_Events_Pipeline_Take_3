#!/usr/bin/env python3
"""fact_check_log — keep every output-evaluator verdict, and count them by month (YED-698).

The evaluator is read-only and its findings used to live only in a chat reply. The parent runs this after each
dispatch. It reads the evaluator's own saved reply, so nobody retypes a verdict.

  fact_check_log.py add --draft ID --mode quote|source --agent AGENT_ID      # the id the Agent tool returned
  fact_check_log.py add --draft ID --mode quote|source --report R.md --model MODEL_ID    # from a file instead
  fact_check_log.py settle --run RUN --item N[,N…] --as fixed|cut|kept|verified [--note T]
  fact_check_log.py open [--draft ID]            # fails nobody has settled yet
  fact_check_log.py count [--month YYYY-MM]      # by month, mode and model
  fact_check_log.py --selftest                   # offline

--draft is the draft's key in the Notion payload: `draft:<event-slug>:<content-type>[:<n>]`.
What happened to a fail: fixed (copy changed) · cut (claim removed) · kept (Alex kept the copy) · verified (checked,
and the copy was right). fixed and cut mean the evaluator was right; kept and verified mean it was a false alarm.

The log is `.claude/.state/fact-checks/verdicts.jsonl` in the MAIN checkout (gitignored), also when run from a
worktree. Append-only: `settle` adds a row, it never edits one. Adding the same reply twice changes nothing.
Exit codes: 0 ok · 2 bad input, nothing written · 3 written, but the reply's own FAIL count and the parsed rows disagree.
The count cannot see what the evaluator missed: only Alex's blind labels can (YED-430).
"""
from __future__ import annotations
import argparse, collections, datetime, glob, hashlib, json, os, re, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PASS = ("VERBATIM", "SLIDE", "NOT-A-QUOTE", "CITED", "FROM-ROOM", "ALEX-VIEW")
FAIL = ("PARAPHRASE-AS-QUOTE", "MISATTRIBUTED", "UNVERIFIABLE", "EMAIL-SIGNAL", "UNSOURCED", "CONTRADICTED")
RIGHT, FALSE_ALARM = ("fixed", "cut"), ("kept", "verified")
CODE = re.compile(r"(?<![A-Z-])(" + "|".join(sorted(PASS + FAIL, key=len, reverse=True)) + r")(?![A-Z-])", re.I)
PLAIN = re.compile(r"\W*(PASS|FAIL)\b", re.I)    # a bare pass or fail counts only at the start of the cell
STATED = re.compile(r"Verdict:?\W*(?:(PASS)\b|FAIL\W*(\d+))", re.I)
DRAFT = re.compile(r"^[a-z_]+:[a-z0-9-]+(:[A-Za-z0-9_.-]+)*$")


def log_path() -> str:
    if os.environ.get("FACT_CHECK_LOG"):
        return os.environ["FACT_CHECK_LOG"]
    git = subprocess.run(["git", "-C", HERE, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                         capture_output=True, text=True, check=True).stdout.strip()
    return os.path.join(os.path.dirname(git), ".claude", ".state", "fact-checks", "verdicts.jsonl")


def cells(line: str) -> list[str]:
    return [c.replace("\\|", "|").strip() for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]


def parse(report: str) -> tuple[list[dict], list[str]]:
    """Every row of every findings table -> items; rows in such a table with no known code -> leftovers."""
    items, leftovers, head = [], [], None
    for line in report.splitlines():
        if not line.lstrip().startswith("|"):
            head = None
            continue
        row = cells(line)
        names = [re.sub(r"[*_`]", "", c).strip().lower() for c in row]
        if "code" in names and len(row) > 1:
            head = names
            continue
        if head is None or all(re.fullmatch(r":?-+:?", c) for c in row):
            continue
        at = head.index("code")
        m = (CODE.search(row[at]) or PLAIN.match(row[at])) if at < len(row) else None
        if not m:
            leftovers.append(line.strip())
            continue
        code = m.group(1).upper()
        rest = [(h, c) for i, (h, c) in enumerate(zip(head, row)) if i != at]
        pick = lambda *keys: next((c for h, c in rest if h.startswith(keys)), "")
        before = [c for i, (h, c) in enumerate(zip(head, row)) if i < at and h != "#"]
        items.append({"item": " · ".join(c for c in before if c), "code": code,
                      "verdict": "fail" if code in FAIL + ("FAIL",) else "pass",
                      "evidence": pick("evidence"), "direction": pick("direction", "fix", "call", "note", "minimal")})
    for n, it in enumerate(items, 1):
        it["n"] = n
    return items, leftovers


def stated_fails(report: str) -> int | None:
    m = STATED.search(report)
    return None if not m else 0 if m.group(1) else int(m.group(2))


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
            return [json.loads(l) for l in f if l.strip()]
    except FileNotFoundError:
        return []


def append(path: str, rows: list[dict]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


def add(path: str, draft: str, mode: str, report: str, model: str, day: str) -> int:
    if not DRAFT.match(draft):
        raise ValueError(f"--draft must be a payload key like draft:<event-slug>:linkedin_post_pre, got {draft!r}")
    if not model or model in ("opus", "sonnet", "haiku", "fable"):
        raise ValueError("--model must be the exact model id, not an alias")
    datetime.date.fromisoformat(day)
    items, leftovers = parse(report)
    if not items:
        raise ValueError("no findings table with a Code column in this reply; nothing written")
    run = hashlib.sha256(f"{draft}\0{mode}\0{report}".encode()).hexdigest()[:10]
    if any(r.get("run") == run and r["kind"] == "verdict" for r in read(path)):
        print(f"run {run} is already in the log; nothing added")
        return 0
    append(path, [{"kind": "verdict", "run": run, "date": day, "draft": draft, "mode": mode, "model": model, **it}
                  for it in items])
    fails = [it for it in items if it["verdict"] == "fail"]
    print(f"run {run}: {len(items)} items, {len(fails)} fail(s) -> {path}")
    for it in fails:
        print(f"  {it['n']}. {it['code']} · {it['item'][:110]}")
    said, off = stated_fails(report), []
    if said is not None and said != len(fails):
        off.append(f"the reply says {said} fail(s), {len(fails)} parsed")
    if leftovers:
        off.append(f"{len(leftovers)} row(s) with no known code:\n    " + "\n    ".join(l[:160] for l in leftovers))
    for o in off:
        print(f"CHECK BY HAND: {o}", file=sys.stderr)
    return 3 if off else 0


def fold(rows: list[dict]) -> list[dict]:
    """Verdict rows, each with `outcome`: the latest settle row for it, else 'open' on a fail, None on a pass."""
    settled = {(r["run"], r["n"]): r["outcome"] for r in rows if r["kind"] == "settle"}
    return [{**r, "outcome": settled.get((r["run"], r["n"]), "open") if r["verdict"] == "fail" else None}
            for r in rows if r["kind"] == "verdict"]


def settle(path: str, run: str, ns: list[int], outcome: str, note: str) -> None:
    fails = {r["n"] for r in fold(read(path)) if r["run"] == run and r["verdict"] == "fail"}
    bad = [n for n in ns if n not in fails]
    if bad:
        raise ValueError(f"run {run} has no fail numbered {bad}; its fails are {sorted(fails)}")
    today = datetime.date.today().isoformat()
    append(path, [{"kind": "settle", "run": run, "n": n, "outcome": outcome, "date": today, "note": note} for n in ns])
    print(f"run {run}: {len(ns)} fail(s) settled as {outcome}")


def count(rows: list[dict], month: str | None = None) -> str:
    groups = collections.defaultdict(list)
    for r in fold(rows):
        if not month or r["date"].startswith(month):
            groups[(r["date"][:7], r["mode"], r["model"])].append(r)
    if not groups:
        return "no verdicts logged" + (f" in {month}" if month else "")
    out = ["| Month | Mode | Model | Drafts | Runs | Fails | Right (fixed or cut) | False alarm (kept or verified) | Open "
           "| With no check |", "|" + "---|" * 10]
    for (mo, mode, model), rs in sorted(groups.items()):
        o = collections.Counter(r["outcome"] for r in rs)
        right, wrong = sum(o[k] for k in RIGHT), sum(o[k] for k in FALSE_ALARM)
        out.append(f"| {mo} | {mode} | {model} | {len({r['draft'] for r in rs})} | {len({r['run'] for r in rs})} | "
                   f"{right + wrong + o['open']} | {right} | {wrong} | {o['open']} | 0 caught, {right} would have shipped |")
    return "\n".join(out + ["", "With no check every item passes. Misses are not in this table: it only sees what the "
                            "evaluator flagged."])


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
    items, left = parse(SAMPLE)
    checks = [
        ("every findings table is read, other tables are not", len(items) == 5 and not left),
        ("bold, suffixed and PASS codes", [i["code"] for i in items] == ["UNSOURCED", "CONTRADICTED", "CITED", "PASS", "VERBATIM"]),
        ("fail and pass split", [i["verdict"] for i in items] == ["fail", "fail", "pass", "pass", "pass"]),
        ("escaped pipe stays in its cell", items[0]["evidence"] == "none | searched" and items[0]["direction"] == "Soften"),
        ("unknown code is a leftover, not a pass", parse("| Item | Code |\n|---|---|\n| x | OVERSTATED |")[1] != []),
        ("lower-case pass is read; 'see the first fail row' is a leftover",
         [len(x) for x in parse("| Item | Code |\n|---|---|\n| x | pass |\n| y | see the first fail row |")] == [1, 1]),
        ("NOT-A-QUOTE is not read as PARAPHRASE-AS-QUOTE", parse("| Item | Code |\n|---|---|\n| x | NOT-A-QUOTE |")[0][0]["verdict"] == "pass"),
        ("stated count", stated_fails(SAMPLE) == 2 and stated_fails("**Verdict: PASS.** all") == 0 and stated_fails("none") is None),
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
            first, again = add(p, key, "source", SAMPLE, "claude-x-1", "2026-12-10"), add(p, key, "source", SAMPLE, "claude-x-1", "2026-12-10")
            n = len(read(p))
            short = add(p, key, "quote", SAMPLE.replace("FAIL 2", "FAIL 3"), "claude-x-1", "2026-12-10")
            run = read(p)[0]["run"]
            settle(p, run, [1], "fixed", ""); settle(p, run, [2], "kept", ""); settle(p, run, [2], "verified", "")
            bad = [refused(lambda: settle(p, run, [3], "fixed", "")), refused(lambda: add(p, "my draft", "source", SAMPLE, "claude-x-1", "2026-12-10")),
                   refused(lambda: add(p, key, "source", SAMPLE + " ", "opus", "2026-12-10")),
                   refused(lambda: add(p, key, "source", "Looks fine.", "claude-x-1", "2026-12-10"))]
            sub = os.path.join(d, ".claude/projects/p/s/subagents"); os.makedirs(sub)
            for a, kind in (("a1", "output-evaluator"), ("a2", "reviewer")):
                json.dump({"agentType": kind}, open(os.path.join(sub, f"agent-{a}.meta.json"), "w"))
                with open(os.path.join(sub, f"agent-{a}.jsonl"), "w") as f:
                    for c in ({"type": "text", "text": "reading"}, {"type": "tool_use", "name": "SubagentHandback", "input": {"message": SAMPLE}},
                              {"type": "text", "text": "done"}):
                        f.write(json.dumps({"type": "assistant", "timestamp": "2026-12-10T18:00:00Z", "message": {"model": "claude-x-1", "content": [c]}}) + "\n")
            got, other = from_agent("agent-a1", d), refused(lambda: from_agent("a2", d))
        finally:
            sys.stdout, sys.stderr = out, err
        line = next(l for l in count(read(p), "2026-12").splitlines() if "| source |" in l)
        checks += [
            ("add writes every item once", first == again == 0 and n == 5),
            ("a count that disagrees exits 3 but is kept", short == 3 and len(read(p)) > n),
            ("the last settle wins; right and false alarm split", "| 2 | 1 | 1 | 0 | 0 caught, 1 would have shipped |" in line),
            ("refused: settling a pass, a bad draft id, a model alias, no table", all(bad)),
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
    a.add_argument("--date", default=datetime.date.today().isoformat(), help="with --report only")
    s = sub.add_parser("settle")
    s.add_argument("--run", required=True)
    s.add_argument("--item", required=True)
    s.add_argument("--as", dest="outcome", required=True, choices=RIGHT + FALSE_ALARM)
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
            return add(path, x.draft, x.mode, report, model, day)
        if x.cmd == "settle":
            settle(path, x.run, [int(n) for n in x.item.split(",")], x.outcome, x.note)
        elif x.cmd == "open":
            rows = [r for r in fold(read(path)) if r["outcome"] == "open" and x.draft in (None, r["draft"])]
            print("\n".join(f"{r['run']} {r['n']} · {r['draft']} · {r['code']} · {r['item'][:110]}" for r in rows) or "no open fails")
        else:
            print(count(read(path), x.month))
    except (ValueError, OSError) as e:
        print(f"fact_check_log: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
