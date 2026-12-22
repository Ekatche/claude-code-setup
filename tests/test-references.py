#!/usr/bin/env python3
"""Internal references of skills and agents: what they cite must exist.

A skill or an agent goes stale silently when something it names is renamed or
removed: a bundled file, a tool, an MCP server, a plugin, a routing entry.
This test catches the cases a machine can prove, on every commit.

Stdlib only, like the other tests: CI must not depend on a YAML library.
"""
import argparse
import datetime
import json
import pathlib
import re
import sys

# Frontmatter keys of the Claude Code skills documentation (checked on
# 2026-12-22, see claude-automation-recommender/references/skills.md) plus the
# three keys of the Agent Skills specification. `tools` is absent on purpose:
# it is a subagent key and is ignored in a skill.
SKILL_KEYS = {
    "name", "description", "allowed-tools", "disallowed-tools",
    "disable-model-invocation", "user-invocable", "argument-hint", "context",
    "agent", "when_to_use", "model", "effort", "paths", "hooks", "shell",
    "license", "metadata", "compatibility",
}
BUILTIN_TOOLS = {
    "Read", "Write", "Edit", "Bash", "Glob", "Grep", "WebFetch", "WebSearch",
    "NotebookEdit", "Agent", "Skill", "TodoWrite", "AskUserQuestion",
}
# MCP servers the agents of this repo are allowed to name. Adding a server is
# a deliberate edit here; whether it is installed is a machine check, which
# belongs to drift-check.sh.
MCP_SERVERS = {"token-savior", "code-review-graph", "context7"}
# A pinned model ID goes stale with every release; an alias does not.
MODEL_ALIASES = {"sonnet", "opus", "haiku", "inherit"}
# Backticked `x:y` tokens that are not `plugin:skill` references.
NOT_SKILL_REFS = {"path:line", "fichier:ligne", "wss:run"}

FILE_REF = re.compile(r"(?<![\w-])((?:references|scripts|assets)/[\w./-]+\.\w+)")
SIBLING_PREFIX = re.compile(r"\.\./([a-z0-9-]+)/$")
SKILL_REF = re.compile(r"`([a-z0-9-]+):([a-z0-9-]+)`")
MCP_TOOL = re.compile(r"^mcp__(.+?)__.+$")


def parse_frontmatter(text):
    """Flat `key: value` frontmatter, or None when absent or not closed."""
    if not text.startswith("---\n"):
        return None
    end = text.find("\n---", 4)
    if end == -1:
        return None
    out = {}
    for line in text[4:end].splitlines():
        if not line.strip() or line.startswith(("#", " ")) or ":" not in line:
            continue
        key, value = line.split(":", 1)
        out[key.strip()] = value.strip()
    return out


def skill_files(root):
    found = sorted((root / "claude" / "skill-sources").glob("*/SKILL.md"))
    return found + sorted((root / "gemini" / "config" / "skills").glob("*/SKILL.md"))


def check_skill_keys(root):
    errors = []
    for path in sorted((root / "claude" / "skill-sources").glob("*/SKILL.md")):
        frontmatter = parse_frontmatter(path.read_text())
        if frontmatter is None:
            errors.append(f"{path.parent.name}: frontmatter missing or not closed")
            continue
        for key in sorted(set(frontmatter) - SKILL_KEYS):
            errors.append(f"{path.parent.name}: frontmatter key {key!r} is not a skill key")
    return errors


def resolve_file_ref(skill_dir, ref, text_before):
    """Where a cited bundled file may live: the skill itself, the sibling the
    path names explicitly (`../other/references/x.md`), or any sibling skill
    (a deliberate cross-skill reference)."""
    sibling = SIBLING_PREFIX.search(text_before)
    if sibling:
        return (skill_dir.parent / sibling.group(1) / ref).is_file()
    if (skill_dir / ref).is_file():
        return True
    return any((other / ref).is_file() for other in skill_dir.parent.iterdir())


def check_skill_file_refs(root):
    errors = []
    for path in skill_files(root):
        text = path.read_text()
        missing = {
            match.group(1)
            for match in FILE_REF.finditer(text)
            if not resolve_file_ref(path.parent, match.group(1), text[: match.start()])
        }
        for ref in sorted(missing):
            errors.append(f"{path.parent.name}: cites {ref}, which does not exist")
    return errors


def check_agent(path, frontmatter, context_text):
    errors = []
    name = path.stem
    for tool in filter(None, (t.strip() for t in frontmatter.get("tools", "").split(","))):
        server = MCP_TOOL.match(tool)
        if server and server.group(1) not in MCP_SERVERS:
            errors.append(f"{name}: tool {tool} names an unknown MCP server")
        if not server and tool not in BUILTIN_TOOLS:
            errors.append(f"{name}: tool {tool} is not a known tool")
    if "tools" in frontmatter and not frontmatter["tools"]:
        errors.append(f"{name}: write tools as a comma-separated list on one line")
    if frontmatter.get("model") not in MODEL_ALIASES:
        errors.append(
            f"{name}: model {frontmatter.get('model')!r} is not an alias "
            f"({', '.join(sorted(MODEL_ALIASES))})"
        )
    if f"`{name}`" not in context_text:
        errors.append(f"{name}: not routed in claude/CONTEXT.md")
    return errors


def check_agents(root):
    context_text = (root / "claude" / "CONTEXT.md").read_text()
    errors = []
    for path in sorted((root / "claude" / "agents").glob("*.md")):
        frontmatter = parse_frontmatter(path.read_text())
        if frontmatter is None:
            errors.append(f"{path.stem}: frontmatter missing or not closed")
            continue
        errors.extend(check_agent(path, frontmatter, context_text))
    return errors


def check_skill_refs(root):
    """A backticked `plugin:skill` must name a plugin of manifest.json."""
    manifest = json.loads((root / "manifest.json").read_text())
    plugins = {entry.split("@", 1)[0] for entry in manifest["plugins"]}
    # gemini/AGENTS.md is the instruction file both harnesses load.
    sources = [root / "claude" / "CONTEXT.md", root / "gemini" / "AGENTS.md"]
    errors = []
    for path in sources + skill_files(root):
        for plugin, skill in sorted(set(SKILL_REF.findall(path.read_text()))):
            ref = f"{plugin}:{skill}"
            if ref in NOT_SKILL_REFS or plugin in plugins:
                continue
            errors.append(
                f"{path.relative_to(root)}: {ref} names a plugin absent from manifest.json"
            )
    return errors


def check_freshness_entry(root, entry, today):
    path = entry.get("path")
    if not isinstance(path, str) or not (root / path).is_file():
        return [f"freshness: path {path!r} does not exist"]
    errors = []
    verified = entry.get("last_verified")
    if verified is not None:
        try:
            if datetime.date.fromisoformat(verified) > today:
                errors.append(f"freshness: {path} last_verified is in the future")
        except (TypeError, ValueError):
            errors.append(f"freshness: {path} last_verified {verified!r} is not an ISO date")
    text = (root / path).read_text()
    for source in entry.get("sources", []):
        if source not in text:
            errors.append(f"freshness: {path} source {source} is not cited in the file")
    return errors


def check_freshness(root, today):
    register = root / "claude" / "freshness.json"
    if not register.is_file():
        return ["freshness: claude/freshness.json is missing"]
    try:
        data = json.loads(register.read_text())
    except json.JSONDecodeError as error:
        return [f"freshness: claude/freshness.json is not valid JSON ({error})"]
    errors = []
    if not isinstance(data.get("max_age_days"), int) or data["max_age_days"] <= 0:
        errors.append("freshness: max_age_days must be a positive integer")
    entries = data.get("entries", [])
    for entry in entries:
        errors.extend(check_freshness_entry(root, entry, today))
    paths = [entry.get("path") for entry in entries]
    for path in sorted({p for p in paths if paths.count(p) > 1}):
        errors.append(f"freshness: {path} is listed more than once")
    for agent in sorted((root / "claude" / "agents").glob("*-specialist.md")):
        if str(agent.relative_to(root)) not in paths:
            errors.append(f"freshness: {agent.relative_to(root)} has no entry")
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--root",
        type=pathlib.Path,
        default=pathlib.Path(__file__).resolve().parent.parent,
        help="repository to check (default: this one)",
    )
    root = parser.parse_args().root.resolve()
    errors = (
        check_skill_keys(root)
        + check_skill_file_refs(root)
        + check_agents(root)
        + check_skill_refs(root)
        + check_freshness(root, datetime.date.today())
    )
    for error in errors:
        print("FAIL:", error)
    if errors:
        return 1
    print(f"PASS: test-references ({len(skill_files(root))} skills, "
          f"{len(list((root / 'claude' / 'agents').glob('*.md')))} agents)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
