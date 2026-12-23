from datetime import timedelta
from typing import Any

import pytest

from kit.contracts.models import Flow, FlowsFile
from kit.scheduler.plan import Job, build_jobs, chained_after, ready_to_run, weekday_names
from kit.state.memory import InMemoryStateStore
from kit.state.port import RunStatus, RunSummary
from tests.kit.fakes import NOW, Clock


def flow(flow_id: str, **changes: Any) -> Flow:
    document: dict[str, Any] = {
        "id": flow_id,
        "direction": "erp_to_hubspot",
        "mapping": f"mappings/{flow_id}.yaml",
        "source": {"transport": "local"},
        "trigger": {"type": "schedule", "cron": "0 * * * *", "timezone": "Europe/Paris"},
        "window": {},
        "operations": ["create"],
    }
    return Flow.model_validate({**document, **changes})


def flows(*entries: Flow) -> FlowsFile:
    return FlowsFile(version=1, flows=entries)


def ran(
    state: InMemoryStateStore,
    flow_id: str,
    status: RunStatus,
    age: int = 0,
    *,
    dry_run: bool = False,
) -> None:
    end = NOW - timedelta(seconds=age)
    state.record_run(RunSummary(flow_id, end, end, status, 0, 0, 0, 0, dry_run))


def test_only_enabled_scheduled_flows_with_a_cron_give_a_job() -> None:
    contracts = flows(
        flow("scheduled"),
        flow("disabled", enabled=False),
        flow("manual", trigger={"type": "manual"}),
        flow("hooked", trigger={"type": "webhook"}),
        flow("chained", trigger={"type": "schedule"}, after=["scheduled"]),
    )

    assert build_jobs(contracts) == [Job("scheduled", "0 * * * *", "Europe/Paris")]


def test_a_flow_with_after_and_no_cron_is_chained() -> None:
    contracts = flows(
        flow("first"),
        flow("chained", trigger={"type": "schedule"}, after=["first"]),
        flow("with-cron", after=["first"]),
        flow("off", trigger={"type": "schedule"}, after=["first"], enabled=False),
        flow("manual", trigger={"type": "manual"}, after=["first"]),
    )

    assert chained_after(contracts, "first") == ["chained"]
    assert chained_after(contracts, "chained") == []


@pytest.mark.parametrize(
    ("status", "age", "ready"),
    [
        (None, 0, False),
        ("failed", 0, False),
        ("success", 0, True),
        ("partial", 60, True),
        ("success", 61, False),
    ],
)
def test_a_flow_waits_for_its_upstream(status: RunStatus | None, age: int, ready: bool) -> None:
    state = InMemoryStateStore(Clock())
    if status is not None:
        ran(state, "first", status, age)
    second = flow("second", after=["first"], after_max_age_seconds=60)

    assert ready_to_run(second, state, now=NOW) is ready


def test_every_upstream_must_have_run() -> None:
    state = InMemoryStateStore(Clock())
    ran(state, "first", "success")

    assert not ready_to_run(flow("third", after=["first", "second"]), state, now=NOW)


@pytest.mark.parametrize(
    ("field", "names"),
    [
        ("*", "*"),
        ("1-5", "mon,tue,wed,thu,fri"),
        ("0", "sun"),
        ("7", "sun"),
        ("5-7", "sun,fri,sat"),
        ("*/2", "sun,tue,thu,sat"),
        ("1,sat", "mon,sat"),
        ("mon-wed", "mon,tue,wed"),
    ],
)
def test_weekdays_keep_their_crontab_meaning(field: str, names: str) -> None:
    assert weekday_names(field) == names


@pytest.mark.parametrize("field", ["8", "5-1", "1/0", "monday", ""])
def test_a_weekday_field_crontab_would_refuse_is_refused(field: str) -> None:
    with pytest.raises(ValueError):
        weekday_names(field)


@pytest.mark.parametrize(
    ("applied", "dry", "applied_only", "ready"),
    [
        (None, "success", True, False),
        (None, "success", False, True),
        ("success", "failed", True, True),
        ("success", "failed", False, False),
        ("failed", "success", True, False),
    ],
)
def test_an_applying_scheduler_counts_applied_runs_only(
    applied: RunStatus | None, dry: RunStatus, applied_only: bool, ready: bool
) -> None:
    state = InMemoryStateStore(Clock())
    if applied is not None:
        ran(state, "first", applied, 60)
    ran(state, "first", dry, dry_run=True)
    second = flow("second", after=["first"])

    assert ready_to_run(second, state, now=NOW, applied_only=applied_only) is ready
