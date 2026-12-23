import json
from collections.abc import Callable

import httpx
import pytest

from lib.config import Outage
from lib.hubspot import upsert


def _api(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.Client:
    return httpx.Client(base_url="https://api.test", transport=httpx.MockTransport(handler))


def _records(count: int) -> list[tuple[int, dict[str, str]]]:
    return [(line, {"erp_id": f"C{line}"}) for line in range(2, count + 2)]


def _written(request: httpx.Request) -> httpx.Response:
    inputs = json.loads(request.content)["inputs"]
    results = [{"objectWriteTraceId": item["objectWriteTraceId"]} for item in inputs]
    return httpx.Response(200, json={"results": results})


def test_records_go_in_batches_of_100() -> None:
    sizes = []

    def handler(request: httpx.Request) -> httpx.Response:
        sizes.append(len(json.loads(request.content)["inputs"]))
        return _written(request)

    assert upsert(_api(handler), "companies", "erp_id", _records(250)) == []
    assert sizes == [100, 100, 50]


def test_a_partly_refused_batch_gives_rejects_with_reasons() -> None:
    error = {
        "category": "VALIDATION_ERROR",
        "message": 'Property values were not valid: [{"isValid":false,"message":"C3 was not '
        'a valid number","error":"INVALID_INTEGER","name":"annualrevenue"}]',
        "context": {"objectWriteTraceId": ["1"]},
    }
    answer = {"results": [{"objectWriteTraceId": "0"}], "errors": [error]}
    refused = upsert(
        _api(lambda request: httpx.Response(207, json=answer)), "companies", "erp_id", _records(2)
    )
    reason = (
        'HubSpot refused the row: VALIDATION_ERROR (INVALID_INTEGER) on property "annualrevenue"'
    )
    assert refused == [(3, reason)]


def test_a_429_is_retried_after_retry_after() -> None:
    waits: list[float] = []
    limited = [
        httpx.Response(429, headers={"Retry-After": "1.5"}),
        httpx.Response(477),
        httpx.Response(423),
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        return limited.pop() if limited else _written(request)

    assert upsert(_api(handler), "companies", "erp_id", _records(1), sleep=waits.append) == []
    assert waits == [2.0, 2.0, 1.5]


def test_a_batch_refused_as_a_whole_is_resent_row_by_row() -> None:
    written = []

    def handler(request: httpx.Request) -> httpx.Response:
        keys = [item["id"] for item in json.loads(request.content)["inputs"]]
        if "C3" in keys:
            return httpx.Response(400, json={"category": "VALIDATION_ERROR"})
        written.extend(keys)
        return _written(request)

    refused = upsert(_api(handler), "companies", "erp_id", _records(3))
    assert written == ["C2", "C4"]
    assert refused == [(3, "HubSpot refused the row: VALIDATION_ERROR")]


def test_an_outage_raises_after_five_attempts() -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(503, json={"category": "UNAVAILABLE", "correlationId": "abc-123"})

    with pytest.raises(Outage, match="503, UNAVAILABLE, correlation id abc-123 five times"):
        upsert(_api(handler), "companies", "erp_id", _records(1), sleep=lambda seconds: None)
    assert len(calls) == 5
