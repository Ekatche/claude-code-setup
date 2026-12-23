"""A file refused as a whole is recovered once its cause is fixed."""

from datetime import UTC, datetime

import pytest

from kit.contracts.models import MappingFile
from kit.runner.adapters import CsvFileSource
from kit.runner.ports import RejectedItem
from kit.runner.replay import replay_flow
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
