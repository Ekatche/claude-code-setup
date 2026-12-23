"""`HubSpotTarget` and `HubSpotSource` over the in-memory HubSpot."""

import json
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

import pytest

from kit.contracts.models import MappingFile, TargetValues
from kit.errors import HubSpotError, RowRejected, TransportError, WriteNotAllowed
from kit.hubspot.fake import FakeHubSpot
from kit.hubspot.port import HubSpotRecord
from kit.mapping.engine import MappedRecord
from kit.runner.adapters import HubSpotSource, HubSpotTarget
from kit.runner.ports import RejectedItem, SourceItem, WriteOutcome

ACCOUNT = 42
BOTH = frozenset({"create", "update"})
MAPPING = MappingFile.model_validate(
    {
        "version": 1,
        "flow": "deals",
        "object": {"hubspot": "deals", "erp": "order"},
        "key": {"hubspot": "order_id", "erp": "number"},
        "write_back": {"hubspot": "order_id"},
        "fields": [
            {"hubspot": "dealname", "erp": "label", "owner": "hubspot"},
            {"hubspot": "note", "erp": "note", "owner": "erp"},
        ],
    }
)


def record(key: str | None, name: str = "Alpha") -> MappedRecord:
    return MappedRecord(key, {"order_id": key, "dealname": name}, frozenset())


def target(fake: FakeHubSpot, expected: int = ACCOUNT) -> HubSpotTarget:
    return HubSpotTarget(fake, MAPPING, expected_account=expected)


def stored(fake: FakeHubSpot, hubspot_id: str, **extra: object) -> None:
    fields: dict[str, str | None] = {"dealname": "Alpha", "order_id": None, "other": "x"}
    merged = extra.get("merged_from", ())
    assert isinstance(merged, tuple)
    fake.records.setdefault("deals", {})[hubspot_id] = HubSpotRecord(
        hubspot_id, fields, datetime.now(UTC) - timedelta(hours=1), merged
    )


class Refusing(FakeHubSpot):
    """Fail every update with one error."""

    def __init__(self, error: Exception) -> None:
        super().__init__(ACCOUNT)
        self.error = error

    def update(self, object_type: str, hubspot_id: str, values: TargetValues) -> None:
        raise self.error


def test_another_account_is_never_written() -> None:
    fake = FakeHubSpot(ACCOUNT)

    with pytest.raises(WriteNotAllowed):
        target(fake, expected=1).write([record("A1")], BOTH)
    with pytest.raises(WriteNotAllowed):
        HubSpotSource(fake, MAPPING, expected_account=1).write_back("deals:1", "9")

    assert fake.records == {}


def test_write_creates_then_updates() -> None:
    fake = FakeHubSpot(ACCOUNT)
    adapter = target(fake)

    first = adapter.write([record("A1")], BOTH)
    second = adapter.write([record("A1", "Beta")], BOTH)

    assert first == [WriteOutcome("A1", "1", True, None)]
    assert second == [WriteOutcome("A1", "1", False, None)]
    assert fake.records["deals"]["A1"].properties["dealname"] == "Beta"


@pytest.mark.parametrize(
    ("operation", "kept", "refused"), [("update", "A1", "B2"), ("create", "B2", "A1")]
)
def test_a_forbidden_operation_writes_nothing(operation: str, kept: str, refused: str) -> None:
    fake = FakeHubSpot(ACCOUNT)
    target(fake).write([record("A1")], BOTH)

    outcomes = target(fake).write(
        [record("A1", "New"), record("B2", "New")], frozenset({operation})
    )

    by_key = {outcome.key: outcome for outcome in outcomes}
    assert [outcome.key for outcome in outcomes] == ["A1", "B2"]
    assert by_key[kept].error is None
    assert by_key[refused] == WriteOutcome(refused, None, False, "operation_not_allowed")
    assert ("B2" in fake.records["deals"]) is (operation == "create")
    assert fake.records["deals"]["A1"].properties["dealname"] == (
        "New" if operation == "update" else "Alpha"
    )


def test_a_record_without_key_is_refused_and_the_others_are_written() -> None:
    fake = FakeHubSpot(ACCOUNT)

    outcomes = target(fake).write([record(None), record("A1")], BOTH)

    assert [outcome.error for outcome in outcomes] == ["missing_key", None]


def test_keys_hubspot_holds_as_one_do_not_fail_the_batch() -> None:
    mapping = MAPPING.model_copy(
        update={"key": MAPPING.key.model_copy(update={"hubspot": "email"})}
    )
    adapter = HubSpotTarget(FakeHubSpot(ACCOUNT), mapping, expected_account=ACCOUNT)
    records = [
        MappedRecord(key, {"email": key}, frozenset()) for key in ("a@example.com", "A@example.com")
    ]

    outcomes = adapter.write(records, BOTH)

    assert [outcome.error for outcome in outcomes] == [None, "duplicate_key_in_batch"]


def test_existing_is_keyed_by_the_keys_given() -> None:
    fake = FakeHubSpot(ACCOUNT)
    target(fake).write([record("A1")], BOTH)

    assert target(fake).existing(["A1", "B2"], ["dealname"]) == {"A1": {"dealname": "Alpha"}}


def test_the_source_reads_the_properties_of_the_hubspot_side() -> None:
    fake = FakeHubSpot(ACCOUNT)
    stored(fake, "7")
    source = HubSpotSource(fake, MAPPING, expected_account=ACCOUNT)

    items = list(source.read(None, datetime.now(UTC)))

    assert items == [SourceItem("deals:7", {"order_id": None, "dealname": "Alpha"})]
    assert list(source.read(datetime.now(UTC) - timedelta(minutes=1), datetime.now(UTC))) == []
    source.commit(success=True)


def test_a_merged_record_is_logged_with_ids_only(capsys: pytest.CaptureFixture[str]) -> None:
    fake = FakeHubSpot(ACCOUNT)
    stored(fake, "7", merged_from=("5",))

    items = list(
        HubSpotSource(fake, MAPPING, expected_account=ACCOUNT).read(None, datetime.now(UTC))
    )

    logged = json.loads(capsys.readouterr().out)
    assert len(items) == 1
    assert logged["event"] == "merged_record_seen"
    assert (logged["object"], logged["hubspot_id"], logged["merged_from"]) == ("deals", "7", ["5"])
    assert "Alpha" not in json.dumps(logged)


def test_read_refs_reads_by_id_and_reports_the_missing_ones() -> None:
    fake = FakeHubSpot(ACCOUNT)
    stored(fake, "7")

    items = list(
        HubSpotSource(fake, MAPPING, expected_account=ACCOUNT).read_refs(["deals:8", "deals:7"])
    )

    assert items == [
        RejectedItem("deals:8", "source_gone"),
        SourceItem("deals:7", {"order_id": None, "dealname": "Alpha"}),
    ]


def test_write_back_sets_the_property_of_the_mapping() -> None:
    fake = FakeHubSpot(ACCOUNT)
    stored(fake, "7")

    HubSpotSource(fake, MAPPING, expected_account=ACCOUNT).write_back("deals:7", "ERP-1")

    assert fake.records["deals"]["7"].properties["order_id"] == "ERP-1"


def write_back(errors: Sequence[Exception]) -> None:
    for error in errors:
        source = HubSpotSource(Refusing(error), MAPPING, expected_account=ACCOUNT)
        source.write_back("deals:7", "ERP-1")


def test_a_408_during_write_back_is_an_outage() -> None:
    with pytest.raises(HubSpotError):
        write_back([HubSpotError(408, "http_408")])


def test_a_refused_write_back_is_a_row_error() -> None:
    with pytest.raises(RowRejected) as raised:
        write_back([HubSpotError(400, "validation_error")])

    assert raised.value.reason == "write_back_refused"


@pytest.mark.parametrize("error", [HubSpotError(401, "auth"), TransportError("down", status=503)])
def test_an_outage_during_write_back_propagates(error: Exception) -> None:
    with pytest.raises(type(error)) as raised:
        write_back([error])

    assert raised.value is error


def test_another_account_is_never_read() -> None:
    fake = FakeHubSpot(ACCOUNT)
    stored(fake, "7")
    source = HubSpotSource(fake, MAPPING, expected_account=1)

    with pytest.raises(WriteNotAllowed):
        next(source.read(None, datetime.now(UTC)))
    with pytest.raises(WriteNotAllowed):
        next(source.read_refs(["deals:7"]))
