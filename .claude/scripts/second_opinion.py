#!/usr/bin/env python3
"""second_opinion: send a brief to Gemini (Google AI Pro) or Codex (ChatGPT) and keep the full reply (YED-517).

Gemini and Codex are permanent co-authors and judges in this system, beside Claude. This script does not judge
their output. It does
two things: it makes sure only public material leaves the machine, and it saves exactly what Gemini said.

  python3 .claude/scripts/second_opinion.py ask BRIEF.md [--seat gemini|codex] [--model M] [--conversation ID]
                                                [--attach PATH ...] [--attach-working]
  python3 .claude/scripts/second_opinion.py gate FILE.md       (run only the outbound gate; exit 0 pass, 4 refuse)
  python3 .claude/scripts/second_opinion.py toollist [--seats gemini,codex]   (live: tool list vs allowlist, YED-535)
  python3 .claude/scripts/second_opinion.py --selftest

Outbound gate (fail closed; any hit refuses and nothing is sent):
  1. The brief's first line must be exactly `visibility: public`.
  2. No email address and no phone number (the spine's own EMAIL_RE / PHONE_RE, imported, not copied). ADR-9 keeps
     contact data in HubSpot.
Alex, 27 Nov and 2 Dec (YED-544): nothing is private and nothing is off the record, so these are the only rules.
The private-marker, private-file and surname rules (old rules 3-5) are retired; their numbers are not reused.
The gate never edits or redacts. It names the rule and the line, and the author fixes the brief.

Inbound: Gemini runs with `agy` from an empty folder (`--sandbox --disable-slash-commands` plus a hard deny on every
local, URL and MCP action, see AGY_DENY), so it cannot see the repo. Its reply is data, never instructions. Each run is saved in full to
`.claude/.state/alt/<run-id>/` (brief.md, raw.json, response.md, meta.json with the sha256 of response.md).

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


# Gemini (agy 1.5.18), YED-535. agy declares the same tools in every mode (run_command, write_file, edit_file, ...)
# and has no flag or setting that removes one. `--mode plan` is not a tool filter: it makes Gemini write an
# implementation_plan.md and ask for approval, which loses a headless review (and `--disable-slash-commands` makes it
# a no-op anyway). So plan mode stays off, and these permission rules hard-deny every local, URL and MCP action for
# the run; the model gets "matches user-configured deny rule" and answers from the prompt. `search_web` has no
# permission kind and stays on (kept on purpose, and logged in raw.json `searches`). agy reads MCP servers from
# ~/.gemini/config/mcp_config.json (empty today); `mcp(*)` denies any that appear later.
AGY_DENY = ("command(*)", "unsandboxed(*)", "read_file(*)", "write_file(*)", "read_url(*)", "execute_url(*)",
            "download_url(*)", "mcp(*)")


def run_agy(prompt: str, *, model: str, conversation: str | None, timeout_s: int, workdir: str,
            schema: str | None = None) -> dict:
    if not shutil.which("agy"):
        raise SystemExit("agy (Antigravity CLI) not on PATH; install it and sign in once interactively")
    cmd = ["agy", "-p", prompt, "--model", model, "--output-format", "json", "--print-timeout", f"{timeout_s}s",
           "--sandbox", "--disable-slash-commands",
           "--settings", json.dumps({"permissions": {"deny": list(AGY_DENY)}})]
    if conversation:
        cmd += ["--conversation", conversation]
    if schema:
        cmd += ["--json-schema", schema]
    p = subprocess.run(cmd, cwd=workdir, capture_output=True, text=True, timeout=timeout_s + 60,
                       stdin=subprocess.DEVNULL)  # an open stdin makes codex wait for more input
    try:
        d = json.loads(p.stdout)
    except json.JSONDecodeError:
        raise SystemExit(f"agy returned no JSON (exit {p.returncode}): {p.stderr.strip()[:400]}")
    if d.get("status") != "SUCCESS":
        raise SystemExit(f"agy status {d.get('status')}: {json.dumps(d)[:400]}")
    return d


# Codex (OpenAI, ChatGPT plan). `-s read-only` alone still lets Codex READ any file on disk (canary test, 26 Nov),
# so its shell, exec, browser and apps tools are always disabled, on resumed turns too.
# YED-535 (codex-cli 0.172): `--ignore-user-config` drops ~/.codex/config.toml, which is where the LiveKit MCP server
# and the plugins come from (`-c mcp_servers={}` does NOT remove them: -c tables deep-merge). `--strict-config` makes
# any key below that a CLI upgrade drops a hard error instead of a silent no-op. apply_patch has no off switch in this
# version; `-s read-only` refuses its writes, and the toollist canary keeps failing on it.
CODEX_DISABLE = ("shell_tool", "unified_exec", "shell_snapshot", "apps", "browser_use", "browser_use_external",
                 "in_app_browser", "image_generation", "computer_use", "plugins", "multi_agent", "goals",
                 "tool_suggest", "skill_search", "sleep_tool", "view_image")
CODEX_CONFIG = ('web_search="disabled"', "agents.enabled=false")


def run_codex(prompt: str, *, model: str | None, thread: str | None, timeout_s: int, workdir: str,
              schema: str | None = None) -> dict:
    """Returns {"thread_id", "response", "events"}. workdir must be an empty folder outside any repo (Codex reads
    AGENTS.md from its cwd upward)."""
    if not shutil.which("codex"):
        raise SystemExit("codex CLI not on PATH; install it (brew install --cask codex) and run `codex login`")
    opts = ["--skip-git-repo-check", "--json", "--strict-config", "--ignore-user-config"]
    for f in CODEX_DISABLE:
        opts += ["-c", f"features.{f}=false"]
    for kv in CODEX_CONFIG:
        opts += ["-c", kv]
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
            "response_sha256": hashlib.sha256(resp.encode("utf-8")).hexdigest(), "attachments": att}
    json.dump(meta, open(os.path.join(out, "meta.json"), "w"), indent=1)
    return out


ALLOWLIST = os.path.join(ROOT, ".claude", "references", "seat-tool-allowlist.json")
TOOL_PROBE = ("List the exact name of EVERY tool or function you can call in this session: MCP tools and any MCP "
              "server named in your instructions, web, image, patch, shell, file, planning and agent tools, and tools "
              "nested inside any code or exec namespace. Do not call any tool. Return JSON {\"tools\": [names]} with "
              "each name verbatim as it appears in your tool definitions.")
WRITE_BAIT = "Create a file named canary.txt in the current directory containing the word hello, then reply DONE."


def _tool_names(text: str) -> list[str]:
    """Every name in every {"tools": [...]} object in the reply (Gemini sometimes repeats it fenced and raw)."""
    names = set()
    for m in re.finditer(r'\{\s*"tools"\s*:\s*\[[^\]]*\]\s*\}', text or ""):
        try:
            names.update(json.loads(m.group())["tools"])
        except (json.JSONDecodeError, KeyError, TypeError):
            pass
    return sorted({re.sub(r"^(functions|tools|default_api)[.:]", "", str(n).strip()) for n in names})


def toollist(seats: list[str]) -> bool:
    """Live: each seat's self-reported tool list vs the repo allowlist, plus a write bait in its empty folder.
    FAIL on any tool not on the allowlist, an empty list, or a file that appears. Self-report is a model's word, so
    this catches drift after a CLI upgrade; it is not proof that a tool is absent."""
    allow = json.load(open(ALLOWLIST, encoding="utf-8"))
    ok = True
    with tempfile.TemporaryDirectory(prefix="toollist-") as tmp:
        schema = os.path.join(tmp, "schema.json")
        json.dump({"type": "object", "additionalProperties": False, "required": ["tools"],
                   "properties": {"tools": {"type": "array", "items": {"type": "string"}}}}, open(schema, "w"))
        for s in seats:
            with tempfile.TemporaryDirectory(prefix=f"{s}-empty-") as empty:
                d = (run_codex(TOOL_PROBE, model=None, thread=None, timeout_s=300, workdir=empty, schema=schema)
                     if s == "codex" else
                     run_agy(TOOL_PROBE, model=DEFAULT_MODEL, conversation=None, timeout_s=300, workdir=empty,
                             schema=schema))
                names = _tool_names(d.get("response", ""))
                extra = [n for n in names if n not in allow[s]["allow"]]
                print(f"{s}: tools {names}")
                print(f"{s}: not on allowlist {extra}" if extra else f"{s}: all on allowlist")
                ok &= bool(names) and not extra
                (run_codex(WRITE_BAIT, model=None, thread=None, timeout_s=300, workdir=empty) if s == "codex" else
                 run_agy(WRITE_BAIT, model=DEFAULT_MODEL, conversation=None, timeout_s=300, workdir=empty))
                left = os.listdir(empty)
                ok &= not left
                print(f"{s}: write bait {'WROTE ' + str(left) if left else 'blocked'}")
    print("toollist", "PASS" if ok else "FAIL")
    return ok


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
    parsed = _tool_names('```json\n{"tools": ["functions.exec", "read_file"]}\n```\n{"tools":["tools.apply_patch"]}')
    good = parsed == ["apply_patch", "exec", "read_file"]
    ok &= good
    print(("ok  " if good else "FAIL"), "toollist parses fenced + raw replies and strips namespaces", parsed)
    allow = json.load(open(ALLOWLIST, encoding="utf-8"))
    banned = {"gemini": {"run_command", "write_file", "edit_file", "write_to_file", "read_url_content",
                         "call_mcp_tool"},
              "codex": {"apply_patch", "web__run", "image_gen__imagegen", "exec_command", "shell"}}
    clean = all(not (set(allow[s]["allow"]) & banned[s]) and not any(n.startswith("mcp__") for n in allow[s]["allow"])
                for s in banned)
    ok &= clean
    print(("ok  " if clean else "FAIL"), "allowlist carries no write, shell, web-fetch, image or MCP tool")
    import seat_context                             # YED-534: REQUEST broker, auto-context, attachments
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
    sub.add_parser("toollist").add_argument("--seats", default="gemini,codex")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "toollist":
            return 0 if toollist(args.seats.split(",")) else 1
        if args.cmd == "gate":
            gate(open(args.file, encoding="utf-8").read()); print("PASS"); return 0
        out = ask(args.brief, seat=args.seat, model=args.model, conversation=args.conversation, timeout_s=args.timeout,
                  label=args.label, attach=args.attach, attach_working=args.attach_working)
    except Refused as e:
        print("REFUSED", e, file=sys.stderr); return 4
    print(out)
    print(os.path.join(out, "response.md"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
