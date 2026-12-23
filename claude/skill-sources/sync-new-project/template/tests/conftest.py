"""Fixtures shared by the test suite."""

import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def project_copy(tmp_path: Path) -> Path:
    """Copy the example contracts to a temporary project root."""
    shutil.copy(ROOT / "flows.yaml", tmp_path / "flows.yaml")
    for folder in ("mappings", "contracts"):
        shutil.copytree(ROOT / folder, tmp_path / folder)
    return tmp_path
