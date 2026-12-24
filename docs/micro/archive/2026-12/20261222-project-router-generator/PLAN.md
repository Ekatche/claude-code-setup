---
task: Generate and check the agent and skill routing block of a project's instruction file
description: router.py script in claude-automation-applier/scripts reads a project's .claude/agents, .claude/skills and .claude/commands frontmatter and writes a marked routing block (need, agent or skill, model alias) into the project's AGENTS.md or CLAUDE.md; --check mode exits 1 when the block is stale; tests/test-router.py on fixtures; CI workflow; README
status: done
created: 2026-12-22
---

# Project router generator

## Context
- Existing code checked:
  - `claude/skill-sources/sync-new-specialist/SKILL.md:73` only says "Si pertinent, ajouter une ligne dans le tableau *Agents disponibles — qui invoquer quand* du `AGENTS.md` du projet": a prose reminder, optional, with no check. Nothing else in the repo writes a project's instruction file.
  - `claude-md-management:claude-md-improver` audits the quality of `CLAUDE.md` files (commands, architecture, currency) and `revise-claude-md` adds the learnings of a session. Neither reads `.claude/agents/` or `.claude/skills/`, so neither can produce or check a routing table. They stay in charge of the rest of the file; this plan only owns the marked block.
  - `claude/skill-sources/claude-automation-recommender/scripts/inventory.py` already parses agent and skill frontmatter of a project (stdlib only): the same flat parser shape is reused, not imported, because the applier must work without the recommender's script path.
  - `tests/test-references.py` (closed plan `20261222-skill-agent-reference-test-freshness`) holds the model alias rule; the router prints each agent's `model` as written.
- Fresh info looked up: project locations checked against the official Claude Code documentation on 2026-12-22 (recorded in `claude-automation-recommender/references/subagents.md` and `skills.md`): `.claude/agents/<name>.md`, `.claude/skills/<name>/SKILL.md`. Claude Code loads `CLAUDE.md`; `AGENTS.md` reaches it only through an `@AGENTS.md` import.
- Git status checked: dirty with known uncommitted work of this session; none of the files below carries changes from another session except `README.md` and `.github/workflows/ci.yml`, edited by the closed plan above and kept.

## Simpler Alternative Considered
Letting the applier write the table by hand each time, guided by prose. Rejected: a hand-written table cannot be checked for staleness, and the same request produces a different table each run. A generated block between markers is either identical to what the script prints or it is stale.

## Surgical Scope
- **Files touched**:
  - `claude/skill-sources/claude-automation-applier/scripts/router.py` (new)
  - `tests/test-router.py` (new)
  - `.github/workflows/ci.yml` (one step, two scrub-check arguments)
  - `README.md` (one bullet)
- **Files NOT touched**: all others — in particular no `SKILL.md` (wiring the script into `claude-automation-applier` and `sync-new-specialist`, with its eval, is the next plan), no instruction file of this repo, no file of any other project.
- **Symbols replaced** (→ to delete before done): none
- **Symbols extended** (→ keep): none

## Definition of Done
- [x] Build passes: `python3 -m py_compile claude/skill-sources/claude-automation-applier/scripts/router.py tests/test-router.py`
- [x] Tests pass: `python3 tests/test-router.py` prints `PASS: test-router` and exits 0
- [x] Target file rule, each case one test: markers already present in a file → that file; else `AGENTS.md` when `CLAUDE.md` imports it with `@AGENTS.md`; else `CLAUDE.md`, created when missing
- [x] Block content, one test: one row per file of `.claude/agents/`, `.claude/skills/*/SKILL.md` and `.claude/commands/`, with name, kind, model alias for agents, and the first sentence of `description`; rows sorted by kind then name
- [x] Idempotent, one test: a second run changes nothing (`--check` exits 0 right after a write)
- [x] Stale detection, one test: after adding an agent file, `--check` exits 1 and names it; after removing one, `--check` exits 1
- [x] Text outside the markers is byte-identical after a write, one test
- [x] Fail-closed, one test: an agent file without closed frontmatter makes the script exit 2 and name the file, and nothing is written
- [x] No project without agents, skills or commands gets a block: the script exits 0 and writes nothing, one test
- [x] Existing tests still pass: `python3 tests/test-references.py && python3 tests/test-agents.py && python3 tests/test-skills-gemini.py`
- [x] Public repo guard: `./scrub-check.sh claude gemini manifest.json README.md PREREQUISITES.md tests/test-router.py` exits 0
- [x] Size limits: `wc -l claude/skill-sources/claude-automation-applier/scripts/router.py tests/test-router.py` — each ≤ 300 lines; no function over 50 lines
- [x] No dead code: n/a — none replaced
- [x] Type check: n/a — no type checker in this repo
- [x] Manual check: n/a

## Steps
- [x] Step 1: Write `tests/test-router.py` first (stdlib, temporary project directories built by the test, one test per Definition of Done item). Run it: it fails because the script does not exist.
- [x] Step 2: Write `router.py` — `python3 router.py <project> [--check]`. Pure functions for parsing, row building, block rendering and target choice; one small I/O function that reads and writes. Markers `<!-- claude-router:start -->` and `<!-- claude-router:end -->`, with one line inside saying the block is generated and how to regenerate it.
- [x] Step 3: Run `python3 tests/test-router.py` until green.
- [x] Step 4: Add the CI step and scrub-check arguments; add the README bullet.
- [x] Step 5 (teardown): Delete all dead code created by this plan. Run an orphan scan bounded to the replaced symbols. Confirm 0 orphans. Remove any `__pycache__`.

## Code Review
- Dead code removed: yes — nothing was replaced; bytecode folders removed
- Build status: pass — `python3 -m py_compile` on both new files exit 0
- Type errors: none — no type checker in this repo
- Unintended side effects: none — `git status` shows the four files of the Surgical Scope and this plan; `.github/workflows/ci.yml` gains one step and one scrub-check argument, `README.md` one bullet. No `SKILL.md` and no instruction file of this repo was edited. The script was also run once on a throwaway project in the session's scratch folder, outside the repo.
- Security surface touched: no — the script reads frontmatter and rewrites one marked block of a Markdown file inside the project path it is given
- Verdict: ✅ DONE

## Outcome
- files: `claude/skill-sources/claude-automation-applier/scripts/router.py`, `tests/test-router.py`, `.github/workflows/ci.yml`, `README.md`
- changed: router.py writes a marked routing block of a project's agents, skills and commands into its instruction file, and --check reports a stale block
- why: the routing table of a project was only a prose reminder that nothing wrote or checked
- watch: the script owns only the text between its markers, and commands in subfolders of .claude/commands/ are not listed

## Execution Log
(append-only, filled by executing-micro-plans)
- 2026-12-22T09:12Z | claude-code | step 1 | started
- 2026-12-22T09:14Z | claude-code | step 1 | done | `python3 tests/test-router.py` exit 1, 13 FAIL lines, script absent (red)
- 2026-12-22T09:14Z | claude-code | step 2 | started
- 2026-12-22T09:14Z | claude-code | step 2 | done | `router.py` written, 224 lines
- 2026-12-22T09:14Z | claude-code | step 3 | started
- 2026-12-22T09:14Z | claude-code | step 3 | done | `python3 tests/test-router.py` exit 0, "PASS: test-router (13 cases)" on the first run
- 2026-12-22T09:14Z | claude-code | step 4 | started
- 2026-12-22T09:14Z | claude-code | step 4 | done | `.github/workflows/ci.yml` parses (9 steps, last one runs `python3 tests/test-router.py`), `tests/test-router.py` in the scrub-check arguments; README 125 lines
- 2026-12-22T09:14Z | claude-code | step 5 | started
- 2026-12-22T09:14Z | claude-code | step 5 | done | no symbol replaced, so no orphan to scan; `__pycache__` folders removed (0 left)
- 2026-12-22T09:14Z | claude-code | close out | done | full Definition of Done re-run in one pass: build exit 0, `PASS: test-router (13 cases)`, existing tests PASS, scrub-check exit 0, router.py 216 lines, test-router.py 197 lines, longest function 20 lines

## Notes
- Design choices made without the user, to confirm at approval:
  - The block lists what lives in the project (`.claude/agents`, `.claude/skills`, `.claude/commands`). Global agents and skills are already routed by the user-level instruction file loaded in every project; repeating them in each project would cost tokens in every session and drift.
  - The script never edits text outside the markers. Quality of the rest of the file stays with `claude-md-improver`; session learnings stay with `revise-claude-md`.
- Next plan, not written yet because it depends on this script's interface: call `router.py` from `claude-automation-applier` after any subagent or skill item is applied (receipt row for the instruction file, then `claude-md-improver` when the plugin is installed), replace the prose reminder of `sync-new-specialist/SKILL.md:73` with the same call, and add an applier eval with its baseline run.
- Approval: the user answered "oui exécute le plan du routeur" on 2026-12-22, after the two design choices above were put to them.
- Critical review before execution: (1) the plan says "two scrub-check arguments" in CI; only `tests/test-router.py` is needed, `router.py` sits under `claude/`, already scanned. (2) Target rule refined inside the script, same intent: a project whose instruction file is `.claude/CLAUDE.md` (a documented location) gets the block there instead of a new root `CLAUDE.md`. (3) Commands in subfolders of `.claude/commands/` are not listed: how their name is spelled when invoked was not checked against the documentation.
- Preflight (2026-12-22T09:12Z): convention files read — `claude/CLAUDE.md`, `claude/CONTEXT.md`, `gemini/AGENTS.md` (none at the repo root). Baseline: `python3 tests/test-references.py`, `tests/test-agents.py`, `tests/test-skills-gemini.py` PASS; scrub-check exit 0; `router.py` and `tests/test-router.py` do not exist yet.
- Definition of Done items map to test cases: target rule → `target_keeps_file_with_markers`, `target_agents_when_imported`, `target_claude_when_not_imported`, `target_dot_claude_file`, `target_created_when_missing`; block content → `block_content`; idempotent → `idempotent`; stale detection → `stale_after_add_and_remove`, `stale_when_block_missing`; text outside the markers → `text_outside_markers_untouched`; fail-closed → `fail_closed_on_broken_agent`, `fail_closed_on_broken_markers`; nothing to route → `nothing_to_route`.
- Finding from a run on a throwaway project built from this repo's own agents, not fixed because the Definition of Done asks for the first sentence: descriptions written as "Spécialiste X. À invoquer pour …" put the trigger in the second sentence, so the "Quand" column shows what the agent is, not when to call it. Proposed change, to decide with the user: the whole description, cut at about 240 characters.
- The block's heading, intro and column titles are in French, like the instruction files they are written into; row content comes from the project's own files.
- `first_sentence` cuts at the first `.`, `!` or `?` followed by a space, so an abbreviation such as "e.g." ends the cell early.
- The new tests need no external service: stdlib only, temporary directories.
