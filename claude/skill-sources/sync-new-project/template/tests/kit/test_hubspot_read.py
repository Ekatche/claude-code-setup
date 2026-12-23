"""HubSpot client: batch read."""

import json

import httpx
import pytest

from kit.errors import HubSpotError
from tests.kit.hubspot_support import (
    Handler,
    batch,
    body_of,
    make,
    record,
)


def test_read_by_property_chunks_by_100_and_keys_by_the_requested_value() -> None:
    sizes: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = body_of(request)
        assert request.url.path == "/crm/objects/2026-09/companies/batch/read"
        assert body["idProperty"] == "acme_customer_id"
        assert {"name", "city", "acme_customer_id", "hs_merged_object_ids"} <= set(
            body["properties"]
        )
        sizes.append(len(body["inputs"]))
        return batch(
            [
                record(f"9{item['id']}", acme_customer_id=item["id"], name="N", other="x")
                for item in body["inputs"]
                if item["id"] != "7"
            ]
        )

    keys = [str(n) for n in range(150)]
    found = make(handler).batch_read_by_key("companies", "acme_customer_id", keys, ["name", "city"])
    assert sizes == [100, 50]
    assert "7" not in found and len(found) == 149
    assert found["3"] == {"name": "N", "city": None}


def test_read_by_id_reports_a_merged_record(capsys: pytest.CaptureFixture[str]) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert "idProperty" not in body_of(request)
        merged = record("30", name="secret-value", hs_merged_object_ids="10;20")
        missing = {"category": "OBJECT_NOT_FOUND", "context": {"ids": ["40"]}}
        return batch([merged], 207, numErrors=1, errors=[missing])

    found = make(handler).batch_read_by_key("companies", None, ["20", "40"], ["name"])
    assert found == {"20": {"name": "secret-value"}}
    out = capsys.readouterr().out
    line = next(json.loads(text) for text in out.splitlines() if "hubspot_record_merged" in text)
    assert (line["requested_id"], line["hubspot_id"]) == ("20", "30")
    assert "secret-value" not in out


def test_a_read_error_other_than_not_found_fails_the_read() -> None:
    error = {"category": "VALIDATION_ERROR", "message": "secret-value"}
    client = make(lambda request: batch([], 207, numErrors=1, errors=[error]))
    with pytest.raises(HubSpotError) as raised:
        client.batch_read_by_key("companies", None, ["1"], [])
    assert raised.value.category == "validation_error"


def contacts(secondary: dict[str, str], known: list[str]) -> tuple[list[list[str]], Handler]:
    """Answer a read by email; a secondary address comes back under the primary one."""
    requests: list[list[str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked = [item["id"] for item in body_of(request)["inputs"]]
        requests.append(asked)
        return batch(
            [
                record(f"id-{key}", email=secondary.get(key, key), firstname=key)
                for key in asked
                if key in known or key in secondary
            ]
        )

    return requests, handler


def test_a_secondary_email_is_read_again_alone_and_answers_its_key() -> None:
    requests, handler = contacts({"old@a.test": "new@a.test"}, ["ann@a.test", "bob@a.test"])
    keys = ["ann@a.test", "old@a.test", "bob@a.test"]
    found = make(handler).batch_read_by_key("contacts", "email", keys, ["firstname"])
    assert found == {key: {"firstname": key} for key in keys}
    assert requests == [keys, ["old@a.test"]]


def test_only_the_unmatched_keys_are_read_again_and_an_empty_answer_is_absent() -> None:
    requests, handler = contacts({"old@a.test": "new@a.test"}, ["ann@a.test"])
    keys = ["ann@a.test", "old@a.test", "none@a.test"]
    found = make(handler).batch_read_by_key("contacts", "email", keys, [])
    assert sorted(found) == ["ann@a.test", "old@a.test"]
    assert requests == [keys, ["old@a.test"], ["none@a.test"]]


def test_two_results_for_a_single_key_fail_the_read() -> None:
    client = make(lambda request: batch([record("98"), record("99")]))
    with pytest.raises(HubSpotError) as error:
        client.batch_read_by_key("companies", None, ["1"], [])
    assert error.value.category == "unmatched_result"
