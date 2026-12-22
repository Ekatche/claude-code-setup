# Subagents reference

Frontmatter checked against the official Claude Code subagent documentation
on 2026-12-22.

## Mechanics

A subagent is one Markdown file: `.claude/agents/<name>.md` (project, wins on
a name clash) or `agents/<name>.md` in the user config dir. Plugins ship
agents too; they rank below both.

```markdown
---
name: migration-reviewer
description: Read-only review of database migrations for destructive or irreversible operations. Use before merging any change under the migrations directory.
tools: Read, Glob, Grep
model: sonnet
---
You review migrations. Never edit files and never run a migration.
Report one finding per line: severity, `file:line`, the risk, the remedy.
```

- Required: `name`, `description`. The description decides when Claude
  delegates, so it states the trigger.
- `tools`: comma-separated string or YAML list. Omitted means the agent
  inherits every tool. A reviewer gets `Read, Glob, Grep` (and `Bash` only if
  it must run a command); leaving out `Edit` and `Write` is what makes it
  read-only.
- `model`: `sonnet`, `opus`, `haiku`, `inherit`, or a full model ID.
- Other fields exist (`disallowedTools`, `permissionMode`, `maxTurns`,
  `skills`, `mcpServers`, `hooks`, `memory`, `isolation`, `effort`, `color`);
  read the docs before recommending one.

## Signal → subagent

| Evidence in the project | Subagent | Tools |
|---|---|---|
| Auth, payment or personal-data code (`auth/`, Stripe SDK, JWT handling) | security reviewer for those paths | read-only |
| Migrations directory, a migration with a raising or empty downgrade | migration reviewer | read-only |
| Route handlers without an OpenAPI file | API documenter | read + write to `docs/` |
| Many source files per test file | test writer scoped to the test framework in use | read + write |
| Component library, user-facing pages | accessibility reviewer | read-only |
| Hot paths with ORM queries in loops | performance analyzer | read-only + Bash |

## When not to recommend one

- An installed agent already does the job, at any scope, including agents
  shipped by an enabled plugin. Recommend extending its prompt with the
  project's rules instead: that is a change to an existing file, not a new
  agent.
- The need is a fixed sequence of steps the user triggers. That is a skill.
- The check is mechanical (a regex, a linter rule). That is a hook.

## Model choice

`haiku` for mechanical lookups, `sonnet` for review and code by default,
`opus` only where the reasoning is heavy enough to justify the cost.
