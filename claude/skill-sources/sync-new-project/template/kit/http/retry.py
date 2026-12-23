"""Retry rules applied to every outgoing HTTP request."""

import logging
import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx

from kit.errors import TransportError
from kit.observability.log import get_logger

_TOO_MANY_REQUESTS = 429
_SERVER_ERRORS = 500

_logger = get_logger(__name__)


@dataclass(frozen=True)
class RetryPolicy:
    """Limits of the retries.

    Attributes:
        max_attempts: Total number of calls, the first one included.
        base_delay: First exponential delay, in seconds.
        max_delay: Longest wait in seconds. A server asking for more ends the retries.
    """

    max_attempts: int = 5
    base_delay: float = 0.5
    max_delay: float = 30.0


def request_error(
    request: httpx.Request, detail: str, *, status: int | None = None
) -> TransportError:
    """Build an error naming the method and the path, never the query, headers or body.

    Args:
        request: The request that failed.
        detail: What went wrong, free of any data taken from the exchange but the status.
        status: HTTP status code, when the server answered.

    Returns:
        The error to raise.
    """
    message = f"{request.method} {request.url.path} failed: {detail}"
    return TransportError(message, status=status)


def send_with_retry(
    client: httpx.Client,
    request: httpx.Request,
    *,
    policy: RetryPolicy,
    idempotent: bool,
    sleep: Callable[[float], None],
) -> httpx.Response:
    """Send a request, retrying the failures that are safe to replay.

    A `429` is retried for every request. A `5xx` or a connection error (timeouts
    included) is retried only for an idempotent request. Redirects are not followed.

    Args:
        client: Client that sends the request.
        request: Request to send.
        policy: Limits of the retries.
        idempotent: Whether replaying the request after an ambiguous failure is harmless.
        sleep: Waits the given number of seconds.

    Returns:
        The first response whose status is neither `429` nor `5xx`. It may be a `4xx`.

    Raises:
        TransportError: The request failed and is not, or no longer, retried.
    """
    attempt = 1
    while True:
        response = _send_once(client, request)
        complete = response is not None and _read_body(response)
        status = None if response is None else response.status_code
        final = status is not None and status != _TOO_MANY_REQUESTS and status < _SERVER_ERRORS
        if response is not None and complete and final:
            return response
        delay = _next_delay(response, policy, attempt, idempotent)
        if delay is None or attempt >= policy.max_attempts:
            _log(logging.ERROR, "http_failed", request, status, attempt)
            detail = "connection error" if status is None else f"status {status}"
            if final:
                detail += ", unreadable body"
            raise request_error(request, detail, status=status)
        _log(logging.WARNING, "http_retry", request, status, attempt)
        sleep(delay)
        attempt += 1


def _log(level: int, event: str, request: httpx.Request, status: int | None, attempt: int) -> None:
    """Log the only facts of an exchange that carry no data."""
    fields = {
        "method": request.method,
        "path": request.url.path,
        "status": status,
        "attempt": attempt,
    }
    _logger.log(level, event, extra={"fields": fields})


def _send_once(client: httpx.Client, request: httpx.Request) -> httpx.Response | None:
    """Return the response, its body not read yet, or None when the connection failed."""
    try:
        return client.send(request, stream=True, follow_redirects=False)
    except httpx.TransportError:
        return None
    except httpx.RequestError:
        # The library message may quote the exchange: it is not chained.
        raise request_error(request, "invalid response") from None


def _read_body(response: httpx.Response) -> bool:
    """Read the body; false when it cannot be, the status staying known."""
    try:
        response.read()
    except httpx.RequestError:  # not chained: the message may quote the exchange
        return False
    finally:
        response.close()
    return True


def _next_delay(
    response: httpx.Response | None, policy: RetryPolicy, attempt: int, idempotent: bool
) -> float | None:
    """Return the wait before the next attempt, or None when the request must not be replayed."""
    exponential = min(policy.base_delay * 2.0 ** (attempt - 1), policy.max_delay)
    if response is None or response.status_code != _TOO_MANY_REQUESTS:
        return exponential if idempotent else None
    announced = _retry_after(response.headers.get("Retry-After"))
    if announced is None:
        return exponential
    return announced if announced <= policy.max_delay else None


def _retry_after(value: str | None) -> float | None:
    """Read `Retry-After` as seconds or HTTP-date. None when absent, malformed or negative."""
    if value is None:
        return None
    try:
        seconds = float(value)
    except ValueError:
        try:
            when = parsedate_to_datetime(value)
        except (ValueError, OverflowError):
            return None
        if when.tzinfo is None:
            when = when.replace(tzinfo=UTC)
        seconds = (when - datetime.now(UTC)).total_seconds()
    return seconds if math.isfinite(seconds) and seconds >= 0 else None
