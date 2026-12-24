---
task: Polish the simple sync project template (nomenclature, deals.py bugs, HubSpot retries, Dockerfile, leftover caches)
description: sync-new-project template polish — delete leftover .pyc-only kit/src/tests dirs; rename mapping key "source" to "erp" (key_source -> key_erp, to_source -> to_erp); fix deals.py per-row ValueError isolation, dry-run reject logging, and hardcoded "deals" (FLOW/PREFIX); handle HubSpot 423/477 retries, decimal Retry-After, and Search pacing; pre-create var/outgoing, var/state, var/rejects in Dockerfile; update tests, README, and simple design spec within line budgets
status: done
created: 2026-12-23
---

# Polish simple sync project template

## Context
- Existing code checked: `claude/skill-sources/sync-new-project/template` (T). Code budget: 1106 / 1150 lines (max file 194 / 200); tests budget: 325 / 350 lines.
- Fresh info looked up: HubSpot retry semantics (423/477, decimal `Retry-After`, Search API 5 req/s without rate-limit headers) already documented in `claude/agents/hubspot-specialist.md`.
- Git status checked: uncommitted changes from the just-archived `20261223-sync-template-direction-folders` task plus two unrelated modified files (`claude/agents/hubspot-specialist.md`, `claude/freshness.json`); the two unrelated files will NOT be touched.
- User explicitly confirmed deleting the four `.pyc`-only leftover directories (`T/kit/`, `T/src/`, `T/tests/kit/`, `T/tests/project/`) and using `micro-dev`.

## Simpler Alternative Considered
Leaving `"source"` and the minor `deals.py` / `hubspot_send.py` gaps as known limits. Rejected because `"source"` in `from_hubspot/` mappings causes an inversion bug in real projects and an unhandled `ValueError` in `deals.py` crashes the entire flow with a traceback.

## Surgical Scope
- **Files touched** (T = `claude/skill-sources/sync-new-project/template`):
  - deleted (directories, `.pyc`-only): `T/kit/`, `T/src/`, `T/tests/kit/`, `T/tests/project/`
  - edited: `T/lib/mapping.py`, `T/mappings/to_hubspot/companies.json`, `T/mappings/from_hubspot/deals.json`, `T/flows/to_hubspot/companies.py`, `T/flows/from_hubspot/deals.py`, `T/lib/hubspot_send.py`, `T/lib/hubspot.py`, `T/docker/Dockerfile`, `T/tests/test_mapping.py`, `T/tests/test_flows.py`, `T/tests/test_hubspot.py`, `T/README.md`, `docs/superpowers/specs/2026-12-23-sync-template-simple-design.md`, `docs/micro/INDEX.md`
  - created: `docs/micro/20261223-sync-template-polish/PLAN.md` (and archived `docs/micro/20261223-sync-template-direction-folders` -> `docs/micro/archive/2026-12/`)
- **Files NOT touched**: `T/lib/config.py`, `T/lib/csvfile.py`, `T/lib/files.py`, `T/lib/state.py`, `T/scheduler.py`, `claude/skill-sources/sync-new-project/scripts/scaffold.py`, `tests/test-sync-template.py`, `claude/agents/hubspot-specialist.md`, `claude/freshness.json`, and all other repo files.
- **Symbols replaced** (→ to delete before done): `Mapping.key_source` → `Mapping.key_erp`; `lib.mapping.to_source` → `lib.mapping.to_erp`; JSON mapping key `"source"` → `"erp"`.
- **Symbols extended** (→ keep): `load_mapping`, `to_hubspot`, `deals._rows`, `deals.run`, `hubspot_send._wait`, `hubspot_send.send`, `hubspot.modified_since`.

## Definition of Done
- [x] Leftover dirs removed: `test ! -e claude/skill-sources/sync-new-project/template/kit && test ! -e claude/skill-sources/sync-new-project/template/src && test ! -e claude/skill-sources/sync-new-project/template/tests/kit && test ! -e claude/skill-sources/sync-new-project/template/tests/project`
- [x] Build passes: `cd claude/skill-sources/sync-new-project/template && uv run ruff check . && uv run ruff format --check .`
- [x] Type check: `cd claude/skill-sources/sync-new-project/template && uv run mypy`
- [x] Tests pass: `cd claude/skill-sources/sync-new-project/template && uv run pytest -q`
- [x] Template suite & budgets pass: `python3 tests/test-sync-template.py`
- [x] No dead code: 0 remaining references to `key_source`, `to_source`, or `"source"` in `T/mappings/`
- [x] Security surface scan: `semgrep scan --config auto claude/skill-sources/sync-new-project/template/lib/mapping.py claude/skill-sources/sync-new-project/template/lib/hubspot_send.py claude/skill-sources/sync-new-project/template/lib/hubspot.py claude/skill-sources/sync-new-project/template/flows/from_hubspot/deals.py`
- [x] Public repository rule: `bash scrub-check.sh <touched files>` exits 0

## Steps
- [x] Step 1: Delete the four `.pyc`-only leftover directories (`T/kit`, `T/src`, `T/tests/kit`, `T/tests/project`) after re-verifying no non-`.pyc` files exist.
- [x] Step 2: Rename `"source"` → `"erp"` (`key_erp`, `to_erp`) across `T/mappings/`, `T/lib/mapping.py`, `T/flows/to_hubspot/companies.py`, `T/flows/from_hubspot/deals.py`, and `T/tests/test_mapping.py`.
- [x] Step 3: Fix `T/flows/from_hubspot/deals.py`: add `PREFIX = "deals"`, replace hardcoded `"deals"` with `FLOW`/`PREFIX`, isolate converter `ValueError` per row via `_convert()`, and add `_report_rejects()` logging refusals in both dry-run and apply modes.
- [x] Step 4: Harden `T/lib/hubspot_send.py` (`423`/`477` retry, finite non-negative decimal `Retry-After`, 2s minimum on `423`), add `_SEARCH_PAUSE = 0.25` in `T/lib/hubspot.py`, and pre-create `var/outgoing`, `var/state`, `var/rejects` in `T/docker/Dockerfile`.
- [x] Step 5: Update `T/tests/test_mapping.py`, `T/tests/test_flows.py`, `T/tests/test_hubspot.py`, `T/README.md`, and `docs/superpowers/specs/2026-12-23-sync-template-simple-design.md` within the line budgets.
- [x] Step 6 (teardown): Run orphan scan for replaced symbols, full DoD commands, `semgrep`, `scrub-check.sh`, and line-by-line diff review.

## Code Review
- Dead code removed: yes (`key_source`, `to_source`, and `"source"` in `mappings/` have 0 remaining references; 4 `.pyc`-only leftover dirs removed)
- Build status: pass (`uv run ruff check .` and `uv run ruff format --check .` exit 0; 19 files formatted)
- Type errors: none (`uv run mypy`: no issues found in 18 source files)
- Unintended side effects: none — mapping contract key `"source"` intentionally renamed to `"erp"` (breaking for any hypothetical project using the old key; none exist yet); `deals.py` now logs refusals in dry-run and isolates converter `ValueError` per record
- Security surface touched: yes (`lib/mapping.py`, `lib/hubspot_send.py`, `lib/hubspot.py`, `flows/from_hubspot/deals.py` — `semgrep scan --config auto --quiet` exit 0)
- Verdict: ✅ DONE

## Outcome
- files: `claude/skill-sources/sync-new-project/template/`, `docs/superpowers/specs/2026-12-23-sync-template-simple-design.md`
- changed: the mapping key source became erp, the deals flow isolates bad records and logs refusals in dry run, HubSpot 423/477 are retried and the image creates its var folders
- why: the simple template had naming leftovers, bugs in deals.py and gaps in HubSpot retry handling
- watch: a mapping key must hold exactly "erp" and "hubspot", and tests/test-sync-template.py caps the template at 1150 code lines and 350 test lines

## Execution Log
(append-only, filled by executing-micro-plans)
- 2026-12-23T22:07Z | antigravity | step 1 | started
- 2026-12-23T22:07Z | antigravity | step 1 | done | verified 0 non-.pyc files, removed kit/ src/ tests/kit/ tests/project/ (test ! -e exit 0)
- 2026-12-23T22:07Z | antigravity | step 2 | started
- 2026-12-23T22:07Z | antigravity | step 2 | done | ORPHANS: 0; ruff, mypy, pytest (20 passed) exit 0
- 2026-12-23T22:07Z | antigravity | step 3 | started
- 2026-12-23T22:08Z | antigravity | step 3 | done | deals.py 140 lines; ruff, format, mypy, pytest (20 passed) exit 0
- 2026-12-23T22:08Z | antigravity | step 4 | started
- 2026-12-23T22:08Z | antigravity | step 4 | done | ruff, format, mypy, pytest (20 passed) exit 0
- 2026-12-23T22:08Z | antigravity | step 5 | started
- 2026-12-23T22:08Z | antigravity | step 5 | done | code=1135/1150, max_file=194/200, tests=344/350; ruff, format, mypy, pytest (21 passed), test-sync-template (6 cases) exit 0
- 2026-12-23T22:08Z | antigravity | step 6 | started
- 2026-12-23T22:09Z | antigravity | step 6 | done | DIRS_GONE_OK; ORPHANS: 0; SCRUB_OK; SEMGREP_OK; full git diff reviewed
- 2026-12-23T22:09Z | antigravity | close out | done | all 8 DoD items pass (code=1135/1150, max_file=194/200, tests=344/350; pytest 21 passed; test-sync-template PASS 6 cases)

## Notes
- Archive sweep moved `docs/micro/20261223-sync-template-direction-folders` (`status: done`) to `docs/micro/archive/2026-12/` via `mv` (note: it was tracked in git, so `git status` shows delete + untracked copy until staged).
- Baseline (2026-12-23T22:07Z): `ruff check .` passed; `ruff format --check .` 19 files already formatted; `mypy` no issues in 18 source files; `pytest -q` 20 passed; `tests/test-sync-template.py` PASS (6 cases).
- Convention files read: global `AGENTS.md` and `claude/CONTEXT.md` (no `AGENTS.md`/`CLAUDE.md` at repo root).
