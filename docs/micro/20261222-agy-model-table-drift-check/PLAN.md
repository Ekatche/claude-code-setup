---
task: Report when the model table of the instruction files no longer matches what agy lists
description: drift-check.sh new section compares the agy model IDs cited in claude/CONTEXT.md and gemini/AGENTS.md (gemini-3.6-flash-high, claude-sonnet-4-6, gpt-oss-120b-medium…) with the output of `agy models`; reports IDs cited but no longer listed, and listed but not documented; claude/freshness.json entry for claude/CONTEXT.md
status: blocked
created: 2026-12-22
---

# agy model table drift check

## Context
- Existing code checked:
  - Model IDs that can go stale are only in the agy table of `claude/CONTEXT.md` (10 distinct IDs) and once in `gemini/AGENTS.md`. The 26 agents use aliases (`sonnet` ×23, `opus` ×3), now enforced by `tests/test-references.py`.
  - `drift-check.sh` is the read-only machine report (plugins, CLI, unlinked files). A model check is a machine check too: the source of truth is the `agy models` command, which CI cannot run.
- Fresh info looked up: `agy models` run on 2026-12-22 returned `Error: Please sign in to view available models. Launch the CLI without arguments to sign in.`
- Git status checked: dirty with known uncommitted work of this session.

## Simpler Alternative Considered
A dated entry for `claude/CONTEXT.md` in `claude/freshness.json`, re-checked by hand every 90 days. Weaker: it tells when to look, not what changed. Kept as part of this plan, not instead of it.

## Surgical Scope
- **Files touched**: `drift-check.sh`, `claude/freshness.json`, `README.md`
- **Files NOT touched**: all others — the model table itself in `claude/CONTEXT.md` is only reported on; updating it stays a decision of the user.
- **Symbols replaced** (→ to delete before done): none
- **Symbols extended** (→ keep): none

## Definition of Done
- [ ] To write once the blocker is lifted: the exact commands depend on the output format of `agy models`, which could not be observed.

## Steps
- [ ] Step 1: To write once the blocker is lifted.

## Code Review
- Dead code removed:
- Build status:
- Type errors:
- Unintended side effects:
- Security surface touched:
- Verdict:

## Execution Log
(append-only, filled by executing-micro-plans)

## Notes
- Blocker (2026-12-22): `agy` is not signed in in this environment, so `agy models` prints no model list. Its output format is unknown, and a parser written from a guess would be worse than no check. Signing in is an interactive flow the user runs. Next concrete action: the user signs in to agy, then `agy models` is run once and this plan's Definition of Done and Steps are written from the real output.
- When unauthenticated, the new section must say so in one line ("not verifiable: agy not signed in") and count as drift, never pass silently.
- Open point on the Claude side, for the user: `claude --help` names `fable`, `opus` and `sonnet` as aliases. The "Choix du modèle pour les agents" table of `claude/CONTEXT.md` lists `haiku`, `sonnet`, `opus` only, and `tests/test-references.py` accepts `sonnet`, `opus`, `haiku`, `inherit`. Whether `fable` is a valid value for an agent's `model` key was not checked against the documentation.
