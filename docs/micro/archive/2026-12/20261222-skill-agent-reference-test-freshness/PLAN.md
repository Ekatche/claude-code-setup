---
task: Keep skills and agents from going stale — reference test in CI and a freshness register
description: tests/test-references.py checks skill frontmatter keys, bundled file references, agent tools and MCP server names, plugin-qualified skill references against manifest.json, and that every agent is routed in claude/CONTEXT.md; claude/freshness.json records last_verified date and source URLs per file; freshness-check.py lists entries older than 90 days; CI workflow, README
status: done
created: 2026-12-22
---

# Reference test and freshness register for skills and agents

## Context
- Existing code checked:
  - `tests/test-agents.py` already checks agent frontmatter (parsable, `name` == file name, `model`, `description`) and the agent count. `tests/test-skills-gemini.py` already checks `name` and `description` of skills. Neither checks what a skill or agent refers to.
  - `.github/workflows/ci.yml` runs each test as its own step and passes the test files to `scrub-check.sh`.
  - `drift-check.sh` is the existing read-only report pattern (prints, exits non-zero on drift, never fixes). `freshness-check.py` follows it.
  - `sync.sh` writes only `claude/settings.json`, `gemini/*` config and `manifest.json`; a new `claude/freshness.json` is not overwritten by it.
  - Read-only probe of what the new test will find today:
    - `akuiteo-specialist` and `sagex3-specialist` exist in `claude/agents/` and are not named in `claude/CONTEXT.md` (the routing table lists 4 of the 6 specialists).
    - Agents list tools from three MCP servers: `token-savior`, `code-review-graph`, `context7`. `context7` is named in neither `PREREQUISITES.md` nor `manifest.json`.
    - `micro-dev/SKILL.md` cites `references/HARNESS_MAP.md`, which lives in `executing-micro-plans/` (a deliberate cross-skill reference).
    - Backticked `x:y` tokens that are not skill references: `path:line`, `fichier:ligne`, `wss:run`.
- Fresh info looked up: valid frontmatter keys come from `claude/skill-sources/claude-automation-recommender/references/skills.md` and `subagents.md`, both checked against the official Claude Code documentation on 2026-12-22.
- Git status checked: tree is dirty with known changes (the recommender/applier work of this session and earlier uncommitted work on `akuiteo-specialist`, `cartographie`, `README.md`). `claude/CONTEXT.md` and `.github/workflows/ci.yml` are clean. `README.md` carries uncommitted edits that are kept.

## Simpler Alternative Considered
Extending `tests/test-agents.py` and `tests/test-skills-gemini.py` instead of adding a third test. Rejected: the checks cross both (an instruction file naming a plugin skill, an agent missing from the routing table), and each existing test stays single-purpose.

A scheduled reminder (SessionStart hook or cloud schedule) that runs `freshness-check.py` is left out on purpose: it adds a hook and a `settings.json` edit. Until then the script is run by hand.

## Surgical Scope
- **Files touched**:
  - `tests/test-references.py` (new)
  - `claude/freshness.json` (new)
  - `freshness-check.py` (new, repo root, next to `drift-check.sh`)
  - `.github/workflows/ci.yml` (one new step, new files added to the scrub-check list)
  - `README.md` (document the two new entry points)
  - `claude/CONTEXT.md` (two rows added to the CRM ↔ ERP specialists table: `akuiteo-specialist`, `sagex3-specialist`)
- **Files NOT touched**: all others — in particular no agent file, no `SKILL.md`, `PREREQUISITES.md`, `manifest.json`, `bootstrap.sh`, `sync.sh`, hooks, `settings.json`.
- **Symbols replaced** (→ to delete before done): none
- **Symbols extended** (→ keep): none

## Definition of Done
- [x] Build passes: `python3 -m py_compile tests/test-references.py freshness-check.py`
- [x] Tests pass: `python3 tests/test-references.py` prints `PASS: test-references` and exits 0
- [x] Existing tests still pass: `python3 tests/test-agents.py && python3 tests/test-skills-gemini.py && bash tests/test-scrub-check.sh`
- [x] The test fails on a real defect (red before green): run before the `claude/CONTEXT.md` edit, it exits 1 and names `akuiteo-specialist` and `sagex3-specialist`
- [x] The test fails on each kind of defect: on a temporary copy of the repo, each of these mutations makes `python3 tests/test-references.py --root <copy>` exit 1 — a `tools:` key in a `SKILL.md`, a cited `references/missing.md`, an agent tool `mcp__unknown-server__x`, a reference to `removed-plugin:some-skill`, an agent with `model: claude-sonnet-4-6`, a `claude/freshness.json` path that does not exist
- [x] Freshness register is well formed: every `path` exists, every `last_verified` is `null` or an ISO date not in the future, every `claude/agents/*-specialist.md` has an entry (checked by `python3 tests/test-references.py`)
- [x] Stale listing works: `python3 freshness-check.py` lists the entries never verified or older than 90 days and exits 1; `python3 freshness-check.py --max-age 100000` lists only the never-verified ones
- [x] No invented data: every `last_verified` date in `claude/freshness.json` is either `2026-12-22` for the five recommender reference files (fact-checked that day) or `null`; every source URL is copied from the file it describes — `python3 tests/test-references.py` checks that each source URL of an entry appears in that entry's file
- [x] Public repo guard: `./scrub-check.sh claude gemini manifest.json README.md PREREQUISITES.md tests/test-references.py freshness-check.py` exits 0
- [x] Size limits: `wc -l tests/test-references.py freshness-check.py` — each ≤ 300 lines; no function over 50 lines
- [x] No dead code: n/a — none replaced
- [x] Type check: n/a — no type checker in this repo
- [x] Manual check: n/a

## Steps
- [x] Step 1: Write `tests/test-references.py` (stdlib only, `--root` option defaulting to the repo). Checks: skill frontmatter keys within the documented set; `references/`, `scripts/`, `assets/` paths cited in a `SKILL.md` exist in that skill or in a sibling skill; agent `tools` are built-in tools or `mcp__<server>__…` with `<server>` in a known-server list held in the test; backticked `plugin:skill` references in `claude/CONTEXT.md`, `claude/AGENTS.md` and every `SKILL.md` name a plugin of `manifest.json` (explicit ignore set for `path:line`, `fichier:ligne`, `wss:run`); every agent file is named in `claude/CONTEXT.md`; every agent `model` is an alias (`sonnet`, `opus`, `haiku`, `inherit`), never a pinned model ID, because a pinned ID goes stale; `claude/freshness.json` is well formed.
- [x] Step 2: Run it before any other edit and record the red output (expected: the two specialists missing from `claude/CONTEXT.md`, and the missing `claude/freshness.json`).
- [x] Step 3: Write `claude/freshness.json` — `max_age_days: 90` and one entry per file with dated external facts: the six `*-specialist.md` agents (`last_verified: null`, sources = the URLs already in each file) and the five recommender reference files (`last_verified: "2026-12-22"`).
- [x] Step 4: Write `freshness-check.py` — read-only, prints one line per stale entry (path, age or "never verified", sources), exits 1 if any, `--max-age <days>` overrides the file's value.
- [x] Step 5: Add the two specialist rows to the table in `claude/CONTEXT.md`, wording taken from each agent's own `description`.
- [x] Step 6: Add the CI step and the scrub-check arguments in `.github/workflows/ci.yml`; document both entry points in `README.md`.
- [x] Step 7: Run the mutation checks of the Definition of Done on a temporary copy, then the full Definition of Done.
- [x] Step 8 (teardown): Delete all dead code created by this plan. Run an orphan scan bounded to the replaced symbols. Confirm 0 orphans. Remove the temporary copy and any `__pycache__`.

## Code Review
- Dead code removed: yes — nothing was replaced; the temporary copy and the bytecode folders are gone
- Build status: pass — `python3 -m py_compile tests/test-references.py freshness-check.py` exit 0
- Type errors: none — no type checker in this repo
- Unintended side effects: none — `git status` shows only the six files of the Surgical Scope plus this plan and `docs/micro/INDEX.md`; the diff of `claude/CONTEXT.md` is 2 added rows, the diff of `.github/workflows/ci.yml` is the scrub arguments and one step
- Security surface touched: no — a read-only test, a read-only report script, a JSON register, documentation
- Verdict: ✅ DONE

## Outcome
- files: `tests/test-references.py`, `claude/freshness.json`, `freshness-check.py`, `.github/workflows/ci.yml`, `README.md`, `claude/CONTEXT.md`
- changed: a CI test checks what skills and agents refer to, and a freshness register with a report script lists files not verified for 90 days
- why: nothing detected a skill or agent pointing at a removed file, tool, server, plugin or routing entry, or going out of date
- watch: a new agent fails the test unless its backticked name is in claude/CONTEXT.md (a *-specialist one also needs a freshness.json entry), and a new MCP server must be added to MCP_SERVERS in the test

## Execution Log
(append-only, filled by executing-micro-plans)
- 2026-12-22T09:03Z | claude-code | step 1 | started
- 2026-12-22T09:05Z | claude-code | step 1 | done | `python3 -m py_compile tests/test-references.py` exit 0; 223 lines
- 2026-12-22T09:05Z | claude-code | step 2 | started
- 2026-12-22T09:05Z | claude-code | step 2 | done | `python3 tests/test-references.py` exit 1 with exactly 3 FAIL lines: akuiteo-specialist and sagex3-specialist not routed in claude/CONTEXT.md, claude/freshness.json missing
- 2026-12-22T09:05Z | claude-code | step 3 | started
- 2026-12-22T09:06Z | claude-code | step 3 | done | `python3 tests/test-references.py` no longer reports freshness (2 FAIL lines left, both CONTEXT.md routing); 11 entries, 6 with `last_verified: null`
- 2026-12-22T09:06Z | claude-code | step 4 | started
- 2026-12-22T09:06Z | claude-code | step 4 | done | `python3 freshness-check.py` exit 1, "6 of 11 files due (limit 90 days)"; `--max-age 100000` lists the same 6 never-verified; 86 lines
- 2026-12-22T09:06Z | claude-code | step 5 | started
- 2026-12-22T09:06Z | claude-code | step 5 | done | `python3 tests/test-references.py` exit 0, "PASS: test-references (22 skills, 26 agents)"; `git diff --stat claude/CONTEXT.md` 2 insertions
- 2026-12-22T09:06Z | claude-code | step 6 | started
- 2026-12-22T09:07Z | claude-code | step 6 | done | `.github/workflows/ci.yml` parses (8 steps), new step runs `python3 tests/test-references.py`, both new files in the scrub-check arguments; README 119 lines
- 2026-12-22T09:07Z | claude-code | step 7 | started
- 2026-12-22T09:07Z | claude-code | step 7 | done | mutation run on a temporary copy: control exit 0, six mutations exit 1 each (skill `tools:` key, `references/missing.md`, `mcp__unknown-server__x`, `removed-plugin:some-skill`, `model: claude-sonnet-4-6`, missing freshness path); full Definition of Done re-run green
- 2026-12-22T09:07Z | claude-code | step 8 | started
- 2026-12-22T09:07Z | claude-code | step 8 | done | no symbol replaced, so no orphan to scan; temporary copy removed; `__pycache__` and `tests/__pycache__` removed (0 left)
- 2026-12-22T09:07Z | claude-code | close out | done | all Definition of Done items pass

## Notes
- Findings from the probe that this plan does not fix, to report to the user:
  - `context7` is listed in the tools of six agents and prescribed by `claude/CONTEXT.md`, but it is documented in neither `PREREQUISITES.md` nor `manifest.json`, and no `mcp__context7__*` tool is connected in the planning session. The test only holds it in its known-server list; whether the server is really installed is a machine check, which belongs to `drift-check.sh`.
  - The six specialists have never had a recorded verification date, so `freshness-check.py` will list all six on its first run. That is the intended first backlog, not a failure of the plan.
- Amended on 2026-12-22 before execution, on the user's follow-up request about model lists: the agent `model` alias rule was added to step 1 and to the mutation checks. The check of the agy model table against `agy models` and the project router generator are two separate plans.
- Approval: the user answered the plan with further requirements introduced by "il faudrait aussi" ("we also need"); read as approval of this plan, including the `claude/CONTEXT.md` rows.
- The usage audit (which skills and agents are never triggered, what the user corrects after they run) is a separate piece of work: it reads private transcripts and needs a model pass.
- Preflight (2026-12-22T09:03Z): convention files read — `claude/AGENTS.md`, `claude/CONTEXT.md`, `claude/CLAUDE.md` (no convention file at the repo root; `gemini/AGENTS.md` and `gemini/GEMINI.md` cover the agy side, not touched). Baseline: `python3 tests/test-agents.py` PASS (26 agents), `python3 tests/test-skills-gemini.py` PASS, `bash tests/test-scrub-check.sh` PASS; the three new files do not exist yet, so their Definition of Done commands cannot run before step 1.
- Step 1 correction: the plan names `claude/AGENTS.md`; that file does not exist. The shared instruction file is `gemini/AGENTS.md` (the Claude config dir links to it). The test reads `gemini/AGENTS.md`; it is only read, never edited, so the Surgical Scope is unchanged.
- Close out: `python3 -m py_compile` writes `__pycache__` folders that git does not ignore; they were removed by hand. Running the Definition of Done again recreates them.
- The new test needs no external service: stdlib only, it reads files of the repository.
- `freshness-check.py` exits 1 today by design: six specialists have `last_verified: null`.
