"""One HubSpot request: retries, and refusals described without their free text."""

import re
from collections.abc import Callable
from typing import Any

import httpx

from lib.config import Outage

_ATTEMPTS = 5
_MAX_WAIT_SECONDS = 60.0

Sleep = Callable[[float], None]


def json_body(response: httpx.Response) -> dict[str, Any]:
    try:
        body = response.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise Outage(f"HubSpot gave an unreadable answer ({response.status_code}): try again later")
    return body


def safe(value: object) -> str:
    """Keep an identifier of HubSpot only if it cannot carry data."""
    return value if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value) else ""


def describe(response: httpx.Response) -> str:
    """Give status, category and correlation id of a refusal, never its free text."""
    try:
        body = json_body(response)
    except Outage:
        body = {}
    parts = [str(response.status_code)]
    if safe(body.get("category")):
        parts.append(safe(body.get("category")))
    if safe(body.get("correlationId")):
        parts.append(f"correlation id {safe(body.get('correlationId'))}")
    return ", ".join(parts)


def refusal(error: dict[str, Any], fallback: str = "unknown category") -> str:
    """Say why HubSpot refused a row: category, error code and property, never its free text.

    HubSpot puts the code and the property name inside its message. They are read from there
    when they are present and left out otherwise.
    """
    text = str(error.get("message", ""))
    code = re.search(r'"error":\s*"([A-Z_]{1,64})"', text)
    name = re.search(r'"name":\s*"([A-Za-z0-9_]{1,64})"', text)
    reason = f"HubSpot refused the row: {safe(error.get('category')) or fallback}"
    if code:
        reason += f" ({code.group(1)})"
    if name:
        reason += f' on property "{name.group(1)}"'
    return reason


def _wait(response: httpx.Response | None, attempt: int) -> float:
    """Follow `Retry-After` when HubSpot gives seconds, else double the wait each time."""
    header = response.headers.get("Retry-After", "") if response is not None else ""
    seconds = float(header) if header.isdigit() else float(2 ** (attempt - 1))
    return min(seconds, _MAX_WAIT_SECONDS)


def send(api: httpx.Client, method: str, path: str, body: object, sleep: Sleep) -> httpx.Response:
    """Send one request, retrying 429, 5xx and network failures. The answer may be a 4xx.

    Raises:
        Outage: Token refused, or five failed attempts.
    """
    for attempt in range(1, _ATTEMPTS + 1):
        response = None
        try:
            response = api.request(method, path, json=body)
        except httpx.RequestError as error:
            failure = f"did not answer ({type(error).__name__})"
        else:
            if response.status_code in (401, 403):
                raise Outage(
                    f"HubSpot refused the token ({describe(response)}): check HUBSPOT_TOKEN and "
                    "the scopes of the private app"
                )
            if response.status_code != 429 and response.status_code < 500:
                return response
            failure = f"answered {describe(response)}"
        if attempt < _ATTEMPTS:
            sleep(_wait(response, attempt))
    raise Outage(f"HubSpot {failure} five times: check status.hubspot.com and the network")
