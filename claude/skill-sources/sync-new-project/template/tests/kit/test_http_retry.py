"""Retry rules of the HTTP core, against an in-memory transport."""

import json
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx
import pytest

from kit.errors import TransportError
from kit.http.retry import RetryPolicy, send_with_retry

type Outcome = httpx.Response | type[httpx.RequestError]


class Server:
    """Answer each call with the next scripted outcome and record the sleeps."""

    def __init__(self, *outcomes: Outcome) -> None:
        self.calls: list[httpx.Request] = []
        self.sleeps: list[float] = []
        self._outcomes: Iterator[Outcome] = iter(outcomes)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        outcome = next(self._outcomes)
        if isinstance(outcome, httpx.Response):
            return outcome
        raise outcome("test-token leaked by the library", request=request)

    def send(
        self,
        *,
        idempotent: bool = True,
        policy: RetryPolicy = RetryPolicy(),  # noqa: B008 (frozen, safe to share)
    ) -> httpx.Response:
        with httpx.Client(transport=httpx.MockTransport(self.handle)) as client:
            request = client.build_request(
                "POST",
                "https://erp.test/items?key=query-secret",
                headers={"Authorization": "Bearer test-token"},
            )
            return send_with_retry(
                client, request, policy=policy, idempotent=idempotent, sleep=self.sleeps.append
            )


def throttled(retry_after: str | None = None) -> httpx.Response:
    headers = {} if retry_after is None else {"Retry-After": retry_after}
    return httpx.Response(429, headers=headers, text="body-secret")


@pytest.mark.parametrize("idempotent", [True, False])
def test_429_is_retried_after_the_announced_seconds(idempotent: bool) -> None:
    server = Server(throttled("7"), httpx.Response(200))

    assert server.send(idempotent=idempotent).status_code == 200
    assert server.sleeps == [7.0]
    assert len(server.calls) == 2


def test_retry_after_given_as_http_date_is_honoured() -> None:
    later = format_datetime(datetime.now(UTC) + timedelta(seconds=20), usegmt=True)
    server = Server(throttled(later), httpx.Response(200))

    server.send()

    assert len(server.sleeps) == 1
    assert 17.0 < server.sleeps[0] <= 20.0


@pytest.mark.parametrize(
    "value",
    [
        "soon",
        "-3",
        "nan",
        "inf",
        "1e999",
        "Mon, 01 Jan 2001 00:00:00 GMT",
        "Mon, 01 Jan 99999999999999999999 00:00:00 GMT",
        "Mon, 01 Jan 2030 00:00:00 +999999999999999999999",
        "",
    ],
)
def test_unusable_retry_after_falls_back_to_exponential_delay(value: str) -> None:
    server = Server(throttled(value), httpx.Response(200))

    server.send()

    assert server.sleeps == [0.5]


def test_retry_after_above_max_delay_raises_without_sleeping() -> None:
    server = Server(throttled("3600"))

    with pytest.raises(TransportError, match="429") as caught:
        server.send()

    assert caught.value.status == 429
    assert server.sleeps == []
    assert len(server.calls) == 1


def test_503_on_idempotent_request_is_retried() -> None:
    server = Server(httpx.Response(503), httpx.Response(200))

    assert server.send().status_code == 200
    assert server.sleeps == [0.5]


def test_503_on_non_idempotent_request_is_raised_after_one_call() -> None:
    server = Server(httpx.Response(503))

    with pytest.raises(TransportError, match="503") as caught:
        server.send(idempotent=False)

    assert caught.value.status == 503

    assert len(server.calls) == 1
    assert server.sleeps == []


def test_five_429_raise_after_four_sleeps() -> None:
    server = Server(*(throttled() for _ in range(5)))

    with pytest.raises(TransportError, match="429") as caught:
        server.send()

    assert caught.value.status == 429
    assert len(server.calls) == 5
    assert len(server.sleeps) == 4


@pytest.mark.parametrize(
    ("max_delay", "expected"),
    [(30.0, [0.5, 1.0, 2.0, 4.0]), (1.5, [0.5, 1.0, 1.5, 1.5])],
)
def test_exponential_delays_are_capped(max_delay: float, expected: list[float]) -> None:
    server = Server(*(httpx.Response(500) for _ in range(5)))

    with pytest.raises(TransportError, match="500"):
        server.send(policy=RetryPolicy(max_delay=max_delay))

    assert server.sleeps == expected


@pytest.mark.parametrize("error", [httpx.ConnectError, httpx.ReadTimeout])
def test_connection_error_on_idempotent_request_is_retried(
    error: type[httpx.RequestError],
) -> None:
    server = Server(error, httpx.Response(200))

    assert server.send().status_code == 200
    assert server.sleeps == [0.5]


@pytest.mark.parametrize("error", [httpx.ConnectError, httpx.ReadTimeout])
def test_connection_error_on_non_idempotent_request_is_raised_after_one_call(
    error: type[httpx.RequestError],
) -> None:
    server = Server(error)

    with pytest.raises(TransportError) as caught:
        server.send(idempotent=False)

    assert len(server.calls) == 1
    assert str(caught.value) == "POST /items failed: connection error"
    assert caught.value.status is None
    assert caught.value.__context__ is None


def test_undecodable_response_is_raised_without_retry() -> None:
    server = Server(httpx.DecodingError)

    with pytest.raises(TransportError):
        server.send()

    assert len(server.calls) == 1


def test_other_4xx_is_returned_to_the_caller() -> None:
    server = Server(httpx.Response(404))

    assert server.send().status_code == 404
    assert server.sleeps == []


def test_redirect_is_not_followed_even_if_the_client_follows_them() -> None:
    server = Server(httpx.Response(302, headers={"Location": "https://other.test/"}))
    transport = httpx.MockTransport(server.handle)
    with httpx.Client(transport=transport, follow_redirects=True) as client:
        request = client.build_request("GET", "https://erp.test/items")

        response = send_with_retry(
            client, request, policy=RetryPolicy(), idempotent=True, sleep=server.sleeps.append
        )

    assert response.status_code == 302
    assert len(server.calls) == 1


def test_logs_and_errors_carry_no_secret(capsys: pytest.CaptureFixture[str]) -> None:
    server = Server(throttled(), throttled())

    with pytest.raises(TransportError) as caught:
        server.send(policy=RetryPolicy(max_attempts=2))

    output = capsys.readouterr().out
    assert str(caught.value) == "POST /items failed: status 429"
    for secret in ("test-token", "query-secret", "body-secret", "Authorization"):
        assert secret not in output
    lines = [json.loads(line) for line in output.splitlines()]
    assert [(line["event"], line["attempt"]) for line in lines] == [
        ("http_retry", 1),
        ("http_failed", 2),
    ]
    assert {(line["method"], line["path"], line["status"]) for line in lines} == {
        ("POST", "/items", 429)
    }


class DroppedBody(httpx.SyncByteStream):
    def __iter__(self) -> Iterator[bytes]:
        raise httpx.ReadError("body-secret")


def undecodable() -> httpx.Response:
    headers = {"Content-Encoding": "gzip"}
    return httpx.Response(201, headers=headers, stream=httpx.ByteStream(b"body-secret"))


def dropped() -> httpx.Response:
    return httpx.Response(201, stream=DroppedBody())


@pytest.mark.parametrize("answer", [undecodable, dropped])
def test_an_unreadable_body_keeps_the_status_of_the_answer(
    answer: Callable[[], httpx.Response],
) -> None:
    server = Server(answer())

    with pytest.raises(TransportError, match="unreadable body") as raised:
        server.send(idempotent=False)

    assert raised.value.status == 201 and "body-secret" not in str(raised.value)
    assert len(server.calls) == 1


def test_an_unreadable_body_is_replayed_when_that_is_harmless() -> None:
    server = Server(dropped(), httpx.Response(200))

    assert server.send().status_code == 200
    assert len(server.calls) == 2
