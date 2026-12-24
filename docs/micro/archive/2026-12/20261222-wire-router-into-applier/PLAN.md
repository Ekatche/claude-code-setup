---
task: Make claude-automation-applier refresh the project's routing block after it applies a subagent, a skill or a command
description: claude-automation-applier SKILL.md calls scripts/router.py after a project-scope subagent, skill or command item, adds an "Instruction file" line to the receipt and names claude-md-management:claude-md-improver under Pending when the file was created; grade_applier.py and evals.json assertions for app-project-hook-agent (routing block present, router.py --check exit 0, only the instruction file changed outside .claude); skill-creator baseline against the previous skill
status: done
created: 2026-12-22
---

# Wire router.py into claude-automation-applier

## Context
- Existing code checked:
  - `claude/skill-sources/claude-automation-applier/scripts/router.py` exists and is tested (`tests/test-router.py`, 14 cases). Nothing calls it yet.
  - `claude/skill-sources/claude-automation-applier/SKILL.md` (123 lines): section 2 lists where a project scope writes (no instruction file), section 4 applies and verifies one item at a time, section 5 fixes the receipt (one row per requested ID).
  - `claude/skill-sources/automation-tests/grade_applier.py` (298 lines): eval `app-project-hook-agent` (fixture `python-api`, no `CLAUDE.md`) applies `H1` and `A1` and asserts "No file outside .claude/ was created or modified". With the router step, `CLAUDE.md` is created at the project root: that assertion must change with the skill.
  - `claude-md-management:claude-md-improver` audits a `CLAUDE.md`, prints a report and asks before writing. `revise-claude-md` records the learnings of a session. Neither reads `.claude/agents/`.
- Fresh info looked up: n/a — no library or API involved.
- Git status checked: dirty with the known uncommitted work of this session; the three files below are new, uncommitted files of this session.

## Simpler Alternative Considered
A line of prose in the skill ("update the project's CLAUDE.md"). Rejected: that is the reminder `sync-new-specialist` already has, and it produces a hand-written table nobody can check. The step names one command and the receipt gets a fixed line for its result, so leaving it out is visible.

## Surgical Scope
- **Files touched**:
  - `claude/skill-sources/claude-automation-applier/SKILL.md`
  - `claude/skill-sources/automation-tests/grade_applier.py`
  - `claude/skill-sources/claude-automation-applier/evals/evals.json`
- **Files NOT touched**: all others — `router.py` and its test stay as they are; no fixture change (`python-api` has no instruction file, `node-app` has a `CLAUDE.md`; both cases exist already).
- **Symbols replaced** (→ to delete before done): the check `only_claude_dir` in `project_hook_agent` (replaced by a check that allows the instruction file)
- **Symbols extended** (→ keep): `project_hook_agent` (three new checks)

## Definition of Done
- [x] Red baseline: a copy of the run of `app-project-hook-agent` made earlier on 2026-12-22 with the skill as it is before this plan, graded by the updated grader, fails the three new assertions — `python3 claude/skill-sources/automation-tests/grade_applier.py app-project-hook-agent <copy of that run dir>`
- [x] Green: the same eval with the updated skill passes every assertion — `python3 claude/skill-sources/automation-tests/grade_applier.py app-project-hook-agent <with-skill run dir>`
- [x] The routing block is the script's, not hand-written: `python3 claude/skill-sources/claude-automation-applier/scripts/router.py <with-skill project dir> --check` exits 0
- [x] No regression: `app-merge-settings` (a hook only) re-run with the updated skill keeps 12/12, and no routing block appears — `git -C <project dir> status --short CLAUDE.md AGENTS.md` prints nothing
- [x] Assertions in sync: `python3 claude/skill-sources/automation-tests/grade_applier.py --assertions app-project-hook-agent` prints exactly the assertions of that eval in `evals.json`
- [x] Existing tests pass: `python3 tests/test-references.py && python3 tests/test-router.py && python3 tests/test-skills-gemini.py`
- [x] Build passes: `python3 -m py_compile claude/skill-sources/automation-tests/grade_applier.py`
- [x] No dead code: `grep -c 'only_claude_dir' claude/skill-sources/automation-tests/grade_applier.py` prints 0
- [x] Size: `wc -l claude/skill-sources/claude-automation-applier/SKILL.md` ≤ 300; `wc -l claude/skill-sources/automation-tests/grade_applier.py` ≤ 350
- [x] Public repo guard: `./scrub-check.sh claude` exits 0
- [x] Type check: n/a — no type checker in this repo
- [x] Manual check: n/a

## Steps
- [x] Step 1: Snapshot the current skill outside the repo. In `grade_applier.py`, replace `only_claude_dir` with "Outside .claude/, only the instruction file was created or modified" and add: "The instruction file has a routing block that names migration-reviewer", "router.py --check exits 0 on the project", "The receipt names the instruction file". Sync `evals.json` from `--assertions`.
- [x] Step 2: Copy the existing run of `app-project-hook-agent` made with the current skill, grade the copy: the new assertions fail (red). Record the output. No subagent run.
- [x] Step 3: Edit `SKILL.md`. Section 2: the project scope also writes the routing block of the instruction file. Section 4: after the last subagent, skill or command item of a project-scope request, run `python3 <skill dir>/scripts/router.py <project>`, then the same with `--check`; the script chooses the file and writes only its marked block. Section 5: a fixed `Instruction file:` line in the receipt template (file, rows written, exit code of `--check`), omitted when no such item was applied; under *Pending*, `/claude-md-management:claude-md-improver` when the script created the file.
- [x] Step 4: Run `app-project-hook-agent` and `app-merge-settings` with the updated skill, on `sonnet`, and grade them (green, no regression).
- [x] Step 5 (teardown): Delete all dead code created by this plan. Run an orphan scan bounded to the replaced symbols. Confirm 0 orphans. Remove any `__pycache__`.

## Code Review
- Dead code removed: yes — `only_claude_dir` replaced by `only_instruction_file`, 0 reference left
- Build status: pass — `python3 -m py_compile claude/skill-sources/automation-tests/grade_applier.py` exit 0
- Type errors: none — no type checker in this repo
- Unintended side effects: none — the three files of the Surgical Scope changed. The run of the hook-only eval wrote no routing block and its receipt has no `Instruction file:` line. The real config dir has no `migration-reviewer` agent.
- Security surface touched: no — skill text, a grader, eval assertions
- Verdict: ✅ DONE

## Outcome
- files: `claude/skill-sources/claude-automation-applier/SKILL.md`, `claude/skill-sources/automation-tests/grade_applier.py`, `claude/skill-sources/claude-automation-applier/evals/evals.json`
- changed: after a project-scope subagent, skill or command, claude-automation-applier runs router.py and adds an instruction file line to its receipt
- why: router.py existed and nothing called it, so an applied agent or skill was not routed
- watch: the applier only suggests claude-md-improver under Pending and never runs it, and a routing row written by hand is what --check rejects

## Execution Log
(append-only, filled by executing-micro-plans)
- 2026-12-22T09:24Z | claude-code | step 1 | started
- 2026-12-22T09:25Z | claude-code | step 1 | done | `grade_applier.py --assertions app-project-hook-agent` prints 14 assertions, written to `evals.json` (92 → 95 lines); `only_claude_dir` count 0; grader 313 lines
- 2026-12-22T09:25Z | claude-code | step 2 | started
- 2026-12-22T09:25Z | claude-code | step 2 | done | copy of the earlier run graded: "app-project-hook-agent old_skill: 11/14", FAIL on the three new assertions only (no routing block; `router.py --check` exit 1 "stale: CLAUDE.md"; receipt does not name the instruction file)
- 2026-12-22T09:25Z | claude-code | step 3 | started
- 2026-12-22T09:25Z | claude-code | step 3 | done | `SKILL.md` edited (4 places); `python3 tests/test-references.py` PASS
- 2026-12-22T09:25Z | claude-code | step 4 | started
- 2026-12-22T09:27Z | claude-code | step 4 | done | two runs on `sonnet`, graded here: "app-project-hook-agent with_skill: 14/14", "app-merge-settings with_skill: 12/12"; `router.py <project> --check` exit 0 ("CLAUDE.md is up to date (1 rows)"); hook-only project: `git status --short CLAUDE.md AGENTS.md` prints nothing
- 2026-12-22T09:27Z | claude-code | step 5 | started
- 2026-12-22T09:27Z | claude-code | step 5 | done | `only_claude_dir` count 0; `__pycache__` removed (0 left)
- 2026-12-22T09:27Z | claude-code | close out | done | assertions in sync (14), test-references / test-router / test-skills-gemini PASS, build exit 0, SKILL.md 139 lines, grader 313 lines, scrub-check exit 0

## Notes
- Cost: two subagent runs on `sonnet` (reduced from four on 2026-12-22, see below). Eval subagents get a fake `CLAUDE_CONFIG_DIR`; they never read or write the real config dir.
- Design choices to confirm at approval:
  - The applier does not run `claude-md-improver` itself. That skill audits the whole file, asks questions and edits outside the request, while the applier's contract is "nothing else is applied". It is named under *Pending* when the router just created the instruction file, because a file that holds only the routing block lacks the build and test commands. Alternative: invoke it automatically after every apply.
  - `revise-claude-md` is not mentioned by the applier: it records what a working session taught, which is not what an apply produces.
  - User scope gets no project block. When the config dir is managed by a repository, that repository's own tests say which registry to update, which section 2 of the skill already asks to run.
- Reduced version approved by the user on 2026-12-22 ("oui je valides ce plan"), amended before execution: the baseline is the run already made that day with the unchanged skill, re-graded on a copy so the earlier benchmark files are not overwritten; the re-run of `app-global-cross-project` is dropped because the change only concerns the project scope; the eval runs use `sonnet`. The design choices listed above (`claude-md-improver` under *Pending*, no mention of `revise-claude-md`) were approved with it.
- Step 1 does not snapshot the skill: the baseline run already exists.
- Preflight (2026-12-22T09:24Z): convention files read — `claude/CLAUDE.md`, `claude/CONTEXT.md`, `gemini/AGENTS.md`. Baseline: `python3 tests/test-references.py` PASS (22 skills, 26 agents), `python3 tests/test-router.py` PASS (14 cases), both run in the previous turn after the last edit; the eval run to re-grade exists (11/11 with the grader before this plan).
- Measured: red 11/14 with the skill before this plan (the three new assertions), green 14/14 after, one run each. Tokens of the two runs: 113 076 and 106 359. `sonnet` lowers the price per token, not the count: the fixed base of a subagent is still loaded.
- In the green run the receipt carries "Instruction file: `CLAUDE.md` — routing block written (1 row) · `router.py --check` → exit 0" and lists `/claude-md-management:claude-md-improver` under *Pending*, because the script created the file.
- One run per configuration: no variance measured.
- `grade_applier.py` is at 313 lines, above the 300-line target and under the 350 set in the Definition of Done.
