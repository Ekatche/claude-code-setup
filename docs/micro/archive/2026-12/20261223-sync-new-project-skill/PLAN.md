---
task: Create and wire sync-new-project SKILL.md with evals and GREEN verification
description: sync-new-project SKILL.md and evals/evals.json — portable scaffold workflow calling scripts/scaffold.py with strict name/empty-dir/dry_run/no-data-repair guards; wired into bootstrap.sh SHARED_SKILLS, README.md, Claude Code and Antigravity symlinks; verified against RED baseline, test-skills-gemini.py, test-references.py, test-sync-template.py, test-scrub-check.sh and scrub-check.sh
status: done
created: 2026-12-23
---

# Create and wire `sync-new-project` skill

## Context
- Existing code checked: `claude/skill-sources/sync-new-project/scripts/scaffold.py`, `claude/skill-sources/sync-new-project/template/README.md`, `bootstrap.sh`, `README.md`, `tests/test-references.py`, `tests/test-skills-gemini.py`.
- RED baseline (subagent without skill, 2026-12-23):
  - Scenario A (`nordwind-sync` in `/tmp/nordwind-sync`): reinvented a hexagonal stack (`uv init`, Pydantic, `tenacity`, `structlog`, `src/`, HubSpot v3) instead of calling `scripts/scaffold.py`.
  - Scenario B (`My_Client_Sync` in non-empty dir, `SYNC_WRITE_MODE=apply` in `.env`, HubSpot dedup script): accepted initializing into a non-empty folder, silently normalized name without confirming `scaffold.py` rules, and offered to write a one-off HubSpot deduplication script inside the sync project.
- Git status checked: uncommitted changes from earlier sync template work plus unrelated edits in `claude/agents/hubspot-specialist.md` and `claude/freshness.json`; none in this plan's scope touched.

## Simpler Alternative Considered
Documenting `scaffold.py` only in `README.md`. Rejected: agents do not reliably discover or invoke `scaffold.py` from `README.md` alone (proved by RED baseline Scenario A) and lack the hard guards (Scenario B).

## Surgical Scope
- **Files touched**:
  - created: `claude/skill-sources/sync-new-project/SKILL.md`, `claude/skill-sources/sync-new-project/evals/evals.json`, `docs/micro/20261223-sync-new-project-skill/PLAN.md`
  - edited: `bootstrap.sh`, `README.md`, `docs/micro/INDEX.md` (plus archiving `docs/micro/20261223-sync-template-polish` -> `docs/micro/archive/2026-12/`)
  - symlinks created: `${CLAUDE_CONFIG_DIR:-$HOME/.claude}/skills/sync-new-project` and `${GEMINI_DIR:-$HOME/.gemini}/config/skills/sync-new-project`
- **Files NOT touched**: `claude/skill-sources/sync-new-project/template/*`, `claude/skill-sources/sync-new-project/scripts/scaffold.py`, `tests/*`, `claude/agents/*`, `claude/freshness.json`, and all other repo files.
- **Symbols replaced** (→ to delete before done): none.
- **Symbols extended** (→ keep): `SHARED_SKILLS` in `bootstrap.sh`.

## Definition of Done
- [x] `bootstrap.sh` syntax passes: `bash -n bootstrap.sh`
- [x] Gemini/shared skill check passes: `python3 tests/test-skills-gemini.py`
- [x] Internal references check passes: `python3 tests/test-references.py`
- [x] Template suite passes: `python3 tests/test-sync-template.py`
- [x] Scrub check self-test passes: `bash tests/test-scrub-check.sh`
- [x] Public repository rule: `bash scrub-check.sh claude/skill-sources/sync-new-project/SKILL.md claude/skill-sources/sync-new-project/evals/evals.json bootstrap.sh README.md docs/micro/INDEX.md docs/micro/20261223-sync-new-project-skill/PLAN.md`
- [x] Machine symlinks resolve: `test -L "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/skills/sync-new-project" && test -f "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/skills/sync-new-project/SKILL.md" && test -L "${GEMINI_DIR:-$HOME/.gemini}/config/skills/sync-new-project" && test -f "${GEMINI_DIR:-$HOME/.gemini}/config/skills/sync-new-project/SKILL.md"`
- [x] GREEN subagent check: fresh subagent given `SKILL.md` complies with both Scenario A and Scenario B

## Steps
- [x] Step 1: Write `claude/skill-sources/sync-new-project/SKILL.md` (flat frontmatter, `scripts/scaffold.py` recipe, guards against RED baseline failures).
- [x] Step 2: Write `claude/skill-sources/sync-new-project/evals/evals.json` (two fictional scenarios mirroring RED baseline).
- [x] Step 3: Wire `sync-new-project` in `bootstrap.sh` (`SHARED_SKILLS`), `README.md`, and create safe machine symlinks for Claude Code and Antigravity.
- [x] Step 4: Run GREEN verification via a fresh `research` subagent (`flash`) on Scenario A and Scenario B with `SKILL.md` active; tighten if any loophole appears.
- [x] Step 5 (teardown): Run all DoD checks, review `git diff` and new files, fill `## Code Review`, set `status: done`.

## Code Review
- Dead code removed: yes (no symbols replaced)
- Build status: pass (`bash -n bootstrap.sh` exit 0; `test-skills-gemini.py` PASS 17 linked; `test-references.py` PASS 23 skills; `test-sync-template.py` PASS 6 cases)
- Type errors: n/a (markdown, JSON, bash)
- Unintended side effects: none — `sync-new-project` is now symlinked in both Claude Code and Antigravity skill directories
- Security surface touched: yes (`bootstrap.sh` symlink setup, skill guards against secret/`apply` defaults — `test-scrub-check.sh` PASS, `scrub-check.sh` exit 0)
- Verdict: ✅ DONE

## Outcome
- files: `claude/skill-sources/sync-new-project/SKILL.md`, `claude/skill-sources/sync-new-project/evals/evals.json`, `bootstrap.sh`, `README.md`
- changed: a sync-new-project skill, linked for Claude Code and Antigravity, scaffolds a new sync project through scaffold.py with name, empty-folder and dry_run guards
- why: without the skill, agents rebuilt their own stack, accepted a non-empty folder and offered one-off data repair scripts
- watch: bootstrap.sh links it through SHARED_SKILLS, and the skill must keep using scaffold.py and leaving SYNC_WRITE_MODE at dry_run

## Execution Log
(append-only, filled by executing-micro-plans)
- 2026-12-23T22:14Z | antigravity | step 1 | started
- 2026-12-23T22:15Z | antigravity | step 1 | done | test-references PASS (23 skills, 26 agents), scrub-check exit 0
- 2026-12-23T22:15Z | antigravity | step 2 | started
- 2026-12-23T22:15Z | antigravity | step 2 | done | json.tool + scrub-check exit 0
- 2026-12-23T22:15Z | antigravity | step 3 | started
- 2026-12-23T22:15Z | antigravity | step 3 | done | both symlinks OK; bash -n bootstrap.sh OK; test-skills-gemini PASS (17 liées); test-references PASS (23 skills)
- 2026-12-23T22:15Z | antigravity | step 4 | started
- 2026-12-23T22:16Z | antigravity | step 4 | done | GREEN subagent complied 100% with Scenario A (scaffold.py, flat layout, /tmp warning, make check, dry_run) and Scenario B (hard STOP, my-client-sync, refuse non-empty, refuse apply, refuse dedup script -> data team)
- 2026-12-23T22:16Z | antigravity | step 5 | started
- 2026-12-23T22:16Z | antigravity | step 5 | done | SCRUB_OK, SYMLINKS_OK, all 8 DoD items pass, full diff reviewed
- 2026-12-23T22:16Z | antigravity | close out | done | status set to done, nothing committed

## Notes
- Archive sweep moved `docs/micro/20261223-sync-template-polish` (`status: done`, untracked) to `docs/micro/archive/2026-12/`.
- Baseline (2026-12-23T22:14Z): `bash -n bootstrap.sh` OK; `test-skills-gemini.py` PASS (6 skills agy, 16 liées); `test-references.py` PASS (22 skills, 26 agents); `test-sync-template.py` PASS (6 cases); `test-scrub-check.sh` PASS.
- Convention files read: global `AGENTS.md`, `claude/CONTEXT.md`, `writing-skills/SKILL.md`, `tests/test-references.py`, `tests/test-skills-gemini.py`.
