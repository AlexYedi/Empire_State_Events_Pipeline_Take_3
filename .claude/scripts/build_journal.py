#!/usr/bin/env python3
"""
Build-journal generator (YED-119 V1) — the self-instrumenting build journal, honest edition.

Assembles a per-build-day journal from FACTS the repos already record, then merges a human-owned
prose sidecar for the ≤3-line what/why/value summary. NO LLM, no API tokens, no fabrication:
every structured field is git/telemetry-derived; the only prose is what a human wrote in the sidecar.

    per build day:
      - shipped    = PR-squash/merge commits (title matches "(#N)") across BOTH repos  → the durable "what"
      - commits    = total commits that day (churn like build-sessions.jsonl updates included in the count only)
      - linear     = YED-\\d+ refs parsed from commit titles
      - rigor      = from build-sessions.jsonl + build-sessions/*.jsonl (frozen) + .state/telemetry/build-sessions/*.jsonl (live,
                     gitignored since YED-229): sessions, tool_uses (sum). The DoD/correction fields were
                     retired 2026-09-28 with the DoD gate and are no longer emitted
      - headline   + summary = from the curated prose sidecar (build-journal-prose.json), keyed by date
                     (fallback headline = the day's top PR title; summary = "" so the entry is still honest)

Output: a single JSON the Hub renders (default ../empire-state-hub/src/data/build-journal.json).

Usage:
    python3 .claude/scripts/build_journal.py                 # write to the hub data file
    python3 .claude/scripts/build_journal.py --dry-run       # print summary, write nothing
    python3 .claude/scripts/build_journal.py --since 2026-07-01
    python3 .claude/scripts/build_journal.py --out /path/to/build-journal.json

No secrets, no network — pure git + file reads. Safe to re-run (idempotent); wire to a hook later (V2).
"""
import json, os, re, subprocess, sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
TAKE3 = os.path.abspath(os.path.join(HERE, "..", ".."))                 # Empire_State_Events_Pipeline_Take_3
HUB = os.path.abspath(os.path.join(TAKE3, "..", "empire-state-hub"))
REPOS = [("Empire_State_Events_Pipeline_Take_3", TAKE3), ("empire-state-hub", HUB)]
TELEMETRY = os.path.join(TAKE3, ".claude", "artifacts", "build-sessions.jsonl")   # frozen pre-2026-09-12 history
TELEMETRY_SHARDS = os.path.join(TAKE3, ".claude", "artifacts", "build-sessions")     # frozen pre-2026-09-28 shards (YED-159), tracked
TELEMETRY_SHARDS_GITIGNORED = os.path.join(TAKE3, ".claude", ".state", "telemetry", "build-sessions")  # live shards since YED-229 (untracked)
PROSE = os.path.join(TAKE3, ".claude", "data", "build-journal-prose.json")
DEFAULT_OUT = os.path.join(HUB, "src", "data", "build-journal.json")
DEFAULT_SINCE = "2026-07-01"

PR_RE = re.compile(r"\(#(\d+)\)\s*$")                          # squash-merge style: "…title (#57)"
MERGE_RE = re.compile(r"^Merge pull request #(\d+) from \S+?/(\S+)")  # GitHub-Desktop merge-commit style
YED_RE = re.compile(r"\b(YED-\d+)\b")
# NB: churn (build-sessions updates, bare "build session" commits) is excluded from "shipped"
# for free — those commits carry no "(#N)", so PR_RE never matches them. No explicit churn filter needed.
# Two ship conventions coexist: squash-merges carry "(#N)" in a --no-merges commit (PR_RE); merge-commits
# (Alex's GitHub Desktop flow) are "Merge pull request #N from owner/branch" and are DROPPED by --no-merges,
# so they get their own pass (git_merges) or they'd be invisible to the shipped-detector entirely.


def gh_repo(path):
    try:
        url = subprocess.check_output(["git", "-C", path, "remote", "get-url", "origin"], text=True).strip()
    except Exception:
        return None
    m = re.search(r"github\.com[:/](.+?)(?:\.git)?$", url)
    return m.group(1) if m else None


def git_log(path, since):
    try:
        out = subprocess.check_output(
            ["git", "-C", path, "log", f"--since={since}", "--no-merges",
             "--pretty=format:%ad\t%s", "--date=short"],
            text=True, stderr=subprocess.DEVNULL)
    except Exception:
        return []
    rows = []
    for line in out.splitlines():
        if "\t" not in line:
            continue
        d, subj = line.split("\t", 1)
        rows.append((d, subj.strip()))
    return rows


def git_merges(path, since):
    """Detect merge-commit PRs ('Merge pull request #N from owner/branch') that --no-merges hides.
    Returns [(date, pr_num, title, branch)]. Title = humanized branch slug — deterministic and
    feature-descriptive; the branch's real feature commits (and their YED- refs) are already picked
    up by the pass-1 --no-merges walk, so no need to chase the merged tip (which is often churn)."""
    try:
        out = subprocess.check_output(
            ["git", "-C", path, "log", f"--since={since}", "--merges",
             "--pretty=format:%ad\t%s", "--date=short"],
            text=True, stderr=subprocess.DEVNULL)
    except Exception:
        return []
    rows = []
    for line in out.splitlines():
        parts = line.split("\t", 1)
        if len(parts) != 2:
            continue
        d, subj = parts
        m = MERGE_RE.match(subj.strip())
        if not m:
            continue
        num, branch = int(m.group(1)), m.group(2)
        title = branch.split("/")[-1].replace("-", " ").replace("_", " ").strip() or f"PR #{num}"
        rows.append((d, num, title, branch))
    return rows


def load_prose():
    if not os.path.exists(PROSE):
        return {}
    try:
        return json.load(open(PROSE))
    except Exception:
        return {}


def telemetry_files():
    """Legacy single ledger (if present) + frozen tracked shards + live gitignored shards (YED-229), in a stable order."""
    files = [TELEMETRY] if os.path.exists(TELEMETRY) else []
    for shard_dir in (TELEMETRY_SHARDS, TELEMETRY_SHARDS_GITIGNORED):
        if os.path.isdir(shard_dir):
            files += sorted(os.path.join(shard_dir, f) for f in os.listdir(shard_dir) if f.endswith(".jsonl"))
    return files


def telemetry_lines():
    for path in telemetry_files():
        with open(path) as fh:
            for line in fh:
                yield line


def load_telemetry_by_day(since):
    days = {}
    for line in telemetry_lines():
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        ts = r.get("started_at") or r.get("ended_at") or ""
        d = ts[:10]
        if not d or d < since:
            continue
        b = days.setdefault(d, {"sessions": 0, "tool_uses": 0})
        b["sessions"] += 1
        b["tool_uses"] += int(r.get("tool_uses") or 0)
    return days


# ---------------------------------------------------------------------------
# selftest — parse and generate from an inline fixture repo (E-07)
# ---------------------------------------------------------------------------
def selftest():
    """--selftest: build a throwaway git repo whose fixture commits carry the two ship
    conventions (squash "(#N)" and GitHub-Desktop merge commits), plus fixture telemetry
    and prose files, then run the generator with every output path pointed at a temp dir.
    Nothing outside the temp dir is read or written; no network."""
    import shutil
    import tempfile

    checks = []

    def ck(name, cond):
        checks.append((name, bool(cond)))

    td = tempfile.mkdtemp(prefix="build_journal_selftest_")
    old = {k: globals()[k] for k in ("REPOS", "TELEMETRY", "TELEMETRY_SHARDS",
                                     "TELEMETRY_SHARDS_GITIGNORED", "PROSE", "DEFAULT_OUT")}
    try:
        repo = os.path.join(td, "fixture-repo")
        env = {**os.environ, "GIT_AUTHOR_DATE": "2026-10-01 12:00:00 +0000",
               "GIT_COMMITTER_DATE": "2026-10-01 12:00:00 +0000"}
        def git(*args, date=None):
            e = dict(env)
            if date:
                e["GIT_AUTHOR_DATE"] = e["GIT_COMMITTER_DATE"] = date
            subprocess.run(["git", "-C", repo, "-c", "user.name=Fixture",
                            "-c", "user.email=fixture@example.com", *args],
                           check=True, capture_output=True, env=e)
        subprocess.run(["git", "init", "-q", "-b", "main", repo], check=True, capture_output=True)
        git("remote", "add", "origin", "https://github.com/AlexYedi/fixture-repo.git")
        # 2026-10-01: two squash-style ships, one YED ref among them, plus a churn commit
        git("commit", "--allow-empty", "-m", "Fix the carousel pipeline (#57)")
        git("commit", "--allow-empty", "-m", "YED-119: journal improvements (#58)")
        git("commit", "--allow-empty", "-m", "churn: build session log update")
        # 2026-10-02: a GitHub-Desktop-style merge-commit PR on a branch
        git("checkout", "-q", "-b", "feature/widget-flow")
        git("commit", "--allow-empty", "-m", "widget work",
            date="2026-10-02 09:00:00 +0000")
        git("checkout", "-q", "main")
        git("merge", "--no-ff", "-m", "Merge pull request #59 from AlexYedi/feature/widget-flow",
            "feature/widget-flow", date="2026-10-02 10:00:00 +0000")

        telemetry = os.path.join(td, "build-sessions.jsonl")
        with open(telemetry, "w") as fh:
            fh.write('{"started_at": "2026-10-01T10:00:00Z", "tool_uses": 7}\n')
            fh.write('{"ended_at": "2026-10-01T18:00:00Z", "tool_uses": 3}\n')
        shards = os.path.join(td, "shards")
        os.makedirs(shards)
        with open(os.path.join(shards, "2026-10-02.jsonl"), "w") as fh:
            fh.write('{"started_at": "2026-10-02T09:00:00Z", "tool_uses": 1}\n')
        prose = os.path.join(td, "prose.json")
        with open(prose, "w") as fh:
            json.dump({"2026-10-01": {"headline": "Curated headline", "summary": "Why it mattered."}}, fh)
        out_path = os.path.join(td, "build-journal.json")

        # point the generator at the fixtures and a temp output; a nonexistent second repo
        # exercises the resilient paths (no remote, unreadable log) without crashing
        globals().update(REPOS=[("fixture-repo", repo), ("missing-repo", os.path.join(td, "no-such-repo"))],
                         TELEMETRY=telemetry, TELEMETRY_SHARDS=shards,
                         TELEMETRY_SHARDS_GITIGNORED=os.path.join(td, "no-such-shards"),
                         PROSE=prose, DEFAULT_OUT=out_path)

        # NOTE: pass --since as a bare date the day before the fixtures. git fills a bare
        # date's missing time from the current wall clock, while the telemetry filter
        # string-compares it against YYYY-MM-DD prefixes — a same-day bare date is
        # non-deterministic for the former, and a full timestamp breaks the latter.
        main(["--dry-run", "--out", out_path, "--since", "2026-09-30"])
        ck("dry-run: writes nothing", not os.path.exists(out_path))

        main(["--out", out_path, "--since", "2026-09-30"])
        with open(out_path) as fh:
            doc = json.load(fh)
        ck("output: written to the requested temp path with the right shape",
           doc["since"] == "2026-09-30" and len(doc["entries"]) == 2
           and doc["generated_at"].endswith("Z"))
        day2, day1 = doc["entries"][0], doc["entries"][1]
        ck("parse: squash-style ships (#N) land with titles, urls, and no churn",
           [(s["num"], s["title"]) for s in day1["shipped"]] == [(58, "YED-119: journal improvements"),
                                                                 (57, "Fix the carousel pipeline")]
           and all(s["url"].startswith("https://github.com/AlexYedi/fixture-repo/pull/") for s in day1["shipped"]))
        ck("parse: YED refs harvested from commit titles", day1["linear"] == ["YED-119"])
        ck("parse: merge-commit PR detected from the branch slug (pass 2)",
           day2["shipped"][0]["num"] == 59 and day2["shipped"][0]["title"] == "widget flow")
        ck("metrics: commits counted per day, PRs per convention",
           day1["metrics"]["commits"] == 3 and day1["metrics"]["prs"] == 2
           and day2["metrics"]["commits"] == 1 and day2["metrics"]["prs"] == 1)
        ck("metrics: telemetry sessions/tools aggregated per day",
           day1["metrics"]["sessions"] == 2 and day1["metrics"]["tools"] == 10
           and day2["metrics"]["sessions"] == 1 and day2["metrics"]["tools"] == 1)
        ck("prose: curated headline wins on its day; fallback is the top ship title",
           day1["headline"] == "Curated headline" and day1["summary"] == "Why it mattered."
           and day2["headline"] == "widget flow" and day2["summary"] == "" and not day2["curated"])
    finally:
        globals().update(old)
        shutil.rmtree(td, ignore_errors=True)

    leak = {"entries": [{"date": "2026-01-01", "summary": "Ping ana@example.org or 212-555-0147 for the deck."},
                        {"date": "2026-01-02", "headline": "Shipped #42, 3 PRs, 2026-01-02"}]}
    ck("YED-597: an email and a phone in an entry are refused; dates, PR ids and counts are not",
       sorted(k for _, k in pii_leaks(leak)) == ["email", "phone"]
       and all(w.startswith("2026-01-01") for w, _ in pii_leaks(leak)))

    fails = [n for n, ok in checks if not ok]
    for n, ok in checks:
        print(f"  {'✓' if ok else '✗'} {n}")
    print(f"selftest: {len(checks) - len(fails)}/{len(checks)} build-journal cases pass")
    return 0 if not fails else 1


def pii_leaks(doc) -> list[tuple[str, str]]:
    """(entry date + field, 'email' | 'phone') for every string in the journal document that carries one."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import second_opinion as so      # noqa: E402  (the seat gate's patterns: one definition of email/phone)
    found = []

    def walk(x, where):
        if isinstance(x, dict):
            for k, v in x.items():
                walk(v, f"{where}.{k}" if where else k)
        elif isinstance(x, list):
            for i, v in enumerate(x):
                walk(v, f"{where}[{i}]")
        elif isinstance(x, str):
            if so.EMAIL_RE.search(x):
                found.append((where, "email"))
            if so.PHONE_RE.search(x):
                found.append((where, "phone"))
    for e in doc.get("entries", []):
        walk(e, e.get("date", "?"))
    return found


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if "--selftest" in args:
        return selftest()

    def argval(flag, default):
        # guard against a flag given with no following value (avoids an IndexError)
        if flag in args:
            i = args.index(flag)
            if i + 1 < len(args):
                return args[i + 1]
            sys.exit(f"{flag} requires a value")
        return default

    dry = "--dry-run" in args
    since = argval("--since", DEFAULT_SINCE)
    out = argval("--out", DEFAULT_OUT)

    prose = load_prose()
    telem = load_telemetry_by_day(since)

    # collect per-day: shipped PRs, commit counts, linear refs
    day = {}  # date -> dict
    for repo_name, path in REPOS:
        slug = gh_repo(path) or repo_name
        repo_label = repo_name.replace("Empire_State_Events_Pipeline_Take_3", "pipeline").replace("empire-state-hub", "hub")
        seen_prs = set()  # (repo, num) dedup so a PR isn't counted under both conventions
        # pass 1: non-merge commits — commit count, linear refs, squash-style "(#N)" ships
        for d, subj in git_log(path, since):
            e = day.setdefault(d, {"shipped": [], "commits": 0, "linear": set()})
            e["commits"] += 1
            for ref in YED_RE.findall(subj):
                e["linear"].add(ref)
            m = PR_RE.search(subj)
            if m:
                num = int(m.group(1))
                if (repo_label, num) in seen_prs:
                    continue
                seen_prs.add((repo_label, num))
                title = PR_RE.sub("", subj).strip()
                e["shipped"].append({
                    "repo": repo_label, "num": num, "title": title,
                    "url": f"https://github.com/{slug}/pull/{num}",
                })
        # pass 2: merge-commit PRs (GitHub Desktop flow) — invisible to pass 1's --no-merges
        for d, num, title, _branch in git_merges(path, since):
            if (repo_label, num) in seen_prs:
                continue
            seen_prs.add((repo_label, num))
            e = day.setdefault(d, {"shipped": [], "commits": 0, "linear": set()})
            for ref in YED_RE.findall(title):
                e["linear"].add(ref)
            e["shipped"].append({
                "repo": repo_label, "num": num, "title": title,
                "url": f"https://github.com/{slug}/pull/{num}",
            })

    entries = []
    for d in sorted(day.keys(), reverse=True):
        e = day[d]
        p = prose.get(d, {})
        # skip pure-churn days that shipped nothing and have no curated prose
        if not e["shipped"] and not p.get("summary"):
            continue
        t = telem.get(d, {})
        headline = p.get("headline") or (e["shipped"][0]["title"] if e["shipped"] else "Build day")
        # Reasoning rewrite (12-05): optional fields a rewritten entry carries. Passed through unchanged; every
        # fact in them was checked against the day's decision record (journal_record.py) before it was written.
        extra = {k: p[k] for k in ("tier", "lead", "sections", "found_after") if p.get(k)}
        entries.append({
            "date": d,
            "headline": headline,
            "summary": p.get("summary", ""),      # curated what/why/value; "" if not yet written
            "curated": bool(p.get("summary") or p.get("lead")),
            **extra,
            "shipped": sorted(e["shipped"], key=lambda x: x["num"], reverse=True),
            "linear": sorted(e["linear"]),
            "metrics": {
                "prs": len(e["shipped"]),
                "commits": e["commits"],
                "sessions": t.get("sessions", 0),
                "tools": t.get("tool_uses", 0),
            },
        })

    doc = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "since": since,
        "entries": entries,
    }

    total_prs = sum(x["metrics"]["prs"] for x in entries)
    curated = sum(1 for x in entries if x["curated"])
    print(f"Build journal {'(DRY RUN)' if dry else ''} — {len(entries)} build days | "
          f"{total_prs} PRs shipped | {curated} days with curated prose | since {since}")
    for x in entries[:12]:
        flag = "✍" if x["curated"] else "·"
        print(f"  {flag} {x['date']}  {x['metrics']['prs']}PR  {x['headline'][:56]}")
    if len(entries) > 12:
        print(f"  … +{len(entries)-12} more")

    # YED-597: the journal is public. Refuse to write (or report, in a dry run) if any email address or phone number
    # is in what would ship. Same patterns as the seat gate (second_opinion.EMAIL_RE / PHONE_RE); fail closed.
    leaks = pii_leaks(doc)
    if leaks:
        for where, kind in leaks[:20]:
            print(f"  ✗ {kind} in {where}")
        print(f"REFUSED: {len(leaks)} email/phone match(es) in the public journal; nothing written")
        return 3

    if not dry:
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "w") as f:
            json.dump(doc, f, indent=2, ensure_ascii=False)
            f.write("\n")
        print(f"\n✅ wrote {len(entries)} entries → {out}")


if __name__ == "__main__":
    sys.exit(main())
