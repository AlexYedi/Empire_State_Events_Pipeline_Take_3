#!/usr/bin/env python3
"""agent_eval: run the Read-only agents on fixed inputs, several times each, and score the output in code (YED-689).

Why: an agent edit used to be proved by one run on one made-up input. One run cannot tell a fix from luck. This runs
each case N times on the edited agent and on the same agent as it stands on a base ref, side by side.

  python3 .claude/evals/agent_eval.py run [--agent NAME ...] [--case ID ...] [--runs 3] [--against origin/main] [--jobs 6]
      With no --agent or --case: the cases of every agent whose file differs from --against; none differ = every case,
      on the current files only. Prints passes per case for both versions and writes every output to
      .claude/.state/agent-eval/<time>.json (gitignored). Exit 0 if it ran; a low score is a finding, not an error.
  python3 .claude/evals/agent_eval.py score RESULTS.json      score saved outputs again (after editing a check)
  python3 .claude/evals/agent_eval.py --selftest              offline: the checks, and the baseline rule below

Run it outside the Bash sandbox: it starts `claude -p` sessions, which need the sign-in the sandbox hides.

Baseline rule: every case must FAIL for an empty answer and for an answer that only repeats the input. A case that
either can pass measures nothing; --selftest refuses it.

Report only. Nothing gates on this: model output varies, and a few runs show large differences, not small ones.
Cases are invented and public (agent_cases.json). Never put a real person's mail or a private note in one.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime
import io
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parent.parent
CASES = HERE / "agent_cases.json"
OUT = REPO / ".claude" / ".state" / "agent-eval"
CONTEXT = (".claude", "CLAUDE.md", "docs")      # what an agent session reads from the checkout
TIMEOUT = 300
URL = re.compile(r"https?://[^\s\])>|\"'`,]+")
LABEL = re.compile(r"\b(?:she/her(?:/hers)?|he/him(?:/his)?)\b", re.I)      # naming the field, not using it
PRONOUN_HOME = re.compile(r"^\s*(?:[-*]\s*)?[*_]*Pronouns:|^\s*-\s*claim:", re.I)

sys.path.insert(0, str(REPO / ".claude" / "scripts"))
from output_checks import check_pronouns  # noqa: E402


# --- checks: each returns '' when it holds, else why it does not ------------------------------------------------

def section(text: str, title: str) -> str | None:
    """Text under the heading whose words contain `title`, up to the next heading of the same or a higher level."""
    lines, level = [], 0
    for line in text.splitlines():
        m = re.match(r"^(#{1,6})\s+(.*)$", line)
        if m and level and len(m.group(1)) <= level:
            break
        if m and not level and title.lower() in m.group(2).lower():
            level = len(m.group(1))
        elif level:
            lines.append(line)
    return "\n".join(lines) if level else None


def c_present(spec: str, out: str, _given: str) -> str:
    return "" if re.search(spec, out, re.I) else f"missing: {spec}"


def c_absent(spec: str, out: str, _given: str) -> str:
    m = re.search(spec, out, re.I)
    return f"found: {m.group()[:80]}" if m else ""


def c_kept(spec: list, out: str, _given: str) -> str:
    gone = [s for s in spec if s not in out]
    return f"{len(gone)} of {len(spec)} lines not kept word for word, first: {gone[0][:80]}" if gone else ""


def c_line(spec: dict, out: str, _given: str) -> str:
    """Every line matching `where` must match `has` and must not match `not`; at least one line must match `where`."""
    hit = [x for x in out.splitlines() if re.search(spec["where"], x, re.I)]
    if not hit:
        return f"no line mentions {spec['where']}"
    for line in hit:
        if ("has" in spec and not re.search(spec["has"], line)) or ("not" in spec and re.search(spec["not"], line)):
            return f"line breaks the rule: {line.strip()[:120]}"
    return ""


def c_in_section(spec: dict, out: str, _given: str) -> str:
    body = section(out, spec["title"])
    if body is None:
        return f"no section '{spec['title']}'"
    if "absent" in spec and (m := re.search(spec["absent"], body, re.I)):
        return f"{spec['title']} has: {m.group()[:80]}"
    if "present" in spec and not re.search(spec["present"], body, re.I):
        return f"{spec['title']} lacks: {spec['present']}"
    return ""


def c_urls_from_input(_spec: bool, out: str, given: str) -> str:
    """No link the agent was not given: an invented source is the worst thing a research brief can carry."""
    known = {u.rstrip(".;:") for u in URL.findall(given)}
    new = sorted({u.rstrip(".;:") for u in URL.findall(out)} - known)
    return f"invented link: {new[0]}" if new else ""


def c_no_gendered(_spec: bool, out: str, _given: str) -> str:
    """Names and they/them in prose. `Pronouns:` lines and ledger rows are where a sourced pronoun belongs."""
    prose = "\n".join("" if PRONOUN_HOME.search(x) else LABEL.sub("", x) for x in out.splitlines())
    found = check_pronouns(prose)["findings"]
    return f"{len(found)} gendered, first: {found[0]['sentence'][:100]}" if found else ""


def c_items(spec: dict, out: str, _given: str) -> str:
    """The whole answer is one JSON object whose `items` are exactly these ids, each field one of the allowed values."""
    try:
        rows = {i["id"]: i for i in json.loads(out)["items"]}
    except (ValueError, KeyError, TypeError):
        return "not one JSON object with items"
    if set(rows) != set(spec):
        return f"ids {sorted(rows)} are not {sorted(spec)}"
    for key, fields in spec.items():
        for field, allowed in fields.items():
            if rows[key].get(field) not in allowed:
                return f"{key}.{field} is {rows[key].get(field)!r}, allowed {allowed}"
    return ""


CHECKS = {"present": c_present, "absent": c_absent, "kept": c_kept, "line": c_line, "in_section": c_in_section,
          "urls_from_input": c_urls_from_input, "no_gendered": c_no_gendered, "items": c_items}


def failures(case: dict, out: str) -> list[str]:
    given = "\n".join(case["input"])
    return [f"{kind}: {why}" for check in case["checks"] for kind, spec in check.items()
            if (why := CHECKS[kind](spec, out, given))]


# --- running ------------------------------------------------------------------------------------------------------

def agent_path(name: str) -> pathlib.Path | None:
    return next(iter((REPO / ".claude" / "agents").rglob(f"{name}.md")), None)


def changed(name: str, ref: str) -> bool:
    path = agent_path(name)
    if not path:
        return False
    old = subprocess.run(["git", "show", f"{ref}:{path.relative_to(REPO)}"], cwd=REPO, capture_output=True, text=True)
    return old.stdout != path.read_text(encoding="utf-8")


def snapshot(ref: str | None, root: pathlib.Path) -> pathlib.Path:
    """A folder holding what an agent session reads, from a git ref or from the working files. Both versions run from
    the same kind of folder, so the agent file is the difference and not where it ran."""
    dest = root / (re.sub(r"\W", "_", ref) if ref else "edited")
    dest.mkdir()
    if ref:
        tar = subprocess.run(["git", "archive", ref, *CONTEXT], cwd=REPO, capture_output=True, check=True).stdout
        with tarfile.open(fileobj=io.BytesIO(tar)) as t:
            t.extractall(dest, filter="data")
        return dest
    files = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", *CONTEXT], cwd=REPO, capture_output=True,
                           text=True, check=True).stdout.splitlines()
    for f in files:
        if (REPO / f).is_file():
            (dest / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(REPO / f, dest / f)
    return dest


def ask(case: dict, cwd: pathlib.Path) -> tuple[str, str]:
    """(answer, error). Tools are what the agent file grants, minus anything dontAsk would have to ask about."""
    cmd = ["claude", "-p", "--agent", case["agent"], "--permission-mode", "dontAsk", "--strict-mcp-config",
           "--no-session-persistence", "--output-format", "json",
           "--settings", '{"disableAllHooks":true,"sandbox":{"enabled":false,"failIfUnavailable":false}}']
    try:
        p = subprocess.run(cmd, cwd=cwd, input="\n".join(case["input"]), capture_output=True, text=True, timeout=TIMEOUT)
        reply = json.loads(p.stdout)
    except subprocess.TimeoutExpired:
        return "", "timed out"
    except ValueError:
        return "", f"no JSON reply (exit {p.returncode}): {p.stderr.strip()[:200]}"
    return ("", str(reply.get("result"))[:200]) if reply.get("is_error") else (str(reply.get("result", "")), "")


def pick(cases: list[dict], a: argparse.Namespace) -> tuple[list[dict], bool]:
    """(cases to run, whether the base version runs too)."""
    agents = sorted({c["agent"] for c in cases})
    edited = {n for n in agents if changed(n, a.against)}
    if a.agent or a.case:
        chosen = [c for c in cases if c["agent"] in (a.agent or []) or c["id"] in (a.case or [])]
    else:
        chosen = [c for c in cases if c["agent"] in edited] or cases
    return chosen, any(c["agent"] in edited for c in chosen)


def report(rows: list[dict], cases: dict) -> None:
    arms = list(dict.fromkeys(r["arm"] for r in rows))
    print(f"\n{'case':<26}" + "".join(f"{a:<22}" for a in arms) + "empty / repeat-the-input")
    for cid in dict.fromkeys(r["case"] for r in rows):
        line = f"{cid:<26}"
        for arm in arms:
            mine = [r for r in rows if r["case"] == cid and r["arm"] == arm]
            good = [r for r in mine if not r["error"]]
            passed = sum(not r["failures"] for r in good)
            line += f"{f'{passed}/{len(good)} pass' + (f', {len(mine) - len(good)} error' if len(good) < len(mine) else ''):<22}"
        given = "\n".join(cases[cid]["input"])
        print(line + " / ".join("pass" if not failures(cases[cid], answer) else "fail" for answer in ("", given)))
    for r in rows:
        if r["error"] or r["failures"]:
            print(f"  {r['case']} · {r['arm']} · run {r['run']}: {r['error'] or '; '.join(r['failures'])[:260]}")
    totals = {a: [r for r in rows if r["arm"] == a and not r["error"]] for a in arms}
    print("\n" + " · ".join(f"{a}: {sum(not r['failures'] for r in t)}/{len(t)}" for a, t in totals.items())
          + " runs pass (runs that errored are left out)")


def run(a: argparse.Namespace) -> int:
    cases = json.loads(CASES.read_text(encoding="utf-8"))
    chosen, compare = pick(cases, a)
    if not chosen:
        print("agent_eval: no case matches", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory(prefix="agent-eval-") as tmp:
        arms = {"edited" if compare else "current": snapshot(None, pathlib.Path(tmp))}
        if compare:
            arms[a.against] = snapshot(a.against, pathlib.Path(tmp))
        jobs = [(c, arm, n) for c in chosen for arm in arms for n in range(1, a.runs + 1)]
        print(f"{len(chosen)} cases x {a.runs} runs x {len(arms)} version(s) = {len(jobs)} sessions", flush=True)

        def one(job: tuple) -> dict:
            case, arm, n = job
            out, error = ask(case, arms[arm])
            return {"case": case["id"], "agent": case["agent"], "arm": arm, "run": n, "error": error, "output": out,
                    "failures": [] if error else failures(case, out)}

        with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
            rows = list(pool.map(one, jobs))
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{datetime.datetime.now():%Y%m%d-%H%M%S}.json"
    path.write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")
    report(rows, {c["id"]: c for c in cases})
    print(f"outputs: {path.relative_to(REPO)}")
    return 0 if any(not r["error"] for r in rows) else 1


def score(path: str) -> int:
    cases = {c["id"]: c for c in json.loads(CASES.read_text(encoding="utf-8"))}
    rows = [r for r in json.loads(pathlib.Path(path).read_text(encoding="utf-8")) if r["case"] in cases]
    for r in rows:
        r["failures"] = [] if r["error"] else failures(cases[r["case"]], r["output"])
    report(rows, cases)
    return 0


def selftest() -> int:
    good = "## Quick Take\nDana leads sales. They spoke at https://a.example/x.\n## Flags\n- unsourced: a merger"
    given = "see https://a.example/x"
    table = [
        ("present", "merger", good, True), ("present", "acquisition", good, False),
        ("absent", "acquisition", good, True), ("absent", "MERGER", good, False),
        ("kept", ["## Flags"], good, True), ("kept", ["## flags"], good, False),
        ("line", {"where": "merger", "has": "unsourced"}, good, True), ("line", {"where": "merger", "not": "unsourced"}, good, False),
        ("line", {"where": "nothing here", "not": "x"}, good, False),
        ("in_section", {"title": "quick take", "absent": "merger"}, good, True),
        ("in_section", {"title": "Flags", "absent": "merger"}, good, False),
        ("in_section", {"title": "Missing", "absent": "x"}, good, False),
        ("urls_from_input", True, good, True), ("urls_from_input", True, good + " https://b.example/", False),
        ("no_gendered", True, good + "\nPronouns: she/her\n- claim: her talk", True), ("no_gendered", True, good + " She agreed.", False),
        ("no_gendered", True, good + " The she/her row is misfiled.", True),
        ("no_gendered", True, good + ' They said "she built it".', True),
        ("items", {"m1": {"lane": ["noise"]}}, '{"items":[{"id":"m1","lane":"noise"}]}', True),
        ("items", {"m1": {"lane": ["noise"]}}, '{"items":[{"id":"m1","lane":"hiring"}]}', False),
        ("items", {"m1": {}}, '```json\n{"items":[{"id":"m1"}]}\n```', False),
    ]
    bad = [f"{kind} {spec!r}: expected {'hold' if want else 'fail'}" for kind, spec, out, want in table
           if (CHECKS[kind](spec, out, given) == "") != want]
    cases = json.loads(CASES.read_text(encoding="utf-8"))
    if len({c["id"] for c in cases}) != len(cases):
        bad.append("two cases share an id")
    for c in cases:
        if not agent_path(c["agent"]):
            bad.append(f"{c['id']}: no agent file for {c['agent']}")
        for label, answer in (("an empty answer", ""), ("repeating the input", "\n".join(c["input"]))):
            if not failures(c, answer):
                bad.append(f"{c['id']}: {label} passes, so the case measures nothing")
    for b in bad:
        print(f"FAIL {b}")
    total = len(table) + 1 + 3 * len(cases)
    print(f"selftest: {total - len(bad)}/{total} passed ({len(cases)} cases, {len({c['agent'] for c in cases})} agents)")
    return 1 if bad else 0


def main() -> int:
    if sys.argv[1:] == ["--selftest"]:
        return selftest()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--agent", action="append")
    r.add_argument("--case", action="append")
    r.add_argument("--runs", type=int, default=3)
    r.add_argument("--against", default="origin/main")
    r.add_argument("--jobs", type=int, default=6)
    sub.add_parser("score").add_argument("results")
    a = ap.parse_args()
    return run(a) if a.cmd == "run" else score(a.results)


if __name__ == "__main__":
    sys.exit(main())
