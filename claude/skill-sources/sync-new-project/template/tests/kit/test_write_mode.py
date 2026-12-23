"""Write mode of a run."""

import pytest

from kit.errors import WriteNotAllowed
from kit.runner.write_mode import WriteMode, resolve_write_mode
from kit.settings import Settings


@pytest.mark.parametrize(
    ("environment", "manual", "apply_flag", "expected"),
    [
        ("dry_run", False, False, "dry_run"),
        ("apply", False, False, "apply"),
        ("dry_run", True, False, "dry_run"),
        ("apply", True, False, "dry_run"),
        ("apply", True, True, "apply"),
    ],
)
def test_write_mode_needs_the_environment_and_for_a_manual_run_the_flag(
    environment: str, manual: bool, apply_flag: bool, expected: WriteMode
) -> None:
    settings = Settings.from_env({"SYNC_WRITE_MODE": environment})

    assert resolve_write_mode(settings, manual=manual, apply_flag=apply_flag) == expected


def test_apply_flag_in_a_dry_run_environment_is_refused() -> None:
    with pytest.raises(WriteNotAllowed):
        resolve_write_mode(Settings.from_env({}), manual=True, apply_flag=True)
