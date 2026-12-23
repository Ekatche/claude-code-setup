#!/usr/bin/env python3
"""List what the Claude Code sessions really used: skills, agents, slash commands, shell tools.

    python3 usage.py [--project DIR] [--days N] [--with-subagents]

Read-only, stdlib only. Reads the session transcripts of the user config dir
(`$CLAUDE_CONFIG_DIR`, else `~/.claude`): `projects/<project>/<session>.jsonl`.
Prints names and counts, never content: a transcript holds prompts, file
contents and command lines, so it can hold secrets. A shell command is reduced
to its executable, plus one subcommand word for a known set of tools.

--project keeps the entries whose working directory is DIR or below it.
--days sets the window (default 30). --with-subagents also counts what
subagents did (left out by default: eval runs would inflate the counts).

Limits: the window cannot exceed transcript retention; zero calls does not
prove a skill useless, a rare one can be critical; the transcript format is
not a documented contract, so a line that cannot be read is counted under
Problems rather than skipped in silence.

Exit 0 when the report is written, 2 when there is no transcripts folder.
"""
from __future__ import annotations

import argparse
import collections
import dataclasses
import datetime
import functools
import itertools
import json
import os
import pathlib
import re
import shlex
import sys

COMMAND = re.compile(r"<command-name>\s*(/?[A-Za-z0-9_:.-]{1,80})\s*</command-name>")
NAME = re.compile(r"^[A-Za-z0-9_:.@-]{1,80}$")
EXECUTABLE = re.compile(r"^[A-Za-z0-9._+-]{1,30}$")
SUBCOMMAND = re.compile(r"^[a-z][a-z-]{1,15}$")
ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
# Tools whose first argument is a subcommand worth telling apart (`git status` vs `git push`).
SUBCOMMAND_TOOLS = frozenset({
    "git", "gh", "npm", "pnpm", "yarn", "bun", "npx", "uv", "pip", "poetry",
    "cargo", "go", "make", "docker", "kubectl", "terraform", "rtk",
})
AGENT_TOOLS = frozenset({"Agent", "Task"})
INVALID = "(invalid name)"
MAX_SHELL_ROWS = 15
SECTIONS = (
    ("skill", "Skills (name | calls | sessions | last used)"),
    ("agent", "Agents (subagent_type | calls | sessions | last used)"),
    ("command", "Slash commands (name | calls | sessions | last used)"),
    ("shell", "Shell tools (head | calls | sessions | last used)"),
)


@dataclasses.dataclass(frozen=True)
class Scope:
    project: str | None  # resolved path, or None for every project
    since: datetime.date
    with_subagents: bool


@dataclasses.dataclass(frozen=True)
class Use:
    kind: str
    name: str
    session: str
    day: datetime.date


def config_dir() -> pathlib.Path:
    return pathlib.Path(os.environ.get("CLAUDE_CONFIG_DIR") or pathlib.Path.home() / ".claude")


def safe_name(value: object) -> str:
    """A name as printed: itself when it looks like a name, a fixed label otherwise."""
    return value if isinstance(value, str) and NAME.match(value) else INVALID


def bash_head(command: object) -> str | None:
    """Executable of the first command, plus its subcommand for a known set of tools; never an argument."""
    if not isinstance(command, str):
        return None
    try:
        words = shlex.split(command)
    except ValueError:  # unbalanced quote: fall back to whitespace-separated words
        words = command.split()
    words = list(itertools.dropwhile(ASSIGNMENT.match, words))
    while words[:1] == ["cd"] and "&&" in words:  # `cd <dir> && <command>` counts as <command>
        words = list(itertools.dropwhile(ASSIGNMENT.match, words[words.index("&&") + 1:]))
    if not words:
        return None
    tool = pathlib.PurePosixPath(words[0]).name
    if not EXECUTABLE.match(tool):
        return "(other)"
    if tool in SUBCOMMAND_TOOLS and len(words) > 1 and SUBCOMMAND.match(words[1]):
        return f"{tool} {words[1]}"
    return tool


def text_of(content: object) -> str:
    """Plain text of a user message, stored either as a string or as text blocks."""
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    texts = (block.get("text") for block in content if isinstance(block, dict) and block.get("type") == "text")
    return "\n".join(text for text in texts if isinstance(text, str))


def block_use(block: object) -> tuple[str, str] | None:
    """(kind, name) for one tool_use block that counts, else None."""
    if not isinstance(block, dict) or block.get("type") != "tool_use":
        return None
    payload = block.get("input") if isinstance(block.get("input"), dict) else {}
    tool = block.get("name")
    if tool == "Skill":
        return "skill", safe_name(payload.get("skill"))
    if tool in AGENT_TOOLS:
        return "agent", safe_name(payload.get("subagent_type", "general-purpose"))
    if tool == "Bash":
        head = bash_head(payload.get("command"))
        return ("shell", head) if head else None
    return None


def entry_uses(entry: dict) -> list[tuple[str, str]]:
    """Every (kind, name) one transcript entry carries."""
    message = entry.get("message") if isinstance(entry.get("message"), dict) else {}
    content = message.get("content")
    if entry.get("type") == "user":
        return [("command", name) for name in COMMAND.findall(text_of(content))]
    blocks = content if isinstance(content, list) else []
    return [use for use in map(block_use, blocks) if use]


def entry_day(entry: dict, fallback: datetime.date) -> datetime.date:
    stamp = entry.get("timestamp")
    if not isinstance(stamp, str):
        return fallback
    try:
        return datetime.datetime.fromisoformat(stamp.replace("Z", "+00:00")).date()
    except ValueError:
        return fallback


@functools.lru_cache(maxsize=4096)
def resolved(path: str) -> str:
    return os.path.realpath(path)


def in_scope(entry: dict, day: datetime.date, scope: Scope) -> bool:
    if day < scope.since:
        return False
    if entry.get("isSidechain") and not scope.with_subagents:
        return False
    if scope.project is None:
        return True
    cwd = entry.get("cwd")
    if not isinstance(cwd, str):
        return False
    return resolved(cwd) == scope.project or resolved(cwd).startswith(scope.project + os.sep)


def parse_line(line: str) -> dict | None:
    try:
        entry = json.loads(line)
    except ValueError:
        return None
    return entry if isinstance(entry, dict) else None


def read_transcript(path: pathlib.Path, scope: Scope) -> tuple[list[Use], int]:
    """Uses found in one transcript, and the number of lines that could not be parsed."""
    fallback = datetime.date.fromtimestamp(path.stat().st_mtime)
    uses: list[Use] = []
    broken = 0
    with path.open(encoding="utf-8", errors="replace") as handle:
        for line in filter(str.strip, handle):
            entry = parse_line(line)
            if entry is None:
                broken += 1
                continue
            day = entry_day(entry, fallback)
            if in_scope(entry, day, scope):
                session = str(entry.get("sessionId") or path.stem)
                uses += [Use(kind, name, session, day) for kind, name in entry_uses(entry)]
    return uses, broken


def transcripts(root: pathlib.Path, with_subagents: bool) -> list[pathlib.Path]:
    files = sorted(root.glob("*/*.jsonl"))
    if with_subagents:
        files += sorted(root.glob("*/*/subagents/*.jsonl"))
    return files


def tally(uses: list[Use], kind: str) -> list[str]:
    """Rows `name | calls | sessions | last used` for one kind, most used first."""
    groups: dict[str, list[Use]] = collections.defaultdict(list)
    for use in uses:
        if use.kind == kind:
            groups[use.name].append(use)
    ordered = sorted(groups.items(), key=lambda item: (-len(item[1]), item[0]))
    return [
        f"{name} | {len(group)} | {len({use.session for use in group})} | {max(use.day for use in group).isoformat()}"
        for name, group in ordered
    ]


def installed(cfg: pathlib.Path, project: str | None) -> list[tuple[str, str]]:
    """(kind, name) of the skills and agents of the config dir, and of the project when one is given."""
    bases = [cfg] + ([pathlib.Path(project, ".claude")] if project else [])
    found: list[tuple[str, str]] = []
    for base in bases:
        found += [("skill", path.parent.name) for path in sorted(base.glob("skills/*/SKILL.md"))]
        found += [("agent", path.stem) for path in sorted(base.glob("agents/*.md"))]
    return found


def never_used(candidates: list[tuple[str, str]], uses: list[Use]) -> list[str]:
    """Installed skills and agents with no call in scope. A slash command counts as a use of the skill it names."""
    used: dict[str, set[str]] = {"skill": set(), "agent": set()}
    for use in uses:
        short = use.name.rsplit(":", 1)[-1].lstrip("/")
        if use.kind in ("skill", "command"):
            used["skill"].add(short)
        elif use.kind == "agent":
            used["agent"].add(short)
    return [f"{kind} | {name}" for kind, name in candidates if name not in used[kind]]


def section(title: str, rows: list[str]) -> None:
    print(f"\n## {title}")
    print("\n".join(rows) if rows else "(none)")


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="List what the Claude Code sessions really used.")
    parser.add_argument("--project", help="keep the entries whose working directory is this folder or below it")
    parser.add_argument("--days", type=int, default=30, help="window in days (default 30)")
    parser.add_argument("--with-subagents", action="store_true", help="also count what subagents did")
    return parser.parse_args(argv)


def main() -> int:
    args = parse_args(sys.argv[1:])
    cfg = config_dir()
    root = cfg / "projects"
    if not root.is_dir():
        print(f"no transcripts folder: {root}", file=sys.stderr)
        return 2
    project = os.path.realpath(args.project) if args.project else None
    scope = Scope(project, datetime.date.today() - datetime.timedelta(days=args.days), args.with_subagents)
    files = transcripts(root, args.with_subagents)
    uses: list[Use] = []
    broken = damaged = 0
    for path in files:
        found, bad = read_transcript(path, scope)
        uses += found
        broken += bad
        damaged += bool(bad)
    subagents = "included" if args.with_subagents else "excluded"
    print("# Claude Code usage")
    print(f"window: last {args.days} days | scope: {project or 'all projects'} | subagents: {subagents}")
    print(f"transcripts read: {len(files)}")
    for kind, title in SECTIONS:
        rows = tally(uses, kind)
        section(title, rows[:MAX_SHELL_ROWS] if kind == "shell" else rows)
    section("Never used (kind | name)", never_used(installed(cfg, project), uses))
    section("Problems", [f"{broken} line(s) could not be parsed in {damaged} file(s)"] if broken else [])
    return 0


if __name__ == "__main__":
    sys.exit(main())
