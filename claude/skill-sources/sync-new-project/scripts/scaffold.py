#!/usr/bin/env python3
"""Create a synchronization project from the template.

Usage: scaffold.py <dest> --name <project-name>

Exit 0 once the project is written, 2 when the destination or the name is refused,
in which case nothing is written.
"""
import argparse
import hashlib
import json
import keyword
import os
import pathlib
import re
import shutil
import sys
import tomllib
from collections.abc import Iterator

TEMPLATE = pathlib.Path(__file__).resolve().parent.parent / "template"
MANIFEST_NAME = "MANIFEST.json"
_NAME = re.compile(r"[a-z][a-z0-9]*(-[a-z0-9]+)*")
_NAME_LENGTHS = range(2, 42)
_TOKEN = re.compile(rb"client-sync|client_sync")
_PACKAGE_DIR = ("src", "client_sync")
_LOCAL_DIRS = {".venv", "__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache"}
_LOCAL_FILES = {".env", ".DS_Store"}


def project_files(root: pathlib.Path) -> Iterator[pathlib.Path]:
    """Relative paths of the files under root, without environments, caches and `var/`."""
    for folder, folders, names in os.walk(root):
        here = pathlib.Path(folder).relative_to(root)
        skipped = _LOCAL_DIRS | ({"var"} if here == pathlib.Path() else set())
        folders[:] = [name for name in folders if name not in skipped]
        yield from (here / name for name in names if name not in _LOCAL_FILES)


def kit_hashes(kit: pathlib.Path) -> dict[str, str]:
    """SHA-256 of each kit file by relative path, sorted, the manifest itself left out."""
    paths = sorted(path.as_posix() for path in project_files(kit))
    return {
        path: hashlib.sha256((kit / path).read_bytes()).hexdigest()
        for path in paths
        if path != MANIFEST_NAME
    }


def kit_version() -> str:
    return (TEMPLATE / "kit" / "KIT_VERSION").read_text(encoding="utf-8").strip()


def _reserved_names() -> set[str]:
    """Folders of the template: a project package of the same name would collide with one."""
    ignored = _LOCAL_DIRS | {"var"}
    return {path.name for path in TEMPLATE.iterdir() if path.is_dir()} - ignored


def _taken_modules() -> set[str]:
    """Import names Python or a locked dependency already owns."""
    lock = tomllib.loads((TEMPLATE / "uv.lock").read_text(encoding="utf-8"))
    locked = {
        package["name"].replace("-", "_")
        for package in lock["package"]
        if "editable" not in package["source"]  # the template itself, renamed by the scaffold
    }
    # PyYAML is imported as `yaml`; `stdlib_module_names` leaves the `test` package out.
    return locked | {"yaml", "test"} | sys.stdlib_module_names


def _name_refusal(name: str) -> str | None:
    if len(name) not in _NAME_LENGTHS or not _NAME.fullmatch(name):
        return f"invalid project name {name!r}: expected 2 to 41 characters, ^{_NAME.pattern}$"
    package = name.replace("-", "_")
    if package in _reserved_names():
        return f"reserved project name {name!r}: the template already has a folder of that name"
    if keyword.iskeyword(package) or keyword.issoftkeyword(package):
        return f"reserved project name {name!r}: a Python keyword cannot be imported"
    if package in _taken_modules():
        return f"reserved project name {name!r}: a Python module or a dependency has that name"
    return None


def _refusal(dest: pathlib.Path, name: str) -> str | None:
    if refusal := _name_refusal(name):
        return refusal
    if dest.resolve().is_relative_to(TEMPLATE):
        return f"{dest} is inside the template"
    if dest.is_dir():
        return f"{dest} is not empty" if any(dest.iterdir()) else None
    if dest.exists() or dest.is_symlink():
        return f"{dest} exists and is not a folder"
    return None


def _copy(dest: pathlib.Path, name: str) -> None:
    replacements = {b"client-sync": name.encode(), b"client_sync": name.replace("-", "_").encode()}

    def renamed(content: bytes) -> bytes:
        return _TOKEN.sub(lambda match: replacements[match[0]], content)

    for relative in project_files(TEMPLATE):
        content = (TEMPLATE / relative).read_bytes()
        target = relative
        if relative.parts[0] != "kit":
            content = renamed(content)
            if relative.parts[:2] == _PACKAGE_DIR:
                package = replacements[b"client_sync"].decode()
                target = pathlib.Path("src", package, *relative.parts[2:])
        (dest / target).parent.mkdir(parents=True, exist_ok=True)
        (dest / target).write_bytes(content)
        shutil.copymode(TEMPLATE / relative, dest / target)


def main() -> int:
    parser = argparse.ArgumentParser(description="Create a synchronization project.")
    parser.add_argument("dest", type=pathlib.Path)
    parser.add_argument("--name", required=True)
    args = parser.parse_args()
    refusal = _refusal(args.dest, args.name)
    if refusal:
        print(refusal, file=sys.stderr)
        return 2
    version = kit_version()
    _copy(args.dest, args.name)
    manifest = {"kit_version": version, "files": kit_hashes(args.dest / "kit")}
    (args.dest / "kit" / MANIFEST_NAME).write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    print(f"created {args.dest} (kit {version})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
