"""Helpers shared by test modules."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml


def edit_yaml(path: Path, mutate: Callable[[Any], object]) -> None:
    """Load a YAML file, mutate the document in place and write it back."""
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    mutate(document)
    path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
