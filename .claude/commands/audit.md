---
description: "Audit a system, process or body of work: what is thin, missing, broken, unmeasured or below good practice. Run this whenever Alex asks for that in plain words (where is our system weak, what are we missing, look at everything and dig deep, how good is X really), even when no command is named. Gathers evidence, drafts findings, has Claude, Gemini and Codex answer the draft, then presents. Not for one code diff (/code-review) or one artifact (/judge-build)."
argument-hint: "[what to audit, in plain words]"
---

# /audit

Find what is really wrong, show the evidence, and let three models attack the draft before Alex sees it. Read-only: it changes nothing outside its work folder.

**Input:** `$ARGUMENTS`, or Alex's request in this conversation. If the scope is open ("everything we've built"), take it as written, and list at the top what you covered and what you did not. Ask only if two readings would lead to different audits.

## 1. Gather evidence

Look at real state before forming a view: code and config on `origin/main`, logs and run records, open and recently closed issues, live data through read-only connectors, and recent output. For each area ask: does it run, does anyone use what it makes, is its quality measured against a do-nothing baseline, and what happens when it fails?

- A wide scope can be split across `Explore` agents, one area each, dispatched from this thread in one message. Ask for findings with file and line, or query and result.
- Check the agents' key claims yourself. A count from a doc or an old issue is **inferred** until you have seen it live.
- Record what you could not reach. That is a finding, not a footnote.

## 2. Draft

At most ten findings, worst first. Each has: what is wrong, the evidence (**read**, with the source, or **inferred**, with the reason), what it costs, the smallest fix, and a confidence percentage. Then: what works and should be left alone, and what was not checked.

## 3. Council, then present

Read `.claude/references/council-ending.md` and follow every step; the command name is `audit`. Nothing is shown to Alex before the council has answered. Fixes are proposals: open issues or change files only after Alex picks.

## On failure

A source you cannot reach: name it and mark what depended on it **inferred**. An agent that returns little: ask that one again, narrower, once. Council failures: see the reference.
