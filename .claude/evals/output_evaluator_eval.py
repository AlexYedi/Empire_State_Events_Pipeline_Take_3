#!/usr/bin/env python3
"""Rerunnable test of the `output-evaluator` agent against Alex's 57 labelled checks (YED-610).

Why: the agent has no fixed model, so a model change can change its accuracy without anyone noticing. Rerun this
when the model it is dispatched on changes, or when its agent file changes.

Each run gets a clean temporary folder holding only that run's inputs and this checkout's copy of the agent file, so
the answer key is out of reach. The checker judges the same items Alex labelled, pass or fail. The score is reported
next to the do-nothing baseline (pass everything), and wrong passes are counted apart from wrong fails: a wrong pass
lets a bad claim through, a wrong fail only costs Alex a look.

What it does NOT measure: whether the checker finds a problem nobody listed. Items are given to it.

The test data is private (drafts, transcripts, labels) and gitignored. It lives in the main checkout at
.claude/.state/evals/output-evaluator-v0/ (manifest.json + one folder of inputs per run). Results go to results/ there.

Usage (from a normal terminal; it starts `claude -p`, which a sandboxed shell can't sign in to):
  output_evaluator_eval.py run --model claude-opus-5-6 [--only RUN_ID] [--repeat N] [--jobs 4]
  output_evaluator_eval.py score RESULT.json [RESULT.json ...]
  output_evaluator_eval.py --selftest
"""
import argparse
import concurrent.futures
import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve()
CHECKOUT = HERE.parents[2]
AGENT = Path(".claude/agents/content/output-evaluator.md")
SCHEMA = {
    "type": "object", "required": ["items", "other_fails"], "additionalProperties": False,
    "properties": {
        "items": {"type": "array", "items": {
            "type": "object", "required": ["n", "verdict", "code", "evidence"], "additionalProperties": False,
            "properties": {"n": {"type": "integer"}, "verdict": {"enum": ["pass", "fail"]},
                           "code": {"type": "string"}, "evidence": {"type": "string"}}}},
        "other_fails": {"type": "array", "items": {"type": "string"}}}}


def data_dir():
    """The main checkout's data folder, also when this runs from a worktree."""
    common = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=CHECKOUT,
                            capture_output=True, text=True, check=True).stdout.strip()
    return Path(common).parent / ".claude/.state/evals/output-evaluator-v0"


def prompt(run):
    lines = [f"{i['n']}. " + (f"[{i['section']}] " if i["section"] else "") + i["item"] for i in run["items"]]
    return (run["request"] + "\n\nAll files named above are in the current folder. Anything that isn't there is "
            "not available.\n\nJudge exactly the numbered items below, using your codes. Each gets one verdict, pass "
            "or fail. Put any other failing item you notice in `other_fails`, one line each.\n\n" + "\n".join(lines))


def run_one(data, run, model):
    with tempfile.TemporaryDirectory(prefix="oe-eval-") as tmp:
        box = Path(tmp).resolve()
        shutil.copytree(data / run["id"], box, dirs_exist_ok=True)
        for s in run["slides"]:
            shutil.copytree(data.parents[3] / s["path"], box / s["as"])
        (box / AGENT).parent.mkdir(parents=True)
        shutil.copy(CHECKOUT / AGENT, box / AGENT)
        p = subprocess.run(
            ["claude", "-p", "--agent", "output-evaluator", "--model", model, "--setting-sources", "project",
             "--strict-mcp-config", "--output-format", "json", "--json-schema", json.dumps(SCHEMA)],
            input=prompt(run), cwd=box, capture_output=True, text=True, timeout=1500)
    try:
        out = json.loads(p.stdout)
        if isinstance(out, list):
            out = next(e for e in reversed(out) if e.get("type") == "result")
        answer = out["structured_output"]
    except (ValueError, KeyError, StopIteration, TypeError) as e:
        return {"id": run["id"], "error": f"{type(e).__name__}: {(p.stderr or p.stdout)[-400:]}"}
    return {"id": run["id"], "models": sorted(out.get("modelUsage") or {}), "seconds": out.get("duration_ms", 0) // 1000,
            "answer": answer}


def score(manifest, result):
    """Missing or duplicate answers count as wrong and are listed, never dropped."""
    got = {r["id"]: r for r in result["runs"]}
    s = {"n": 0, "right": 0, "baseline": 0, "wrong_pass": [], "wrong_fail": [], "unanswered": [], "errors": []}
    for run in manifest["runs"]:
        if run["id"] not in got:
            continue
        r = got[run["id"]]
        if "error" in r:
            s["errors"].append(f"{run['id']}: {r['error']}")
        answers = {}
        for a in r.get("answer", {}).get("items", []):
            answers.setdefault(a["n"], []).append(a["verdict"])
        for i in run["items"]:
            s["n"] += 1
            s["baseline"] += i["truth"] == "pass"
            v = answers.get(i["n"], [])
            if len(v) != 1:
                s["unanswered"].append(i["label_id"])
            elif v[0] == i["truth"]:
                s["right"] += 1
            else:
                s["wrong_" + v[0]].append(i["label_id"])
    return s


def report(name, s):
    bad = s["n"] - s["baseline"]
    print(f"{name}: {s['right']} of {s['n']} right · pass-everything baseline {s['baseline']} of {s['n']}")
    print(f"  wrong passes {len(s['wrong_pass'])} of {bad} bad items: {' '.join(s['wrong_pass']) or 'none'}")
    print(f"  wrong fails {len(s['wrong_fail'])} of {s['baseline']} good items: {' '.join(s['wrong_fail']) or 'none'}")
    for k in ("unanswered", "errors"):
        if s[k]:
            print(f"  {k}: " + " · ".join(s[k]))


def cmd_run(a):
    data = data_dir()
    manifest = json.loads((data / "manifest.json").read_text())
    runs = [r for r in manifest["runs"] if not a.only or r["id"] == a.only]
    if not runs:
        sys.exit(f"no run called {a.only}; have: {', '.join(r['id'] for r in manifest['runs'])}")
    (data / "results").mkdir(exist_ok=True)
    results = [{"model": a.model, "repeat": k + 1, "runs": []} for k in range(a.repeat)]
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        jobs = {pool.submit(run_one, data, r, a.model): k for k in range(a.repeat) for r in runs}
        for f in concurrent.futures.as_completed(jobs):
            try:
                r = f.result()
            except subprocess.TimeoutExpired as e:
                sys.exit(f"timed out after {e.timeout}s; nothing saved for this repeat")
            results[jobs[f]]["runs"].append(r)
            print(f"  done {r['id']} ({r.get('seconds', '?')}s, {', '.join(r.get('models', [])) or 'ERROR'})", flush=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    failed = False
    for res in results:
        out = data / "results" / f"{stamp}-{a.model}-r{res['repeat']}{'-partial' if a.only else ''}.json"
        out.write_text(json.dumps(res, indent=1, ensure_ascii=False))
        s = score(manifest, res)
        report(out.name, s)
        failed |= bool(s["errors"] or s["unanswered"])
    return 1 if failed else 0


def selftest():
    items = [{"n": 1, "label_id": "A", "truth": "pass"}, {"n": 2, "label_id": "B", "truth": "fail"},
             {"n": 3, "label_id": "C", "truth": "fail"}, {"n": 4, "label_id": "D", "truth": "pass"},
             {"n": 5, "label_id": "E", "truth": "pass"}]
    man = {"runs": [{"id": "x", "items": items}, {"id": "y", "items": items[:1]}, {"id": "z", "items": items[:1]}]}

    def ans(*pairs):
        return {"items": [{"n": n, "verdict": v} for n, v in pairs]}
    s = score(man, {"runs": [{"id": "x", "answer": ans((1, "pass"), (2, "pass"), (3, "fail"), (4, "fail"), (5, "pass"), (5, "fail"))},
                             {"id": "y", "error": "boom"}]})
    checks = {
        "counts only the runs that were asked for": s["n"] == 6,
        "right answers": s["right"] == 2,
        "baseline is pass-everything": s["baseline"] == 4,
        "a wrong pass and a wrong fail are kept apart": (s["wrong_pass"], s["wrong_fail"]) == (["B"], ["D"]),
        "a duplicate answer and a failed run count as unanswered": s["unanswered"] == ["E", "A"],
        "a failed run is reported": len(s["errors"]) == 1,
        "the prompt shows no answers": "truth" not in prompt({"request": "q", "items": [
            {"n": 1, "section": "S", "item": "claim", "truth": "fail", "label_id": "L9"}]}) and "L9" not in prompt(
            {"request": "q", "items": [{"n": 1, "section": "S", "item": "claim", "truth": "fail", "label_id": "L9"}]}),
        "the agent file exists": (CHECKOUT / AGENT).is_file(),
    }
    for k, ok in checks.items():
        print(("ok   " if ok else "FAIL ") + k)
    return 0 if all(checks.values()) else 1


def main():
    if "--selftest" in sys.argv:
        return selftest()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--model", required=True, help="full model id, never an alias")
    r.add_argument("--only")
    r.add_argument("--repeat", type=int, default=1)
    r.add_argument("--jobs", type=int, default=4)
    sub.add_parser("score").add_argument("results", nargs="+")
    a = ap.parse_args()
    if a.cmd == "run":
        return cmd_run(a)
    manifest = json.loads((data_dir() / "manifest.json").read_text())
    for p in a.results:
        report(os.path.basename(p), score(manifest, json.loads(Path(p).read_text())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
