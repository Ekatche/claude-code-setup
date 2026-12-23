"""The two example flows, end to end, with every system replaced by a local one."""

import json
import os
import shutil
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx

from client_sync.infrastructure.acme_erp import AcmeOrderTarget
from kit.contracts.loader import load_flows, load_mapping
from kit.contracts.models import Flow, MappingFile
from kit.hubspot.fake import FakeHubSpot
from kit.hubspot.port import HubSpotRecord
from kit.runner.adapters import CsvFileSource, HubSpotSource, HubSpotTarget
from kit.runner.run import run_flow
from kit.state.memory import InMemoryStateStore
from kit.transports.local import LocalFileTransport
from kit.transports.rest import HttpJsonClient

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "tests" / "fixtures" / "companies_sample.csv"
ACCOUNT = 1


def example(flow_id: str) -> tuple[Flow, MappingFile]:
    flows = load_flows(ROOT / "flows.yaml").flows
    flow = next(flow for flow in flows if flow.id == flow_id)
    return flow, load_mapping(ROOT / flow.mapping)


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
    fake.records["deals"] = {
        "1": HubSpotRecord(
            "1",
            {"dealname": "Example deal", "amount": "1200", "acme_order_id": None},
            datetime.now(UTC) - timedelta(hours=1),
        )
    }
    state = InMemoryStateStore(lambda: datetime.now(UTC))
    source = HubSpotSource(fake, mapping, expected_account=ACCOUNT)
    client = HttpJsonClient(
        "https://erp.example.test",
        token=None,
        client=httpx.Client(transport=httpx.MockTransport(erp)),
    )
    target = AcmeOrderTarget(client)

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
