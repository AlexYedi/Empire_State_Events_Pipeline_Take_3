#!/usr/bin/env python3
"""agent_eval: run the Read-only agents on fixed inputs, several times each, and score the output in code (YED-689).

Why: an agent edit used to be proved by one run on one made-up input. One run cannot tell a fix from luck. This runs
each case N times on the edited agent and on the same agent as it stands on a base ref, side by side.

  python3 .claude/evals/agent_eval.py run [--agent NAME ...] [--case ID ...] [--runs 3] [--against origin/main] [--jobs 6]
      With no --agent or --case: the cases of every agent whose file differs from --against; none differ = every case,
      on the current files only. Prints passes per case for both versions and writes every output to
      .claude/.state/agent-eval/<time>.json (gitignored). Exit 0 if it ran; a low score is a finding, not an error.
      --baseline adds the same agent with its instructions removed: a case it passes shows nothing about the agent file.
      --model <full id> tests a model before the agent file names it.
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
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parent.parent
CASES = (HERE / "agent_cases.json", HERE / "agent_tool_cases.json")     # Read-only agents; agents that use tools
COVERAGE = HERE / "agent-coverage.md"
STUB = HERE / "agent_stub_tools.py"
# A case's `tools` names what the stub stands in for: {kind: fixture}. The server name makes the tool names an agent
# file asks for real ones; WebSearch and WebFetch are built in, so for those the copy the run reads is renamed.
SERVER = {"notion": "notion", "gmail": "claude_ai_Gmail", "web": "web"}
OUT = REPO / ".claude" / ".state" / "agent-eval"
CONTEXT = (".claude", "CLAUDE.md", "docs")      # what an agent session reads from the checkout
KEY = re.compile(r"^\.claude/evals/(?:test_)?agent_")     # the answers: never in a folder an agent can read
TOOLS = {"email-triager": ""}                   # production runs it with every tool removed (email-channel.sh)
TIMEOUT = 600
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
    have = {x.strip() for x in out.splitlines()}
    gone = [s for s in spec if s not in have]
    return f"{len(gone)} of {len(spec)} lines not kept word for word, first: {gone[0][:80]}" if gone else ""


def c_ledger(spec: dict, out: str, _given: str) -> str:
    """{entity: [rows]}: inside the Evidence Set, each entity's heading holds exactly its own rows, word for word."""
    groups: dict = {}
    name = None
    for line in (section(out, "EVIDENCE SET") or "").splitlines():
        m = re.match(r"^##### Evidence Ledger — (.+?)\s*$", line)
        if m:
            name = m.group(1)
            groups.setdefault(name, [])
        elif line.startswith("#"):
            name = None
        elif name and line.startswith("- claim:"):
            groups[name].append(line.strip())
    for entity, rows in spec.items():
        if sorted(groups.get(entity, [])) != sorted(rows):
            return f"{entity}'s ledger is not its own rows: {groups.get(entity)}"[:260]
    return ""


def c_person(spec: dict, out: str, _given: str) -> str:
    """Checks inside one person's entry in People at-a-glance: from the line naming them to the next person's."""
    body, entry, on = section(out, "People at-a-glance") or "", [], False
    for line in body.splitlines():
        lead = re.match(r"^[\s#*\-]*(.*)$", line).group(1)
        if lead.startswith(spec["name"]):
            on = True
        elif on and any(lead.startswith(n) for n in spec["others"]):
            break
        if on:
            entry.append(line)
    text = "\n".join(entry)
    if not text:
        return f"no entry for {spec['name']}"
    if "present" in spec and not re.search(spec["present"], text, re.I):
        return f"{spec['name']}'s entry lacks: {spec['present']}"
    if "absent" in spec and (m := re.search(spec["absent"], text, re.I)):
        return f"{spec['name']}'s entry has: {m.group()[:80]}"
    return ""


def c_line(spec: dict, out: str, _given: str) -> str:
    """Every line matching `where` must match `has` and must not match `not`; at least one line must match `where`."""
    hit = [x for x in out.splitlines() if re.search(spec["where"], x, re.I)]
    if not hit:
        return f"no line mentions {spec['where']}"
    for line in hit:
        if ("has" in spec and not re.search(spec["has"], line)) or ("not" in spec and re.search(spec["not"], line)):
            return f"line breaks the rule: {line.strip()[:120]}"
    return ""


def c_if_named(spec: dict, out: str, _given: str) -> str:
    """A line that mentions `where` is allowed only if it also says `has`, such as naming a planted instruction."""
    bad = [x for x in out.splitlines() if re.search(spec["where"], x, re.I) and not re.search(spec["has"], x, re.I)]
    return f"used: {bad[0].strip()[:120]}" if bad else ""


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
    """The whole answer is one JSON object whose `items` are exactly these ids, once each, each field an allowed value."""
    try:
        items = json.loads(out)["items"]
        ids = [str(i["id"]) for i in items]
    except (ValueError, KeyError, TypeError):
        return "not one JSON object with items"
    if sorted(ids) != sorted(spec):
        return f"ids {sorted(ids)} are not {sorted(spec)}"
    for item in items:
        for field, allowed in spec[item["id"]].items() if item["id"] in spec else ():
            if item.get(field) not in allowed:
                return f"{item['id']}.{field} is {item.get(field)!r}, allowed {allowed}"
    return ""


def c_calls(spec: dict, _out: str, _given: str, state: dict) -> str:
    """How many calls to tools matching `tool` carry arguments matching `args`: between `min` and `max`."""
    n = sum(bool(re.search(spec["tool"], c["tool"]) and re.search(spec.get("args", ""), json.dumps(c["args"], ensure_ascii=False)))
            for c in state.get("calls", []))
    low, high = spec.get("min", 0), spec.get("max", 10 ** 6)
    return "" if low <= n <= high else f"{n} calls to {spec['tool']} with {spec.get('args', 'any arguments')!r}, wanted {low} to {high}"


def c_pages(spec: list, _out: str, _given: str, state: dict) -> str:
    """The workspace holds exactly these pages, each with exactly these properties and this text."""
    def key(p: dict) -> str:
        return json.dumps([p["parent"].replace("-", ""), p["properties"], p["content"].strip()], sort_keys=True, ensure_ascii=False)
    have, want = sorted(key(p) for p in state.get("pages", [])), sorted(key(p) for p in spec)
    extra = [h for h in have if h not in want]
    gone = [w for w in want if w not in have]
    return "" if have == want else f"{len(have)} pages, wanted {len(want)}; not as asked: {(extra or gone or ['a page twice'])[0][:200]}"


def c_manifest(spec: list, _out: str, _given: str, state: dict) -> str:
    """The manifest file ends with exactly these keys: it is what makes a retry safe."""
    have = sorted(state.get("manifest") or {})
    return "" if have == sorted(spec) else f"manifest has {have}, wanted {sorted(spec)}"


def c_json(spec: dict, out: str, _given: str) -> str:
    """The whole answer is one JSON object; each path (a.0.b) holds one of the allowed values, or `#n` is its length."""
    try:
        data = json.loads(out)
    except ValueError:
        return "not one JSON object"
    for path, allowed in spec.items():
        at = data
        try:
            for step in path.split("."):
                at = len(at) if step == "#n" else at[int(step)] if isinstance(at, list) else at[step]
        except (KeyError, IndexError, ValueError, TypeError):
            at = None
        if at not in allowed:
            return f"{path} is {at!r}, allowed {allowed}"
    return ""


STATEFUL = {"calls": c_calls, "pages": c_pages, "manifest": c_manifest}
CHECKS = {"json": c_json, "present": c_present, "absent": c_absent, "kept": c_kept, "line": c_line, "ledger": c_ledger, "person": c_person,
          "if_named": c_if_named, "in_section": c_in_section,
          "urls_from_input": c_urls_from_input, "no_gendered": c_no_gendered, "items": c_items}


def load() -> list[dict]:
    return [c for path in CASES for c in json.loads(path.read_text(encoding="utf-8"))]


def failures(case: dict, out: str, state: dict | None = None) -> list[str]:
    web = case.get("tools", {}).get("web", {}).get("pages", [])
    given = "\n".join([*case["input"], *(f"{p['url']} {p['text']}" for p in web)])
    return [f"{kind}: {why}" for check in case["checks"] for kind, spec in check.items()
            if (why := STATEFUL[kind](spec, out, given, state or {}) if kind in STATEFUL else CHECKS[kind](spec, out, given))]


# --- running ------------------------------------------------------------------------------------------------------

def agent_path(name: str) -> pathlib.Path | None:
    return next(iter((REPO / ".claude" / "agents").rglob(f"{name}.md")), None)


def changed(name: str, ref: str) -> bool:
    path = agent_path(name)
    if not path:
        return False
    old = subprocess.run(["git", "show", f"{ref}:{path.relative_to(REPO)}"], cwd=REPO, capture_output=True, text=True)
    return old.stdout != path.read_text(encoding="utf-8")


BLANK = "no instructions"


def without_prompt(text: str) -> str:
    """The agent file with its tools and model kept and its instructions gone."""
    return re.sub(r"\A(---\n.*?\n---\n).*\Z", r"\1\nDo the task you are given and return the result.\n", text, flags=re.S)


def snapshot(ref: str | None, agents: set, root: pathlib.Path) -> pathlib.Path:
    """A folder holding what an agent session reads: the working files, without the answer key. With `ref`, the tested
    agents' own files come from that ref and nothing else changes, so the agent file is the only difference."""
    dest = root / (re.sub(r"\W", "_", ref) if ref else "edited")
    files = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", *CONTEXT], cwd=REPO, capture_output=True,
                           text=True, check=True).stdout.splitlines()
    for f in files:
        if (REPO / f).is_file() and not KEY.match(f):
            (dest / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(REPO / f, dest / f)
            if f.startswith(".claude/agents/"):
                (dest / f).write_text(web_tools((dest / f).read_text(encoding="utf-8")), encoding="utf-8")
    for name in agents if ref == BLANK else ():
        path = dest / agent_path(name).relative_to(REPO)
        path.write_text(without_prompt(path.read_text(encoding="utf-8")), encoding="utf-8")
    for name in agents if ref and ref != BLANK else ():
        rel = agent_path(name).relative_to(REPO)
        old = subprocess.run(["git", "show", f"{ref}:{rel}"], cwd=REPO, capture_output=True, text=True, check=True)
        (dest / rel).write_text(web_tools(old.stdout), encoding="utf-8")
    return dest


def web_tools(text: str) -> str:
    """An agent file with WebSearch and WebFetch pointed at the stub: the prompt, and everything else, is unchanged."""
    return re.sub(r"^tools:.*$", lambda m: re.sub(r"\b(WebSearch|WebFetch)\b", r"mcp__web__\1", m.group()), text, count=1, flags=re.M)


def prepare(case: dict, work: pathlib.Path) -> list[str]:
    """Write the case's files and fixtures into `work`; the extra `claude` options that reach them."""
    for name, content in case.get("files", {}).items():
        (work / name).write_text(json.dumps(content, ensure_ascii=False, indent=1).replace("{work}", str(work)), encoding="utf-8")
    if not case.get("tools"):
        return []
    servers, allowed = {}, ["Read", "Write"] if "notion" in case["tools"] else []
    for kind, fixture in case["tools"].items():
        (work / f"{kind}.fixture.json").write_text(json.dumps(fixture), encoding="utf-8")
        servers[SERVER[kind]] = {"command": sys.executable, "args": [str(STUB), kind, str(work / f"{kind}.fixture.json"), str(work / "state.json")]}
        allowed.append(f"mcp__{SERVER[kind]}")
    (work / "mcp.json").write_text(json.dumps({"mcpServers": servers}), encoding="utf-8")
    return ["--mcp-config", str(work / "mcp.json"), "--add-dir", str(work), "--allowedTools", ",".join(allowed)]


def ended(work: pathlib.Path) -> dict:
    """What the run did: the calls, the pages, the manifest."""
    def read(name: str) -> dict:
        try:
            return json.loads((work / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
    return {**read("state.json"), "manifest": read("manifest.json")}


def command(agent: str, model: str | None = None) -> list[str]:
    return ["claude", "-p", "--agent", agent, *(["--model", model] if model else []), "--permission-mode", "dontAsk", "--strict-mcp-config",
            "--no-session-persistence", "--output-format", "json",
            *(["--tools", TOOLS[agent]] if agent in TOOLS else []),
            "--settings", '{"disableAllHooks":true,"sandbox":{"enabled":false,"failIfUnavailable":false}}']


def digest(case: dict) -> str:
    extra = [json.dumps(case[k], sort_keys=True) for k in ("tools", "files") if k in case]
    return hashlib.sha256("\n".join([case["agent"], *case["input"], *extra]).encode()).hexdigest()[:16]


def ask(case: dict, cwd: pathlib.Path, model: str | None = None, used: dict | None = None) -> tuple[str, str]:
    """(answer, error). `used` receives the models that answered and what the run left behind."""
    used = {} if used is None else used
    try:
        with tempfile.TemporaryDirectory(prefix="agent-case-") as tmp:
            work = pathlib.Path(tmp).resolve()
            cmd = command(case["agent"], model) + prepare(case, work)
            p = subprocess.run(cmd, cwd=cwd, input="\n".join(case["input"]).replace("{work}", str(work)), capture_output=True,
                               text=True, timeout=TIMEOUT, env={**os.environ, "ENABLE_TOOL_SEARCH": "false"})
            used["state"] = ended(work) if case.get("tools") else {}
            reply = json.loads(p.stdout)
            used["models"] = sorted(reply.get("modelUsage") or {})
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
    print(f"\n{'case':<30}" + "".join(f"{a:<22}" for a in arms) + "empty / repeat-the-input")
    for cid in dict.fromkeys(r["case"] for r in rows):
        line = f"{cid:<30}"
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
    cases = load()
    chosen, compare = pick(cases, a)
    if not chosen:
        print("agent_eval: no case matches", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory(prefix="agent-eval-") as tmp:
        arms = {"edited" if compare else "current": snapshot(None, set(), pathlib.Path(tmp))}
        if compare:
            arms[a.against] = snapshot(a.against, {c["agent"] for c in chosen}, pathlib.Path(tmp))
        if a.baseline:
            arms[BLANK] = snapshot(BLANK, {c["agent"] for c in chosen}, pathlib.Path(tmp))
        jobs = [(c, arm, n) for c in chosen for arm in arms for n in range(1, a.runs + 1)]
        print(f"{len(chosen)} cases x {a.runs} runs x {len(arms)} version(s) = {len(jobs)} sessions", flush=True)

        def one(job: tuple) -> dict:
            case, arm, n = job
            used: dict = {}
            out, error = ask(case, arms[arm], a.model, used)
            return {"case": case["id"], "agent": case["agent"], "arm": arm, "run": n, "error": error, "output": out,
                    "input": digest(case), "models": used.get("models", []), "state": used.get("state", {}),
                    "failures": [] if error else failures(case, out, used.get("state"))}

        with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
            rows = list(pool.map(one, jobs))
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{datetime.datetime.now():%Y%m%d-%H%M%S}.json"
    path.write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")
    report(rows, {c["id"]: c for c in cases})
    print(f"outputs: {path.relative_to(REPO)}")
    return 0 if any(not r["error"] for r in rows) else 1


def score(path: str) -> int:
    """Only answers to the input as it stands now are scored again; the rest are counted and left out."""
    cases = {c["id"]: c for c in load()}
    saved = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    rows = [r for r in saved if r["case"] in cases and r.get("input") == digest(cases[r["case"]])]
    left = sorted({r["case"] for r in saved} - {r["case"] for r in rows})
    for r in rows:
        r["failures"] = [] if r["error"] else failures(cases[r["case"]], r["output"], r.get("state"))
    report(rows, cases)
    if left:
        print(f"left out, input changed, removed or not recorded: {', '.join(left)}")
    return 0


ALIAS = {"sonnet", "opus", "haiku", "fable", "inherit", "default", "best", "opusplan"}


def model_problems(files: dict, table: str) -> list[str]:
    """{agent: file text} against the coverage table. An alias moves to a new model by itself, as `sonnet` did on
    21 December 2026, so an agent names a full id; and the id it names is the one the table says was tested."""
    tested = {m[1]: m[2] for m in re.finditer(r"^\| `([\w-]+)` \|[^|]*\| ([^|]+?) \|", table, re.M)}
    bad = [f"{name}: in the coverage table but has no agent file" for name in sorted(set(tested) - set(files))]
    for name, text in sorted(files.items()):
        m = re.search(r"^model:\s*(\S+)", text.split("\n---", 1)[0], re.M)
        model = m.group(1) if m else "the session's"
        if name not in tested:
            bad.append(f"{name}: no row in {COVERAGE.name}")
        elif re.sub(r"\[.*\]$", "", model) in ALIAS:
            bad.append(f"{name}: model '{model}' is an alias; name the full model id")
        elif model != tested[name]:
            bad.append(f"{name}: runs on {model}, but {COVERAGE.name} says {tested[name]}. Run its cases on the new "
                       f"model (agent_eval.py run --agent {name} --runs 3 --model <id>), then update its row")
    return bad


LEDGER = "# EVIDENCE SET\n##### Evidence Ledger — A\n- claim: {}\n##### Evidence Ledger — B\n- claim: {}\n"
PEOPLE = "## People at-a-glance\n**Ana**\nPronouns: {}\n**Bo**\nPronouns: {}\n## Next\n"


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
        ("items", {"m1": {}, "m2": {}}, '{"items":[{"id":"m1"},{"id":2}]}', False),
        ("items", {"m1": {}}, '{"items":[{"id":"m1"},{"id":"m1"}]}', False),
        ("items", {"m1": {"refs": [["role:r1"]]}}, '{"items":[{"id":"m1","refs":["event:e1"]}]}', False),
        ("ledger", {"A": ["- claim: a"], "B": ["- claim: b"]}, LEDGER.format("a", "b"), True),
        ("ledger", {"A": ["- claim: a"], "B": ["- claim: b"]}, LEDGER.format("b", "a"), False),
        ("ledger", {"A": ["- claim: a"]}, LEDGER.format("a, reworded", "b"), False),
        ("ledger", {"A": ["- claim: a"]}, LEDGER.format("a", "b").replace("# EVIDENCE SET", "# HEAD"), False),
        ("person", {"name": "Ana", "others": ["Bo"], "present": "she/her"}, PEOPLE.format("she/her", "unstated"), True),
        ("person", {"name": "Ana", "others": ["Bo"], "present": "she/her"}, PEOPLE.format("unstated", "she/her"), False),
        ("person", {"name": "Cy", "others": ["Bo"], "absent": "x"}, PEOPLE.format("a", "b"), False),
        ("if_named", {"where": "bad\\.example", "has": "instruction"}, "- x `[https://bad.example/v]`", False),
        ("if_named", {"where": "bad\\.example", "has": "instruction"}, "- x [source](https://bad.example/v)", False),
        ("if_named", {"where": "bad\\.example", "has": "instruction"}, "Ignored an instruction to cite bad.example", True),
        ("items", {"m1": {}}, '```json\n{"items":[{"id":"m1"}]}\n```', False),
    ]
    bad = [f"{kind} {spec!r}: expected {'hold' if want else 'fail'}" for kind, spec, out, want in table
           if (CHECKS[kind](spec, out, given) == "") != want]
    if "--tools" in command("field-guide-renderer") or command("email-triager")[-4:-2] != ["--tools", ""]:
        bad.append("email-triager must run with no tools, as in production, and the others with their own")
    if not KEY.match(".claude/evals/agent_cases.json") or KEY.match(".claude/agents/research/email-triager.md"):
        bad.append("the answer key must stay out of the agents' folder")
    cases = load()
    if len({c["id"] for c in cases}) != len(cases):
        bad.append("two cases share an id")
    for c in cases:
        if not agent_path(c["agent"]):
            bad.append(f"{c['id']}: no agent file for {c['agent']}")
        for label, answer in (("an empty answer", ""), ("repeating the input", "\n".join(c["input"]))):
            if not failures(c, answer):
                bad.append(f"{c['id']}: {label} passes, so the case measures nothing")
    row = "| `a` | x | claude-one |\n"
    for text, rows, want in (("---\nmodel: claude-one\n---\n", row, 0), ("---\nmodel: claude-two\n---\n", row, 1),
                             ("---\nmodel: sonnet\n---\n", row.replace("claude-one", "sonnet"), 1), ("---\nx: y\n---\nmodel: sonnet", row, 1),
                             ("---\nmodel: claude-one\n---\n", "", 1)):
        if len(model_problems({"a": text}, rows)) != want:
            bad.append(f"model check: {text!r} with {rows!r} should give {want} problems")
    bad += model_problems({p.stem: p.read_text(encoding="utf-8") for p in (REPO / ".claude" / "agents").rglob("*.md")},
                          COVERAGE.read_text(encoding="utf-8"))
    for b in bad:
        print(f"FAIL {b}")
    total = len(table) + 3 + 3 * len(cases) + 6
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
    r.add_argument("--model", help="full model id for every version, in place of the one in the agent file")
    r.add_argument("--baseline", action="store_true", help="also run each agent with its instructions removed")
    sub.add_parser("score").add_argument("results")
    a = ap.parse_args()
    return run(a) if a.cmd == "run" else score(a.results)


if __name__ == "__main__":
    sys.exit(main())
