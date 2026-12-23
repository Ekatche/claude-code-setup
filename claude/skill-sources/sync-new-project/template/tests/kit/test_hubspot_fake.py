"""In-memory HubSpot."""

from datetime import UTC, datetime, timedelta

import pytest

from kit.errors import HubSpotError
from kit.hubspot.fake import FakeHubSpot
from kit.hubspot.port import HubSpotPort, HubSpotRecord, UpsertInput

WINDOW = (datetime(2000, 1, 1, tzinfo=UTC), datetime.now(UTC) + timedelta(days=1))


def seeded() -> tuple[FakeHubSpot, str]:
    fake = FakeHubSpot()
    [outcome] = fake.batch_upsert(
        "companies", "acme_customer_id", [UpsertInput("A", {"name": "Acme", "city": "Lyon"})]
    )
    assert outcome.hubspot_id is not None
    return fake, outcome.hubspot_id


def test_the_fake_is_a_hubspot_port() -> None:
    port: HubSpotPort = FakeHubSpot(account=7)
    assert port.account_id() == 7


def test_upsert_creates_then_updates() -> None:
    fake, hubspot_id = seeded()
    [outcome] = fake.batch_upsert(
        "companies", "acme_customer_id", [UpsertInput("A", {"name": "New", "city": None})]
    )
    assert (outcome.hubspot_id, outcome.created, outcome.error) == (hubspot_id, False, None)
    assert fake.records["companies"]["A"].properties == {
        "acme_customer_id": "A",
        "name": "New",
        "city": "Lyon",
    }


def test_an_empty_string_clears_a_property() -> None:
    fake, hubspot_id = seeded()
    fake.update("companies", hubspot_id, {"city": ""})
    assert fake.records["companies"]["A"].properties["city"] is None


def test_upsert_flags_a_creation() -> None:
    [outcome] = FakeHubSpot().batch_upsert("companies", "k", [UpsertInput("A", {})])
    assert outcome.created


def test_read_returns_only_the_requested_properties() -> None:
    fake, _ = seeded()
    found = fake.batch_read_by_key("companies", "acme_customer_id", ["A", "Z"], ["name", "phone"])
    assert found == {"A": {"name": "Acme", "phone": None}}


def test_update_and_reads_by_record_id_use_the_same_store() -> None:
    fake, hubspot_id = seeded()
    fake.update("companies", hubspot_id, {"name": "Renamed"})
    assert fake.batch_read_by_key("companies", None, [hubspot_id], ["name"]) == {
        hubspot_id: {"name": "Renamed"}
    }


def test_a_merged_record_id_resolves_to_the_remaining_record() -> None:
    fake = FakeHubSpot()
    fake.records["companies"] = {
        "A": HubSpotRecord("30", {"name": "Kept"}, datetime.now(UTC), ("10",))
    }
    assert fake.batch_read_by_key("companies", None, ["10"], ["name"]) == {"10": {"name": "Kept"}}
    fake.update("companies", "10", {"name": "Still"})
    assert fake.records["companies"]["A"].properties["name"] == "Still"


def test_update_of_an_unknown_id_is_an_error() -> None:
    with pytest.raises(HubSpotError) as error:
        FakeHubSpot().update("companies", "404", {"name": "x"})
    assert (error.value.status, error.value.category) == (404, "object_not_found")


def test_a_duplicate_key_in_one_call_is_refused_and_writes_nothing() -> None:
    fake = FakeHubSpot()
    with pytest.raises(HubSpotError) as error:
        fake.batch_upsert("companies", "k", [UpsertInput("A", {}), UpsertInput("A", {})])
    assert error.value.category == "duplicate_in_batch"
    assert fake.records == {}


def test_search_returns_the_window_in_record_id_order() -> None:
    fake, first = seeded()
    fake.batch_upsert("companies", "acme_customer_id", [UpsertInput("B", {"name": "Beta"})])
    fake.update("companies", first, {"name": "Later"})
    found = list(fake.search_modified_since("companies", *WINDOW, ["name"]))
    assert [r.properties for r in found] == [{"name": "Later"}, {"name": "Beta"}]
    newest = fake.records["companies"]["A"].modified_at
    assert list(fake.search_modified_since("companies", WINDOW[0], newest, ["name"])) == found[1:]


def test_the_fake_ignores_the_case_of_an_email_key() -> None:
    fake = FakeHubSpot()
    both = [UpsertInput("Ann@a.test", {}), UpsertInput("ann@a.test", {})]
    with pytest.raises(HubSpotError) as error:
        fake.batch_upsert("contacts", "email", both)
    assert error.value.category == "duplicate_in_batch"
    fake.batch_upsert("contacts", "email", [UpsertInput("ann@a.test", {"firstname": "Ann"})])
    assert fake.batch_read_by_key("contacts", "email", ["ANN@a.test"], ["firstname"]) == {
        "ANN@a.test": {"firstname": "Ann"}
    }
