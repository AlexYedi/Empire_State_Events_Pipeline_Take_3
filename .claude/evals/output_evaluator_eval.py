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
  output_evaluator_eval.py run --model claude-opus-5-6 [--rules GIT_REF] [--only RUN_ID] [--repeat 2] [--jobs 8]
  output_evaluator_eval.py score RESULT.json [RESULT.json ...]
  output_evaluator_eval.py run --set heldout --model claude-opus-5-6     drafts the rules were never tuned on
  output_evaluator_eval.py label "H01 pass; H02 fail (note); ..."        Alex's answers from that set's label.html
  output_evaluator_eval.py --selftest

--rules origin/main tests the agent file as it stands there, to compare an edit with what is live. Keep test results
out of the agent file: the checker reads it.
"""
import argparse
import concurrent.futures
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve()
CHECKOUT = HERE.parents[2]
AGENT = Path(".claude/agents/content/output-evaluator.md")
PASS_CODES = ["VERBATIM", "SLIDE", "NOT-A-QUOTE", "CITED", "FROM-ROOM", "ALEX-VIEW"]
FAIL_CODES = ["PARAPHRASE-AS-QUOTE", "MISATTRIBUTED", "UNVERIFIABLE", "EMAIL-SIGNAL", "UNSOURCED", "CONTRADICTED"]
TIMEOUT = 400
SCHEMA = {
    "type": "object", "required": ["items", "other_fails"], "additionalProperties": False,
    "properties": {
        "items": {"type": "array", "items": {
            "type": "object", "required": ["n", "verdict", "code", "evidence"], "additionalProperties": False,
            "properties": {"n": {"type": "integer"}, "verdict": {"enum": ["pass", "fail"]},
                           "code": {"enum": PASS_CODES + FAIL_CODES}, "evidence": {"type": "string"}}}},
        "other_fails": {"type": "array", "items": {"type": "string"}}}}


SETS = {"tuned": "output-evaluator-v0", "heldout": "output-evaluator-heldout-v0"}


def data_dir(which="tuned"):
    """The main checkout's data folder, also when this runs from a worktree."""
    common = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=CHECKOUT,
                            capture_output=True, text=True, check=True).stdout.strip()
    return Path(common).parent / ".claude/.state/evals" / SETS[which]


def prompt(run):
    lines = [f"{i['n']}. " + (f"[{i['section']}] " if i["section"] else "") + i["item"] for i in run["items"]]
    return (run["request"] + "\n\nAll files named above are in the current folder. Anything that isn't there is "
            "not available.\n\nJudge exactly the numbered items below, using your codes. Each gets one verdict, pass "
            "or fail. Put any other failing item you notice in `other_fails`, one line each.\n\n" + "\n".join(lines))


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def rules_text(ref=None):
    if not ref:
        return (CHECKOUT / AGENT).read_text()
    return subprocess.run(["git", "show", f"{ref}:{AGENT}"], cwd=CHECKOUT, capture_output=True, text=True,
                          check=True).stdout


def load_manifest(data):
    p = data / "manifest.json"
    if not p.is_file():
        sys.exit(f"no test data at {p}. It is private and exists only on Alex's laptop, in the main checkout.")
    return p.read_text()


def item_ids(manifest):
    """What each answer number stands for. Rescoring needs this unchanged; only the true answers may change."""
    return digest(json.dumps([[r["id"], i["n"], i["label_id"], i["item"]] for r in manifest["runs"] for i in r["items"]]))


def run_safe(data, run, model, rules):
    """One broken run must not lose the others."""
    try:
        return run_one(data, run, model, rules)
    except (OSError, shutil.Error) as e:
        return {"id": run["id"], "error": f"{type(e).__name__}: {e}"}


def run_one(data, run, model, rules):
    with tempfile.TemporaryDirectory(prefix="oe-eval-") as tmp:
        box = Path(tmp).resolve()
        shutil.copytree(data / run["id"], box, dirs_exist_ok=True)
        for s in run["slides"]:
            shutil.copytree(data.parents[3] / s["path"], box / s["as"])
        (box / AGENT).parent.mkdir(parents=True)
        (box / AGENT).write_text(rules)
        cmd = ["claude", "-p", "--agent", "output-evaluator", "--model", model, "--setting-sources", "project",
               "--strict-mcp-config", "--no-session-persistence", "--permission-mode", "dontAsk",
               "--output-format", "json", "--json-schema", json.dumps(SCHEMA)]
        try:
            p = subprocess.run(cmd, input=prompt(run), cwd=box, capture_output=True, text=True, timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            return {"id": run["id"], "error": f"timed out after {TIMEOUT}s"}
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
    """Every run that was asked for is scored. Missing or duplicate answers count as wrong and are listed."""
    got = {r["id"]: r for r in result["runs"]}
    s = {"n": 0, "right": 0, "baseline": 0, "wrong_pass": [], "wrong_fail": [], "unanswered": [], "errors": [],
         "code_mismatch": [], "unlabelled": []}
    for run in manifest["runs"]:
        if run["id"] not in result["asked"]:
            continue
        r = got.get(run["id"], {"error": "no result saved"})
        if "error" in r:
            s["errors"].append(f"{run['id']}: {r['error']}")
        answers = {}
        for a in r.get("answer", {}).get("items", []):
            answers.setdefault(a["n"], []).append(a["verdict"])
            if "code" in a and a["code"] not in (PASS_CODES if a["verdict"] == "pass" else FAIL_CODES):
                s["code_mismatch"].append(f"{run['id']}#{a['n']} {a['verdict']}/{a['code']}")
        for i in run["items"]:
            if i["truth"] not in ("pass", "fail"):      # not labelled yet, or Alex couldn't tell
                s["unlabelled"].append(i["label_id"])
                continue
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
    for k in ("unanswered", "errors", "code_mismatch", "unlabelled"):
        if s[k]:
            print(f"  {k}: " + " · ".join(s[k]))


def cmd_run(a):
    data = data_dir(a.set)
    text = load_manifest(data)
    manifest, rules = json.loads(text), rules_text(a.rules)
    runs = [r for r in manifest["runs"] if not a.only or r["id"] == a.only]
    if not runs:
        sys.exit(f"no run called {a.only}; have: {', '.join(r['id'] for r in manifest['runs'])}")
    (data / "results").mkdir(exist_ok=True)
    results = [{"model": a.model, "repeat": k + 1, "rules": a.rules or "this checkout", "rules_sha": digest(rules),
                "labels_sha": digest(text), "items_sha": item_ids(manifest),
                "asked": [r["id"] for r in runs], "runs": []} for k in range(a.repeat)]
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        jobs = {pool.submit(run_safe, data, r, a.model, rules): k for k in range(a.repeat) for r in runs}
        for f in concurrent.futures.as_completed(jobs):
            r = f.result()
            results[jobs[f]]["runs"].append(r)
            print(f"  done {r['id']} ({r.get('seconds', '?')}s, {', '.join(r.get('models', [])) or 'ERROR'})", flush=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    failed = False
    for res in results:
        out = data / "results" / f"{stamp}-{a.model}-{res['rules_sha'][:6]}-r{res['repeat']}{'-partial' if a.only else ''}.json"
        out.write_text(json.dumps(res, indent=1, ensure_ascii=False))
        s = score(manifest, res)
        report(out.name, s)
        print(f"  other problems it noticed, unscored: {sum(len(r.get('answer', {}).get('other_fails', [])) for r in res['runs'])}")
        failed |= bool(s["errors"] or s["unanswered"])
    return 1 if failed else 0


def parse_labels(text, ids):
    """"H01 pass; H02 fail (note)" to {id: (answer, note)}. Every item must have exactly one answer, and nothing may
    be left over: a note can hold brackets and semicolons."""
    got, text = {}, re.sub(r"^\s*labels[^:\n]*:\s*", "", text.strip(), flags=re.I)
    starts = [m.start() for m in re.finditer(r"(?:(?<=; )|(?<=;)|(?<=\n)|^)[HL]\d+ (?:pass|fail|unsure|blank)\b", text)]
    if not starts or starts[0]:
        sys.exit("the text does not start with an item such as 'H01 pass'")
    for a, b in zip(starts, [*starts[1:], len(text)]):
        m = re.fullmatch(r"([HL]\d+) (pass|fail|unsure|blank)(?: \((.*)\))?", text[a:b].strip().rstrip(";").strip(), re.S)
        if not m:
            sys.exit(f"could not read this answer: {text[a:b].strip()[:80]}")
        if m[1] in got:
            sys.exit(f"{m[1]} is answered twice")
        got[m[1]] = (m[2], m[3] or "")
    if set(got) != set(ids):
        sys.exit(f"not every item matches: missing {sorted(set(ids) - set(got))}, unknown {sorted(set(got) - set(ids))}")
    return got


def cmd_label(a):
    data = data_dir(a.set)
    m = json.loads(load_manifest(data))
    items = [i for r in m["runs"] for i in r["items"]]
    if a.set == "tuned":
        sys.exit("the 57 tuned items already have their labels")
    got = parse_labels(Path(a.answers).read_text() if os.path.isfile(a.answers) else a.answers, [i["label_id"] for i in items])
    for i in items:
        v, note = got[i["label_id"]]
        i["truth"], i["note"] = (v if v in ("pass", "fail") else None), note
    m["labelled"] = datetime.date.today().isoformat()
    (data / "manifest.json").write_text(json.dumps(m, indent=1, ensure_ascii=False))
    print({v: sum(g[0] == v for g in got.values()) for v in ("pass", "fail", "unsure", "blank")})
    return 0


def selftest():
    items = [{"n": 1, "label_id": "A", "truth": "pass"}, {"n": 2, "label_id": "B", "truth": "fail"},
             {"n": 3, "label_id": "C", "truth": "fail"}, {"n": 4, "label_id": "D", "truth": "pass"},
             {"n": 5, "label_id": "E", "truth": "pass"}]
    man = {"runs": [{"id": "x", "items": items}, {"id": "y", "items": items[:1]}, {"id": "z", "items": items[:1]}]}

    def ans(*pairs):
        return {"items": [{"n": n, "verdict": v} for n, v in pairs]}
    s = score(man, {"asked": ["x", "y"], "runs": [{"id": "x", "answer": ans((1, "pass"), (2, "pass"), (3, "fail"), (4, "fail"), (5, "pass"), (5, "fail"))},
                             {"id": "y", "error": "boom"}]})
    lost = score(man, {"asked": ["y", "z"], "runs": [{"id": "y", "answer": ans((1, "pass"))}]})
    odd = score(man, {"asked": ["y"], "runs": [{"id": "y", "answer": {"items": [
        {"n": 1, "verdict": "pass", "code": "UNSOURCED"}]}}]})
    gone = run_safe(Path("/nonexistent"), {"id": "y", "slides": []}, "m", "")
    unl = score({"runs": [{"id": "y", "items": [{"n": 1, "label_id": "A", "truth": None}, {"n": 2, "label_id": "B", "truth": "fail"}]}]},
                {"asked": ["y"], "runs": [{"id": "y", "answer": ans((1, "pass"), (2, "fail"))}]})
    try:
        parse_labels("H01 pass", ["H01", "H02"])
        short = False
    except SystemExit:
        short = True
    try:
        parse_labels("H01 fail (never closed", ["H01"])
        cut = False
    except SystemExit:
        cut = True
    checks = {
        "an item without a label is listed, not scored": (unl["n"], unl["right"], unl["unlabelled"]) == (1, 1, ["A"]),
        "labels are read with their notes": parse_labels("Labels: H01 pass; H02 fail (too strong)", ["H01", "H02"]) == {"H01": ("pass", ""), "H02": ("fail", "too strong")},
        "a note keeps its brackets and semicolons": parse_labels("H01 fail (wrong (2025); see H02); H02 pass", ["H01", "H02"]) == {"H01": ("fail", "wrong (2025); see H02"), "H02": ("pass", "")},
        "text left over is refused": cut,
        "a missing label is refused": short,
        "a run asked for but not saved counts as wrong": (lost["n"], lost["right"], lost["unanswered"]) == (2, 1, ["A"]),
        "a run whose files are missing becomes an error row": "error" in gone,
        "a pass with a fail code is reported": len(odd["code_mismatch"]) == 1,
        "the agent file holds no test results": not any(x in rules_text() for x in ("of 57", "L18", "pass-everything")),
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
    r.add_argument("--rules", help="git ref to take the agent file from; default: this checkout")
    r.add_argument("--only")
    r.add_argument("--repeat", type=int, default=2)
    r.add_argument("--jobs", type=int, default=8)
    sub.add_parser("score").add_argument("results", nargs="+")
    lab = sub.add_parser("label", help="store Alex's answers from label.html")
    lab.add_argument("answers", help="the pasted line, or a file holding it")
    for x in (r, sub.choices["score"], lab):
        x.add_argument("--set", choices=sorted(SETS), default="heldout" if x is lab else "tuned")
    a = ap.parse_args()
    if a.cmd == "label":
        return cmd_label(a)
    if a.cmd == "run":
        return cmd_run(a)
    text, bad = load_manifest(data_dir(a.set)), False
    for p in a.results:
        res = json.loads(Path(p).read_text())
        if res.get("labels_sha") != digest(text):
            if res.get("items_sha") != item_ids(json.loads(text)):
                sys.exit(f"{os.path.basename(p)}: the items changed since it was made, so its answers can't be matched")
            print(f"note: the labels changed since {os.path.basename(p)} was made; this score uses today's")
        s = score(json.loads(text), res)
        report(os.path.basename(p), s)
        bad |= bool(s["errors"] or s["unanswered"])
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
