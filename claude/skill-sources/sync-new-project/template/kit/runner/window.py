"""Time window of one run. No I/O."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from kit.contracts.models import Source, Window
from kit.state.port import require_utc

# Sources that are asked for what changed in a window; a file source reads whole files.
_TIME_WINDOWED = frozenset({"hubspot", "rest"})


@dataclass(frozen=True)
class ReadWindow:
    """What one run reads.

    Attributes:
        since: Start of the window, `None` to read everything.
        until: End of the window, and the next cursor.
        capped: Whether `until` stops short of now, leaving records for later runs.
        moves_cursor: Whether a successful run may take `until` as cursor: not when the window
            starts after the stored cursor, which would skip the records in between.
    """

    since: datetime | None
    until: datetime
    capped: bool = False
    moves_cursor: bool = True


def reads_by_time(source: Source) -> bool:
    """Tell whether the source gives the records of a time window."""
    return source.transport in _TIME_WINDOWED


def read_window(
    window: Window,
    cursor: datetime | None,
    now: datetime,
    since_override: datetime | None,
    *,
    by_time: bool = False,
) -> ReadWindow:
    """Give the window of a run, catching up an old cursor `max_seconds` at a time.

    Args:
        window: Overlap and largest size of the flow's window.
        cursor: End of the last successful window, `None` before the first one.
        now: Time of the run.
        since_override: Start asked for, instead of the one the cursor gives.
        by_time: Whether the source reads by time window; without a cursor it then reads the
            last `max_seconds` only, not everything.

    Returns:
        The window to read.

    Raises:
        ValueError: `since_override` is naive, or later than `now`.
    """
    longest = timedelta(seconds=window.max_seconds)
    if since_override is not None:
        since = require_utc(since_override)
        if since > now:  # nothing would be read, yet the run could set the cursor
            raise ValueError("since_override is in the future")
        return ReadWindow(since, now, moves_cursor=cursor is None or since <= cursor)
    if cursor is None:
        return ReadWindow(now - longest if by_time else None, now)
    since = cursor - timedelta(seconds=window.overlap_seconds)
    if since < now - longest:
        return ReadWindow(since, since + longest, capped=True)
    return ReadWindow(since, now)
