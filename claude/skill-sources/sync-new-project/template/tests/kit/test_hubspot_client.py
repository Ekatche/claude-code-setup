"""HubSpot client: token, paths, single-record calls."""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from kit.errors import HubSpotError, TransportError
from kit.hubspot.client import HubSpotClient
from tests.kit.hubspot_support import (
    TOKEN,
    FakeTime,
    body_of,
    make,
    refusal,
)


@pytest.mark.parametrize("value", ["..", ".", "a/b", "a?b", "a%2Fb", ""])
def test_an_unsafe_path_value_is_refused_before_any_request(value: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request expected")

    client = make(handler)
    now = datetime.now(UTC)
    calls: list[Callable[[], object]] = [
        lambda: client.update(value, "1", {}),
        lambda: client.update("companies", value, {}),
        lambda: client.batch_upsert(value, "k", []),
        lambda: client.batch_read_by_key(value, None, ["1"], []),
        lambda: list(client.search_modified_since(value, now, now, [])),
    ]
    for call in calls:
        with pytest.raises(HubSpotError) as error:
            call()
        assert error.value.category == "invalid_path_value"


def test_update_patches_one_record_and_is_not_replayed() -> None:
    seen: list[tuple[str, str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path, body_of(request)))
        return httpx.Response(502)

    with pytest.raises(TransportError):
        make(handler).update("companies", "12", {"name": "Acme", "phone": None})
    assert seen == [
        ("PATCH", "/crm/objects/2026-09/companies/12", {"properties": {"name": "Acme"}})
    ]


def test_update_raises_on_a_refusal() -> None:
    with pytest.raises(HubSpotError) as error:
        make(lambda request: refusal(409, "CONFLICT")).update("companies", "12", {"name": "A"})
    assert (error.value.status, error.value.category) == (409, "conflict")


def test_account_id_is_read_from_the_account_details() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert (request.method, request.url.path) == ("GET", "/account-info/2026-09/details")
        return httpx.Response(200, json={"portalId": 4242, "accountType": "SANDBOX"})

    assert make(handler).account_id() == 4242


@pytest.mark.parametrize("token", ["", "two words", "clé", "line\nbreak"])
def test_a_token_that_cannot_be_sent_is_refused_without_being_echoed(token: str) -> None:
    with pytest.raises(TransportError) as error:
        HubSpotClient(token)
    assert str(error.value) == "invalid_token"


def test_close_closes_only_the_client_it_built() -> None:
    given = httpx.Client()
    HubSpotClient(TOKEN, client=given).close()
    assert not given.is_closed
    own = HubSpotClient(TOKEN)
    own.close()
    with pytest.raises(RuntimeError):
        own.account_id()
    given.close()


def test_a_retried_request_counts_against_the_rate_limit() -> None:
    time = FakeTime()
    sent_at: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent_at.append(time.now)
        if len(sent_at) == 1:
            return httpx.Response(502)
        return httpx.Response(200, json={"portalId": 1})

    client = HubSpotClient(
        TOKEN,
        per_10s=1,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        clock=time.clock,
        sleep=time.sleep,
    )
    client.account_id()
    assert sent_at == [0.0, pytest.approx(10.0)]
