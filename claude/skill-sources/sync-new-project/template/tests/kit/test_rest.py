"""JSON REST transport, against an in-memory transport."""

import json
from collections.abc import Callable
from typing import Literal

import httpx
import pytest

from kit.errors import TransportError
from kit.transports.rest import HttpJsonClient

type Handler = Callable[[httpx.Request], httpx.Response]


class Recorder:
    """Keep the requests received and answer them all the same way."""

    def __init__(self, response: httpx.Response) -> None:
        self.requests: list[httpx.Request] = []
        self._response = response

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self._response


def rest_client(handler: Handler, *, token: str | None = "test-token") -> HttpJsonClient:
    return HttpJsonClient(
        "https://erp.test/api/",
        token=token,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        sleep=lambda _: None,
    )


def test_get_joins_the_path_and_sends_the_token() -> None:
    server = Recorder(httpx.Response(200, json={"items": [1]}))

    assert rest_client(server).get_json("/items", {"page": 2}) == {"items": [1]}
    request = server.requests[0]
    assert str(request.url) == "https://erp.test/api/items?page=2"
    assert request.headers["Authorization"] == "Bearer test-token"


def test_no_token_sends_no_authorization_header() -> None:
    server = Recorder(httpx.Response(200, json=[]))

    rest_client(server, token=None).get_json("/items", {})

    assert "Authorization" not in server.requests[0].headers


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH"])
def test_send_json_sends_the_body(method: Literal["POST", "PUT", "PATCH"]) -> None:
    server = Recorder(httpx.Response(201, json={"id": "7"}))
    client = rest_client(server)

    assert client.send_json(method, "/items", {"name": "a"}, idempotent=False) == {"id": "7"}
    assert server.requests[0].method == method
    assert json.loads(server.requests[0].content) == {"name": "a"}


@pytest.mark.parametrize(("idempotent", "calls"), [(True, 5), (False, 1)])
def test_send_json_forwards_idempotence(idempotent: bool, calls: int) -> None:
    server = Recorder(httpx.Response(503))

    with pytest.raises(TransportError):
        rest_client(server).send_json("POST", "/items", {}, idempotent=idempotent)

    assert len(server.requests) == calls


@pytest.mark.parametrize("status", [200, 204])
def test_empty_body_returns_none(status: int) -> None:
    client = rest_client(Recorder(httpx.Response(status)))

    assert client.get_json("/items", {}) is None


@pytest.mark.parametrize("status", [302, 400])
def test_non_success_status_raises_at_once_without_body_or_token(status: int) -> None:
    server = Recorder(httpx.Response(status, text="body-secret"))

    with pytest.raises(TransportError) as caught:
        rest_client(server).get_json("/items", {"q": "query-secret"})

    assert str(caught.value) == f"GET /api/items failed: status {status}"
    assert len(server.requests) == 1


def test_invalid_json_raises_without_body() -> None:
    client = rest_client(Recorder(httpx.Response(200, text="body-secret")))

    with pytest.raises(TransportError) as caught:
        client.get_json("/items", {})

    assert str(caught.value) == "GET /api/items failed: status 200, body is not JSON"
    assert caught.value.__suppress_context__


@pytest.mark.parametrize(
    "path",
    ["https://evil.test/x", "//evil.test/x", "items", "", "/items?q=1", "/items#a", "/a\nb"],
)
def test_unsafe_path_is_refused_before_any_request(path: str) -> None:
    server = Recorder(httpx.Response(200))

    with pytest.raises(TransportError) as caught:
        rest_client(server).get_json(path, {})

    assert server.requests == []
    assert "evil" not in str(caught.value)


@pytest.mark.parametrize(
    "path",
    [
        "/orders/../admin",
        "/orders/./x",
        "/orders/%2e%2e/admin",
        "/orders/%2E%2e/admin",
        "/orders/.%2e/admin",
        "/orders/%2E",
    ],
)
def test_dot_segment_is_refused_before_any_request(path: str) -> None:
    server = Recorder(httpx.Response(200))

    with pytest.raises(TransportError) as caught:
        rest_client(server).get_json(path, {})

    assert server.requests == []
    assert str(caught.value) == "GET refused: path must not have '.' or '..' segments"


@pytest.mark.parametrize("path", ["/orders/a.b", "/orders/..x"])
def test_dots_inside_a_segment_are_accepted(path: str) -> None:
    server = Recorder(httpx.Response(200))

    rest_client(server).get_json(path, {})

    assert server.requests[0].url.path == f"/api{path}"


def test_token_is_not_in_repr() -> None:
    assert "test-token" not in repr(rest_client(Recorder(httpx.Response(200))))


def test_given_client_is_left_open() -> None:
    given = httpx.Client()

    with HttpJsonClient("https://erp.test", token=None, client=given):
        pass

    assert not given.is_closed
    given.close()


def test_own_client_has_bounded_waits_and_is_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    built: list[httpx.Client] = []

    class SpyClient(httpx.Client):
        def __init__(self, *, timeout: httpx.Timeout) -> None:
            super().__init__(timeout=timeout)
            built.append(self)

    monkeypatch.setattr(httpx, "Client", SpyClient)

    with HttpJsonClient("https://erp.test", token=None):
        assert built[0].timeout == httpx.Timeout(connect=10, read=30, write=30, pool=10)
        assert not built[0].follow_redirects

    assert built[0].is_closed
