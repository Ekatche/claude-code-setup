---
task: Gate only broad greps and shorten the search reminders
description: block-grep-search.sh PreToolUse hook false positives, allow rtk grep on named files, count ast-grep/mgrep in the same command, shorter deny message and UserPromptSubmit reminder, search rules in CONTEXT.md AGENTS.md agents, sg deprecated to ast-grep
status: done
created: 2026-12-23
---

# Gate only broad greps and shorten the search reminders

## Context
- Existing code checked: `claude/hooks/block-grep-search.sh`, `track-search.sh`, `search-rule-reminder.sh`, Gemini ports, rule block copied in 20 agents and one template.
- Measured on transcripts since 2026-11-02: 472 Bash greps denied, 374 of them on named files, 73 with ast-grep or mgrep already in the same command.
- Fresh info looked up: ast-grep 0.51.4 prints "`sg` is deprecated. Use `ast-grep` instead."
- Git status checked: uncommitted Tavily removal from this session, plus the user's edits in `hubspot-specialist.md` and `freshness.json`. Only exact-match replacements are applied there.

## Simpler Alternative Considered
Allow every `rtk grep`, as the Gemini hook does. Rejected: searches over a whole directory return the largest results and are what the user wants to target better.

## Surgical Scope
- **Files touched**: `claude/hooks/block-grep-search.sh`, `claude/hooks/search-rule-reminder.sh`, `claude/CONTEXT.md`, `gemini/AGENTS.md`, `gemini/hooks/block-grep-search-gemini.sh`, `gemini/hooks/search-rule-reminder-gemini.sh`, `gemini/config/skills/{ast-grep-search,code-search}/SKILL.md`, the agents holding the shared rule block, `agent-template.md`, `micro-dev/SKILL.md`, `executing-micro-plans/SKILL.md`, `sync-audit/SKILL.md`, `tests/test-hooks-claude.sh`, `tests/test-block-grep-search.sh` (new)
- **Files NOT touched**: `track-search.sh`, `large-read-warning.sh`, `settings.json`, rtk and context-mode configuration
- **Symbols replaced** (→ to delete before done): the 30-line deny message
- **Symbols extended** (→ keep): the gate decision in `block-grep-search.sh`

## Definition of Done
- [x] Gate behaviour: `bash tests/test-block-grep-search.sh`
- [x] Hooks valid: `bash tests/test-hooks-claude.sh && bash tests/test-hooks-gemini.sh`
- [x] Agents and references valid: `python3 tests/test-agents.py && python3 tests/test-references.py && python3 tests/test-skills-gemini.py`
- [x] Reminder under 900 characters: `echo '{"session_id":"t"}' | bash claude/hooks/search-rule-reminder.sh | jq '.hookSpecificOutput.additionalContext|length'`
- [x] No dead code: `git grep -nE '(^|[^a-z-])sg (outline|-p)' -- '*.md' ':!docs'` returns nothing
- [x] Type check: n/a, no type checker for shell in this repo

## Steps
- [x] Step 1: Write `tests/test-block-grep-search.sh` and see it fail on the current hook
- [x] Step 2: Make the hook deny only broad searches, count a superior tool in the same command, shorten the message
- [x] Step 3: Shorten the per-message reminder
- [x] Step 4: Align the rules in CONTEXT.md, AGENTS.md, agents, template and skills; replace `sg` with `ast-grep`
- [x] Step 5: Replay the past denied commands through the new hook
- [x] Step 6 (teardown): Delete all dead code created by this plan. Run an orphan scan bounded to the replaced symbols. Confirm 0 orphans.

## Code Review
- Dead code removed: yes
- Build status: pass (all test scripts exit 0)
- Type errors: none (no type checker for shell)
- Unintended side effects: none found; the gate is deliberately looser on named files
- Security surface touched: yes, the hook parses command text (semgrep security-audit and secrets: pass; a test proves the text is never executed)
- Verdict: ✅ DONE

## Outcome
- files: `claude/hooks/`, `claude/agents/`, `claude/CONTEXT.md`, `claude/skill-sources/micro-dev/`, `claude/skill-sources/executing-micro-plans/`, `claude/skill-sources/sync-audit/`, `claude/skill-sources/sync-new-specialist/references/`, `gemini/AGENTS.md`, `gemini/hooks/`, `gemini/config/skills/`, `tests/test-hooks-claude.sh`, `tests/test-block-grep-search.sh`
- changed: the search gate blocks only broad searches (greps of named files and commands that also run ast-grep or mgrep pass), its messages are shorter and the written search rules use ast-grep instead of sg
- why: most denied greps targeted files already named or already came with a superior search tool
- watch: block-grep-search.sh parses untrusted command text: never execute it and keep the `|| echo broad` fallback; the agy gate keeps its own rule, and the shared search rule is copied into many agent files

## Execution Log
- 2026-12-23T22:28Z | claude-code | step 1 | done | `bash tests/test-block-grep-search.sh` exit 1 on the old hook, 13 failures as intended
- 2026-12-23T22:28Z | claude-code | step 2 | started
- 2026-12-23T22:30Z | claude-code | step 2 | done | `bash tests/test-block-grep-search.sh` exit 0
- 2026-12-23T22:30Z | claude-code | step 3 | done | reminder is 755 characters
- 2026-12-23T22:30Z | claude-code | step 4 | done | agents, references and skills tests exit 0
- 2026-12-23T22:30Z | claude-code | step 5 | done | 472 past denials replayed: 364 allowed, 108 denied
- 2026-12-23T22:30Z | claude-code | step 6 | done | no `sg outline` or `sg -p` left in Markdown outside docs
- 2026-12-23T22:30Z | claude-code | step all | done | full Definition of Done re-run, all exit 0

## Notes
- The hook parses untrusted command text. It must never execute it, and must fall back to the previous strict rule when parsing fails.
- Baseline: `test-hooks-claude.sh` failed before this plan (15 hooks, 14 expected). The expected count was stale and is now 15.
- agy keeps its own rule: `rtk grep` always passes, raw `grep` needs a targeted search first. Only its wording changed.
- Steps 3 to 6 were logged together at close-out, not one by one.
