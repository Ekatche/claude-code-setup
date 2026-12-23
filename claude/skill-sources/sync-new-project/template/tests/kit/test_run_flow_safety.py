"""Runs that must lose nothing: kills, `--since`, first runs and reports of rejections."""

import json
from collections.abc import Sequence
from datetime import timedelta

import pytest

from kit.contracts.models import Flow, MappingFile, Source
from kit.errors import RunAborted
from kit.mapping.engine import MappedRecord
from kit.runner.ports import RejectedItem, SourceItem, WriteOutcome
from kit.runner.run import run_flow
from kit.state.memory import InMemoryStateStore
from tests.kit.fakes import FLOW, MAPPING, NOW, Clock, FakeSource, FakeTarget, item

CREATING = MappingFile.model_validate(
    {**MAPPING.model_dump(), "write_back": {"erp": "customer_code"}}
)
WINDOWED = FLOW.model_copy(update={"source": Source(transport="hubspot")})


class KilledTarget(FakeTarget):
    """`FakeTarget` killed while it creates its eighth record."""

    armed = True
    created = 0

    def _outcome(self, record: MappedRecord) -> WriteOutcome:
        if record.key is None:
            if self.armed and self.created == 7:
                raise KeyboardInterrupt
            self.created += 1
        return super()._outcome(record)


def new_records(count: int) -> list[SourceItem | RejectedItem]:
    return [item("", f"new#{n}", company_name=f"N{n}") for n in range(count)]


def test_a_kill_during_creations_keeps_the_earlier_ids_and_duplicates_none() -> None:
    source, target = FakeSource(new_records(10)), KilledTarget()
    state = InMemoryStateStore(Clock())

    with pytest.raises(KeyboardInterrupt):
        run_flow(FLOW, CREATING, source, target, state, write_mode="apply", now=NOW)

    assert [ref for ref, _ in source.write_backs] == [f"new#{n}" for n in range(7)]
    target.armed = False
    run_flow(FLOW, CREATING, source, target, state, write_mode="apply", now=NOW)
    assert target.created == 10


def test_creations_are_sent_one_by_one_and_updates_stay_batched() -> None:
    source = FakeSource([item("C1"), *new_records(2), item("C2")])
    target = FakeTarget()

    run_flow(
        FLOW, CREATING, source, target, InMemoryStateStore(Clock()), write_mode="apply", now=NOW
    )

    assert [[record.key for record in batch] for batch in target.writes] == [
        ["C1", "C2"],
        [None],
        [None],
    ]


@pytest.mark.parametrize(("since_hours", "cursor_hours"), [(2, 4), (4, 0), (5, 0)])
def test_the_cursor_only_moves_when_the_window_reaches_back_to_it(
    since_hours: int, cursor_hours: int
) -> None:
    state = InMemoryStateStore(Clock())
    state.set_cursor(FLOW.id, NOW - timedelta(hours=4))

    run_flow(
        FLOW,
        MAPPING,
        FakeSource([]),
        FakeTarget(),
        state,
        write_mode="apply",
        now=NOW,
        since_override=NOW - timedelta(hours=since_hours),
    )

    assert state.get_cursor(FLOW.id) == NOW - timedelta(hours=cursor_hours)


def test_a_first_applied_run_of_a_time_window_reads_and_writes_nothing() -> None:
    source, target = FakeSource([item("C1")]), FakeTarget()
    state = InMemoryStateStore(Clock())
    state.save_write_back(WINDOWED.id, "old#1", "7")

    with pytest.raises(RunAborted, match="cursor_missing"):
        run_flow(WINDOWED, MAPPING, source, target, state, write_mode="apply", now=NOW)

    assert source.reads == [] and source.write_backs == [] and target.writes == []
    assert state.get_cursor(WINDOWED.id) is None


def test_a_first_dry_run_of_a_time_window_previews_the_last_window() -> None:
    source = FakeSource([])

    run_flow(
        WINDOWED,
        MAPPING,
        source,
        FakeTarget(),
        InMemoryStateStore(Clock()),
        write_mode="dry_run",
        now=NOW,
    )

    assert source.reads == [(NOW - timedelta(seconds=WINDOWED.window.max_seconds), NOW)]


def test_an_explicit_since_starts_a_time_window_flow() -> None:
    state = InMemoryStateStore(Clock())

    run_flow(
        WINDOWED,
        MAPPING,
        FakeSource([]),
        FakeTarget(),
        state,
        write_mode="apply",
        now=NOW,
        since_override=NOW - timedelta(days=1),
    )

    assert state.get_cursor(WINDOWED.id) == NOW


def rejected_by_reason(output: str) -> dict[str, int]:
    logs = [json.loads(line) for line in output.splitlines()]
    [report] = [log for log in logs if log["event"] == "flow_run"]
    return {entry["reason"]: entry["count"] for entry in report["rejected_by_reason"]}


def test_the_report_counts_every_rejection_by_reason(
    capsys: pytest.CaptureFixture[str],
) -> None:
    items: Sequence[SourceItem | RejectedItem] = [
        item("C1", "a#1"),
        item("C1", "a#2"),
        item("C2", "a#3", country_code="XX"),
        item("C3", "a#4", country_code="XX"),
        item("C4", "a#5"),
    ]
    target = FakeTarget(errors={"C4": "missing_key"})

    run_flow(
        FLOW,
        MAPPING,
        FakeSource(list(items)),
        target,
        InMemoryStateStore(Clock()),
        write_mode="apply",
        now=NOW,
    )

    assert rejected_by_reason(capsys.readouterr().out) == {
        "duplicate_key_in_batch": 1,
        "unmapped_value": 2,
        "missing_key": 1,
    }


def test_an_aborted_run_reports_its_reasons(capsys: pytest.CaptureFixture[str]) -> None:
    flow: Flow = FLOW.model_copy(update={"abort": FLOW.abort.model_copy(update={"consecutive": 2})})
    source = FakeSource([RejectedItem("a#1", "bad_line"), RejectedItem("a#2", "bad_line")])

    with pytest.raises(RunAborted):
        run_flow(
            flow,
            MAPPING,
            source,
            FakeTarget(),
            InMemoryStateStore(Clock()),
            write_mode="apply",
            now=NOW,
        )

    assert rejected_by_reason(capsys.readouterr().out) == {"bad_line": 2}


class NoIdTarget(FakeTarget):
    """`FakeTarget` that creates records without telling their id."""

    def _outcome(self, record: MappedRecord) -> WriteOutcome:
        return WriteOutcome(record.key, None, True, None)


def test_a_record_created_without_id_is_not_created_again_once_edited() -> None:
    source, target = FakeSource(new_records(1)), NoIdTarget()
    state = InMemoryStateStore(Clock())
    run_flow(FLOW, CREATING, source, target, state, write_mode="apply", now=NOW)
    source.items = [item("", "new#0", company_name="Edited")]

    again = run_flow(FLOW, CREATING, source, target, state, write_mode="apply", now=NOW)

    assert len(target.writes) == 1 and again.skipped_unchanged == 1
    assert [letter.reason for letter in state.list_dead_letters(FLOW.id)] == ["missing_target_id"]


def test_run_flow_refuses_a_start_in_the_future() -> None:
    source, state = FakeSource([]), InMemoryStateStore(Clock())

    with pytest.raises(ValueError, match="future"):
        run_flow(
            FLOW,
            MAPPING,
            source,
            FakeTarget(),
            state,
            write_mode="apply",
            now=NOW,
            since_override=NOW + timedelta(seconds=1),
        )

    assert source.reads == [] and state.get_cursor(FLOW.id) is None
