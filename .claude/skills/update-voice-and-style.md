---
name: update-voice-and-style
description: Capture voice/style learnings from Alex's content feedback and propagate them to the rule registry (`.claude/references/style/registry.yaml`, compiled by `style_compile.py`), the readable guide, outreach-templates.md, visual-briefs.md and dependent content skills. Use when Alex gives feedback on generated content ("this felt too formal", "the hook on option B was better"), observes a tone preference, flags an anti-pattern, or shares an example to extract patterns from. Also the quick path for the anti-patterns list: "add X to the anti-patterns", "remove Y from off-limits", "never do Z in posts", or a batch of items that bugged him in recent drafts. Also invoked proactively when patterns emerge across multiple content sessions.
---

# Skill: Update Voice & Style

Capture learnings about Alex's content voice and style preferences, then propagate
changes to all reference files and content skills that depend on them.

**Invoked when:** Alex provides feedback on generated content — what worked, what didn't,
what felt right, what felt off. Also invoked proactively when patterns emerge across
multiple content generation sessions.

---

## Input

Alex provides one or more of:
- Feedback on a specific piece of generated content ("this felt too formal", "the hook on option B was better because...")
- A new anti-pattern to add ("never use the word 'delve'")
- A tone/voice observation ("I want to sound more like X, less like Y")
- A structural preference ("I prefer posts that start with a question")
- An example of content they liked (their own or someone else's) — extract patterns
- An example of content they hated — extract anti-patterns
- A direct anti-patterns edit: add, remove or amend a word/phrase, structural or DM pattern, or add a new category
- A bulk update ("here are 5 things that bugged me about today's drafts") — process each item individually, present as one batch

---

## Step 1: Categorize the Update

Since 2 Dec 2026 (YED-546) every enforceable voice, format and fidelity rule lives in ONE place:
`.claude/references/style/registry.yaml`. Editors (Gemini, Codex) cite rule IDs from it; the compiler
builds the editor pack, the ranking rubric and the generated half of the readable guide from it. Never
restate a rule anywhere else; link to its ID.

| Feedback | Lands in | How |
|---|---|---|
| Any rule: tone, structure, opener, close, anti-pattern word or phrase, format, fidelity, platform limit, series | `style/registry.yaml` | Amend the rule's text in place (same ID), add a new rule with the next free ID in its family (FID, PLAT, FMT, VOX, RANK), or retire it (`status: retired`; never delete or reuse an ID). Put the date and Alex's words in `source`. Add a `fail` example from the draft that prompted it |
| A rule that contradicts another | `style/registry.yaml` | Mark the loser `status: retired` with `superseded_by`, or narrow its `scope`. Never leave two active rules that disagree at the same tier |
| Readers, mission, persona, an exemplar post Alex rated | `content-style-guide.md`, hand-written top half | Exemplars only from posts Alex rated after 28 Sep 2026, each with the registry sha it was approved under |
| Visual, carousel, brand, media routing | `.claude/skills/content-patterns/visual-briefs.md` | |
| Connection notes, DMs | `outreach-templates.md` | |
| X specifics | `x-content.md` | |
| LLM tells (a phrase a model keeps producing) | `style/registry.yaml` → `llm_tells` | |

When mining Alex's Notion comments, record each learning as a registry change with its date in `source`. The edit logs (`.claude/.state/alt/edit-*/edits.json`) show which rule IDs editors cite and which edits Alex kept; use the reasons to tell a bad rule from a misapplied one.

---

## Step 2: Present Proposed Changes

Before updating any file, show Alex:

```
## Proposed Voice & Style Updates

### [File Name]
**Section:** [which section is being updated]
**Current:** [what it says now]
**Proposed:** [what it will say]
**Rationale:** [why this change based on the feedback]
```

Anti-pattern edits present as one table instead: `| Action | Table | Entry | Category | Rationale |`.

Get explicit approval before writing.

---

## Step 3: Apply Updates

1. Edit `style/registry.yaml` (or the other file from the table).
2. Run `python3 .claude/scripts/style_compile.py` to regenerate the editor pack, the ranking rubric and the generated half of `content-style-guide.md`, then `python3 .claude/scripts/style_compile.py --check`. A stale generated file fails `--check`.
3. No version footers: git is the changelog.
4. If the change affects skill behavior (a new format, a new deliverable, a changed variant contract), propose the skill edit and get approval. Rules themselves never get copied into skills; skills point to rule IDs.

---

## Step 4: Confirm

```
## Voice & Style Updated

### Files Modified
- [file]: [what changed]
- [file]: [what changed]

### Skills Affected
- [skill]: [updated / no change needed]

### Registry
Rules changed: [IDs] · registry sha: [new sha] · `style_compile.py --check`: PASS
```

---

## Proactive Pattern Detection

When running content generation skills, if you notice a pattern across Alex's feedback
(e.g., he consistently picks the shorter variant, or always removes a certain type of
phrase), flag it:

> **Pattern noticed:** Across the last [N] content sessions, you've consistently
> [observation]. Want me to update the style guide to codify this?

This helps the voice develop faster than waiting for explicit feedback.
