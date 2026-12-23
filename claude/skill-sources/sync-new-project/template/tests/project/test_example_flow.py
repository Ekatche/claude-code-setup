"""The two example flows, end to end, with every system replaced by a local one."""

import json
import os
import shutil
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from kit.contracts.loader import load_flows, load_mapping
from kit.contracts.models import Flow, MappingFile
from kit.hubspot.fake import FakeHubSpot
from kit.hubspot.port import HubSpotRecord
from kit.runner.adapters import CsvFileSource, HubSpotSource, HubSpotTarget
from kit.runner.run import run_flow
from kit.scheduler.plan import ready_to_run
from kit.state.memory import InMemoryStateStore
from kit.state.port import RunSummary
from kit.transports.local import LocalFileTransport
from kit.transports.rest import HttpJsonClient

from client_sync.infrastructure.acme_erp import AcmeOrderTarget

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "tests" / "fixtures" / "companies_sample.csv"
ACCOUNT = 1


def example(flow_id: str) -> tuple[Flow, MappingFile]:
    flows = load_flows(ROOT / "flows.yaml").flows
    flow = next(flow for flow in flows if flow.id == flow_id)
    return flow, load_mapping(ROOT / flow.mapping)


def deal() -> HubSpotRecord:
    values: dict[str, str | None] = {
        "dealname": "Example deal",
        "amount": "1200",
        "acme_order_id": None,
    }
    return HubSpotRecord("1", values, datetime.now(UTC) - timedelta(hours=1))


def order_target(erp: Callable[[httpx.Request], httpx.Response]) -> AcmeOrderTarget:
    client = HttpJsonClient(
        "https://erp.example.test",
        token=None,
        client=httpx.Client(transport=httpx.MockTransport(erp)),
    )
    return AcmeOrderTarget(client)


def test_the_company_file_reaches_hubspot(tmp_path: Path) -> None:
    flow, mapping = example("acme-companies-to-hubspot")
    (tmp_path / "incoming").mkdir()
    dropped = Path(shutil.copy(SAMPLE, tmp_path / "incoming" / "companies_sample.csv"))
    old = time.time() - 3600
    os.utime(dropped, (old, old))
    fake = FakeHubSpot(ACCOUNT)
    state = InMemoryStateStore(lambda: datetime.now(UTC))
    source = CsvFileSource(
        LocalFileTransport(tmp_path),
        flow.source,
        state,
        flow_id=flow.id,
        mapping=mapping,
        now=lambda: datetime.now(UTC),
    )
    target = HubSpotTarget(fake, mapping, expected_account=ACCOUNT)

    summary = run_flow(
        flow, mapping, source, target, state, write_mode="apply", now=datetime.now(UTC)
    )

    assert (summary.status, summary.read, summary.written, summary.rejected) == ("partial", 3, 2, 1)
    companies = fake.records["companies"]
    assert sorted(companies) == ["C001", "C002"]
    assert companies["C001"].properties["name"] == "Société Exemple"
    assert [letter.reason for letter in state.list_dead_letters(flow.id)] == ["unmapped_value"]
    assert list((tmp_path / "incoming").iterdir()) == []


def started_state(flow: Flow) -> InMemoryStateStore:
    """A state whose cursor says the flow was started before the deal changed."""
    state = InMemoryStateStore(lambda: datetime.now(UTC))
    state.set_cursor(flow.id, datetime.now(UTC) - timedelta(days=1))
    return state


def test_a_new_deal_becomes_one_order(tmp_path: Path) -> None:
    flow, mapping = example("hubspot-deals-to-acme")
    requests: list[tuple[str, str]] = []

    def erp(request: httpx.Request) -> httpx.Response:
        requests.append((request.method, request.url.path))
        if request.method == "POST":
            assert json.loads(request.content) == {"label": "Example deal", "total": "1200"}
            return httpx.Response(201, json={"id": "501"})
        return httpx.Response(200)

    fake = FakeHubSpot(ACCOUNT)
    fake.records["deals"] = {"1": deal()}
    state = started_state(flow)
    source = HubSpotSource(fake, mapping, expected_account=ACCOUNT)
    target = order_target(erp)

    def run() -> str:
        return run_flow(
            flow, mapping, source, target, state, write_mode="apply", now=datetime.now(UTC)
        ).status

    assert run() == "success"
    assert requests == [("POST", "/orders")]
    assert fake.records["deals"]["1"].properties["acme_order_id"] == "501"

    assert run() == "success"
    assert run() == "success"

    assert requests in ([("POST", "/orders")], [("POST", "/orders"), ("PUT", "/orders/501")])
    assert state.pending_write_backs(flow.id) == {}


def test_an_unreadable_creation_is_not_sent_again() -> None:
    flow, mapping = example("hubspot-deals-to-acme")
    requests: list[str] = []

    def erp(request: httpx.Request) -> httpx.Response:
        requests.append(request.method)
        return httpx.Response(201, text="Created")

    fake = FakeHubSpot(ACCOUNT)
    fake.records["deals"] = {"1": deal()}
    state = started_state(flow)
    source = HubSpotSource(fake, mapping, expected_account=ACCOUNT)
    target = order_target(erp)

    for _ in range(2):
        run_flow(flow, mapping, source, target, state, write_mode="apply", now=datetime.now(UTC))

    assert requests == ["POST"]
    assert [letter.reason for letter in state.list_dead_letters(flow.id)] == ["missing_target_id"]


@pytest.mark.parametrize("count", [10, 60])
def test_two_waiting_exports_end_with_the_newer_values(tmp_path: Path, count: int) -> None:
    flow, mapping = example("acme-companies-to-hubspot")
    (tmp_path / "incoming").mkdir()
    for name, age in (("OLD", 7200), ("NEW", 3600)):
        path = tmp_path / "incoming" / f"companies_{name}.csv"
        lines = [f"C{n};{name} {n};FR;" for n in range(count)]
        header = "customer_code;company_name;country_code;phone"
        path.write_bytes("\n".join([header, *lines]).encode("latin-1"))
        os.utime(path, (time.time() - age, time.time() - age))
    fake = FakeHubSpot(ACCOUNT)
    state = InMemoryStateStore(lambda: datetime.now(UTC))
    source = CsvFileSource(
        LocalFileTransport(tmp_path),
        flow.source,
        state,
        flow_id=flow.id,
        mapping=mapping,
        now=lambda: datetime.now(UTC),
    )
    target = HubSpotTarget(fake, mapping, expected_account=ACCOUNT)

    for _ in range(2):
        summary = run_flow(
            flow, mapping, source, target, state, write_mode="apply", now=datetime.now(UTC)
        )
        assert (summary.status, summary.written, summary.rejected) == ("success", count, 0)

    names = {record.properties["name"] for record in fake.records["companies"].values()}
    assert names == {f"NEW {n}" for n in range(count)}
    assert list((tmp_path / "incoming").iterdir()) == []
    assert len(list((tmp_path / "processed").iterdir())) == 2


def test_the_deals_still_run_after_a_weekend_without_a_company_export() -> None:
    flow, _ = example("hubspot-deals-to-acme")
    friday_evening = datetime(2026, 1, 16, 17, 45, tzinfo=UTC)
    state = InMemoryStateStore(lambda: friday_evening)
    upstream = "acme-companies-to-hubspot"
    state.record_run(
        RunSummary(upstream, friday_evening, friday_evening, "success", 0, 0, 0, 0, False)
    )

    assert ready_to_run(flow, state, now=friday_evening + timedelta(days=2, hours=6))
