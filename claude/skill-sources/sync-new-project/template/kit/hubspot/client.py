"""HubSpot CRM over HTTP, with client-side throttling and the retry rules of `kit.http.retry`."""

import re
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

import httpx
from pydantic import BaseModel, ValidationError

from kit.contracts.models import TargetValues
from kit.errors import HubSpotError, TransportError
from kit.http.retry import RetryPolicy, send_with_retry
from kit.hubspot.limiter import RateLimiter
from kit.hubspot.port import HubSpotRecord, UpsertInput, UpsertOutcome
from kit.observability.log import get_logger

_BASE_URL = "https://api.hubapi.com"
_API_VERSION = "2026-09"
_BATCH_SIZE = 100
_SEARCH_PAGE_SIZE = 200
_SEARCH_CEILING = 10_000
_MERGED_IDS = "hs_merged_object_ids"
# Refusals of a whole batch that one of its inputs can cause.
_SPLITTABLE = (400, 409)

_CONNECT_TIMEOUT_SECONDS = 10.0
_READ_TIMEOUT_SECONDS = 30.0
_WRITE_TIMEOUT_SECONDS = 30.0
_POOL_TIMEOUT_SECONDS = 10.0

_SAFE_SEGMENT = re.compile(r"[A-Za-z0-9._~-]+")
_SENDABLE_TOKEN = re.compile(r"[!-~]+")
_CATEGORY = re.compile(r"[A-Za-z0-9_]{1,64}")

_logger = get_logger(__name__)


class _Record(BaseModel):
    id: str
    properties: dict[str, str | None]
    updatedAt: datetime
    new: bool = False
    objectWriteTraceId: str | None = None

    def merged_from(self) -> tuple[str, ...]:
        return tuple(part for part in (self.properties.get(_MERGED_IDS) or "").split(";") if part)


class _Error(BaseModel):
    category: str | None = None
    context: dict[str, object] = {}


class _Batch(BaseModel):
    results: list[_Record]
    errors: list[_Error] = []


class _Next(BaseModel):
    after: str


class _Paging(BaseModel):
    next: _Next | None = None


class _Page(BaseModel):
    total: int
    results: list[_Record]
    paging: _Paging | None = None


class _Account(BaseModel):
    portalId: int


@dataclass(frozen=True)
class _Query:
    """What stays the same across the windows of one search."""

    path: str
    modified: str
    properties: tuple[str, ...]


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
        return _parse(_Account, self._send("GET", path, None, idempotent=True)).portalId

    def batch_upsert(
        self, object_type: str, id_property: str, inputs: Sequence[UpsertInput]
    ) -> list[UpsertOutcome]:
        """See `HubSpotPort.batch_upsert`. A refused record gets its own error outcome."""
        path = f"{_objects(object_type)}/batch/upsert"
        # Splitting a refused batch would write both records of a repeated key.
        if len({item.key for item in inputs}) != len(inputs):
            raise HubSpotError(400, "duplicate_in_batch")
        return [
            outcome
            for start in range(0, len(inputs), _BATCH_SIZE)
            for outcome in self._upsert(path, id_property, inputs[start : start + _BATCH_SIZE])
        ]

    def batch_read_by_key(
        self,
        object_type: str,
        id_property: str | None,
        keys: Sequence[str],
        properties: Sequence[str],
    ) -> dict[str, dict[str, str | None]]:
        """See `HubSpotPort.batch_read_by_key`."""
        path = f"{_objects(object_type)}/batch/read"
        wanted = dict.fromkeys([*properties, _MERGED_IDS])
        if id_property is not None:
            wanted[id_property] = None
        unique = list(dict.fromkeys(keys))
        found: dict[str, dict[str, str | None]] = {}
        for start in range(0, len(unique), _BATCH_SIZE):
            chunk = unique[start : start + _BATCH_SIZE]
            body: dict[str, object] = {
                "inputs": [{"id": key} for key in chunk],
                "properties": list(wanted),
                "propertiesWithHistory": [],
            }
            if id_property is not None:
                body["idProperty"] = id_property
            response = self._send("POST", path, body, idempotent=True)
            for key, record in _attribute(chunk, id_property, response):
                found[key] = {name: record.properties.get(name) for name in properties}
        return found

    def update(self, object_type: str, hubspot_id: str, values: TargetValues) -> None:
        """See `HubSpotPort.update`. Not replayed after an ambiguous failure."""
        path = f"{_objects(object_type)}/{_segment(hubspot_id)}"
        body: dict[str, object] = {"properties": _writable(values)}
        _check(self._send("PATCH", path, body, idempotent=False))

    def search_modified_since(
        self, object_type: str, since: datetime, until: datetime, properties: Sequence[str]
    ) -> Iterator[HubSpotRecord]:
        """See `HubSpotPort.search_modified_since`.

        Raises:
            ValueError: A bound has no timezone.
            HubSpotError: `search_window_too_dense` when one millisecond reaches the ceiling.
        """
        if since.tzinfo is None or until.tzinfo is None:
            raise ValueError("search bounds need a timezone")
        modified = "hs_lastmodifieddate"
        if object_type in ("contacts", "0-1"):
            modified = "lastmodifieddate"
        query = _Query(f"{_objects(object_type)}/search", modified, tuple(properties))
        start, end = int(since.timestamp() * 1000), int(until.timestamp() * 1000)
        if start < end:
            yield from self._search(query, start, end)

    def _upsert(
        self, path: str, id_property: str, inputs: Sequence[UpsertInput]
    ) -> list[UpsertOutcome]:
        """Write one batch, halving it until a refusal is pinned on one input."""
        body: dict[str, object] = {
            "inputs": [
                {
                    "id": item.key,
                    "idProperty": id_property,
                    "objectWriteTraceId": str(position),
                    "properties": _writable(item.values),
                }
                for position, item in enumerate(inputs)
            ]
        }
        response = self._send("POST", path, body, idempotent=True)
        if response.status_code not in _SPLITTABLE:
            return _outcomes(inputs, id_property, _parse(_Batch, response))
        if len(inputs) == 1:
            code = _category(response)
            _log_rejected(code, response.status_code)
            return [UpsertOutcome(inputs[0].key, None, False, code)]
        half = len(inputs) // 2
        first = self._upsert(path, id_property, inputs[:half])
        return first + self._upsert(path, id_property, inputs[half:])

    def _search(self, query: _Query, start: int, end: int) -> Iterator[HubSpotRecord]:
        """Page through `[start, end)` milliseconds, halving a window that hits the ceiling."""
        page = self._search_page(query, start, end, None)
        if page.total >= _SEARCH_CEILING:
            if end - start <= 1:
                raise HubSpotError(400, "search_window_too_dense")
            middle = (start + end) // 2
            yield from self._search(query, start, middle)
            yield from self._search(query, middle, end)
            return
        while True:
            for record in page.results:
                yield HubSpotRecord(
                    record.id,
                    {name: record.properties.get(name) for name in query.properties},
                    record.updatedAt,
                    record.merged_from(),
                )
            if page.paging is None or page.paging.next is None:
                return
            page = self._search_page(query, start, end, page.paging.next.after)

    def _search_page(self, query: _Query, start: int, end: int, after: str | None) -> _Page:
        filters = [
            {"propertyName": query.modified, "operator": operator, "value": str(bound)}
            for operator, bound in (("GTE", start), ("LT", end))
        ]
        body: dict[str, object] = {
            "filterGroups": [{"filters": filters}],
            "sorts": [{"propertyName": query.modified, "direction": "ASCENDING"}],
            "properties": list(dict.fromkeys([*query.properties, _MERGED_IDS])),
            "limit": _SEARCH_PAGE_SIZE,
        }
        if after is not None:
            body["after"] = after
        response = self._send("POST", query.path, body, idempotent=True, kind="search")
        return _parse(_Page, response)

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
        self._limiter.acquire(kind)
        response = send_with_retry(
            self._client, request, policy=self._policy, idempotent=idempotent, sleep=self._sleep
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


def _writable(values: TargetValues) -> dict[str, str]:
    """Drop the missing values: only an explicit empty string clears a property."""
    return {name: value for name, value in values.items() if value is not None}


def _code(category: str | None, status: int) -> str:
    """Turn an API category into a code, refusing anything that could carry data."""
    if category and _CATEGORY.fullmatch(category):
        return category.lower()
    return f"http_{status}"


def _category(response: httpx.Response) -> str:
    if response.status_code in (401, 403):
        return "auth"
    try:
        category = _Error.model_validate_json(response.content).category
    except ValidationError:
        category = None
    return _code(category, response.status_code)


def _check(response: httpx.Response) -> None:
    if not response.is_success:
        raise HubSpotError(response.status_code, _category(response))


def _parse[Model: BaseModel](model: type[Model], response: httpx.Response) -> Model:
    """Validate a successful body."""
    _check(response)
    try:
        return model.model_validate_json(response.content)
    except ValidationError:
        # The validation error quotes the values: it is not chained.
        raise HubSpotError(response.status_code, "invalid_response") from None


def _normalized(id_property: str | None, value: str) -> str:
    """HubSpot lowercases email addresses; every other key is compared as it is."""
    return value.casefold() if id_property == "email" else value


def _outcomes(
    inputs: Sequence[UpsertInput], id_property: str, batch: _Batch
) -> list[UpsertOutcome]:
    """Match results and errors to inputs by key or trace id: their order is not guaranteed."""
    by_key = {
        _normalized(id_property, value): record
        for record in batch.results
        if (value := record.properties.get(id_property)) is not None
    }
    by_trace = {record.objectWriteTraceId: record for record in batch.results}
    errors: dict[str, str] = {}
    for error in batch.errors:
        traces = error.context.get("objectWriteTraceId")
        for trace in traces if isinstance(traces, list) else []:
            errors[str(trace)] = _code(error.category, 207)
    outcomes = []
    for position, item in enumerate(inputs):
        record = by_key.get(_normalized(id_property, item.key)) or by_trace.get(str(position))
        if record is not None:
            outcomes.append(UpsertOutcome(item.key, record.id, record.new, None))
            continue
        code = errors.get(str(position), "no_result")
        _log_rejected(code, 207)
        outcomes.append(UpsertOutcome(item.key, None, False, code))
    return outcomes


def _attribute(
    keys: Sequence[str], id_property: str | None, response: httpx.Response
) -> Iterator[tuple[str, _Record]]:
    """Pair each read record with the requested keys it answers."""
    batch = _parse(_Batch, response)
    for error in batch.errors:
        # A missing record is an absent key; anything else must not look like one.
        if error.category != "OBJECT_NOT_FOUND":
            raise HubSpotError(response.status_code, _code(error.category, response.status_code))
    for record in batch.results:
        if id_property is None:
            answered = {record.id, *record.merged_from()}
        else:
            answered = {_normalized(id_property, record.properties.get(id_property) or "")}
        matched = [key for key in keys if _normalized(id_property, key) in answered]
        # An unattributed record would be read as absent, then overwritten.
        if not matched:
            raise HubSpotError(response.status_code, "unmatched_result")
        for key in matched:
            if id_property is None and key != record.id:
                fields = {"requested_id": key, "hubspot_id": record.id}
                _logger.warning("hubspot_record_merged", extra={"fields": fields})
            yield key, record


def _log_rejected(code: str, status: int) -> None:
    fields = {"category": code, "status": status}
    _logger.warning("hubspot_row_rejected", extra={"fields": fields})
