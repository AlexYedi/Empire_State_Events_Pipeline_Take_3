---
description: "Plan a sprint, a week, a build order or a set of parallel workstreams. Run this whenever Alex asks for that in plain words (break these into groups of work, what should we do through Monday, sequence this, build a sprint), even when no command is named. Gathers evidence, drafts the plan, has Claude, Gemini and Codex answer the draft, then presents. Not for the steps of one code change."
argument-hint: "[what to plan, and by when]"
---

# /plan

Turn a goal and a pile of work into an order Alex can run, and let three models attack it before Alex sees it. Read-only: it changes nothing outside its work folder.

This replaces Claude Code's built-in `/plan` in this repo. For plan mode, press Shift+Tab.

**Input:** `$ARGUMENTS`, or Alex's request in this conversation: the work, the deadline, the goal. "These" means the items already on the table; list them first so Alex can see what you took in. No deadline given: assume one week and say so.

## 1. Gather evidence

- **The work.** Read each issue or item in full, comments included, not its title. Check whether it is already done, blocked, or replaced by something merged since.
- **Capacity.** What closed in the last two weeks, from merged PRs and closed issues, not from estimates. Compare the plan with that number.
- **Collisions.** Which items touch the same files, tables or decisions. Those cannot run in parallel.
- **What needs Alex.** Merges, decisions, accounts, money. Alex's time is usually the limit, so count it.

## 2. Draft

- The goal in one line, and what will be true at the end that is not true now.
- Lanes that can run at the same time, each with its items in order, its owner (Alex or a session) and what finishes it.
- The first thing to do in each lane, ready to start.
- What Alex has to do and when, in one list.
- What is left out, and why.
- What would make this plan wrong, and the day you would know.

Mark every dependency, size and status **read** (with the source) or **inferred**.

## 3. Council, then present

Read `.claude/references/council-ending.md` and follow every step; the command name is `plan`. Nothing is shown to Alex before the council has answered. Creating or changing issues waits for Alex's yes to the plan.

## On failure

An item you cannot read: list it as unread, do not guess its size. No data on past pace: say so and give no completion forecast. Council failures: see the reference.
