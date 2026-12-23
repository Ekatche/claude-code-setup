"""Runs that stop: lock, abort threshold, outage and crash."""

import json

import pytest

from kit.contracts.models import AbortPolicy, Flow, MappingFile
from kit.errors import HubSpotError, RunAborted, TransportError
from kit.runner.run import run_flow
from kit.runner.write_mode import WriteMode
from kit.state.memory import InMemoryStateStore
from kit.state.port import RunSummary
from tests.kit.fakes import (
    FLOW,
    MAPPING,
    NOW,
    Clock,
    ExplodingTarget,
    FakeSource,
    FakeTarget,
    item,
)


def run(
    source: FakeSource,
    target: FakeTarget,
    state: InMemoryStateStore,
    *,
    write_mode: WriteMode = "apply",
    flow: Flow = FLOW,
) -> RunSummary:
    return run_flow(flow, MAPPING, source, target, state, write_mode=write_mode, now=NOW)


def assert_failed_cleanly(source: FakeSource, state: InMemoryStateStore) -> None:
    """The run is recorded as failed, the cursor is untouched and the lock is free."""
    last = state.last_run(FLOW.id)
    assert last is not None and last.status == "failed"
    assert state.get_cursor(FLOW.id) is None and source.commits == [False]
    assert state.acquire_lock(FLOW.id, 60) is not None


@pytest.mark.parametrize(
    "error",
    [
        RuntimeError("boom"),
        TransportError("unreachable"),
        TransportError("server error", status=503),
        TransportError("rate limited", status=429),
        HubSpotError(401, "auth"),
        KeyboardInterrupt(),
    ],
)
def test_crash_or_outage_leaves_cursor_and_releases_lock(error: BaseException) -> None:
    source, state = FakeSource([item("C1")]), InMemoryStateStore(Clock())

    with pytest.raises(type(error)):
        run(source, ExplodingTarget(error), state)

    assert_failed_cleanly(source, state)
    assert state.list_dead_letters(FLOW.id) == []


def test_locked_flow_does_not_run(capsys: pytest.CaptureFixture[str]) -> None:
    source, state = FakeSource([item("C1")]), InMemoryStateStore(Clock())
    state.acquire_lock(FLOW.id, 60)

    summary = run(source, FakeTarget(), state)

    assert (summary.status, summary.read, summary.written) == ("failed", 0, 0)
    assert source.reads == [] and source.commits == [] and state.last_run(FLOW.id) is None
    assert json.loads(capsys.readouterr().out)["reason"] == "locked"


def test_a_flow_without_lock_ignores_a_held_one() -> None:
    state = InMemoryStateStore(Clock())
    state.acquire_lock(FLOW.id, 60)
    unlocked = FLOW.model_copy(update={"lock": False})

    summary = run(FakeSource([item("C1")]), FakeTarget(), state, flow=unlocked)

    assert summary.status == "success" and state.get_cursor(FLOW.id) == NOW


def test_lease_is_renewed_after_each_batch_of_one_hundred() -> None:
    clock = Clock()
    state = InMemoryStateStore(clock)
    target = FakeTarget(on_write=lambda: clock.advance(3000))
    source = FakeSource([item(f"C{number}") for number in range(250)])

    summary = run(source, target, state)

    assert [len(batch) for batch in target.writes] == [100, 100, 50]
    assert summary.status == "success"


def test_lost_lock_stops_the_writes_and_leaves_the_cursor() -> None:
    clock = Clock()
    state = InMemoryStateStore(clock)
    target = FakeTarget(on_write=lambda: clock.advance(3601))
    source = FakeSource([item(f"C{number}") for number in range(150)])

    with pytest.raises(RunAborted, match="lock_lost"):
        run(source, target, state)

    assert len(target.writes) == 1
    assert_failed_cleanly(source, state)


@pytest.mark.parametrize("write_mode", ["apply", "dry_run"])
def test_too_many_rejects_abort_the_run_and_store_no_dead_letter(write_mode: WriteMode) -> None:
    flow = FLOW.model_copy(update={"abort": AbortPolicy(min_rows=4, reject_ratio=0.5)})
    bad = [item(f"B{number}", country_code="XX") for number in range(3)]
    source, target = FakeSource([*bad, item("C1")]), FakeTarget()
    state = InMemoryStateStore(Clock())

    with pytest.raises(RunAborted, match="reject_ratio"):
        run(source, target, state, write_mode=write_mode, flow=flow)

    assert target.writes == [] and state.list_dead_letters(FLOW.id) == []
    last = state.last_run(FLOW.id)
    assert last is not None and (last.status, last.read, last.rejected) == ("failed", 4, 3)
    assert source.commits == ([False] if write_mode == "apply" else [])


def test_consecutive_rejects_abort_the_run_even_when_good_rows_follow() -> None:
    flow = FLOW.model_copy(update={"abort": AbortPolicy(consecutive=2)})
    bad = [item(f"B{number}", country_code="XX") for number in range(2)]
    source, target = FakeSource([*bad, item("C1")]), FakeTarget()
    state = InMemoryStateStore(Clock())

    with pytest.raises(RunAborted, match="consecutive_rejects"):
        run(source, target, state, flow=flow)

    assert target.writes == [] and state.list_dead_letters(FLOW.id) == []
    assert_failed_cleanly(source, state)


def test_write_errors_over_the_threshold_fail_the_run_without_moving_the_cursor() -> None:
    flow = FLOW.model_copy(update={"abort": AbortPolicy(min_rows=2, reject_ratio=0.5)})
    source = FakeSource([item("C1"), item("C2"), item("C3")])
    target = FakeTarget(errors={"C1": "conflict", "C2": "conflict"})
    state = InMemoryStateStore(Clock())

    summary = run(source, target, state, flow=flow)

    assert (summary.status, summary.written, summary.rejected) == ("failed", 1, 2)
    assert state.last_hash("companies:customer:erp", "C3") is not None
    assert len(state.list_dead_letters(FLOW.id)) == 2
    assert_failed_cleanly(source, state)


def test_a_failing_commit_leaves_the_cursor() -> None:
    class UncommittableSource(FakeSource):
        def commit(self, *, success: bool) -> None:
            super().commit(success=success)
            if success:
                raise TransportError("archive failed")

    source, state = UncommittableSource([item("C1")]), InMemoryStateStore(Clock())

    with pytest.raises(TransportError):
        run(source, FakeTarget(), state)

    assert state.get_cursor(FLOW.id) is None and source.commits == [True, False]


def test_a_failing_write_back_does_not_create_the_record_again() -> None:
    class UnwritableSource(FakeSource):
        def write_back(self, ref: str, target_id: str) -> None:
            raise TransportError("read-only source")

    mapping = MappingFile.model_validate(
        {**MAPPING.model_dump(), "write_back": {"erp": "hubspot_id"}}
    )
    source, target = UnwritableSource([item("C1")]), FakeTarget()
    state = InMemoryStateStore(Clock())

    with pytest.raises(TransportError):
        run_flow(FLOW, mapping, source, target, state, write_mode="apply", now=NOW)
    again = run_flow(FLOW, mapping, source, target, state, write_mode="apply", now=NOW)

    assert again.skipped_unchanged == 1 and len(target.writes) == 1


def test_logs_hold_no_record_value(capsys: pytest.CaptureFixture[str]) -> None:
    source = FakeSource([item("C1", country_code="Acme-land"), item("C2")])

    run(source, FakeTarget(), InMemoryStateStore(Clock()))

    output = capsys.readouterr().out
    assert json.loads(output)["status"] == "partial" and "Acme" not in output
