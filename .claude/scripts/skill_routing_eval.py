#!/usr/bin/env python3
"""Skill routing eval (YED-357): does a fresh session load the right skill, unprompted?

Runs each case in skill_routing_cases.json as a headless `claude -p` session from this
checkout, reads the stream-json events, and records which Skill and Agent calls were made
in the first turns. It scores routing only (was the expertise loaded), not answer quality.

  skill_routing_eval.py run --arm baseline [--only ID ...] [--jobs 4] [--extra-arg ARG ...] [--cwd DIR]
  skill_routing_eval.py report RESULTS.json [RESULTS.json ...]
  skill_routing_eval.py --selftest

The project's skill-index hook stays silent in headless runs, so the plain command measures
the setup WITHOUT the index. Prefix with SKILL_INDEX=on to measure it with the index.
Sessions are read-only by default (no Bash, Edit, Agent or connectors), because some prompts
ask for edits and commands. `--tools all` lifts that; agent dispatches only show up then.
To ask the prompts late in a real long session, run from that session's checkout:
  --cwd DIR --extra-arg=--resume --extra-arg=<session-id> --extra-arg=--fork-session

A case passes when:
  expect "skill":  an expected skill loaded (its tool result came back without an error).
                   Other `alex:` skills loaded with it are counted as `extra`; a dispatch to
                   one of `agents` is recorded as `agent_hit` and is not a pass
  expect "none":   no `alex:` skill loaded
Results go to .claude/.state/skill-routing/<arm>-<timestamp>.json (gitignored).
Sessions are not saved to disk, so they do not show up in transcript mining.
"""
import argparse
import concurrent.futures
import datetime
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parent.parent
CASES = HERE / "skill_routing_cases.json"
OUT = REPO / ".claude" / ".state" / "skill-routing"
INDEX = REPO / ".claude" / "references" / "skill-index.md"
HOOK = REPO / ".claude" / "hooks" / "skill-index.sh"
SAFE_TOOLS = "Skill,Read,Grep,Glob"
MAX_TURNS = "2"
TIMEOUT = 300


def calls(stream):
    """(skills, agents, meta) from stream-json text. Unreadable lines are skipped.

    A skill counts only if its tool result came back without an error, so a denied or unknown
    skill is not a load. Calls with no result (the run ended first) are kept in meta["unconfirmed"].
    """
    asked, failed, done, agents, meta = [], set(), set(), [], {}
    for line in stream.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        kind = event.get("type")
        if kind == "system" and event.get("subtype") == "init":
            meta["model"] = event.get("model")
            meta["version"] = event.get("claude_code_version")
        elif kind in ("assistant", "user"):
            for block in blocks(event):
                read_block(block, asked, agents, failed, done)
        elif kind == "result":
            meta.update(result_meta(event))
    skills = [name for ref, name in asked if ref in done and ref not in failed]
    unconfirmed = [name for ref, name in asked if ref not in done]
    if unconfirmed:
        meta["unconfirmed"] = unconfirmed
    return skills, agents, meta


def blocks(event):
    content = (event.get("message") or {}).get("content")
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def read_block(block, asked, agents, failed, done):
    args = block.get("input") or {}
    if block.get("type") == "tool_result":
        done.add(block.get("tool_use_id"))
        if block.get("is_error"):
            failed.add(block.get("tool_use_id"))
    elif block.get("type") == "tool_use" and block.get("name") == "Skill":
        asked.append((block.get("id"), args.get("skill", "?")))
    elif block.get("type") == "tool_use" and block.get("name") in ("Agent", "Task"):
        agents.append(args.get("subagent_type") or "default")


def result_meta(event):
    usage = event.get("usage") or {}
    keys = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    return {"turns": event.get("num_turns"),
            # Summed over the turns of the run, so it is an upper bound on context size.
            "input_tokens_total": sum(usage.get(k) or 0 for k in keys),
            # Reaching --max-turns is how most runs end; it sets is_error but is not a failure.
            "failed": bool(event.get("is_error")) and event.get("subtype") != "error_max_turns"}


def run_error(meta, returncode):
    """A run that never reached the model, or died part way, is an error, not a miss."""
    if "turns" not in meta:
        return f"no result event (exit {returncode})"
    if meta.get("failed") or not meta.get("input_tokens_total"):
        return "session failed (API error or usage limit)"
    return None


def score(case, skills, agents):
    """pass: an expected skill loaded. extra: `alex:` skills loaded that the case does not expect."""
    wanted = case.get("skills", [])
    extra = [s for s in skills if s.startswith("alex:") and s not in wanted]
    if case["expect"] == "none":
        return {"pass": not extra, "agent_hit": False, "extra": extra}
    return {
        "pass": any(s in wanted for s in skills),
        "agent_hit": any(a in case.get("agents", []) for a in agents),
        "extra": extra,
    }


def command(case, extra, suffix="", tools=SAFE_TOOLS):
    """Locked down by default: the prompts ask for edits and commands, and must not get them."""
    cmd = ["claude", "-p", case["prompt"] + suffix, "--output-format", "stream-json", "--verbose",
           "--no-session-persistence", "--max-turns", MAX_TURNS]
    if tools != "all":
        cmd += ["--permission-mode", "dontAsk", "--tools", tools,
                "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}']
    return cmd + extra


def run_case(case, extra, cwd=REPO, suffix="", tools=SAFE_TOOLS):
    try:
        done = subprocess.run(command(case, extra, suffix, tools), cwd=cwd, capture_output=True,
                              text=True, timeout=TIMEOUT, stdin=subprocess.DEVNULL)
        skills, agents, meta = calls(done.stdout)
        error = run_error(meta, done.returncode)
    except subprocess.TimeoutExpired:
        skills, agents, meta, error = [], [], {}, "timeout"
    row = {"id": case["id"], "family": case["family"], "expect": case["expect"],
           "skills_called": skills, "agents_called": agents, "error": error, **meta}
    row.update({"pass": None, "agent_hit": None, "extra": []} if error else score(case, skills, agents))
    return row


def sha(path):
    path = pathlib.Path(path)
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12] if path.is_file() else None


def run(args):
    cases = json.loads(pathlib.Path(args.cases).read_text())
    if args.only:
        cases = [c for c in cases if c["id"] in args.only]
    suffix = "\n\n" + pathlib.Path(args.prompt_suffix).read_text() if args.prompt_suffix else ""
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        rows = list(pool.map(
            lambda c: run_case(c, args.extra_arg, args.cwd, suffix, args.tools), cases))
    OUT.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    path = OUT / f"{args.arm}-{stamp}.json"
    settings = {"cases": args.cases, "cases_sha": sha(args.cases), "only": args.only,
                "cwd": args.cwd, "tools": args.tools, "extra": args.extra_arg,
                "SKILL_INDEX": os.environ.get("SKILL_INDEX"), "index_sha": sha(INDEX),
                "hook_sha": sha(HOOK), "suffix": args.prompt_suffix,
                "suffix_sha": sha(args.prompt_suffix) if args.prompt_suffix else None}
    path.write_text(json.dumps({"arm": args.arm, "settings": settings, "rows": rows}, indent=1))
    print(summary(args.arm, rows))
    print(path)


def summary(arm, rows):
    ok = [r for r in rows if not r["error"]]
    pos = [r for r in ok if r["expect"] == "skill"]
    neg = [r for r in ok if r["expect"] == "none"]
    extra = [r.get("extra", []) for r in pos]
    lines = [
        f"arm {arm}: {len(ok)} scored, {len(rows) - len(ok)} errors "
        f"({', '.join(sorted({str(r.get('model')) for r in ok})) or 'no model'})",
        f"  expected skill loaded: {sum(r['pass'] for r in pos)}/{len(pos)}",
        f"  ... and nothing unexpected with it: "
        f"{sum(1 for r, e in zip(pos, extra) if r['pass'] and not e)}/{len(pos)}",
        f"  agent dispatched instead (no skill): "
        f"{sum(1 for r in pos if not r['pass'] and r['agent_hit'])}/{len(pos)}",
        f"  no alex skill when none expected: {sum(r['pass'] for r in neg)}/{len(neg)}",
    ]
    for r in rows:
        mark = "ERR " if r["error"] else ("ok  " if r["pass"] else "MISS")
        lines.append(f"  {mark} {r['id']:<26} skills={r['skills_called']} agents={r['agents_called']}"
                     + (f" unconfirmed={r['unconfirmed']}" if r.get("unconfirmed") else ""))
    return "\n".join(lines)


def report(args):
    for name in args.results:
        data = json.loads(pathlib.Path(name).read_text())
        print(summary(data["arm"], data["rows"]))


def fake_stream(result, error=False):
    use = [{"type": "tool_use", "id": "1", "name": "Skill", "input": {"skill": "alex:cto-architect"}},
           {"type": "tool_use", "id": "2", "name": "Agent", "input": {"subagent_type": "alex:diagnostician"}},
           {"type": "tool_use", "id": "3", "name": "Skill", "input": {"skill": "alex:ai-evals"}}]
    back = [{"type": "tool_result", "tool_use_id": "1", "is_error": error}]
    return "\n".join(["not json"] + [json.dumps(e) for e in (
        {"type": "system", "subtype": "init", "model": "m", "claude_code_version": "1"},
        {"type": "assistant", "message": {"content": use}},
        {"type": "user", "message": {"content": back}},
        {"type": "user", "message": {"content": "plain text"}},
        {"type": "result", "num_turns": 2, **result})])


def parse_checks():
    cached = {"usage": {"cache_read_input_tokens": 100, "input_tokens": 0}}
    skills, agents, meta = calls(fake_stream(cached))
    capped = calls(fake_stream({**cached, "is_error": True, "subtype": "error_max_turns"}))[2]
    died = calls(fake_stream({**cached, "is_error": True, "subtype": "success"}))[2]
    return [
        skills == ["alex:cto-architect"],
        meta["unconfirmed"] == ["alex:ai-evals"],
        agents == ["alex:diagnostician"],
        calls(fake_stream(cached, error=True))[0] == [],
        run_error(meta, 0) is None,
        run_error(capped, 1) is None,
        run_error(died, 1) is not None,
        run_error(calls(fake_stream({"usage": {}}))[2], 0) is not None,
        run_error(calls("")[2], 1) == "no result event (exit 1)",
    ]


def score_checks():
    case = {"expect": "skill", "skills": ["alex:cto-architect"], "agents": ["alex:diagnostician"]}
    both = score(case, ["alex:cto-architect", "alex:ai-evals"], [])
    return [
        both == {"pass": True, "agent_hit": False, "extra": ["alex:ai-evals"]},
        score(case, [], ["alex:diagnostician"]) == {"pass": False, "agent_hit": True, "extra": []},
        score(case, ["alex:ai-evals"], [])["pass"] is False,
        score({"expect": "none"}, ["freshen"], [])["pass"] is True,
        score({"expect": "none"}, ["alex:ai-evals"], [])["pass"] is False,
        "Bash" not in command({"prompt": "x"}, [])[command({"prompt": "x"}, []).index("--tools") + 1],
        "dontAsk" in command({"prompt": "x"}, []) and "--strict-mcp-config" in command({"prompt": "x"}, []),
        "--tools" not in command({"prompt": "x"}, [], tools="all"),
    ]


def case_checks():
    checks = []
    for path in sorted(HERE.glob("skill_routing_cases*.json")):
        cases = json.loads(path.read_text())
        ids = [c["id"] for c in cases]
        checks += [len(ids) == len(set(ids)),
                   all(c["expect"] in ("skill", "none") and c["prompt"] for c in cases),
                   all(c.get("skills") for c in cases if c["expect"] == "skill")]
    return checks


def hook_checks():
    """The wired command prints every index row when it should, nothing otherwise, and never fails."""
    wired = json.loads((REPO / ".claude" / "settings.json").read_text())["hooks"]["UserPromptSubmit"]
    line = next(h["command"] for g in wired for h in g["hooks"] if "skill-index.sh" in h["command"])

    def out(root=REPO, **env):
        base = {"PATH": os.environ["PATH"], "CLAUDE_PROJECT_DIR": str(root)}
        done = subprocess.run(["bash", "-c", line], env={**base, **env}, capture_output=True, text=True)
        return done.stdout if done.returncode == 0 else None

    rows = INDEX.read_text().count("| alex:")
    with tempfile.TemporaryDirectory() as tmp:
        spaced = pathlib.Path(tmp) / "a checkout"
        spaced.symlink_to(REPO)
        in_spaced = out(spaced, CLAUDE_CODE_ENTRYPOINT="cli")
    return [
        rows > 0 and out(CLAUDE_CODE_ENTRYPOINT="cli").count("| alex:") == rows,
        in_spaced is not None and in_spaced.count("| alex:") == rows,
        out(CLAUDE_CODE_ENTRYPOINT="sdk-cli") == "",
        out(CLAUDE_CODE_ENTRYPOINT="sdk-py") == "",
        out(CLAUDE_CODE_ENTRYPOINT="sdk-cli", SKILL_INDEX="on").count("| alex:") == rows,
        out(CLAUDE_CODE_ENTRYPOINT="cli", SKILL_INDEX="off") == "",
    ]


def selftest():
    checks = parse_checks() + score_checks() + case_checks() + hook_checks()
    failed = [i for i, ok in enumerate(checks) if not ok]
    print(f"selftest: {len(checks) - len(failed)}/{len(checks)} passed" + (f", failed {failed}" if failed else ""))
    return 1 if failed else 0


def main():
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--arm", required=True)
    r.add_argument("--only", nargs="*")
    r.add_argument("--jobs", type=int, default=4)
    r.add_argument("--extra-arg", action="append", default=[])
    r.add_argument("--cases", default=str(CASES), help="cases file (default: the 24 in-house cases)")
    r.add_argument("--prompt-suffix", help="file whose text is added after each prompt "
                   "(stands in for a UserPromptSubmit hook adding context)")
    r.add_argument("--tools", default=SAFE_TOOLS, help="tools the sessions get; 'all' lifts the lock")
    r.add_argument("--cwd", default=str(REPO), help="run sessions from this checkout (needed with --resume)")
    r.set_defaults(func=run)
    p = sub.add_parser("report")
    p.add_argument("results", nargs="+")
    p.set_defaults(func=report)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
