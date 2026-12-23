#!/usr/bin/env python3
"""Create a synchronization project from the template.

Usage: scaffold.py <project-name> <destination>

Exit 0 once the project is written, 2 when the name or the destination is refused,
in which case nothing is written.
"""
import argparse
import os
import pathlib
import re
import shutil
import sys
import tomllib
from collections.abc import Iterator

TEMPLATE = pathlib.Path(__file__).resolve().parent.parent / "template"
NAME_PATTERN = r"[a-z][a-z0-9]*(-[a-z0-9]+)*"
_NAME_LENGTHS = range(2, 42)
_PLACEHOLDER = re.compile(rb"client-sync|client_sync")
_LOCAL_DIRS = {".venv", "__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache", "var"}


def template_files() -> Iterator[pathlib.Path]:
    """Relative paths to copy: no environment, cache, `var/` or `.env` file but the example."""
    for folder, folders, names in os.walk(TEMPLATE):
        folders[:] = [name for name in folders if name not in _LOCAL_DIRS]
        here = pathlib.Path(folder).relative_to(TEMPLATE)
        for name in names:
            secret = name.startswith(".env") and name != ".env.example"
            if not secret and name != ".DS_Store":
                yield here / name


def _dependencies() -> set[str]:
    """Package names of the lock file: a project of the same name would depend on itself."""
    lock = tomllib.loads((TEMPLATE / "uv.lock").read_text(encoding="utf-8"))
    return {package["name"] for package in lock["package"]} - {"client-sync"}


def refusal(name: str, dest: pathlib.Path) -> str | None:
    """Say why nothing can be written, if anything prevents it."""
    if len(name) not in _NAME_LENGTHS or not re.fullmatch(NAME_PATTERN, name):
        return (
            f"invalid project name {name!r}: use 2 to 41 lower case letters, digits and "
            "single hyphens, starting with a letter"
        )
    if name in _dependencies():
        return f"project name {name!r} is already the name of a dependency: choose another one"
    if dest.resolve().is_relative_to(TEMPLATE):
        return f"{dest} is inside the template: choose another destination"
    if dest.is_dir():
        return f"{dest} is not empty: choose a new folder" if any(dest.iterdir()) else None
    if dest.exists() or dest.is_symlink():
        return f"{dest} exists and is not a folder: choose a new folder"
    return None


def copy(name: str, dest: pathlib.Path) -> None:
    """Write the template under dest with the project name in place of the placeholder."""
    replacements = {b"client-sync": name.encode(), b"client_sync": name.replace("-", "_").encode()}
    for relative in template_files():
        content = (TEMPLATE / relative).read_bytes()
        (dest / relative).parent.mkdir(parents=True, exist_ok=True)
        (dest / relative).write_bytes(
            _PLACEHOLDER.sub(lambda match: replacements[match[0]], content)
        )
        shutil.copymode(TEMPLATE / relative, dest / relative)


def main() -> int:
    parser = argparse.ArgumentParser(description="Create a synchronization project.")
    parser.add_argument("name", metavar="project-name")
    parser.add_argument("destination", type=pathlib.Path)
    args = parser.parse_args()
    reason = refusal(args.name, args.destination)
    if reason:
        print(reason, file=sys.stderr)
        return 2
    copy(args.name, args.destination)
    print(f"created {args.destination}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
