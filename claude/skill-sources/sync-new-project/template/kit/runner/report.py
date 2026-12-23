"""Report a run as one log event."""

from dataclasses import asdict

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
