"""Ids of created records written back to the source, across failures and reruns."""

import json
from collections.abc import Sequence
from dataclasses import dataclass

import pytest

from kit.contracts.models import AbortPolicy, Flow, MappingFile
from kit.errors import PartialWrite, RowRejected, TransportError
from kit.mapping.engine import MappedRecord
from kit.runner.ports import SourceItem, WriteOutcome
from kit.runner.run import run_flow
from kit.runner.write_mode import WriteMode
from kit.state.memory import InMemoryStateStore
from kit.state.port import RunSummary
from tests.kit.fakes import FLOW, MAPPING, NOW, Clock, FakeSource, FakeTarget, item

WRITE_BACK = MappingFile.model_validate(
    {**MAPPING.model_dump(), "write_back": {"erp": "customer_code"}}
)


@dataclass
class StoringSource(FakeSource):
    """Source that keeps the id written back in the key field, unless it fails."""

    failure: Exception | None = None

    def write_back(self, ref: str, target_id: str) -> None:
        if self.failure is not None and ref == "new#1":
            raise self.failure
        super().write_back(ref, target_id)
        self.items = [
            SourceItem(ref, {**entry.row, "customer_code": target_id})
            if isinstance(entry, SourceItem) and entry.ref == ref
            else entry
            for entry in self.items
        ]

    def rename(self, ref: str, name: str) -> None:
        self.items = [
            SourceItem(ref, {**entry.row, "company_name": name})
            if isinstance(entry, SourceItem) and entry.ref == ref
            else entry
            for entry in self.items
        ]


def keyless_source(failure: Exception | None) -> StoringSource:
    items = [item("", "new#1", company_name="A"), item("", "new#2", company_name="B")]
    return StoringSource(list(items), failure=failure)


def run(
    source: FakeSource,
    target: FakeTarget,
    state: InMemoryStateStore,
    *,
    write_mode: WriteMode = "apply",
    flow: Flow = FLOW,
) -> RunSummary:
    return run_flow(flow, WRITE_BACK, source, target, state, write_mode=write_mode, now=NOW)


def keys_written(target: FakeTarget) -> list[str | None]:
    return [record.key for batch in target.writes for record in batch]


def test_a_failed_write_back_is_retried_and_nothing_is_created_twice() -> None:
    source, target = keyless_source(TransportError("unreachable")), FakeTarget()
    state = InMemoryStateStore(Clock())

    with pytest.raises(TransportError):
        run(source, target, state)
    pending = {"new#1": "id-new-0", "new#2": "id-new-1"}
    assert state.pending_write_backs(FLOW.id) == pending
    with pytest.raises(TransportError):
        run(source, target, state)
    assert state.pending_write_backs(FLOW.id) == pending

    source.failure = None
    run(source, target, state)
    source.rename("new#1", "A renamed")
    run(source, target, state)

    assert state.pending_write_backs(FLOW.id) == {}
    assert source.write_backs == [("new#1", "id-new-0"), ("new#2", "id-new-1")]
    assert keys_written(target)[:2] == [None, None]
    assert None not in keys_written(target)[2:]
    assert sorted(target.table) == ["id-new-0", "id-new-1"]


def test_a_refused_write_back_keeps_the_entry_and_blocks_a_second_create(
    capsys: pytest.CaptureFixture[str],
) -> None:
    source, target = keyless_source(RowRejected("record_locked", "locked")), FakeTarget()
    state = InMemoryStateStore(Clock())

    first = run(source, target, state)
    source.rename("new#1", "A renamed")
    capsys.readouterr()
    second = run(source, target, state)

    assert (first.status, first.written, first.rejected) == ("partial", 2, 1)
    assert source.write_backs == [("new#2", "id-new-1")]
    assert state.pending_write_backs(FLOW.id) == {"new#1": "id-new-0"}
    assert [(d.reason, d.source_ref) for d in state.list_dead_letters(FLOW.id)] == [
        ("record_locked", "new#1")
    ]
    assert keys_written(target).count(None) == 2
    assert (second.status, second.skipped_unchanged, second.rejected) == ("partial", 1, 1)
    logs = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [log["source_ref"] for log in logs if log["event"] == "write_back_pending"] == ["new#1"]


def test_refused_write_backs_do_not_count_toward_the_abort_ratio() -> None:
    flow = FLOW.model_copy(update={"abort": AbortPolicy(min_rows=1, reject_ratio=0.5)})
    state = InMemoryStateStore(Clock())
    state.save_write_back(FLOW.id, "new#1", "id-1")
    source = keyless_source(RowRejected("record_locked", "locked"))
    source.items = [item("C1")]

    summary = run(source, FakeTarget(), state, flow=flow)

    assert (summary.status, summary.written, summary.rejected) == ("partial", 1, 1)
    assert state.get_cursor(FLOW.id) == NOW


def test_a_dry_run_does_not_drain_pending_write_backs() -> None:
    state = InMemoryStateStore(Clock())
    state.save_write_back(FLOW.id, "new#1", "id-1")
    source = FakeSource([])

    run(source, FakeTarget(), state, write_mode="dry_run")

    assert source.write_backs == []
    assert state.pending_write_backs(FLOW.id) == {"new#1": "id-1"}


def test_a_create_without_target_id_is_a_dead_letter() -> None:
    class NamelessTarget(FakeTarget):
        def _outcome(self, record: MappedRecord) -> WriteOutcome:
            return WriteOutcome(record.key, None, True, None)

    source, state = FakeSource([item("C1")]), InMemoryStateStore(Clock())

    summary = run(source, NamelessTarget(), state)

    assert (summary.status, summary.written, summary.rejected) == ("partial", 1, 1)
    assert [(d.key, d.reason) for d in state.list_dead_letters(FLOW.id)] == [
        ("C1", "missing_target_id")
    ]
    assert source.write_backs == [] and state.pending_write_backs(FLOW.id) == {}
    assert state.last_hash("companies:customer:erp", "C1") is not None


class InterruptedTarget(FakeTarget):
    """Write the first record of its first batch, then fail."""

    def write(
        self, records: Sequence[MappedRecord], operations: frozenset[str]
    ) -> list[WriteOutcome]:
        if self.writes:
            return super().write(records, operations)
        done = super().write(records[:1], operations)
        raise PartialWrite(done, TransportError("down", status=503))


@pytest.mark.parametrize("key", ["", "C"])
def test_an_interrupted_batch_keeps_what_was_written(key: str) -> None:
    codes = [key and f"{key}{n}" for n in (1, 2)]
    source = FakeSource([item(code, f"new#{n}") for n, code in enumerate(codes, 1)])
    target, state = InterruptedTarget(), InMemoryStateStore(Clock())

    with pytest.raises(TransportError, match="down"):
        run(source, target, state)

    last = state.last_run(FLOW.id)
    assert last is not None
    assert (last.status, last.written) == ("failed", 1)
    assert state.get_cursor(FLOW.id) is None
    assert [ref for ref, _ in source.write_backs] == ["new#1"]
    assert state.pending_write_backs(FLOW.id) == {}

    assert run(source, target, state).status == "success"
    assert [len(batch) for batch in target.writes] == [1, 1]
    assert [ref for ref, _ in source.write_backs] == ["new#1", "new#2"]
