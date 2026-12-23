"""One run of one flow: writes, dry run, row rejections, hashes."""

import json
from collections.abc import Iterator
from datetime import datetime, timedelta

import pytest

from kit.contracts.models import Flow, MappingFile, Window
from kit.runner.ports import RejectedItem, SourceItem
from kit.runner.run import run_flow
from kit.runner.write_mode import WriteMode
from kit.state.memory import InMemoryStateStore
from kit.state.port import RunSummary
from tests.kit.fakes import FLOW, MAPPING, NOW, Clock, FakeSource, FakeTarget, item


def run(
    source: FakeSource,
    target: FakeTarget,
    state: InMemoryStateStore,
    *,
    write_mode: WriteMode = "apply",
    flow: Flow = FLOW,
    mapping: MappingFile = MAPPING,
    since_override: datetime | None = None,
) -> RunSummary:
    return run_flow(
        flow,
        mapping,
        source,
        target,
        state,
        write_mode=write_mode,
        now=NOW,
        since_override=since_override,
    )


def reasons(state: InMemoryStateStore) -> list[str]:
    return [letter.reason for letter in state.list_dead_letters(FLOW.id)]


def test_dry_run_writes_nothing_and_moves_nothing() -> None:
    source, target = FakeSource([item("C1"), item("C2")]), FakeTarget()
    state = InMemoryStateStore(Clock())

    summary = run(source, target, state, write_mode="dry_run")

    assert target.writes == [] and state.get_cursor(FLOW.id) is None
    assert summary.written == 2 and summary.dry_run and summary.status == "success"
    assert source.commits == []
    assert state.last_hash("companies:customer:erp", "C1") is None
    assert state.last_run(FLOW.id) == summary


def test_apply_writes_saves_hashes_and_moves_the_cursor() -> None:
    source, target = FakeSource([item("C1"), item("C2")]), FakeTarget()
    state = InMemoryStateStore(Clock())

    summary = run(source, target, state)

    assert [record.key for record in target.writes[0]] == ["C1", "C2"]
    assert (summary.status, summary.read, summary.written) == ("success", 2, 2)
    assert state.last_hash("companies:customer:erp", "C1") is not None
    assert state.get_cursor(FLOW.id) == NOW and source.commits == [True]
    assert state.last_run(FLOW.id) == summary


def test_second_identical_run_skips_everything() -> None:
    source, target = FakeSource([item("C1"), item("C2")]), FakeTarget()
    state = InMemoryStateStore(Clock())
    run(source, target, state)

    second = run(source, target, state)

    assert second.written == 0 and second.skipped_unchanged == 2 and len(target.writes) == 1


def test_the_window_overlaps_the_cursor() -> None:
    source, state = FakeSource([]), InMemoryStateStore(Clock())
    run(source, FakeTarget(), state)
    state.set_cursor(FLOW.id, NOW - timedelta(seconds=60))
    run(source, FakeTarget(), state)
    run(source, FakeTarget(), state, since_override=NOW - timedelta(days=30))

    assert source.reads == [
        (None, NOW),
        (NOW - timedelta(seconds=360), NOW),
        (NOW - timedelta(days=30), NOW),
    ]


def test_an_old_cursor_is_caught_up_window_by_window_without_skipping(
    capsys: pytest.CaptureFixture[str],
) -> None:
    changed_at = {"C1": NOW - timedelta(seconds=6000), "C2": NOW - timedelta(seconds=100)}

    class WindowedSource(FakeSource):
        def read(
            self, since: datetime | None, until: datetime
        ) -> Iterator[SourceItem | RejectedItem]:
            self.reads.append((since, until))
            for code, moment in changed_at.items():
                if since is not None and since <= moment <= until:
                    yield item(code)

    flow = FLOW.model_copy(update={"window": Window(overlap_seconds=0, max_seconds=3600)})
    source, target, state = WindowedSource([]), FakeTarget(), InMemoryStateStore(Clock())
    state.set_cursor(FLOW.id, NOW - timedelta(seconds=7200))

    run(source, target, state, flow=flow)
    first_cursor = state.get_cursor(FLOW.id)
    logs = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    run(source, target, state, flow=flow)

    middle = NOW - timedelta(seconds=3600)
    assert first_cursor == middle and state.get_cursor(FLOW.id) == NOW
    assert source.reads == [(NOW - timedelta(seconds=7200), middle), (middle, NOW)]
    assert [record.key for batch in target.writes for record in batch] == ["C1", "C2"]
    [capped] = [log for log in logs if log["event"] == "window_capped"]
    assert (capped["flow_id"], capped["until"]) == (FLOW.id, middle.isoformat())


def test_rejected_row_becomes_a_dead_letter_and_the_rest_is_written() -> None:
    source = FakeSource(
        [item("C1", country_code="XX"), RejectedItem("bad.csv#3", "bad_line"), item("C2")]
    )
    state = InMemoryStateStore(Clock())

    summary = run(source, FakeTarget(), state)

    assert summary.status == "partial" and (summary.written, summary.rejected) == (1, 2)
    assert reasons(state) == ["unmapped_value", "bad_line"]
    assert [d.key for d in state.list_dead_letters(FLOW.id)] == ["C1", None]
    assert [d.source_ref for d in state.list_dead_letters(FLOW.id)] == [
        "customers.csv#C1",
        "bad.csv#3",
    ]
    assert state.get_cursor(FLOW.id) == NOW


def test_duplicate_key_in_one_run_rejects_the_later_row() -> None:
    source = FakeSource([item("C1", "a#1"), item(" C1 ", "a#2", company_name="Other")])
    target, state = FakeTarget(), InMemoryStateStore(Clock())

    summary = run(source, target, state)

    assert [record.values["name"] for record in target.writes[0]] == ["Acme C1"]
    assert summary.status == "partial"
    [letter] = state.list_dead_letters(FLOW.id)
    assert (letter.key, letter.reason, letter.source_ref) == (
        "C1",
        "duplicate_key_in_batch",
        "a#2",
    )


def test_if_empty_field_is_not_overwritten() -> None:
    source = FakeSource([item("C1"), item("C2")])
    target = FakeTarget(table={"C1": {"phone": "0999999999"}, "C2": {"phone": ""}})

    run(source, target, InMemoryStateStore(Clock()))

    first, second = target.writes[0]
    assert "phone" not in first.values and second.values["phone"] == "0100000000"
    assert target.lookups == [(["C1", "C2"], ["phone"])]


def test_an_empty_source_value_is_never_sent() -> None:
    target = FakeTarget()

    run(FakeSource([item("C1", country_code="")]), target, InMemoryStateStore(Clock()))

    assert "country" not in target.writes[0][0].values


def test_target_error_on_one_row_is_a_dead_letter_not_a_crash() -> None:
    source = FakeSource([item("C1"), item("C2")])
    target, state = FakeTarget(errors={"C1": "invalid_property"}), InMemoryStateStore(Clock())

    summary = run(source, target, state)

    assert summary.status == "partial" and (summary.written, summary.rejected) == (1, 1)
    assert [(d.key, d.reason) for d in state.list_dead_letters(FLOW.id)] == [
        ("C1", "invalid_property")
    ]
    assert state.last_hash("companies:customer:erp", "C1") is None
    assert state.last_hash("companies:customer:erp", "C2") is not None
    assert state.get_cursor(FLOW.id) == NOW


def test_created_record_id_is_written_back_to_the_source() -> None:
    mapping = MappingFile.model_validate(
        {**MAPPING.model_dump(), "write_back": {"erp": "hubspot_id"}}
    )
    source = FakeSource([item("C1"), item("C2")])

    run(source, FakeTarget(table={"C2": {}}), InMemoryStateStore(Clock()), mapping=mapping)

    assert source.write_backs == [("customers.csv#C1", "id-C1")]


def test_record_without_key_is_created_and_written_back_by_ref() -> None:
    mapping = MappingFile.model_validate(
        {**MAPPING.model_dump(), "write_back": {"erp": "customer_code"}}
    )
    source = FakeSource([item("", "new#1", company_name="A"), item("", "new#2", company_name="B")])
    target, state = FakeTarget(), InMemoryStateStore(Clock())

    summary = run(source, target, state, mapping=mapping)
    again = run(source, target, state, mapping=mapping)

    assert summary.written == 2 and again.skipped_unchanged == 2
    assert [[record.key for record in batch] for batch in target.writes] == [[None], [None]]
    assert "erp_customer_id" not in target.writes[0][0].values
    assert source.write_backs == [("new#1", "id-new-0"), ("new#2", "id-new-1")]


def test_repeated_dry_runs_do_not_duplicate_dead_letters() -> None:
    source = FakeSource([item("C1", country_code="XX")])
    state = InMemoryStateStore(Clock())

    run(source, FakeTarget(), state, write_mode="dry_run")
    run(source, FakeTarget(), state, write_mode="dry_run")

    assert reasons(state) == ["unmapped_value"]


def test_two_flows_of_one_direction_on_one_object_share_hashes() -> None:
    other = FLOW.model_copy(update={"id": "erp-companies-nightly"})
    target, state = FakeTarget(), InMemoryStateStore(Clock())
    run(FakeSource([item("C1")]), target, state)

    summary = run(FakeSource([item("C1")]), target, state, flow=other)

    assert summary.skipped_unchanged == 1 and len(target.writes) == 1


def test_dead_letters_never_hold_record_values() -> None:
    source = FakeSource(
        [item("C1", "a#1", country_code="Acme"), item("C2", "a#2"), item("C2", "a#3")]
    )
    state = InMemoryStateStore(Clock())

    run(source, FakeTarget(errors={"C2": "conflict"}), state)

    letters = state.list_dead_letters(FLOW.id)
    assert len(letters) == 3 and all("Acme" not in repr(letter) for letter in letters)
