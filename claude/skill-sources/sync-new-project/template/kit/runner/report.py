"""Log events of a run: flow ids, pointers and counts, never record values."""

from collections.abc import Mapping
from dataclasses import asdict
from datetime import datetime

from kit.observability.log import get_logger
from kit.state.port import RunSummary

_LOGGER = get_logger(__name__)


def report_run(
    summary: RunSummary,
    *,
    reason: str | None = None,
    rejected_by_reason: Mapping[str, int] | None = None,
) -> None:
    """Log the outcome of a run.

    Args:
        summary: Counts and status of the run.
        reason: Stable code or exception type explaining a failure; never a message.
        rejected_by_reason: Error code to number of rejected records.
    """
    fields: dict[str, object] = asdict(summary)
    if reason is not None:
        fields["reason"] = reason
    # A list, not a mapping: the log masks values under names such as `missing_key`.
    fields["rejected_by_reason"] = [
        {"reason": code, "count": count}
        for code, count in sorted((rejected_by_reason or {}).items())
    ]
    _LOGGER.info("flow_run", extra={"fields": fields})


def report_window_capped(flow_id: str, since: datetime | None, until: datetime) -> None:
    """Log that a run stops short of now to catch up an old cursor."""
    fields: dict[str, object] = {"flow_id": flow_id, "since": since, "until": until}
    _LOGGER.info("window_capped", extra={"fields": fields})


def report_write_back_pending(flow_id: str, ref: str) -> None:
    """Log a record held back because its id is not written back yet."""
    fields: dict[str, object] = {"flow_id": flow_id, "source_ref": ref}
    _LOGGER.info("write_back_pending", extra={"fields": fields})
