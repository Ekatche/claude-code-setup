"""Decide whether a run may write. No I/O."""

from typing import TYPE_CHECKING, Literal

from kit.errors import WriteNotAllowed

if TYPE_CHECKING:  # `kit.settings` imports `WriteMode` from here
    from kit.settings import Settings

WriteMode = Literal["dry_run", "apply"]


def resolve_write_mode(settings: "Settings", *, manual: bool, apply_flag: bool) -> WriteMode:
    """Return the write mode of one run.

    Args:
        settings: Settings of the deployment.
        manual: Whether a person started the run.
        apply_flag: Explicit apply switch of a manual run; a scheduled run ignores it.

    Returns:
        The environment's mode for a scheduled run. For a manual run, `apply` only when
        both the environment and the switch say so.

    Raises:
        WriteNotAllowed: A manual run asks to apply in a dry-run environment.
    """
    if not manual:
        return settings.sync_write_mode
    if not apply_flag:
        return "dry_run"
    if settings.sync_write_mode != "apply":
        raise WriteNotAllowed("SYNC_WRITE_MODE is dry_run in this environment")
    return "apply"
