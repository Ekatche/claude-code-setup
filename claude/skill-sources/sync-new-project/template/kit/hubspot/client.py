"""HubSpot CRM over HTTP, with client-side throttling and the retry rules of `kit.http.retry`."""

import re
import time
from collections.abc import Callable, Iterator, Sequence
from datetime import datetime
from typing import Literal

import httpx

from kit.contracts.models import TargetValues
from kit.errors import HubSpotError, PartialUpsert, TransportError
from kit.http.retry import RetryPolicy, send_with_retry
from kit.hubspot.limiter import RateLimiter
from kit.hubspot.port import HubSpotRecord, UpsertInput, UpsertOutcome
from kit.hubspot.wire import (
    Account,
    Batch,
    Page,
    Record,
    attribute,
    category_of,
    check,
    normalize_key,
    outcomes,
    parse,
    read_body,
    search_body,
    upsert_body,
    writable,
)
from kit.observability.log import get_logger

_BASE_URL = "https://api.hubapi.com"
_API_VERSION = "2026-09"
_BATCH_SIZE = 100
# Refusals of a whole batch that one of its inputs can cause.
_SPLITTABLE = (400, 409)

_CONNECT_TIMEOUT_SECONDS = 10.0
_READ_TIMEOUT_SECONDS = 30.0
_WRITE_TIMEOUT_SECONDS = 30.0
_POOL_TIMEOUT_SECONDS = 10.0

_SAFE_SEGMENT = re.compile(r"[A-Za-z0-9._~-]+")
_SENDABLE_TOKEN = re.compile(r"[!-~]+")

_logger = get_logger(__name__)


class HubSpotClient:
    """`HubSpotPort` over the HubSpot API. Errors name a category, never a value."""

    def __init__(
        self,
        token: str,
        *,
        per_10s: int = 100,
        client: httpx.Client | None = None,
        policy: RetryPolicy = RetryPolicy(),  # noqa: B008 (frozen, safe to share)
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """Prepare the client.

        Args:
            token: Static access token of the app.
            per_10s: Calls allowed per 10 seconds outside Search.
            client: Used as given and left open. Without it, one is built with bounded waits.
            policy: Limits of the retries.
            clock: Monotonic time, in seconds.
            sleep: Waits the given number of seconds.

        Raises:
            TransportError: `invalid_token`.
        """
        if not _SENDABLE_TOKEN.fullmatch(token):
            raise TransportError("invalid_token")
        self._headers = {"Authorization": f"Bearer {token}"}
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
        self._limiter = RateLimiter(per_10s, clock=clock, sleep=sleep)

    def close(self) -> None:
        """Close the underlying client if this instance built it."""
        if self._owns_client:
            self._client.close()

    def account_id(self) -> int:
        """See `HubSpotPort.account_id`."""
        path = f"/account-info/{_API_VERSION}/details"
        return parse(Account, self._send("GET", path, None, idempotent=True)).portalId

    def batch_upsert(
        self, object_type: str, id_property: str, inputs: Sequence[UpsertInput]
    ) -> list[UpsertOutcome]:
        """See `HubSpotPort.batch_upsert`. A refused record gets its own error outcome."""
        path = f"{_objects(object_type)}/batch/upsert"
        # Splitting a refused batch would write both records of a repeated key.
        if len({normalize_key(id_property, item.key) for item in inputs}) != len(inputs):
            raise HubSpotError(400, "duplicate_in_batch")
        done: list[UpsertOutcome] = []
        try:
            for start in range(0, len(inputs), _BATCH_SIZE):
                # Extended as the answers come: a failure keeps those before it.
                done.extend(self._upsert(path, id_property, inputs[start : start + _BATCH_SIZE]))
        except Exception as error:
            if not done:
                raise
            raise PartialUpsert(done, error) from None
        return done

    def batch_read_by_key(
        self,
        object_type: str,
        id_property: str | None,
        keys: Sequence[str],
        properties: Sequence[str],
    ) -> dict[str, dict[str, str | None]]:
        """See `HubSpotPort.batch_read_by_key`."""
        path = f"{_objects(object_type)}/batch/read"
        unique = list(dict.fromkeys(keys))
        found: dict[str, dict[str, str | None]] = {}
        for start in range(0, len(unique), _BATCH_SIZE):
            chunk = unique[start : start + _BATCH_SIZE]
            for key, record in self._read(path, id_property, chunk, properties):
                if id_property is None and key != record.id:
                    fields = {"requested_id": key, "hubspot_id": record.id}
                    _logger.warning("hubspot_record_merged", extra={"fields": fields})
                found[key] = {name: record.properties.get(name) for name in properties}
        return found

    def update(self, object_type: str, hubspot_id: str, values: TargetValues) -> None:
        """See `HubSpotPort.update`. Not replayed after an ambiguous failure."""
        path = f"{_objects(object_type)}/{_segment(hubspot_id)}"
        body: dict[str, object] = {"properties": writable(values)}
        check(self._send("PATCH", path, body, idempotent=False))

    def search_modified_since(
        self, object_type: str, since: datetime, until: datetime, properties: Sequence[str]
    ) -> Iterator[HubSpotRecord]:
        """See `HubSpotPort.search_modified_since`. Pages by record id, never by offset.

        Raises:
            ValueError: A bound has no timezone.
            HubSpotError: `search_not_advancing` when a page does not move past the last id.
        """
        if since.tzinfo is None or until.tzinfo is None:
            raise ValueError("search bounds need a timezone")
        path = f"{_objects(object_type)}/search"
        modified = "hs_lastmodifieddate"
        if object_type in ("contacts", "0-1"):
            modified = "lastmodifieddate"
        start, end = int(since.timestamp() * 1000), int(until.timestamp() * 1000)
        if start >= end:
            return
        last_id: int | None = None
        while True:
            body = search_body(modified, start, end, properties, last_id)
            response = self._send("POST", path, body, idempotent=True, kind="search")
            page = parse(Page, response)
            for record in page.results:
                yield HubSpotRecord(
                    record.id,
                    {name: record.properties.get(name) for name in properties},
                    record.updatedAt,
                    record.merged_from(),
                )
            if not page.results or page.total <= len(page.results):
                return
            highest = max(int(record.id) for record in page.results)
            # A filter that is not applied would repeat the same page forever.
            if last_id is not None and highest <= last_id:
                raise HubSpotError(response.status_code, "search_not_advancing")
            last_id = highest

    def _read(
        self, path: str, id_property: str | None, keys: Sequence[str], properties: Sequence[str]
    ) -> Iterator[tuple[str, Record]]:
        """Read one batch. When a record matches no key, ask for each unanswered key alone."""
        body = read_body(id_property, keys, properties)
        response = self._send("POST", path, body, idempotent=True)
        pairs, stray = attribute(keys, id_property, response)
        yield from pairs
        if stray:
            answered = {key for key, _ in pairs}
            for key in keys:
                if key not in answered:
                    yield from self._read(path, id_property, [key], properties)

    def _upsert(
        self, path: str, id_property: str, inputs: Sequence[UpsertInput]
    ) -> Iterator[UpsertOutcome]:
        """Write one batch, halving it until a refusal is pinned on one input."""
        body = upsert_body(id_property, inputs)
        response = self._send("POST", path, body, idempotent=True)
        if response.status_code not in _SPLITTABLE:
            written = outcomes(inputs, id_property, parse(Batch, response))
            for outcome in written:
                if outcome.error is not None:
                    _log_rejected(outcome.error, 207)
            yield from written
            return
        if len(inputs) == 1:
            code = category_of(response)
            _log_rejected(code, response.status_code)
            yield UpsertOutcome(inputs[0].key, None, False, code)
            return
        half = len(inputs) // 2
        yield from self._upsert(path, id_property, inputs[:half])
        yield from self._upsert(path, id_property, inputs[half:])

    def _send(
        self,
        method: str,
        path: str,
        body: dict[str, object] | None,
        *,
        idempotent: bool,
        kind: Literal["api", "search"] = "api",
    ) -> httpx.Response:
        """Send one throttled request. The response may be a 4xx."""
        try:
            request = self._client.build_request(
                method, _BASE_URL + path, json=body, headers=self._headers
            )
        except ValueError:
            # The library error holds the offending value: it is not chained.
            raise TransportError(f"{method} refused: request cannot be encoded") from None

        def back_off(seconds: float) -> None:
            self._sleep(seconds)
            self._limiter.acquire(kind)  # the next attempt is one more call

        self._limiter.acquire(kind)
        response = send_with_retry(
            self._client, request, policy=self._policy, idempotent=idempotent, sleep=back_off
        )
        self._limiter.observe(response.headers)
        return response


def _segment(value: str) -> str:
    """Return a value that is safe in a URL path, or refuse it without echoing it."""
    if not _SAFE_SEGMENT.fullmatch(value) or value in (".", ".."):
        raise HubSpotError(400, "invalid_path_value")
    return value


def _objects(object_type: str) -> str:
    return f"/crm/objects/{_API_VERSION}/{_segment(object_type)}"


def _log_rejected(code: str, status: int) -> None:
    fields = {"category": code, "status": status}
    _logger.warning("hubspot_row_rejected", extra={"fields": fields})
