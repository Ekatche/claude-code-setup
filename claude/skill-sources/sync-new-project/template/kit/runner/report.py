"""Log events of a run: flow ids, pointers and counts, never record values."""

from dataclasses import asdict
from datetime import datetime

from kit.observability.log import get_logger
from kit.state.port import RunSummary

_LOGGER = get_logger(__name__)


def report_run(summary: RunSummary, *, reason: str | None = None) -> None:
    """Log the outcome of a run.

    Args:
        summary: Counts and status of the run.
        reason: Stable code or exception type explaining a failure; never a message.
    """
    fields: dict[str, object] = asdict(summary)
    if reason is not None:
        fields["reason"] = reason
    _LOGGER.info("flow_run", extra={"fields": fields})


def report_window_capped(flow_id: str, since: datetime | None, until: datetime) -> None:
    """Log that a run stops short of now to catch up an old cursor."""
    fields: dict[str, object] = {"flow_id": flow_id, "since": since, "until": until}
    _LOGGER.info("window_capped", extra={"fields": fields})


def report_write_back_pending(flow_id: str, ref: str) -> None:
    """Log a record held back because its id is not written back yet."""
    fields: dict[str, object] = {"flow_id": flow_id, "source_ref": ref}
    _LOGGER.info("write_back_pending", extra={"fields": fields})
