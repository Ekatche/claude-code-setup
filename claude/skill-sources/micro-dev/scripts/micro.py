#!/usr/bin/env python3
"""Find the past micro-dev plans that touched a file or mention a word.

    python3 micro.py recall TERM...

Read-only, stdlib only. Reads `docs/micro` under the current directory: active
plans, archived plan folders and monthly digests.

Exit 0 when the search ran (match or not), 2 when there is no `docs/micro`.
"""
from __future__ import annotations

import argparse
import dataclasses
import pathlib
import re
import sys

ROOT = pathlib.Path("docs/micro")
MAX_RESULTS = 3
MAX_VALUE = 200
OUTCOME_FIELDS = ("files", "changed", "why", "watch")
META_LINE = re.compile(r"^(task|status|description):\s*(.*)$")
FIELD_LINE = re.compile(r"^- (task|files|changed|why|watch): +(\S.*)$")
BACKTICKED = re.compile(r"`([^`]+)`")
EXTENSION = re.compile(r"\.[A-Za-z][A-Za-z0-9]{0,7}$")


@dataclasses.dataclass(frozen=True)
class Card:
    """What is known about one past plan."""
    slug: str
    status: str
    where: str
    task: str = ""
    description: str = ""
    files: tuple[str, ...] = ()
    changed: str = ""
    why: str = ""
    watch: str = ""

    @property
    def complete(self) -> bool:
        """True when the four outcome fields are filled."""
        return all((self.files, self.changed, self.why, self.watch))


def read_lines(path: pathlib.Path) -> list[str]:
    return path.read_text(encoding="utf-8", errors="replace").splitlines()


def section(lines: list[str], heading: str) -> list[str]:
    """Lines under `heading`, up to the next `## ` heading."""
    body: list[str] = []
    inside = False
    for line in lines:
        if line.startswith("## "):
            inside = line.rstrip() == heading
        elif inside:
            body.append(line)
    return body


def frontmatter(lines: list[str]) -> dict[str, str]:
    """`task`, `status` and `description` of the leading `---` block."""
    meta: dict[str, str] = {}
    if not lines or lines[0].rstrip() != "---":
        return meta
    for line in lines[1:]:
        if line.rstrip() == "---":
            break
        if found := META_LINE.match(line):
            meta[found[1]] = found[2].strip().strip("\"'")
    return meta


def outcome_fields(lines: list[str]) -> dict[str, str]:
    """The four fields of `## Outcome`, or nothing when it is not exactly a card."""
    found = [FIELD_LINE.match(line) for line in section(lines, "## Outcome") if line.strip()]
    if not all(found) or tuple(match[1] for match in found if match) != OUTCOME_FIELDS:
        return {}
    return {match[1]: match[2].strip() for match in found if match}


def touched_files(lines: list[str]) -> tuple[str, ...]:
    """Backticked paths of the `Files touched` block, for a plan with no card."""
    paths: dict[str, None] = {}
    inside = False
    for line in lines:
        if "**Files touched**" in line:
            inside = True
        elif inside and ("**Files NOT touched**" in line or line.startswith("## ")):
            break
        if not inside:
            continue
        for span in BACKTICKED.findall(line):
            if not any(map(str.isspace, span)) and ("/" in span or EXTENSION.search(span)):
                paths[span] = None
    return tuple(paths)


def parse_plan(path: pathlib.Path) -> Card:
    """Read one `PLAN.md`; its folder name is the slug."""
    lines = read_lines(path)
    meta = frontmatter(lines)
    fields = outcome_fields(lines)
    files = tuple(BACKTICKED.findall(fields.get("files", "")))
    if not files:  # no card, or a card without a real path: both mean "no card"
        files, fields = touched_files(lines), {}
    fields.pop("files", None)
    return Card(path.parent.name, meta.pop("status", "unknown"), str(path), files=files, **meta, **fields)


def digest_card(slug: str, body: list[str], path: pathlib.Path) -> Card:
    """One `## <slug>` section of a digest: a full card, or `task` and `files`."""
    fields = {match[1]: match[2].strip() for line in body if (match := FIELD_LINE.match(line))}
    files = tuple(BACKTICKED.findall(fields.pop("files", "")))
    return Card(slug, "done", str(path), files=files, **fields)


def parse_digest(path: pathlib.Path) -> tuple[list[Card], list[str]]:
    """Read one monthly digest: its cards, then the lines of `## Fast path`."""
    lines = read_lines(path)
    slugs = [line[3:].strip() for line in lines if line.startswith("## ") and line.rstrip() != "## Fast path"]
    cards = [digest_card(slug, section(lines, f"## {slug}"), path) for slug in slugs]
    return cards, [line for line in section(lines, "## Fast path") if line.strip()]


def load_cards(root: pathlib.Path) -> list[Card]:
    """Cards of the three stores. A slug is listed once; a folder wins over a digest."""
    cards: dict[str, Card] = {}
    for pattern in ("*/PLAN.md", "archive/*/*/PLAN.md"):
        for path in sorted(root.glob(pattern)):
            cards.setdefault(path.parent.name, parse_plan(path))
    for path in sorted(root.glob("archive/*.md")):
        for card in parse_digest(path)[0]:
            cards.setdefault(card.slug, card)
    return list(cards.values())


def file_rank(term: str, files: tuple[str, ...]) -> int:
    """2 when `term` is one of `files`, 1 for another file hit, 0 for none."""
    wanted = pathlib.PurePosixPath(term).parts  # drops a leading `./` and a trailing `/`
    if not wanted:
        return 0
    rank = 0
    for entry in files:
        parts = pathlib.PurePosixPath(entry).parts
        if parts == wanted:
            return 2
        folder = entry.endswith("/")
        holds_entry = parts[: len(wanted)] == wanted
        bare_name = not folder and len(wanted) == 1 and parts[-1:] == wanted
        inside_entry = folder and wanted[: len(parts)] == parts
        if holds_entry or bare_name or inside_entry:
            rank = 1
    return rank


def recall(cards: list[Card], terms: list[str]) -> list[Card]:
    """Every card a term hits, best first: file rank, words matched, newest slug."""
    ranked: list[tuple[int, int, str, Card]] = []
    for card in cards:
        fields = (card.slug, card.task, card.description, card.changed, card.why, card.watch)
        text = "\n".join(fields).lower()
        rank = max((file_rank(term, card.files) for term in terms), default=0)
        words = sum(term.lower() in text for term in terms)
        if rank or words:
            ranked.append((rank, words, card.slug, card))
    ranked.sort(key=lambda row: row[:3], reverse=True)
    return [row[3] for row in ranked]


def render(card: Card) -> str:
    files = ", ".join(f"`{name}`" for name in card.files)
    if card.complete:
        values = [("files", files), ("changed", card.changed), ("why", card.why), ("watch", card.watch)]
    else:
        values = [("task", card.task)] + ([("files", files)] if files else [])
    head = f"{card.slug} [{card.status}] {card.where}"
    return "\n".join([head] + [f"  {name}: {value[:MAX_VALUE]}" for name, value in values])


def print_recall(terms: list[str]) -> None:
    matches = recall(load_cards(ROOT), terms)
    for card in matches[:MAX_RESULTS]:
        print(render(card))
    if len(matches) > MAX_RESULTS:
        print(f"{len(matches) - MAX_RESULTS} more match: narrow the terms")
    if not matches:
        print("no past plan matches")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Past micro-dev plans under docs/micro.")
    commands = parser.add_subparsers(dest="command", required=True)
    search = commands.add_parser("recall", help="plans that touched a file or mention a word")
    search.add_argument("terms", nargs="+", metavar="term")
    args = parser.parse_args(argv)
    if not ROOT.is_dir():
        print(f"micro.py: no {ROOT} folder under the current directory", file=sys.stderr)
        return 2
    print_recall(args.terms)
    return 0


if __name__ == "__main__":
    sys.exit(main())
