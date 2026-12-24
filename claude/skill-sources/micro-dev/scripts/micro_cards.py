"""Cards of past micro-dev plans: read from a `PLAN.md` or from a monthly digest. Used by micro.py."""
from __future__ import annotations

import dataclasses
import pathlib
import re
import sys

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

    def fields(self) -> list[tuple[str, str]]:
        """What to show: the four outcome fields, or `task` and the files found."""
        files = ", ".join(f"`{name}`" for name in self.files)
        if self.complete:
            return [("files", files), ("changed", self.changed), ("why", self.why), ("watch", self.watch)]
        return [("task", self.task)] + ([("files", files)] if files else [])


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


def listed_files(value: str) -> tuple[str, ...]:
    """Paths of a card's `files` value: separated by commas, with or without backticks.

    A part with backticked spans gives those spans only, so a note next to a path is left out.
    """
    names = (name for part in value.split(",") for name in BACKTICKED.findall(part) or [part.strip("` ")])
    return tuple(name for name in names if name)


def parse_plan(path: pathlib.Path) -> Card:
    """Read one `PLAN.md`; its folder name is the slug."""
    lines = read_lines(path)
    meta = frontmatter(lines)
    fields = outcome_fields(lines)
    files = listed_files(fields.get("files", ""))
    if not files:
        files, fields = touched_files(lines), {}
    fields.pop("files", None)
    return Card(path.parent.name, meta.pop("status", "unknown"), str(path), files=files, **meta, **fields)


def digest_card(slug: str, body: list[str], path: pathlib.Path) -> Card:
    """One `## <slug>` section of a digest: a full card, or `task` and `files`."""
    fields = {match[1]: match[2].strip() for line in body if (match := FIELD_LINE.match(line))}
    files = listed_files(fields.pop("files", ""))
    return Card(slug, "done", str(path), files=files, **fields)


def parse_digest(path: pathlib.Path) -> tuple[list[Card], list[str]]:
    """Read one monthly digest: its cards, then the lines of `## Fast path`."""
    lines = read_lines(path)
    slugs = [line[3:].strip() for line in lines if line.startswith("## ") and line.rstrip() != "## Fast path"]
    cards = [digest_card(slug, section(lines, f"## {slug}"), path) for slug in slugs]
    return cards, [line for line in section(lines, "## Fast path") if line.strip()]


def read_cards(path: pathlib.Path) -> list[Card]:
    """Cards of one plan or one digest. None, and one line on stderr, when it cannot be read."""
    try:
        return [parse_plan(path)] if path.name == "PLAN.md" else parse_digest(path)[0]
    except OSError as err:
        print(f"micro.py: skipped {path}: {err.strerror}", file=sys.stderr)
        return []


def load_cards(root: pathlib.Path) -> list[Card]:
    """Cards of the three stores. A slug is listed once; a folder wins over a digest."""
    cards: dict[str, Card] = {}
    for pattern in ("*/PLAN.md", "archive/*/*/PLAN.md", "archive/*.md"):
        for path in sorted(root.glob(pattern)):
            for card in read_cards(path):
                cards.setdefault(card.slug, card)
    return list(cards.values())
