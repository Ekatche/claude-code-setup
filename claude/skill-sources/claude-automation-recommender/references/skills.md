# Skills reference

Frontmatter checked against the official Claude Code skills documentation on
2026-12-22.

## Mechanics

A skill is a directory with a `SKILL.md`: `.claude/skills/<name>/SKILL.md`
(project) or `skills/<name>/SKILL.md` in the user config dir. It can bundle
scripts, templates and reference files next to it.

```markdown
---
name: new-migration
description: Create and review a database migration for this project.
disable-model-invocation: true
argument-hint: <migration title>
---
1. Create the revision: `uv run alembic revision -m "$ARGUMENTS"`.
2. Write both upgrade and downgrade. Flag any data loss and ask first.
```

- All fields are optional; `description` is what makes Claude find the skill.
- Invocation control: `disable-model-invocation: true` makes it user-only
  (`/name`), right for anything with a side effect (deploy, migrate, release).
  `user-invocable: false` makes it Claude-only background knowledge. Omit both
  and either can invoke it.
- Tool limits use `allowed-tools` / `disallowed-tools`. `tools` is a subagent
  key and is ignored in a skill.
- `context: fork` runs the skill in a subagent (`agent: Explore`, `Plan`,
  `general-purpose` or a custom agent).
- Arguments: `$ARGUMENTS`, `$1`, `$2`. Dynamic context: `` !`command` `` is
  replaced by the command's output when the skill loads.
- Other fields exist (`when_to_use`, `model`, `effort`, `paths`, `hooks`,
  `shell`); read the docs before recommending one.

## Signal → skill to create

| Evidence in the project | Skill | Invocation |
|---|---|---|
| Migrations directory and a migrate command in the Makefile or scripts | `new-migration`, with the project's review rules | user-only |
| A components directory where files follow one shape | `new-component`, with a template file | user-only |
| Route handlers plus an OpenAPI file to keep in step | `api-doc` | both |
| A release workflow, a changelog file | `release-notes`, fed by `` !`git log` `` | user-only |
| A pull-request template or a checklist in `CONTRIBUTING.md` | `pr-check` | user-only |
| Conventions written in prose that reviewers keep repeating | `project-conventions` | Claude-only |
| A setup section in the README with several manual steps | `setup-dev`, with a prerequisite script | user-only |

A skill is worth recommending when the evidence shows a repeated procedure:
the same steps in a Makefile target, a README section, or several files built
the same way. One file of a kind is not a pattern.

## Already packaged

Before recommending a skill to write, check whether an installed or official
plugin provides it (see `plugins.md`). In `claude-plugins-official`,
`commit-commands` and `feature-dev` provide commands (`/commit`,
`/commit-push-pr`, `/feature-dev`), `frontend-design` and `plugin-dev` provide
skills. Writing a new skill well is its own job: point to `skill-creator`
when it is installed.
