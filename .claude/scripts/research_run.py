#!/usr/bin/env python3
"""research_run: find a finished /event-deep-research fan-out after its session died, and check a run's files at close
(YED-689, proposal 4).

Claude Code already saves every workflow run to ~/.claude/projects/<project>/<session>/workflows/wf_<id>.json, result
included. Until 1 Jan 2027 the result did not name its event, so 13 of 17 saved fan-outs could not be matched to one
and a second session saw only "held". The workflow now returns `event`; this script finds the run by it.

  research_run.py save  "<event name>" --date YYYY-MM-DD [--run wf_<id>]
      Copy a completed fan-out for this event into .claude/.state/research/<slug>.fanout/ (gitignored): scan_head.md,
      evidence_set.md, specialist_returns.md, audit.json, inputs.json (the invite, triage plan and entity lists it
      ran on) and run.json. Right after a run, pass --run with the run id the Workflow tool printed. Without --run it
      takes the newest run whose name AND date match, so last month's edition of a series is never picked up.
      Exit 0 saved, 3 no such run (recent runs are listed), 2 bad input or the named run is another event's.
  research_run.py check "<event name>"
      Read-only list of what the run left on this machine: OK / MISSING / WRONG / UNCHECKED per item. Exit 0 all OK,
      4 otherwise. Run it after releasing the claim. It proves files exist and agree with each other. It cannot see
      Notion, HubSpot or the graph: Step 6.5 does.
  research_run.py --selftest
Stdlib only; no network.
"""
from __future__ import annotations

import collections
import glob
import importlib.util
import json
import os
import re
import shutil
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
LEDGER_HEAD = re.compile(r"^##### Evidence Ledger — (.+?)\s*$")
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


def event_of(run: dict) -> tuple[str, str]:
    """(name, date) from the result (since 1 Jan 2027), else from the saved args (some older runs), else ('', '')."""
    for src in (run.get("result"), run.get("args")):
        ev = src.get("event") if isinstance(src, dict) else None
        if isinstance(ev, dict) and ev.get("name"):
            return str(ev["name"]), str(ev.get("date") or "")
    return "", ""


def completed(projects: str, run_id: str | None = None) -> list[tuple[str, dict]]:
    """Completed fan-outs, newest first by the run's own finish time (file times change when a folder is copied)."""
    out = []
    for p in glob.glob(os.path.join(projects, "*", "*", "workflows", f"{run_id or 'wf_*'}.json")):
        run = load(p)
        result = (run or {}).get("result")
        if run and run.get("workflowName") == WORKFLOW and run.get("status") == "completed" \
                and isinstance(result, dict) and all(isinstance(result.get(k), str) for k in PARTS):
            out.append((p, run))
    return sorted(out, key=lambda x: str(x[1].get("timestamp") or ""), reverse=True)


def same_event(run: dict, slug: str, date: str) -> bool:
    name, when = event_of(run)
    return bool(name) and event_slug(name) == slug and when == date


def save(event: str, date: str, run_id: str | None, projects: str, state: str) -> int:
    slug = event_slug(event)
    if not slug or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        print("research_run: needs an event name with letters or digits, and --date YYYY-MM-DD", file=sys.stderr)
        return 2
    runs = completed(projects, run_id)
    hits = runs if run_id else [r for r in runs if same_event(r[1], slug, date)]
    if not hits:
        print(f"research_run: no completed fan-out for '{slug}' on {date}" + (f" with id {run_id}" if run_id else ""))
        for _, r in completed(projects)[:5]:
            name, when = event_of(r)
            print(f"  recent: {r.get('runId')} finished {str(r.get('timestamp'))[:16]} · {name or 'event not recorded'} {when}")
        return 3
    path, run = hits[0]
    name, when = event_of(run)
    if name and not same_event(run, slug, date):
        print(f"research_run: {run_id} is a run for '{name}' on {when or 'no date'}, not '{event}' on {date}", file=sys.stderr)
        return 2
    result = run["result"]
    files = {fname: result[key].rstrip() + "\n" for key, fname in PARTS.items()}
    files["audit.json"] = json.dumps(result.get("audit"), indent=1, ensure_ascii=False)
    files["inputs.json"] = json.dumps(result.get("inputs"), indent=1, ensure_ascii=False)
    files["run.json"] = json.dumps({"event": event, "date": date, "run_id": run.get("runId"), "source": path,
                                    "finished": run.get("timestamp"), "names_its_event": bool(name)}, indent=1)
    out = os.path.join(state, "research", f"{slug}.fanout")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    tmp = tempfile.mkdtemp(prefix=f".{slug}.", dir=os.path.dirname(out))   # all files or none: never a mixed folder
    try:
        for fname, text in files.items():
            with open(os.path.join(tmp, fname), "w", encoding="utf-8") as f:
                f.write(text)
        if os.path.isdir(out):
            shutil.rmtree(out)
        os.rename(tmp, out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"saved {run.get('runId')} (finished {run.get('timestamp')}) to {slug}.fanout/: "
          f"{sum(ledger(result['evidence_set']).values())} ledger rows"
          + ("" if name else "; this run does not name its event, so check it is the right one"))
    return 0


def ledger(text: str) -> collections.Counter:
    """Rows per (entity, url). Step 3.5 rewrites claim text and quotes, never these two. A row outside an
    `##### Evidence Ledger — <Entity>` heading does not count: the graph step cannot read it."""
    out: collections.Counter = collections.Counter()
    entity = None
    for line in text.splitlines():
        head = LEDGER_HEAD.match(line)
        if head:
            entity = head.group(1)
        elif line.startswith("#"):
            entity = None
        elif entity and line.startswith("- claim:"):
            url = re.search(r"\| url:\s*(.*?)\s*(?:\||$)", line)
            out[(entity, url.group(1) if url else "")] += 1
    return out


def section(text: str, title: str) -> list[str]:
    """Non-blank lines under `## <title>`, up to the next `## `."""
    lines, on = [], False
    for line in text.splitlines():
        if line.startswith("## "):
            on = line.strip() == f"## {title}"
        elif on and line.strip():
            lines.append(line.strip())
    return lines


def claim_state(event: str) -> str:
    spec = importlib.util.spec_from_file_location("event_claim", os.path.join(ROOT, ".claude", "hooks", "event-claim.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.status(event, mod.DEFAULT_TTL_HOURS)[0]


def check(event: str, state: str, claim=claim_state) -> list[tuple[str, str, str]]:
    """[(item, OK|MISSING|WRONG|UNCHECKED, detail)]"""
    slug = event_slug(event)
    res = os.path.join(state, "research")
    out = os.path.join(res, f"{slug}.fanout")
    rows = []

    def add(item: str, ok: bool, detail: str, bad: str = "WRONG") -> bool:
        rows.append((item, "OK" if ok else bad, detail))
        return ok

    absent = [f for f in (*PARTS.values(), "audit.json", "inputs.json", "run.json") if not os.path.isfile(os.path.join(out, f))]
    saved = add("fan-out saved", not absent, f"{slug}.fanout/" + (f" lacks {', '.join(absent)} (run `save`)" if absent else ""), "MISSING")
    raw_ev = (read(os.path.join(out, "evidence_set.md")) or "") if saved else ""
    raw_head = (read(os.path.join(out, "scan_head.md")) or "") if saved else ""

    ev = read(os.path.join(res, f"{slug}.evidence.md"))
    if add("evidence file", ev is not None, f"{slug}.evidence.md (Step 3.5)", "MISSING"):
        lines = ev.splitlines()
        gone = [s for s in SECTIONS if lines.count(f"### {s}") != 1]
        add("evidence sections", not gone, "all five once" if not gone else f"not there exactly once: {', '.join(gone)}")
        have, want = ledger(ev), ledger(raw_ev)
        lost = want - have
        if not saved:
            add("ledger rows", False, f"{sum(have.values())} rows, nothing to compare with", "UNCHECKED")
        else:
            add("ledger rows", bool(have) and not lost, f"{sum(have.values())} in the file, {sum(want.values())} in the fan-out"
                + (f"; {sum(lost.values())} lost, first: {next(iter(lost))[0]}" if lost else ""))
    head = read(os.path.join(res, f"{slug}.scan-head.md"))
    if add("approved Scan head", head is not None, f"{slug}.scan-head.md (Step 6.1)", "MISSING"):
        want_lines = section(raw_head, "Prior contact")
        dropped = [x for x in want_lines if x not in section(head, "Prior contact")]
        if not saved:
            add("Prior contact kept", False, "nothing to compare with", "UNCHECKED")
        else:
            add("Prior contact kept", not dropped, f"{len(want_lines)} lines from the mail lookup, {len(dropped)} dropped")
    man = load(os.path.join(res, f"{slug}.manifest.json"))
    if add("graph manifest", man is not None, f"{slug}.manifest.json (Step 4.2a)", "MISSING"):
        got = man.get("event") if isinstance(man.get("event"), dict) else {}
        add("manifest event", event_slug(got.get("title")) == slug and bool(got.get("notion_page_id")),
            f"title '{got.get('title')}', page id {'set' if got.get('notion_page_id') else 'missing'}")
    add("watch card", os.path.exists(os.path.join(state, "inbox", f"{slug}.watch.json")),
        f"{slug}.watch.json (Step 6.1; missing is expected only when the start time is unknown)", "MISSING")
    st = claim(event)
    add("event claim", st == "free", {"held": "another session holds this event", "mine": "still held by this session: release it",
                                      "stale": "never released: release it", "free": "released"}.get(st, st))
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
    ev, day = "Fixture Night: Agents & Tools", "2027-01-14"
    slug = event_slug(ev)
    row = "- claim: fact {0} | tier: web-verified | source: s | url: https://example.com/{0} | date: 2026-12-01"
    evidence = "## Evidence Set\n" + "\n".join(f"### {s}\n##### Evidence Ledger — E{i}\n{row.format(i)}" for i, s in enumerate(SECTIONS))
    contact = "\n\n## Prior contact\n⚠️ The mail lookup was incomplete.\n- Person · A: warm\n- Person · B: dormant"
    with tempfile.TemporaryDirectory() as d:
        proj, state = os.path.join(d, "projects"), os.path.join(d, "state")
        res, out = os.path.join(state, "research"), os.path.join(state, "research", f"{slug}.fanout")

        def put(path: str, text: str) -> None:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)

        def run(rid: str, stamp: str, name: str | None = ev, date: str = day, status: str = "completed", wf: str = WORKFLOW) -> None:
            result = {"scan_head": rid + contact, "evidence_set": evidence, "specialist_returns": "r", "audit": {}, "inputs": {"triage_plan": rid}}
            if name:
                result["event"] = {"name": name, "date": date}
            put(os.path.join(proj, "p", "s", "workflows", f"{rid}.json"), json.dumps(
                {"runId": rid, "workflowName": wf, "status": status, "result": result, "timestamp": stamp}))

        def got() -> str:
            return (read(os.path.join(out, "scan_head.md")) or "").split("\n")[0]

        def go(rid: str | None = None, name: str = ev, date: str = day) -> int:
            return save(name, date, rid, proj, state)

        results.append(("no run: exit 3, nothing written", go() == 3 and not os.path.exists(out)))
        run("wf_new", "2027-01-10T09")
        run("wf_old", "2027-01-09T09")          # old file written last: file time misleads
        run("wf_series", "2027-01-11T09", date="2027-02-11")
        run("wf_failed", "2027-01-12T09", status="failed")
        run("wf_other", "2027-01-12T10", name="Another Event")
        run("wf_else", "2027-01-12T11", wf="ledger-extract")
        run("wf_anon", "2027-01-12T12", name=None)
        results.append(("newest completed run with this name and date", go() == 0 and got() == "wf_new"))
        results.append(("the inputs it ran on are saved", "wf_new" in (read(os.path.join(out, "inputs.json")) or "")))
        results.append(("the evidence is copied unchanged", read(os.path.join(out, "evidence_set.md")) == evidence + "\n"))
        results.append(("--run takes exactly that run", go("wf_old") == 0 and got() == "wf_old"))
        results.append(("--run refuses another event, and another date of this one",
                        go("wf_other") == 2 and go("wf_series") == 2 and got() == "wf_old"))
        results.append(("--run takes a run that names no event", go("wf_anon") == 0 and got() == "wf_anon"))
        results.append(("a name with no slug never matches an unnamed run", go(name="東京 !!!") == 2 and go(name="!!!") == 2
                        and os.listdir(res) == [f"{slug}.fanout"]))
        results.append(("a bad date is refused", go(date="Jan 14") == 2))
        go()

        def bad(c=lambda e: "free") -> dict:
            return {r[0]: r[1] for r in check(ev, state, c) if r[1] != "OK"}

        results.append(("every missing file is listed", set(bad()) == {"evidence file", "approved Scan head", "graph manifest", "watch card"}))
        evp, hp, mp = (os.path.join(res, slug + x) for x in (".evidence.md", ".scan-head.md", ".manifest.json"))
        put(evp, evidence.replace("fact 2", "fact two, rewritten by Step 3.5"))
        put(hp, "edited head" + contact + "\n\n## Other\nx")
        put(mp, json.dumps({"event": {"title": ev, "notion_page_id": "abc"}}))
        put(os.path.join(state, "inbox", f"{slug}.watch.json"), "{}")
        results.append(("a complete run passes, rewritten claim text included", bad() == {} and report(ev, check(ev, state, lambda e: "free")) == 0))
        results.append(("a claim not released is reported", all(set(bad(lambda e, s=s: s)) == {"event claim"} for s in ("mine", "held", "stale"))))
        put(evp, evidence.replace(row.format(3), row.format(1)))
        results.append(("a source swapped for a duplicate is caught at the same row count", set(bad()) == {"ledger rows"}))
        put(evp, evidence.replace("##### Evidence Ledger — E3\n", ""))
        results.append(("a lost ledger heading is caught", set(bad()) == {"ledger rows"}))
        put(evp, evidence.replace("### People", "### People (notes)"))
        results.append(("a drifted section heading is caught in the staged file", "evidence sections" in bad()))
        put(evp, evidence)
        for label, text in (("the warning", "⚠️ The mail lookup was incomplete.\n"), ("one person", "- Person · B: dormant")):
            put(hp, ("head" + contact).replace(text, ""))
            results.append((f"Prior contact without {label} is caught", set(bad()) == {"Prior contact kept"}))
        put(hp, "head" + contact)
        put(mp, json.dumps({"event": {"title": "Another Event"}}))
        results.append(("a manifest for another event is caught", set(bad()) == {"manifest event"}))
        os.remove(os.path.join(out, "run.json"))
        b = bad()
        results.append(("with no whole saved copy, comparisons say UNCHECKED, not OK", b.get("fan-out saved") == "MISSING"
                        and b.get("ledger rows") == b.get("Prior contact kept") == "UNCHECKED"))
    for name, ok in results:
        if not ok:
            print(f"FAIL {name}")
    passed = sum(ok for _, ok in results)
    print(f"selftest: {passed}/{len(results)} passed")
    return 0 if passed == len(results) else 1


def main(argv: list[str]) -> int:
    if argv[:1] == ["--selftest"]:
        return selftest()
    if len(argv) == 2 and argv[0] == "check" and event_slug(argv[1]):
        return report(argv[1], check(argv[1], STATE))
    opts = dict(zip(argv[2::2], argv[3::2]))
    if len(argv) in (4, 6) and argv[0] == "save" and "--date" in opts and set(opts) <= {"--date", "--run"} \
            and re.fullmatch(r"wf_[a-z0-9-]+", opts.get("--run", "wf_x")):
        return save(argv[1], opts["--date"], opts.get("--run"), PROJECTS, STATE)
    print('usage: research_run.py save "<event name>" --date YYYY-MM-DD [--run wf_<id>] | check "<event name>" | --selftest',
          file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
