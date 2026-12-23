"""JSON REST transport, against an in-memory transport."""

import json
from collections.abc import Callable
from typing import Any, Literal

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


@pytest.mark.parametrize("status", [302, 400, 401, 422])
def test_non_success_status_raises_at_once_without_body_or_token(status: int) -> None:
    server = Recorder(httpx.Response(status, text="body-secret"))

    with pytest.raises(TransportError) as caught:
        rest_client(server).get_json("/items", {"q": "query-secret"})

    assert str(caught.value) == f"GET /api/items failed: status {status}"
    assert caught.value.status == status
    assert len(server.requests) == 1


def test_invalid_json_raises_without_body() -> None:
    client = rest_client(Recorder(httpx.Response(200, text="body-secret")))

    with pytest.raises(TransportError) as caught:
        client.get_json("/items", {})

    assert str(caught.value) == "GET /api/items failed: status 200, body is not JSON"
    assert caught.value.status == 200
    assert caught.value.__suppress_context__


@pytest.mark.parametrize(
    "path",
    [
        "https://evil.test/x",
        "//evil.test/x",
        "items",
        "",
        "/items?q=1",
        "/items#a",
        "/a\nb",
        "/orders/../admin",
        "/orders/./x",
        "/orders/%2e%2e/admin",
        "/orders/%2E%2e/admin",
        "/orders/.%2e/admin",
        "/orders/%2E",
        "/orders\\admin",
        "/orders/..\\admin",
        "/orders/a%2Fb",
        "/orders/a%2fb",
        "/orders/a%5Cb",
        "/orders/a%5cb",
        "/orders/..%2fadmin",
        "/orders/..%2Fadmin",
        "/orders/x%2F..%2Fadmin",
        "/orders/..%5Cadmin",
        "/orders/%2e%2e%5cadmin",
        "/orders/%252e%252e/admin",
        "/orders/%252E%252E/admin",
        "/orders/x%252fadmin",
        "/orders/x%252Fadmin",
        "/orders/x%255cadmin",
        "/orders/x%255Cadmin",
        "/orders/%25%32%65%25%32%65/admin",
        "/orders/%25%32%66x",
        "/orders/..;/admin",
        "/orders/a%20b",
        "/orders/100%25",
        "/orders/",
        "/orders//1",
        "/orders/a b",
        "/orders/é",
    ],
)
def test_unsafe_path_is_refused_before_any_request(path: str) -> None:
    server = Recorder(httpx.Response(200))

    with pytest.raises(TransportError) as caught:
        rest_client(server).get_json(path, {})

    assert server.requests == []
    assert caught.value.status is None
    assert str(caught.value) == (
        "GET refused: path must be '/segment' parts of unreserved characters, without '.' or '..'"
    )


@pytest.mark.parametrize(
    "path",
    ["/orders/a.b", "/orders/..x", "/orders/A-1_b.c~d", "/crm/v3/objects/companies/batch/upsert"],
)
def test_path_of_unreserved_characters_is_accepted(path: str) -> None:
    server = Recorder(httpx.Response(200))

    rest_client(server).get_json(path, {})

    assert server.requests[0].url.raw_path == f"/api{path}".encode()


@pytest.mark.parametrize(
    ("body", "params"),
    [
        ({"amount": float("nan")}, {}),
        ({"name": "body-secret\ud800"}, {}),
        ({"tags": {"body-secret"}}, {}),
        (None, {"q": "body-secret\ud800"}),
    ],
)
def test_request_that_cannot_be_encoded_is_refused(body: Any, params: dict[str, str]) -> None:
    server = Recorder(httpx.Response(200))
    client = rest_client(server)

    with pytest.raises(TransportError) as caught:
        if body is None:
            client.get_json("/items", params)
        else:
            client.send_json("POST", "/items", body, idempotent=False)

    assert str(caught.value).endswith("refused: request cannot be encoded")
    assert caught.value.__suppress_context__
    assert server.requests == []


@pytest.mark.parametrize("token", ["", "url-secreté", "url-secret\n", "url secret"])
def test_unsendable_token_is_refused_at_construction(token: str) -> None:
    with pytest.raises(TransportError) as caught:
        HttpJsonClient("https://erp.test", token=token)

    assert str(caught.value) == "invalid_token"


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


def test_plain_http_is_refused_by_default() -> None:
    with pytest.raises(TransportError, match="^insecure_base_url$"):
        HttpJsonClient("http://erp.test", token=None)


def test_plain_http_is_accepted_with_the_opt_in() -> None:
    server = Recorder(httpx.Response(200))
    client = HttpJsonClient(
        "http://erp.test",
        token="test-token",
        client=httpx.Client(transport=httpx.MockTransport(server)),
        allow_insecure_http=True,
    )

    client.get_json("/items", {})

    assert str(server.requests[0].url) == "http://erp.test/items"


@pytest.mark.parametrize("allow_insecure_http", [False, True])
@pytest.mark.parametrize(
    "base_url",
    [
        "ftp://erp.test",
        "erp.test",
        "https:///api",
        "https://erp.test:url-secret",
        "https://user:url-secret@erp.test",
        "https://url-secret@erp.test",
        "http://user:url-secret@erp.test",
        "https://erp.test/api?k=url-secret",
        "https://erp.test/api#url-secret",
        "https://erp.test/api?",
        "https://erp.test/api#",
    ],
)
def test_invalid_base_url_is_refused_without_echoing_it(
    base_url: str, allow_insecure_http: bool
) -> None:
    with pytest.raises(TransportError) as caught:
        HttpJsonClient(base_url, token=None, allow_insecure_http=allow_insecure_http)

    assert str(caught.value) == "invalid_base_url"
    assert caught.value.__suppress_context__ or caught.value.__context__ is None
