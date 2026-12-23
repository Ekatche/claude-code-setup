"""Time window of one run. No I/O."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from kit.contracts.models import Window
from kit.state.port import require_utc


@dataclass(frozen=True)
class ReadWindow:
    """What one run reads.

    Attributes:
        since: Start of the window, `None` to read everything.
        until: End of the window, and the next cursor.
        capped: Whether `until` stops short of now, leaving records for later runs.
    """

    since: datetime | None
    until: datetime
    capped: bool = False


def read_window(
    window: Window, cursor: datetime | None, now: datetime, since_override: datetime | None
) -> ReadWindow:
    """Give the window of a run, catching up an old cursor `max_seconds` at a time.

    Args:
        window: Overlap and largest size of the flow's window.
        cursor: End of the last successful window, `None` before the first one.
        now: Time of the run.
        since_override: Start asked for, instead of the one the cursor gives.

    Returns:
        The window to read.

    Raises:
        ValueError: `since_override` is naive.
    """
    if since_override is not None:
        return ReadWindow(require_utc(since_override), now)
    if cursor is None:
        return ReadWindow(None, now)
    since = cursor - timedelta(seconds=window.overlap_seconds)
    longest = timedelta(seconds=window.max_seconds)
    if since < now - longest:
        return ReadWindow(since, since + longest, capped=True)
    return ReadWindow(since, now)
