"""HubSpot HTTP client against a mock transport."""

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from kit.errors import HubSpotError, TransportError
from kit.hubspot.client import HubSpotClient
from kit.hubspot.port import UpsertInput, UpsertOutcome

TOKEN = "pat-test-token-value"
STAMP = "2026-03-01T10:00:00.000Z"
Handler = Callable[[httpx.Request], httpx.Response]


class FakeTime:
    def __init__(self) -> None:
        self.now = 0.0

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def make(handler: Handler) -> HubSpotClient:
    time = FakeTime()
    return HubSpotClient(
        TOKEN,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        clock=time.clock,
        sleep=time.sleep,
    )


def body_of(request: httpx.Request) -> Any:
    return json.loads(request.content)


def record(hubspot_id: str, **properties: str) -> dict[str, Any]:
    return {"id": hubspot_id, "properties": properties, "updatedAt": STAMP}


def batch(results: list[dict[str, Any]], status: int = 200, **extra: Any) -> httpx.Response:
    return httpx.Response(status, json={"status": "COMPLETE", "results": results, **extra})


def refusal(status: int, category: str) -> httpx.Response:
    body = {"status": "error", "category": category, "message": "secret-value was refused"}
    return httpx.Response(status, json=body)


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


@pytest.mark.parametrize("value", ["..", ".", "a/b", "a?b", "a%2Fb", ""])
def test_an_unsafe_path_value_is_refused_before_any_request(value: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request expected")

    client = make(handler)
    now = datetime.now(UTC)
    calls: list[Callable[[], object]] = [
        lambda: client.update(value, "1", {}),
        lambda: client.update("companies", value, {}),
        lambda: client.batch_upsert(value, "k", []),
        lambda: client.batch_read_by_key(value, None, ["1"], []),
        lambda: list(client.search_modified_since(value, now, now, [])),
    ]
    for call in calls:
        with pytest.raises(HubSpotError) as error:
            call()
        assert error.value.category == "invalid_path_value"


def test_update_patches_one_record_and_is_not_replayed() -> None:
    seen: list[tuple[str, str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path, body_of(request)))
        return httpx.Response(502)

    with pytest.raises(TransportError):
        make(handler).update("companies", "12", {"name": "Acme", "phone": None})
    assert seen == [
        ("PATCH", "/crm/objects/2026-09/companies/12", {"properties": {"name": "Acme"}})
    ]


def test_update_raises_on_a_refusal() -> None:
    with pytest.raises(HubSpotError) as error:
        make(lambda request: refusal(409, "CONFLICT")).update("companies", "12", {"name": "A"})
    assert (error.value.status, error.value.category) == (409, "conflict")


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


def test_a_read_result_that_matches_no_requested_key_fails_the_read() -> None:
    client = make(lambda request: batch([record("99")]))
    with pytest.raises(HubSpotError) as error:
        client.batch_read_by_key("companies", None, ["1"], [])
    assert error.value.category == "unmatched_result"


def page(ids: list[str], total: int, after: str | None = None) -> httpx.Response:
    body: dict[str, Any] = {"total": total, "results": [record(i, name=i) for i in ids]}
    if after:
        body["paging"] = {"next": {"after": after}}
    return httpx.Response(200, json=body)


SINCE = datetime(2026, 3, 1, tzinfo=UTC)
SINCE_MS = int(SINCE.timestamp() * 1000)


def window_of(body: Any) -> tuple[int, int]:
    low, high = body["filterGroups"][0]["filters"]
    assert (low["operator"], high["operator"]) == ("GTE", "LT")
    return int(low["value"]), int(high["value"])


@pytest.mark.parametrize(
    ("object_type", "modified"),
    [("contacts", "lastmodifieddate"), ("companies", "hs_lastmodifieddate")],
)
def test_search_pages_a_window_in_ascending_order(object_type: str, modified: str) -> None:
    bodies: list[Any] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == f"/crm/objects/2026-09/{object_type}/search"
        bodies.append(body_of(request))
        return page(["2"], 2) if "after" in bodies[-1] else page(["1"], 2, "200")

    until = SINCE + timedelta(seconds=10)
    found = list(make(handler).search_modified_since(object_type, SINCE, until, ["name", "city"]))
    assert [(r.hubspot_id, r.properties) for r in found] == [
        ("1", {"name": "1", "city": None}),
        ("2", {"name": "2", "city": None}),
    ]
    assert found[0].modified_at == datetime(2026, 3, 1, 10, tzinfo=UTC)
    assert window_of(bodies[0]) == (SINCE_MS, SINCE_MS + 10_000)
    assert bodies[0]["sorts"] == [{"propertyName": modified, "direction": "ASCENDING"}]
    assert bodies[0]["filterGroups"][0]["filters"][0]["propertyName"] == modified
    assert bodies[0]["limit"] == 200
    assert bodies[1]["after"] == "200"


def test_search_reports_the_records_merged_into_another() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        merged = record("3", hs_merged_object_ids="1;2")
        return httpx.Response(200, json={"total": 1, "results": [merged]})

    until = SINCE + timedelta(seconds=1)
    [found] = make(handler).search_modified_since("companies", SINCE, until, [])
    assert found.merged_from == ("1", "2")


def test_search_splits_the_window_when_a_query_reaches_10000_results() -> None:
    windows: list[tuple[int, int]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        start, end = window_of(body_of(request))
        windows.append((start, end))
        if end - start > 500:
            return page(["dropped"], 10_000, "200")
        return page([str(start - SINCE_MS)], 1)

    until = SINCE + timedelta(seconds=1)
    found = list(make(handler).search_modified_since("companies", SINCE, until, []))
    assert [r.hubspot_id for r in found] == ["0", "500"]
    assert windows == [
        (SINCE_MS, SINCE_MS + 1000),
        (SINCE_MS, SINCE_MS + 500),
        (SINCE_MS + 500, SINCE_MS + 1000),
    ]


def test_search_fails_when_one_millisecond_holds_10000_records() -> None:
    client = make(lambda request: page(["1"], 10_000))
    until = SINCE + timedelta(milliseconds=2)
    with pytest.raises(HubSpotError) as error:
        list(client.search_modified_since("companies", SINCE, until, []))
    assert error.value.category == "search_window_too_dense"


def test_search_of_an_empty_window_sends_nothing() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request expected")

    assert list(make(handler).search_modified_since("companies", SINCE, SINCE, [])) == []


def test_search_refuses_a_time_without_a_zone() -> None:
    client = make(lambda request: page([], 0))
    with pytest.raises(ValueError, match="timezone"):
        list(client.search_modified_since("companies", datetime(2026, 3, 1), SINCE, []))


def test_account_id_is_read_from_the_account_details() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert (request.method, request.url.path) == ("GET", "/account-info/2026-09/details")
        return httpx.Response(200, json={"portalId": 4242, "accountType": "SANDBOX"})

    assert make(handler).account_id() == 4242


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


@pytest.mark.parametrize("token", ["", "two words", "clé", "line\nbreak"])
def test_a_token_that_cannot_be_sent_is_refused_without_being_echoed(token: str) -> None:
    with pytest.raises(TransportError) as error:
        HubSpotClient(token)
    assert str(error.value) == "invalid_token"


def test_close_closes_only_the_client_it_built() -> None:
    given = httpx.Client()
    HubSpotClient(TOKEN, client=given).close()
    assert not given.is_closed
    own = HubSpotClient(TOKEN)
    own.close()
    with pytest.raises(RuntimeError):
        own.account_id()
    given.close()
