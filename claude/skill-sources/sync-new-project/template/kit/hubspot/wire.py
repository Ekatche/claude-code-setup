"""Wire formats of the HubSpot API: bodies, answers and result matching. No I/O."""

import re
from collections.abc import Sequence
from datetime import datetime

import httpx
from pydantic import BaseModel, ValidationError

from kit.contracts.models import TargetValues
from kit.errors import HubSpotError
from kit.hubspot.port import UpsertInput, UpsertOutcome

_MERGED_IDS = "hs_merged_object_ids"
_RECORD_ID = "hs_object_id"
_SEARCH_PAGE_SIZE = 200
_CATEGORY = re.compile(r"[A-Za-z0-9_]{1,64}")


class Record(BaseModel):
    """A record as HubSpot returns it."""

    id: str
    properties: dict[str, str | None]
    updatedAt: datetime
    new: bool = False
    objectWriteTraceId: str | None = None

    def merged_from(self) -> tuple[str, ...]:
        """Return the ids of the records merged into this one."""
        return tuple(part for part in (self.properties.get(_MERGED_IDS) or "").split(";") if part)


class _Error(BaseModel):
    category: str | None = None
    context: dict[str, object] = {}


class Batch(BaseModel):
    """Answer of a batch call."""

    results: list[Record]
    errors: list[_Error] = []


class Page(BaseModel):
    """Answer of a search: `total` counts every record matching the query."""

    total: int
    results: list[Record]


class Account(BaseModel):
    """Account details."""

    portalId: int


def search_body(
    modified: str, start: int, end: int, properties: Sequence[str], last_id: int | None
) -> dict[str, object]:
    """Ask for the records changed in `[start, end)` milliseconds whose id is above `last_id`."""
    wanted = [(modified, "GTE", start), (modified, "LT", end)]
    if last_id is not None:
        wanted.append((_RECORD_ID, "GT", last_id))
    filters = [
        {"propertyName": name, "operator": operator, "value": str(value)}
        for name, operator, value in wanted
    ]
    return {
        "filterGroups": [{"filters": filters}],
        "sorts": [{"propertyName": _RECORD_ID, "direction": "ASCENDING"}],
        "properties": list(dict.fromkeys([*properties, _MERGED_IDS])),
        "limit": _SEARCH_PAGE_SIZE,
    }


def read_body(
    id_property: str | None, keys: Sequence[str], properties: Sequence[str]
) -> dict[str, object]:
    """Ask for the records holding `keys`, with what is needed to match them."""
    wanted = dict.fromkeys([*properties, _MERGED_IDS])
    if id_property is not None:
        wanted[id_property] = None
    body: dict[str, object] = {
        "inputs": [{"id": key} for key in keys],
        "properties": list(wanted),
        "propertiesWithHistory": [],
    }
    if id_property is not None:
        body["idProperty"] = id_property
    return body


def upsert_body(id_property: str, inputs: Sequence[UpsertInput]) -> dict[str, object]:
    """Write `inputs`, each traced by its position."""
    return {
        "inputs": [
            {
                "id": item.key,
                "idProperty": id_property,
                "objectWriteTraceId": str(position),
                "properties": writable(item.values),
            }
            for position, item in enumerate(inputs)
        ]
    }


def writable(values: TargetValues) -> dict[str, str]:
    """Drop the missing values: only an explicit empty string clears a property."""
    return {name: value for name, value in values.items() if value is not None}


def code_of(category: str | None, status: int) -> str:
    """Turn an API category into a code, refusing anything that could carry data."""
    if category and _CATEGORY.fullmatch(category):
        return category.lower()
    return f"http_{status}"


def category_of(response: httpx.Response) -> str:
    """Return the code of a refusal."""
    if response.status_code in (401, 403):
        return "auth"
    try:
        category = _Error.model_validate_json(response.content).category
    except ValidationError:
        category = None
    return code_of(category, response.status_code)


def check(response: httpx.Response) -> None:
    """Raise unless the response is a success."""
    if not response.is_success:
        raise HubSpotError(response.status_code, category_of(response))


def parse[Model: BaseModel](model: type[Model], response: httpx.Response) -> Model:
    """Validate a successful body, or raise the error of a refusal."""
    check(response)
    try:
        return model.model_validate_json(response.content)
    except ValidationError:
        # The validation error quotes the values: it is not chained.
        raise HubSpotError(response.status_code, "invalid_response") from None


def normalize_key(id_property: str | None, value: str) -> str:
    """HubSpot lowercases email addresses; every other key is compared as it is."""
    return value.casefold() if id_property == "email" else value


def outcomes(inputs: Sequence[UpsertInput], id_property: str, batch: Batch) -> list[UpsertOutcome]:
    """Match results and errors to inputs by key or trace id: their order is not guaranteed."""
    by_key = {
        normalize_key(id_property, value): record
        for record in batch.results
        if (value := record.properties.get(id_property)) is not None
    }
    by_trace = {record.objectWriteTraceId: record for record in batch.results}
    errors: dict[str, str] = {}
    for error in batch.errors:
        traces = error.context.get("objectWriteTraceId")
        for trace in traces if isinstance(traces, list) else []:
            errors[str(trace)] = code_of(error.category, 207)
    matched = []
    for position, item in enumerate(inputs):
        record = by_key.get(normalize_key(id_property, item.key)) or by_trace.get(str(position))
        if record is not None:
            matched.append(UpsertOutcome(item.key, record.id, record.new, None))
            continue
        code = errors.get(str(position), "no_result")
        matched.append(UpsertOutcome(item.key, None, False, code))
    return matched


def attribute(
    keys: Sequence[str], id_property: str | None, response: httpx.Response
) -> tuple[list[tuple[str, Record]], bool]:
    """Pair each read record with the requested keys it answers.

    Returns:
        The pairs, and whether a record matched no key. The single record read for a single key
        answers it, whatever value it now holds.

    Raises:
        HubSpotError: The read failed, or a single key got several records.
    """
    batch = parse(Batch, response)
    for error in batch.errors:
        # A missing record is an absent key; anything else must not look like one.
        if error.category != "OBJECT_NOT_FOUND":
            raise HubSpotError(response.status_code, code_of(error.category, response.status_code))
    if len(keys) == 1:
        if len(batch.results) > 1:
            raise HubSpotError(response.status_code, "unmatched_result")
        return [(keys[0], record) for record in batch.results], False
    pairs: list[tuple[str, Record]] = []
    stray = False
    for record in batch.results:
        if id_property is None:
            answered = {record.id, *record.merged_from()}
        else:
            answered = {normalize_key(id_property, record.properties.get(id_property) or "")}
        matched = [key for key in keys if normalize_key(id_property, key) in answered]
        stray = stray or not matched
        pairs.extend((key, record) for key in matched)
    return pairs, stray
