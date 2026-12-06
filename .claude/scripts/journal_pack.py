#!/usr/bin/env python3
"""journal_pack: assemble the evidence pack behind each build-journal entry (reasoning rewrite, 5 Dec 2026).

The journal rewrite publishes only what the record shows: the trigger, who proposed and who decided, the alternatives
or trade-off, the result against its baseline, and what is still open. This script gathers the record for each day,
with no model involved, so a later drafting pass can cite it and `journal_record.py check` can verify every citation
is verbatim in it.

Per curated day it collects:
  - the day's shipped PRs (from the hub's build-journal.json): title + full body, via `gh pr view`
  - decision records and proposals added or changed that day (docs/adr, docs/proposals, docs/evidence)
  - council and second-opinion runs started that day (.claude/.state/alt/, local only)
  - the day's current prose entry
Each source is a block headed `=== SOURCE <id> ===` so a citation can name it.

    python3 .claude/scripts/journal_pack.py --journal ../empire-state-hub/src/data/build-journal.json [--date D ...]
    python3 .claude/scripts/journal_pack.py --selftest

Output: .claude/.state/journal/packs/<date>.md (gitignored state; packs hold repo and PR text only, never .env,
inbox or me-model content). Re-runs overwrite. Network: `gh` reads only.
"""
from __future__ import annotations
import argparse, glob, json, os, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
OUT = os.path.join(ROOT, ".claude", ".state", "journal", "packs")
PROSE = os.path.join(ROOT, ".claude", "data", "build-journal-prose.json")
REPOS = {"pipeline": "AlexYedi/Empire_State_Events_Pipeline_Take_3", "hub": "AlexYedi/empire-state-hub"}
DOC_DIRS = ("docs/adr", "docs/proposals", "docs/evidence", "docs/specs")
MAX_DOC_CHARS = 12000
PRIVATE_NAMES = re.compile(r"(\.env|me-model|target-companies|inbox-denylist|inbox[-_]list)", re.I)


def block(src_id: str, title: str, text: str) -> str:
    return f"=== SOURCE {src_id} ===\n# {title}\n\n{text.strip()}\n"


def pr_body(repo: str, num: int) -> str:
    try:
        return subprocess.check_output(["gh", "pr", "view", str(num), "-R", repo, "--json", "body", "-q", ".body"],
                                       text=True, stderr=subprocess.DEVNULL)
    except Exception:
        return "(body unavailable)"


def docs_touched(date: str) -> list[str]:
    try:
        out = subprocess.check_output(
            ["git", "-C", ROOT, "log", f"--since={date} 00:00", f"--until={date} 23:59:59", "--name-only",
             "--diff-filter=AM", "--format=", "--", *DOC_DIRS], text=True, stderr=subprocess.DEVNULL)
    except Exception:
        return []
    return sorted({p for p in out.splitlines() if p.endswith(".md") and not PRIVATE_NAMES.search(p)})


def councils(date: str) -> list[str]:
    stamp = date.replace("-", "")
    # YED-597: the date stamp anywhere in the folder name: council-YYYYMMDD-…, review-…, and bare YYYYMMDD-HHMMSS-…
    return sorted(glob.glob(os.path.join(ROOT, ".claude", ".state", "alt", f"*{stamp}*", "transcript.md")))


def build(day: dict, prose: dict, fetch=pr_body, docs=docs_touched, runs=councils) -> str:
    date = day["date"]
    parts = [f"# Evidence pack for {date}\n"]
    p = prose.get(date) or {}
    if p:
        parts.append(block("prose", "Current journal entry (to be rewritten; not evidence of itself)",
                           f"{p.get('headline','')}\n\n{p.get('summary','')}"))
    for s in day.get("shipped", []):
        sid = f"{s['repo']}#{s['num']}"
        parts.append(block(sid, s["title"], fetch(REPOS[s["repo"]], s["num"])))
    for path in docs(date):
        try:
            text = subprocess.check_output(["git", "-C", ROOT, "show", f"HEAD:{path}"], text=True,
                                           stderr=subprocess.DEVNULL)
        except Exception:
            continue
        parts.append(block(f"doc:{path}", path, text[:MAX_DOC_CHARS]))
    for t in runs(date):
        rid = os.path.basename(os.path.dirname(t))
        parts.append(block(f"council:{rid}", f"Three-model transcript {rid}", open(t).read()[:MAX_DOC_CHARS]))
    if day.get("linear"):
        parts.append(block("linear-refs", "Linear issues referenced that day", ", ".join(day["linear"])))
    return "\n".join(parts)


def selftest() -> int:
    day = {"date": "2026-01-02", "shipped": [{"repo": "pipeline", "num": 7, "title": "feat: x"}], "linear": ["YED-1"]}
    out = build(day, {"2026-01-02": {"headline": "H", "summary": "S"}}, fetch=lambda r, n: f"body of {r} {n}",
                docs=lambda d: [], runs=lambda d: [])
    ok = ("=== SOURCE pipeline#7 ===" in out and "body of AlexYedi/Empire_State_Events_Pipeline_Take_3 7" in out
          and "=== SOURCE prose ===" in out and "YED-1" in out)
    ok2 = PRIVATE_NAMES.search("docs/x/me-model.md") and not PRIVATE_NAMES.search("docs/adr/ADR-9-pii-boundary.md")
    print("selftest:", "PASS" if ok and ok2 else "FAIL")
    return 0 if ok and ok2 else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--journal", default=os.path.join(ROOT, "..", "empire-state-hub", "src", "data", "build-journal.json"))
    ap.add_argument("--date", action="append")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    days = json.load(open(a.journal))["entries"]
    prose = json.load(open(PROSE))
    want = set(a.date or [d for d in prose if d[:1].isdigit()])
    os.makedirs(OUT, exist_ok=True)
    n = 0
    for day in days:
        if day["date"] in want:
            text = build(day, prose)
            open(os.path.join(OUT, f"{day['date']}.md"), "w").write(text)
            n += 1
            print(f"{day['date']}: {text.count('=== SOURCE')} sources, {len(text):,} chars")
    print(f"wrote {n} packs to {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
