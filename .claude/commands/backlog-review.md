---
description: "Review the open Linear issues: what is already finished, what is stale or duplicated, and what to do next, in order. Run this whenever Alex asks for that in plain words (go through all the issues, what should have been done by now, clear the backlog), even when no command is named. Checks every 'finished' claim against merged code, has Claude, Gemini and Codex answer the draft, then presents. Closes nothing itself."
argument-hint: "[team, label or project; default: every open EMPIRE-STATE issue]"
---

# /backlog-review

Say what is done, what is dead and what to do next, with proof for each, and let three models attack it before Alex sees it. Read-only: it closes, edits and comments on nothing.

**Input:** `$ARGUMENTS`, or Alex's request in this conversation. Default scope: every open issue in team EMPIRE-STATE.

## 1. Gather evidence

- List every open issue and write down the count. Page through to the end; the draft must account for all of them.
- Read the description and comments of each one you will call finished, stale, duplicate or next. A title is not evidence.
- For each, look for its PRs and for the thing itself on `origin/main`. When git and Linear disagree, git is the fact.

## 2. Check every "finished" claim

Send the list of issues you think are finished to `alex:reviewer` (mode `code`), in groups of up to ten per agent. Give it the issue's own acceptance criteria and the repo path. Do not give it your verdict or reasons. Ask, per criterion: is it met by merged code on `origin/main`, with file and line or PR number, or not?

An issue goes in "finished" only if every criterion is met. Anything else goes back to open, with what is missing. On 29 Dec this check overturned 5 of 7. Put both numbers in the draft: claimed, and confirmed.

## 3. Draft

- **Counts:** open issues read, confirmed finished, stale, duplicate, still to do, and job search (the number only). Each issue is in one group, and the groups add up to the total.
- **Finished:** each with its proof.
- **Stale or duplicate:** each with what replaced it.
- **Do next:** in order, with why this one first, its size, who (Alex or a session) and what blocks it.
- **Everything else,** by group, so nothing is silently dropped.

Mark each verdict **read** (with the source) or **inferred**. Issues about job search go in the private part, not in the draft.

## 4. Council, then present

Read `.claude/references/council-ending.md` and follow every step; the command name is `backlog-review`. Nothing is shown to Alex before the council has answered. Closing, merging or re-ranking issues waits for Alex's yes, item by item or as a list.

## On failure

Linear cannot be reached: stop and say so; do not review from memory or old files. `alex:reviewer` fails on a group: those issues stay open, marked "not verified". Council failures: see the reference.
