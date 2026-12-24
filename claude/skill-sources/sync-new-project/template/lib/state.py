"""The cursor of a HubSpot to file flow, one small JSON file per flow."""

import json
import os
from datetime import datetime
from pathlib import Path

from lib.config import ConfigError, SyncError, env


def _path(flow: str) -> Path:
    return Path(env("STATE_DIR", "var/state")) / f"{flow}.json"


def read_cursor(flow: str) -> datetime | None:
    """Give the date up to which a flow has exported, or `None` on its first run."""
    path = _path(flow)
    if not path.exists():
        return None
    try:
        return datetime.fromisoformat(json.loads(path.read_text())["modified_since"])
    except (ValueError, KeyError, TypeError):
        raise ConfigError(
            f"the cursor file {path} is damaged: delete it and run once with --since"
        ) from None


def write_cursor(flow: str, at: datetime) -> None:
    """Store the cursor, written under a temporary name then renamed."""
    path = _path(flow)
    temporary = path.with_suffix(".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_text(json.dumps({"modified_since": at.isoformat()}))
        os.replace(temporary, path)
    except OSError as error:
        raise SyncError(
            f"the cursor of {flow} cannot be written in {path.parent} ({type(error).__name__}): "
            "check STATE_DIR and the disk; until then each run exports the same records again"
        ) from None
