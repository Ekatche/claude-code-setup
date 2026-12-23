#!/usr/bin/env python3
"""Compare the kit of a scaffolded project with its manifest and with the template.

Usage: kit_diff.py <project>

Read-only. Exit 0 when nothing differs, 1 when something does, 2 when the project
has no readable kit/MANIFEST.json.
"""
import argparse
import json
import pathlib
import sys

sys.dont_write_bytecode = True  # read-only: no cache next to the installed scripts either

from scaffold import MANIFEST_NAME, TEMPLATE, kit_hashes, kit_version


def _recorded(project: pathlib.Path) -> tuple[str, dict[str, str]]:
    """Version and hashes written at scaffold time."""
    path = project / "kit" / MANIFEST_NAME
    manifest = json.loads(path.read_text(encoding="utf-8"))
    match manifest:
        case {"kit_version": str(version), "files": dict(hashes)}:
            return version, hashes
    raise ValueError(f"{path} lacks kit_version or files")


def _changed(recorded: dict[str, str], current: dict[str, str]) -> list[str]:
    shared = recorded.keys() & current.keys()
    return sorted(path for path in shared if recorded[path] != current[path])


def main() -> int:
    parser = argparse.ArgumentParser(description="Compare a project's kit with the template.")
    parser.add_argument("project", type=pathlib.Path)
    project = parser.parse_args().project
    try:
        version, recorded = _recorded(project)
    except (OSError, ValueError) as err:
        print(f"cannot read the kit manifest: {err}", file=sys.stderr)
        return 2
    local, template = kit_hashes(project / "kit"), kit_hashes(TEMPLATE / "kit")
    one_side = [f"{path} (project only)" for path in local.keys() - template.keys()]
    one_side += [f"{path} (template only)" for path in template.keys() - local.keys()]
    sections = {
        "changed in the project since the scaffold": _changed(recorded, local),
        f"changed in the template ({kit_version()}) since {version}": _changed(recorded, template),
        "in one side only": sorted(one_side),
    }
    print(
        "\n\n".join(
            "\n".join([f"{title}:", *(f"  {path}" for path in paths)])
            for title, paths in sections.items()
        )
    )
    return 1 if any(sections.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
