"""`AcmeOrderTarget` against a mocked ERP."""

import json
from collections.abc import Callable

import httpx
import pytest

from kit.errors import PartialWrite, TransportError
from kit.http.retry import RetryPolicy
from kit.mapping.engine import MappedRecord
from kit.runner.ports import WriteOutcome
from kit.transports.rest import HttpJsonClient

from client_sync.infrastructure.acme_erp import AcmeOrderTarget

BOTH = frozenset({"create", "update"})
Handler = Callable[[httpx.Request], httpx.Response]


def record(key: str | None) -> MappedRecord:
    values: dict[str, str | None] = {"label": "Order"}
    if key is not None:
        values["order_number"] = key
    return MappedRecord(key, values, frozenset())


def target(handler: Handler) -> AcmeOrderTarget:
    client = HttpJsonClient(
        "https://erp.example.test/api",
        token=None,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        policy=RetryPolicy(),
        sleep=lambda seconds: None,
    )
    return AcmeOrderTarget(client)


def answering(status: int, body: object = None) -> tuple[list[httpx.Request], Handler]:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status) if body is None else httpx.Response(status, json=body)

    return seen, handle


def test_a_record_without_key_is_created() -> None:
    seen, handler = answering(201, {"id": "17"})

    outcomes = target(handler).write([record(None)], BOTH)

    assert outcomes == [WriteOutcome(None, "17", True, None)]
    assert [(request.method, request.url.path) for request in seen] == [("POST", "/api/orders")]
    assert json.loads(seen[0].content) == {"label": "Order"}


@pytest.mark.parametrize("body", [None, {"number": "17"}, ["17"], {"id": ""}])
def test_a_create_without_an_id_gives_no_target_id(body: object) -> None:
    _, handler = answering(201, body)

    assert target(handler).write([record(None)], BOTH) == [WriteOutcome(None, None, True, None)]


def test_a_record_with_a_key_is_updated() -> None:
    seen, handler = answering(200)

    outcomes = target(handler).write([record("17")], BOTH)

    assert outcomes == [WriteOutcome("17", "17", False, None)]
    assert [(request.method, request.url.path) for request in seen] == [("PUT", "/api/orders/17")]


@pytest.mark.parametrize(("key", "allowed"), [(None, "update"), ("17", "create")])
def test_a_forbidden_operation_sends_nothing(key: str | None, allowed: str) -> None:
    seen, handler = answering(200)

    outcomes = target(handler).write([record(key)], frozenset({allowed}))

    assert outcomes == [WriteOutcome(key, None, False, "operation_not_allowed")]
    assert seen == []


@pytest.mark.parametrize("key", ["..", ".", "a/b", "a b", "x@example.com", "é"])
def test_a_key_that_cannot_go_in_a_path_is_rejected_before_any_request(key: str) -> None:
    seen, handler = answering(200)

    outcomes = target(handler).write([record(key)], BOTH)

    assert outcomes == [WriteOutcome(key, None, False, "invalid_path_value")]
    assert seen == []


def test_a_refusal_of_one_record_is_its_error() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/1"):
            return httpx.Response(422, json={"message": "secret detail"})
        return httpx.Response(200)

    outcomes = target(handle).write([record("1"), record("2")], BOTH)

    assert outcomes == [
        WriteOutcome("1", None, False, "http_422"),
        WriteOutcome("2", "2", False, None),
    ]


@pytest.mark.parametrize("status", [401, 403, 429, 500])
def test_an_outage_is_not_a_row_error(status: int) -> None:
    _, handler = answering(status)

    with pytest.raises(TransportError) as raised:
        target(handler).write([record("1")], BOTH)

    assert raised.value.status == status


def test_an_unreachable_erp_raises() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(TransportError):
        target(handle).write([record("1")], BOTH)


def test_current_values_cannot_be_read() -> None:
    _, handler = answering(200)

    with pytest.raises(TransportError, match="existing_unsupported"):
        target(handler).existing(["1"], ["label"])


@pytest.mark.parametrize(("key", "status", "target_id"), [(None, 201, None), ("17", 200, "17")])
def test_a_success_that_cannot_be_read_is_a_written_record(
    key: str | None, status: int, target_id: str | None
) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, text="Created")

    outcomes = target(handle).write([record(key)], BOTH)

    assert outcomes == [WriteOutcome(key, target_id, key is None, None)]


def test_an_outage_after_a_create_keeps_its_outcome() -> None:
    answers = iter([httpx.Response(201, json={"id": "17"}), httpx.Response(503)])

    with pytest.raises(PartialWrite) as raised:
        target(lambda request: next(answers)).write([record(None), record(None)], BOTH)

    assert raised.value.outcomes == [WriteOutcome(None, "17", True, None)]
    cause = raised.value.cause
    assert isinstance(cause, TransportError)
    assert cause.status == 503


def test_a_create_whose_answer_cannot_be_decoded_is_not_sent_again() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        headers = {"Content-Encoding": "gzip"}
        return httpx.Response(201, headers=headers, stream=httpx.ByteStream(b"not gzip"))

    outcomes = target(handle).write([record(None)], BOTH)

    assert outcomes == [WriteOutcome(None, None, True, None)]


@pytest.mark.parametrize("key", [None, "A1"])
def test_a_408_is_an_outage_not_a_refusal(key: str | None) -> None:
    _, handler = answering(408)

    with pytest.raises(TransportError):
        target(handler).write([record(key)], BOTH)
