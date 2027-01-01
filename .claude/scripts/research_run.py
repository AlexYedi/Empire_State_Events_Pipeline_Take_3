#!/usr/bin/env python3
"""research_run: find a finished /event-deep-research fan-out after its session died, and check a run's files at close
(YED-689, proposal 4).

Claude Code already saves every workflow run to ~/.claude/projects/<project>/<session>/workflows/wf_<id>.json, result
included. Until 1 Jan 2027 the result did not name its event, so 13 of 17 saved fan-outs could not be matched to one
and a second session saw only "held". The workflow now returns `event`; this script finds the run by it.

  research_run.py save  "<event name>" [--run wf_<id>]
      Copy the newest completed fan-out for this event into .claude/.state/research/<slug>.fanout/ (gitignored):
      scan_head.md, evidence_set.md, specialist_returns.md, audit.json, run.json. --run picks one by id (older runs
      that do not name their event). Exit 0 saved, 3 no such run, 2 bad input. Safe to repeat.
  research_run.py check "<event name>"
      Read-only list of what the run left on this machine, OK / MISSING / WRONG per item. Exit 0 all OK, 4 otherwise.
      It proves files exist and agree with each other. It cannot see Notion, HubSpot or the graph: Step 6.5 does.
  research_run.py --selftest
Stdlib only; no network.
"""
from __future__ import annotations

import glob
import importlib.util
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
from event_slug import event_slug  # noqa: E402

WORKFLOW = "event-research-fanout"
PROJECTS = os.path.expanduser("~/.claude/projects")
STATE = os.path.join(ROOT, ".claude", ".state")
SECTIONS = ["The Frame", "Primer / Landscape", "Companies", "People", "Cross-Event Threads"]
PARTS = {"scan_head": "scan_head.md", "evidence_set": "evidence_set.md", "specialist_returns": "specialist_returns.md"}


def read(path: str) -> str | None:
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def load(path: str) -> dict | None:
    try:
        d = json.loads(read(path) or "")
    except ValueError:
        return None
    return d if isinstance(d, dict) else None


def event_of(run: dict) -> str:
    """The event name from the result (since 1 Jan 2027), else from the saved args (some older runs)."""
    for src in (run.get("result"), run.get("args")):
        ev = src.get("event") if isinstance(src, dict) else None
        if isinstance(ev, dict) and ev.get("name"):
            return str(ev["name"])
    return ""


def find(slug: str, run_id: str | None, projects: str) -> tuple[str, dict] | None:
    """Newest completed fan-out for the event, or the run with this id."""
    paths = glob.glob(os.path.join(projects, "*", "*", "workflows", f"{run_id or 'wf_*'}.json"))
    for p in sorted(paths, key=os.path.getmtime, reverse=True):
        run = load(p)
        if not run or run.get("workflowName") != WORKFLOW or run.get("status") != "completed":
            continue
        result = run.get("result")
        if not isinstance(result, dict) or not all(isinstance(result.get(k), str) for k in PARTS):
            continue
        if run_id or event_slug(event_of(run)) == slug:
            return p, run
    return None


def save(event: str, run_id: str | None, projects: str, state: str) -> int:
    slug = event_slug(event)
    hit = find(slug, run_id, projects)
    if not hit:
        print(f"research_run: no completed fan-out for '{slug}' on this machine"
              + (f" with id {run_id}" if run_id else "; an older run may not name its event (try --run wf_<id>)"))
        return 3
    path, run = hit
    named = event_of(run)
    if named and event_slug(named) != slug:
        print(f"research_run: {run_id} is a run for '{named}', not '{event}'")
        return 2
    out = os.path.join(state, "research", f"{slug}.fanout")
    os.makedirs(out, exist_ok=True)
    for key, name in PARTS.items():
        with open(os.path.join(out, name), "w", encoding="utf-8") as f:
            f.write(run["result"][key].rstrip() + "\n")
    with open(os.path.join(out, "audit.json"), "w", encoding="utf-8") as f:
        json.dump(run["result"].get("audit"), f, indent=1, ensure_ascii=False)
    meta = {"event": event, "run_id": run.get("runId"), "finished": run.get("timestamp"), "source": path,
            "event_in_run": named or None}
    with open(os.path.join(out, "run.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=1)
    rows = run["result"]["evidence_set"].count("- claim:")
    print(f"saved {meta['run_id']} (finished {meta['finished']}) to {os.path.relpath(out, ROOT)}: {rows} ledger rows"
          + ("" if named else "; the run does not name its event, so check it is the right one"))
    return 0


def claim_state(event: str) -> str:
    spec = importlib.util.spec_from_file_location("event_claim", os.path.join(ROOT, ".claude", "hooks", "event-claim.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.status(event, mod.DEFAULT_TTL_HOURS)[0]


def check(event: str, state: str, claim=claim_state) -> list[tuple[str, str, str]]:
    """[(item, OK|MISSING|WRONG, detail)]"""
    slug = event_slug(event)
    res = os.path.join(state, "research")
    rows = []

    def add(item: str, ok: bool, detail: str, bad: str = "WRONG") -> bool:
        rows.append((item, "OK" if ok else bad, detail))
        return ok

    raw_head = read(os.path.join(res, f"{slug}.fanout", "scan_head.md"))
    raw_ev = read(os.path.join(res, f"{slug}.fanout", "evidence_set.md"))
    if add("fan-out saved", bool(raw_head and raw_ev), f"{slug}.fanout/ (run `save`)", "MISSING"):
        lines = raw_ev.splitlines()
        gone = [s for s in SECTIONS if lines.count(f"### {s}") != 1]
        add("evidence sections", not gone, "all five once" if not gone else f"not there exactly once: {', '.join(gone)}")
    ev = read(os.path.join(res, f"{slug}.evidence.md"))
    if add("evidence file", ev is not None, f"{slug}.evidence.md (Step 4.2a)", "MISSING"):
        n, raw_n = ev.count("- claim:"), (raw_ev or "").count("- claim:")
        add("ledger rows", n > 0 and n >= raw_n, f"{n} in the file, {raw_n} in the fan-out")
    head = read(os.path.join(res, f"{slug}.scan-head.md"))
    if add("approved Scan head", head is not None, f"{slug}.scan-head.md (Step 6.1)", "MISSING"):
        want = "## Prior contact" in (raw_head or "")
        add("Prior contact kept", not want or "## Prior contact" in head,
            "nothing to keep" if not want else "the fan-out wrote this section; the approved head must carry it")
    man = load(os.path.join(res, f"{slug}.manifest.json"))
    if add("graph manifest", man is not None, f"{slug}.manifest.json (Step 4.2a)", "MISSING"):
        got = man.get("event") if isinstance(man.get("event"), dict) else {}
        add("manifest event", event_slug(got.get("title")) == slug and bool(got.get("notion_page_id")),
            f"title '{got.get('title')}', page id {'set' if got.get('notion_page_id') else 'missing'}")
    add("watch card", os.path.exists(os.path.join(state, "inbox", f"{slug}.watch.json")),
        f"{slug}.watch.json (Step 6.1; expected to be missing only when the start time is unknown)", "MISSING")
    st = claim(event)
    add("event claim", st != "held", {"held": "another session holds this event", "mine": "held by this session: release it"}.get(st, st))
    return rows


def report(event: str, rows: list[tuple[str, str, str]]) -> int:
    for item, status, detail in rows:
        print(f"  {status:<8} {item:<20} {detail}")
    bad = sum(1 for r in rows if r[1] != "OK")
    print(f"research run '{event_slug(event)}': " + (f"INCOMPLETE ({bad})" if bad else "files complete")
          + ". Notion markers and the graph are checked at Step 6.5.")
    return 4 if bad else 0


def selftest() -> int:
    results = []
    ev = "Fixture Night: Agents & Tools"
    slug = event_slug(ev)
    evidence = "## Evidence Set\n" + "\n".join(f"### {s}\n- claim: x{i}" for i, s in enumerate(SECTIONS))
    with tempfile.TemporaryDirectory() as d:
        proj, state = os.path.join(d, "projects"), os.path.join(d, "state")

        def put(path: str, text: str) -> None:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)

        def run(rid: str, age: int, name: str | None = ev, status: str = "completed", wf: str = WORKFLOW, head: str = "h") -> None:
            p = os.path.join(proj, "p", "s", "workflows", f"{rid}.json")
            result = {"scan_head": head, "evidence_set": evidence, "specialist_returns": "r", "audit": {"n": 1}}
            if name:
                result["event"] = {"name": name}
            put(p, json.dumps({"runId": rid, "workflowName": wf, "status": status, "result": result, "timestamp": "t"}))
            os.utime(p, (10_000 - age, 10_000 - age))

        out = os.path.join(state, "research", f"{slug}.fanout")
        results.append(("no run: exit 3, nothing written", save(ev, None, proj, state) == 3 and not os.path.exists(out)))
        run("wf_old", 50, head="old")
        run("wf_new", 40, head="new\n\n## Prior contact\n- Person · A: warm")
        run("wf_failed", 30, status="failed", head="failed")
        run("wf_other", 20, name="Another Event", head="other")
        run("wf_else", 10, wf="ledger-extract", head="else")
        run("wf_anon", 5, name=None, head="anon")
        results.append(("newest completed run for this event", save(ev, None, proj, state) == 0
                        and (read(os.path.join(out, "scan_head.md")) or "").startswith("new")))
        results.append(("the text is copied unchanged", read(os.path.join(out, "evidence_set.md")) == evidence + "\n"))
        results.append(("--run refuses another event's run", save(ev, "wf_other", proj, state) == 2
                        and (read(os.path.join(out, "scan_head.md")) or "").startswith("new")))
        results.append(("--run takes a run that names no event", save(ev, "wf_anon", proj, state) == 0
                        and read(os.path.join(out, "scan_head.md")) == "anon\n"))
        save(ev, None, proj, state)

        def bad(c=lambda e: "free") -> set:
            return {r[0] for r in check(ev, state, c) if r[1] != "OK"}

        results.append(("check lists every missing file", bad() == {"evidence file", "approved Scan head", "graph manifest", "watch card"}))
        res = os.path.join(state, "research")
        put(os.path.join(res, f"{slug}.evidence.md"), evidence)
        put(os.path.join(res, f"{slug}.scan-head.md"), "new\n\n## Prior contact\n- Person · A: warm")
        put(os.path.join(res, f"{slug}.manifest.json"), json.dumps({"event": {"title": ev, "notion_page_id": "abc"}}))
        put(os.path.join(state, "inbox", f"{slug}.watch.json"), "{}")
        results.append(("a complete run passes", bad() == set() and report(ev, check(ev, state, lambda e: "free")) == 0))
        results.append(("another session's claim is reported", bad(lambda e: "held") == {"event claim"}))
        put(os.path.join(res, f"{slug}.evidence.md"), evidence.replace("- claim: x3", ""))
        put(os.path.join(res, f"{slug}.scan-head.md"), "new")
        put(os.path.join(res, f"{slug}.manifest.json"), json.dumps({"event": {"title": "Another Event"}}))
        results.append(("lost rows, a dropped Prior contact and a wrong manifest are caught",
                        bad() == {"ledger rows", "Prior contact kept", "manifest event"}))
        put(os.path.join(out, "evidence_set.md"), evidence.replace("### People", "### People (notes)"))
        results.append(("a drifted section heading is caught", "evidence sections" in bad()))
    for name, ok in results:
        if not ok:
            print(f"FAIL {name}")
    passed = sum(ok for _, ok in results)
    print(f"selftest: {passed}/{len(results)} passed")
    return 0 if passed == len(results) else 1


def main(argv: list[str]) -> int:
    if argv[:1] == ["--selftest"]:
        return selftest()
    if len(argv) >= 2 and argv[1].strip():
        if argv[0] == "check" and len(argv) == 2:
            return report(argv[1], check(argv[1], STATE))
        if argv[0] == "save" and (len(argv) == 2 or (len(argv) == 4 and argv[2] == "--run" and argv[3].startswith("wf_"))):
            return save(argv[1], argv[3] if len(argv) == 4 else None, PROJECTS, STATE)
    print("usage: research_run.py save \"<event name>\" [--run wf_<id>] | check \"<event name>\" | --selftest", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
