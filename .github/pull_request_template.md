**What / why (one line):**

- [ ] **One adversarial pass** — what would break this, and what did I remove?
- [ ] **Three-model review** — commit everything, then `review.py pr --prelim <my read>` (the seats get the branch diff `origin/main...HEAD`, never stale `origin/main` copies of changed files). Run `review-…` · commit `…` · `review.py status` result (complete / seat missing: which) · rounds: n

_Builds over about a day also:_
- [ ] **Spec before code** — PRD for product builds (`.claude/references/prd-template.md`); ADR or in-repo reference for infra and data-contract changes.
- [ ] **Linear issue linked** — YED-

_Optional:_ Judge run? (only per the artifact-class triggers in `.claude/skills/judge-build/SKILL.md`)
