#!/usr/bin/env python3
"""council: Claude, Gemini and Codex answer the same brief, then answer each other, verbatim (YED-517).

Nothing passes through the orchestrating session. Every turn is written word for word to
`~/.esep/runs/council-<id>/transcript.md` as it arrives, with the raw JSON beside it and a sha256 per turn in
manifest.json, so Alex reads every voice directly (`tail -f` the transcript while it runs).

  python3 .claude/scripts/council.py start BRIEF.md [--rounds 2] [--seats gemini,claude,codex]
                                     [--draft DRAFT.md] [--pr N] [--issue YED-n] [--attach PATH ...] [--repo-context] [--repo PATH]
                                     [--claude-model fable] [--gemini-model gemini-4-neon-high] [--codex-model M]
  python3 .claude/scripts/council.py say RUN_DIR "Alex's message"   (every seat answers Alex)
  python3 .claude/scripts/council.py round RUN_DIR                   (one more exchange: each answers the others' last turns)
  python3 .claude/scripts/council.py verify RUN_DIR                  (re-derive turns, fetches and the outbound ledger)
  python3 .claude/scripts/council.py --selftest                      (offline: checks the claude command line)

Round 0: every seat answers the brief blind. Each later round: each model gets every other seat's previous turn
verbatim and responds to it, then gives its updated position. Each is asked to speak in its own voice and
to disagree where it disagrees. No seat judges another's survival.

`--draft` (YED-681) appends that file to the brief, so the seats answer the draft itself, and records its path and
sha256. With the session id, the seats that failed and the start and finish times, that is what ran_line.py reads to
say what ran. A seat that fails or times out is left out of later rounds and named in the transcript and in the last
line printed ("council: 2 of 3 models"); the others carry on.

Privacy: the brief, every prompt bound for a non-Anthropic model (it carries the other seats' text), and every Alex
message pass the second_opinion gate (public-only, fail closed). A refused turn stops the council and says why in
the transcript. No seat can read local files (canary-tested 26 Nov):
  * Gemini: `agy` headless, sandboxed, empty folder; file reads are auto-denied (recorded as denied_actions).
  * Codex: `codex exec`, read-only sandbox, empty folder, with the shell, exec, browser and apps tools DISABLED.
    Its read-only sandbox alone still lets it read any file on disk, so the disables are mandatory.
  * Claude: `claude -p` in safe mode (no CLAUDE.md, skills, plugins or hooks) with no tools and no MCP servers.
More context without the disk (YED-534, seat_context.py): `--attach` inlines tracked repo files, `--repo-context`
adds the file manifest at the pinned origin/main SHA, and any seat may end a reply with `REQUEST: <path>` lines; the
broker serves those files from git objects at the pinned SHA in that seat's next prompt. Every fetch is logged
(path, status, sha256) in the transcript, with the real denial reason only in manifest.json; `verify` re-hashes
each fetch block and re-derives each served file from git. `--repo PATH` (YED-588) points the broker at another
local checkout: REQUEST, --attach and --repo-context then read that repo's origin/main, the run records it, `verify`
re-derives from it, and each fetch line in the transcript names it. Another repo must have a public GitHub origin.
Claude leads; Gemini and Codex advise. All three run on subscriptions (Claude $100, Google AI Pro and ChatGPT about
$20 each); nothing here bills per token, but the smaller plans run out sooner. `run_claude` is also the Claude seat
for `review.py rank` (a fresh `claude -p` context, no tools, no MCP servers, an empty folder outside the repo).
"""
from __future__ import annotations
import argparse, datetime as dt, hashlib, json, os, re, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import run_ledger  # noqa: E402
import second_opinion as so  # noqa: E402
import seat_context as sc  # noqa: E402

SEATS = ("gemini", "claude", "codex")
PEERS = {"claude": "Claude (Anthropic)", "gemini": "Gemini (Google)", "codex": "Codex (OpenAI)"}
CODEX_DISABLE = so.CODEX_DISABLE
REPLY = ("The other council members said, verbatim:\n\n{blocks}\n\nRespond to each directly: what they got right "
         "that you missed, where you think they are wrong and why, and what you would change. Then give your updated "
         "proposal.")


def frame(seat: str, seats: list[str]) -> str:
    others = " and ".join(PEERS[x] for x in seats if x != seat)
    lead = ("You lead: you drive the work, decide what to propose to Alex, and make every change."
            if seat == "claude" else
            "Claude (Anthropic) leads: it drives the work and makes every change. You advise, judge and challenge.")
    return (f"You are {PEERS[seat]}, in a council with {others}. {lead} Alex, the operator, reads every one of you "
            "verbatim and decides. Speak in your own voice, be concrete, and disagree where you disagree. Do not "
            "defer to the others to be polite, and do not dismiss them to protect your own answer. " + sc.HOWTO)


def claude_argv(prompt: str, *, model: str, system: str | None = None, session: str | None = None) -> list[str]:
    """The `claude -p` command line. --safe-mode keeps the seat blind: no CLAUDE.md, skills, plugins or hooks."""
    cmd = ["claude", "-p", prompt, "--model", model, "--output-format", "json", "--safe-mode", "--tools", "",
           "--strict-mcp-config"]
    if system:
        cmd += ["--append-system-prompt", system]
    if session:
        cmd += ["--resume", session]
    return cmd


def run_claude(prompt: str, *, model: str, cwd: str, system: str | None = None, session: str | None = None,
               timeout_s: int = 1200) -> dict:
    """One `claude -p` turn in safe mode with no tools and no MCP servers, from `cwd` (an empty folder outside any
    repo). Returns the CLI's JSON (`result`, `session_id`, ...)."""
    cmd = claude_argv(prompt, model=model, system=system, session=session)
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout_s, stdin=subprocess.DEVNULL)
    try:
        d = json.loads(p.stdout)
    except json.JSONDecodeError:
        raise SystemExit(f"claude -p returned no JSON (exit {p.returncode}): {p.stderr.strip()[:400]}")
    if d.get("is_error"):
        raise SystemExit(f"claude -p error: {json.dumps(d)[:400]}")
    return d


def utc() -> str:
    """UTC, in the format Claude Code transcripts use, so ran_line.py can compare the two."""
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def why(e: BaseException) -> str:
    """A seat failure in one line. TimeoutExpired's own text repeats the whole prompt, so it is not used."""
    if isinstance(e, subprocess.TimeoutExpired):
        return f"timed out after {int(e.timeout)}s"
    return (str(e) or type(e).__name__)[:300]


def tally(state: dict) -> tuple[list[str], list[str]]:
    """(seats that answered every planned round, the rest of the three). A seat left out with --seats is missing."""
    answered = {s: sum(1 for t in state.get("turns", []) if t["speaker"] == s and t["label"].startswith("round"))
                for s in SEATS}
    need = state.get("rounds_planned", max([*answered.values(), 1]) - 1) + 1
    ok = [s for s in SEATS if answered[s] >= need and s not in state.get("failed", {})]
    return ok, [s for s in SEATS if s not in ok]


def now() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class Council:
    gate_fn = None                                 # None = second_opinion.gate (selftests inject a fixture gate)

    def __init__(self, run: str):
        self.run = run
        self.state_path = os.path.join(run, "state.json")
        self.state = json.load(open(self.state_path)) if os.path.exists(self.state_path) else {}

    @property
    def seats(self) -> list[str]:
        return self.state.get("seats", ["gemini", "claude"])

    @property
    def live(self) -> list[str]:
        return [s for s in self.seats if s not in self.state.get("failed", {})]

    def drop(self, seat: str, label: str, e: BaseException):
        """This seat failed: say so and go on without it. Its earlier turns stay."""
        self.state.setdefault("failed", {})[seat] = {"label": label, "error": why(e), "at": utc()}
        self.save()
        self.log(f"\n> **{PEERS[seat]} did not answer** ({label}): {why(e)}. The council goes on without it.\n")
        print(f"council: {seat} failed in {label}: {why(e)}", file=sys.stderr, flush=True)

    def save(self):
        json.dump(self.state, open(self.state_path, "w"), indent=1)

    def log(self, md: str):
        with open(os.path.join(self.run, "transcript.md"), "a", encoding="utf-8") as f:
            f.write(md)

    def cwd(self, seat: str) -> str:
        """An empty folder OUTSIDE any repo. Claude Code reads every CLAUDE.md above its cwd and Codex reads
        AGENTS.md the same way, so a folder inside this repo hands them repo context the brief never gave
        (found 26 Nov: the council's Claude quoted the repo CLAUDE.md). Persisted so resumed sessions match."""
        d = self.state.setdefault("cwds", {}).get(seat)
        if not d or not os.path.isdir(d):
            d = tempfile.mkdtemp(prefix=f"council-{seat}-")
            self.state["cwds"][seat] = d
            self.save()
        return d

    def name(self, speaker: str) -> str:
        if speaker == "alex":
            return "Alex"
        model = self.state.get(f"{speaker}_model") or "default"
        return f"{PEERS[speaker].split(' ')[0]} ({model})"

    def record(self, speaker: str, text: str, raw, label: str):
        n = len(self.state["turns"])
        raw_path = os.path.join(self.run, "turns", f"{n:02d}-{speaker}.json")
        json.dump(raw, open(raw_path, "w"), ensure_ascii=False, indent=1)
        sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
        self.state["turns"].append({"n": n, "speaker": speaker, "label": label, "at": now(), "sha256": sha,
                                    "raw": os.path.relpath(raw_path, self.run), "text": text})
        self.save()
        self.log(f"\n### {self.name(speaker)} · {label} · {now()}\n\n{text}\n")

    # model calls -------------------------------------------------------------
    def call(self, seat: str, prompt: str):
        pending = self.state.get("pending", {}).get(seat)
        if pending:                                # files this seat requested last turn, served verbatim
            prompt = pending + "\n\n" + prompt
        if seat != "claude":                       # leaves Anthropic: public-only gate on the exact assembled prompt
            (self.gate_fn or so.gate)("visibility: public\n" + prompt)
            ob = self.state.setdefault("outbound", [])     # ledger: the exact prompt, kept before it is sent
            rec = sc.ledger(os.path.join(self.run, "outbound"), f"{len(ob):03d}-{seat}.txt", prompt)
            ob.append({"n": len(ob), "seat": seat, "after_fetches": len(self.state.get("fetches", [])), "at": now(),
                       **rec})
            self.save()
        out = getattr(self, "_" + seat)(prompt)
        self.state.get("pending", {}).pop(seat, None)
        return out, prompt

    def fetch(self, seat: str, reply: str, seen: str, gate_fn=None):
        """Serve the strict trailing REQUEST block of this seat's own reply into its next prompt. `seen` is the
        prompt it was given, so a REQUEST line quoted from a peer or a served file never triggers a fetch."""
        reqs = sc.parse_requests(reply, seen)
        if not reqs:
            return False
        cap = self.state.get("fetch_rounds", 0) >= sc.MAX_FETCH_ROUNDS
        block, recs = sc.serve(reqs, self.state.get("repo", so.ROOT), self.state["pin"], gate_fn=gate_fn,
                               cap_reached=cap)
        fx = self.state.setdefault("fetches", [])
        os.makedirs(os.path.join(self.run, "fetches"), exist_ok=True)
        path = os.path.join(self.run, "fetches", f"{len(fx):02d}-{seat}.md")
        open(path, "w", encoding="utf-8").write(block)
        fx.append({"n": len(fx), "seat": seat, "after_turn": len(self.state["turns"]) - 1, "at": now(),
                   "block": os.path.relpath(path, self.run), "block_sha256": hashlib.sha256(
                       block.encode("utf-8")).hexdigest(), "requests": recs})
        self.state.setdefault("pending", {})[seat] = block
        self.save()
        self.log("\n" + sc.public_log(self.name(seat), recs, self.state.get("repo_label")))
        return any(r["status"] == "served" for r in recs)

    def _gemini(self, prompt: str):
        d = so.run_agy(prompt, model=self.state["gemini_model"], conversation=self.state.get("gemini_conv"),
                       timeout_s=900, workdir=self.cwd("gemini"))
        self.state["gemini_conv"] = d.get("conversation_id") or self.state.get("gemini_conv")
        return d.get("response", ""), d

    def _claude(self, prompt: str):
        d = run_claude(prompt, model=self.state["claude_model"], cwd=self.cwd("claude"),
                       system=frame("claude", self.seats), session=self.state.get("claude_session"))
        self.state["claude_session"] = d.get("session_id") or self.state.get("claude_session")
        return d.get("result", ""), d

    def _codex(self, prompt: str):
        d = so.run_codex(prompt, model=self.state.get("codex_model"), thread=self.state.get("codex_thread"),
                         timeout_s=1200, workdir=self.cwd("codex"))
        self.state["codex_thread"] = d["thread_id"]
        return d["response"], {"events": d["events"], "result": d["response"]}

    # steps ---------------------------------------------------------------------
    def last(self, speaker: str) -> str:
        return next(t["text"] for t in reversed(self.state["turns"]) if t["speaker"] == speaker)

    def exchange(self, label: str, prompts: dict):
        out, sent = {}, {}
        for seat in self.live:                     # every call finishes before anything is written: same footing
            try:
                out[seat], sent[seat] = self.call(seat, prompts[seat])
            except so.Refused as e:
                self.log(f"\n> **Stopped:** the prompt for {PEERS[seat]} was refused by the public-only gate ({e}).\n")
                raise
            except (SystemExit, subprocess.TimeoutExpired, OSError) as e:
                self.drop(seat, label, e)
        served = False
        for seat in [s for s in self.seats if s in out]:
            self.record(seat, out[seat][0], out[seat][1], label)
            if self.state.get("pin"):
                served |= self.fetch(seat, out[seat][0], sent[seat])
        if served:
            self.state["fetch_rounds"] = self.state.get("fetch_rounds", 0) + 1
        self.save()

    def round(self):
        live = self.live
        if len(live) < 2:
            return
        k = sum(1 for t in self.state["turns"] if t["speaker"] == live[0])
        prev = {s: self.last(s) for s in live}
        prompts = {}
        for seat in live:
            blocks = "\n\n".join(f"{PEERS[o]}:\n<<<\n{prev[o]}\n>>>" for o in live if o != seat)
            prompts[seat] = REPLY.format(blocks=blocks)
        self.exchange(f"round {k}", prompts)


def _git_out(repo: str, *args: str) -> str:
    p = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    return p.stdout.strip() if p.returncode == 0 else ""


def repo_label(repo: str) -> str:
    """owner/name from the origin URL, else the folder name. Printed in the transcript's fetch lines."""
    url = _git_out(repo, "remote", "get-url", "origin")
    m = url and re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?/?$", url)
    return m.group(1) if m else os.path.basename(repo.rstrip("/"))


def resolve_repo(path: str | None) -> str:
    """The repo the file broker reads (YED-588). Default: this repo. Another repo must be a local git checkout whose
    GitHub origin is public: the privacy gate still applies to every served file, and this keeps private repos out."""
    if not path:
        return so.ROOT
    top = _git_out(os.path.abspath(os.path.expanduser(path)), "rev-parse", "--show-toplevel")
    if not top:
        raise so.Refused(f"--repo {path}: not a git checkout")
    if os.path.realpath(top) == os.path.realpath(so.ROOT):
        return so.ROOT
    label = repo_label(top)
    if "/" not in label:
        raise so.Refused(f"--repo {path}: no GitHub origin to check visibility against")
    p = subprocess.run(["gh", "repo", "view", label, "--json", "visibility", "-q", ".visibility"],
                       capture_output=True, text=True)
    vis = p.stdout.strip() if p.returncode == 0 else "unknown"
    if vis != "PUBLIC":
        raise so.Refused(f"--repo {path}: {label} is not a public repo ({vis})")
    return top


def start(brief: str, rounds: int, seats: list[str], models: dict, attach=(), repo_context=False,
          attach_working=False, repo: str = so.ROOT, draft: str | None = None, pr: int | None = None,
          issue: str | None = None) -> str:
    text = open(brief, encoding="utf-8").read()
    so.gate(text)
    body = text.split("\n", 1)[1]
    drafted = None
    if draft:
        raw = open(draft, "rb").read()
        drafted = {"path": os.path.abspath(draft), "sha256": hashlib.sha256(raw).hexdigest()}
        so.gate("visibility: public\n" + raw.decode("utf-8"))      # on its own, so a refusal names the draft's line (+1)
        body += "\n\n## The draft under review\n\n" + raw.decode("utf-8")
    pin = sc.pin_main(repo)                        # fetch, then pin origin/main for the whole run
    extra, att = sc.attachments(list(attach), pin=pin, repo=repo, working=attach_working)
    ctx, ctx_recs = sc.repo_context(pin, diff=False, repo=repo) if repo_context else ("", {})
    body = "\n\n".join(x for x in (body, extra, ctx) if x)
    so.gate("visibility: public\n" + body)        # the assembled brief: two clean pieces can still match together
    run = os.path.join(so.ALT_DIR, "council-" + dt.datetime.now().strftime("%Y%m%d-%H%M%S-") + os.urandom(3).hex())
    os.makedirs(os.path.join(run, "turns"))            # one folder for every checkout: never share one with another run
    run_ledger.stamp(run, pr, issue, repo)
    open(os.path.join(run, "brief.md"), "w", encoding="utf-8").write(text)
    c = Council(run)
    c.state = {"brief": "brief.md", "seats": seats, "turns": [], "pin": pin, "attachments": att,
               "session_id": os.environ.get("CLAUDE_CODE_SESSION_ID"), "draft": drafted, "rounds_planned": rounds,
               "status": "running", "pid": os.getpid(), "started_utc": utc(), "finished_utc": None, "failed": {},
               "repo_context": ctx_recs, "repo": repo, "repo_label": repo_label(repo),
               **{f"{k}_model": v for k, v in models.items()}}
    c.save()
    c.log(f"# Council transcript\n\nBrief: `brief.md` · seats: {', '.join(c.name(s) for s in seats)} · repo: "
          f"`{c.state['repo_label']}` @ {pin[:12]} · started {now()}\n\nEvery turn below is verbatim model output. Hashes: manifest.json.\n\n## Brief\n\n{body}\n\n---\n")
    print(run, flush=True)
    try:
        c.exchange("round 0 (blind)",
                   {s: (body if s == "claude" else frame(s, seats) + "\n\n" + body) for s in seats})
        for k in range(rounds):
            if len(c.live) < 2:                    # nobody left to answer: count the seat on the rounds it had
                c.state["rounds_planned"] = k
                break
            c.round()
        c.state["status"] = "done"
    finally:
        if c.state["status"] != "done":
            c.state["status"] = "stopped"
        c.state["finished_utc"] = utc()
        c.save()
        write_manifest(c)                          # also when it stopped early: the turns it has are evidence
    ok, missing = tally(c.state)
    print(f"council: {len(ok)} of {len(SEATS)} models" + (f" (missing: {', '.join(missing)})" if missing else ""))
    return run


def say(run: str, message: str):
    c = Council(run)
    so.gate("visibility: public\n" + message)
    c.record("alex", message, {"from": "alex"}, "message")
    prompt = f"Alex says:\n\n<<<\n{message}\n>>>\n\nAnswer Alex directly."
    c.exchange("reply to Alex", {s: prompt for s in c.live})
    write_manifest(c)


def write_manifest(c: Council):
    m = {"pin": c.state.get("pin"), "attachments": c.state.get("attachments", []),
         "repo_context": c.state.get("repo_context", []),
         "draft": c.state.get("draft"), "failed": c.state.get("failed", {}),
         "turns": [{k: t[k] for k in ("n", "speaker", "label", "at", "sha256", "raw")} for t in c.state["turns"]],
         "fetches": c.state.get("fetches", []),       # real denial reasons live here, never in the transcript
         "outbound": c.state.get("outbound", [])}
    with open(os.path.join(c.run, "manifest.json"), "w") as fh:
        json.dump(m, fh, indent=1)
    run_ledger.record(c.run)


def verify(run: str, quiet: bool = False, gate_fn=None) -> bool:
    """Not self-attesting: every claim is re-derived or cross-checked. Turns re-hash against their raw JSON. Each
    fetch block is REBUILT from git at the pin and compared byte for byte. state.json, manifest.json, the transcript's
    REQUEST lines and the files on disk must all agree (no missing or relabelled fetch). Every outbound prompt
    re-hashes, passes the gate again, and carries the fetch block it was supposed to deliver."""
    c = Council(run)
    st, ok = c.state, True
    say_ = (lambda *a: None) if quiet else print

    def mark(good, *label):
        nonlocal ok
        ok &= bool(good)
        say_(("ok  " if good else "FAIL"), *label)
    for t in st["turns"]:
        raw = json.load(open(os.path.join(run, t["raw"])))
        src = {"gemini": raw.get("response"), "claude": raw.get("result"), "codex": raw.get("result")}.get(
            t["speaker"], t["text"])
        mark(hashlib.sha256((src or "").encode("utf-8")).hexdigest() == t["sha256"] and src == t["text"],
             t["n"], t["speaker"], t["label"])
    fx, ob = st.get("fetches", []), st.get("outbound", [])
    mp = os.path.join(run, "manifest.json")
    man = json.load(open(mp)) if os.path.exists(mp) else None
    if fx or ob or isinstance(man, dict):
        mark(isinstance(man, dict) and man.get("fetches", []) == fx and man.get("outbound", []) == ob
             and man.get("pin") == st.get("pin"), "manifest.json agrees with state.json")
    on_disk = lambda d: sorted(os.listdir(os.path.join(run, d))) if os.path.isdir(os.path.join(run, d)) else []  # noqa: E731
    mark(on_disk("fetches") == sorted(os.path.basename(f["block"]) for f in fx), "fetch files = fetch records")
    mark(on_disk("outbound") == sorted(o["file"] for o in ob), "outbound files = ledger records")
    repo = st.get("repo", so.ROOT)
    for f in fx:
        block = open(os.path.join(run, f["block"]), encoding="utf-8").read()
        try:
            rebuilt = sc.rebuild(f["requests"], repo, st["pin"])
        except (sc.RequestRefused, UnicodeDecodeError, KeyError):
            rebuilt = None
        mark(sc.sha(block) == f["block_sha256"] and rebuilt == block, "fetch", f["n"], f["seat"], "rebuilt from git")
    tx = open(os.path.join(run, "transcript.md"), encoding="utf-8").read() if os.path.exists(
        os.path.join(run, "transcript.md")) else ""
    logged = [l for l in tx.splitlines() if l.startswith("> REQUEST from ")]
    expect = [l for f in fx for l in sc.public_log(c.name(f["seat"]), f["requests"], st.get("repo_label")).splitlines()]
    mark(logged == expect, "transcript REQUEST lines = fetch records")
    for o in ob:
        text = open(os.path.join(run, "outbound", o["file"]), encoding="utf-8").read()
        try:
            (gate_fn or so.gate)("visibility: public\n" + text); gated = True
        except so.Refused:
            gated = False
        mark(sc.sha(text) == o["sha256"] and gated, "outbound", o["n"], o["seat"], "re-hashed and re-gated")
    for f in fx:                                   # the block reached the seat's next prompt (third-party seats)
        nxt = next((o for o in ob if o["seat"] == f["seat"] and o["after_fetches"] > f["n"]), None)
        if nxt:
            sent = open(os.path.join(run, "outbound", nxt["file"]), encoding="utf-8").read()
            block = open(os.path.join(run, f["block"]), encoding="utf-8").read()
            mark(block in sent, "fetch", f["n"], "delivered in outbound", nxt["n"])
    return ok


def selftest_seats(check) -> None:
    """A whole run with stub seats: one that fails must not take the others down, and the draft must reach them."""
    stub = {"ALT_DIR": so.ALT_DIR, "gate": so.gate, "pin": sc.pin_main}
    seen = []

    class Stub(Council):
        bad: dict = {}

        def call(self, seat, prompt):
            n = sum(1 for t in self.state["turns"] if t["speaker"] == seat)
            seen.append((seat, prompt))
            if self.bad.get(seat) == n:
                raise subprocess.TimeoutExpired(["x", "SECRET PROMPT"], 9) if n else SystemExit("no result event")
            return (f"{seat} {n}", {}), prompt

        def fetch(self, *a, **k):
            return False

    real = globals()["Council"]
    with tempfile.TemporaryDirectory() as d:
        brief, draft = os.path.join(d, "b.md"), os.path.join(d, "draft.md")
        open(brief, "w").write("visibility: public\nReview this.")
        open(draft, "w").write("DRAFT BODY 42")
        try:
            so.ALT_DIR, so.gate, sc.pin_main = d, lambda t: None, lambda repo: "0" * 40
            globals()["Council"] = Stub
            for name, bad, want in (("all answer", {}, []), ("one fails blind", {"gemini": 0}, ["gemini"]),
                                    ("one times out in round 1", {"codex": 1}, ["codex"]),
                                    ("two fail", {"gemini": 0, "codex": 0}, ["gemini", "codex"])):
                Stub.bad, seen[:] = bad, []
                so.ALT_DIR = os.path.join(d, name)
                run = start(brief, 2, list(SEATS), {"claude": "m"}, draft=draft)
                st = json.load(open(os.path.join(run, "state.json")))
                check(f"{name}: missing {want or 'none'}, run done", tally(st)[1] == want and st["status"] == "done")
                check(f"{name}: failure text carries no prompt", "SECRET" not in json.dumps(st["failed"]))
            check("the draft reached every seat", all("DRAFT BODY 42" in p for _, p in seen[:3]))
            check("the draft hash is recorded", st["draft"]["sha256"] == hashlib.sha256(b"DRAFT BODY 42").hexdigest())
        finally:
            so.ALT_DIR, so.gate, sc.pin_main = stub["ALT_DIR"], stub["gate"], stub["pin"]
            globals()["Council"] = real


def selftest() -> int:
    """Offline: builds the claude command line, never runs it."""
    results = []

    def check(label: str, good: bool) -> None:
        results.append(good)
        print("ok  " if good else "FAIL", label)

    cases = {"first turn": claude_argv("p", model="m"),
             "resumed turn with system prompt": claude_argv("p", model="m", system="s", session="id")}
    for name, cmd in cases.items():
        check(f"{name}: --safe-mode", "--safe-mode" in cmd)
        check(f'{name}: --tools ""', "--tools" in cmd and cmd[cmd.index("--tools") + 1] == "")
        check(f"{name}: --strict-mcp-config", "--strict-mcp-config" in cmd)
    selftest_seats(check)
    print(f"selftest: {sum(results)}/{len(results)} passed")
    return 0 if all(results) else 1


def main(argv):
    if "--selftest" in argv:
        return selftest()
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start"); s.add_argument("brief"); s.add_argument("--rounds", type=int, default=2)
    s.add_argument("--seats", default=",".join(SEATS))
    s.add_argument("--claude-model", default="fable"); s.add_argument("--gemini-model", default=so.DEFAULT_MODEL)
    s.add_argument("--codex-model", default=None)
    s.add_argument("--draft", default=None, help="the draft under review: appended to the brief, its hash recorded")
    s.add_argument("--pr", type=int, help="the PR this council backs (run_ledger.py runs --pr N finds it)")
    s.add_argument("--issue", help="the issue it backs, such as YED-549; default: the one in the branch name")
    s.add_argument("--attach", action="append", default=[], help="a git-tracked repo file to inline (repeatable)")
    s.add_argument("--repo-context", action="store_true", help="add the origin/main file manifest to the brief")
    s.add_argument("--repo", default=None, help="serve REQUEST, --attach and --repo-context from this local "
                   "checkout's origin/main instead of this repo's (public GitHub repos only; YED-588)")
    s.add_argument("--attach-working", action="store_true",
                   help="allow an --attach file whose working copy differs from origin/main, if its own first line "
                        "is `visibility: public`")
    y = sub.add_parser("say"); y.add_argument("run"); y.add_argument("message")
    r = sub.add_parser("round"); r.add_argument("run")
    v = sub.add_parser("verify"); v.add_argument("run")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "start":
            seats = [x.strip() for x in a.seats.split(",") if x.strip()]
            bad = [x for x in seats if x not in SEATS]
            if bad or len(seats) < 2:
                raise SystemExit(f"--seats needs 2+ of {SEATS}; got {seats}")
            models = {"claude": a.claude_model, "gemini": a.gemini_model, "codex": a.codex_model}
            run = start(a.brief, a.rounds, seats, {k: v for k, v in models.items() if k in seats}, a.attach,
                        a.repo_context, a.attach_working, resolve_repo(a.repo), a.draft, a.pr, a.issue)
            print(os.path.join(run, "transcript.md"))
        elif a.cmd == "say":
            say(a.run, a.message)
        elif a.cmd == "round":
            c = Council(a.run); c.round(); write_manifest(c)
        else:
            return 0 if verify(a.run) else 1
    except so.Refused as e:
        print("REFUSED", e, file=sys.stderr); return 4
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
