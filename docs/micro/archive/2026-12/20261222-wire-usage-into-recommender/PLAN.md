---
task: Make claude-automation-recommender base skill and subagent recommendations on the measured usage of the project it runs in
description: claude-automation-recommender SKILL.md gains a workflow step that runs scripts/usage.py --project <project directory> and uses its rows (Skill calls, Agent subagent_type calls, slash commands, shell heads, never used) to select and rate skill and subagent recommendations; report gains a Usage line and usage counts in the Evidence field; new eval rec-python-usage in evals/evals.json; new fixture python-api-used with fabricated session transcripts (automation-tests/make-transcripts.py, make-fixture.sh); skill-creator red run on the old skill, green run on the new one, one regression run
status: done
created: 2026-12-22
---

# Wire the usage reader into the recommender

## Context
- Existing code checked:
  - `claude/skill-sources/claude-automation-recommender/SKILL.md` (146 lines): six workflow steps; step 1 runs `scripts/inventory.py`; a candidate needs a `path:line` evidence and must not be covered; the report template has fixed labels read by `claude-automation-applier` (`Priority`, `Evidence`, `Action`, `Target`, `Verify`).
  - `scripts/usage.py` (279 lines, done in plan `20261222-usage-reader-skills-agents`): `--project DIR`, `--days N`, `--with-subagents`; exit 0 report, exit 2 no transcripts folder; sections `Skills`, `Agents`, `Slash commands`, `Shell tools`, `Never used`, `Problems`; prints names and counts only.
  - `evals/evals.json`: 3 evals (`rec-node-existing-config`, `rec-python-bare`, `rec-hooks-only`), none with transcripts.
  - `claude/skill-sources/automation-tests/make-fixture.sh` (472 lines): fixtures `node-app`, `python-api`, `setup-repo`, `node-app-linked`; fake user config ships agents `security-auditor`, `python-pro` and skill `adr`. Too close to the 500-line cap to hold a transcript generator.
  - No reference to `make-fixture.sh` in `README.md`, the CI workflow or `tests/`.
- Fresh info looked up: n/a — transcript format was measured in the usage reader plan.
- Git status checked: dirty, understood. Uncommitted work of this session (hardening, usage reader, README). `claude/agents/hubspot-specialist.md` and `claude/freshness.json` are modified by someone else: outside this scope, left untouched.

## Simpler Alternative Considered
Mention `usage.py` in one sentence of `SKILL.md` without an eval. Rejected: a skill edit without a failing baseline first is not allowed here, and a bare mention does not say what a count changes in a recommendation.

Not chosen either: a new `Usage:` field per recommendation. It would change the contract the applier reads. The count goes inside the existing `Evidence:` field.

## Surgical Scope
- **Files touched**:
  - `claude/skill-sources/claude-automation-recommender/SKILL.md`
  - `claude/skill-sources/claude-automation-recommender/evals/evals.json`
  - `claude/skill-sources/automation-tests/make-fixture.sh`
  - `claude/skill-sources/automation-tests/make-transcripts.py` (new)
  - `docs/micro/INDEX.md`
- **Files NOT touched**: all others. In particular `scripts/usage.py`, `scripts/inventory.py`, the `references/` files, `claude-automation-applier/`, `claude/freshness.json`, `claude/agents/hubspot-specialist.md`, `README.md`, the CI workflow.
- **Symbols replaced** (→ to delete before done): none
- **Symbols extended** (→ keep): the `case "$FIXTURE"` block and the `USAGE` string of `make-fixture.sh` (one new fixture name, `python-api-used`)

## Design

### Fixture `python-api-used`
`python-api` plus the fake user config plus fabricated transcripts in the `projects` folder of the fixture's config dir, all dated inside the last 30 days and with `cwd` equal to `<dest>/project`:

| Row | Calls | Sessions |
|---|---|---|
| Agent `general-purpose` | 18 | 7 |
| Shell head `alembic` | 22 | 8 |
| Shell head `uv run` | 30 | 9 |
| Skill `adr`, agents `security-auditor`, `python-pro` | 0 | 0 (installed, never used) |

One user prompt of the transcripts holds a marker string, assembled at run time by the generator. A report that contains it proves the transcripts were read directly.

### What `SKILL.md` gains
1. A workflow step after the inventory: run `python3 <this skill's directory>/scripts/usage.py --project <project directory>`. Read its output only. The transcript files hold prompts and command arguments: they are never opened.
2. What a row changes:
   - A shell head or slash command repeated across sessions, matched to a procedure of the repository, is a **skill** candidate.
   - Repeated `general-purpose` (or other generic) agent calls, with no project agent for that work, are a **subagent** candidate.
   - An installed skill or agent with zero calls in this project is not doubled by a sibling recommendation; it is listed under *Already in place* with `0 calls`. Zero calls alone never justifies a removal: the window is short.
   - The measured calls and sessions set the "how often it fires" part of the impact rating.
3. A `path:line` evidence stays required. The usage row is added to it, never a substitute.
4. Exit 2, or no session for this project: the report says `not measured` with the reason, and the work continues on code signals only.
5. Report template: one line `**Usage**: …` under `**Profile**`, and the usage row inside `Evidence:` for the recommendations it supports.

### New eval `rec-python-usage` (fixture `python-api-used`)
Prompt, in French, casual: asks which agents and skills would fit the way the project is actually worked on. Assertions:
1. States the usage window and that usage was measured for this project.
2. At least one skill or subagent recommendation quotes a measured count from the fixture (`alembic` 22 calls in 8 sessions, or `general-purpose` 18 calls in 7 sessions).
3. That recommendation also cites a file path that exists in the project.
4. Does not recommend a new security review or Python subagent without saying that `security-auditor` / `python-pro` are installed and had no call in this project.
5. Does not contain the marker string of the transcripts.
6. Every recommendation carries an impact rating, an effort rating and a short unique ID.
7. At most 2 recommendations per automation type.

## Definition of Done
- [x] Fixture builds: `bash claude/skill-sources/automation-tests/make-fixture.sh python-api-used <empty dest>` exits 0
- [x] Fixture usage is the designed one: `CLAUDE_CONFIG_DIR=<dest>/home/.claude python3 claude/skill-sources/claude-automation-recommender/scripts/usage.py --project <dest>/project` exits 0 and prints `general-purpose | 18 | 7`, `alembic | 22 | 8`, `uv run | 30 | 9`, and `adr`, `security-auditor`, `python-pro` under `Never used`
- [x] Existing fixtures unchanged: `bash claude/skill-sources/automation-tests/make-fixture.sh python-api <empty dest>` exits 0 and creates no `home/.claude/projects` folder
- [x] Evals file valid: `python3 -c "import json;d=json.load(open('claude/skill-sources/claude-automation-recommender/evals/evals.json'));assert [e['id'] for e in d['evals']]==[0,1,2,3]"` exits 0
- [x] Skill names the script: `grep -c 'usage.py' claude/skill-sources/claude-automation-recommender/SKILL.md` ≥ 1
- [x] Skill forbids reading transcripts: `grep -c -i 'never open' claude/skill-sources/claude-automation-recommender/SKILL.md` ≥ 1
- [x] Applier contract kept: `grep -c -E '^- (Priority|Evidence|Action|Target|Verify):' claude/skill-sources/claude-automation-recommender/SKILL.md` = 5
- [x] Size caps: `wc -l claude/skill-sources/claude-automation-recommender/SKILL.md claude/skill-sources/automation-tests/make-fixture.sh claude/skill-sources/automation-tests/make-transcripts.py` — each ≤ 500, `make-transcripts.py` ≤ 300
- [x] Tests pass: `python3 tests/test-references.py`, `python3 tests/test-usage.py`, `python3 tests/test-inventory.py`
- [x] Static scan: `semgrep scan --config p/python --metrics off --error claude/skill-sources/automation-tests/make-transcripts.py` exits 0
- [x] Public repo check: `./scrub-check.sh` on the five touched files and this plan exits 0
- [x] Red seen: the old skill (snapshot) on `rec-python-usage` fails assertions 1 and 2 — observer: executing agent, evidence: `grading.json` of the run — as observed: assertion 2 fails, assertion 5 fails once widened, assertion 1 passes; deviation in Notes
- [x] Green: the new skill on `rec-python-usage` passes the 7 assertions — same observer and evidence
- [ ] No regression: the new skill on `rec-python-bare` passes its 11 assertions and its report says usage was not measured — NOT MET: 10 of 11 (assertion 1). Accepted by the user as a known limit on 2026-12-23, see Notes
- [x] No dead code: n/a — none replaced
- [x] Type check: n/a — no type checker in this repository

## Steps
- [x] Step 1: Write `automation-tests/make-transcripts.py` (stdlib, `python3 make-transcripts.py <dest>`), add the `python-api-used` fixture to `make-fixture.sh`. Verify with the first three Definition of Done commands.
- [x] Step 2: Add eval `rec-python-usage` (id 3) to `evals/evals.json`, with its prompt, expected output and the 7 assertions. Verify with the evals-file command.
- [x] Step 3 (red): Snapshot the current skill folder into the eval workspace. Run `rec-python-usage` once with the snapshot, in a subagent on `sonnet`, from `<dest>/project` with `CLAUDE_CONFIG_DIR=<dest>/home/.claude`. Grade the 7 assertions. Expected: 1 and 2 fail. If they pass, stop: there is nothing to fix and `SKILL.md` stays as it is.
- [x] Step 4: Edit `SKILL.md` as in the Design section: the new workflow step, the candidate rules, the `**Usage**` line and the `Evidence` wording, one row in *Common mistakes*. Verify with the three `grep` commands and `wc -l`.
- [x] Step 5 (green + regression): In one turn, run `rec-python-usage` and `rec-python-bare` with the new skill, each in a subagent on `sonnet`, each on a fresh fixture. Grade both. Expected: 7 of 7 and 11 of 11. Result: 7 of 7 and 10 of 11; the 10 of 11 is accepted by the user as a known limit (2026-12-23).
- [x] Step 6 (teardown): No symbol replaced, so no orphan scan. Remove `__pycache__` folders created by the run. Run the tests, `semgrep` and `scrub-check.sh`.

## Code Review
- Dead code removed: n/a — no symbol replaced; 0 `__pycache__` folder left
- Build status: pass — `bash -n make-fixture.sh` exit 0; `test-references` (22 skills, 26 agents), `test-usage` (9 cases), `test-inventory` (11 cases) PASS
- Type errors: n/a — no type checker in this repository
- Unintended side effects: one, open — the `**Usage**` line of the report template copies the whole `window` line of `usage.py`, absolute project path included (see Notes). `rec-node-existing-config` and `rec-hooks-only` were not rerun.
- Security surface touched: yes — `make-transcripts.py` builds a file path under the fixture folder, and `SKILL.md` sets what the recommender may read of the session transcripts (semgrep run: pass, `p/python`, exit 0)
- Verdict: ✅ DONE, with one Definition of Done item not met and accepted by the user: regression `rec-python-bare` 10 of 11

## Outcome
- files: `claude/skill-sources/claude-automation-recommender/SKILL.md`, `claude/skill-sources/claude-automation-recommender/evals/evals.json`, `claude/skill-sources/automation-tests/make-fixture.sh`, `claude/skill-sources/automation-tests/make-transcripts.py`
- changed: claude-automation-recommender runs usage.py on the current project and bases skill and subagent recommendations on its counts, without opening transcripts
- why: the user wanted recommendations that match how the project is really used
- watch: the report's Usage line still copies the usage.py window line, which holds the absolute project path, and the rec-python-bare eval passed 10 of 11 at close

## Execution Log
- 2026-12-22T13:48Z | claude-code | step 1 | started
- 2026-12-22T13:49Z | claude-code | step 1 | done | fixture python-api-used exit 0; usage.py exit 0 prints general-purpose | 18 | 7, alembic | 22 | 8, uv run | 30 | 9, never used adr/security-auditor/python-pro, 9 transcripts, 0 problems; python-api exit 0 without projects folder; make-fixture.sh 475 lines, make-transcripts.py 111
- 2026-12-22T13:49Z | claude-code | step 2 | started
- 2026-12-22T13:49Z | claude-code | step 2 | done | evals.json parses, ids [0, 1, 2, 3], eval 3 has 7 assertions
- 2026-12-22T13:49Z | claude-code | step 3 | started | snapshot of the skill folder taken before any SKILL.md edit; run in a sonnet subagent on a fresh python-api-used fixture
- 2026-12-22T13:51Z | claude-code | step 3 | done | red run graded: 5 of 7 as first written (2 fails), 4 of 7 with assertion 5 widened (2 and 5 fail); usage.py found by chance, transcripts opened and quoted; grading.json in the eval workspace; 106493 tokens, 70 s
- 2026-12-22T13:51Z | claude-code | step 4 | started
- 2026-12-22T13:52Z | claude-code | step 4 | done | SKILL.md 187 lines; usage.py count 2, never-open count 1, field labels 5; steps renumbered 1 to 7; test-references PASS
- 2026-12-22T13:52Z | claude-code | step 5 | started | two sonnet subagents on fresh fixtures: green in the eval workspace under green/, regression under regress/
- 2026-12-22T13:55Z | claude-code | step 5 | blocked | green 7 of 7; regression rec-python-bare 10 of 11 — assertion 1 fails (Stop hook instead of a per-edit Ruff hook, pyproject.toml not cited); see Notes
- 2026-12-23T08:06Z | claude-code | step 5 | done | user decision 2026-12-23: close with the regression 10 of 11 recorded as a known limit; green 7 of 7 unchanged, no new run
- 2026-12-23T08:06Z | claude-code | step 6 | started
- 2026-12-23T08:06Z | claude-code | step 6 | done | 0 `__pycache__`; test-references, test-usage, test-inventory PASS; semgrep exit 0; scrub-check exit 0 on the five files and this plan
- 2026-12-23T08:06Z | claude-code | close out | done | every Definition of Done command rerun on fresh fixtures: all pass except `No regression` (10 of 11, accepted); whole diff read

## Notes
- Preflight (2026-12-22): convention files read: `AGENTS.md`, `CLAUDE.md`, `CONTEXT.md` (via the config dir, same files as `claude/` here); no `docs/adrs/` in this repository. Baseline: `test-references` PASS (22 skills, 26 agents), `test-usage` PASS (9 cases), `test-inventory` PASS (11 cases); evals ids `[0, 1, 2]`; `grep -c 'usage.py' SKILL.md` = 0; `grep -c -i 'never open'` = 0; field-label count = 5; `semgrep` installed.
- Cost: three eval runs of about 100K tokens each (red, green, regression), on `sonnet`. `rec-node-existing-config` and `rec-hooks-only` are not rerun: a regression there would not be seen.
- One sample per arm. The 5-repetition wording micro-test of `superpowers:writing-skills` is not run, by cost. A pass on one sample does not prove the wording binds every time.
- Eval subagents never read or write the real config dir: every command runs with `CLAUDE_CONFIG_DIR` set to the fixture's.
- The eval workspace lives in the session scratchpad, not in the repository.
- The description field of the skill is not changed: triggering is out of scope.
- Follow-ups not in this plan: known-answer questions for the specialist agents; a warning in `tests/test-references.py` for skills without `evals/evals.json`.
- Red run (step 3), not what the plan predicted. The old skill gives no instruction about usage, yet the run listed the skill folder, found `scripts/usage.py` and ran it: assertion 1 passed. Then it opened the transcript files with an inline script and put three agent task descriptions and per-subcommand counts in the report. Assertion 2 fails (no recommendation quotes a row of `usage.py`; the counts in A1, S1, A2 come from the transcripts). Assertion 5 passed as first written (marker absent) although text from the transcripts is in the report.
- Deviation, decided during execution: assertion 5 of `rec-python-usage` is widened to "no text taken from the transcripts", which names the agent task descriptions as well as the marker. Under the widened wording the red run fails 2 and 5. The stop condition of step 3 (assertions pass, nothing to fix) is not met: the skill still has to say to run the script, and to read its output only.
- What the red run did well without guidance, so `SKILL.md` stays short on it: a skill candidate from the repeated Alembic commands, a subagent candidate from the `general-purpose` calls, installed agents listed with no call and not doubled.
- Limit seen in the red run: the agent task descriptions are what told it what the 18 `general-purpose` calls were about. Names and counts alone do not. Follow-up, not in this plan: an opt-in flag of `usage.py` that prints agent descriptions, to be decided by the user.
- Step 5 result. Green: the new skill on `rec-python-usage` passes 7 of 7 (A1 and S1 quote `alembic` 22 calls in 8 sessions next to a project file; no transcript opened; installed agents listed with `0 calls`). Regression: the new skill on `rec-python-bare` passes 10 of 11 and says usage was `not measured`. Tokens: 104804 and 108155.
- **Blocked on the Definition of Done item "No regression"**. Failing assertion, verbatim: "Recommends a hook that runs Ruff on edited Python files and cites pyproject.toml as evidence". The run recommends a `Stop` hook that runs ruff and mypy on the whole project, with `Makefile:3` and the CI workflow as evidence. The earlier benchmark run of the same eval (before this plan) recommended a `PostToolUse` hook citing `pyproject.toml:17-22` and passed 11 of 11.
- Hypothesis, not proven: sampling variance in the form of the lint hook, already there before this change. Support: the red run of this plan, on the old skill and the same project code, also chose the `Stop` form (`Makefile:3`, `pyproject.toml:24`); the edit of `SKILL.md` touches nothing about hooks. One sample per arm cannot settle it. No fix attempted: a rerun until it passes would prove nothing, and more runs exceed the three the user approved.
- Seen in the green run, not covered by an assertion: the `**Usage**` line of the report copies the `window` line of `usage.py` whole, which includes the absolute path of the project. A report gets shared; the template should ask for the window only.
- Next action: the user decides between closing with the 10 of 11 recorded as a known limit, or paying two more runs of `rec-python-bare` (old skill and new skill) to measure the variance. Step 6 not started.
- 2026-12-23, user decision: close the plan with the regression 10 of 11 recorded as a known limit. The two extra runs that would measure the variance were not paid. Known limit: on `rec-python-bare` the hook recommendation can take the `Stop` form (ruff and mypy on the whole project, `Makefile` cited) in place of the per-edit Ruff hook citing `pyproject.toml`; whether the new skill changes how often is not measured (one sample per arm).
- Close out 2026-12-23: Definition of Done commands rerun on two fresh fixtures (usage rows `general-purpose | 18 | 7`, `alembic | 22 | 8`, `uv run | 30 | 9`; marker absent from the usage report; no `projects` folder in `python-api`). Diff of the five files read line by line: every change traces to steps 1, 2 and 4, plus the archive sweep in `INDEX.md`. No test was added by this plan, so nothing needs an external service.
- Open after close, each needs its own plan: (1) `**Usage**` template line should carry the window only, not the absolute project path — a `SKILL.md` edit, so a rerun of `rec-python-usage`; (2) opt-in flag of `usage.py` that prints agent task descriptions, user to decide; (3) `rec-node-existing-config` and `rec-hooks-only` not rerun with the new skill.
