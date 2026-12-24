#!/usr/bin/env python3
"""List the files of claude/freshness.json that are due for a re-check.

Read-only, like drift-check.sh: it reports and never edits. A file is due when
it was never verified or when its last verification is older than the limit.
After re-checking a file against its sources, set its `last_verified` date in
claude/freshness.json by hand: the date records a check a person or an agent
really made, so no script may write it.

Exit codes: 0 nothing due, 1 at least one file due, 2 unreadable register.
"""
import argparse
import datetime
import json
import pathlib
import sys

REGISTER = pathlib.Path(__file__).resolve().parent / "claude" / "freshness.json"


class RegisterError(Exception):
    """The register cannot be read as documented."""


def load_register(path):
    try:
        data = json.loads(path.read_text())
    except OSError as error:
        raise RegisterError(f"cannot read {path}: {error}") from error
    except json.JSONDecodeError as error:
        raise RegisterError(f"{path} is not valid JSON: {error}") from error
    if not isinstance(data.get("max_age_days"), int) or not isinstance(data.get("entries"), list):
        raise RegisterError(f"{path} needs an integer max_age_days and a list of entries")
    return data


def age_in_days(entry, today):
    """Days since the last verification, or None when never verified."""
    verified = entry.get("last_verified")
    if verified is None:
        return None
    try:
        return (today - datetime.date.fromisoformat(verified)).days
    except (TypeError, ValueError) as error:
        raise RegisterError(
            f"{entry.get('path')}: last_verified {verified!r} is not an ISO date"
        ) from error


def due_entries(entries, max_age, today):
    """(age, entry) for each due entry, never-verified first, then oldest first."""
    due = []
    for entry in entries:
        age = age_in_days(entry, today)
        if age is None or age > max_age:
            due.append((age, entry))
    return sorted(due, key=lambda item: (item[0] is not None, -(item[0] or 0)))


def describe(age, entry):
    label = "never verified" if age is None else f"{age} days old"
    lines = [f"{label:<16}{entry['path']}"]
    lines.extend(f"{'':<16}  source: {source}" for source in entry.get("sources", []))
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--max-age", type=int, help="limit in days (default: max_age_days of the register)")
    args = parser.parse_args()
    try:
        data = load_register(REGISTER)
        max_age = args.max_age if args.max_age is not None else data["max_age_days"]
        due = due_entries(data["entries"], max_age, datetime.date.today())
    except RegisterError as error:
        print(f"freshness-check: {error}", file=sys.stderr)
        return 2
    for age, entry in due:
        print(describe(age, entry))
    total = len(data["entries"])
    print(f"freshness-check: {len(due)} of {total} files due (limit {max_age} days)")
    return 1 if due else 0


if __name__ == "__main__":
    sys.exit(main())
