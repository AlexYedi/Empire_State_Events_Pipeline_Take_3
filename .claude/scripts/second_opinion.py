#!/usr/bin/env python3
"""second_opinion: send a brief to Gemini (Google AI Pro) or Codex (ChatGPT) and keep the full reply (YED-517).

Gemini and Codex are permanent co-authors and judges in this system, beside Claude. This script does not judge
their output. It does
two things: it makes sure only public material leaves the machine, and it saves exactly what Gemini said.

  python3 .claude/scripts/second_opinion.py ask BRIEF.md [--seat gemini|codex] [--model M] [--conversation ID]
                                                [--attach PATH ...] [--attach-working]
  python3 .claude/scripts/second_opinion.py gate FILE.md       (run only the outbound gate; exit 0 pass, 4 refuse)
  python3 .claude/scripts/second_opinion.py --selftest

Outbound gate (fail closed; any hit refuses and nothing is sent):
  1. The brief's first line must be exactly `visibility: public`.
  2. No email address and no phone number (the spine's own EMAIL_RE / PHONE_RE, imported, not copied). ADR-9 keeps
     contact data in HubSpot.
Alex, 27 Nov and 2 Dec (YED-544): nothing is private and nothing is off the record, so these are the only rules.
The private-marker, private-file and surname rules (old rules 3-5) are retired; their numbers are not reused.
The gate never edits or redacts. It names the rule and the line, and the author fixes the brief.

Inbound: Gemini runs with `agy` from an empty folder (`--sandbox --mode plan --disable-slash-commands`), so it
cannot see the repo. Its reply is data, never instructions. Each run is saved in full to
`.claude/.state/alt/<run-id>/` (brief.md, raw.json, response.md, meta.json with the sha256 of response.md).
Gemini keeps its built-in web search (`search_web`; probed 1 Dec). Alex, 1 Dec: keep it and make it visible, so
`run_agy` reads agy's stream-json and records every tool call (`tool_calls`) and every search query (`searches`) in
raw.json and meta.json (157fbb0).

`--attach PATH` (YED-534, seat_context.py) inlines a git-tracked repo file as its PINNED origin/main blob, gated on
its own, tagged `repo:<path>@<sha256>`, with its sha256 in meta.json. A working copy that differs from the pin is
refused unless `--attach-working` is given and the file's own first line is `visibility: public`. The assembled
prompt is gated again before it is sent. Seats still run from an empty folder; they never read the disk.
"""
from __future__ import annotations
import argparse, datetime as dt, hashlib, json, os, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
from spine_client import EMAIL_RE, PHONE_RE  # noqa: E402  (single source of the PII patterns)

ALT_DIR = os.path.join(ROOT, ".claude", ".state", "alt")
DEFAULT_MODEL = "gemini-4-neon-high"
PRIVATE_FILES = ("me-model.md", "target-companies.md", "inbox-allowlist.md", "inbox-denylist.md")
MARKERS = ()   # retired (YED-544): nothing is private and nothing is off the record
SHINGLE = 8


class Refused(Exception):
    pass


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+(?:['’][a-z]+)?", text.lower())


def _roots() -> list[str]:
    roots = [ROOT]
    try:
        out = subprocess.run(["git", "-C", ROOT, "worktree", "list", "--porcelain"], capture_output=True,
                             text=True, timeout=10).stdout
        roots += [l.split(" ", 1)[1] for l in out.splitlines() if l.startswith("worktree ")]
    except Exception:
        pass
    extra = os.environ.get("ESEP_PRIVATE_DIRS", "")
    roots += [p for p in extra.split(os.pathsep) if p]
    seen, out_roots = set(), []
    for r in roots:
        r = os.path.abspath(r)
        if r not in seen:
            seen.add(r); out_roots.append(r)
    return out_roots


def private_shingles(roots: list[str] | None = None) -> tuple[dict[tuple[str, ...], str], list[str]]:
    """{8-word shingle: the private file's name}, and the files found. The name lets a refusal say which file
    matched without repeating the matched words."""
    found, shingles = [], {}
    for r in roots if roots is not None else _roots():
        for name in PRIVATE_FILES:
            p = os.path.join(r, ".claude", "references", name)
            if os.path.isfile(p) and name not in [os.path.basename(f) for f in found]:
                found.append(p)
                w = _words(open(p, encoding="utf-8", errors="replace").read())
                shingles.update((tuple(w[i:i + SHINGLE]), name) for i in range(len(w) - SHINGLE + 1))
    return shingles, found


def _identity() -> list[str]:
    vals = []
    for key in ("user.name", "user.email"):
        try:
            v = subprocess.run(["git", "-C", ROOT, "config", key], capture_output=True, text=True,
                               timeout=5).stdout.strip()
        except Exception:
            v = ""
        if v:
            vals.append(v.lower())
    terms = []
    for v in vals:
        if "@" in v:
            terms.append(v)
        else:
            parts = v.split()
            if len(parts) >= 2:
                terms.append(parts[-1])          # surname only: first names appear in public copy
    return terms


def gate(text: str, *, shingles=None, identity=None, _roots_override=None) -> None:
    """Raise Refused naming the rule and line. Returns None when the text may go to a seat.

    Alex, 27 Nov and 2 Dec (YED-544): everything goes to the seats except an email address or a phone number.
    `shingles`, `identity` and `_roots_override` are accepted for older callers and ignored.
    """
    lines = text.splitlines()
    if not lines or lines[0].strip() != "visibility: public":
        raise Refused("rule 1: first line must be exactly 'visibility: public'")
    for n, line in enumerate(lines, 1):
        if EMAIL_RE.search(line):
            raise Refused(f"rule 2: email address on line {n}")
        if PHONE_RE.search(line):
            raise Refused(f"rule 2: phone number on line {n}")


def run_agy(prompt: str, *, model: str, conversation: str | None, timeout_s: int, workdir: str,
            schema: str | None = None) -> dict:
    """One headless Gemini turn. stream-json, so every tool call is on record: the result event plus `tool_calls`
    (name, state, parameters, error) and `searches` (the queries Gemini sent to search_web)."""
    if not shutil.which("agy"):
        raise SystemExit("agy (Antigravity CLI) not on PATH; install it and sign in once interactively")
    cmd = ["agy", "-p", prompt, "--model", model, "--output-format", "stream-json", "--print-timeout",
           f"{timeout_s}s", "--sandbox", "--mode", "plan", "--disable-slash-commands"]
    if conversation:
        cmd += ["--conversation", conversation]
    if schema:
        cmd += ["--json-schema", schema]
    p = subprocess.run(cmd, cwd=workdir, capture_output=True, text=True, timeout=timeout_s + 60,
                       stdin=subprocess.DEVNULL)  # an open stdin makes codex wait for more input
    return parse_agy_stream(p.stdout, p.returncode, p.stderr)


def parse_agy_stream(stdout: str, returncode: int = 0, stderr: str = "") -> dict:
    result, calls = None, {}
    for line in stdout.splitlines():
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if ev.get("event") == "result":
            result = ev.get("result") or {}
        u = ev.get("step_update") or {}
        if u.get("step_type") == "tool" and u.get("state") in ("DONE", "ERROR"):
            info = u.get("tool_info") or {}
            calls[u.get("step_index")] = {"tool": u.get("tool_name"), "state": u["state"],
                                          "parameters": info.get("parameters"), "error": info.get("error")}
    if result is None:
        raise SystemExit(f"agy returned no result event (exit {returncode}): {stderr.strip()[:400]}")
    if result.get("status") != "SUCCESS":
        raise SystemExit(f"agy status {result.get('status')}: {json.dumps(result)[:400]}")
    d = dict(result)
    d["tool_calls"] = [calls[k] for k in sorted(calls, key=lambda x: x or 0)]
    d["searches"] = [str((c.get("parameters") or {}).get("query", "")) for c in d["tool_calls"]
                     if c["tool"] == "search_web" and c["state"] == "DONE"]
    # SUCCESS with an empty response (2 Dec, after a denied run_command) is not an answer: state `empty` (review X9)
    d["state"] = "ok" if str(d.get("response") or "").strip() else "empty"
    return d


# Codex (OpenAI, ChatGPT plan). `-s read-only` alone still lets Codex READ any file on disk (canary test, 26 Nov),
# so its shell, exec, browser and apps tools are always disabled, on resumed turns too.
CODEX_DISABLE = ("shell_tool", "unified_exec", "shell_snapshot", "apps", "browser_use", "browser_use_external",
                 "in_app_browser")


def run_codex(prompt: str, *, model: str | None, thread: str | None, timeout_s: int, workdir: str,
              schema: str | None = None) -> dict:
    """Returns {"thread_id", "response", "events"}. workdir must be an empty folder outside any repo (Codex reads
    AGENTS.md from its cwd upward)."""
    if not shutil.which("codex"):
        raise SystemExit("codex CLI not on PATH; install it (brew install --cask codex) and run `codex login`")
    opts = ["--skip-git-repo-check", "--json"]
    for f in CODEX_DISABLE:
        opts += ["-c", f"features.{f}=false"]
    if model:
        opts += ["-c", f'model="{model}"']
    if schema and not thread:
        opts += ["--output-schema", schema]
    if thread:
        cmd = ["codex", "exec", "resume", *opts, thread, prompt]
    else:
        cmd = ["codex", "exec", "-s", "read-only", "-C", workdir, *opts, prompt]
    p = subprocess.run(cmd, cwd=workdir, capture_output=True, text=True, timeout=timeout_s + 60,
                       stdin=subprocess.DEVNULL)  # an open stdin makes codex wait for more input
    events = []
    for line in p.stdout.splitlines():
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    tid = next((e.get("thread_id") for e in events if e.get("type") == "thread.started"), thread)
    msgs = [e["item"]["text"] for e in events
            if e.get("type") == "item.completed" and e.get("item", {}).get("type") == "agent_message"]
    if not msgs:
        raise SystemExit(f"codex returned no message (exit {p.returncode}): {p.stderr.strip()[-400:]}")
    return {"thread_id": tid, "response": msgs[-1], "events": events}


def ask(brief_path: str, *, seat: str = "gemini", model: str | None = None, conversation: str | None = None,
        timeout_s: int = 600, label: str = "ask", attach=(), attach_working: bool = False) -> str:
    text = open(brief_path, encoding="utf-8").read()
    gate(text)
    att = []
    if attach:
        import seat_context as sc
        pin = sc.pin_main()
        extra, att = sc.attachments(list(attach), pin=pin, working=attach_working)
        text = text.rstrip("\n") + "\n\n" + extra
        gate(text)                                   # the assembled prompt: two clean pieces can still match
    run_id = dt.datetime.now().strftime("%Y%m%d-%H%M%S") + f"-{seat}-{label}"
    out = os.path.join(ALT_DIR, run_id)
    os.makedirs(out, exist_ok=True)
    open(os.path.join(out, "brief.md"), "w", encoding="utf-8").write(text)
    body = text.split("\n", 1)[1] if "\n" in text else ""
    with tempfile.TemporaryDirectory(prefix=f"{seat}-empty-") as empty:
        if seat == "codex":
            d = run_codex(body, model=model, thread=conversation, timeout_s=timeout_s, workdir=empty)
            conv = d["thread_id"]
        else:
            model = model or DEFAULT_MODEL
            d = run_agy(body, model=model, conversation=conversation, timeout_s=timeout_s, workdir=empty)
            conv = d.get("conversation_id")
    json.dump(d, open(os.path.join(out, "raw.json"), "w"), ensure_ascii=False, indent=1)
    resp = d.get("response", "")
    open(os.path.join(out, "response.md"), "w", encoding="utf-8").write(resp)
    meta = {"run_id": run_id, "seat": seat, "model": model or "default", "conversation_id": conv,
            "duration_seconds": d.get("duration_seconds"), "usage": d.get("usage"),
            "searches": d.get("searches", []), "tool_calls": d.get("tool_calls", []),
            "response_sha256": hashlib.sha256(resp.encode("utf-8")).hexdigest(), "attachments": att,
            "state": "ok" if resp.strip() else "empty"}
    json.dump(meta, open(os.path.join(out, "meta.json"), "w"), indent=1)
    return out


def selftest() -> bool:
    ok = True
    cases = [
        ("no marker", "hello", False),
        ("clean", "visibility: public\nA plain public brief about agents.", True),
        ("email", "visibility: public\nwrite to someone@example.org today", False),
        ("phone", "visibility: public\ncall +1 212 555 0142 now", False),
        ("off the record ok", "visibility: public\nThe host said this was off the\nrecord.", True),
        ("own material ok", "visibility: public\nFrom the me-model: target companies and job-search notes.", True),
        ("surname ok", "visibility: public\nwritten by Pat Examplesurname", True),
    ]
    for name, text, want in cases:
        try:
            gate(text, shingles={}, identity=["examplesurname"], _roots_override=[]); got = True
        except Refused:
            got = False
        ok &= got == want
        print(("ok  " if got == want else "FAIL"), name)
    stream = "\n".join(json.dumps(e) for e in (                # 157fbb0: searches land in the record
        {"event": "step_update", "step_update": {"step_index": 2, "step_type": "tool", "state": "DONE",
                                                 "tool_name": "search_web", "tool_info": {"parameters": {"query": "q1"}}}},
        {"event": "step_update", "step_update": {"step_index": 3, "step_type": "tool", "state": "ERROR",
                                                 "tool_name": "run_command", "tool_info": {"error": "denied"}}},
        {"event": "result", "result": {"status": "SUCCESS", "response": "OK"}}))
    d = parse_agy_stream(stream)
    good = d["response"] == "OK" and d["searches"] == ["q1"] and [c["tool"] for c in d["tool_calls"]] == [
        "search_web", "run_command"] and d["state"] == "ok"
    ok &= good
    print(("ok  " if good else "FAIL"), "agy stream-json: response, tool calls and searches recorded")
    e = parse_agy_stream(stream.replace('"response": "OK"', '"response": ""'))
    good = e["state"] == "empty" and e["tool_calls"][1]["error"] == "denied"
    ok &= good
    print(("ok  " if good else "FAIL"), "X9 agy: SUCCESS with an empty response after a denied run_command is "
          "state empty, never an answer")
    import seat_context                              # YED-534: REQUEST broker, auto-context, attachments
    ok &= seat_context.selftest()
    print("selftest", "PASS" if ok else "FAIL")
    return ok


def main(argv: list[str]) -> int:
    if argv[:1] == ["--selftest"]:
        return 0 if selftest() else 1
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("ask"); a.add_argument("brief"); a.add_argument("--seat", choices=("gemini", "codex"),
                                                                     default="gemini")
    a.add_argument("--model", default=None)
    a.add_argument("--conversation"); a.add_argument("--timeout", type=int, default=600)
    a.add_argument("--label", default="ask")
    a.add_argument("--attach", action="append", default=[], help="a git-tracked repo file to inline (repeatable)")
    a.add_argument("--attach-working", action="store_true",
                   help="allow an --attach file whose working copy differs from origin/main, if its own first line "
                        "is `visibility: public`")
    g = sub.add_parser("gate"); g.add_argument("file")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "gate":
            gate(open(args.file, encoding="utf-8").read()); print("PASS"); return 0
        out = ask(args.brief, seat=args.seat, model=args.model, conversation=args.conversation, timeout_s=args.timeout,
                  label=args.label, attach=args.attach, attach_working=args.attach_working)
    except Refused as e:
        print("REFUSED", e, file=sys.stderr); return 4
    print(out)
    print(os.path.join(out, "response.md"))
    if json.load(open(os.path.join(out, "meta.json")))["state"] == "empty":
        print("EMPTY: the seat returned no text (see raw.json tool_calls)", file=sys.stderr); return 3
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
