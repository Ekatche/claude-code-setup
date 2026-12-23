"""HubSpot client: search."""

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from kit.errors import HubSpotError
from tests.kit.hubspot_support import Handler, body_of, make, record


def page(ids: list[str], total: int | None = None) -> httpx.Response:
    body = {"total": len(ids) if total is None else total}
    return httpx.Response(200, json={**body, "results": [record(i, name=i) for i in ids]})


SINCE = datetime(2026, 3, 1, tzinfo=UTC)


SINCE_MS = int(SINCE.timestamp() * 1000)


def window_of(body: Any) -> tuple[int, int]:
    low, high = body["filterGroups"][0]["filters"][:2]
    assert (low["operator"], high["operator"]) == ("GTE", "LT")
    return int(low["value"]), int(high["value"])


@pytest.mark.parametrize(
    ("object_type", "modified"),
    [("contacts", "lastmodifieddate"), ("companies", "hs_lastmodifieddate")],
)
def test_search_reads_a_window_sorted_by_record_id(object_type: str, modified: str) -> None:
    bodies: list[Any] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == f"/crm/objects/2026-09/{object_type}/search"
        bodies.append(body_of(request))
        return page(["1", "2"])

    until = SINCE + timedelta(seconds=10)
    found = list(make(handler).search_modified_since(object_type, SINCE, until, ["name", "city"]))
    assert [(r.hubspot_id, r.properties) for r in found] == [
        ("1", {"name": "1", "city": None}),
        ("2", {"name": "2", "city": None}),
    ]
    assert found[0].modified_at == datetime(2026, 3, 1, 10, tzinfo=UTC)
    [body] = bodies
    assert window_of(body) == (SINCE_MS, SINCE_MS + 10_000)
    assert len(body["filterGroups"][0]["filters"]) == 2
    assert body["filterGroups"][0]["filters"][0]["propertyName"] == modified
    assert body["sorts"] == [{"propertyName": "hs_object_id", "direction": "ASCENDING"}]
    assert body["limit"] == 200


class Window:
    """Records of a window, answered as HubSpot would: filtered on the id, sorted by it."""

    def __init__(self, ids: range, size: int = 200) -> None:
        self.ids = [str(i) for i in ids]
        self.size = size
        self.bodies: list[Any] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = body_of(request)
        self.bodies.append(body)
        above = [f for f in body["filterGroups"][0]["filters"] if f["operator"] == "GT"]
        after = int(above[0]["value"]) if above else 0
        matching = sorted((i for i in self.ids if int(i) > after), key=int)
        return page(matching[: self.size], len(matching))


def search(handler: Handler) -> list[str]:
    until = SINCE + timedelta(seconds=10)
    found = make(handler).search_modified_since("companies", SINCE, until, [])
    return [r.hubspot_id for r in found]


def test_search_pages_by_record_id_and_never_by_offset() -> None:
    # Ids of different lengths: "10" sorts before "9" as a string.
    window = Window(range(8, 13), size=2)
    assert search(window) == ["8", "9", "10", "11", "12"]
    assert len(window.bodies) == 3
    assert all("after" not in body for body in window.bodies)
    assert window.bodies[1]["filterGroups"][0]["filters"][2] == {
        "propertyName": "hs_object_id",
        "operator": "GT",
        "value": "9",
    }
    assert window_of(window.bodies[1]) == window_of(window.bodies[0])


def test_a_record_leaving_the_window_mid_paging_skips_no_other_record() -> None:
    window = Window(range(1, 7), size=2)

    def handler(request: httpx.Request) -> httpx.Response:
        response = window(request)
        if len(window.bodies) == 1:
            window.ids.remove("1")
        return response

    assert search(handler) == ["1", "2", "3", "4", "5", "6"]


def test_search_fails_when_a_page_does_not_move_past_the_last_id() -> None:
    with pytest.raises(HubSpotError) as error:
        search(lambda request: page(["5"], 2))
    assert error.value.category == "search_not_advancing"


def test_search_reports_the_records_merged_into_another() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        merged = record("3", hs_merged_object_ids="1;2")
        return httpx.Response(200, json={"total": 1, "results": [merged]})

    until = SINCE + timedelta(seconds=1)
    [found] = make(handler).search_modified_since("companies", SINCE, until, [])
    assert found.merged_from == ("1", "2")


def test_search_of_an_empty_window_sends_nothing() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request expected")

    assert list(make(handler).search_modified_since("companies", SINCE, SINCE, [])) == []


def test_search_refuses_a_time_without_a_zone() -> None:
    client = make(lambda request: page([], 0))
    with pytest.raises(ValueError, match="timezone"):
        list(client.search_modified_since("companies", datetime(2026, 3, 1), SINCE, []))
