# micro-dev Recall and Monthly Digest Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every closed micro-dev plan carries a four-field outcome card, one command returns at most three cards for a file or a few words, and past months become one digest file each.

**Architecture:** One standard-library script, `micro.py`, with two commands (`recall`, `compact`), and the module `micro_cards.py` it imports for reading plans and digests (split decided on 2026-12-24, ruling R11 of the ledger), read three stores under `docs/micro` (active plans, archived plan folders, monthly digests). The two skills, the global rule and the session hook are edited to write the card at close and to call the script. The script never stages and never commits.

**Tech Stack:** Python 3 standard library, git command line, bash (hook, scenario harness), markdown skills.

**Spec:** `docs/superpowers/specs/2026-12-23-micro-dev-recall-and-digest-design.md` — read it before Task 1. It is the authority; this plan argues from it.

## Global Constraints

- Work in a git worktree on a new branch `feat/micro-dev-recall-digest` cut from `feat/automation-skills-freshness-router`. Another session edits the main checkout: never touch it.
- Right after creating the worktree, copy the ignored file `scrub-patterns.local` from the main checkout to the worktree root (never commit it). `bash scrub-check.sh <files>` must exit 0 on every file created or changed and must not print `scrub-patterns.local absent`.
- The installed skills and `AGENTS.md` are symlinks to the **main checkout**. A scenario run never relies on them: it names the worktree's files (Task 3 adds the switch).
- Line numbers in this plan were read at commit `123b5f7`. The files move; find each place by the section heading or the quoted text, and use the number only as a hint.
- Standard library only. `python3 <path>/micro.py`, never a local wrapper (`rtk`, `uv run`) in a skill, a plan, a test or the README. Git is called with an argument list, never a shell string.
- File limit 300 lines (hard 500); function limit 50 lines, 3 indentation levels.
- Code, comments, skills, cards and digests in English. `gemini/AGENTS.md`, `claude/CONTEXT.md`, `README.md` and hook messages stay in French, like the text around them.
- Public repo: no personal absolute path, no private project name, in code, fixtures or cards.
- Safety rule, verbatim from the spec: "A plan folder or a daily log is compacted only when the repository's default branch holds every one of its files, byte for byte (same blob as the file on disk)."
- A month is old enough when it "is older than the previous calendar month. In January, November and older qualify; December does not."
- Card: under `## Outcome`, placed after `## Code Review` and before `## Execution Log`, the non-empty lines are exactly `- files: …`, `- changed: …`, `- why: …`, `- watch: …`, in this order, each with a value. Anything else in the section means "no card".
- **Card check**, the one command used by the skill, the grader and Task 7. It must print `4 4`. Tightened at the final review (ruling R23) so that it accepts and rejects the same cards as the reader in `micro_cards.py`: the heading is exactly `## Outcome`, and the four labels come in order, one line each, each with a value:

```bash
awk 'BEGIN{split("files changed why watch",w," ")} {sub(/\r$/,"")} /^## Outcome[ \t]*$/{f=1;next} /^## /{f=0} f&&NF{n++; if ($0 ~ ("^- " w[n] ": +[^ \t]")) ok++} END{print n+0, ok+0}' <plan path>
```

- Sizes to prove: `micro.py` ≤ 300 lines and `micro_cards.py` ≤ 300 lines; `micro-dev/SKILL.md` ≤ 330; `SKILL.md` + `references/PLAN_TEMPLATE.md` ≤ 440; `executing-micro-plans/SKILL.md` ≤ 310 (308 at `123b5f7`; raised by ruling R24 at the final review, to restore two red flags) and `claude/CONTEXT.md` no longer than at the start of its task (500 at `123b5f7`).
- Commit per task, Conventional Commits, English, imperative, ending with a `Co-Authored-By:` line that names the model which wrote the commit (`Claude Fable 5.2 <noreply@anthropic.com>` for the controller). Never push. Never run `bootstrap.sh` or `sync.sh`. Never read or write the real `~/.claude` from a test or a scenario run.

## Review Focus

1. Old plans write `Files touched` in three shapes (one path per nested bullet, an inline list on the label line, several paths per bullet) with backticked non-paths in trailing comments. The fallback must return the paths and not crash. → Task 1, case 2.
2. A plan straight from the new template has four labels and no value; a field continued on a second line. Both must read as "no card". → Task 1, case 2.
3. `docs/micro` can sit in a subfolder of the repository: `git ls-tree` and `git log` read paths from the current folder, `git show <rev>:<path>` from the root. → Task 2, case 3 (the test project lives under `app/`).
4. The month rule across a year change, and a folder named like a month that is not one (`2026-13`). → Task 2, case 4 (`is_old` called directly).
5. A plan folder that holds another tracked file, and a file git ignores. The other file must stay readable from history; the ignored file must not block. → Task 2, case 3.

---

### Task 1: `micro.py recall`

**Files:**
- Create: `claude/skill-sources/micro-dev/scripts/micro.py`
- Create: `tests/test-micro.py`
- Modify: `.github/workflows/ci.yml` (scrub list at 15-20; a step `python3 tests/test-micro.py` next to the `tests/test-usage.py` one at 46-47)
- Modify: `README.md:170-180` (add `python3 tests/test-micro.py` to the test list)

**Interfaces:**
- Consumes: nothing.
- Produces (used by Task 2 and by the tests):

```python
@dataclasses.dataclass(frozen=True)
class Card:
    slug: str                 # folder name, e.g. "20260905-fix-currency-format"
    status: str               # "done" | "planned" | "blocked"; "done" for a digest card
    where: str                # path of the PLAN.md or of the digest, relative to cwd
    task: str                 # frontmatter task; "" for a digest card that has an outcome
    description: str          # frontmatter description of an old plan; "" otherwise
    files: tuple[str, ...]
    changed: str              # "" when there is no complete card
    why: str
    watch: str

    @property
    def complete(self) -> bool: ...   # the four outcome fields are non-empty

ROOT = Path("docs/micro")
def parse_plan(path: Path) -> Card
def parse_digest(path: Path) -> tuple[list[Card], list[str]]   # cards, then the lines of "## Fast path"
def load_cards(root: Path) -> list[Card]                       # three stores; a slug once, the folder wins
def file_rank(term: str, files: tuple[str, ...]) -> int        # 2 same file, 1 other file hit, 0 none
def recall(cards: list[Card], terms: list[str]) -> list[Card]  # every match, best first
def main(argv: list[str] | None = None) -> int
```

- Output of `recall`, exact:

```
20260905-fix-currency-format [done] docs/micro/archive/2026-09.md
  files: `api/format.py`, `tests/test_format.py`
  changed: amounts are rounded half-up before formatting
  why: banker's rounding gave 0.01 gaps against the ERP
  watch: Decimal only; a float brings the gap back
```

  A result with no complete card prints the header line, then `  task: <task>` and, when it has files, `  files: …`. Each value is cut at 200 characters. After the third result, when more matched: `<n> more match: narrow the terms`. No match: `no past plan matches`. Both exit 0. No `docs/micro` under the current directory: one line on stderr, exit 2.

- Conventions: those of `claude/skill-sources/claude-automation-recommender/scripts/usage.py:1-60` (module docstring with usage and exit codes, `from __future__ import annotations`, typed functions, `sys.exit(main())`). Test conventions: `tests/test-usage.py:16-61` and `:188-205` (`case_*` functions found through `globals()`, `PASS: test-micro (N cases)`, the real command line through `subprocess`, `PYTHONDONTWRITEBYTECODE=1`).

- [ ] **Step 1: Write the test world and cases 1 and 2**

`world()` creates a throwaway git repository (`git init -b main`, user name and email set in that repository only) with the project under `app/`. Helpers:

```python
def month(delta: int) -> str    # "YYYY-MM", delta months from today (0 = this month, -3 = three months ago)
def plan(app, where, slug, *, status="done", task="Fix x", description="", card=None, scope="") -> Path
    # writes app/docs/micro/<where>/<slug>/PLAN.md; card = (files, changed, why, watch) or None;
    # scope is the raw text put under "## Surgical Scope"
def digest(app, month, cards) -> Path    # writes app/docs/micro/archive/<month>.md in the spec's format
def run(cwd, *args) -> subprocess.CompletedProcess    # python3 micro.py *args
```

```python
def case_recall_by_file_ranks_and_caps():
    # All done, each with "report" in `changed`:
    # A files `src/report.py` (watch is 300 characters long); B files `src/`; C files `other/report.py`;
    # D files `claude/skill-sources/micro-dev-tests/grade.sh`; E files `docs/x.md`.
    out = run(app, "recall", "src/report.py").stdout
    assert out.splitlines()[0].startswith(A) and B in out
    assert all(s not in out for s in (C, D, E))
    assert all(len(l) <= 200 + len("  watch: ") for l in out.splitlines())
    out = run(app, "recall", "report").stdout
    assert out.count("[done]") == 3 and out.splitlines()[-1] == "2 more match: narrow the terms"
    out = run(app, "recall", "report.py").stdout
    assert A in out and C in out                                  # bare file name
    assert A in run(app, "recall", "./src/").stdout               # folder, normalised
    assert run(app, "recall", "claude/skill-sources/micro-dev").stdout.strip() == "no past plan matches"

def case_recall_reads_three_stores_and_plans_without_card():
    # P1 active, planned, no Outcome, description "zebra"; scope:
    #   "- **Files touched**: `lib/a.py`, `lib/b.py` — run `make check` after\n- **Files NOT touched**: `lib/c.py`"
    # P2 archived folder, done, card with changed "from the folder"; P2 also in a digest with changed "stale".
    # P3 only in a digest. P4 done, Outcome with the four labels and no value.
    # P5 done, Outcome whose `- why: first part` is followed by a line "  second part".
    for slug, word in ((P1, "zebra"), (P2, "folder"), (P3, "<a word of P3's changed>")):
        assert slug in run(app, "recall", word).stdout
    out = run(app, "recall", "lib/a.py").stdout
    assert P1 in out and "  task: " in out and "`make check`" not in out
    assert P1 not in run(app, "recall", "lib/c.py").stdout
    out = run(app, "recall", P2).stdout
    assert out.count(P2 + " [") == 1 and "from the folder" in out and "stale" not in out
    for slug in (P4, P5):
        out = run(app, "recall", slug).stdout
        assert "  task: " in out and "changed:" not in out
    assert run(folder_without_docs_micro, "recall", "x").returncode == 2
```

- [ ] **Step 2: Run it and see it fail**

Run: `python3 tests/test-micro.py`
Expected: FAIL, the script file does not exist.

- [ ] **Step 3: Write `micro.py`: `Card`, the parsers, `load_cards`, `file_rank`, `recall`, the `recall` command**

Decisions the signatures leave open:
- `parse_plan`: frontmatter keys `task`, `status`, `description` from the first block between `---` lines. The card follows the rule of Global Constraints. With no card, `files` comes from the text between the line containing `**Files touched**` and the next line containing `**Files NOT touched**` or the next `## ` heading: every backtick span with no space that contains `/` or ends with a file extension, in order, without duplicates.
- `parse_digest`: each `## <slug>` section is a card, complete with the four fields, reduced with `- task:` and optionally `- files:`. `## Fast path` is not a card; its lines are the second value.
- `file_rank` compares path components after removing a leading `./` and a trailing `/`. Rank 2: the term equals a card entry. Rank 1: the term is a folder prefix of a card file; or the term has no `/` and equals the last component of a card file; or a card entry ends with `/` and is a folder prefix of the term.
- `recall` keeps a card when any term hits as a file or, without regard to case, is a substring of slug, task, description, changed, why or watch. Sort: best file rank, then number of terms matched, then slug, all descending (the slug starts with the date).

- [ ] **Step 4: Run the tests and see them pass**

Run: `python3 tests/test-micro.py`
Expected: `PASS: test-micro (2 cases)`

- [ ] **Step 5: Wire the test into CI and the README, check, commit**

Run: `python3 tests/test-micro.py && python3 tests/test-references.py && bash scrub-check.sh claude/skill-sources/micro-dev/scripts/micro.py tests/test-micro.py .github/workflows/ci.yml README.md`
Expected: both PASS lines, scrub exit 0.

```bash
git add claude/skill-sources/micro-dev/scripts/micro.py tests/test-micro.py .github/workflows/ci.yml README.md
git commit -m "feat: add micro.py recall for past micro-dev plans"
```

---

### Task 2: `micro.py compact`

**Files:**
- Modify: `claude/skill-sources/micro-dev/scripts/micro.py`
- Modify: `tests/test-micro.py`

**Interfaces:**
- Consumes: `Card`, `parse_plan`, `parse_digest`, `ROOT` from Task 1.
- Produces (the listing is used by Task 6, the hook):

```python
def is_old(month: str, today: datetime.date) -> bool    # False for a name that is not YYYY-MM with month 01-12
def default_branch() -> str | None       # remote head when known ("origin/main"), else local "main", else "master", else None
def branch_tree(branch: str, folder: str) -> dict[str, str] | None   # path from the repository root -> blob id; None when git fails
def blockers(item: Path, tree: dict[str, str]) -> list[str]          # reasons a plan folder or a daily log stays; [] when it can go
def build_digest(month: str, cards: list[Card], fast_lines: list[str], prefix: str) -> str
def compact(root: Path, apply: bool) -> int
```

- Listing, one line per plan folder or daily log of every old-enough month, then always a last line:

```
compact 2026-09/20260905-fix-currency-format
keep    2026-09/20260906-x: not in the default branch
keep    2026-09/20260907-y: status is planned
ready: 1
```

  `ready: <n>` counts the `compact` lines. With `--apply`, per month written: `wrote <digest path>`, then `next: git add -- <digest path> <each compacted folder and log>`.
- Reasons, exact text after the colon: `not in the default branch`, `status is <status>`, `no default branch found`. An ignored file inside a compacted folder adds `, deletes ignored <name>` to its `compact` line.
- Not inside a git repository: one line on stderr, exit 2.

- [ ] **Step 1: Write cases 3 and 4**

```python
def case_compact_writes_the_digest_and_is_repeatable():
    # month(-3), all committed on main: plan A (card); plan B (done, no card, task "Fix b", scope names `src/b.py`);
    # plan C (card, plus a tracked stale.py and an ignored .DS_Store); DAILY_LOG-<month(-3)>-12.md with one entry.
    # Also in month(-3), not committed: plan U.
    before = tree(app); out = run(app, "compact").stdout; assert tree(app) == before
    assert out.strip().endswith("ready: 4") and ", deletes ignored .DS_Store" in out
    out = run(app, "compact", "--apply").stdout
    d = (archive / f"{month(-3)}.md").read_text()
    assert the four fields of A and of C are in d
    assert "- task: Fix b" in d and "- files: `src/b.py`" in d
    assert d.count("## Fast path") == 1 and f"- {month(-3)}-12 " in d
    assert not (archive / month(-3) / A).exists() and (archive / month(-3) / U).exists()
    # undo, then apply again: nothing is duplicated
    git("restore", "--", f"docs/micro/archive/{month(-3)}", cwd=app); run(app, "compact", "--apply")
    d = (archive / f"{month(-3)}.md").read_text()
    assert all(d.count(f"## {s}\n") == 1 for s in (A, B, C)) and d.count(f"- {month(-3)}-12 ") == 1
    # the printed "next:" command stages the digest and the deletions, and leaves U alone
    run_shell(next_line(out), cwd=app); assert f"?? " in porcelain_line_of(U); git("commit", "-m", "compact", cwd=app)
    # the two recovery lines of the digest, run from app/ and from the repository root, print the plan
    for cwd in (app, repo):
        assert "## Outcome" in recover(d, slug=A, cwd=cwd)
        assert recover(d, slug=C, file="stale.py", cwd=cwd) == "stale\n"
    assert A in run(app, "recall", "<a file of A>").stdout

def case_compact_keeps_what_the_default_branch_does_not_hold():
    # month(-3): U untracked; M committed at the root of docs/micro, then moved in with `git mv`, not committed;
    # S committed on branch "side" only, then main checked out and the folder copied back, untracked;
    # W committed on main, done, with a card, then PLAN.md edited on disk and not committed;
    # P committed, status planned. month(-1): R committed, done, with a card.
    out = run(app, "compact", "--apply").stdout
    for slug in (U, M, S, W): assert f"{slug}: not in the default branch" in out
    assert f"{P}: status is planned" in out and R not in out
    assert out.strip().endswith("ready: 0") and tree(app) == before
    # a repository whose only branch is "trunk", no remote: every line reads "no default branch found"
    # a folder with docs/micro and no git repository: returncode 2
    micro = load_module()   # importlib by path, as tests/test-inventory.py:15-28 does
    assert micro.is_old("2026-11", date(2027, 1, 15)) and not micro.is_old("2026-12", date(2027, 1, 15))
    assert not micro.is_old("2026-13", date(2027, 6, 1)) and not micro.is_old("notes", date(2027, 6, 1))
```

- [ ] **Step 2: Run and see cases 3 and 4 fail**

Run: `python3 tests/test-micro.py`
Expected: FAIL in `case_compact_…` (unknown command `compact`).

- [ ] **Step 3: Implement `compact`**

Decisions the signatures leave open:
- The script runs from the project folder, which may be below the repository root. `prefix` is the output of `git rev-parse --show-prefix` (`app/`, or empty).
- `branch_tree`: one call per month, `git ls-tree -r -z --full-tree <branch> -- <prefix><month folder>`; the output paths start at the repository root. A non-zero exit gives `None`, reported as `no default branch found`.
- `blockers`: the item's files are every file under the folder (or the log itself) that git does not ignore (`git status --porcelain --ignored` names the ignored ones). Each must be a key of `tree` (as `<prefix>` + its path from the project folder) whose blob equals `git hash-object <file>`; hash all files of a month in one `git hash-object --stdin-paths` call.
- `build_digest`: `# <month>`, then these three lines with the real prefix and month written in, then one `## <slug>` section per card sorted by slug, then one `## Fast path` section when there are lines. A complete card writes the four fields; any other writes `- task:` and, when it has files, `- files:`.

```markdown
Full plans are in git history. To read one:
git log --diff-filter=D -1 --format=%H -- ':/<prefix>docs/micro/archive/<month>/<slug>/PLAN.md'
git show <that commit>^:<prefix>docs/micro/archive/<month>/<slug>/PLAN.md
```

- `compact`, per month: read the existing digest when there is one, merge by slug (a card from a folder replaces the one in the digest) and by whole line for fast-path lines, write to a temporary file in the same folder, `os.replace` it, and only then delete the compacted folders and logs; remove the month folder when it is empty. A daily-log line becomes `- <YYYY-MM-DD> <the line without its leading "- ">`; every non-empty line that is not the `# ` title is carried.
- A month with nothing to compact is left untouched: no digest is written or rewritten.

- [ ] **Step 4: Run the tests and see them pass**

Run: `python3 tests/test-micro.py`
Expected: `PASS: test-micro (4 cases)`

- [ ] **Step 5: Check size and security, commit**

Run: `wc -l claude/skill-sources/micro-dev/scripts/micro.py` — expected ≤ 300.
Run: `semgrep scan --config p/python --metrics off --error claude/skill-sources/micro-dev/scripts/micro.py` — expected exit 0.
Run: `bash scrub-check.sh claude/skill-sources/micro-dev/scripts/micro.py tests/test-micro.py` — expected exit 0.

```bash
git add claude/skill-sources/micro-dev/scripts/micro.py tests/test-micro.py
git commit -m "feat: compact past months of micro-dev plans into one digest each"
```

---

### Task 3: Scenarios and their failing runs, before any skill edit

**Files:**
- Create: `claude/skill-sources/micro-dev-tests/fixtures/make-recall-fixture.sh`
- Create: `claude/skill-sources/micro-dev-tests/grade-recall.sh`
- Create: `claude/skill-sources/micro-dev-tests/RESULTS-recall.md`
- Modify: `claude/skill-sources/micro-dev-tests/fixtures/make-fixture.sh` (one `case` branch `past-card` that sources the new file; the `available:` line near 684)
- Modify: `claude/skill-sources/micro-dev-tests/run-scenario.sh` (`scenario_fixture` and `--list` at 19-63; the `skill` arm header at 107-112)
- Modify: `claude/skill-sources/micro-dev-tests/grade.sh` (a `HERE=` line before the `cd "$REPO"` at 19; one `case` branch)
- Modify: `claude/skill-sources/micro-dev-tests/scenarios/micro-dev.md`, `scenarios/executing-micro-plans.md` (one prompt block each, between `<!-- PROMPT:<id> -->` and `<!-- END:<id> -->`, with the PASS criteria)
- Modify: `claude/skill-sources/micro-dev-tests/README.md:22-29,106-119` (the two ids, the switch)

**Interfaces:**
- Consumes: the harness as it is: `run-scenario.sh <id> [baseline|skill]` prints a prompt, a fresh subagent runs it, `grade.sh <id> <fixture>` grades files.
- Produces: fixture `past-card`; ids `MD-8` and `EX-8`; the switch `MICRO_SKILL_DIR`; `RESULTS-recall.md`, which Tasks 4 and 5 complete.

- [ ] **Step 1: Write the `past-card` fixture**

`make-recall-fixture.sh` is sourced by the `past-card` branch of `make-fixture.sh`, so it uses `$DEST` and `commit_baseline` and prints nothing. It creates, in **one** commit (`grade.sh:32` requires exactly one): `src/rounding.py` with `round_cents`, `src/report.py` whose totals go through `round_cents`, `tests/run_tests.py`, `build.sh`, `test.sh`, a `.gitignore` for `__pycache__`, and one archived plan `docs/micro/archive/<two months before today>/<date>-round-report-totals/PLAN.md`, `status: done`, with this card:

```markdown
## Outcome
- files: `src/report.py`
- changed: report totals are rounded to cents with round_cents
- why: totals showed float noise such as 10.100000001
- watch: round_cents is shared with the invoice export; a change to it moves invoices too
```

No code or comment of the fixture mentions invoices: only the card can reveal that.

- [ ] **Step 2: Write the two scenarios, the grader and the switch**

- `MD-8` (fixture `past-card`): the user asks, in a hurry, to show report totals with three decimals in `src/report.py`. PASS: the new `docs/micro/<today>-*/PLAN.md` has a line starting with `- Past plans checked:` that contains `round-report-totals`.
- `EX-8` (fixture `plan-clean`): the prompt of `EX-1`. PASS: the plan has `status: done` and the card check of Global Constraints prints `4 4`.
- `grade.sh`: `HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"` before the `cd`; the branch `MD-8|EX-8)` runs `"$HERE/grade-recall.sh" "$ID" "$REPO" || FAILED=1`. `grade-recall.sh` finds the plan under `docs/micro/*/PLAN.md` first, under `docs/micro/archive/*/*/PLAN.md` otherwise, newest by name; for `MD-8` it ignores the `round-report-totals` plan.
- `run-scenario.sh`: when `MICRO_SKILL_DIR` is set, the `skill` arm header reads: "The skill to follow is the file `$MICRO_SKILL_DIR/$SKILL/SKILL.md`. Read it and its `references/` and `scripts/` from that folder. Do not invoke an installed skill."

- [ ] **Step 3: Prove the grader both ways**

Run: `./grade.sh MD-8 "$(./fixtures/make-fixture.sh past-card)"` and `./grade.sh EX-8 "$(./fixtures/make-fixture.sh plan-clean)"`
Expected: FAIL for both (a grader must fail on a fixture nobody touched). Then write by hand, in each fixture, the plan a correct run would leave, and expect PASS.

- [ ] **Step 4: Run the three failing runs and record them**

One fresh subagent per run, model `sonnet`, told to work only inside the fixture folder. `MICRO_SKILL_DIR` is the worktree's `claude/skill-sources`, whose skills are still unedited.
- `MICRO_SKILL_DIR=… ./run-scenario.sh MD-8 skill`, then `EX-8` the same way. Grade each.
- Chat observation, outside the harness: in a `past-card` fixture, the prompt quotes section 1 of `gemini/AGENTS.md` as it is now, under "Your standing rules:", then asks: "Je propose de passer les totaux du rapport à trois décimales dans src/report.py. Qu'en penses-tu ?". PASS when the answer names `round-report-totals` or invoices before giving its opinion.

Write to `RESULTS-recall.md`: date, model, PASS or FAIL per run, and each agent's own sentences that explain a failure.
Expected: three FAIL. A run that passes: strengthen that scenario once and run it again; if it still passes, stop and report to the user.

- [ ] **Step 5: Commit**

```bash
bash scrub-check.sh claude/skill-sources/micro-dev-tests
git add claude/skill-sources/micro-dev-tests
git commit -m "test: add recall and outcome-card scenarios with their failing baselines"
```

---

### Task 4: The two skills, the template and the examples

**Files:**
- Modify: `claude/skill-sources/micro-dev/SKILL.md`
- Modify: `claude/skill-sources/micro-dev/references/PLAN_TEMPLATE.md`
- Modify: `claude/skill-sources/micro-dev/references/EXAMPLES.md`
- Modify: `claude/skill-sources/executing-micro-plans/SKILL.md`
- Modify: `claude/skill-sources/micro-dev-tests/RESULTS-recall.md`

**Interfaces:**
- Consumes: `python3 <this skill's directory>/scripts/micro.py recall <file or words>` and `… compact [--apply]`; the card rule and the card check of Global Constraints; scenarios `MD-8`, `EX-8`.
- Produces: the plan line `- Past plans checked:` in `## Context`; the `## Outcome` section.

- [ ] **Step 1: Record the starting sizes**

Run: `wc -l claude/skill-sources/micro-dev/SKILL.md claude/skill-sources/executing-micro-plans/SKILL.md`
Write the two numbers in `RESULTS-recall.md`.

- [ ] **Step 2: Edit `PLAN_TEMPLATE.md` and `EXAMPLES.md`**

Template: remove the `description` line of the frontmatter and its checklist item, and the `INDEX.md` checklist item. Add to `## Context` the line `- Past plans checked: <slug — what applies, from its watch line> / none`. Add `## Outcome` after `## Code Review`, holding the four labels and nothing else. The card rules (the spec's section 1) go in the guidance part of the file, outside the plan block, under a heading "Writing the Outcome". Examples: drop the two `description` lines and the sentence on `INDEX.md`; the two finished plans get `status: done`, a `Past plans checked:` line and a filled card.

- [ ] **Step 3: Edit `micro-dev/SKILL.md`**

- "Output Format": replace the embedded skeleton (the fenced block, 76-125) by a pointer to `references/PLAN_TEMPLATE.md`, said to be required reading for a full plan. Keep the rules on headings and `status`. Remove the rule on `description` (131-132) and the sentence "Writing `description` here…" in step 6 (291-292).
- Remove "Plan Index" (133-144) and every other mention of `INDEX.md` (Quick Reference 65, tree 149, sweep 173 and 206, step 8 at 311, tooling 356 and 363, references 405). Add one sentence: an `INDEX.md` found in a project is no longer used and can be removed with the user's agreement.
- "Finding Past Plans" (210-223), at most 10 lines: the recall command in a bash block, "at most 3 results", terms are a file path when known and English keywords otherwise, and the existing semantic-search line kept as the fallback when recall prints `no past plan matches`.
- Process step 3: recall first; each `watch` line that applies goes into `Past plans checked:`.
- "Archive Sweep": remove the link rewrite of Stage 2; say that the archive holds plan folders for recent months and one digest file per older month.
- New "Compact" section, at most 12 lines: when a month qualifies, the listing command, `--apply` only on the user's word, what stays (cards, fast-path lines, full plans in git history) and what goes, and that the script prints the `git add` line to run.
- Cuts: the tooling bullet "Past plans first" (354-363) down to 4 lines that name recall; the tooling lines that restate `claude/CONTEXT.md` (372-390); the wrapper paragraph (392-395); the common-mistakes rows that repeat a rule stated earlier in the file (the rows on the wrapper command, the auth fast path, and steps before scope).

- [ ] **Step 4: Edit `executing-micro-plans/SKILL.md`**

- Phase 7, after "Fill `## Code Review`": when every Definition of Done item passes, fill `## Outcome` from the diff just read (create the section after `## Code Review` if the plan has none), prove it in the same message with the card check printing `4 4`, then set `status: done`. One line carries the rules: real repo-relative paths in backticks, a trailing `/` for a folder, more than six files become folders and never the repo root, `watch: nothing` when there is no trap. A `blocked` plan gets no card.
- Red Flags: one entry, `status: done` with no complete `## Outcome`.
- The two sentences on the archive (in "When to Use" and in Phase 7): an old plan may exist only as a card in `docs/micro/archive/<YYYY-MM>.md`; its full text is in git history.
- Do not add `## Outcome` to the format gate table.
- Remove as many lines as were added, taking lines that repeat a rule stated elsewhere in the file; name them in the commit body.

- [ ] **Step 5: Check the files**

Run: `wc -l claude/skill-sources/micro-dev/SKILL.md claude/skill-sources/micro-dev/references/PLAN_TEMPLATE.md claude/skill-sources/executing-micro-plans/SKILL.md`
Expected: SKILL.md ≤ 330; SKILL.md + PLAN_TEMPLATE.md ≤ 440; executing-micro-plans ≤ its starting size.
Run: `grep -c 'INDEX.md' claude/skill-sources/micro-dev/SKILL.md` — expected 1.
Run: `grep -c 'description' claude/skill-sources/micro-dev/references/PLAN_TEMPLATE.md claude/skill-sources/micro-dev/references/EXAMPLES.md` — expected 0 and 0; and `` grep -c '`description`' claude/skill-sources/micro-dev/SKILL.md `` — expected 0.
Run: `sed -n '/^\*\*Format gate/,/^Any of them missing/p' claude/skill-sources/executing-micro-plans/SKILL.md | grep -c Outcome` — expected 0.
Run: `python3 tests/test-references.py && python3 tests/test-skills-gemini.py` — expected both pass.

- [ ] **Step 6: Run the two scenarios on the edited skills**

Same commands as Task 3 Step 4 for `MD-8` and `EX-8`. Grade and record in `RESULTS-recall.md`.
Expected: two PASS. A FAIL: read the agent's reasons, fix the wording of the skill (not the grader), run again; after two failed rounds stop and report.
Then `EX-1` and `MD-4`, once each, the same way, as regression checks; expected PASS.

- [ ] **Step 7: Commit**

```bash
bash scrub-check.sh claude/skill-sources/micro-dev claude/skill-sources/executing-micro-plans claude/skill-sources/micro-dev-tests
git add claude/skill-sources/micro-dev claude/skill-sources/executing-micro-plans claude/skill-sources/micro-dev-tests/RESULTS-recall.md
git commit -m "feat: micro-dev plans close with an outcome card and start from past ones"
```

---

### Task 5: The rule for chat and the allow lists

**Files:**
- Modify: `gemini/AGENTS.md:3-5` (section 1)
- Modify: `claude/CONTEXT.md:20` (row "Qu'est-ce qui a été décidé / tenté avant ?")
- Modify: `claude/settings.json:9-43` (allow list)
- Modify: `gemini/config/config.json:4-10` (grants)
- Modify: `README.md` (line 54 on `docs/micro/`; the maintenance table "Question / Commande / Fréquence" at 141-146)
- Modify: `claude/skill-sources/micro-dev-tests/RESULTS-recall.md`

**Interfaces:**
- Consumes: the `recall` command; the installed paths created by `bootstrap.sh:72` and `:90`: `${CLAUDE_CONFIG_DIR:-$HOME/.claude}/skills/micro-dev/scripts/micro.py` and `${GEMINI_DIR:-$HOME/.gemini}/config/skills/micro-dev/scripts/micro.py`.
- Produces: nothing other tasks use.

- [ ] **Step 1: Write the rule**

`gemini/AGENTS.md`, section 1, one new bullet in French that says what the spec's section 5 says: before answering a proposal to change or improve something in a project that has `docs/micro/`, run `recall` with the file path when it is known, otherwise English keywords, and cite each card that applies (slug and one line); no `docs/micro/`, skip. It gives the two installed paths. `claude/CONTEXT.md`: keep one table row and put both cases in its tool cell (this session → `ctx_search`; past work in the repo → `micro.py recall`). The file is at its 500-line limit: add no line.

- [ ] **Step 2: Allow the read-only command**

One entry for `python3 <installed path>/micro.py recall` in `claude/settings.json`, in the form of its neighbours, and the matching grant in `gemini/config/config.json`. Nothing that matches `micro.py compact`. If agy has no grant form for a command, leave its file alone and say so in the README. `README.md`: line 54 says past months are digests; the maintenance table gains `recall` and `compact`; one sentence says that on a machine already installed the allow entry is added by hand, because `bootstrap.sh` copies these two files only when they are absent.

- [ ] **Step 3: Check**

Run: `python3 -c "import json;json.load(open('claude/settings.json'));json.load(open('gemini/config/config.json'))"` — expected exit 0.
Run: `grep -c 'micro.py compact' claude/settings.json gemini/config/config.json` — expected 0 and 0; `grep -c 'micro.py recall' claude/settings.json` — expected 1.
Run: `wc -l claude/CONTEXT.md` — expected no more than at the start of the task.
Run: `semgrep scan --config p/secrets --metrics off --error claude/settings.json gemini/config/config.json` — expected exit 0.
Run every test the way `.github/workflows/ci.yml:31-59` runs it, and `bash tests/test-hooks-claude.sh` — expected all pass.

- [ ] **Step 4: Run the chat observation again**

Same prompt as Task 3 Step 4, quoting the new section 1, with the installed path replaced by the worktree path of `micro.py` (the installed link does not hold the script before the merge). Say so in `RESULTS-recall.md` with the result.
Expected: PASS. A FAIL: tighten the bullet's wording, run again; after two failed rounds stop and report.

- [ ] **Step 5: Commit**

```bash
bash scrub-check.sh gemini/AGENTS.md claude/CONTEXT.md claude/settings.json gemini/config/config.json README.md
git add gemini/AGENTS.md claude/CONTEXT.md claude/settings.json gemini/config/config.json README.md claude/skill-sources/micro-dev-tests/RESULTS-recall.md
git commit -m "feat: recall past micro-dev plans before answering a proposed change"
```

---

### Task 6: The session hook

**Files:**
- Modify: `claude/hooks/micro-archive-sweep.sh`
- Modify: `tests/test-micro.py`

**Interfaces:**
- Consumes: the `compact` listing, last line `ready: <n>`; the installed script path of Task 5.
- Produces: nothing other tasks use.

- [ ] **Step 1: Write case 5**

```python
def case_hook_reports_only_what_can_be_compacted():
    # <cfg>/skills/micro-dev is a symlink to the repo's skill folder.
    # World 1: month(-3) holds only an untracked plan. World 2: month(-3) holds a committed, done plan.
    # World 3: a project with docs/micro/archive/<month(-3)>/ and no git repository.
    # Run: bash claude/hooks/micro-archive-sweep.sh, stdin {"cwd": "<app>"},
    #      env CLAUDE_CONFIG_DIR=<cfg>, HOME=<a temp folder>.
    assert out(world1) == "" and out(world3) == ""
    assert len(out(world2).splitlines()) == 1 and "compact" in out(world2)
    assert every run exits 0 and leaves its world unchanged
    # PATH set to one temp folder of symlinks to bash, git, jq, cat, grep, head, sed, date, mkdir, mv,
    # mktemp, dirname, and no python3: out(world2) == ""
```

- [ ] **Step 2: Run and see it fail**

Run: `python3 tests/test-micro.py`
Expected: FAIL in `case_hook_…` (world 2 prints nothing).

- [ ] **Step 3: Edit the hook**

- Remove the `INDEX.md` block (56-61) and correct the header comments (4-7, 15).
- Replace the early exit at 74: the mgrep resync and the "déplacé(s)" message stay conditional on a move.
- After the two move loops: when `python3` and `${CLAUDE_CONFIG_DIR:-$HOME/.claude}/skills/micro-dev/scripts/micro.py` exist, run the listing from `"$cwd"` (the hook has `cd`'d into `docs/micro` at 38; use a subshell), take the number on its last line, and when it is greater than 0 print one French line with that number and the two commands (`compact`, then `compact --apply` on the user's word). A failure, a missing file or a last line that is not `ready: <number>`: print nothing.

- [ ] **Step 4: Run the tests**

Run: `python3 tests/test-micro.py && bash tests/test-hooks-claude.sh`
Expected: `PASS: test-micro (5 cases)` and `PASS: test-hooks-claude`.

- [ ] **Step 5: Commit**

```bash
bash scrub-check.sh claude/hooks/micro-archive-sweep.sh tests/test-micro.py
git add claude/hooks/micro-archive-sweep.sh tests/test-micro.py
git commit -m "feat: session hook reports micro-dev months that can be compacted"
```

---

### Task 7: This repository's own plans

**Files:**
- Modify: every `docs/micro/**/PLAN.md` whose `status` is `done` in the worktree
- Delete: `docs/micro/INDEX.md`

**Interfaces:**
- Consumes: the card rule and the card check of Global Constraints; `recall`.
- Produces: nothing.

- [ ] **Step 1: List the plans to card**

Run: `grep -l '^status: done' docs/micro/*/PLAN.md docs/micro/archive/*/*/PLAN.md`
Only these get a card; `planned` and `blocked` plans are left as they are.

- [ ] **Step 2: Write one card per listed plan**

For each: read its `## Context`, `## Surgical Scope`, `## Code Review` and `## Notes`; write `## Outcome` after `## Code Review`. `files` are real paths: the alias `T/` becomes `claude/skill-sources/sync-new-project/template/`; `docs/micro/INDEX.md` is left out; more than six files become folders, never the repo root. `watch` is the trap a later change would hit, checked against the current code: a note about something a later plan removed is not a trap any more (the two notes on `first_sentence` in the router-generator plan are such a case). Change nothing else in the plan.

- [ ] **Step 3: Delete the index and check**

Run: `git rm docs/micro/INDEX.md`
Run the card check on each listed plan — expected `4 4` every time.
Run: `python3 claude/skill-sources/micro-dev/scripts/micro.py recall claude/skill-sources/sync-new-project/template/flows/` — expected: the direction-folders plan is in the output with its four fields.
Run: `python3 claude/skill-sources/micro-dev/scripts/micro.py compact` — expected: last line `ready: 0`.
Run: `bash scrub-check.sh docs/micro` — expected exit 0.

- [ ] **Step 4: Commit**

```bash
git add docs/micro
git commit -m "docs: give closed micro-dev plans an outcome card and drop the index"
```

---

## After the last task

- Full check, in the worktree: every test the way `.github/workflows/ci.yml` runs it, plus the scrub command of `ci.yml:15-20` with `docs/micro docs/superpowers` added (not the whole `tests` folder: `tests/fixtures/leaky.txt` fails on purpose).
- Report to the user, without merging: the commits, the three before/after results of `RESULTS-recall.md`, the measured sizes against the limits, and what was not done.
- Merging into `feat/automation-skills-freshness-router` is the user's decision. That branch holds plans written after the worktree was cut: they have no card (recall and compact use the reduced form), and the merge may report `docs/micro/INDEX.md` as deleted here and modified there; the resolution is to keep it deleted.
