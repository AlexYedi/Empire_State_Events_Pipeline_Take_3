---
description: Event-day inbox refresh (YED-530, ADR-17) — re-read the newsletter label since research ran, recheck open rumors, and put a "Since research ran" box on the brief. Usage: /inbox-refresh <event-slug>
---

# /inbox-refresh — event-day inbox refresh

The mini runs this on its own at 11:00 and at start − 2h on an event day (`run-job.sh inbox`). Run it by hand when you
want a check now, or to set up an event whose research ran before the watch card existed.

**You (the parent) never read email in this command.** Email bodies are read only by `inbox-reader`, in headless runs
with Gmail read tools only; `inbox_refresh.py` checks every id, header, URL and quote. ADR-17 has the why.

## Steps

1. **Watch card** (skip if `.claude/.state/inbox/<slug>.watch.json` exists). From the approved brief:
   ```bash
   .venv/bin/python .claude/scripts/inbox_refresh.py watch --slug <slug> --start <event start, ISO with offset> \
     --since <when research read Gmail, ISO> --scan-head .claude/.state/research/<slug>.scan-head.md \
     --thesis "<the brief's one-line thesis>"
   ```
   `--scan-head` takes the RUMOR lines from Verification Flags; add `--rumor "<text>"` for any the file lacks. Use the
   topics the brief actually had: a topic added with hindsight makes the refresh look better than it is.
2. **Run it:** `zsh ops/mini-runner/inbox-refresh.sh <slug> manual` from the repo root. It prints counts only. With
   `INBOX_WRITE=0` it stops before Notion; otherwise it validates the payload and dispatches `notion-writer` itself.
3. **Read the box** (`.claude/.state/inbox/<slug>/<run>/box.md`). Lines marked *Public, citable* carry a page quote
   that code checked verbatim. Everything else is a private lead (`email_signal`): never in public copy.
4. **To use a public line in content or the graph:** append the rows in `public.ledger.md` under the matching
   `##### Evidence Ledger — <entity>` heading of `.claude/.state/research/<slug>.evidence.md`, then re-run Step 4.2b
   of `/event-deep-research` (idempotent). `output-evaluator` (mode source) then traces public copy to those rows.
5. Report: the `box:` line, hits kept vs rejected, how many cleared the header gate, and whether a box was written.

## Exit and silence

`box` exits 10 when there is nothing new: no box is written and nothing pings Alex. `finish` never advances the
watermark when triage did not search (exit 3); the next checkpoint re-reads the same window.
