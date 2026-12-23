#!/usr/bin/env python3
"""List the Claude Code automations already installed, for one project.

    python3 inventory.py [project_dir]

Read-only, stdlib only. Covers both scopes: the project (`.claude/`,
`.mcp.json`) and the user config dir (`$CLAUDE_CONFIG_DIR`, else `~/.claude`).
Prints names, never values: an MCP entry can carry a token in its env or
headers, so only its key is shown. A hook handler is shown with its values
masked for the same reason: what it runs stays readable, what it carries
(assignments, header and credential arguments, URL path and query,
directories) does not. A short secret passed as a bare word is not detected.

A file that exists but cannot be parsed is reported as `UNREADABLE` rather
than skipped: a silent gap would look like "nothing installed" and produce
duplicate recommendations.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import shlex
import sys
import urllib.parse

MAX_DESC = 110
MASK = "…"
ASSIGNMENT = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=.+", re.DOTALL)
# A flag whose value is a credential, or a request part that can carry one.
VALUE_FLAG = re.compile(
    r"^(-H|-u|-d|--?[\w-]*(header|user|data|token|secret|passw|key|auth|credential|cookie)[\w-]*)$",
    re.IGNORECASE,
)
SECRET_LIKE = re.compile(r"^(?=.*[0-9])(?=.*[A-Za-z])[A-Za-z0-9_.+=-]{20,}$")


def config_dir() -> pathlib.Path:
    return pathlib.Path(os.environ.get("CLAUDE_CONFIG_DIR") or pathlib.Path.home() / ".claude")


def user_state_file(cfg: pathlib.Path) -> pathlib.Path:
    """User-scope and local-scope MCP servers live in .claude.json."""
    inside = cfg / ".claude.json"
    if inside.exists() or os.environ.get("CLAUDE_CONFIG_DIR"):
        return inside
    return pathlib.Path.home() / ".claude.json"


def load_json(path: pathlib.Path, problems: list[str]) -> dict:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        problems.append(f"UNREADABLE {path}: {exc}")
        return {}
    return data if isinstance(data, dict) else {}


def frontmatter(path: pathlib.Path) -> dict[str, str]:
    try:
        text = path.read_text()
    except OSError:
        return {}
    if not text.startswith("---\n"):
        return {}
    end = text.find("\n---", 4)
    out: dict[str, str] = {}
    for line in text[4:end if end != -1 else 4].splitlines():
        if ":" in line and not line.startswith((" ", "#")):
            key, value = line.split(":", 1)
            out[key.strip()] = value.strip().strip("\"'")
    return out


def describe(path: pathlib.Path, fallback: str) -> str:
    meta = frontmatter(path)
    desc = meta.get("description", "")
    if len(desc) > MAX_DESC:
        desc = desc[: MAX_DESC - 1] + "…"
    return f"{meta.get('name') or fallback} — {desc}" if desc else (meta.get("name") or fallback)


def redact_url(url: str) -> str:
    """Keep the scheme and host of a URL; drop credentials, path and query."""
    try:
        parts = urllib.parse.urlsplit(url)
        port = f":{parts.port}" if parts.port else ""
    except ValueError:
        return MASK
    if not parts.hostname:
        return MASK
    rest = f"/{MASK}" if parts.path.strip("/") or parts.query or parts.fragment else ""
    return f"{parts.scheme}://{parts.hostname}{port}{rest}"


def redact_token(token: str) -> str:
    """Mask the value one shell word carries; keep what tells the tool apart."""
    if token.startswith("-") and "=" in token:
        flag, _, value = token.partition("=")
        return f"{flag}={MASK if VALUE_FLAG.match(flag) else redact_token(value)}"
    assignment = ASSIGNMENT.match(token)
    if assignment:
        return f"{assignment.group(1)}={MASK}"
    if "://" in token:
        return redact_url(token)
    if "/" in token:
        return pathlib.PurePosixPath(token).name or MASK
    return MASK if SECRET_LIKE.match(token) else token


def redact_command(command: str, depth: int = 0) -> str:
    """Return a hook command with its values masked: what it runs, never what it carries."""
    try:
        words = shlex.split(command)
    except ValueError:  # unbalanced quote: fall back to whitespace-separated words
        words = command.split()
    out, mask_next = [], False
    for word in words:
        if mask_next:
            out.append(MASK)
            mask_next = False
        elif any(char.isspace() for char in word):  # a quoted inner command, or a quoted sentence
            out.append(redact_command(word, depth + 1) if depth == 0 else MASK)
        else:
            out.append(redact_token(word))
            mask_next = bool(VALUE_FLAG.match(word))
    return " ".join(out)


def handler_label(handler: dict) -> str:
    """What one hook handler runs, with its values masked."""
    command, url = handler.get("command"), handler.get("url")
    if isinstance(command, str) and command:
        return redact_command(command)
    if isinstance(url, str) and url:
        return redact_url(url)
    return str(handler.get("type", "?"))


def hook_rows(scope: str, settings: dict) -> list[str]:
    rows = []
    for event, groups in (settings.get("hooks") or {}).items():
        for group in groups or []:
            matcher = group.get("matcher") or "*"
            for handler in group.get("hooks") or []:
                rows.append(f"{scope} | {event} | {matcher} | {handler_label(handler)[:MAX_DESC]}")
    return rows


def agent_rows(scope: str, directory: pathlib.Path) -> list[str]:
    return [f"{scope} | {describe(f, f.stem)}" for f in sorted(directory.glob("*.md"))]


def skill_rows(scope: str, directory: pathlib.Path) -> list[str]:
    return [f"{scope} | {describe(f, f.parent.name)}" for f in sorted(directory.glob("*/SKILL.md"))]


def enabled_plugins(settings: dict) -> list[str]:
    return sorted(k for k, v in (settings.get("enabledPlugins") or {}).items() if v)


def plugin_contents(cfg: pathlib.Path, plugin: str, problems: list[str]) -> str:
    """What an enabled plugin ships, so its skills and agents count as installed."""
    name, _, marketplace = plugin.partition("@")
    versions = sorted((cfg / "plugins" / "cache" / marketplace / name).glob("*/"))
    if not versions:
        return "contents not found in the plugin cache"
    root = versions[-1]
    parts = []
    for label, pattern in (("skills", "skills/*/SKILL.md"), ("agents", "agents/*.md"), ("commands", "commands/*.md")):
        names = sorted(p.parent.name if p.name == "SKILL.md" else p.stem for p in root.glob(pattern))
        if names:
            parts.append(f"{label}: {', '.join(names)}")
    servers = sorted((load_json(root / ".mcp.json", problems).get("mcpServers") or {}).keys())
    if servers:
        parts.append(f"mcp: {', '.join(servers)}")
    if (root / "hooks" / "hooks.json").is_file():
        parts.append("hooks: yes")
    return "; ".join(parts) or "no skills, agents, commands or MCP servers found"


def mcp_rows(project: pathlib.Path, cfg: pathlib.Path, problems: list[str]) -> list[str]:
    rows = [f"project | {n}" for n in sorted((load_json(project / ".mcp.json", problems).get("mcpServers") or {}))]
    state = load_json(user_state_file(cfg), problems)
    rows += [f"user | {n}" for n in sorted(state.get("mcpServers") or {})]
    local = ((state.get("projects") or {}).get(str(project)) or {}).get("mcpServers") or {}
    rows += [f"local | {n}" for n in sorted(local)]
    return rows


def section(title: str, rows: list[str]) -> None:
    print(f"\n## {title}")
    print("\n".join(rows) if rows else "(none)")


def main() -> int:
    project = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
    cfg = config_dir()
    problems: list[str] = []
    settings = {
        "project": load_json(project / ".claude" / "settings.json", problems),
        "project-local": load_json(project / ".claude" / "settings.local.json", problems),
        "user": load_json(cfg / "settings.json", problems),
    }
    print(f"# Claude Code inventory\nproject: {project}\nuser config: {cfg}")
    section("Hooks (scope | event | matcher | handler)", [r for s, d in settings.items() for r in hook_rows(s, d)])
    section(
        "Subagents (scope | name — description)",
        agent_rows("project", project / ".claude" / "agents") + agent_rows("user", cfg / "agents"),
    )
    section(
        "Skills (scope | name — description)",
        skill_rows("project", project / ".claude" / "skills") + skill_rows("user", cfg / "skills"),
    )
    plugins = [(s, p) for s, d in settings.items() for p in enabled_plugins(d)]
    section(
        "Plugins enabled (scope | name@marketplace | ships)",
        [f"{s} | {p} | {plugin_contents(cfg, p, problems)}" for s, p in plugins],
    )
    section("MCP servers (scope | name)", mcp_rows(project, cfg, problems))
    print("note: claude.ai connectors are not stored in these files; `claude mcp list` shows them.")
    section(
        "Instruction files",
        [str(p.relative_to(project)) for p in (project / "CLAUDE.md", project / "AGENTS.md", project / ".claude" / "CLAUDE.md") if p.is_file()],
    )
    section("Problems", problems)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
