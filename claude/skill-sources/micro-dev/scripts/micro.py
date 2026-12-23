#!/usr/bin/env python3
"""Recall past micro-dev plans, and compact past months into one digest each.

    python3 micro.py recall TERM...       plans that touched a file or mention a word
    python3 micro.py compact [--apply]    list what can be compacted, or do it

Stdlib and git only. Works on `docs/micro` under the current directory. Only
`compact --apply` writes: it deletes a plan only when the default branch holds
it, and never stages or commits.

Exit 0 when the command ran, 2 without a `docs/micro` or, for `compact`, a git repository.
"""
from __future__ import annotations

import argparse
import dataclasses
import datetime
import os
import pathlib
import re
import shlex
import shutil
import subprocess
import sys

ROOT = pathlib.Path("docs/micro")
MAX_RESULTS = 3
MAX_VALUE = 200
OUTCOME_FIELDS = ("files", "changed", "why", "watch")
META_LINE = re.compile(r"^(task|status|description):\s*(.*)$")
FIELD_LINE = re.compile(r"^- (task|files|changed|why|watch): +(\S.*)$")
BACKTICKED = re.compile(r"`([^`]+)`")
EXTENSION = re.compile(r"\.[A-Za-z][A-Za-z0-9]{0,7}$")
MONTH = re.compile(r"[0-9]{4}-(0[1-9]|1[0-2])")
DAILY_LOG = re.compile(r"DAILY_LOG-([0-9]{4}-[0-9]{2}-[0-9]{2})\.md")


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
        spans = BACKTICKED.findall(line) if inside else []
        paths.update(dict.fromkeys(
            span for span in spans if not re.search(r"\s", span) and ("/" in span or EXTENSION.search(span))))
    return tuple(paths)


def listed_files(value: str) -> tuple[str, ...]:
    """Paths of a card's `files` value: backticked, or separated by commas."""
    return tuple(BACKTICKED.findall(value) or filter(None, map(str.strip, value.split(","))))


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
        text = "\n".join((card.slug, card.task, card.description, card.changed, card.why, card.watch)).lower()
        rank = max((file_rank(term, card.files) for term in terms), default=0)
        words = sum(term.lower() in text for term in terms)
        if rank or words:
            ranked.append((rank, words, card.slug, card))
    return [row[3] for row in sorted(ranked, key=lambda row: row[:3], reverse=True)]


def print_recall(terms: list[str]) -> None:
    matches = recall(load_cards(ROOT), terms)
    for card in matches[:MAX_RESULTS]:
        print(f"{card.slug} [{card.status}] {card.where}")
        for name, value in card.fields():
            print(f"  {name}: {value[:MAX_VALUE]}")
    if len(matches) > MAX_RESULTS:
        print(f"{len(matches) - MAX_RESULTS} more match: narrow the terms")
    if not matches:
        print("no past plan matches")


def is_old(month: str, today: datetime.date) -> bool:
    """True for a valid `YYYY-MM` older than the calendar month before `today`."""
    previous = today.replace(day=1) - datetime.timedelta(days=1)
    return bool(MONTH.fullmatch(month)) and month < f"{previous:%Y-%m}"


def git(*args: str, stdin: str = "") -> str | None:
    """Output of one git command, None when it fails."""
    done = subprocess.run(["git", *args], input=stdin, capture_output=True, check=False,
                          encoding="utf-8", errors="surrogateescape")
    return done.stdout if done.returncode == 0 else None


def default_branch() -> str | None:
    """Full name of the remote head when it is known, else of a local `main` or `master`.

    A full name, because git reads a short one as a tag before it reads it as a branch.
    """
    if remote := git("symbolic-ref", "--quiet", "refs/remotes/origin/HEAD"):
        return remote.strip()
    for ref in ("refs/heads/main", "refs/heads/master"):
        if git("show-ref", "--verify", ref):
            return ref
    return None


def branch_tree(branch: str, folder: str) -> dict[str, str] | None:
    """Blob id of each file `branch` holds under `folder`, None when git fails."""
    listing = git("ls-tree", "-r", "-z", "--full-tree", branch, "--", folder)
    if listing is None:
        return None
    rows = [entry.split("\t", 1) for entry in listing.split("\0") if entry]
    return {path: details.split()[2] for details, path in rows}


def disk_blobs(folder: pathlib.Path, prefix: str) -> dict[str, str | None]:
    """Blob id of each file of a month, by path from the repository root.

    None: git ignores the file, it does not block. Empty: git could not hash the month, it blocks.
    A plan or a log never counts as ignored, because nothing else keeps a copy of it.
    """
    status = git("status", "--porcelain", "-z", "-uall", "--no-renames", "--ignored", "--", str(folder)) or ""
    ignored = {entry[3:] for entry in status.split("\0") if entry.startswith("!! ")}
    files = [path for path in sorted(folder.rglob("*")) if path.is_symlink() or not path.is_dir()]
    records = {prefix + path.as_posix() for path in files if path.name == "PLAN.md" or DAILY_LOG.fullmatch(path.name)}
    keys = [prefix + path.as_posix() for path in files]
    needed = [key for key in keys if key in records or key not in ignored]
    top = "../" * prefix.count("/") or "."  # the keys start at the repository root
    ids = (git("-C", top, "hash-object", "--stdin-paths", stdin="".join(f"{key}\n" for key in needed)) or "").split()
    hashed = dict(zip(needed, ids)) if len(ids) == len(needed) else dict.fromkeys(needed, "")
    return dict.fromkeys(keys) | hashed


def blockers(item: pathlib.Path, tree: dict[str, str], blobs: dict[str, str | None]) -> list[str]:
    """Reasons a plan folder or a daily log stays, [] when it can go. `blobs` holds its files only."""
    reasons: list[str] = []
    if not blobs or any(blob is not None and tree.get(key) != blob for key, blob in blobs.items()):
        reasons.append("not in the default branch")
    if item.is_dir() and (status := parse_plan(item / "PLAN.md").status) != "done":
        reasons.append(f"status is {status}")
    return reasons


def review_month(folder: pathlib.Path, branch: str | None, prefix: str) -> list[pathlib.Path]:
    """Print one line per plan folder and daily log, return those that can go."""
    tree = branch_tree(branch, prefix + folder.as_posix()) if branch else None
    blobs = disk_blobs(folder, prefix)
    ready: list[pathlib.Path] = []
    for item in sorted(folder.iterdir()):
        if not (DAILY_LOG.fullmatch(item.name) or (item / "PLAN.md").is_file()):
            continue
        start = prefix + item.as_posix()
        own = {key: blob for key, blob in blobs.items() if key == start or key.startswith(f"{start}/")}
        reasons = ["no default branch found"] if tree is None else blockers(item, tree, own)
        if reasons:
            print(f"keep    {folder.name}/{item.name}: {', '.join(reasons)}")
        else:
            ignored = [f", deletes ignored {key[len(start) + 1:]}" for key, blob in own.items() if blob is None]
            print(f"compact {folder.name}/{item.name}{''.join(ignored)}")
            ready.append(item)
    return ready


def log_lines(path: pathlib.Path) -> list[str]:
    """Every entry of a daily log, with the date of its file in front."""
    lines = [line for line in read_lines(path) if line.strip()]
    if lines and lines[0].startswith("# "):
        del lines[0]
    date = path.stem.removeprefix("DAILY_LOG-")
    return [f"- {date} {line.removeprefix('- ')}" for line in lines]


def build_digest(month: str, cards: list[Card], fast_lines: list[str], prefix: str) -> str:
    """Text of one monthly digest: how to read a full plan, the cards, the fast path."""
    plan = f"{prefix}{ROOT.as_posix()}/archive/{month}/<slug>/PLAN.md"
    blocks = [f"# {month}", "Full plans are in git history. To read one:\n"
              f"git log --diff-filter=D -1 --format=%H -- ':/{plan}'\ngit show <that commit>^:{plan}"]
    for card in sorted(cards, key=lambda card: card.slug):
        fields = [f"- {name}: {value}".rstrip() for name, value in card.fields()]
        blocks.append("\n".join([f"## {card.slug}", *fields]))
    if fast_lines:
        blocks.append("\n".join(["## Fast path", *fast_lines]))
    return "\n\n".join(blocks) + "\n"


def write_month(folder: pathlib.Path, items: list[pathlib.Path], prefix: str) -> None:
    """Merge `items` into the month's digest, then delete them."""
    digest = folder.with_name(f"{folder.name}.md")
    known, fast_lines = parse_digest(digest) if digest.exists() else ([], [])
    plans = [item for item in items if item.is_dir()]
    logs = [item for item in items if not item.is_dir()]
    cards = {card.slug: card for card in known} | {plan.name: parse_plan(plan / "PLAN.md") for plan in plans}
    fast_lines += [line for log in logs for line in log_lines(log)]
    text = build_digest(folder.name, list(cards.values()), list(dict.fromkeys(fast_lines)), prefix)
    draft = digest.with_name(f".{digest.name}.tmp")
    draft.write_text(text, encoding="utf-8")
    os.replace(draft, digest)
    for plan in plans:
        shutil.rmtree(plan)
    for log in logs:
        log.unlink()
    if not any(folder.iterdir()):
        folder.rmdir()
    print(f"wrote {digest}")
    print(f"next: git add -- {shlex.join(map(str, [digest, *items]))}")


def compact(root: pathlib.Path, apply: bool) -> int:
    """List what can leave each old month and, with `apply`, move it into the digests."""
    prefix = git("rev-parse", "--show-prefix")
    if prefix is None:
        print("micro.py: compact needs a git repository", file=sys.stderr)
        return 2
    prefix = prefix.removesuffix("\n")
    branch, today, ready = default_branch(), datetime.date.today(), 0
    months = [path for path in sorted((root / "archive").glob("*")) if path.is_dir() and is_old(path.name, today)]
    for folder in months:
        items = review_month(folder, branch, prefix)
        ready += len(items)
        if apply and items:
            write_month(folder, items, prefix)
    print(f"ready: {ready}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Past micro-dev plans under docs/micro.")
    commands = parser.add_subparsers(dest="command", required=True)
    search = commands.add_parser("recall", help="plans that touched a file or mention a word")
    search.add_argument("terms", nargs="+", metavar="term")
    fold = commands.add_parser("compact", help="turn past months into one digest each")
    fold.add_argument("--apply", action="store_true", help="write the digests and delete what they cover")
    args = parser.parse_args(argv)
    if not ROOT.is_dir():
        print(f"micro.py: no {ROOT} folder under the current directory", file=sys.stderr)
        return 2
    if args.command == "compact":
        return compact(ROOT, args.apply)
    print_recall(args.terms)
    return 0


if __name__ == "__main__":
    sys.exit(main())
