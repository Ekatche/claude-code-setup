# Plugins reference

Names checked on 2026-12-22 against a local copy of the
`claude-plugins-official` marketplace. A marketplace changes: confirm a name
with `claude plugin details <name>` before recommending it when in doubt.

## Mechanics

```bash
claude plugin marketplace add anthropics/claude-plugins-official
claude plugin install <name>@claude-plugins-official      # add --scope project to share it
claude plugin list
claude plugin details <name>
claude plugin enable|disable <name>
claude plugin uninstall <name>
```

An enabled plugin appears in a settings file as
`"enabledPlugins": {"<name>@<marketplace>": true}`.

A plugin bundles skills, commands, agents, hooks and MCP servers. Whatever an
enabled plugin ships counts as installed: do not recommend writing an agent
or a skill that an enabled plugin already provides.

## Signal → plugin (`claude-plugins-official`)

| Evidence in the project | Plugin | Provides |
|---|---|---|
| Pull-request workflow, CI on every push | `code-review` | multi-agent review of a pull request |
| Same, deeper review by aspect (tests, types, comments) | `pr-review-toolkit` | review agents |
| Conventional commit rules, frequent small commits | `commit-commands` | `/commit`, `/commit-push-pr` |
| User-facing UI (React, Vue, Angular) | `frontend-design` | design guidance skill |
| Features that span several layers | `feature-dev` | `/feature-dev`, explorer, architect and reviewer agents |
| Auth, payment or secret handling | `security-guidance` | warnings on risky edits |
| The user keeps correcting the same behaviour | `hookify` | turns a correction into a hook |
| A `CLAUDE.md` that has grown or gone stale | `claude-md-management` | audit and revision of instruction files |
| The project builds an MCP server | `mcp-server-dev` | skills to build and package one |
| The project builds a Claude Code plugin | `plugin-dev` | skills for skills, hooks, commands, agents |
| TypeScript, Python, Go, Rust, C/C++, Java, Kotlin, Swift, C#, PHP, Lua | `typescript-lsp`, `pyright-lsp`, `gopls-lsp`, `rust-analyzer-lsp`, `clangd-lsp`, `jdtls-lsp`, `kotlin-lsp`, `swift-lsp`, `csharp-lsp`, `php-lsp`, `lua-lsp` | language server |
| An external service with an official MCP plugin | `context7`, `playwright`, `github`, `linear`, `sentry`, `slack`, `notion`, `supabase`, `atlassian` | MCP server |

## Names that do not exist

`anthropic-agent-skills` and `mcp-builder` are not in the marketplace
(`mcp-builder` is now `mcp-server-dev`). There is no docx, xlsx or pdf plugin
in it either.

## When not to recommend a plugin

- It is already enabled at any scope.
- Two installed plugins already do the same job: adding a third makes the
  choice of tool less predictable, not more.
- The need is one hook or one agent: recommend that instead of a bundle.
