# micro-dev: outcome cards, recall and monthly digest — design

Status: approved by the user on 2026-12-23, after a review by three
independent readers. Plan:
`docs/superpowers/plans/2026-12-23-micro-dev-recall-and-digest.md`.

## Intent

micro-dev is used many times a day. Today it is a good execution journal
and a poor source of knowledge:

- a plan records what was intended; what was really done and learned is
  spread over `## Notes`, `## Code Review` and `## Execution Log`;
- nothing makes an agent look at past plans when the user proposes a
  change in chat; the lookup exists only as step 3 of planning;
- reading one past plan costs about 100 lines (276 for the longest);
- every plan stays in the repo for ever, one folder each, plus one
  100-word line in `docs/micro/INDEX.md`.

The user wants three things: plan better, document less but better, and
use past work as a source in chat. In their words: when they propose an
improvement or a change, past plans must bring the elements that answer
the question, at a low token cost. They also want old plans summarised or
grouped so that the repo is not flooded with documents.

## Goals

1. Every closed plan carries a four-field **outcome card**.
2. One command, **recall**, returns at most three cards for a file path or
   a few words. An agent runs it before answering a proposal for change
   and at the start of a new plan.
3. Past months are **compacted**: one digest file per month replaces that
   month's plan folders.
4. Less to read and to keep in step: the plan skeleton exists once (in the
   template) instead of twice, `INDEX.md` and the `description` field go.

## Non-goals

- No hook that runs recall on every prompt. It can be added later if
  agents skip the rule; its cost is noise on every message.
- No grouping by topic and no semantic index.
- No change to `docs/superpowers/` specs and plans, or to `docs/adrs/`.
- No automatic compaction.
- Fast-path lines are not searched by recall: a one-line change has no
  reason and no trap to report. They are still carried into the digest.

## Anti-goals

- A recall whose output grows with the number of plans.
- A compaction that can lose a plan that the default branch does not hold.
- Two indexes to keep in agreement.
- Skills that are longer after the change than before.

## Approaches considered

Retrieval:

| | Approach | Why not, or why |
|---|---|---|
| A | A written rule only: "search `INDEX.md` before answering" | Depends on the model's good will; index lines are up to 100 words each. |
| **B** | **The rule plus one small script that returns at most 3 cards** | **Chosen by the user. Bounded output, match on files touched.** |
| C | B plus a hook that injects cards on every prompt | Runs on every message; off-topic hits cost tokens every time. Kept as a later option. |

Storage:

| | Approach | Why not, or why |
|---|---|---|
| **1** | **Monthly digest in the repo; full plans stay in git history** | **Chosen by the user. One file per month; nothing leaves git.** |
| 2 | Full plans moved outside the repo | The record leaves git: not shared, lost with the machine. |
| 3 | Files grouped by topic | Classifying needs a model's judgement each time: errors and upkeep. |

## Design

### 1. The outcome card

A new section in every plan, placed after `## Code Review` and before
`## Execution Log` (so `## Notes` stays the last section):

```markdown
## Outcome
- files: `api/format.py`, `tests/test_format.py`
- changed: amounts are rounded half-up before formatting
- why: banker's rounding gave 0.01 gaps against the ERP
- watch: Decimal only; a float brings the gap back
```

Rules:

- Four fields, one line each, in this order, in English. Nothing else in
  the section.
- `files`: real repo-relative paths in backticks, separated by commas. No
  alias, no absolute path. A folder is written with a trailing `/`. More
  than six files: name the folders instead, never the repo root.
- `changed`: what is different now, in one sentence.
- `why`: the reason for the change, in one sentence.
- `watch`: what the next person who changes these files must know (a
  trap, a constraint, a deviation from the plan), or `nothing`.
- It is filled when the plan closes as `done`, from the diff that was just
  read, not from the plan's intention. A `blocked` plan has no card.
- The template ships the section with the four labels and no value. A
  plan written before this change has no slot: the executing skill creates
  the section at close. The card is **not** a row of the format gate, so
  plans already open stay runnable.

The frontmatter field `description` is dropped from the template. It
existed to feed `INDEX.md`. `task`, `status`, `created` stay.

### 2. The script

One command line, `claude/skill-sources/micro-dev/scripts/micro.py`, and
beside it one module it imports, `micro_cards.py`, which reads plans and
digests into cards (amended on 2026-12-24 during the build: one file came
out at 366 lines, and the repository's rule splits a file past 350).
Python, standard library only, same conventions as
`claude-automation-recommender/scripts/usage.py` (typed functions,
`argparse`, `main() -> int`, errors on stderr). It works on `docs/micro`
under the current directory and exits 2 with one line on stderr when that
folder does not exist. Two commands.

**`recall <term>...`** — read-only.

- It reads three stores: active plans (`docs/micro/*/PLAN.md`), archived
  full plans (`docs/micro/archive/*/*/PLAN.md`) and digests
  (`docs/micro/archive/*.md`). A slug present both as a folder and in a
  digest is shown once; the folder wins. A plan or a digest that cannot
  be read is skipped, with one line on stderr.
- Every term is tried both ways; an empty term hits nothing:
  - as a file: against the card's `files`, compared by path components
    after removing a leading `./` and a trailing `/`. An absolute path is
    first made relative to the current folder, so it hits like the same
    path written from the project root. It hits when it is
    the same file, when it is a folder that holds the card's file, when it
    is the bare name of the card's file, or when the card names a folder
    that holds it. `claude/skill-sources/micro-dev` does not hit a file
    under `claude/skill-sources/micro-dev-tests/`.
  - as a word: without regard to case, in the slug, the `task` line and
    the card's text.
- Order: same file first, then the other file hits, then the number of
  terms matched as words, then the newest date in the slug.
- Output: at most 3 results. Each is the slug, the status, where it lives
  (the `PLAN.md` path or the digest path) and the four fields, each cut at
  200 characters; a value that was cut ends with ` [cut]`. When more
  matched, one last line gives the number and
  asks for narrower terms. No match: one line saying so. Exit 0 in both
  cases.

**`compact [--apply]`** — without `--apply` it only lists what it would
do.

- A month is old enough when `archive/<YYYY-MM>/` exists, its name is a
  valid month, and it is older than the previous calendar month. In
  January, November and older qualify; December does not.
- **Safety rule.** A plan folder or a daily log is compacted only when the
  repository's default branch holds every one of its files, byte for byte
  (same blob as the file on disk). This one rule covers a file that is not
  tracked, a change that is not committed, a move made by the session hook
  and not committed yet, and work that exists only on a branch that may be
  squashed. Anything that fails it stays in place and the listing says
  why. A file that git ignores does not block; the listing names it. A
  sub-folder that cannot be listed blocks its plan: what it holds was not
  checked.
- Its `status` must be `done`.
- For each month it **rebuilds** `archive/<YYYY-MM>.md` from the cards
  already in that file plus the new ones, merged by slug, written to a
  temporary file and then moved into place. Running it twice, or after an
  undo, never duplicates a card. An existing digest that is a symbolic
  link is not read: it is replaced by a regular file.

  ```markdown
  # 2026-09

  Written by `micro.py compact`, which rebuilds this file: hand edits are lost.

  Full plans are in git history. To read one:
  git log --diff-filter=D -1 --format=%H -- ':/docs/micro/archive/2026-09/<slug>/PLAN.md'
  git show <that commit>^:docs/micro/archive/2026-09/<slug>/PLAN.md

  ## 20260905-fix-currency-format
  - files: `api/format.py`, `tests/test_format.py`
  - changed: amounts are rounded half-up before formatting
  - why: banker's rounding gave 0.01 gaps against the ERP
  - watch: Decimal only; a float brings the gap back

  ## Fast path
  - 2026-09-12 [x] 09:42 fix-typo-readme — Fix the install command (`README.md`)
  ```

  The recovery lines use the path from the repository root; the `:/` in
  front of the first one makes it work from any folder of the repository.
  They look the plan up by its path, not by a commit id, so they survive a
  rebase or a squash. Every non-empty line of a daily log is carried as it is, with
  the date of its file in front.
- Only after the digest is in place does it delete the folders and logs it
  covers. An empty month folder is removed.
- It does not stage and does not commit. After `--apply` it prints the
  exact `git add` command that takes the digest and the deletions
  together, because a plain `git commit -am` would leave the new digest
  out. Until the commit, the deletion is undone with `git restore`.
- Outside a git repository it refuses (exit 2).
- A plan closed late, in a month already compacted, lands again in
  `archive/<YYYY-MM>/` at the next sweep; the next compact merges its card
  into the existing digest.

Size: about 250 lines (file limit 300). Three guarantees account for
about 60 of them: the default-branch rule, the rebuild that cannot
duplicate, and the handling of plans with no card (section 7).

### 3. The session hook

`claude/hooks/micro-archive-sweep.sh` keeps moving `done` plans and past
daily logs into `archive/<YYYY-MM>/`. Two changes:

- the block that rewrites links in `INDEX.md` is removed, with the
  comments that describe it;
- after the moves it runs the script's listing from the project folder
  and, only when at least one plan or log can really be compacted, prints
  one line with that number and the compact command. No Python, a non-zero
  exit, or nothing to compact: it prints nothing. It never runs `--apply`.

No hook is added or removed, so the count checked by
`tests/test-hooks-claude.sh` does not change.

### 4. The skills

`micro-dev/SKILL.md`:

- Step 3 starts with recall on the files and subject of the request. The
  plan's `## Context` gains one line, `Past plans checked:`, that names
  each card that applies with its `watch` text, or says `none`. This is
  how a new plan starts from the traps already met.
- "Plan Index" is removed. "Finding Past Plans" becomes the recall
  command, with one line kept for the semantic search already described
  there, as the fallback when recall finds nothing. Every other mention of
  `INDEX.md` and of `description` goes.
- A short "Compact" section says when a month qualifies, that the command
  runs only on the user's word, and what it keeps and removes.
- "Archive Sweep" loses the link rewrite and stays otherwise: harnesses
  without the hook still need the two manual stages.
- The plan skeleton embedded in SKILL.md is replaced by a pointer to
  `references/PLAN_TEMPLATE.md`, which already holds the same structure
  and becomes required reading for a full plan. The tooling section loses
  what `claude/CONTEXT.md` already states in every Claude Code session,
  and the common-mistakes table loses the rows stated elsewhere in the
  file.
- Size: SKILL.md is 406 lines and the template 94, 500 together. After
  the change SKILL.md is at most 330 and the two together at most 440.

`references/PLAN_TEMPLATE.md` and `references/EXAMPLES.md`: add the
Outcome section and the `Past plans checked:` line, drop `description`
and the `INDEX.md` checklist item. The two worked examples that show a
finished plan get `status: done` and a filled card.

`executing-micro-plans/SKILL.md` (307 lines; it must not grow — amended at
the final review, 2026-12-24: at most 310, to keep two red flags the edit
had removed to fit):

- Phase 7: when every Definition of Done item passes, fill `## Outcome`
  (create the section if the plan has none), then set `status: done`. The
  proof, in the same message, is one bare command on the plan file that
  counts the four filled fields and must print 4.
- One red flag: `status: done` with no complete card.
- The two sentences that describe the archive are updated: an old plan may
  now exist only as a card in a monthly digest.

### 5. The rule for chat

`gemini/AGENTS.md` is the single source of the global rules for both
harnesses (`bootstrap.sh` links it as Claude Code's `AGENTS.md`). Section
1 gains the rule, in French like the rest of the file:

> Before answering a proposal to change or improve something in a project
> that has a `docs/micro/` folder, run recall with the file path when it
> is known, otherwise with English keywords (the language of the cards),
> and cite each card that applies: its slug and one line. No `docs/micro/`
> folder: skip.

The rule names the script by its two installed paths, the ones
`bootstrap.sh` creates for Claude Code and for agy. `claude/CONTEXT.md`,
row "Qu'est-ce qui a été décidé / tenté avant ?", is split: this session →
`ctx_search`; past work in the repo → recall.

So that the rule does not cost a permission prompt each time, the read-only
`recall` command is added to the allow lists in `claude/settings.json` and
`gemini/config/config.json`; `compact --apply` is never allowed there.
Both files are copied by `bootstrap.sh` only when absent, so `README.md`
says to add the entry by hand on a machine already installed.

### 6. This repository: INDEX.md and backfill

- `docs/micro/INDEX.md` is deleted.
- Every plan that is `done` at that time (11 today) gets its card written
  by hand, once, from its Context, Notes and Code Review. Aliases such as
  `T/` are expanded to real paths; `docs/micro/INDEX.md` is left out of
  `files`.

### 7. Plans without a card

The skills, the rule and the hook are global, but section 6 covers this
repository only. A read-only scan found 13 other projects on this machine
with a `docs/micro` folder: 148 plans, none with a card, and 11
`INDEX.md` files that nothing will read or write any more.

Decided by the user on 2026-12-23 (reduced card, written automatically):

- recall, for a plan with no card, takes its files from the backticked
  paths of the `Files touched` block and its words from the slug, `task`
  and `description`. It shows slug, status, path, `task` and the files
  found.
- compact, for a `done` plan with no card, writes a reduced card (`task`
  and the files found) instead of refusing. Nothing is lost compared with
  today's index line, and the full plan stays in git history.
- The micro-dev skill says that an `INDEX.md` found in a project is no
  longer used and can be removed with the user's agreement.

Not chosen: ignoring old plans in other projects (they would stay as
folders for ever, found by words only), and writing their cards by hand
project by project (a model would read each of the 148 plans).

### 8. What stays the same

Plan location, folder naming, the fast path and its daily log, the eight
existing section headings and their order, the execution log contract,
the `[~]` marker, and the rule that nothing is committed automatically.

## Checks

`tests/test-micro.py`, in the style of `tests/test-usage.py` (plain
script, `case_*` functions, the real command line run in a throwaway git
repository; months are computed from today's date). Five cases, about 200
lines:

1. recall by file: the card that names the same file comes first; a bare
   file name finds it; `micro-dev` does not hit `micro-dev-tests`; never
   more than 3 results, with the "more" line.
2. recall finds a card in each store (active plan, archived folder,
   digest) and shows a slug once when a folder and a digest both hold it.
3. `compact` without `--apply` changes nothing. With `--apply`: the digest
   holds each card and each daily-log line, the folders are gone, the two
   recovery lines of the digest really print the plan once the result is
   committed, recall still finds the cards, and a second run adds nothing.
4. `compact --apply` leaves in place, and says why: a file that is not
   tracked, a plan moved with `git mv` and not committed, a plan committed
   only on a side branch, and a month that is too recent.
5. The hook prints nothing for an old month in which nothing can be
   compacted, and one line when something can. Since the final review
   (2026-12-24) the hook cases live in `tests/test-micro-hook.py`, with
   its own CI step: they also cover the move of a done plan to its month,
   a listing that cannot be trusted (no script, failure, junk last line)
   and the git index, which the listing must leave alone.

The test is added to `.github/workflows/ci.yml` (its own step and the
scrub list) and to the test list in `README.md`. `README.md` also says, in
the `docs/micro/` line, that past months are digests and names the compact
command.

Instructions are measured, not assumed. The three baselines are run and
recorded **before** any skill or rule is edited, then run again after:

- a plan closed by `executing-micro-plans` has four filled card fields;
- a new plan written by `micro-dev`, in a fixture that holds a past card
  on the same file, names that card in `Past plans checked:`;
- an agent that receives a proposal for change, in the same fixture,
  cites the past card before answering. This one is a recorded
  observation read by a person: the harness grades files, not answers.

New fixtures and checks go into new files of
`claude/skill-sources/micro-dev-tests/`: the two existing ones are already
over the file limit.

## Constraints

- The repo is public: no personal absolute path and no private name in a
  card or a digest. `scrub-check.sh` refuses them at commit.
- Plans are executed by other harnesses: commands in plans and skills
  stay bare (`python3 …`, never a local wrapper).
- File limit 300 lines (hard 500), functions 50 lines.
- Another session is editing `docs/micro/` and `INDEX.md` on this branch
  at the time of writing. The work starts from a committed tree.

## Left to the builder

- The exact wording of recall's output lines and of the hook's line.
- How the default branch is found (remote head first, local `main` or
  `master` otherwise) and how to keep the hook's listing to a few git
  calls, within its 10-second limit.
- The exact form of the allow-list entries; if agy has no such entry, say
  so in the README.
- Scenario ids and fixture names in the scenario harness.
- `claude/freshness.json` does not track the two skills: nothing to do.

## Known limits

- A card is as good as the sentence written at close. Recall cannot find
  what the card does not say.
- Word search is literal: no synonyms, no translation. The rule asks for
  English keywords; a file path does not have this limit.
- A card keeps the path the file had when the plan closed. After a rename,
  recall on the new path misses it; a move between folders is still found
  by the bare file name.
- Nothing can be compacted before its plans are in the default branch. On
  a long-lived branch, old months wait for the merge.
- After compaction, steps, execution log and review are two git commands
  away, and need the full history (not a shallow clone).
- The month of a plan is the month in its folder name, its creation date.
  A plan created long ago and closed today lands in an old month and can
  be compacted at once.
- An incomplete card is caught at close by a count, not by a judgement of
  its quality.

Parked at the final review (2026-12-24, ruling R26 of the build ledger).
Each is a behaviour of the script as it ships:

- The printed `next: git add` command fails when the current branch does
  not track an item that the default branch holds (a plan archived on the
  default branch and moved with a plain `mv` on this one). Nothing is
  staged; `git restore --source <default branch> -- <path>` brings the
  item back.
- A folder name inside a path is not a hit: `recall hooks` misses a card
  whose file is `claude/hooks/x.sh`. Write the folder from the project
  root (`claude/hooks`).
- On macOS, a file whose name is stored decomposed on disk (an accent as
  a separate character) keeps its plan for ever, with the reason `not in
  the default branch`. Nothing is deleted.
- Front matter with no closing `---` is read to the end of the file, and
  the last `status:` line at the start of a line wins.
- Two identical lines of one daily log become one line in the digest. The
  same rule is what keeps a second run from doubling the lines.
- Without `refs/remotes/origin/HEAD`, the local `main` or `master` is the
  default branch, even when `origin/main` exists and is behind. The plan
  is then compacted before it is pushed; local history still holds it.
- A recall term that starts with a dash is read as an option and stops
  the command (exit 2). Put `--` before the terms.
- A sub-folder of a plan that can be listed but not entered (read without
  search permission) stops `compact` with a traceback before anything is
  written.
