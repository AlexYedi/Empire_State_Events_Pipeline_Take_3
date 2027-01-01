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
To ask the prompts late in a real long session, run from that session's checkout with tools
locked down so the resumed session cannot act:
  --cwd DIR --extra-arg=--resume --extra-arg=<session-id> --extra-arg=--fork-session
  --extra-arg=--tools --extra-arg=Skill,Read,Grep,Glob --extra-arg=--strict-mcp-config

A case passes when:
  expect "skill":  at least one Skill call is in `skills` (a dispatch to one of `agents`
                   is recorded separately as `agent_hit`, and does not count as a pass)
  expect "none":   no `alex:` skill was called
Results go to .claude/.state/skill-routing/<arm>-<timestamp>.json (gitignored).
Sessions are not saved to disk, so they do not show up in transcript mining.
"""
import argparse
import concurrent.futures
import datetime
import json
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parent.parent
CASES = HERE / "skill_routing_cases.json"
OUT = REPO / ".claude" / ".state" / "skill-routing"
MAX_TURNS = "2"
TIMEOUT = 300


def calls(stream):
    """(skills, agents, meta) from stream-json text. Unreadable lines are skipped."""
    skills, agents, meta = [], [], {}
    for line in stream.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        kind = event.get("type")
        if kind == "system" and event.get("subtype") == "init":
            meta["model"] = event.get("model")
            meta["version"] = event.get("claude_code_version")
        elif kind == "assistant":
            for block in (event.get("message") or {}).get("content") or []:
                if not isinstance(block, dict) or block.get("type") != "tool_use":
                    continue
                args = block.get("input") or {}
                if block.get("name") == "Skill":
                    skills.append(args.get("skill", "?"))
                elif block.get("name") in ("Agent", "Task"):
                    agents.append(args.get("subagent_type") or "default")
        elif kind == "result":
            usage = event.get("usage") or {}
            meta["turns"] = event.get("num_turns")
            meta["context_tokens"] = (
                usage.get("cache_creation_input_tokens", 0) + usage.get("input_tokens", 0)
            )
    return skills, agents, meta


def run_error(meta, returncode):
    """A run that never reached the model (usage limit, auth, crash) is an error, not a miss."""
    if not meta:
        return f"no events (exit {returncode})"
    if not meta.get("context_tokens"):  # hitting --max-turns also sets is_error, so don't use it
        return "session did not run (API error or usage limit)"
    return None


def score(case, skills, agents):
    if case["expect"] == "none":
        return {"pass": not any(s.startswith("alex:") for s in skills), "agent_hit": False}
    return {
        "pass": any(s in case["skills"] for s in skills),
        "agent_hit": any(a in case.get("agents", []) for a in agents),
    }


def run_case(case, extra, cwd=REPO, suffix=""):
    cmd = ["claude", "-p", case["prompt"] + suffix, "--output-format", "stream-json", "--verbose",
           "--no-session-persistence", "--max-turns", MAX_TURNS, *extra]
    try:
        done = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                              timeout=TIMEOUT, stdin=subprocess.DEVNULL)
        skills, agents, meta = calls(done.stdout)
        error = run_error(meta, done.returncode)
    except subprocess.TimeoutExpired:
        skills, agents, meta, error = [], [], {}, "timeout"
    row = {"id": case["id"], "family": case["family"], "expect": case["expect"],
           "skills_called": skills, "agents_called": agents, "error": error, **meta}
    row.update({"pass": None, "agent_hit": None} if error else score(case, skills, agents))
    return row


def run(args):
    cases = json.loads(pathlib.Path(args.cases).read_text())
    if args.only:
        cases = [c for c in cases if c["id"] in args.only]
    suffix = "\n\n" + pathlib.Path(args.prompt_suffix).read_text() if args.prompt_suffix else ""
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        rows = list(pool.map(lambda c: run_case(c, args.extra_arg, args.cwd, suffix), cases))
    OUT.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    path = OUT / f"{args.arm}-{stamp}.json"
    path.write_text(json.dumps({"arm": args.arm, "extra": args.extra_arg, "rows": rows}, indent=1))
    print(summary(args.arm, rows))
    print(path)


def summary(arm, rows):
    ok = [r for r in rows if not r["error"]]
    pos = [r for r in ok if r["expect"] == "skill"]
    neg = [r for r in ok if r["expect"] == "none"]
    lines = [
        f"arm {arm}: {len(ok)} scored, {len(rows) - len(ok)} errors",
        f"  skill loaded when expected: {sum(r['pass'] for r in pos)}/{len(pos)}",
        f"  agent dispatched instead (no skill): "
        f"{sum(1 for r in pos if not r['pass'] and r['agent_hit'])}/{len(pos)}",
        f"  no alex skill when none expected: {sum(r['pass'] for r in neg)}/{len(neg)}",
    ]
    for r in rows:
        mark = "ERR " if r["error"] else ("ok  " if r["pass"] else "MISS")
        lines.append(f"  {mark} {r['id']:<26} skills={r['skills_called']} agents={r['agents_called']}")
    return "\n".join(lines)


def report(args):
    for name in args.results:
        data = json.loads(pathlib.Path(name).read_text())
        print(summary(data["arm"], data["rows"]))


def selftest():
    stream = "\n".join([
        json.dumps({"type": "system", "subtype": "init", "model": "m", "claude_code_version": "1"}),
        "not json",
        json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "Skill", "input": {"skill": "alex:cto-architect"}},
            {"type": "tool_use", "name": "Agent", "input": {"subagent_type": "alex:diagnostician"}},
            {"type": "text", "text": "x"}]}}),
        json.dumps({"type": "result", "num_turns": 2,
                    "usage": {"cache_creation_input_tokens": 100, "input_tokens": 5}}),
    ])
    skills, agents, meta = calls(stream)
    case = {"expect": "skill", "skills": ["alex:cto-architect"], "agents": ["alex:diagnostician"]}
    checks = [
        skills == ["alex:cto-architect"],
        agents == ["alex:diagnostician"],
        meta == {"model": "m", "version": "1", "turns": 2, "context_tokens": 105},
        run_error(meta, 0) is None,
        run_error({}, 1) == "no events (exit 1)",
        run_error({"turns": 1, "context_tokens": 0}, 0) is not None,
        score(case, skills, agents) == {"pass": True, "agent_hit": True},
        score(case, [], agents) == {"pass": False, "agent_hit": True},
        score(case, ["alex:ai-evals"], []) == {"pass": False, "agent_hit": False},
        score({"expect": "none"}, ["freshen"], []) == {"pass": True, "agent_hit": False},
        score({"expect": "none"}, ["alex:ai-evals"], []) == {"pass": False, "agent_hit": False},
        calls("") == ([], [], {}),
    ]
    cases = json.loads(CASES.read_text())
    ids = [c["id"] for c in cases]
    checks.append(len(ids) == len(set(ids)))
    checks.append(all(c["expect"] in ("skill", "none") and c["prompt"] for c in cases))
    checks.append(all(c["skills"] for c in cases if c["expect"] == "skill"))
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
    r.add_argument("--cwd", default=str(REPO), help="run sessions from this checkout (needed with --resume)")
    r.set_defaults(func=run)
    p = sub.add_parser("report")
    p.add_argument("results", nargs="+")
    p.set_defaults(func=report)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
