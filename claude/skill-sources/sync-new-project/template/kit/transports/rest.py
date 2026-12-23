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


class HttpJsonClient:
    """Call a JSON REST API located under one base URL. TLS is always verified.

    A value placed in a path segment must be percent-encoded by the caller
    (`urllib.parse.quote(value, safe="")`), and query values go through `params`.
    """

    def __init__(
        self,
        base_url: str,
        *,
        token: str | None,
        client: httpx.Client | None = None,
        policy: RetryPolicy = RetryPolicy(),  # noqa: B008 (frozen, safe to share)
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """Prepare the client.

        Args:
            base_url: Scheme, host and optional prefix shared by every path.
            token: Sent as a bearer token; None sends no `Authorization` header.
            client: Used as given and left open. Without it, one is built with bounded waits.
            policy: Limits of the retries.
            sleep: Waits the given number of seconds between two attempts.
        """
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
        """Build the request, refusing a path that could reach another host or lose a query."""
        # A leading `//` names a host; a query in the path is dropped when `params` is given.
        if not path.startswith("/") or path.startswith("//") or "?" in path or "#" in path:
            raise TransportError(f"{method} refused: path must be '/...' without query or fragment")
        # A record id such as `../admin` must not reach another endpoint with the token.
        if any(unquote(segment) in (".", "..") for segment in path.split("/")):
            raise TransportError(f"{method} refused: path must not have '.' or '..' segments")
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
