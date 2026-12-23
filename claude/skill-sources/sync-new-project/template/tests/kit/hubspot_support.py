"""Mock HubSpot exchanges shared by the client tests."""

import json
from collections.abc import Callable
from typing import Any

import httpx

from kit.hubspot.client import HubSpotClient

TOKEN = "pat-test-token-value"


STAMP = "2026-03-01T10:00:00.000Z"


Handler = Callable[[httpx.Request], httpx.Response]


class FakeTime:
    def __init__(self) -> None:
        self.now = 0.0

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def make(handler: Handler) -> HubSpotClient:
    time = FakeTime()
    return HubSpotClient(
        TOKEN,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        clock=time.clock,
        sleep=time.sleep,
    )


def body_of(request: httpx.Request) -> Any:
    return json.loads(request.content)


def record(hubspot_id: str, **properties: str) -> dict[str, Any]:
    return {"id": hubspot_id, "properties": properties, "updatedAt": STAMP}


def batch(results: list[dict[str, Any]], status: int = 200, **extra: Any) -> httpx.Response:
    return httpx.Response(status, json={"status": "COMPLETE", "results": results, **extra})


def refusal(status: int, category: str) -> httpx.Response:
    body = {"status": "error", "category": category, "message": "secret-value was refused"}
    return httpx.Response(status, json=body)
