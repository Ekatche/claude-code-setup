---
task: Split the sync template's flows and mappings into one folder per direction
description: sync-new-project template — move flows/companies.py to flows/to_hubspot/, flows/deals.py to flows/from_hubspot/, mappings/*.json to mappings/to_hubspot/ and mappings/from_hubspot/; FLOW names become to_hubspot.companies and from_hubspot.deals (rejects file, cursor file, log and ERROR lines); scheduler.py imports, Makefile run target, README, pytest tests, tests/test-sync-template.py expected files, simple design spec
status: done
created: 2026-12-23
---

# Split flows and mappings by direction

## Context
- Existing code checked: template at `claude/skill-sources/sync-new-project/template` (T). References to the old paths: `T/scheduler.py:12`, `T/Makefile:11,13`, `T/README.md:8-10,16,23-24,35-36,101,106`, `T/tests/test_flows.py:11` (and its uses of `"deals"` as cursor name and `ERROR companies:`), `T/tests/test_mapping.py:18,29,45`, `T/flows/companies.py:23-24`, `T/flows/deals.py:27-28`, `tests/test-sync-template.py:24-26`. `T/docker/Dockerfile:16-17` copies the two folders whole: no change.
- Fresh info looked up: n/a (file moves, no library API).
- Git status checked: branch `feat/automation-skills-freshness-router` at `e0acdec`; two modified files that are not part of this task (`claude/agents/hubspot-specialist.md`, `claude/freshness.json`) and one untracked obsolete plan; none in scope, none touched.
- Approved by the owner on 2026-12-23: folders named from HubSpot's side (`to_hubspot`, `from_hubspot`), commands `python -m flows.to_hubspot.companies` and `make run FLOW=to_hubspot.companies`, flow name carrying the direction.

## Simpler Alternative Considered
A direction prefix in the file names (`flows/to_hubspot_companies.py`), no folders. Rejected by the owner's request: two folders, so that the two directions are not mixed.

## Surgical Scope
- **Files touched** (T = `claude/skill-sources/sync-new-project/template`):
  - moved: `T/flows/companies.py` -> `T/flows/to_hubspot/companies.py`; `T/flows/deals.py` -> `T/flows/from_hubspot/deals.py`; `T/mappings/companies.json` -> `T/mappings/to_hubspot/companies.json`; `T/mappings/deals.json` -> `T/mappings/from_hubspot/deals.json`
  - new, empty: `T/flows/to_hubspot/__init__.py`, `T/flows/from_hubspot/__init__.py`
  - edited: the two moved flow files (`FLOW`, `MAPPING`, docstring), `T/scheduler.py`, `T/Makefile`, `T/README.md`, `T/tests/test_flows.py`, `T/tests/test_mapping.py`, `tests/test-sync-template.py`, `docs/superpowers/specs/2026-12-23-sync-template-simple-design.md` (the shape block and one rule)
- **Files NOT touched**: `T/lib/*`, `T/docker/*`, `scaffold.py`, all others, and the two foreign modified files.
- **Symbols replaced** (→ to delete before done): none. Module paths `flows.companies` and `flows.deals` disappear with the moves.
- **Symbols extended** (→ keep): `FLOW`, `MAPPING` constants (new values).

## Definition of Done
- [x] Build passes: `cd claude/skill-sources/sync-new-project/template && uv run ruff check . && uv run ruff format --check .`
- [x] Tests pass: `cd claude/skill-sources/sync-new-project/template && uv run pytest -q` (20 passed) and, from the repository root, `python3 tests/test-sync-template.py` (PASS)
- [x] No dead code: old paths gone — `cd claude/skill-sources/sync-new-project/template && test ! -e flows/companies.py && test ! -e flows/deals.py && test ! -e mappings/companies.json && test ! -e mappings/deals.json`
- [x] No stale reference: `python3 docs/micro/20261223-sync-template-direction-folders/stale.py` prints `0`
- [x] Type check: `cd claude/skill-sources/sync-new-project/template && uv run mypy`
- [x] Public repository rule: `bash scrub-check.sh <changed files>` exits 0
- [x] Manual check: in a project scaffolded into the scratchpad, `make run FLOW=to_hubspot.companies` (dry run) logs a line starting with `to_hubspot.companies: mode=dry_run`

## Steps
- [x] Step 1: Move the four files with `git mv`, add the two empty `__init__.py`.
- [x] Step 2: In the two flow files set `FLOW = "to_hubspot.companies"` / `"from_hubspot.deals"`, the new `MAPPING` paths, and a docstring that states the direction. Update `scheduler.py` (imports; job and log names from `FLOW`).
- [x] Step 3: Update `T/tests/test_flows.py`, `T/tests/test_mapping.py`, `T/Makefile`, `T/README.md`, `tests/test-sync-template.py`, the design spec.
- [x] Step 4 (teardown): Run the stale-reference script and the old-path test. Confirm 0 orphans.

## Code Review
- Dead code removed: yes (no symbol replaced; old module and mapping paths are gone, stale-reference script prints 0)
- Build status: pass (`uv run ruff check .`, `uv run ruff format --check .` exit 0)
- Type errors: none (`uv run mypy`: no issues found in 18 source files)
- Unintended side effects: the name of a flow changed, so rejects files, the cursor file (`from_hubspot.deals.json`), log lines and ERROR lines carry the direction; no project uses the template yet. The archive sweep moved the finished plan 20261222-wire-usage-into-recommender to archive/2026-12.
- Security surface touched: no
- Verdict: ✅ DONE

## Outcome
- files: `claude/skill-sources/sync-new-project/template/`, `tests/test-sync-template.py`, `docs/superpowers/specs/2026-12-23-sync-template-simple-design.md`
- changed: the template's flows and mappings sit in one folder per direction, to_hubspot and from_hubspot, and flow names carry the direction
- why: the user wanted each flow's direction, seen from HubSpot, to show in its folder and name
- watch: the flow name is the module path run by make and names the cursor and rejects files, so renaming a flow loses its cursor until a run with --since

## Execution Log
(append-only, filled by executing-micro-plans)
- 2026-12-23T22:01Z | claude-code | step 1 | started
- 2026-12-23T22:01Z | claude-code | step 1 | done | four git mv + two empty __init__.py; old paths absent, new paths present (test exit 0)
- 2026-12-23T22:01Z | claude-code | step 2 | started
- 2026-12-23T22:01Z | claude-code | step 3 | started
- 2026-12-23T22:01Z | claude-code | step 2 | done | ruff check, ruff format --check, mypy exit 0; pytest 20 passed
- 2026-12-23T22:01Z | claude-code | step 3 | done | same run: pytest 20 passed with the new paths
- 2026-12-23T22:01Z | claude-code | step 4 | started
- 2026-12-23T22:01Z | claude-code | step 4 | done | stale.py prints 0; old paths absent (test exit 0)
- 2026-12-23T22:01Z | claude-code | close out | done | pytest 20 passed; ruff, format, mypy exit 0; tests/test-sync-template.py PASS (6 cases); scrub-check exit 0; manual: `make run FLOW=to_hubspot.companies` in a scaffolded project logs `to_hubspot.companies: mode=dry_run read=3 sent=0 rejected=1`

## Notes
- Baseline before the change: pytest 20 passed; stale.py printed 17 (expected).
- Convention files read: the user's global AGENTS.md and CONTEXT.md (no AGENTS.md or CLAUDE.md at the repository root); repository rule applied: scrub-check on changed files.
- Not committed: staging and commit are the owner's call.
- Left in the template folder, outside this task: empty leftover directories of the old kit (`kit/`, `src/`, `tests/kit/`, `tests/project/`) holding only ignored caches; the scaffold does not copy them.
