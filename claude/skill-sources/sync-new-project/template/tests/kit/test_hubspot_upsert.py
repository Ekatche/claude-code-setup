"""HubSpot client: batch upsert."""

from typing import Any

import httpx
import pytest

from kit.errors import HubSpotError, PartialUpsert, TransportError
from kit.hubspot.client import HubSpotClient
from kit.hubspot.port import UpsertInput, UpsertOutcome
from tests.kit.hubspot_support import TOKEN, batch, body_of, make, record, refusal


def written(item: dict[str, Any], new: bool = True) -> dict[str, Any]:
    properties = {**item["properties"], item["idProperty"]: item["id"]}
    return {**record(f"id-{item['id']}", **properties), "new": new}


def rows(*keys: str) -> list[UpsertInput]:
    return [UpsertInput(key, {"name": f"name {key}"}) for key in keys]


def upsert(client: HubSpotClient, *keys: str) -> list[UpsertOutcome]:
    return client.batch_upsert("companies", "acme_customer_id", rows(*keys))


def test_upsert_splits_into_batches_of_100() -> None:
    sizes: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == "https://api.hubapi.com/crm/objects/2026-09/companies/batch/upsert"
        sizes.append(len(body_of(request)["inputs"]))
        return batch([written(item) for item in body_of(request)["inputs"]])

    out = upsert(make(handler), *[str(n) for n in range(250)])
    assert sizes == [100, 100, 50]
    assert [o.key for o in out] == [str(n) for n in range(250)]
    assert all(o.error is None and o.created for o in out)


def test_upsert_never_sends_a_missing_value() -> None:
    sent: list[Any] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.extend(body_of(request)["inputs"])
        return batch([written(item) for item in sent])

    values = {"name": "Acme", "phone": None, "city": ""}
    make(handler).batch_upsert("companies", "acme_customer_id", [UpsertInput("A", values)])
    assert sent[0]["properties"] == {"name": "Acme", "city": ""}


def test_outcomes_are_matched_by_key_not_by_position() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return batch(
            [
                {**record("22", acme_customer_id="B"), "new": False},
                {**record("11", acme_customer_id="A"), "new": True},
            ]
        )

    out = upsert(make(handler), "A", "B")
    assert [(o.key, o.hubspot_id, o.created) for o in out] == [
        ("A", "11", True),
        ("B", "22", False),
    ]


def test_an_email_key_is_matched_whatever_its_case() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return batch([record("11", email="ann@acme.test")])

    out = make(handler).batch_upsert("contacts", "email", [UpsertInput("Ann@Acme.test", {})])
    assert [(o.hubspot_id, o.error) for o in out] == [("11", None)]


def test_207_marks_only_the_failed_rows() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        failed = body_of(request)["inputs"][1]["objectWriteTraceId"]
        error = {
            "category": "VALIDATION_ERROR",
            "message": "secret-value",
            "context": {"objectWriteTraceId": [failed]},
        }
        return batch([record("11", acme_customer_id="A")], 207, numErrors=1, errors=[error])

    out = upsert(make(handler), "A", "B")
    assert [o.error for o in out] == [None, "validation_error"]
    assert [o.hubspot_id for o in out] == ["11", None]


def test_a_row_with_neither_result_nor_error_is_not_reported_as_written() -> None:
    out = upsert(make(lambda request: batch([])), "A")
    assert out == [UpsertOutcome("A", None, False, "no_result")]


@pytest.mark.parametrize("status", [401, 403])
def test_401_raises_hubspot_error_with_category_auth(status: int) -> None:
    with pytest.raises(HubSpotError) as error:
        upsert(make(lambda request: refusal(status, "INVALID_AUTHENTICATION")), "A", "B")
    assert (error.value.status, error.value.category) == (status, "auth")
    assert "secret-value" not in str(error.value)


@pytest.mark.parametrize("status", [404, 423])
def test_another_refusal_of_a_whole_batch_fails_the_call(status: int) -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return refusal(status, "OBJECT_NOT_FOUND")

    with pytest.raises(HubSpotError):
        upsert(make(handler), "A", "B")
    assert len(calls) == 1


@pytest.mark.parametrize("status", [429, 502])
def test_an_outage_propagates_and_marks_no_row(status: int) -> None:
    with pytest.raises(TransportError) as error:
        upsert(make(lambda request: refusal(status, "RATE_LIMITS")), "A")
    assert error.value.status == status


@pytest.mark.parametrize(
    ("status", "category", "code"),
    [(400, "VALIDATION_ERROR", "validation_error"), (409, "CONFLICT", "conflict")],
)
def test_a_refused_batch_is_split_until_the_bad_input_is_isolated(
    status: int, category: str, code: str
) -> None:
    accepted: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        inputs = body_of(request)["inputs"]
        if any(item["id"] == "C" for item in inputs):
            return refusal(status, category)
        accepted.extend(item["id"] for item in inputs)
        return batch([written(item) for item in inputs])

    out = upsert(make(handler), "A", "B", "C", "D")
    assert sorted(accepted) == ["A", "B", "D"]
    assert [(o.key, o.error) for o in out] == [("A", None), ("B", None), ("C", code), ("D", None)]


def test_an_error_body_without_a_category_gives_the_status() -> None:
    out = upsert(make(lambda request: httpx.Response(400, text="<secret-value>")), "A")
    assert out[0].error == "http_400"


def test_a_category_that_is_not_a_code_is_not_repeated() -> None:
    out = upsert(make(lambda request: refusal(400, "bad value: secret-value")), "A")
    assert out[0].error == "http_400"


def test_a_duplicate_key_is_refused_before_any_request() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request expected")

    with pytest.raises(HubSpotError) as error:
        upsert(make(handler), "A", "A")
    assert error.value.category == "duplicate_in_batch"


def test_a_malformed_answer_is_refused_without_quoting_it() -> None:
    with pytest.raises(HubSpotError) as error:
        upsert(make(lambda request: httpx.Response(200, json={"results": "secret-value"})), "A")
    assert error.value.category == "invalid_response"
    assert error.value.__cause__ is None and error.value.__suppress_context__


def test_token_is_sent_as_bearer_and_never_logged(capsys: pytest.CaptureFixture[str]) -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["Authorization"])
        if len(seen) == 1:
            return httpx.Response(502)
        return refusal(400, "VALIDATION_ERROR")

    out = upsert(make(handler), "A")
    logged = capsys.readouterr().out
    assert seen == [f"Bearer {TOKEN}"] * 2
    assert "http_retry" in logged and "hubspot_row_rejected" in logged
    assert TOKEN not in logged and "secret-value" not in logged + str(out)
    assert "name A" not in logged


def test_emails_differing_only_by_case_are_duplicates() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request expected")

    inputs = [UpsertInput("Ann@a.test", {}), UpsertInput("ann@a.test", {})]
    with pytest.raises(HubSpotError) as error:
        make(handler).batch_upsert("contacts", "email", inputs)
    assert error.value.category == "duplicate_in_batch"


def test_an_outage_after_a_split_keeps_the_outcomes_already_known() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        inputs = body_of(request)["inputs"]
        keys = [item["id"] for item in inputs]
        if keys in (["A"], ["B"]):
            return batch([written(inputs[0])]) if keys == ["A"] else refusal(400, "CONFLICT")
        return refusal(502 if "A" not in keys else 400, "VALIDATION_ERROR")

    with pytest.raises(PartialUpsert) as error:
        upsert(make(handler), "A", "B", "C", "D")
    assert [(o.key, o.error) for o in error.value.outcomes] == [("A", None), ("B", "conflict")]
    assert isinstance(error.value.cause, TransportError) and error.value.cause.status == 502


def test_an_outage_keeps_the_outcomes_of_the_batches_before_it() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        inputs = body_of(request)["inputs"]
        return (
            batch([written(item) for item in inputs]) if len(inputs) == 100 else refusal(401, "X")
        )

    with pytest.raises(PartialUpsert) as error:
        upsert(make(handler), *[str(n) for n in range(101)])
    assert len(error.value.outcomes) == 100
    assert isinstance(error.value.cause, HubSpotError) and error.value.cause.category == "auth"
