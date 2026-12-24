---
task: Document how to adapt sync-new-project for APIs, SQL databases, data warehouses and real-time webhooks
description: sync-new-project SKILL.md, template/README.md and evals/evals.json — broaden trigger description to files/SFTP/FTP, REST/SOAP/GraphQL API, SQL database, data warehouse; add connector adaptation table, lib/state.py reuse in to_hubspot, SFTP removal guidance, and real-time webhook/Postgres boundary
status: done
created: 2026-12-23
---

# Document connector adaptation for `sync-new-project`

## Context
- Existing files checked: `claude/skill-sources/sync-new-project/SKILL.md`, `claude/skill-sources/sync-new-project/template/README.md`, `claude/skill-sources/sync-new-project/evals/evals.json`.
- Gap identified: `SKILL.md` description only mentioned `CSV/SFTP, Python`, so agents could miss triggering it for API/DB/warehouse sync projects, and neither `SKILL.md` nor `template/README.md` explained how to adapt the scaffolded project beyond CSV/SFTP.
- Git status checked: three unrelated pre-existing changes left untouched (`claude/agents/hubspot-specialist.md`, `claude/freshness.json`, `docs/superpowers/specs/2026-12-23-micro-dev-recall-and-digest-design.md`).

## Simpler Alternative Considered
Adding generic REST/SOAP/SQL/warehouse client modules to the template. Rejected: the simple design deliberately avoids speculative code; concise adaptation instructions achieve discovery and guidance with zero extra Python lines.

## Surgical Scope
- **Files touched**:
  - edited: `claude/skill-sources/sync-new-project/SKILL.md`, `claude/skill-sources/sync-new-project/template/README.md`, `claude/skill-sources/sync-new-project/evals/evals.json`, `docs/micro/INDEX.md`
  - created: `docs/micro/20261223-sync-new-project-connectors-guide/PLAN.md`
  - moved via `git mv`: `docs/micro/20261223-sync-new-project-skill` -> `docs/micro/archive/2026-12/20261223-sync-new-project-skill`
- **Files NOT touched**: all Python files in `claude/skill-sources/sync-new-project/template/`, `scripts/scaffold.py`, `bootstrap.sh`, `README.md`, `tests/*`, `claude/agents/*`, `claude/freshness.json`, and all other repo files.
- **Symbols replaced** (→ to delete before done): none.
- **Symbols extended** (→ keep): none (docs & evals only).

## Definition of Done
- [x] `evals.json` is valid JSON: `python3 -m json.tool claude/skill-sources/sync-new-project/evals/evals.json > /dev/null`
- [x] Gemini/shared skill check passes: `python3 tests/test-skills-gemini.py`
- [x] Internal references check passes: `python3 tests/test-references.py`
- [x] Template suite passes: `python3 tests/test-sync-template.py`
- [x] Public repository rule: `bash scrub-check.sh claude/skill-sources/sync-new-project/SKILL.md claude/skill-sources/sync-new-project/template/README.md claude/skill-sources/sync-new-project/evals/evals.json docs/micro/INDEX.md docs/micro/20261223-sync-new-project-connectors-guide/PLAN.md`
- [x] GREEN subagent check: fresh subagent given updated `SKILL.md` and `template/README.md` adapts `polar-sync` cleanly for REST API + DB/warehouse and flags HTTP + Postgres for concurrent webhooks

## Steps
- [x] Step 1: Update `claude/skill-sources/sync-new-project/SKILL.md` (broader description, updated overview, concise connector adaptation table).
- [x] Step 2: Update `claude/skill-sources/sync-new-project/template/README.md` (generalized intro + `## Adapting to an API, database or data warehouse` bullets).
- [x] Step 3: Add `snp-api-warehouse-adaptation` eval (`id: 2`) to `claude/skill-sources/sync-new-project/evals/evals.json`.
- [x] Step 4: Run GREEN verification via a fresh `research` subagent (`flash`) on `polar-sync` (API + DB/warehouse + concurrent webhooks).
- [x] Step 5 (teardown): Run all DoD checks, read `git diff`, fill `## Code Review`, set `status: done`.

## Code Review
- Dead code removed: yes (no symbols replaced)
- Build status: pass (`test-skills-gemini.py` PASS 17 linked; `test-references.py` PASS 23 skills; `test-sync-template.py` PASS 6 cases; `json.tool` exit 0)
- Type errors: n/a (markdown and JSON only)
- Unintended side effects: none — documentation and evals only; `git mv` staged only the archive move of `20261223-sync-new-project-skill`
- Security surface touched: no (documentation and evals only; `scrub-check.sh` exit 0)
- Verdict: ✅ DONE

## Outcome
- files: `claude/skill-sources/sync-new-project/SKILL.md`, `claude/skill-sources/sync-new-project/template/README.md`, `claude/skill-sources/sync-new-project/evals/evals.json`
- changed: the sync-new-project skill now triggers for API, SQL database and data warehouse sources too, and it and the template README say how to adapt the scaffolded project to them
- why: the description only named CSV/SFTP, so agents could miss the skill for other kinds of source and had no adaptation guidance
- watch: the template covers scheduled polling only (one scheduler worker, JSON cursors); real-time webhooks or several workers need an HTTP receiver and Postgres, so do not present them as supported

## Execution Log
(append-only, filled by executing-micro-plans)
- 2026-12-23T22:50Z | antigravity | step 1 | started
- 2026-12-23T22:50Z | antigravity | step 1 | done | test-skills-gemini PASS, test-references PASS (23 skills), scrub-check exit 0
- 2026-12-23T22:50Z | antigravity | step 2 | started
- 2026-12-23T22:51Z | antigravity | step 2 | done | test-sync-template PASS (6 cases), scrub-check exit 0
- 2026-12-23T22:51Z | antigravity | step 3 | started
- 2026-12-23T22:51Z | antigravity | step 3 | done | json.tool + scrub-check exit 0
- 2026-12-23T22:51Z | antigravity | step 4 | started
- 2026-12-23T22:51Z | antigravity | step 4 | done | GREEN subagent hit every point: scaffold.py, /tmp warning, lib/<system>.py + lib/db.py/lib/warehouse.py, lib/state.py reuse, flatten dict[str,str], remove lib/files.py + paramiko keeping lib/csvfile.py, HTTP receiver + Postgres for concurrent webhooks
- 2026-12-23T22:51Z | antigravity | step 5 | started
- 2026-12-23T22:51Z | antigravity | step 5 | done | SCRUB_OK, all 6 DoD items pass, full diff reviewed
- 2026-12-23T22:51Z | antigravity | close out | done | status set to done, nothing committed

## Notes
- Archive sweep moved tracked `docs/micro/20261223-sync-new-project-skill` (`status: done`) to `docs/micro/archive/2026-12/` via `git mv`.
- Baseline (2026-12-23T22:50Z): `test-skills-gemini.py` PASS (6 skills agy, 17 liées); `test-references.py` PASS (23 skills, 26 agents); `test-sync-template.py` PASS (6 cases).
- Convention files read: global `AGENTS.md`, `claude/CONTEXT.md`, `tests/test-references.py`.
