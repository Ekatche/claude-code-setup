---
task: Add a read-only script that counts which skills, agents, slash commands and shell tools the Claude Code sessions really used
description: usage.py in claude-automation-recommender/scripts reads the session transcripts (projects/*/*.jsonl under CLAUDE_CONFIG_DIR) and counts Skill tool calls (input.skill), Agent tool calls (input.subagent_type), slash commands (<command-name>) and Bash command heads; --project filters on the entry cwd, --days sets the window, --with-subagents includes sidechain entries; lists installed skills and agents never used; prints names and counts only, never prompt text or command arguments; tests/test-usage.py on fabricated transcripts; CI workflow; README
status: done
created: 2026-12-22
---

# Usage reader for skills and agents

## Context
- Why: two needs share one reader. (1) Audit of this repo: nothing says which skills and agents are really used, so nothing supports removing one or choosing which skill gets evals first. (2) User request of 2026-12-22: `claude-automation-recommender` must recommend agents and skills that match how the project is really used. Clarified by the user the same day: the usage "du projet sur lequel je lance la commande", so the reader is always filtered on the project the recommender runs in (`--project`). My reading of "usage": what the sessions run in that project did (which skills, agents, commands and shell tools, how often), next to the codebase evidence the recommender already collects. The wiring into the recommender's SKILL.md is a separate plan, written after this one, because a skill change needs a failing eval first.
- Existing code checked:
  - Transcript format, measured on this machine: one JSON object per line in `<config dir>/projects/<project>/<session>.jsonl`; entries carry `type`, `timestamp`, `cwd`, `isSidechain`; a skill call is a `tool_use` block named `Skill` with `input.skill`; an agent call is a `tool_use` block named `Agent` with `input.subagent_type`; a slash command appears as `<command-name>` in a user entry; subagent transcripts sit in `<project>/<session>/subagents/*.jsonl`. 63 transcripts, 15 projects, oldest 29 days: the window is bounded by transcript retention.
  - `claude/skill-sources/claude-automation-recommender/scripts/inventory.py` — same family (read-only, stdlib, `config_dir()`, `UNREADABLE` instead of a silent gap, values masked). `usage.py` follows it and reuses nothing by import: a skill script must run alone.
  - `claude/skill-sources/claude-automation-applier/scripts/router.py` — precedent for a skill script that is also called from the repo root and documented in README.
- Fresh info looked up: n/a — the transcript format is not a documented contract; the script reports lines it cannot read instead of assuming.
- Git status checked: uncommitted work of the previous plan (hardening, README section) on `feat/automation-skills-freshness-router`; none of it touches the files below except `README.md` and `.github/workflows/ci.yml`, edited by me in this session.

## Simpler Alternative Considered
A one-off count typed in the chat. Rejected: the question comes back every month and for every project the recommender audits; a script gives the same answer twice.

## Surgical Scope
- **Files touched**:
  - `claude/skill-sources/claude-automation-recommender/scripts/usage.py` (new)
  - `tests/test-usage.py` (new)
  - `.github/workflows/ci.yml`
  - `README.md`
- **Files NOT touched**: all others — no `SKILL.md`, no `evals/`, no agent.
- **Symbols replaced** (→ to delete before done): none
- **Symbols extended** (→ keep): none

## Definition of Done
- [x] Build passes: `python3 -m py_compile claude/skill-sources/claude-automation-recommender/scripts/usage.py` (then remove the `__pycache__` folder it creates)
- [x] Tests pass: `python3 tests/test-usage.py`
- [x] Existing tests still pass: `python3 tests/test-references.py && python3 tests/test-inventory.py && python3 tests/test-router.py`
- [x] Real run works: `python3 claude/skill-sources/claude-automation-recommender/scripts/usage.py --days 30` → exit 0, one table per kind
- [x] No prompt text and no command argument in the output: covered by a test case whose transcripts carry bait values in a prompt, in a Bash command and in skill arguments
- [x] File size: `wc -l claude/skill-sources/claude-automation-recommender/scripts/usage.py` → at most 300
- [x] No dead code: n/a — none replaced
- [x] Type check: n/a — no type checker configured in this repo
- [x] Security scan: `semgrep scan --config p/python --metrics off --error claude/skill-sources/claude-automation-recommender/scripts tests/test-usage.py` → exit 0
- [x] Public-repo scrub: `bash scrub-check.sh claude/skill-sources/claude-automation-recommender/scripts/usage.py tests/test-usage.py README.md` → exit 0
- [x] Manual check: n/a — command-line output, covered by the real run

## Steps
- [x] Step 1: Write `tests/test-usage.py` (stdlib). Each case builds a throwaway config dir with fabricated transcripts and runs the real command line. Cases: skill, agent and slash-command counts with sessions and last-use date; `--project` keeps only entries whose `cwd` is the project or below; `--days` drops older entries; sidechain entries left out by default and counted with `--with-subagents`; an installed skill and an installed agent with no call listed as never used; Bash heads reduced to the executable and one subcommand word; bait values in a prompt, a command and skill arguments absent from the output; a broken line reported in an `UNREADABLE` count, exit 0; no `projects` folder → exit 2 with a message. Run it: must fail (script missing).
- [x] Step 2: Write `usage.py`. Three layers: declarative constants; pure functions (`parse_entry`, `in_scope`, `bash_head`, `tally`, `never_used`, `render`); one I/O function that walks the files. Output: `## Skills`, `## Agents`, `## Slash commands`, `## Shell tools` (name | calls | sessions | last used), `## Never used` (installed skills and agents of the config dir, and of the project with `--project`), `## Problems`. Exit 0 report written, 2 nothing readable. Verify: `python3 tests/test-usage.py` → PASS.
- [x] Step 3: `.github/workflows/ci.yml` — one step `python3 tests/test-usage.py`, the test file added to the scrub-check list. `README.md` — one row in "Auditer les skills et les agents" and one in "Équiper un projet". Verify: the workflow parses as YAML and lists 12 steps.
- [x] Step 4: Real run on this machine (`--days 30`), then with `--project` on this repo. Record the row counts, not the rows, in the Execution Log.
- [x] Step 5 (teardown): No symbol replaced. Confirm no `__pycache__` folder left under `claude/skill-sources/` or `tests/`, and no file changed outside Surgical Scope.

## Code Review
- Dead code removed: yes — n/a, new files only, no symbol replaced
- Build status: pass — `py_compile` exit 0
- Type errors: none — no type checker in this repo
- Unintended side effects: none. The script only reads; the two real runs wrote their output to the session scratch folder, not to the repo
- Security surface touched: yes (semgrep run: pass — `semgrep scan --config p/python --metrics off --error` exit 0)
- Verdict: ✅ DONE

## Outcome
- files: `claude/skill-sources/claude-automation-recommender/scripts/usage.py`, `tests/test-usage.py`, `.github/workflows/ci.yml`, `README.md`
- changed: usage.py counts the skills, agents, slash commands and shell tools that session transcripts show were used, and lists the installed skills and agents never used
- why: nothing showed what is really used, so neither removals nor per-project recommendations had evidence
- watch: transcripts can hold secrets, so keep the output to names and counts; the window cannot exceed transcript retention and subagent calls are excluded by default

## Execution Log
(append-only, filled by executing-micro-plans)
- 2026-12-22T11:50Z | claude-code | step 1 | started
- 2026-12-22T11:50Z | claude-code | step 1 | done | `python3 tests/test-usage.py` exit 1, 9 of 9 cases fail (script missing) — red as expected
- 2026-12-22T11:50Z | claude-code | step 2 | started
- 2026-12-22T11:52Z | claude-code | step 2 | done | `python3 tests/test-usage.py` exit 0, PASS: test-usage (9 cases); usage.py 277 lines
- 2026-12-22T11:52Z | claude-code | step 3 | started
- 2026-12-22T11:52Z | claude-code | step 3 | done | ci.yml parses as YAML, 12 steps; README: two table rows and one test line added
- 2026-12-22T11:52Z | claude-code | step 4 | started
- 2026-12-22T11:53Z | claude-code | step 4 | done | real runs exit 0: all projects → 24 skill rows, 17 agent rows, 9 slash-command rows, 15 shell rows, 34 never used, 0 problems (63 transcripts); `--project .` → 4 skill rows, 2 agent rows, 45 never used. Found and fixed: `cd <dir> && <command>` counted as `cd`; test case added first (red), then `bash_head`
- 2026-12-22T11:53Z | claude-code | step 5 | started
- 2026-12-22T11:53Z | claude-code | step 5 | done | no symbol replaced; __pycache__ left: 0; files changed by this plan: usage.py, tests/test-usage.py, ci.yml, README.md (plus docs/micro)
- 2026-12-22T11:53Z | claude-code | step close | done | all Definition of Done items pass in one fresh run

## Notes
- Security surface: yes. Transcripts hold prompts, file contents and command lines, so they can hold secrets. The script prints names and counts only. Semgrep run required.
- Known limits, to state in the script's docstring: the window cannot exceed transcript retention (29 days of history here); zero calls does not prove a skill useless (a rare skill can be critical); a skill used only inside eval subagents is not counted by default.
- Out of scope, each a later plan: (1) wiring `usage.py --project` into the recommender's SKILL.md as a second evidence source, with a failing eval first; (2) questions with known answers for the specialist agents; (3) a warning in `tests/test-references.py` for skills without `evals/evals.json`.
- Not printed on purpose in this version: repeated prompt texts. They would show which manual request deserves a skill, but printing prompt text puts private content in the report.
- Convention files read before execution: `gemini/AGENTS.md`, `claude/CLAUDE.md`, `claude/CONTEXT.md`, `README.md`.
- Baseline before any change: `test-references`, `test-inventory`, `test-router` PASS.
- Deviation, inside the Surgical Scope: the first real run showed `cd` as the top shell tool by far, because most commands start with `cd <dir> &&`. `bash_head` now skips that prefix. One expectation added to the shell case, seen failing before the fix.
- Close-out pass: `test-usage` PASS (9 cases), `test-references`, `test-inventory`, `test-router` PASS, usage.py 279 lines, semgrep exit 0, `scrub-check.sh` exit 0.
- The test needs no service: it builds its own config dir and transcripts.
- Seen in `git status` during close-out and not made by this plan: `claude/agents/hubspot-specialist.md` and `claude/freshness.json` are modified. Left untouched; reported to the user.
- Left for the wiring plan: `(other)` is the fourth shell row (commands starting with a subshell, a test bracket or a quoted path). Enough for counting; the recommender plan decides whether it needs more.
