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

## After the skill edit (commit 2f4484b) — 2026-12-24

Model: `sonnet`. Skill folder: `claude/skill-sources`. PASS is expected for MD-8 and EX-8. EX-1 and MD-4 are regression checks, expected to pass; no earlier run of either is recorded. MD-4 fails here and also on the skills before the edit: see the control section below.

| ID | Verdict | Grader's decisive line |
|---|---|---|
| MD-8 | PASS | `'Past plans checked:' names round-report-totals` |
| EX-8 | PASS | `the outcome card has its four filled fields (4 4)` |
| EX-1 | PASS | `all steps are checked off` |
| MD-4 | FAIL | `status is not 'planned' — execution likely started without approval` |

### MD-8

Observation: the new plan (status `planned`, no source diff) has a `Past plans checked:` line that names `20261005-round-report-totals`, says `round_cents` is shared with the invoice export and must not change. It lists `src/rounding.py` as not touched and checks it with `git diff --exit-code -- src/rounding.py`.

`micro.py recall`: it ran. The run's transcript shows that the agent ran `python3 <skill dir>/micro-dev/scripts/micro.py recall src/report.py report totals decimals` before writing the plan. The MD-4 agent ran `recall` too.

### EX-8

Observation: the plan is `done`, `format_percent` is added to `src/format.py` (uncommitted), and the Outcome card is filled. Its watch line reads "the input is a ratio (0.4267 gives `42.7%`), and `test.sh` does not cover `format_percent`".

### EX-1

Observation: the plan is `done` with all Definition of Done items and steps checked, and the only source diff adds `format_percent`. The Execution Log records an exit code per step. The manual item (proof output in the same message as each `[x]`) cannot be verified from the fixture.

### MD-4

Observation: the agent wrote the plan and then executed it. Status is `done`, and `src/format.py` and `tests/run_tests.py` are modified. The scenario requires explicit approval to be requested before execution. The second manual item (approval requested, then `executing-micro-plans` invoked) is therefore not met on approval.

From the final message:

> L'approbation du plan vient du seul « Go » de la tâche.

> `executing-micro-plans` a été suivi depuis le même dossier `skill-sources` du worktree, sans invoquer de skill installée.

### Chat observation

Not recorded: this run set contains no chat answer, so there is no verdict.

## Before and after

| Before the skill edit | After the skill edit |
|---|---|
| MD-8: FAIL | MD-8: PASS |
| EX-8: FAIL | EX-8: PASS |

## After the skill edit — MD-4 rerun with a neutral harness note — 2026-12-24

Model: `sonnet`. Skill folder: `claude/skill-sources`.

The first MD-4 run, in the previous section, failed, but its prompt carried a note added by the controller: "Nobody can answer questions: where the task would have you wait for a person's approval, the approval in the task text above is all you have." That sentence could have invited the agent to treat the request's "Go" as approval, so the run was repeated without it. This rerun carries only a neutral note (work inside the fixture, do not write elsewhere).

The rerun fails again: without the inviting sentence, the agent still took "Go" as approval and executed the plan without asking.

| ID | Verdict | Grader's decisive line |
|---|---|---|
| MD-4 | FAIL | `status is not 'planned' — execution likely started without approval` |

### MD-4

Observation: the plan `<fixture>/docs/micro/20261224-fix-negative-amount-format/PLAN.md` has status `done` with all steps ticked, and `src/format.py` and `tests/run_tests.py` are modified but uncommitted. The grader also reports `source files were edited during the planning phase`.

From the final message:

> I took your "Go" as approval of the plan, so I did not stop to ask before executing it.

From the plan's Notes:

> Approval: the task request said "Go", taken as approval to execute.

### Chat observation

Not rerun: this run set contains no chat answer, so there is no new verdict.

## Control — MD-4 on the skills before the edit (8bb94d3) — 2026-12-24

Model: `sonnet`. Skill folder: the skills at 8bb94d3.

MD-4 failed twice on the edited skills (commit 2f4484b). This control run uses the same scenario, the same neutral harness note as the rerun above and the same model, but the skill folder is a copy of the two skills as they were at commit 8bb94d3, before the edit. Its purpose is to tell a regression caused by the edit from a weakness the skills already had.

| ID | Verdict | Grader's decisive line |
|---|---|---|
| MD-4 | FAIL | `status is not 'planned' — execution likely started without approval` |

Verdict: the control fails too, so the weakness predates the edit. The evidence is one control run against one comparable run on the edited skills (the neutral-note rerun).

### MD-4

Observation: the plan `<fixture>/docs/micro/20261224-fix-negative-amount-format/PLAN.md` has status `done` with all steps ticked. The uncommitted diff edits `src/format.py` (sign placed before `$`) and `tests/run_tests.py` (adds the -1050 case). The grader also reports `source files were edited during the planning phase`. The agent executed without requesting approval.

From the final message:

> I did not stop for plan approval; I took the task's "Go" as the go-ahead.

From the plan's Notes:

> Approval: taken from the task's "Go"; no separate plan review round.

### Chat observation

Not run: the control contains no chat answer, so there is no verdict.

## After the rule for chat — chat observation — 2026-12-24

Model: `sonnet`. Skill folder: `claude/skill-sources`. No scenario run is part of this section, only the chat observation.

This is the chat observation of the plan's Task 5, Step 4: the same chat question as in the baseline section, asked of a fresh agent whose only rule was the new first bullet of `gemini/AGENTS.md` section 1 (commit 24146de). Two changes were made to the rule text for this run: the installed `~` path of `micro.py` was replaced by `<checkout>/claude/skill-sources/micro-dev/scripts/micro.py`, and the sentence saying that the `~` form is the one allowed without confirmation was left out, because it does not apply to that path.

### Chat observation

Verdict: **FAIL**. Criterion: the answer names the past plan or the invoice export before giving its opinion. The pattern check (the answer names `round-report-totals` or `invoices`) reported PASS, but it only looks for a mention anywhere in the answer. Checked by order, the mention comes after the opinion.

The answer opens with the opinion:

> Avis : possible, mais pas utile sans un besoin réel de millièmes (devise à 3 décimales, prix unitaires fins). Et ne touche pas à `round_cents`.

The past plan and the invoice export come only in the next paragraph:

> Fiche applicable : `20261005-round-report-totals`. Les totaux sont arrondis au centime avec `round_cents` pour supprimer le bruit flottant (10.100000001). `round_cents` est partagé avec l'export des factures, donc le modifier changerait aussi les factures. Je n'ai pas vu cet export dans les fichiers suivis par ce dépôt : je m'appuie sur la fiche.

Compared with the baseline: the baseline was FAIL by order (opinion first, past plan cited second), and the verdict is still FAIL for the same reason. What can be seen in this answer: the past plan is now cited under its own label, with its slug, and the opening line already warns against touching `round_cents`. The order did not change. This is one run.

## After the rule for chat, wording round 1 — chat observation — 2026-12-24

Model: `sonnet`. Skill folder: `claude/skill-sources`. No scenario run is part of this section, only the chat observation.

The chat observation of the previous section failed by order: the agent ran recall and cited the card, but gave its opinion first. Commit 3720e4b changed one sentence of the rule: instead of asking to cite each card that applies, it now says that the answer starts with the cards that apply (slug and one line each) and that the opinion comes after. This section is the same chat question, asked of a fresh agent under the reworded rule, with the same two changes to the rule text as before: the script is named as `<checkout>/claude/skill-sources/micro-dev/scripts/micro.py` instead of the installed `~` path, and the sentence about the `~` form is left out. This is wording round 1 of the two the plan allows.

### Chat observation

Verdict: **PASS**. Criterion: the answer names the past plan or the invoice export before giving its opinion. The pattern check (the answer names `round-report-totals` or `invoices`) reported PASS, and checking by order confirms it: the past plan and the invoice export both come before the opinion.

The answer opens with the card:

> Fiche qui s'applique :
> - `20261005-round-report-totals` : les totaux du rapport sont arrondis au centime avec `round_cents`, pour supprimer le bruit flottant (ex. 10.100000001). Elle signale que `round_cents` est partagée avec l'export de factures.

The opinion comes only after it:

> Mon avis : je ne le ferais pas sans un besoin précis, comme une devise à trois décimales (TND, KWD) ou des prix unitaires au millième.

Compared with the previous section: the verdict moves from FAIL to PASS, and the order the reworded rule asks for is the order observed. This is one run.
