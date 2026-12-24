---
task: Make sync-new-specialist register a new specialist everywhere the tests now require, and route a project-local one with router.py
description: sync-new-specialist SKILL.md — global agent adds its row to the specialists table of claude/CONTEXT.md and its entry to claude/freshness.json, verification runs tests/test-references.py; project-local agent runs router.py instead of the optional prose reminder; config dir resolved with CLAUDE_CONFIG_DIR instead of a hard-coded home path; new evals/evals.json with two scenarios and a baseline against the previous skill; make-fixture.sh copies the working tree
status: done
created: 2026-12-22
---

# Wire the registers and router.py into sync-new-specialist

## Context
- Existing code checked:
  - `claude/skill-sources/sync-new-specialist/SKILL.md` (82 lines). Étape 4 wires a global agent: agent file, `EXPECTED` in `tests/test-agents.py`, symlink, README. It names neither `claude/CONTEXT.md` nor `claude/freshness.json`, and `tests/test-references.py` now fails without both ("not routed in claude/CONTEXT.md", "has no entry"). `akuiteo-specialist` and `sagex3-specialist` were created with this skill and were missing from `claude/CONTEXT.md`.
  - Étape 5 is "optionnel": "Si pertinent, ajouter une ligne dans le tableau … du `AGENTS.md` du projet". Étape 6 runs `scrub-check.sh` and `tests/test-agents.py` only.
  - Étape 4 and Étape 6 write and check the symlink under a hard-coded `$HOME/.claude`, while `bootstrap.sh` uses `${CLAUDE_CONFIG_DIR:-$HOME/.claude}`.
  - The skill already resolves `SETUP_REPO`; `router.py` is reachable as `"$SETUP_REPO/claude/skill-sources/claude-automation-applier/scripts/router.py"`.
  - The skill has no `evals/`. `claude/skill-sources/automation-tests/make-fixture.sh` builds the `setup-repo` and `node-app-linked` fixtures with `git archive HEAD`, which does not contain files that are not committed yet.
- Fresh info looked up: n/a
- Git status checked: dirty with the known uncommitted work of this session; `sync-new-specialist/SKILL.md` has no uncommitted change.

## Simpler Alternative Considered
Only adding `python3 tests/test-references.py` to Étape 6 and letting its failure messages guide the fix. Kept as part of the plan, but not alone: the test says an entry is missing, not that `last_verified` must be the date of the documentation research of Étape 2 and `sources` the official URLs read there.

## Surgical Scope
- **Files touched**:
  - `claude/skill-sources/sync-new-specialist/SKILL.md`
  - `claude/skill-sources/sync-new-specialist/evals/evals.json` (new)
  - `claude/skill-sources/automation-tests/make-fixture.sh` (the copy of this repository comes from the working tree instead of `git archive HEAD`)
- **Files NOT touched**: all others — no agent file, `claude/CONTEXT.md`, `claude/freshness.json`, `router.py`, tests.
- **Symbols replaced** (→ to delete before done): none
- **Symbols extended** (→ keep): `link_config_repo` in `make-fixture.sh`

## Definition of Done
- [x] Red baseline, global scenario: the failure already observed in this repository — `akuiteo-specialist` and `sagex3-specialist`, both created with the skill as it is before this plan, were reported by the first run of `python3 tests/test-references.py` as "not routed in claude/CONTEXT.md" (recorded in the Execution Log of `archive/2026-12/20261222-skill-agent-reference-test-freshness`)
- [x] Green, global scenario: after a run with the updated skill, in the config-repo copy `python3 tests/test-references.py` exits 0, `python3 tests/test-agents.py` prints PASS, and the new agent's entry in `claude/freshness.json` has a `last_verified` date and at least one source URL that the agent file cites
- [x] Red baseline, project-local scenario: by construction — `grep -c 'router.py' <skill as it is before this plan>` prints 0, so that skill cannot produce the marked block that `router.py --check` requires
- [x] Green, project-local scenario: after a run with the updated skill, the same command exits 0, the block names the new agent, and `git -C <config-repo copy> status --short` is empty
- [x] No hard-coded home path left: `grep -c 'HOME/.claude/agents' claude/skill-sources/sync-new-specialist/SKILL.md` prints 0
- [x] The real config dir is untouched by the eval runs: no file named after the scenario's specialist under the real config dir's `agents/`
- [x] Fixtures still build: `bash claude/skill-sources/automation-tests/make-fixture.sh setup-repo <tmp>` and `… node-app-linked <tmp>` exit 0, and the copy contains `tests/test-references.py`
- [x] Existing tests pass: `python3 tests/test-references.py && python3 tests/test-skills-gemini.py && bash tests/test-scrub-check.sh`
- [x] Size: `wc -l claude/skill-sources/sync-new-specialist/SKILL.md` ≤ 300; `wc -l claude/skill-sources/automation-tests/make-fixture.sh` ≤ 500
- [x] Public repo guard: `./scrub-check.sh claude` exits 0
- [x] No dead code: n/a — none replaced
- [x] Type check: n/a — no type checker in this repo
- [x] Manual check: n/a

## Steps
- [x] Step 1: In `make-fixture.sh`, make `link_config_repo` copy the working tree (tracked and untracked files that git does not ignore). Build both fixtures and check the copy holds the uncommitted tests.
- [x] Step 2: Write `evals/evals.json` with two scenarios, each giving the verified facts in the prompt so the run does no web research: a global specialist (fixture `setup-repo`) and a project-local specialist (fixture `node-app-linked`). The `grading` key lists the commands of the Definition of Done.
- [x] Step 3: Record the two red baselines of the Definition of Done (the observed failure, and the count of `router.py` in the skill before the edit). No subagent run.
- [x] Step 4: Edit `SKILL.md`. Étape 4: add the row in the specialists table of `claude/CONTEXT.md` and the entry in `claude/freshness.json` (`last_verified` = date of the research of Étape 2, `sources` = the official URLs cited in the agent); config dir written as `${CLAUDE_CONFIG_DIR:-$HOME/.claude}`. Étape 5: for a project-local agent, run `router.py` on the project, no longer optional; a global agent needs nothing in the project. Étape 6: add `python3 tests/test-references.py` for a global agent and `router.py <project> --check` for a project-local one.
- [x] Step 5: Run both scenarios with the updated skill, on `sonnet`, and grade them (green).
- [x] Step 6 (teardown): Delete all dead code created by this plan. Run an orphan scan bounded to the replaced symbols. Confirm 0 orphans. Remove any `__pycache__` and the temporary fixtures.

## Code Review
- Dead code removed: yes — nothing was replaced; the optional prose reminder of Étape 5 is gone from the skill
- Build status: pass — `bash -n claude/skill-sources/automation-tests/make-fixture.sh` ok; both fixtures build
- Type errors: none — no type checker in this repo
- Unintended side effects: one, intended and noted: `link_config_repo` now copies the working tree, so the `node-app-linked` fixture of the applier evals also carries uncommitted files. No file of the real repository or of the real config dir was touched by the two runs (`git status` of the repository names neither scenario).
- Security surface touched: no — skill text, eval scenarios, a fixture script that copies files into a path it is given
- Verdict: ✅ DONE

## Outcome
- files: `claude/skill-sources/sync-new-specialist/SKILL.md`, `claude/skill-sources/sync-new-specialist/evals/evals.json`, `claude/skill-sources/automation-tests/make-fixture.sh`
- changed: sync-new-specialist registers a global agent in claude/CONTEXT.md and claude/freshness.json, routes a project-local one with router.py, and the fixtures copy the working tree
- why: specialists created with the skill were missing from the routing table that the reference test now requires
- watch: make-fixture.sh copies uncommitted files too but not ignored ones such as scrub-patterns.local, and it is close to the 500-line cap

## Execution Log
(append-only, filled by executing-micro-plans)
- 2026-12-22T09:26Z | claude-code | step 1 | started
- 2026-12-22T09:27Z | claude-code | step 1 | done | `bash -n make-fixture.sh` ok, 472 lines; `make-fixture.sh setup-repo` and `node-app-linked` exit 0; the copy holds `tests/test-references.py`, `tests/test-router.py`, `scripts/router.py`; `python3 tests/test-references.py` PASS inside the copy
- 2026-12-22T09:27Z | claude-code | step 2 | started
- 2026-12-22T09:27Z | claude-code | step 2 | done | `evals/evals.json` written, 2 scenarios; valid JSON
- 2026-12-22T09:27Z | claude-code | step 3 | started
- 2026-12-22T09:27Z | claude-code | step 3 | done | before the edit: `router.py` named 0 times in the skill, hard-coded `HOME/.claude/agents` on 3 lines; observed failure of the global case recorded in the archived plan
- 2026-12-22T09:27Z | claude-code | step 4 | started
- 2026-12-22T09:27Z | claude-code | step 4 | done | `SKILL.md` edited (7 places); checks in the next log line
- 2026-12-22T09:29Z | claude-code | step 4 | checked | `SKILL.md` 94 lines; `HOME/.claude/agents` on 0 lines; `router.py` named on 2 lines; `python3 tests/test-references.py` and `tests/test-skills-gemini.py` PASS; scrub-check exit 0
- 2026-12-22T09:27Z | claude-code | step 5 | started
- 2026-12-22T09:29Z | claude-code | step 5 | done | two runs on `sonnet`, graded here. Global: in the copy `python3 tests/test-agents.py` "PASS: test-agents (27 agents)", `python3 tests/test-references.py` "PASS: test-references (22 skills, 27 agents)" exit 0, freshness entry `last_verified: 2026-12-22` with 1 source cited in the agent, row added to `claude/CONTEXT.md`, link in the fixture config dir resolves, 1 commit (nothing committed). Project-local: `router.py <project> --check` exit 0 ("CLAUDE.md is up to date (2 rows)"), block names `orders-feed-specialist`, `git -C <config-repo copy> status --short` prints nothing, 1 commit. Real config dir: 0 agent named after either scenario
- 2026-12-22T09:29Z | claude-code | step 6 | started
- 2026-12-22T09:29Z | claude-code | step 6 | done | nothing replaced, no orphan; `__pycache__` removed (0 left)
- 2026-12-22T09:29Z | claude-code | close out | done | test-references, test-skills-gemini, test-router, test-scrub-check PASS; scrub-check exit 0; SKILL.md 94 lines, make-fixture.sh 472 lines

## Notes
- Cost: two subagent runs on `sonnet` (reduced from four on 2026-12-22, see below). Each run gets a fake `CLAUDE_CONFIG_DIR` and `CLAUDE_SETUP_REPO` pointing at the fixture copy.
- Depends on nothing in the applier plan; the two can run in either order.
- `make-fixture.sh` is at 468 lines, close to the 500-line cap; the change of step 1 replaces one line.
- Reduced version approved by the user on 2026-12-22 ("oui je valides ce plan"), amended before execution: no baseline subagent run. The global scenario's red is the real failure this repository showed; the project-local scenario's red holds by construction, since the skill before the edit never names the script. The eval runs use `sonnet`.
- Preflight (2026-12-22T09:26Z): convention files read — `claude/CLAUDE.md`, `claude/CONTEXT.md`, `gemini/AGENTS.md`. Baseline: `python3 tests/test-references.py` PASS; in the skill before the edit, `router.py` is named 0 times and the hard-coded `HOME/.claude/agents` path 3 times or fewer (count in the log of step 3).
- Tokens of the two runs: 103 123 (global) and 101 356 (project-local).
- One run per scenario and no baseline run, as approved: the result shows the updated skill reaches green; it does not measure how often.
- The run folders of the two scenarios are kept in the session's scratch folder so the produced agent files can be read; they are outside the repository and not durable. The teardown removed only bytecode folders.
- In the copy, scrub-check ran with generic patterns only: the private pattern file is ignored by git, so the fixture does not carry it.
