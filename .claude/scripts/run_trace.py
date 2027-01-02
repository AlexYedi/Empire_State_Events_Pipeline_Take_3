#!/usr/bin/env python3
"""run_trace.py: one id for a pipeline run, with its stages, agents, tokens and failures (YED-523).

Writes nothing. Claude Code already keeps every session file for `cleanupPeriodDays`, and each pipeline run already
claims its event (`event-claim.py`) and marks its steps (`run_state.py`). This reads those back, so past runs can be
traced too. A run is one claim, from `claimed` to `released`; its id is `<event slug>@<session, 8 characters>-<claim time>`.

  run_trace.py list [--since 2026-12-01]     every run in this machine's session files, newest last
  run_trace.py show RUN_ID_OR_EVENT          stages with timings, agents, tokens per model, failures
  run_trace.py session SESSION_ID            the same for a whole session that claimed nothing (a build, a review)
  run_trace.py --selftest

What it does not see: sessions on another machine (run it there), and Gemini or Codex runs (`run_ledger.py`).
Tokens are counts per model, never a cost. It prints tool names, times and line numbers, never message text.
"""
import argparse
import collections
import glob
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import dispatch_record as dr  # noqa: E402

PROJECTS = os.path.expanduser("~/.claude/projects")
RUNS = os.environ.get("ESEP_RUNS_DIR") or os.path.expanduser("~/.esep/runs")
CLAIMED = re.compile(r"^claimed (\S+) for session (\S{1,8}) \(ttl", re.M)
RELEASED = re.compile(r"^released (\S+)$", re.M)
MARKED = re.compile(r"^marked (\S+) \(Step (\S+)\) (done|skipped|failed)\b", re.M)
SHA = re.compile(r"(?<![\w/-])(?=[0-9a-f]*[a-f])(?=[0-9a-f]*\d)(?:[0-9a-f]{40}|[0-9a-f]{7,12})(?![\w-])")
RUN = re.compile(r"\b(?:review|council|ask)-\d{8}-\d{6}[\w-]*")


def results(rows):
    """(line number, time, tool name, command, is_error, text) for every tool result in a session."""
    calls = {}
    for n, r in enumerate(rows, 1):
        content = (r.get("message") or {}).get("content")
        for b in content if isinstance(content, list) else ():
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_use":
                calls[b.get("id")] = (b.get("name") or "?", str((b.get("input") or {}).get("command") or ""))
            elif b.get("type") == "tool_result":
                name, cmd = calls.get(b.get("tool_use_id"), ("?", ""))
                body = b.get("content")
                yield n, r.get("timestamp") or "", name, cmd, bool(b.get("is_error")), \
                    body if isinstance(body, str) else dr.text_of(body)


def runs_of(path):
    """Every claim in one session file, with the steps marked while it was held."""
    session = os.path.basename(path)[:-len(".jsonl")]
    rows = dr.load(path)
    out, live = [], {}
    for _, ts, name, cmd, _, text in results(rows):
        if name != "Bash" or not ("claim" in cmd or "run_state" in cmd):
            continue
        found = [(m.start(), "claim", m) for m in CLAIMED.finditer(text)] + \
                [(m.start(), "release", m) for m in RELEASED.finditer(text)] + \
                [(m.start(), "mark", m) for m in MARKED.finditer(text)]
        for _, kind, m in sorted(found, key=lambda f: f[0]):
            if kind == "claim" and m[2] == session[:8] and m[1] not in live:
                live[m[1]] = {"event": m[1], "session": session, "path": path, "start": ts, "end": None, "steps": [],
                              "id": f"{m[1]}@{session[:8]}-{re.sub(r'[^0-9]', '', ts)[:14]}"}
                out.append(live[m[1]])
            elif kind == "release" and m[1] in live:
                live.pop(m[1])["end"] = ts
            elif kind == "mark" and live:
                # `marked` does not name its event, so with several claims held the step is put on the newest and flagged
                run = list(live.values())[-1]
                run["steps"].append({"step": m[1], "number": m[2], "status": m[3], "at": ts, "unsure": len(live) > 1})
    last = next((r["timestamp"] for r in reversed(rows) if r.get("timestamp")), None)
    for run in out:
        run["released"] = run["end"] is not None
        run["end"] = run["end"] or last
        run["shared_with"] = sorted({o["event"] for o in out if o is not run
                                     and o["start"] < run["end"] and (o["end"] or last) > run["start"]})
    return out


def all_runs(projects=PROJECTS):
    out = []
    for path in glob.glob(os.path.join(projects, "*", "*.jsonl")):
        with open(path, errors="ignore") as fh:
            if any("event-claim" in line for line in fh):
                out += runs_of(path)
    return sorted(out, key=lambda r: r["start"])


def workflow_agents(path):
    """Agents started by a workflow: they leave no Agent call in the session, only files of their own."""
    out = []
    for meta in glob.glob(os.path.join(path[:-len(".jsonl")], "subagents", "workflows", "*", "agent-*.meta.json")):
        agent_id = os.path.basename(meta)[len("agent-"):-len(".meta.json")]
        journal = dr.load(os.path.join(os.path.dirname(meta), "journal.jsonl"))
        try:
            with open(meta) as fh:
                info = json.load(fh)
        except (OSError, ValueError):
            info = {}
        stats = dr.sub_stats(meta[:-len(".meta.json")] + ".jsonl")
        done = any(j.get("type") == "result" and j.get("agentId") == agent_id for j in journal)
        out.append({"agent": info.get("agentType") or "?", "description": info.get("description") or "",
                    "dispatched_at": stats.get("sub_first_ts") or "", "status": "completed" if done else "no result",
                    "error_class": None, "sub_usage": stats.get("sub_usage"),
                    "duration_s": dr.seconds_between(stats.get("sub_first_ts"), stats.get("sub_last_ts"))})
    return out


def named(text, repo, runs_dir=RUNS):
    """Commit ids and review-run ids an agent's answer names, each with whether it exists here (YED-549 scope 4)."""
    text = re.sub(r"https?://\S+", " ", text)
    ids = {run: os.path.isdir(os.path.join(runs_dir, run)) for run in RUN.findall(text)}
    for sha in set(SHA.findall(RUN.sub(" ", text))):
        ids[sha] = subprocess.run(["git", "-C", repo, "cat-file", "-e", sha + "^{commit}"],
                                  capture_output=True).returncode == 0
    return ids


def trace(path, start="", end="~", repo=dr.REPO, runs_dir=RUNS):
    rows = dr.load(path)
    session = os.path.basename(path)[:-len(".jsonl")]

    def inside(ts):
        return bool(ts) and start <= ts <= end

    agents = [a for a in dr.build(path, session, models={}) + workflow_agents(path) if inside(a["dispatched_at"])]
    tokens = collections.defaultdict(collections.Counter)
    parent = dr.sub_usage([r for r in rows if inside(r.get("timestamp"))])["sub_usage"] or {}
    for usage in [parent] + [a.get("sub_usage") or {} for a in agents]:
        for model, kinds in usage.items():
            tokens[model].update(kinds)
    answers = [text for _, ts, name, _, _, text in results(rows) if name in ("Agent", "Task") and inside(ts)]
    answers += [dr.text_of((r.get("message") or {}).get("content")) for r in rows
                if r.get("type") == "user" and inside(r.get("timestamp"))
                and "<task-notification>" in dr.text_of((r.get("message") or {}).get("content"))]
    return {"agents": sorted(agents, key=lambda a: a["dispatched_at"]), "tokens": {m: dict(k) for m, k in tokens.items()},
            "no_usage": sum(1 for a in agents if not a.get("sub_usage")),
            "errors": [{"line": n, "at": ts, "tool": name} for n, ts, name, _, bad, _ in results(rows) if bad and inside(ts)],
            "named": named("\n".join(answers), repo, runs_dir)}


def minutes(a, b):
    s = dr.seconds_between(a, b)
    return "   ?" if s is None else f"{s / 60:4.0f}"


def render(title, t, start, end, steps=(), notes=()):
    out = [title, f"  {start[:16]} to {end[:16]} UTC, {minutes(start, end).strip()} min"] + [f"  note: {n}" for n in notes]
    if steps:
        out.append("\nSTAGES (minutes since the mark before it; a step marked late shows as long)")
        before = start
        for s in steps:
            out.append(f"  {minutes(before, s['at'])}  {s['number']:<5} {s['step']:<14} {s['status']}"
                       + ("  (several events were claimed: may belong to another)" if s["unsure"] else ""))
            before = s["at"]
    out.append(f"\nAGENTS ({len(t['agents'])})")
    for a in t["agents"]:
        d = a.get("duration_s")
        bad = "" if a["status"] == "completed" else f"  << {a['status']}" + (f": {a['error_class']}" if a["error_class"] else "")
        out.append(f"  {a['dispatched_at'][11:16]}  {'?' if d is None else round(d):>5} s  {a['agent'][:28]:<28} {a['description'][:40]}{bad}")
    out.append("\nTOKENS, this session and its agents")
    for model, k in sorted(t["tokens"].items()):
        out.append(f"  {model:<28} in {k.get('input', 0):>9,}  out {k.get('output', 0):>9,}  cache read {k.get('cache_read', 0):>12,}"
                   f"  cache write {k.get('cache_write_5m', 0) + k.get('cache_write_1h', 0):>10,}")
    if t["no_usage"]:
        out.append(f"  {t['no_usage']} agent(s) left no token record; they are not in these sums")
    by_tool = collections.Counter(e["tool"] for e in t["errors"])
    out.append(f"\nFAILED TOOL CALLS ({len(t['errors'])})  " + ", ".join(f"{k} {n}" for k, n in by_tool.most_common()))
    if t["errors"]:
        out.append("  at session file lines " + ", ".join(str(e["line"]) for e in t["errors"]))
    missing = sorted(i for i, ok in t["named"].items() if not ok)
    if t["named"]:
        out.append(f"\nIDS THE AGENTS NAMED  {len(t['named'])} commit or review ids, {len(missing)} not found here"
                   + (": " + ", ".join(missing) if missing else ""))
    return "\n".join(out)


def selftest():
    ok = True

    def check(name, got, want):
        nonlocal ok
        good = got == want
        ok = ok and good
        print(("ok  " if good else "FAIL"), name, "" if good else f"got {got!r}, want {want!r}")

    sid = "abcd1234-0000-0000-0000-000000000000"
    clock = iter(f"2027-01-01T10:{m:02d}:00.000Z" for m in range(60))
    rows = []

    def call(tool, command, answer, bad=False, **extra):
        i = f"t{len(rows)}"
        rows.append({"type": "assistant", "timestamp": next(clock), "message": {
            "id": f"m{i}", "model": "model-a", "usage": {"input_tokens": 10, "output_tokens": 1},
            "content": [{"type": "tool_use", "id": i, "name": tool, "input": {"command": command, **extra}}]}})
        rows.append({"type": "user", "timestamp": next(clock), "message": {
            "content": [{"type": "tool_result", "tool_use_id": i, "is_error": bad, "content": answer}]}})

    call("Bash", "ls", "before the run", bad=True)
    call("Bash", 'event-claim.py claim "$E"', "claimed demo-event for session abcd1234 (ttl 4h)")
    call("Bash", "cat old.log # claim", "claimed other-event for session ffff0000 (ttl 4h)")
    call("Bash", 'run_state.py mark "$E" resolve', "marked resolve (Step 1) done · resume point: transcript")
    call("Agent", "", "done at a1b2c3d, see review-20270101-101010-x", subagent_type="scout", description="look")
    call("WebFetch", "", "timeout", bad=True)
    call("Bash", 'run_state.py mark "$E" transcript', "marked transcript (Step 2) failed · resume point: transcript")
    call("Bash", "event-claim.py release", "released demo-event")
    call("Bash", "ls", "after the run", bad=True)
    call("Bash", "claim two", "claimed one for session abcd1234 (ttl 4h)\nclaimed two for session abcd1234 (ttl 4h)")
    call("Bash", "run_state.py mark", "marked resolve (Step 1) done")
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "p", sid + ".jsonl")
        flow = os.path.join(td, "p", sid, "subagents", "workflows", "wf_1")
        os.makedirs(flow)
        with open(path, "w") as fh:
            fh.write("\n".join(map(json.dumps, rows)).replace("claimed demo", "claimed demo") + "\nnot json\n")
        for a, model in (("a1", "model-b"), ("a2", "model-b")):
            json.dump({"agentType": "researcher", "description": a}, open(os.path.join(flow, f"agent-{a}.meta.json"), "w"))
            with open(os.path.join(flow, f"agent-{a}.jsonl"), "w") as fh:
                for s in ("05", "35"):
                    fh.write(json.dumps({"type": "assistant", "timestamp": f"2027-01-01T10:08:{s}.000Z", "message": {
                        "id": "x", "model": model, "usage": {"input_tokens": 5, "output_tokens": 2}}}) + "\n")
        with open(os.path.join(flow, "journal.jsonl"), "w") as fh:
            fh.write(json.dumps({"type": "result", "agentId": "a1"}) + "\n")
        open(os.path.join(td, "p", "quiet.jsonl"), "w").write("{}\n")
        runs = [r for r in runs_of(path)]
        run = runs[0]
        check("a claim printed from another session's log is not a run", [r["event"] for r in runs], ["demo-event", "one", "two"])
        check("the id names event, session and time", run["id"], "demo-event@abcd1234-20270101100300")
        check("steps keep their order and status", [(s["step"], s["status"]) for s in run["steps"]],
              [("resolve", "done"), ("transcript", "failed")])
        check("released run ends at its release", (run["released"], run["end"]), (True, "2027-01-01T10:15:00.000Z"))
        check("unreleased run says so and ends with the session", (runs[1]["released"], runs[1]["end"][:16]), (False, "2027-01-01T10:21"))
        check("overlapping claims name each other", (runs[1]["shared_with"], run["shared_with"]), (["two"], []))
        check("a step marked under two claims is flagged", runs[2]["steps"][0]["unsure"], True)
        t = trace(path, run["start"], run["end"], runs_dir=td)
        check("only failures inside the run count", [e["tool"] for e in t["errors"]], ["WebFetch"])
        check("a failure points at its line", rows[t["errors"][0]["line"] - 1]["message"]["content"][0]["content"], "timeout")
        check("session and workflow agents are both listed", sorted(a["agent"] for a in t["agents"]), ["researcher", "researcher", "scout"])
        check("a workflow agent without a result is not called complete",
              sorted(a["status"] for a in t["agents"] if a["agent"] == "researcher"), ["completed", "no result"])
        check("repeated lines of one message count once", t["tokens"]["model-b"]["input"], 10)
        check("parent tokens stop at the release", t["tokens"]["model-a"]["output"], 6)
        check("an agent with no token record is counted as missing", t["no_usage"], 1)
        check("ids that do not exist are reported", t["named"], {"a1b2c3d": False, "review-20270101-101010-x": False})
        check("all_runs skips files without a claim", len(all_runs(td)), 3)
        check("render works on a run with everything", "<< no result" in render("x", t, run["start"], run["end"], run["steps"]), True)
    head = subprocess.run(["git", "-C", dr.REPO, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    check("a real commit resolves", named(f"at {head[:9]}", dr.REPO), {head[:9]: True} if SHA.fullmatch(head[:9]) else {})
    check("links, uuids, agent ids, words and plain numbers are not commits",
          named("https://x.io/a1b2c3d a00a066f190e4a2f6 12345678 deadbeef 1b2c3d4e-0000-4000-8000-000000000000", dr.REPO), {})
    print("run_trace selftest:", "all pass" if ok else "FAILED")
    return 0 if ok else 1


def main(argv):
    if "--selftest" in argv:
        return selftest()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list").add_argument("--since", default="")
    sub.add_parser("show").add_argument("which")
    sub.add_parser("session").add_argument("which")
    a = ap.parse_args(argv)
    if a.cmd == "session":
        paths = glob.glob(os.path.join(PROJECTS, "*", glob.escape(a.which) + "*.jsonl"))
        if len(paths) != 1:
            print(f"{len(paths)} session files start with '{a.which}'", file=sys.stderr)
            return 1
        stamps = [r["timestamp"] for r in dr.load(paths[0]) if r.get("timestamp")]
        if not stamps:
            print("that session file has no dated records", file=sys.stderr)
            return 1
        print(render(f"session {os.path.basename(paths[0])[:-6]}", trace(paths[0]), min(stamps), max(stamps)))
        return 0
    runs = all_runs()
    if a.cmd == "list":
        for r in (r for r in runs if r["start"] >= a.since):
            print(f"{r['id']:<86} {minutes(r['start'], r['end'])} min  {len(r['steps']):>2} steps marked"
                  + ("" if r["released"] else "  never released"))
        return 0
    hits = [r for r in runs if r["id"] == a.which] or [r for r in runs if a.which.lower() in r["event"].lower()]
    if not hits:
        print(f"no run matches '{a.which}'; try `run_trace.py list`", file=sys.stderr)
        return 1
    for r in hits:
        notes = [] if r["released"] else ["the claim was never released, so this runs to the end of the session"]
        if r["shared_with"]:
            notes.append("other events were claimed at the same time, so agents, tokens and failures below may be theirs: "
                         + ", ".join(r["shared_with"]))
        if not r["steps"]:
            notes.append("no steps were marked (only /post-event-content marks steps)")
        print(render(f"RUN {r['id']}", trace(r["path"], r["start"], r["end"]), r["start"], r["end"], r["steps"], notes) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
