# Hooks reference

Facts checked against the official Claude Code hooks documentation on
2026-12-22. Re-check the docs before relying on anything not listed here.

## Contents
- Mechanics: where hooks live, schema, stdin payload, exit codes
- Signal → hook table
- Working patterns: format on edit, protect files, check at end of turn
- Pitfalls

## Mechanics

Hooks are declared in a settings file: `.claude/settings.json` (project,
shared through git), `.claude/settings.local.json` (project, personal) or the
user `settings.json` in the config dir.

```json
{
  "hooks": {
    "PostToolUse": [
      {
        "matcher": "Edit|Write",
        "hooks": [
          { "type": "command", "command": "bash \"$CLAUDE_PROJECT_DIR/.claude/hooks/format.sh\"", "timeout": 30 }
        ]
      }
    ]
  }
}
```

- `matcher` is a regex on the tool name. `timeout` is in seconds.
- Handler types: `command`, `http`, `mcp_tool`, `prompt`, `agent`.
- Events most useful for a project: `PreToolUse`, `PostToolUse`, `Stop`,
  `UserPromptSubmit`, `SessionStart`, `Notification`, `PreCompact`. The full
  list is longer (35 events); read the docs for the others.
- stdin is one JSON object: `tool_name`, `tool_input` (for Edit, Write and
  Read: `file_path`, absolute), `cwd`, `hook_event_name`, `session_id`,
  `permission_mode`. For Bash: `tool_input.command`.
- Exit 0: success. Exit 2: blocking error, stderr is shown to Claude as the
  reason. Any other code: non-blocking error.
- A `PreToolUse` hook can also deny with JSON on stdout and exit 0:
  `{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"..."}}`
  (`allow`, `deny`, `ask`, `defer`). The top-level `decision` field is
  deprecated for `PreToolUse`.

## Signal → hook

| Evidence in the project | Hook | Event · matcher |
|---|---|---|
| Formatter config (`.prettierrc*`, `[tool.ruff]`, `rustfmt.toml`, `go.mod`) | Format the edited file | PostToolUse · `Edit\|Write` |
| Linter config with autofix (`eslint.config.*`, `[tool.ruff.lint]`) | Lint the edited file, exit 2 on remaining errors | PostToolUse · `Edit\|Write` |
| `tsconfig.json` with `strict`, `[tool.mypy]` | Type-check once per turn, not per edit | Stop |
| `.env*` files, `credentials.json`, key files | Deny edits to them | PreToolUse · `Edit\|Write` |
| Lockfile (`package-lock.json`, `uv.lock`, `Cargo.lock`) | Deny direct edits | PreToolUse · `Edit\|Write` |
| Applied migrations (`prisma/migrations/`, `alembic/versions/`) | Deny edits to existing migration files | PreToolUse · `Edit\|Write` |
| Schema that generates code (`schema.prisma`, OpenAPI file) | Regenerate after an edit to that file | PostToolUse · `Edit\|Write` |
| A pre-commit check the team relies on | Deny `git commit --no-verify` | PreToolUse · `Bash` |
| Long tasks, user away from the terminal | Desktop notification | Notification |

Recommend a test-runner hook only when the test command is fast and proven to
run. A slow or broken hook is removed by the user within a day.

## Working patterns

Format on edit, as a script the settings file points to:

```bash
#!/usr/bin/env bash
# PostToolUse (Edit|Write): format the edited file. Never fail the edit.
file=$(jq -r '.tool_input.file_path // empty')
case "$file" in
  *.ts|*.tsx|*.js|*.jsx|*.json|*.md) npx prettier --write --ignore-unknown -- "$file" >&2 ;;
esac
exit 0
```

Protect files:

```bash
#!/usr/bin/env bash
# PreToolUse (Edit|Write): deny edits to secrets and generated files.
# Fail closed: an unreadable payload blocks the edit.
file=$(jq -er '.tool_input.file_path') || { echo "protect-files: unreadable payload" >&2; exit 2; }
case "$(basename -- "$file")" in
  .env|.env.local|.env.production) echo "protect-files: $file holds secrets" >&2; exit 2 ;;
  package-lock.json)               echo "protect-files: change the lockfile through npm" >&2; exit 2 ;;
esac
exit 0
```

Check at end of turn:

```bash
#!/usr/bin/env bash
# Stop: type-check once per turn. stop_hook_active guards against a loop.
[ "$(jq -r '.stop_hook_active // false')" = "true" ] && exit 0
cd "$CLAUDE_PROJECT_DIR" && npx tsc --noEmit >&2 || exit 2
```

## Pitfalls

- A hook on `Edit|Write` does not see writes made through Bash
  (`echo x >> .env`). Say so in the recommendation when it matters.
- `jq -r '.tool_input.file_path' | xargs cmd` breaks on paths with spaces.
  Read the path into a variable and quote it.
- A hook must not install anything. If the tool is missing, exit with a
  message instead.
- Per-edit type checking is slow on large projects. Prefer `Stop`.
- `$CLAUDE_PROJECT_DIR` points to the project root inside a hook command; use
  it instead of a relative path, since the working directory can change.
