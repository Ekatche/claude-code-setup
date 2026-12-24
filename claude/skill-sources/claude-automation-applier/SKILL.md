---
name: claude-automation-applier
description: Use when the user asks to apply, install, set up or implement Claude Code automation recommendations — named by ID from a claude-automation-recommender report ("applique H1 et A1", "ok pour H2", "mets en place les recos", "apply H1 and M2") or described directly as a hook, subagent, skill, plugin or MCP server to add to a project or to the user config.
allowed-tools:
  - Read
  - Write
  - Edit
  - Glob
  - Bash
  - AskUserQuestion
---

# Claude Automation Applier

Apply the recommendations the user named, verify each one, and hand back a
receipt. Nothing else is applied, and nothing is committed.

The mechanics (merging a settings file, writing a hook, an agent file) need no
instructions here. This skill fixes what must be the same every time: which
items are applied, where each scope writes, what needs a question first, and
the shape of the receipt.

## 1. Resolve what to apply

- The user names IDs (`H1`, `A2`, `M1`): find the report they come from in the
  conversation or in the pasted text, and apply exactly those. Each one
  carries `Priority` (with its scope), `Action`, `Target` and `Verify`.
- "All of them" means every recommendation of the report. The questions of
  step 3 still apply.
- No report in the conversation: run `claude-automation-recommender` first.
  Do not make up recommendations to have something to apply.
- The scope is the one in the report, unless the user states another ("en
  global", "pour l'équipe"). What the user says wins.

## 2. Where each scope writes

| Scope | Files |
|---|---|
| project | `.claude/settings.json`, `.claude/hooks/`, `.claude/agents/`, `.claude/skills/`, `.mcp.json`, and the routing block of the instruction file (section 4) |
| user | the config dir: `$CLAUDE_CONFIG_DIR`, else `~/.claude` |

**User scope: look before writing.** List an existing entry of the config
dir's `agents/`, `hooks/` or `skills/` with `ls -la`. If the entries are
symlinks into a git repository, that repository is the source of the config:

- Create each new file inside the repository, next to the files the existing
  symlinks point to, then link it into the config dir the same way.
- Edit in place the files that are regular files in the config dir (usually
  `settings.json`).
- Read the repository's README or AGENTS file: it says which registries to
  update (a list of skills, an expected count in a test) and which side is the
  source for a file kept in both places. Run its tests.
- Do not run a repository-wide sync or bootstrap script. List it under
  *Pending* with what it would do.

A regular file dropped into a symlink-managed config dir is invisible to
version control and is lost on the next machine.

## 3. Ask first, only for these

Naming an ID approves the file changes that ID describes. Ask
(`AskUserQuestion`) before:

- A command that changes the machine beyond the files of the target scope:
  `claude plugin install` or `uninstall`, `claude mcp add --scope user`, a
  package install. If the user already said not to run it, do not ask: list
  it under *Pending*.
- Replacing a `Target` that already exists with different content.

**Secrets.** Never write a secret value into a file. Reference it as
`${VAR}`, and put the argument in single quotes on a command line so the
shell does not expand it. Tell the user which variable to set. If the user
pasted a secret into the conversation, say that it now sits in the
conversation history and should be rotated.

## 4. Apply and verify, one item at a time

- Merging into an existing file keeps every key and entry that was there and
  leaves untouched parts as they were.
- Syntax for each type is in the recommender's references:
  `../claude-automation-recommender/references/` (`hooks.md`, `subagents.md`,
  `skills.md`, `plugins.md`, `mcp-servers.md`).
- A skill with real logic is written with `skill-creator` when it is
  installed. A skill that is only a frontmatter and a title is not applied:
  its status is `partial`.
- Run the item's `Verify` line. For a hook, pipe one payload that must be
  denied or acted on and one that must pass, and keep each command with its
  exit code. If the check cannot run here (the tool is not installed), the
  status is `applied, unverified`, with the reason.
- If you made a backup copy of a file, remove it once the check passes or
  name it in the receipt.
- **Routing block.** After the last subagent, skill or command of a
  project-scope request is applied, run
  `python3 <skill dir>/scripts/router.py <project>`, then the same command
  with `--check`, which must exit 0. An agent that the project's
  instructions do not name is rarely called. The script picks the
  instruction file (`AGENTS.md` when `CLAUDE.md` imports it, otherwise
  `CLAUDE.md`, created when missing) and rewrites only its marked block.
  Leave that table to the script: a row written by hand is what `--check`
  reports as stale.

## 5. Receipt

Reply in the user's language. Keep the sections, the columns and the status
words as below.

```markdown
## Applied — <scope>

| ID | Status | Files | Verification |
|---|---|---|---|
| H1 | applied | `.claude/settings.json`, `.claude/hooks/protect-files.sh` | payload `.env` → exit 2 · payload `src/a.ts` → exit 0 |
| P1 | pending | — | command below, not run |

Instruction file: `CLAUDE.md` — routing block written (2 rows) · `router.py --check` → exit 0

### Pending (yours to run)
<commands, in a code block, with one line on what each does>

### Limits
- <what an applied automation does not cover; three lines at most>

### Not applied
- <IDs of the report that were not requested>

Nothing was committed. New hooks and agents load in a new session.
```

- Status is one of `applied`, `applied, unverified`, `partial`, `pending`,
  `skipped`, `failed`. One row per requested ID, in the order requested.
- Omit *Pending*, *Limits* or *Not applied* when empty.
- The `Instruction file:` line is there when a subagent, skill or command
  was applied in project scope, and only then. When the script created the
  file, add `/claude-md-management:claude-md-improver` under *Pending*: a
  file that holds only the routing block still lacks the build and test
  commands.
- A problem noticed outside the request (a secret tracked by git, a broken
  test) goes in one last line, `**Noticed outside this request**:`, with at
  most three facts. Do not fix it.
