"""Environment variables, logging and the errors a person can meet."""

import logging
import os
import sys
from typing import NamedTuple


class SyncError(Exception):
    """An expected failure: its message is one sentence for the person running the flow."""


class ConfigError(SyncError):
    """A setting or a mapping file is wrong."""


class UnreadableFile(SyncError):
    """A source file cannot be read."""


class Outage(SyncError):
    """HubSpot or the SFTP server does not answer as expected."""


class RunResult(NamedTuple):
    """What one run of a flow did."""

    read: int
    sent: int
    rejected: int


def env(name: str, default: str | None = None) -> str:
    """Return an environment variable; an empty value counts as not set.

    Args:
        name: Variable name.
        default: Value used when the variable is not set.

    Raises:
        ConfigError: The variable is not set and there is no default.
    """
    value = os.environ.get(name) or default
    if value is None:
        raise ConfigError(
            f"environment variable {name} is not set: add it to .env (see .env.example)"
        )
    return value


def apply_mode() -> bool:
    """Tell whether the run may write."""
    return os.environ.get("SYNC_WRITE_MODE") == "apply"


def setup_logging() -> None:
    """Log to standard output; standard error is left to the final `ERROR` line."""
    logging.basicConfig(
        level=logging.INFO,
        stream=sys.stdout,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    # These libraries log URLs, host names and account names.
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
    logging.getLogger("paramiko").setLevel(logging.CRITICAL)
