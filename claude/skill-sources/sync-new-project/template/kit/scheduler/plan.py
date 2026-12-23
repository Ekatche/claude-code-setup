"""Decide which flows are scheduled, chained or ready. No I/O beyond reading the last runs."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from kit.contracts.models import Flow, FlowsFile
from kit.state.port import StateStore

_WEEKDAYS = ("sun", "mon", "tue", "wed", "thu", "fri", "sat")  # crontab order
_LAST_DAY = 7  # crontab accepts Sunday as 0 and 7


@dataclass(frozen=True)
class Job:
    """One cron schedule of a flow."""

    flow_id: str
    cron: str
    timezone: str


def build_jobs(flows: FlowsFile) -> list[Job]:
    """List the enabled flows with a `schedule` trigger that has a cron."""
    return [
        Job(flow.id, flow.trigger.cron, flow.trigger.timezone)
        for flow in flows.flows
        if flow.enabled and flow.trigger.type == "schedule" and flow.trigger.cron is not None
    ]


def chained_after(flows: FlowsFile, flow_id: str) -> list[str]:
    """List the enabled `schedule` flows without a cron that run right after this one."""
    return [
        flow.id
        for flow in flows.flows
        if flow.enabled
        and flow.trigger.type == "schedule"
        and flow.trigger.cron is None
        and flow_id in flow.after
    ]


def ready_to_run(
    flow: Flow, state: StateStore, *, now: datetime, applied_only: bool = False
) -> bool:
    """Tell whether every flow named in `after` ran recently enough without failing.

    With `applied_only`, dry runs are no evidence, neither of success nor of failure.
    """
    oldest = now - timedelta(seconds=flow.after_max_age_seconds)
    for upstream in flow.after:
        last = state.last_run(upstream, applied_only=applied_only)
        if last is None or last.status == "failed" or last.finished_at < oldest:
            return False
    return True


def weekday_names(field: str) -> str:
    """Translate a crontab day-of-week field into day names.

    APScheduler 3 numbers the days from Monday, crontab from Sunday; names mean the same
    to both.

    Args:
        field: `*`, or a list of days, ranges and steps.

    Returns:
        `*`, or the days of the field as comma-separated names.

    Raises:
        ValueError: crontab would refuse the field.
    """
    if field == "*":
        return field
    days: set[int] = set()
    for part in field.split(","):
        days.update(day % _LAST_DAY for day in _days(part))
    return ",".join(_WEEKDAYS[day] for day in sorted(days))


def _days(part: str) -> range:
    span, slash, step = part.partition("/")
    low, dash, high = span.partition("-")
    if span == "*":
        first, last = 0, _LAST_DAY - 1
    else:
        first = _day(low)
        last = _day(high) if dash else (_LAST_DAY - 1 if slash else first)
    every = int(step) if slash else 1
    if first > last or every < 1:
        raise ValueError("invalid day-of-week range")
    return range(first, last + 1, every)


def _day(token: str) -> int:
    number = _WEEKDAYS.index(token.lower()) if token.lower() in _WEEKDAYS else int(token)
    if not 0 <= number <= _LAST_DAY:
        raise ValueError("invalid day of week")
    return number
