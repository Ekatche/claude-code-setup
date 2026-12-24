---
task: Fix the three findings of the commit security review (npx search path, HTML injection in the PDF export, hook handlers printed verbatim)
description: security hardening — cartographie check_map.py run_mmdc runs npx from the temporary directory (cwd) instead of the mapped project; export_pdf.py build_page escapes raw HTML of the Markdown (python-markdown html_block and html processors deregistered), adds a Content-Security-Policy meta tag, escapes "<" in the CSS footer, print_pdf drops Chrome --no-sandbox; claude-automation-recommender inventory.py redacts hook handlers (env assignments, header and credential flags, URL userinfo path and query, absolute paths, secret-looking tokens); new tests/test-cartographie-scripts.py and tests/test-inventory.py; CI workflow; README
status: done
created: 2026-12-22
---

# Harden the cartographie scripts and redact hook handlers in the inventory

## Context
- Existing code checked:
  - `claude/skill-sources/cartographie/scripts/check_map.py:84-90` — `run_mmdc` runs `npx -y @mermaid-js/mermaid-cli@11.4.2` with no `cwd`, so npx resolves `node_modules/.bin` and `.npmrc` of the directory the user is in (the project being mapped). Both callers already put `src` in a `TemporaryDirectory` (`check_map.py:100-103`, `export_pdf.py` `main`).
  - `claude/skill-sources/cartographie/scripts/export_pdf.py:98-110` — `build_page` passes raw HTML of the Markdown through `markdown.markdown`, and puts the title in a `<style>` block with only `\` and `"` escaped. `export_pdf.py:112-119` — `print_pdf` opens the page as `file://` with `--no-sandbox`.
  - `claude/skill-sources/claude-automation-recommender/scripts/inventory.py:72-80` — `hook_rows` prints `command` or `url` of each hook handler, cut at 110 characters, into the chat.
  - No test covers these three scripts today (only `cartographie/evals/evals.json` names them). CI runs plain `python3` with no third-party package.
- Fresh info looked up: n/a — Context7 is not connected in this session. The python-markdown behaviour relied on (deregistering `html_block` and `html` leaves raw HTML escaped) is proved by a test case, not assumed. Local version: markdown 3.10.3.
- Git status checked: clean on `feat/automation-skills-freshness-router` (only the archive sweep renames of this invocation).

## Simpler Alternative Considered
- Inventory: print only the executable name of a hook command. Rejected: the recommender reads this column to see what a hook already does (`npx prettier --write` means "a formatter hook exists"); a bare `npx` would produce duplicate recommendations. Redaction keeps the command skeleton and masks values.
- Export: sanitize the generated HTML with an allowlist library (nh3). Rejected: new dependency for a script whose only dependency is `markdown`; escaping all raw HTML plus a CSP needs none.

## Surgical Scope
- **Files touched**:
  - `claude/skill-sources/cartographie/scripts/check_map.py`
  - `claude/skill-sources/cartographie/scripts/export_pdf.py`
  - `claude/skill-sources/claude-automation-recommender/scripts/inventory.py`
  - `tests/test-cartographie-scripts.py` (new)
  - `tests/test-inventory.py` (new)
  - `.github/workflows/ci.yml`
  - `README.md` (two lines in the list of tests)
- **Files NOT touched**: all others — in particular no `SKILL.md`, no `evals/`, no grader.
- **Symbols replaced** (→ to delete before done): none
- **Symbols extended** (→ keep): `run_mmdc`, `build_page`, `print_pdf`, `hook_rows`. New in `inventory.py`: `redact_url`, `redact_token`, `redact_command`, `handler_label`.

## Definition of Done
- [x] Build passes: `python3 -m py_compile claude/skill-sources/cartographie/scripts/check_map.py claude/skill-sources/cartographie/scripts/export_pdf.py claude/skill-sources/claude-automation-recommender/scripts/inventory.py` (then remove the `__pycache__` folders it creates)
- [x] Inventory tests pass: `python3 tests/test-inventory.py`
- [x] Cartographie tests pass: `uv run --with 'markdown>=3.5' python tests/test-cartographie-scripts.py`
- [x] Existing tests still pass: `python3 tests/test-references.py && python3 tests/test-router.py && python3 tests/test-agents.py && python3 tests/test-skills-gemini.py`
- [x] npx runs from the temporary directory: `grep -c 'cwd=str(src.parent)' claude/skill-sources/cartographie/scripts/check_map.py` → 1
- [x] Chrome sandbox kept for the printed page: `grep -c 'no-sandbox' claude/skill-sources/cartographie/scripts/export_pdf.py` → 0
- [x] CSP present: `grep -c 'Content-Security-Policy' claude/skill-sources/cartographie/scripts/export_pdf.py` → 1
- [x] No dead code: n/a — none replaced
- [x] Type check: n/a — no type checker configured in this repo
- [x] Security scan: `semgrep scan --config p/python --metrics off --error claude/skill-sources/cartographie/scripts claude/skill-sources/claude-automation-recommender/scripts tests/test-inventory.py tests/test-cartographie-scripts.py` → exit 0
- [x] Public-repo scrub: `bash scrub-check.sh tests/test-inventory.py tests/test-cartographie-scripts.py claude/skill-sources/cartographie/scripts/check_map.py claude/skill-sources/cartographie/scripts/export_pdf.py claude/skill-sources/claude-automation-recommender/scripts/inventory.py` → exit 0
- [x] Manual check (observer: claude-code, reads the PDF pages): `uv run claude/skill-sources/cartographie/scripts/export_pdf.py <sample map> -o <out.pdf>` on a sample map holding one Mermaid diagram, one table and a `<script>` line → exit 0, diagram drawn, table drawn, the `<script>` line printed as text.

## Steps
- [x] Step 1: Write `tests/test-inventory.py` (stdlib). Unit cases on `redact_command`: header value after `-H`, `NAME=value` assignment, URL with userinfo, path and query, absolute path reduced to its basename, quoted inner command (`bash -c '…'`), unbalanced quote, formatter command kept readable. One end-to-end case: run `inventory.py` on a throwaway project whose `settings.json` holds bait values, with `CLAUDE_CONFIG_DIR` pointing at an empty folder; no bait value in stdout. Run it: must fail (functions missing).
- [x] Step 2: `inventory.py` — add `redact_url`, `redact_token`, `redact_command`, `handler_label`; `hook_rows` calls `handler_label`; adjust the module docstring sentence about values. Verify: `python3 tests/test-inventory.py` → PASS.
- [x] Step 3: Write `tests/test-cartographie-scripts.py`. Cases: `run_mmdc` passes `cwd` equal to the source folder and the pinned package; `build_page` output holds no `<script` and no `<img` for a map carrying both, and shows them escaped; CSP meta present; a title holding `</style><script>` leaves exactly one `</style>` and no `<script`; table, fenced code, `<https://…>` autolink and diagram placeholder still rendered; `print_pdf` command has no `--no-sandbox`. Run it: must fail on the new expectations.
- [x] Step 4: `check_map.py` — `cwd=str(src.parent)` in `run_mmdc`. `export_pdf.py` — `build_page` converts with a `markdown.Markdown` instance whose `html_block` preprocessor and `html` inline pattern are deregistered, adds the CSP meta tag (`default-src 'none'; style-src 'unsafe-inline'; img-src data:`), escapes `<` as `\3c ` in the footer; `print_pdf` drops `--no-sandbox`. Verify: `uv run --with 'markdown>=3.5' python tests/test-cartographie-scripts.py` → PASS.
- [x] Step 5: `.github/workflows/ci.yml` — two steps: `python3 tests/test-inventory.py`; a virtual environment in `$RUNNER_TEMP` with `markdown>=3.5`, then `tests/test-cartographie-scripts.py`; both test files added to the scrub-check list. `README.md` — one line per new test. Verify: the workflow file parses as YAML and lists 11 steps.
- [x] Step 6: Manual check of the Definition of Done (real export, PDF read page by page).
- [x] Step 7 (teardown): No symbol replaced. Confirm no `__pycache__` folder left under `claude/skill-sources/` or `tests/`, and no file changed outside Surgical Scope (`git status --short`).

## Code Review
- Dead code removed: yes — n/a, no symbol replaced; the `what` local of `hook_rows` went with the line it served
- Build status: pass — `py_compile` exit 0 on the three scripts
- Type errors: none — no type checker in this repo; the editor reports the two runtime `sys.path` imports of tests/test-cartographie-scripts.py as unresolved, expected
- Unintended side effects: none found in the diff. Intended ones are listed in Notes (raw HTML printed as text, images blocked, export fails where Chrome has no usable sandbox)
- Security surface touched: yes (semgrep run: pass — `semgrep scan --config p/python --metrics off --error` exit 0, same as the baseline)
- Verdict: ✅ DONE

## Outcome
- files: `claude/skill-sources/cartographie/scripts/`, `claude/skill-sources/claude-automation-recommender/scripts/inventory.py`, `tests/test-cartographie-scripts.py`, `tests/test-inventory.py`
- changed: mermaid-cli runs from a temporary folder, the PDF export escapes raw HTML under a Content-Security-Policy without Chrome --no-sandbox, and the inventory redacts hook commands and URLs
- why: a security review found an npx search path inside the mapped project, HTML injection in the PDF export and hook handlers printed verbatim
- watch: raw HTML and non-data images of a map do not render in the PDF on purpose, --no-sandbox stays only in the mermaid-cli config of check_map.py, and redaction misses a short secret passed as a bare word

## Execution Log
(append-only, filled by executing-micro-plans)
- 2026-12-22T10:31Z | claude-code | step 1 | started
- 2026-12-22T10:31Z | claude-code | step 1 | done | `python3 tests/test-inventory.py` exit 1, 11 of 11 cases fail (redact_command missing) — red as expected
- 2026-12-22T10:31Z | claude-code | step 2 | started
- 2026-12-22T10:32Z | claude-code | step 2 | done | `python3 tests/test-inventory.py` exit 0, PASS: test-inventory (11 cases)
- 2026-12-22T10:32Z | claude-code | step 3 | started
- 2026-12-22T10:32Z | claude-code | step 3 | done | `uv run --with markdown>=3.5 python tests/test-cartographie-scripts.py` → 5 of 6 cases failed (cwd, raw HTML, CSP, title, sandbox) — red as expected
- 2026-12-22T10:32Z | claude-code | step 4 | started
- 2026-12-22T10:33Z | claude-code | step 4 | done | `uv run --with markdown>=3.5 python tests/test-cartographie-scripts.py` exit 0, PASS: test-cartographie-scripts (6 cases)
- 2026-12-22T10:33Z | claude-code | step 5 | started
- 2026-12-22T10:33Z | claude-code | step 5 | done | ci.yml parses as YAML, 11 steps; README two lines added
- 2026-12-22T10:33Z | claude-code | step 6 | started
- 2026-12-22T10:33Z | claude-code | step 6 | done | export_pdf.py on a booby-trapped sample: exit 0, "OK: … (1 pages, portrait, 1 diagrams)"; PDF read: diagram drawn, table drawn, both <script> lines and the <img> printed as text
- 2026-12-22T10:33Z | claude-code | step 7 | started
- 2026-12-22T10:34Z | claude-code | step 7 | done | no symbol replaced; __pycache__ left: 0; `git status --short` shows only Surgical Scope files plus docs/micro
- 2026-12-22T10:34Z | claude-code | step close | done | all Definition of Done items pass in one fresh run

## Notes
- Seven files, above the usual 1-5: three small fixes of one kind, each with its test; kept in one plan because the user approved them together.
- Behaviour change, intended: raw HTML written in a CARTOGRAPHIE.md (for example `<br>` in a table cell) is printed as text in the PDF. `<br>` inside Mermaid labels is not affected: diagrams are rendered by mermaid-cli, not by the Markdown converter. Markdown images are blocked by the CSP (only `data:` images load); the skill contract has no image, only Mermaid diagrams.
- Left as is, on purpose: `--no-sandbox` in the puppeteer config of `run_mmdc` (`check_map.py:87`). mermaid-cli loads its own page and the diagram text, not the HTML built from the map; the review flagged only `print_pdf`. Removing `--no-sandbox` from `print_pdf` makes the export fail on a Linux machine where Chrome runs as root without a usable sandbox: the error is reported as `KO: Chrome did not write the PDF`.
- Not added: an explicit `--registry` for npx. With `cwd` in the temporary directory the mapped project's `.npmrc` no longer applies; the user's own `~/.npmrc` still does, which is their configuration (a forced public registry would break a corporate mirror). The package version is already pinned.
- Not rerun: the recommender evals (about 100K tokens per run). The handler column keeps the command skeleton; `tests/test-inventory.py` proves the rows.
- No independent reviewer subagent planned; the diff is read line by line at close-out and scanned with semgrep.
- Convention files read before execution: `gemini/AGENTS.md` (shared rules), `claude/CLAUDE.md`, `claude/CONTEXT.md`, `README.md`.
- Baseline before any change: the four existing tests PASS; semgrep exit 0 on the scripts; greps 0 / 1 / 0 (cwd, no-sandbox, CSP).
- Found while watching the red run: the assertion message of the npx case printed the keyword arguments, environment included. Changed to print only `cwd`, so a failing CI run cannot dump environment variables.
- Close-out pass: `test-inventory` PASS (11 cases), `test-cartographie-scripts` PASS (6 cases), `test-references`, `test-router`, `test-agents`, `test-skills-gemini` PASS, greps 1 / 0 / 1, semgrep exit 0, `scrub-check.sh` exit 0.
- Known limits of the redaction, by design: a short secret passed as a bare word, or glued to its flag (`-psecret`), is not detected.
- Both new tests run with no service: subprocess.run is replaced by a recorder in the cartographie test; the inventory test runs the script on a throwaway project.
