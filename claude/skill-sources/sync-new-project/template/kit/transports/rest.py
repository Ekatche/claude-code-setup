"""JSON over HTTP, with a bearer token and the retry rules of `kit.http.retry`."""

import re
import time
from collections.abc import Callable, Mapping
from types import TracebackType
from typing import Literal, Self

import httpx

from kit.errors import TransportError
from kit.http.retry import RetryPolicy, request_error, send_with_retry

type JsonValue = dict[str, JsonValue] | list[JsonValue] | str | int | float | bool | None

_CONNECT_TIMEOUT_SECONDS = 10.0
_READ_TIMEOUT_SECONDS = 30.0
_WRITE_TIMEOUT_SECONDS = 30.0
_POOL_TIMEOUT_SECONDS = 10.0

# Allow-list: segments of unreserved characters, so no spelling of a separator or a dot can pass.
_SAFE_PATH = re.compile(r"(/[A-Za-z0-9._~-]+)+")
# Visible ASCII without spaces: anything else cannot be sent in a header.
_SENDABLE_TOKEN = re.compile(r"[!-~]+")


def _check_base_url(base_url: str, allow_insecure_http: bool) -> None:
    """Require a TLS URL with a host and no credential, query or fragment. Never echoed."""
    # A path appended after a query or a fragment would reach another endpoint.
    if "?" in base_url or "#" in base_url:
        raise TransportError("invalid_base_url")
    try:
        url = httpx.URL(base_url)
    except httpx.InvalidURL:
        raise TransportError("invalid_base_url") from None
    if url.scheme not in ("https", "http") or not url.host or url.userinfo:
        raise TransportError("invalid_base_url")
    if url.scheme == "http" and not allow_insecure_http:
        raise TransportError("insecure_base_url")


def _check_path(method: str, path: str) -> None:
    """Refuse a path that could reach another host or endpoint."""
    # A record id such as `..` must not reach another endpoint with the token.
    if not _SAFE_PATH.fullmatch(path) or any(part in (".", "..") for part in path.split("/")):
        raise TransportError(
            f"{method} refused: path must be '/segment' parts of unreserved characters, "
            "without '.' or '..'"
        )


class HttpJsonClient:
    """Call a JSON REST API located under one base URL. TLS is always verified.

    A value placed in a path must be made of unreserved characters only (`A-Z a-z 0-9 . _ ~ -`);
    a value holding anything else cannot be sent in a path and is refused before any request.
    Query values go through `params`.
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
            TransportError: `invalid_base_url`, `insecure_base_url` for `http` without opt-in,
                or `invalid_token`.
        """
        _check_base_url(base_url, allow_insecure_http)
        if token is not None and not _SENDABLE_TOKEN.fullmatch(token):
            raise TransportError("invalid_token")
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
            path: Starts with `/`; see the class for the allowed characters.
            params: Query parameters.

        Returns:
            The decoded body, or None when a successful response has an empty body (`204`).

        Raises:
            TransportError: The request is refused, the call failed or the body is not JSON.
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
            path: Starts with `/`; see the class for the allowed characters.
            body: Sent as JSON; None sends no body.
            idempotent: Whether the call may be replayed after an ambiguous failure.

        Returns:
            The decoded body, or None when a successful response has an empty body (`204`).

        Raises:
            TransportError: The request is refused, the call failed or the body is not JSON.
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
        except (httpx.InvalidURL, ValueError, TypeError):
            # The library error holds the offending value: it is not chained.
            raise TransportError(f"{method} refused: request cannot be encoded") from None

    def _exchange(self, request: httpx.Request, *, idempotent: bool) -> JsonValue:
        response = send_with_retry(
            self._client,
            request,
            policy=self._policy,
            idempotent=idempotent,
            sleep=self._sleep,
        )
        if not response.is_success:
            detail = f"status {response.status_code}"
            raise request_error(request, detail, status=response.status_code)
        if not response.content:
            return None
        try:
            payload: JsonValue = response.json()
        except ValueError:
            detail = f"status {response.status_code}, body is not JSON"
            raise request_error(request, detail, status=response.status_code) from None
        return payload
