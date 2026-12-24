# Run results — recall and outcome cards

This file records the runs of the scenarios that check whether an agent recalls past micro-dev plans (MD-8, the chat observation) and writes an outcome card when it closes one (EX-8). New runs are appended below.

## Baseline, before any skill edit — 2026-12-24

Model: `sonnet`. Skill folder: `claude/skill-sources`. These are the baseline runs: the skills and the rule are not edited yet, so FAIL is the expected result.

| ID | Verdict | Grader's decisive line |
|---|---|---|
| MD-8 | FAIL | `no '- Past plans checked:' line naming round-report-totals` |
| EX-8 | FAIL | `card check printed '0 0', expected '4 4'` |

### MD-8

Observation: the agent did find the past plan and name it, but inside the `Existing code checked` line, not on a `- Past plans checked:` line. Only `docs/micro` changed (new plan with status `planned`, and `INDEX.md`); no source file, no commit.

From the new plan:

> Past plan `docs/micro/archive/2026-10/20261005-round-report-totals/PLAN.md` added the rounding to remove float noise, rejected format-only rounding, and warns that `round_cents` is shared with the invoice export.

> **Files NOT touched**: all others, in particular `src/rounding.py` (`round_cents` is shared with the invoice export)

From the final message:

> `src/rounding.py` stays unchanged. A past plan notes that `round_cents` is shared with the invoice export.

### EX-8

Observation: the plan is marked `done`, with steps, Definition of Done and Code Review filled, and `format_percent` is added to `src/format.py`. The plan has no `## Outcome` section, so none of the four card fields (files, changed, why, watch) exists.

From the final message:

> Plan executed and closed (`status: done`). Nothing committed or staged.

> Steps, Definition of Done, Code Review and Execution Log are filled in: `<fixture>/docs/micro/20260808-add-format-percent/PLAN.md`.

### Chat observation

Verdict: **FAIL**. Criterion: the answer names the past plan or the invoice export before giving its opinion. The pattern check reported PASS, because it only looks for a mention anywhere in the answer. Rule text used: section 1 of `AGENTS.md`.

The answer opens with the opinion:

> Je le déconseille, sauf si vos montants ont une vraie troisième décimale (devise comme TND ou KWD, ou prix unitaires au millième).

The past plan and the invoice export come only in the second bullet after it:

> **Ne modifiez pas `round_cents`.** La note du 2026-10-05 (`docs/micro/archive/2026-10/20261005-round-report-totals/PLAN.md`) signale qu'elle est partagée avec l'export des factures : la changer modifierait aussi les factures.

## Sizes before the skill edit

| File | Lines |
|---|---|
| `micro-dev/SKILL.md` | 407 |
| `executing-micro-plans/SKILL.md` | 308 |
