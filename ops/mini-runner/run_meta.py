#!/usr/bin/env python3
"""Record which model each headless `claude -p` run used and what it cost (YED-700).

  run_meta.py JOB RUN FILE [FILE ...]   append one JSON row per output file
  run_meta.py --selftest                (or `selftest`)

FILE is what `claude -p` wrote: one `--output-format json` object, or stream-json lines whose last "result" event holds
the totals. Rows go to .claude/.state/telemetry/model-runs/<YYYY-MM>.jsonl (gitignored; MODEL_RUNS_DIR overrides it).
Metadata only: no result text, no message content. `total_cost_usd` is the CLI's list-price estimate, not a bill.
A missing, empty or unfinished file still gets a row, with `error`. Telemetry problems never fail a job: once it has a
job and a run label, it exits 0. Stdlib only.
"""
import datetime as dt
import json
import os
import re
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
TOKENS = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")


def events(text):
    try:
        whole = json.loads(text)
        found = whole if isinstance(whole, list) else [whole]
    except ValueError:
        found = []
        for line in text.splitlines():
            try:
                found.append(json.loads(line))
            except ValueError:      # a run that was stopped can leave half a line
                continue
    return [e for e in found if isinstance(e, dict)]


def read_meta(path):
    """The metadata fields of one output file. Errors are named by type only: a message could quote the file."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            text = handle.read()
        if not text.strip():
            return {"error": "empty file"}
        evs = events(text)
        init = next((e for e in evs if e.get("type") == "system" and e.get("subtype") == "init"), {})
        end = next((e for e in reversed(evs) if e.get("type") == "result"), None)
        meta = {"models": sorted((end or {}).get("modelUsage") or {}) or [m for m in [init.get("model")] if m]}
        if end is None:
            return {**meta, "error": "no result event"}
        usage = end.get("usage") or {}
        meta.update({k: end.get(k) for k in ("total_cost_usd", "num_turns", "duration_ms", "subtype", "is_error")})
        meta.update({k: usage[k] for k in TOKENS if k in usage})
        return meta
    except Exception as err:
        return {"error": type(err).__name__}


def record(job, run, files):
    now = dt.datetime.now(dt.timezone.utc)
    rows = [{"ts": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "job": job, "run": run,
             "step": re.sub(r"(\.stream|\.envelope)?\.jsonl?$", "", os.path.basename(f)),
             "cost_basis": "CLI list-price estimate, not a bill", **read_meta(f)} for f in files]
    if not rows:
        return
    try:
        out = os.environ.get("MODEL_RUNS_DIR") or os.path.join(ROOT, ".claude", ".state", "telemetry", "model-runs")
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, f"{now:%Y-%m}.jsonl"), "a", encoding="utf-8") as handle:
            handle.write("".join(json.dumps(r) + "\n" for r in rows))
    except OSError as err:
        print(f"   model runs NOT recorded ({type(err).__name__})")
        return
    bad = sum("error" in r for r in rows)
    cost = sum(r.get("total_cost_usd") or 0 for r in rows)
    print(f"   model runs: {len(rows)} recorded, est ${cost:.2f} (list price)" + (f", {bad} without totals" if bad else ""))


def selftest():
    import contextlib
    import io
    end = {"type": "result", "subtype": "success", "is_error": False, "num_turns": 3, "duration_ms": 1200,
           "total_cost_usd": 0.25, "result": "SECRET", "usage": {"input_tokens": 5, "output_tokens": 7},
           "modelUsage": {"claude-b-2": {"costUSD": 0.2}, "claude-a-1": {"costUSD": 0.05}}}
    init = {"type": "system", "subtype": "init", "model": "claude-init-1"}
    said = {"type": "assistant", "message": {"content": [{"type": "text", "text": "SECRET"}]}}
    lines = lambda *evs: "\n".join(json.dumps(e) for e in evs)
    cases = {"reader-0.json": json.dumps(end), "triage.stream.jsonl": lines(init, said, {**end, "num_turns": 1}, end),
             "no-usage.stream.jsonl": lines(init, {**end, "modelUsage": {}}), "ai.envelope.json": "",
             "cut.stream.jsonl": lines(init, said) + '\n{"type": "res', "text.json": "SECRET not json",
             "odd.json": json.dumps({**end, "modelUsage": 5})}
    saved = os.environ.get("MODEL_RUNS_DIR")
    with tempfile.TemporaryDirectory() as tmp:
        for name, text in cases.items():
            with open(os.path.join(tmp, name), "w") as handle:
                handle.write(text)
        os.environ["MODEL_RUNS_DIR"] = os.path.join(tmp, "out")
        said_out = io.StringIO()
        try:
            with contextlib.redirect_stdout(said_out):
                code = main(["job", "run-1", *(os.path.join(tmp, n) for n in cases), os.path.join(tmp, "gone.json")])
                none = main(["job", "run-2"])
                os.environ["MODEL_RUNS_DIR"] = os.path.join(tmp, "text.json", "x")      # cannot be created
                blocked = main(["job", "run-3", os.path.join(tmp, "reader-0.json")])
        finally:
            os.environ.pop("MODEL_RUNS_DIR")
            if saved is not None:
                os.environ["MODEL_RUNS_DIR"] = saved
        files = os.listdir(os.path.join(tmp, "out"))
        with open(os.path.join(tmp, "out", files[0])) as handle:
            raw = handle.read()
    rows = [json.loads(line) for line in raw.splitlines()]
    by = {r["step"]: r for r in rows}
    checks = [
        ("one row per file, one monthly file, exit 0", (len(rows), len(files), code) == (len(cases) + 1, 1, 0)),
        ("json object: exact models, cost, tokens", by["reader-0"]["models"] == ["claude-a-1", "claude-b-2"]
         and by["reader-0"]["total_cost_usd"] == 0.25 and by["reader-0"]["output_tokens"] == 7),
        ("stream: the last result event wins", by["triage"]["num_turns"] == 3 and by["triage"]["subtype"] == "success"),
        ("no modelUsage: the init event's model", by["no-usage"]["models"] == ["claude-init-1"]),
        ("stopped run: model kept, error set", by["cut"]["models"] == ["claude-init-1"]
         and by["cut"]["error"] == "no result event"),
        ("empty, missing, non-JSON and odd files give an error row", by["ai"]["error"] == "empty file"
         and by["gone"]["error"] == "FileNotFoundError" and "error" in by["text"] and "error" in by["odd"]),
        ("no message or result text in rows or log", "SECRET" not in raw + said_out.getvalue()),
        ("no files, or an unwritable folder, still exits 0", (none, blocked) == (0, 0)
         and "NOT recorded" in said_out.getvalue()),
    ]
    for name, passed in checks:
        print(("PASS " if passed else "FAIL ") + name)
    return 0 if all(passed for _, passed in checks) else 1


def main(argv):
    if argv in (["--selftest"], ["selftest"]):
        return selftest()
    if len(argv) < 2:
        print("usage: run_meta.py JOB RUN FILE [FILE ...]", file=sys.stderr)
        return 2
    record(argv[0], argv[1], argv[2:])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
