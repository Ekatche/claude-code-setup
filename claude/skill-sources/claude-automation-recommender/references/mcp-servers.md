# MCP servers reference

Commands checked on 2026-12-22 against the official Claude Code MCP
documentation, each vendor's own page, or the `.mcp.json` shipped by the
matching plugin of the `claude-plugins-official` marketplace. A command is
only as good as its last check: give the source when you recommend one.

## Mechanics

```bash
# Remote server (recommended transport)
claude mcp add --transport http <name> <url> [--header "Authorization: Bearer ${TOKEN}"]
# Local process
claude mcp add --transport stdio <name> [--env KEY=value] -- <command> [args]
```

- `--scope local` (default, this project, stored in the user's `.claude.json`),
  `--scope project` (writes `.mcp.json`, shared through git), `--scope user`
  (all projects of this user).
- `sse` transport is deprecated. Use `http`.
- `.mcp.json`: `{"mcpServers":{"<name>":{"type":"http","url":"..."}}}`. Values
  support `${VAR}` and `${VAR:-default}`. Reference secrets that way; never
  write a token into a file that is committed.
- Check: `claude mcp list`, `claude mcp get <name>`, `/mcp` in a session.
  Debug: `claude --debug=mcp`.
- A bare `claude mcp add <name>` is not a valid command: it needs a transport
  and a URL or a command.

## Prefer the plugin when one exists

These servers ship as plugins of `claude-plugins-official`, which keeps the
configuration up to date: `context7`, `playwright`, `github`, `linear`,
`sentry`, `slack`, `notion`, `supabase`, `atlassian`.

```bash
claude plugin install <name>@claude-plugins-official
```

Recommend the plugin first and the raw command as the alternative, unless the
project needs the server in a committed `.mcp.json`.

## Signal → server

| Evidence in the project | Server | Command | Source |
|---|---|---|---|
| Fast-moving libraries in the manifest (React, Next.js, FastAPI, SDKs) | context7 | `claude mcp add --transport http context7 https://mcp.context7.com/mcp` | vendor, plugin |
| Playwright or other browser tests, UI work | playwright | `claude mcp add --transport stdio playwright -- npx -y @playwright/mcp@latest` | plugin |
| `supabase/` directory, `@supabase/*` dependency | supabase | `claude mcp add --scope project --transport http supabase "https://mcp.supabase.com/mcp"` (OAuth, then `/mcp`) | vendor |
| GitHub remote, Actions workflows, and no `gh` CLI habit | github | `claude mcp add --transport http github https://api.githubcopilot.com/mcp/ --header "Authorization: Bearer ${GITHUB_PERSONAL_ACCESS_TOKEN}"` | plugin |
| Linear issue keys in commits or docs | linear | `claude mcp add --transport http linear https://mcp.linear.app/mcp` | plugin |
| Jira or Confluence links | atlassian | install the `atlassian` plugin | plugin |
| `@sentry/*` or `sentry-sdk` dependency | sentry | `claude mcp add --transport http sentry https://mcp.sentry.dev/mcp` (OAuth) | vendor |
| `convex/` directory | convex | `claude mcp add --transport stdio convex -- npx -y convex@latest mcp start` | vendor |
| Cross-session notes wanted, no memory system in place | memory | `claude mcp add --transport stdio memory -- npx -y @modelcontextprotocol/server-memory` | reference server |
| Slack or Notion used for specs | slack, notion | install the plugin | plugin |

## Not verified — do not give a command from memory

- Databases: the PostgreSQL reference server is archived, and no official
  replacement was confirmed. For Postgres, Neon, Turso or MySQL, look up the
  vendor's current MCP page, and recommend read-only credentials on a
  development database.
- Puppeteer reference server: archived. Recommend Playwright.
- AWS, Cloudflare, Vercel, Docker, Kubernetes, Datadog, GitLab, Exa: the
  servers exist but their install commands were not checked. Look up the
  vendor documentation, or mark the recommendation `unverified`.

## When not to recommend a server

- The CLI already covers it and is installed (`gh` for GitHub).
- It needs an account or a secret the project shows no sign of.
- The same server is already present at any scope. A server declared both in
  `.mcp.json` and at user scope is a duplicate worth mentioning, not a reason
  to add a third.
