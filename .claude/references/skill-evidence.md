# Do skills load, and do they help?

Measured 1 Jan 2027 for YED-357, on Claude Code 2.1.358 and Opus 5.6 unless stated. Read this before adding a skill, a routing rule or a hook that loads skills. Rerun it when the default model changes.

**Short version.** A short index placed next to each prompt does get the right skill loaded more often. Loading these skills made the answers worse more often than better, so no such hook is wired.

## Do they help?

One question per skill (four for `alex:cto-architect`), 17 in all, covering every skill in the index. Each was answered without the Skill tool and with the skill loaded first, both read-only, both capped at 500 words. Claude, Gemini and Codex ranked the answers blind in a shuffled order. The whole set was run twice with fresh answers.

| Comparison | Judge votes: won / lost / tied | Questions: won / lost / level |
|---|---|---|
| Skill loaded, against no skill: first run | 14 / 34 / 3 | 5 / 12 / 0 |
| Same, second run | 13 / 37 / 1 | 5 / 12 / 0 |
| Both runs together | 27 / 71 / 4 | 3 / 12 / 2 |
| `alex:cto-principal-architect` agent, against no skill (4 questions, one run) | 0 / 12 / 0 | 0 / 4 / 0 |

- **By judge, both runs** (skill won / lost / tied): Claude 9 / 25 / 0, Gemini 6 / 24 / 4, Codex 12 / 22 / 0. All three lean the same way.
- **How sure:** 3 questions against 12 is unlikely to be chance (two-sided sign test, p = 0.035), but single answers are noisy: 6 of the 17 questions changed sides between runs. Read the total, not one skill's row.
- **The skill came out ahead on** `supervisor` and `missed-run` (`alex:cto-architect`) and the PRD question (`alex:writing-prds`).
- **Limits:** a 500-word cap; single questions, not long builds; the judges are models, and one of them is the model that wrote the answers. Skills that hold steps, file formats or private context (the repo's own pipeline skills) were not tested, and this says nothing about them.

## Do they load?

Headless, read-only sessions, two turns, one run per prompt. "With the index" means the 14-row table in `.claude/scripts/skill_routing_index.md` printed by a UserPromptSubmit hook.

| Prompts | Without | With the index |
|---|---|---|
| Fresh session, 28 held-out prompts written by Codex, which did not see the index | 22 of 28 | 27 of 28 |
| Late in 3 real long sessions, 8 of those held-out prompts in each (random sample) | 16 of 24 | 22 of 24 |
| Late in the same sessions, 6 in-house prompts in each (wording closer to the index) | 10 of 18 | 18 of 18 |
| Fresh session with the Agent tool available, 12 prompts | 11 of 12, no agent dispatched | 12 of 12, no agent dispatched |
| No skill expected: fresh, 13 prompts; late, 4 in each session | 13 of 13; 12 of 12 | 13 of 13; 12 of 12 |

- Restoring every description to the skill listing cost about 23,000 tokens and changed nothing (Fable 5.2, 16 of 20 either way).
- Skills called across every project on the laptop in December: 3 of the plugin's 189 (`skill_use_report.py`).

## Repeat it

```
python3 .claude/scripts/skill_quality_eval.py run --cases .claude/scripts/skill_quality_cases.json
python3 .claude/scripts/skill_routing_eval.py run --arm off --cases .claude/scripts/skill_routing_cases_heldout.json .claude/scripts/skill_routing_cases_guard.json --extra-arg=--model --extra-arg=claude-opus-5-6
```

Add `--prompt-suffix .claude/scripts/skill_routing_index.md` to the second one for the index arm. The nine quality questions on the other skills are the held-out cases whose id ends in `-2`. The late runs add `--extra-arg=--resume --extra-arg=<session-id> --extra-arg=--fork-session`; those sessions are private and stay on the laptop. The first quality run and the agent comparison used a scratch version of `skill_quality_eval.py` with the same prompts and near-identical judging text; the second run used the script as committed.
