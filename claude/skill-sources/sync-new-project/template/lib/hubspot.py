"""HubSpot CRM calls: batch upsert, search and the account check."""

import re
import time
from collections.abc import Iterator, Sequence
from datetime import datetime
from typing import Any

import httpx

from lib.config import ConfigError, Outage, env
from lib.hubspot_send import Sleep, describe, json_body, safe, send

_VERSION = "2026-09"
_BATCH_SIZE = 100
_PAGE_SIZE = 200
# Refusals of a whole batch that one of its rows can cause.
_SPLITTABLE = (400, 409)

Record = tuple[int, dict[str, str]]


def client() -> httpx.Client:
    """Build the HTTP client from `HUBSPOT_TOKEN`, with bounded waits."""
    token = env("HUBSPOT_TOKEN")
    # The HTTP library quotes a header it cannot send, token included.
    if not re.fullmatch(r"[!-~]+", token):
        raise ConfigError("HUBSPOT_TOKEN holds a space or a special character: paste it again")
    return httpx.Client(
        base_url="https://api.hubapi.com",
        headers={"Authorization": f"Bearer {token}"},
        timeout=httpx.Timeout(30.0, connect=10.0),
    )


def check_portal(api: httpx.Client, sleep: Sleep = time.sleep) -> None:
    """Refuse to work on another account than `HUBSPOT_PORTAL_ID`.

    Raises:
        ConfigError: The token belongs to another account, or the account cannot be read.
    """
    expected = env("HUBSPOT_PORTAL_ID").strip()
    response = send(api, "GET", f"/account-info/{_VERSION}/details", None, sleep)
    if not response.is_success:
        raise ConfigError(
            f"HubSpot did not give the account details ({describe(response)}): check the scopes "
            "of the private app"
        )
    if str(json_body(response).get("portalId")) != expected:
        raise ConfigError(
            "HUBSPOT_TOKEN opens another account than HUBSPOT_PORTAL_ID: check both in .env"
        )


def _refused(
    batch: Sequence[Record], id_property: str, body: dict[str, Any]
) -> list[tuple[int, str]]:
    """Match the answer to the rows by trace id or key; a row without a result is refused."""
    results = body.get("results", [])
    traces = {result.get("objectWriteTraceId") for result in results}
    keys = {str(result.get("properties", {}).get(id_property)).casefold() for result in results}
    reasons: dict[str, str] = {}
    for error in body.get("errors", []):
        for trace in error.get("context", {}).get("objectWriteTraceId", []):
            reasons[str(trace)] = safe(error.get("category")) or "unknown category"
    refused = []
    for position, (line, properties) in enumerate(batch):
        trace = str(position)
        if trace in reasons:
            refused.append((line, f"HubSpot refused the row: {reasons[trace]}"))
        elif trace not in traces and properties[id_property].casefold() not in keys:
            refused.append((line, "HubSpot gave no result for the row: check it in HubSpot"))
    return refused


def _upsert_batch(
    api: httpx.Client, object_name: str, id_property: str, batch: Sequence[Record], sleep: Sleep
) -> list[tuple[int, str]]:
    """Write one batch; when it is refused as a whole, send its rows one by one."""
    inputs = [
        {
            "id": properties[id_property],
            "idProperty": id_property,
            "objectWriteTraceId": str(position),
            "properties": properties,
        }
        for position, (_, properties) in enumerate(batch)
    ]
    path = f"/crm/objects/{_VERSION}/{object_name}/batch/upsert"
    response = send(api, "POST", path, {"inputs": inputs}, sleep)
    if response.status_code in _SPLITTABLE:
        if len(batch) > 1:
            return [
                refusal
                for row in batch
                for refusal in _upsert_batch(api, object_name, id_property, [row], sleep)
            ]
        category = safe(json_body(response).get("category")) or f"HTTP {response.status_code}"
        return [(batch[0][0], f"HubSpot refused the row: {category}")]
    if not response.is_success:
        raise ConfigError(
            f"HubSpot refused the write on {object_name} ({describe(response)}): check the "
            "object and the properties of the mapping"
        )
    return _refused(batch, id_property, json_body(response))


def upsert(
    api: httpx.Client,
    object_name: str,
    id_property: str,
    records: Sequence[Record],
    sleep: Sleep = time.sleep,
) -> list[tuple[int, str]]:
    """Create or update records by `id_property`, 100 at a time.

    Args:
        api: Client from `client()`.
        object_name: HubSpot object, such as `companies`.
        id_property: Unique property used as key.
        records: Line number and properties of each row, key included.
        sleep: Waits the given number of seconds.

    Returns:
        Line number and reason of each refused row.
    """
    refused: list[tuple[int, str]] = []
    for start in range(0, len(records), _BATCH_SIZE):
        batch = records[start : start + _BATCH_SIZE]
        refused += _upsert_batch(api, object_name, id_property, batch, sleep)
    return refused


def _search_body(
    modified: str, start: str, last_id: int, properties: Sequence[str]
) -> dict[str, object]:
    """Ask for the records changed since `start` whose id is above `last_id`."""
    filters = [{"propertyName": modified, "operator": "GTE", "value": start}]
    if last_id:
        filters.append({"propertyName": "hs_object_id", "operator": "GT", "value": str(last_id)})
    return {
        "filterGroups": [{"filters": filters}],
        "sorts": [{"propertyName": "hs_object_id", "direction": "ASCENDING"}],
        "properties": list(properties),
        "limit": _PAGE_SIZE,
    }


def modified_since(
    api: httpx.Client,
    object_name: str,
    properties: Sequence[str],
    since: datetime,
    sleep: Sleep = time.sleep,
) -> Iterator[dict[str, str | None]]:
    """Give the properties of the records modified since a date, paged by record id."""
    modified = "lastmodifieddate" if object_name == "contacts" else "hs_lastmodifieddate"
    path = f"/crm/objects/{_VERSION}/{object_name}/search"
    start = str(int(since.timestamp() * 1000))
    last_id = 0
    while True:
        body = _search_body(modified, start, last_id, properties)
        response = send(api, "POST", path, body, sleep)
        if not response.is_success:
            raise ConfigError(
                f"HubSpot refused the search on {object_name} ({describe(response)}): check the "
                "mapping and the scopes of the private app"
            )
        page = json_body(response)
        results = page["results"]
        for record in results:
            yield {name: record["properties"].get(name) for name in properties}
        if not results or page["total"] <= len(results):
            return
        highest = max(int(record["id"]) for record in results)
        # A filter that is not applied would repeat the same page forever.
        if highest <= last_id:
            raise Outage(f"HubSpot search on {object_name} does not advance: try again later")
        last_id = highest
