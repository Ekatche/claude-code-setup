---
name: claude-automation-recommender
description: Use when the user asks which Claude Code automations a codebase should have — hooks, subagents, skills, plugins or MCP servers — wants to optimize or audit their Claude Code setup, asks how to equip a freshly cloned project for Claude Code, or asks for ideas for one automation type ("quels hooks pour ce projet", "outiller ce repo pour Claude Code", "recommande-moi des automatisations", "what should I automate here").
allowed-tools:
  - Read
  - Glob
  - Grep
  - Bash
  - WebFetch
---

# Claude Automation Recommender

Recommend the Claude Code automations a codebase is missing: hooks,
subagents, skills, plugins, MCP servers. Each recommendation is backed by a
file of the project, ranked, and written so that it can be applied by its ID.

**This skill is read-only.** It creates and modifies nothing. Applying a
recommendation is the job of `claude-automation-applier`.

## Workflow

### 1. Inventory what is installed

```bash
python3 <this skill's directory>/scripts/inventory.py <project directory>
```

It lists hooks, subagents, skills, enabled plugins (with the skills, agents
and commands each one ships) and MCP servers, at project and user scope. Its
output is the installed set for the rest of the work. If its `Problems`
section is not empty, repeat those lines in the report: an unreadable config
file means the inventory has a hole.

Run it before looking at the code. Recommending something the user already
has costs them a review for nothing and makes the whole report look careless.

### 2. Measure how the project is used

```bash
python3 <this skill's directory>/scripts/usage.py --project <project directory>
```

It counts, over the last 30 days of this project's sessions, the calls to
each skill, subagent type, slash command and shell command head, and lists the
installed skills and agents that had no call. Usage shows needs the code does
not: the procedure the user repeats by hand, the work they hand to a generic
agent.

Read its output and nothing else. Never open the transcript files it reads
(the `projects` folder of the config dir), with any tool or script: they hold
the user's prompts, command arguments and the text of other tasks, and a
report gets pasted and shared. The script prints names and counts only, on
purpose. When a count does not say what the calls were about, say so in the
report or ask the user.

If it exits with status 2, or every section is `(none)`, write `not measured`
on the **Usage** line of the report, with the reason, and work from the code
alone.

### 3. Read the project's signals

Manifests (`package.json`, `pyproject.toml`, `go.mod`, `Cargo.toml`),
formatter, linter and type-checker config, test setup, CI workflows, env and
lock files, migrations, `Makefile` or scripts, `CLAUDE.md`. Note the
`path:line` of each signal as you read: it becomes the evidence.

### 4. Turn signals into candidates

Use the reference for each type. Read only the ones you need.

| Type | Recommend when the project shows | Reference |
|---|---|---|
| Hook | A mechanical rule to run on every edit, command or turn | [references/hooks.md](references/hooks.md) |
| Subagent | A recurring review that needs judgment and its own context | [references/subagents.md](references/subagents.md) |
| Skill | A repeated multi-step procedure the user triggers | [references/skills.md](references/skills.md) |
| Plugin | Several related needs an official bundle already covers | [references/plugins.md](references/plugins.md) |
| MCP server | An external system Claude should query or drive | [references/mcp-servers.md](references/mcp-servers.md) |

Rows of the usage report are signals too:

- A shell head or slash command repeated across several sessions, for a
  procedure this repository defines (a `Makefile` target, a migration folder):
  **skill** candidate.
- Repeated calls to a generic agent such as `general-purpose`, and no agent
  written for this project's recurring work: **subagent** candidate.
- An installed skill or agent with no call here: do not recommend a second one
  for the same job. List it under *Already in place* with `0 calls`. No call
  in 30 days does not make it useless, so it is not a reason to remove it.

A candidate becomes a recommendation only when both hold:

1. **Evidence**: at least one `path:line` in this project shows the need. A
   usage row adds to it and never replaces it.
2. **Not covered**: nothing in the inventory does the same job, at any scope,
   including what an enabled plugin ships.

- If it is covered, list it under *Already in place*.
- If the installed item does the job badly (a hook that breaks on paths with
  spaces, a reviewer that lacks the project's rules), recommend a **change**
  to that item, with its own ID, instead of a new one.
- If there is no evidence, drop it or list it under *Not recommended*.

### 5. Rate and select

- **Impact**: `high`, `medium` or `low`. How often it fires, multiplied by
  what the mistake it prevents costs or the time it saves. When usage was
  measured, "how often" is the calls and sessions of the row, not a guess.
- **Effort**: `S` one file or one command; `M` a script, a skill or an agent
  prompt to write; `L` needs an account, a secret, or a design decision.
- **Scope**: `project` when the evidence is specific to this repository or
  the team should share it; `user` when the habit holds across the user's
  projects.

Order by impact, then by lowest effort. Keep the top 1–2 per type. If the
user asked for one type only, give 3–5 of that type and no other type.

### 6. Check every command

Copy commands from the references. For anything that is not there, look it up
in the official documentation (Context7, or the Claude Code docs) before
writing it. If it cannot be checked, write `unverified` next to it and name
the page to check. A wrong install command costs the user more than a missing
one.

### 7. Write the report

Reply in the user's language. Keep the section order, the field labels and
the IDs exactly as below: the user and `claude-automation-applier` refer to
recommendations by ID and read the fields by name.

```markdown
## Claude Code automation recommendations — <project name>

**Profile**: <languages, frameworks, lint and test tools, CI>
**Usage**: <the `window` line of the usage report | not measured: <reason>>

### Already in place
- <type>: <name> (<scope>, `<path>`)

### Before automating
- <fact> (`path:line`) — blocks <ID>

### Recommendations

#### H1 · Hook · <short title>
- Priority: impact <high|medium|low> · effort <S|M|L> · scope <project|user>
- Evidence: `path:line` (<what it shows>) · usage: `<row name>` <calls> calls in <sessions> sessions
- Action: <hook: `Event · matcher` first, then what it runs; plugin or MCP server: the exact command; otherwise what to add or change, in one or two sentences>
- Target: <files that will be created or changed>
- Verify: <one observable check that proves it works>

### Not recommended
- <candidate> — <already covered by X | no evidence | unverified>

**Start with**: <ID> — <one-sentence reason>.
**To apply**: name the IDs, for example "applique H1 et A1".
```

- IDs: `H` hook, `A` subagent, `S` skill, `P` plugin, `M` MCP server,
  numbered per type in priority order (`H1`, `H2`, `A1`).
- The `· usage:` part of *Evidence* appears only when a row of the usage
  report supports the recommendation. Its name and numbers are copied from
  that row.
- A change to an installed item is a recommendation like any other: it fills
  every field, and a hook still names its event and matcher.
- Recommendations appear in one list, highest priority first, whatever their
  type.
- *Before automating* holds only what blocks a recommendation of this report:
  a linter that cannot run blocks a lint hook. Omit the section when nothing
  blocks.
- *Not recommended* has at most five lines. Omit it when empty.
- If you noticed code problems unrelated to automation (a secret committed, a
  logic bug), add one last line, `**Noticed outside automation**:`, with at
  most three facts and their `path:line`. They are not recommendations and get
  no ID.

## Common mistakes

| Mistake | Instead |
|---|---|
| Recommending an agent or skill that an enabled plugin ships | Read the `ships` column of the inventory |
| Evidence such as "the project uses React" | Cite the line: `package.json:17` |
| Opening a transcript to see what the calls were about | Keep to the names and counts of `usage.py`; ask the user for the rest |
| Turning the report into a code review | One `Noticed outside automation` line, three facts at most |
| An install command written from memory | Copy it from the references or check the docs |
| A hook that runs a tool nobody proved runs here | Put the broken tool under *Before automating* |
