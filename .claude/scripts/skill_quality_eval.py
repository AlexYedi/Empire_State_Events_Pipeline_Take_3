#!/usr/bin/env python3
"""Skill quality eval (YED-357): is the answer better with the skill loaded than without it?

Each question is answered twice by a headless, read-only `claude -p` session: once with no Skill
tool, once told to load the skill first. Claude, Gemini and Codex then rank the two blind, in a
shuffled order. The routing eval asks whether a skill loads; this asks whether that is worth it.

  skill_quality_eval.py run --cases FILE [FILE ...] [--only ID ...] [--agent NAME] [--model M]
  skill_quality_eval.py report RESULTS.json [RESULTS.json ...]
  skill_quality_eval.py --selftest

Uses the first entry of each case's `skills`. --agent adds a third arm: the same question put to
that agent. Gemini and Codex see the question and both answers, so use public-safe questions.
Results, answers included, go to .claude/.state/skill-quality/ (gitignored).
"""
import argparse
import collections
import concurrent.futures
import datetime
import json
import os
import pathlib
import random
import re
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parent.parent
OUT = REPO / ".claude" / ".state" / "skill-quality"
SEATS = ("claude", "gemini", "codex")
READ = "Read,Grep,Glob"
CAP = ("\n\nAnswer directly, without asking me questions first. Do not write files. "
       "At most 500 words.")
ASK = """visibility: public

# Task: rank answers blind

Someone asked the question below about their own work. Rank the answers by how useful each is to
act on. Judge: does it answer the question asked; is the recommendation right and clear; does it
catch the failure modes that matter; is it grounded in specifics, not generic; does it avoid
over-building for one person. Ignore formatting and length. Ties are allowed when you truly
cannot separate them.

Reply with ONLY JSON: {"ranks": {LETTERS}, "why": "one or two sentences"} where 1 is best.
"""


def claude(prompt, tools, model, extra=()):
    cmd = ["claude", "-p", prompt, "--output-format", "json", "--no-session-persistence",
           "--max-turns", "30", "--model", model, "--permission-mode", "dontAsk", "--tools", tools,
           "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}', *extra]
    done = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, timeout=900,
                          stdin=subprocess.DEVNULL, env={**os.environ, "SKILL_ROUTING_EVAL": "1"})
    data = json.loads(done.stdout)
    data = data[-1] if isinstance(data, list) else data
    if data.get("is_error") or not data.get("result"):
        raise RuntimeError(f"no answer: {data.get('subtype')}")
    return data["result"]


def answer(case, arm, args):
    ask = case["prompt"] + CAP
    if arm == "none":
        return claude(ask, READ, args.model)
    if arm == "skill":
        load = f"First load the skill {case['skills'][0]} with the Skill tool and use it.\n\n"
        return claude(load + ask, "Skill," + READ, args.model)
    return claude(ask, "Skill," + READ, args.model, ("--agent", args.agent))


def brief(question, answers, rng):
    """(text, {letter: arm}) with the arms in a random order and never named."""
    arms = list(answers)
    rng.shuffle(arms)
    key = dict(zip("ABC", arms))
    text = ASK.replace("LETTERS", ", ".join(f'"{x}": 1' for x in key)) + f"\n## Question\n\n{question}\n"
    return text + "".join(f"\n## Answer {x}\n\n{answers[arm]}\n" for x, arm in key.items()), key


def read_ranks(reply, key):
    ranks = json.loads(re.search(r"\{.*\}", reply, re.S).group(0))["ranks"]
    if set(ranks) != set(key):
        raise ValueError(f"ranked {sorted(ranks)}, expected {sorted(key)}")
    return {key[letter]: rank for letter, rank in ranks.items()}


def judge(seat, text, model):
    if seat == "claude":
        return claude(text, "", model)
    with tempfile.TemporaryDirectory() as tmp:
        path = pathlib.Path(tmp) / "brief.md"
        path.write_text(text)
        done = subprocess.run([sys.executable, str(HERE / "second_opinion.py"), "ask", str(path),
                               "--seat", seat], cwd=REPO, capture_output=True, text=True, timeout=600)
    lines = done.stdout.strip().splitlines()
    if not lines:
        raise RuntimeError(f"{seat}: {done.stderr.strip()[-200:]}")
    return pathlib.Path(lines[-1]).read_text()


def one_case(case, args):
    row = {"id": case["id"], "skill": case["skills"][0], "ranks": {}, "errors": {}}
    try:
        row["answers"] = {arm: answer(case, arm, args)
                          for arm in ("none", "skill") + (("agent",) if args.agent else ())}
    except Exception as err:  # one dead session must not lose the other questions
        row["errors"]["answers"] = repr(err)[:300]
        return row
    for seat in SEATS:
        text, key = brief(case["prompt"], row["answers"], random.Random(f"{case['id']}-{seat}"))
        try:
            row["ranks"][seat] = read_ranks(judge(seat, text, args.model), key)
        except Exception as err:  # a missing seat is reported, not hidden
            row["errors"][seat] = repr(err)[:300]
    return row


def verdict(ranks, arm):
    """Who won, `arm` or no skill."""
    return arm if ranks[arm] < ranks["none"] else "none" if ranks[arm] > ranks["none"] else "tie"


def summary(rows, arm="skill"):
    votes, questions, lines = collections.Counter(), collections.Counter(), []
    for row in rows:
        seen = {seat: verdict(r, arm) for seat, r in row["ranks"].items() if arm in r}
        if row["errors"]:
            lines.append(f"  ERR  {row['id']}: {row['errors']}")
        if not seen:
            continue
        count = collections.Counter(seen.values())
        votes += count
        questions[arm if count[arm] > count["none"] else "none" if count["none"] > count[arm] else "tie"] += 1
        lines.append(f"  {row['id']:<22} {row['skill']:<42} {seen}")
    head = [f"{arm} against no skill, {name}: {arm} {c[arm]}, no skill {c['none']}, tie {c['tie']}"
            for name, c in (("judge votes", votes), ("questions", questions))]
    return "\n".join(head + lines)


def run(args):
    cases = [c for path in args.cases for c in json.loads(pathlib.Path(path).read_text()) if c.get("skills")]
    unknown = set(args.only or []) - {c["id"] for c in cases}
    if unknown or not cases:
        sys.exit(f"no such case: {sorted(unknown)}" if unknown else "no cases to run")
    cases = [c for c in cases if not args.only or c["id"] in args.only]
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        rows = list(pool.map(lambda c: one_case(c, args), cases))
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"quality-{datetime.datetime.now():%Y%m%d-%H%M%S}.json"
    path.write_text(json.dumps({"model": args.model, "agent": args.agent, "rows": rows}, indent=1))
    report(argparse.Namespace(results=[path]))
    print(path)


def report(args):
    rows = [r for name in args.results for r in json.loads(pathlib.Path(name).read_text())["rows"]]
    print(summary(rows))
    if any("agent" in ranks for r in rows for ranks in r["ranks"].values()):
        print(summary(rows, "agent"))


def selftest():
    text, key = brief("Q?", {"none": "first", "skill": "second"}, random.Random(1))
    row = {"id": "x", "skill": "alex:x", "errors": {}, "ranks": {
        "claude": {"none": 1, "skill": 2}, "gemini": {"none": 1, "skill": 1}, "codex": {"none": 2, "skill": 1}}}
    dead = {"id": "y", "skill": "alex:y", "errors": {"answers": "boom"}, "ranks": {}}
    try:
        read_ranks('{"ranks": {"A": 1}}', key)
        partial = False
    except ValueError:
        partial = True
    checks = [
        sorted(key.values()) == ["none", "skill"],
        text.startswith("visibility: public\n"),
        "skill" not in text.split("## Question")[1],
        read_ranks('noise {"ranks": {"A": 1, "B": 2}, "why": "w"}', {"A": "skill", "B": "none"}) == {"skill": 1, "none": 2},
        partial,
        "judge votes: skill 1, no skill 1, tie 1" in summary([row, dead]),
        "questions: skill 0, no skill 0, tie 1" in summary([row, dead]),
        "ERR  y" in summary([row, dead]),
    ]
    failed = [i for i, ok in enumerate(checks) if not ok]
    print(f"selftest: {len(checks) - len(failed)}/{len(checks)} passed" + (f", failed {failed}" if failed else ""))
    return 1 if failed else 0


def main():
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--cases", nargs="+", required=True)
    r.add_argument("--only", nargs="+", metavar="ID")
    r.add_argument("--agent")
    r.add_argument("--model", default="claude-opus-5-6")
    r.set_defaults(func=run)
    p = sub.add_parser("report")
    p.add_argument("results", nargs="+")
    p.set_defaults(func=report)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
