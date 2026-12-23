"""JSON over HTTP, with a bearer token and the retry rules of `kit.http.retry`."""

import time
from collections.abc import Callable, Mapping
from types import TracebackType
from typing import Literal, Self
from urllib.parse import unquote

import httpx

from kit.errors import TransportError
from kit.http.retry import RetryPolicy, request_error, send_with_retry

type JsonValue = dict[str, JsonValue] | list[JsonValue] | str | int | float | bool | None

_CONNECT_TIMEOUT_SECONDS = 10.0
_READ_TIMEOUT_SECONDS = 30.0
_WRITE_TIMEOUT_SECONDS = 30.0
_POOL_TIMEOUT_SECONDS = 10.0

# Backslash, encoded slash or backslash, and their double encodings with the encoded dot.
_HIDDEN_IN_PATH = ("\\", "%2f", "%5c", "%252e", "%252f", "%255c")


def _check_base_url(base_url: str, allow_insecure_http: bool) -> None:
    """Require a TLS URL with a host and no credential. The URL is never echoed."""
    try:
        url = httpx.URL(base_url)
    except httpx.InvalidURL:
        raise TransportError("invalid_base_url") from None
    if url.scheme not in ("https", "http") or not url.host or url.userinfo:
        raise TransportError("invalid_base_url")
    if url.scheme == "http" and not allow_insecure_http:
        raise TransportError("insecure_base_url")


def _check_path(method: str, path: str) -> None:
    """Refuse a path that could reach another host or endpoint, or lose a query."""
    # A leading `//` names a host; a query in the path is dropped when `params` is given.
    if not path.startswith("/") or path.startswith("//") or "?" in path or "#" in path:
        raise TransportError(f"{method} refused: path must be '/...' without query or fragment")
    # A server, or an upstream that decodes twice, could read these as a traversal.
    lowered = path.lower()
    if any(sequence in lowered for sequence in _HIDDEN_IN_PATH):
        raise TransportError(
            f"{method} refused: path must not have a backslash, "
            "an encoded separator or a double encoding"
        )
    # A record id such as `..` must not reach another endpoint with the token.
    if any(unquote(segment) in (".", "..") for segment in path.split("/")):
        raise TransportError(f"{method} refused: path must not have '.' or '..' segments")


class HttpJsonClient:
    """Call a JSON REST API located under one base URL. TLS is always verified.

    A value placed in a path segment is percent-encoded by the caller
    (`urllib.parse.quote(value, safe="")`); a value holding `/` or `\\` cannot be sent in a path
    at all. Query values go through `params`.
    """

    def __init__(
        self,
        base_url: str,
        *,
        token: str | None,
        client: httpx.Client | None = None,
        policy: RetryPolicy = RetryPolicy(),  # noqa: B008 (frozen, safe to share)
        sleep: Callable[[float], None] = time.sleep,
        allow_insecure_http: bool = False,
    ) -> None:
        """Prepare the client.

        Args:
            base_url: Scheme, host and optional prefix shared by every path.
            token: Sent as a bearer token; None sends no `Authorization` header.
            client: Used as given and left open. Without it, one is built with bounded waits.
            policy: Limits of the retries.
            sleep: Waits the given number of seconds between two attempts.
            allow_insecure_http: Accept an `http` base URL, for a local development stub.

        Raises:
            TransportError: `invalid_base_url`, or `insecure_base_url` for `http` without opt-in.
        """
        _check_base_url(base_url, allow_insecure_http)
        self._base_url = base_url.rstrip("/")
        self._headers = {} if token is None else {"Authorization": f"Bearer {token}"}
        self._owns_client = client is None
        self._client = client or httpx.Client(
            timeout=httpx.Timeout(
                connect=_CONNECT_TIMEOUT_SECONDS,
                read=_READ_TIMEOUT_SECONDS,
                write=_WRITE_TIMEOUT_SECONDS,
                pool=_POOL_TIMEOUT_SECONDS,
            )
        )
        self._policy = policy
        self._sleep = sleep

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        error_type: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        """Close the underlying client if this instance built it."""
        if self._owns_client:
            self._client.close()

    def get_json(self, path: str, params: Mapping[str, str | int]) -> JsonValue:
        """Read a resource.

        Args:
            path: Starts with `/`, without query string.
            params: Query parameters.

        Returns:
            The decoded body, or None when a successful response has an empty body (`204`).

        Raises:
            TransportError: The path is refused, the call failed or the body is not JSON.
        """
        request = self._build("GET", path, params=params)
        return self._exchange(request, idempotent=True)

    def send_json(
        self,
        method: Literal["POST", "PUT", "PATCH"],
        path: str,
        body: JsonValue,
        *,
        idempotent: bool,
    ) -> JsonValue:
        """Write a resource.

        Args:
            method: HTTP method.
            path: Starts with `/`, without query string.
            body: Sent as JSON; None sends no body.
            idempotent: Whether the call may be replayed after an ambiguous failure.

        Returns:
            The decoded body, or None when a successful response has an empty body (`204`).

        Raises:
            TransportError: The path is refused, the call failed or the body is not JSON.
        """
        request = self._build(method, path, body=body)
        return self._exchange(request, idempotent=idempotent)

    def _build(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, str | int] | None = None,
        body: JsonValue = None,
    ) -> httpx.Request:
        """Build the request, refusing an unsafe path first."""
        _check_path(method, path)
        try:
            return self._client.build_request(
                method,
                self._base_url + path,
                params=dict(params) if params else None,
                json=body,
                headers=self._headers,
            )
        except httpx.InvalidURL:
            raise TransportError(f"{method} refused: invalid URL") from None

    def _exchange(self, request: httpx.Request, *, idempotent: bool) -> JsonValue:
        response = send_with_retry(
            self._client,
            request,
            policy=self._policy,
            idempotent=idempotent,
            sleep=self._sleep,
        )
        if not response.is_success:
            raise request_error(request, f"status {response.status_code}")
        if not response.content:
            return None
        try:
            payload: JsonValue = response.json()
        except ValueError:
            detail = f"status {response.status_code}, body is not JSON"
            raise request_error(request, detail) from None
        return payload
