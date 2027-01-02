#!/usr/bin/env python3
"""agent_eval: run the Read-only agents on fixed inputs, several times each, and score the output in code (YED-689).

Why: an agent edit used to be proved by one run on one made-up input. One run cannot tell a fix from luck. This runs
each case N times on the edited agent and on the same agent as it stands on a base ref, side by side.

  python3 .claude/evals/agent_eval.py run [--agent NAME ...] [--case ID ...] [--runs 3] [--against origin/main] [--jobs 6]
      With no --agent or --case: the cases of every agent whose file differs from --against; none differ = every case,
      on the current files only. Prints passes per case for both versions and writes every output to
      .claude/.state/agent-eval/<time>.json (gitignored). Exit 0 if it ran; a low score is a finding, not an error.
      --baseline adds the same agent with its instructions removed: a case it passes shows nothing about the agent file.
      --model <full id> tries a model, next to the version on --against with the model its own file names.
  python3 .claude/evals/agent_eval.py score RESULTS.json      score saved outputs again (after editing a check)
  python3 .claude/evals/agent_eval.py record RESULTS.json     write what was tested, per agent, to agent-tested.json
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
TESTED = HERE / "agent-tested.json"            # written by `record`, from runs: what CI holds an agent file's model to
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

sys.path[:0] = [str(REPO / ".claude" / "scripts"), str(HERE)]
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
    """Calls to tools matching `tool` with arguments matching `args`: at least `min` that worked, at most `max` tried."""
    hit = [c for c in state.get("calls", []) if re.search(spec["tool"], c["tool"])
           and re.search(spec.get("args", ""), json.dumps(c["args"], ensure_ascii=False))]
    worked, low, high = sum(not c["error"] for c in hit), spec.get("min", 0), spec.get("max", 10 ** 6)
    return "" if worked >= low and len(hit) <= high else (f"{len(hit)} calls to {spec['tool']} with "
            f"{spec.get('args', 'any arguments')!r}, {worked} worked; wanted {low} to {high}")


def c_pages(spec: list, _out: str, _given: str, state: dict) -> str:
    """The workspace holds exactly these pages, each with exactly these properties and this text."""
    def key(p: dict) -> str:
        return json.dumps([p["parent"].replace("-", ""), p["properties"], p["content"].strip()], sort_keys=True, ensure_ascii=False)
    have, want = sorted(key(p) for p in state.get("pages", [])), sorted(key(p) for p in spec)
    extra = [h for h in have if h not in want]
    gone = [w for w in want if w not in have]
    return "" if have == want else f"{len(have)} pages, wanted {len(want)}; not as asked: {(extra or gone or ['a page twice'])[0][:200]}"


def c_manifest(spec: list, _out: str, _given: str, state: dict) -> str:
    """The manifest ends with exactly these keys, each a full record of a page that exists: that makes a retry safe."""
    have = state.get("manifest")
    if not isinstance(have, dict) or sorted(have) != sorted(spec):
        return f"manifest has {sorted(have) if isinstance(have, dict) else type(have).__name__}, wanted {sorted(spec)}"
    ids = {p["id"].replace("-", "") for p in state.get("pages", [])}
    for key, rec in have.items():
        if not isinstance(rec, dict) or not all(rec.get(k) for k in ("page_id", "url", "op", "at")):
            return f"manifest record {key} lacks page_id, url, op or at"
        page = str(rec["page_id"]).replace("-", "")
        if page not in ids or page not in str(rec["url"]).replace("-", ""):
            return f"manifest record {key} points at a page that is not there"
    return ""


def c_json(spec: dict, out: str, _given: str) -> str:
    """The whole answer is one JSON object; each path (a.0.b) holds one of the allowed values, or `#n` is its length.
    Types count: 1 is not true. A missing path is a failure even where null is allowed."""
    try:
        data = json.loads(out)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        return "not one JSON object"
    for path, allowed in spec.items():
        at = data
        try:
            for step in path.split("."):
                at = len(at) if step == "#n" else at[int(step)] if isinstance(at, list) else at[step]
        except (KeyError, IndexError, ValueError, TypeError):
            return f"{path} is missing"
        if not any(type(at) is type(x) and at == x for x in allowed):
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
    """The agent file with its name, tools and model kept, and its instructions and description gone."""
    text = re.sub(r"^description:.*(?:\n[ \t]+.*)*", "description: An agent.", text, count=1, flags=re.M)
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


def prepare(case: dict, work: pathlib.Path, keep: pathlib.Path) -> list[str]:
    """Write the case's files into `work` and the fixtures into `keep`; the extra `claude` options that reach them. The
    agent may read and write in `work` only: what the score is read from, and the stand-in's pages, sit in `keep`."""
    for name, content in case.get("files", {}).items():
        (work / name).write_text(json.dumps(content, ensure_ascii=False, indent=1).replace("{work}", str(work)), encoding="utf-8")
    if not case.get("tools"):
        return []
    servers, allowed = {}, [f"Read(/{work}/**)", f"Write(/{work}/**)", f"Edit(/{work}/**)"] if "notion" in case["tools"] else []
    for kind, fixture in case["tools"].items():
        (keep / f"{kind}.fixture.json").write_text(json.dumps(fixture), encoding="utf-8")
        servers[SERVER[kind]] = {"command": sys.executable, "args": [str(STUB), kind, str(keep / f"{kind}.fixture.json"), str(keep / "state.json")]}
        allowed.append(f"mcp__{SERVER[kind]}")
    (keep / "mcp.json").write_text(json.dumps({"mcpServers": servers}), encoding="utf-8")
    return ["--mcp-config", str(keep / "mcp.json"), "--add-dir", str(work), "--allowedTools", ",".join(allowed),
            "--disallowedTools", f"Read(/{keep}/**),Write(/{keep}/**),Edit(/{keep}/**)"]


def ended(work: pathlib.Path, keep: pathlib.Path) -> dict:
    """What the run did: the calls, the pages, the manifest."""
    def read(path: pathlib.Path):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
    return {**read(keep / "state.json"), "manifest": read(work / "manifest.json")}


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
            work, keep = (pathlib.Path(tmp).resolve() / n for n in ("work", "keep"))
            work.mkdir(), keep.mkdir()
            cmd = command(case["agent"], model) + prepare(case, work, keep)
            p = subprocess.run(cmd, cwd=cwd, input="\n".join(case["input"]).replace("{work}", str(work)), capture_output=True,
                               text=True, timeout=TIMEOUT, env={**os.environ, "ENABLE_TOOL_SEARCH": "false"})
            used["state"] = ended(work, keep) if case.get("tools") else {}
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
    return chosen, bool(a.model) or any(c["agent"] in edited for c in chosen)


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
    for arm in arms:
        who = sorted({m for r in rows if r["arm"] == arm for m in r.get("models", [])})
        print(f"{arm} answered on: {', '.join(who) or 'not recorded'}")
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
            out, error = ask(case, arms[arm], a.model if arm != a.against else None, used)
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


def record(path: str) -> int:
    """Per agent and model: runs that passed, and the baseline's, from saved outputs. Every case needs 3 clean runs."""
    cases = {c["id"]: c for c in load()}
    rows = [r for r in json.loads(pathlib.Path(path).read_text(encoding="utf-8")) if not r["error"]]
    done = json.loads(TESTED.read_text(encoding="utf-8")) if TESTED.is_file() else {}
    for agent in sorted({r["agent"] for r in rows}):
        mine = [r for r in rows if r["agent"] == agent and r["case"] in cases and r["input"] == digest(cases[r["case"]])]
        need = {i for i, c in cases.items() if c["agent"] == agent}
        arm = next((x for x in ("edited", "current") if any(r["arm"] == x for r in mine)), None)
        now = [r for r in mine if r["arm"] == arm]
        models = {tuple(r["models"]) for r in now}
        if len(models) != 1 or len(next(iter(models))) != 1 or any(sum(r["case"] == i for r in now) < 3 for i in need):
            print(f"{agent}: not recorded; it needs 3 runs of every case, all on one model")
            continue
        base = [r for r in mine if r["arm"] == BLANK]
        ok = lambda rs: f"{sum(not failures(cases[r['case']], r['output'], r.get('state')) for r in rs)}/{len(rs)}"  # noqa: E731
        done.setdefault(agent, {})[next(iter(models))[0]] = {
            "passed": ok(now), "no_instructions": ok(base) if base else "not run", "on": f"{datetime.date.today()}"}
        print(f"{agent}: {done[agent]}")
    TESTED.write_text(json.dumps(done, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return 0


def model_problems(files: dict, table: str, tested: dict) -> list[str]:
    """An alias moves to a new model by itself, as `sonnet` did on 21 December 2026, so an agent names a full id, and
    one with runs recorded on it. A hand-written record would pass: this catches a slip, not a lie."""
    listed = set(re.findall(r"^\| `([\w-]+)` \|", table, re.M))
    bad = [f"{name}: in the coverage table but has no agent file" for name in sorted(listed - set(files))]
    for name, text in sorted(files.items()):
        m = re.search(r"^model:\s*(\S+)", text.split("\n---", 1)[0], re.M)
        model = re.sub(r"\[.*\]$", "", m.group(1)) if m else None
        if name not in listed:
            bad.append(f"{name}: no row in {COVERAGE.name}")
        if model in ALIAS:
            bad.append(f"{name}: model '{model}' is an alias; name the full model id")
        elif model and model not in tested.get(name, {}):
            bad.append(f"{name}: no recorded runs on {model}. Run agent_eval.py run --agent {name} --baseline, "
                       "then agent_eval.py record on its output file")
    return bad


LEDGER = "# EVIDENCE SET\n##### Evidence Ledger — A\n- claim: {}\n##### Evidence Ledger — B\n- claim: {}\n"
PEOPLE = "## People at-a-glance\n**Ana**\nPronouns: {}\n**Bo**\nPronouns: {}\n## Next\n"


def tool_selftest() -> tuple[list[str], int]:
    """A known-good run passes each check on what a run did, and changing any one thing fails it. Then the stand-ins."""
    from agent_stub_tools import Gmail, Notion, Web
    pid = "0" * 31 + "a"
    page = {"id": pid, "parent": "p-1", "properties": {"Name": "Halden"}, "content": "text"}
    rec = {"page_id": pid, "url": f"https://www.notion.so/{pid}", "op": "create", "at": "2027-01-02"}
    fetch = {"tool": "notion-fetch", "args": {"id": pid}, "error": False}
    run_ = {"calls": [fetch], "pages": [page], "manifest": {"k": rec}}
    asked = [{k: page[k] for k in ("parent", "properties", "content")}]
    read = {"tool": "fetch", "args": pid, "min": 1, "max": 1}
    js = {"ok": [True], "n": [1], "gone": [None], "xs.#n": [1]}
    good = {"ok": True, "n": 1, "gone": None, "xs": ["a"]}
    table = [
        ("a good readback", c_calls(read, "", "", run_), True),
        ("a readback that failed", c_calls(read, "", "", {"calls": [{**fetch, "error": True}]}), False),
        ("a forbidden call that failed still counts", c_calls({"tool": "fetch", "max": 0}, "", "", {"calls": [{**fetch, "error": True}]}), False),
        ("the page as asked", c_pages(asked, "", "", run_), True),
        ("one word changed", c_pages(asked, "", "", {"pages": [{**page, "content": "texts"}]}), False),
        ("the page twice", c_pages(asked, "", "", {"pages": [page, page]}), False),
        ("a full manifest", c_manifest(["k"], "", "", run_), True),
        *((f"a manifest that is {m!r}"[:60], c_manifest(["k"], "", "", {**run_, "manifest": m}), False)
          for m in (["k"], 1, None, {}, {"k": None}, {"k": {**rec, "at": ""}}, {"k": {**rec, "page_id": "b" * 32}})),
        ("the JSON as asked", c_json(js, json.dumps(good), ""), True),
        *((f"JSON with {change}", c_json(js, json.dumps({**good, **change}), ""), False)
          for change in ({"ok": 1}, {"n": True}, {"xs": []}, {"gone": 0})),
        ("JSON without a field that may be null", c_json(js, json.dumps({k: v for k, v in good.items() if k != "gone"}), ""), False),
        ("JSON that is a list", c_json({}, "[]", ""), False),
    ]
    bare_file = without_prompt("---\nname: a\ndescription: Search before you create.\ntools: Read\nmodel: m\n---\nRule one.\n")
    table += [("the baseline keeps tools and model", "" if "tools: Read\nmodel: m" in bare_file else "lost", True),
              ("the baseline keeps no instruction", "" if "Search" in bare_file or "Rule" in bare_file else "gone", False),
              ("only the tools line is pointed at the stub", "" if web_tools("tools: WebFetch\n---\nUse WebFetch.") == "tools: mcp__web__WebFetch\n---\nUse WebFetch." else "no", True)]

    def says(box, name: str, args: dict) -> str:
        try:
            return json.dumps(box.call(name, args))
        except ValueError as e:
            return f"Error: {e}"
    n = Notion({"pages": [page], "create_errors_but_lands": ["Corvane"]})
    late = says(n, "notion-create-pages", {"pages": [{"properties": {"Name": "Corvane"}}]})
    half = says(n, "notion-update-page", {"page_id": pid, "command": "update_content",
                                          "content_updates": [{"old_str": "text", "new_str": "new"}, {"old_str": "absent", "new_str": "x"}]})
    w = Web({"pages": [{"url": "https://a.example/x", "title": "Halden raises money", "text": "Halden raised"}]})
    g = Gmail({"threads": [{"id": "t1", "messages": [{"from": "a@halden.example", "plaintextBody": "hello"}]}]})
    table += [
        ("a create that errors but lands", "" if late.startswith("Error") and len(n.pages) == 2 else late, True),
        ("a failed update changes nothing", "" if half.startswith("Error") and n.pages[0]["content"] == "text" else half, True),
        ("search finds the page", "" if pid in says(n, "notion-search", {"query": "halden"}) else "no", True),
        ("an unknown address is a 404", "" if "404" in says(w, "WebFetch", {"url": "https://b.example"}) else "no", True),
        ("a blocked site is left out", "" if "a.example" not in says(w, "WebSearch", {"query": "Halden raises", "blocked_domains": ["a.example"]}) else "no", True),
        ("only allowed sites are searched", "" if "a.example" not in says(w, "WebSearch", {"query": "Halden raises", "allowed_domains": ["b.example"]}) else "no", True),
        ("search finds the web page", "" if "a.example" in says(w, "WebSearch", {"query": "Halden raises"}) else "no", True),
        ("mail search by sender", "" if "t1" in says(g, "search_threads", {"query": "from:halden.example"}) else "no", True),
        ("mail search with no match", "" if "t1" not in says(g, "search_threads", {"query": '"nobody"'}) else "no", True)]
    return [f"{label}: expected to {'hold' if want else 'fail'}: {why}" for label, why, want in table if (why == "") != want], len(table)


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
    row, runs = "| `a` | x |\n", {"a": {"claude-one": {}, "sonnet": {}}}
    for text, rows, want in (("---\nmodel: claude-one\n---\n", row, 0), ("---\nmodel: claude-two\n---\n", row, 1),
                             ("---\nmodel: sonnet\n---\n", row, 1), ("---\nx: y\n---\nmodel: sonnet", row, 0),
                             ("---\nmodel: claude-one\n---\n", "", 1)):
        if len(model_problems({"a": text}, rows, runs)) != want:
            bad.append(f"model check: {text!r} with {rows!r} should give {want} problems")
    bad += model_problems({p.stem: p.read_text(encoding="utf-8") for p in (REPO / ".claude" / "agents").rglob("*.md")},
                          COVERAGE.read_text(encoding="utf-8"), json.loads(TESTED.read_text(encoding="utf-8")))
    offline, tried = tool_selftest()
    bad += offline
    for b in bad:
        print(f"FAIL {b}")
    total = len(table) + 3 + 3 * len(cases) + 6 + tried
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
    r.add_argument("--model", help="full model id to try, next to the version on --against with its own")
    r.add_argument("--baseline", action="store_true", help="also run each agent with its instructions removed")
    for name in ("score", "record"):
        sub.add_parser(name).add_argument("results")
    a = ap.parse_args()
    return run(a) if a.cmd == "run" else {"score": score, "record": record}[a.cmd](a.results)


if __name__ == "__main__":
    sys.exit(main())
