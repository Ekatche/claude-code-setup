---
task: Router block — show the whole description in the "Quand" column instead of its first sentence
description: router.py first_sentence replaced by when_cell, whole description on one line cut at a word boundary near 240 characters, pipes escaped; tests/test-router.py block_content expectations and a new long-description case; fixes descriptions of the form "Spécialiste X. À invoquer pour …" whose trigger is in the second sentence
status: done
created: 2026-12-22
---

# Router block: whole description in the "Quand" column

## Context
- Existing code checked: `claude/skill-sources/claude-automation-applier/scripts/router.py` builds the cell with `first_sentence` (regex `SENTENCE`, limit `MAX_WHEN = 160`). Finding recorded in the closed plan `archive/2026-12/20261222-project-router-generator`: agent descriptions written as "Spécialiste X. À invoquer pour …" lose their trigger, which sits in the second sentence.
- Fresh info looked up: n/a
- Git status checked: both files are new and uncommitted, written earlier in this session; nothing from another session.

## Simpler Alternative Considered
none — request is already the minimal change

## Surgical Scope
- **Files touched**: `claude/skill-sources/claude-automation-applier/scripts/router.py`, `tests/test-router.py`
- **Files NOT touched**: all others
- **Symbols replaced** (→ to delete before done): `first_sentence`, `SENTENCE`
- **Symbols extended** (→ keep): `MAX_WHEN` (160 → 240)

## Definition of Done
- [x] Build passes: `python3 -m py_compile claude/skill-sources/claude-automation-applier/scripts/router.py tests/test-router.py`
- [x] Tests pass: `python3 tests/test-router.py` prints `PASS: test-router (14 cases)` and exits 0
- [x] Red before green: with the test updated and the script unchanged, `python3 tests/test-router.py` exits 1 on `case_block_content` and `case_long_description_is_cut`
- [x] Whole description kept: `case_block_content` expects both sentences of the agent and of the skill description
- [x] Long description cut: `case_long_description_is_cut` — cell at most 240 characters, ends with "…", cut between two words
- [x] No dead code: `grep -c 'first_sentence\|SENTENCE' claude/skill-sources/claude-automation-applier/scripts/router.py` prints 0
- [x] Existing tests still pass: `python3 tests/test-references.py`
- [x] Public repo guard: `./scrub-check.sh claude tests/test-router.py` exits 0
- [x] Type check: n/a — no type checker in this repo
- [x] Manual check: n/a

## Steps
- [x] Step 1: Update `case_block_content` and add `case_long_description_is_cut` in `tests/test-router.py`. Run the test: red on those two cases.
- [x] Step 2: In `router.py`, replace `first_sentence` and `SENTENCE` with `when_cell`, raise `MAX_WHEN` to 240, update the module docstring. Run the test: green.
- [x] Step 3 (teardown): Delete all dead code created by this plan. Run an orphan scan bounded to the replaced symbols. Confirm 0 orphans. Remove any `__pycache__`.

## Code Review
- Dead code removed: yes — `first_sentence` and `SENTENCE` deleted, 0 reference left in router.py
- Build status: pass — `python3 -m py_compile` on both files exit 0
- Type errors: none — no type checker in this repo
- Unintended side effects: none — only the two files of the Surgical Scope changed. A block written by the earlier version is reported stale by `--check` ("descriptions or models changed") and rewritten on the next run; no project carries such a block yet.
- Security surface touched: no
- Verdict: ✅ DONE

## Outcome
- files: `claude/skill-sources/claude-automation-applier/scripts/router.py`, `tests/test-router.py`
- changed: the routing block shows the whole description on one line, cut at a word boundary near 240 characters, instead of the first sentence
- why: descriptions often give their trigger in the second sentence, which the table lost
- watch: any change to how a cell is rendered, MAX_WHEN included, makes --check report existing project blocks as stale until router.py rewrites them

## Execution Log
(append-only, filled by executing-micro-plans)
- 2026-12-22T09:18Z | claude-code | step 1 | started
- 2026-12-22T09:18Z | claude-code | step 1 | done | `python3 tests/test-router.py` exit 1, FAIL on `case_block_content` and `case_long_description_is_cut` only
- 2026-12-22T09:18Z | claude-code | step 2 | started
- 2026-12-22T09:18Z | claude-code | step 2 | done | `python3 tests/test-router.py` exit 0, "PASS: test-router (14 cases)"
- 2026-12-22T09:18Z | claude-code | step 3 | started
- 2026-12-22T09:18Z | claude-code | step 3 | done | count of `first_sentence` / `SENTENCE` in router.py: 0; `__pycache__` removed (0 left)
- 2026-12-22T09:18Z | claude-code | close out | done | build exit 0, test-router PASS (14 cases), test-references PASS, scrub-check exit 0; router.py 216 lines, test-router.py 208 lines

## Notes
- Approval: the user answered "oui corrige la colonne Quand" on 2026-12-22 to the proposal "description entière, coupée vers 240 caractères".
- Baseline before step 1: `python3 tests/test-router.py` PASS (13 cases).
- Checked on the throwaway project of the earlier plan: the `hubspot-specialist` row now reads "Spécialiste HubSpot CRM API en production (multi-langages). À invoquer pour implémenter un appel CRM, …", cut with "…" between two words.
