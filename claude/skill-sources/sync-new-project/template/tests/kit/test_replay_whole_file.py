"""A file refused as a whole is recovered once its cause is fixed."""

from datetime import UTC, datetime

import pytest

from kit.contracts.models import MappingFile
from kit.runner.adapters import CsvFileSource
from kit.runner.ports import RejectedItem
from kit.runner.replay import ReplayResult, replay_flow
from kit.runner.run import run_flow
from kit.transports.local import LocalFileTransport
from tests.kit.fakes import FLOW as RUNNER_FLOW
from tests.kit.fakes import FakeTarget
from tests.kit.test_adapters import FLOW, MAPPING, PARAMS, Inbox, inbox, rows

__all__ = ["inbox"]  # the fixture of the file source tests

LATIN = b"code;name\nC1;Caf\xe9\nC2;Beta\n"


def fixed(inbox: Inbox) -> CsvFileSource:
    """The source of the same inbox once the encoding of the flow is corrected."""
    return CsvFileSource(
        LocalFileTransport(inbox.root),
        PARAMS.model_copy(update={"encoding": "latin-1"}),
        inbox.state,
        flow_id=FLOW,
        mapping=MAPPING,
        now=lambda: datetime.now(UTC),
    )


def refused_run(inbox: Inbox, *names: str) -> str:
    """Refuse the files as a run does, and give the ref of the dead letter."""
    for name in names:
        inbox.drop(name, LATIN)
    [refusal] = inbox.read()
    inbox.source.commit(success=True)
    assert isinstance(refusal, RejectedItem) and refusal.reason == "undecodable_file"
    return refusal.ref


@pytest.mark.parametrize("names", [("companies_1.csv",), ("companies_1.csv", "companies_2.csv")])
def test_a_refused_file_dropped_again_after_the_fix_is_read(
    inbox: Inbox, names: tuple[str, ...]
) -> None:
    refused_run(inbox, *names)
    assert inbox.files("processed") == []
    inbox.drop("companies_again.csv", LATIN)

    assert rows(list(fixed(inbox).read(None, datetime.now(UTC)))) == ["C1", "C2"]


def test_replaying_a_refused_file_after_the_fix_reads_all_its_rows(inbox: Inbox) -> None:
    ref = refused_run(inbox, "companies_1.csv")
    flow = RUNNER_FLOW.model_copy(update={"id": FLOW})
    inbox.state.add_dead_letter(FLOW, None, "undecodable_file", ref)
    target = FakeTarget()

    result = replay_flow(
        flow,
        MAPPING,
        fixed(inbox),
        target,
        inbox.state,
        write_mode="apply",
        now=datetime.now(UTC),
    )

    assert [record.key for batch in target.writes for record in batch] == ["C1", "C2"]
    assert (result.summary.written, result.replayed, result.expired, result.pending) == (2, 1, 0, 0)


def test_a_replay_of_a_whole_file_is_not_aborted_by_its_bad_rows(inbox: Inbox) -> None:
    ref = refused_run(inbox, "companies_1.csv")
    inbox.state.add_dead_letter(FLOW, None, "undecodable_file", ref)
    target = FakeTarget(errors={})
    strict = MappingFile.model_validate(
        {
            **MAPPING.model_dump(),
            "fields": [{"hubspot": "name", "erp": "name", "owner": "erp", "map": {"Z": "z"}}],
        }
    )

    result = replay_flow(
        RUNNER_FLOW.model_copy(update={"id": FLOW}),
        strict,
        fixed(inbox),
        target,
        inbox.state,
        write_mode="apply",
        now=datetime.now(UTC),
    )

    assert (result.summary.rejected, result.replayed, result.pending) == (2, 1, 2)


FLOW_OF_FILES = RUNNER_FLOW.model_copy(update={"id": FLOW})
OLD = b"code;name\nC1;Old \xe9\nC2;Old\n"
NEW = b"code;name\nC1;New\nC2;New\n"


def run(inbox: Inbox, source: CsvFileSource, target: FakeTarget) -> None:
    run_flow(
        FLOW_OF_FILES,
        MAPPING,
        source,
        target,
        inbox.state,
        write_mode="apply",
        now=datetime.now(UTC),
    )


def replay(inbox: Inbox, target: FakeTarget) -> ReplayResult:
    return replay_flow(
        FLOW_OF_FILES,
        MAPPING,
        fixed(inbox),
        target,
        inbox.state,
        write_mode="apply",
        now=datetime.now(UTC),
    )


def names(target: FakeTarget) -> list[str | None]:
    return [record.values["name"] for batch in target.writes for record in batch]


def letters(inbox: Inbox) -> list[str]:
    return [letter.reason for letter in inbox.state.list_dead_letters(FLOW)]


def test_a_replay_never_writes_a_refused_file_over_a_newer_one(inbox: Inbox) -> None:
    target = FakeTarget()
    inbox.drop("companies_1.csv", OLD, age=7200)
    run(inbox, inbox.source, target)
    inbox.drop("companies_2.csv", NEW)
    run(inbox, fixed(inbox), target)

    result = replay(inbox, target)

    assert names(target) == ["New", "New"]
    assert (result.summary.status, result.replayed, result.pending) == ("partial", 0, 1)
    assert letters(inbox) == ["newer_file_processed"]

    inbox.drop("companies_1_again.csv", OLD)  # on purpose: the operator wants its values
    run(inbox, fixed(inbox), target)
    closing = replay(inbox, target)

    assert names(target)[2:] == ["Old é", "Old"]
    assert (closing.summary.written, closing.replayed, closing.pending) == (0, 1, 0)


def test_a_refused_file_processed_since_is_closed_without_being_written_again(
    inbox: Inbox,
) -> None:
    target = FakeTarget()
    inbox.drop("companies_1.csv", OLD, age=7200)
    run(inbox, inbox.source, target)
    inbox.drop("companies_1.csv", OLD, age=7200)
    run(inbox, fixed(inbox), target)
    inbox.drop("companies_2.csv", NEW)
    run(inbox, fixed(inbox), target)

    result = replay(inbox, target)

    assert names(target) == ["Old é", "Old", "New", "New"]
    assert (result.summary.status, result.summary.written) == ("success", 0)
    assert (result.replayed, result.pending) == (1, 0)


def test_replay_reads_one_refused_file_at_a_time_oldest_first(inbox: Inbox) -> None:
    target = FakeTarget()
    for name, data, age in (("day1", OLD, 7200), ("day2", NEW + b"C3;\xe9\n", 3600)):
        inbox.drop(f"companies_{name}.csv", data, age=age)
        run(inbox, inbox.source, target)

    first = replay(inbox, target)

    assert names(target) == ["Old é", "Old"]
    assert (first.replayed, first.pending) == (1, 1)
    assert letters(inbox) == ["undecodable_file"]

    second = replay(inbox, target)

    assert names(target)[2:] == ["New", "New", "é"]
    assert (second.replayed, second.pending) == (1, 0)


def current(target: FakeTarget) -> dict[str | None, str | None]:
    """The name each key ends with: writes the target refused do not count."""
    return {
        record.key: record.values["name"]
        for batch in target.writes
        for record in batch
        if record.key not in target.errors
    }


def archived_long_ago(inbox: Inbox) -> None:
    """Archive names have a one-second resolution: date what was processed before."""
    for path in (inbox.root / "processed").iterdir():
        path.rename(path.with_name(f"20000101T000000Z_{path.name.partition('_')[2]}"))


def test_a_row_refused_by_a_replay_never_overwrites_the_next_refused_file(inbox: Inbox) -> None:
    target = FakeTarget(errors={"C1": "conflict"})
    for name, data, age in (("day1", OLD, 7200), ("day2", NEW + b"C3;\xe9\n", 3600)):
        inbox.drop(f"companies_{name}.csv", data, age=age)
        run(inbox, inbox.source, target)
    replay(inbox, target)
    target.errors = {}

    second = replay(inbox, target)
    third = replay(inbox, target)

    assert current(target) == {"C1": "New", "C2": "New", "C3": "é"}
    assert (second.pending, third.pending, third.summary.written) == (0, 0, 0)


def test_an_older_row_letter_never_meets_a_refused_file_in_one_batch(inbox: Inbox) -> None:
    target = FakeTarget(errors={"C1": "conflict"})
    inbox.drop("companies_1.csv", b"code;name\nC1;Before\n", age=7200)
    run(inbox, inbox.source, target)
    archived_long_ago(inbox)
    inbox.drop("companies_2.csv", NEW + b"C3;\xe9\n")
    run(inbox, inbox.source, target)
    target.errors = {}

    result = replay(inbox, target)

    assert current(target) == {"C1": "New", "C2": "New", "C3": "é"}
    assert (result.summary.status, result.summary.rejected, result.pending) == ("success", 0, 0)


def test_a_blocked_refused_file_does_not_starve_row_letters(inbox: Inbox) -> None:
    target = FakeTarget(errors={"C1": "conflict"})
    inbox.drop("companies_1.csv", OLD, age=7200)
    run(inbox, inbox.source, target)
    inbox.drop("companies_2.csv", NEW)
    run(inbox, fixed(inbox), target)
    target.errors = {}

    result = replay(inbox, target)

    assert current(target) == {"C1": "New", "C2": "New"}
    assert (result.replayed, result.pending) == (1, 1)
    assert letters(inbox) == ["newer_file_processed"]
