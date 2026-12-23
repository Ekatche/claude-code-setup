"""The composition root: which adapter each example flow gets."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from kit.contracts.loader import load_flows, load_mapping
from kit.contracts.models import Flow, MappingFile
from kit.errors import ContractError, TransportError
from kit.hubspot.client import HubSpotClient
from kit.mapping import transforms
from kit.runner.adapters import CsvFileSource, HubSpotSource, HubSpotTarget
from kit.settings import Settings
from kit.state.memory import InMemoryStateStore
from kit.state.postgres import PostgresStateStore
from kit.transports.rest import HttpJsonClient

from client_sync.entrypoints import composition
from client_sync.entrypoints.composition import Adapters, build_state
from client_sync.infrastructure.acme_erp import AcmeOrderTarget

ROOT = Path(__file__).resolve().parents[2]
ENVIRON = {
    "HUBSPOT_ACCESS_TOKEN": "test-token",
    "HUBSPOT_PORTAL_ID": "1",
    "ERP_BASE_URL": "http://localhost:8080",
}
SFTP = {
    "FILE_TRANSPORT": "sftp",
    "SFTP_HOST": "sftp.example.test",
    "SFTP_USERNAME": "sync",
    "SFTP_PASSWORD": "test-password",
    "SFTP_KNOWN_HOSTS_PATH": "known_hosts",
}


def _now() -> datetime:
    return datetime.now(UTC)


def example(flow_id: str) -> tuple[Flow, MappingFile]:
    flows = load_flows(ROOT / "flows.yaml").flows
    flow = next(flow for flow in flows if flow.id == flow_id)
    return flow, load_mapping(ROOT / flow.mapping)


def settings(**extra: str) -> Settings:
    return Settings.from_env({**ENVIRON, **extra})


@pytest.mark.parametrize("extra", [{}, SFTP])
def test_the_file_flow_reads_csv_and_writes_hubspot(extra: dict[str, str]) -> None:
    flow, mapping = example("acme-companies-to-hubspot")
    configured = settings(**extra)

    source = Adapters(configured).source(flow, mapping, InMemoryStateStore(_now))

    assert isinstance(source, CsvFileSource)
    assert isinstance(Adapters(configured).target(flow, mapping), HubSpotTarget)


def test_the_deal_flow_reads_hubspot_and_writes_the_erp() -> None:
    flow, mapping = example("hubspot-deals-to-acme")

    source = Adapters(settings()).source(flow, mapping, InMemoryStateStore(_now))

    assert isinstance(source, HubSpotSource)
    assert isinstance(Adapters(settings()).target(flow, mapping), AcmeOrderTarget)


def test_importing_the_composition_registers_the_project_transforms() -> None:
    assert "acme_customer_code" in transforms.names()


def test_plain_http_to_the_erp_is_refused_outside_dev() -> None:
    flow, mapping = example("hubspot-deals-to-acme")

    with pytest.raises(TransportError, match="insecure_base_url"):
        Adapters(settings(SYNC_ENV="sandbox")).target(flow, mapping)


@pytest.mark.parametrize(
    ("flow_id", "missing"),
    [
        ("acme-companies-to-hubspot", "HUBSPOT_ACCESS_TOKEN"),
        ("acme-companies-to-hubspot", "HUBSPOT_PORTAL_ID"),
        ("hubspot-deals-to-acme", "ERP_BASE_URL"),
    ],
)
def test_a_missing_variable_is_named(flow_id: str, missing: str) -> None:
    flow, mapping = example(flow_id)
    configured = Settings.from_env({k: v for k, v in ENVIRON.items() if k != missing})

    with pytest.raises(ContractError, match=missing):
        Adapters(configured).target(flow, mapping)


def test_missing_sftp_variables_are_all_named() -> None:
    flow, mapping = example("acme-companies-to-hubspot")

    with pytest.raises(ContractError) as raised:
        Adapters(settings(FILE_TRANSPORT="sftp")).source(flow, mapping, InMemoryStateStore(_now))

    assert len(raised.value.problems) == 3


def test_a_source_the_kit_has_no_adapter_for_is_refused() -> None:
    flow, mapping = example("acme-companies-to-hubspot")
    rest = flow.model_copy(update={"source": flow.source.model_copy(update={"transport": "rest"})})

    with pytest.raises(ContractError, match="rest"):
        Adapters(settings()).source(rest, mapping, InMemoryStateStore(_now))


def test_the_state_is_in_memory_only_in_dev() -> None:
    assert isinstance(build_state(settings()), InMemoryStateStore)
    stored = settings(SYNC_ENV="production", DATABASE_URL="postgresql://localhost/sync")
    assert isinstance(build_state(stored), PostgresStateStore)
    with pytest.raises(ContractError, match="DATABASE_URL"):
        build_state(settings(SYNC_ENV="sandbox"))


def test_every_flow_shares_one_hubspot_client_closed_at_the_end(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    closed: list[HubSpotClient | HttpJsonClient] = []
    monkeypatch.setattr(HubSpotClient, "close", lambda client: closed.append(client))
    monkeypatch.setattr(HttpJsonClient, "close", lambda client: closed.append(client))
    companies, companies_mapping = example("acme-companies-to-hubspot")
    deals, deals_mapping = example("hubspot-deals-to-acme")

    adapters = Adapters(settings())
    adapters.target(companies, companies_mapping)
    adapters.source(deals, deals_mapping, InMemoryStateStore(_now))
    adapters.target(deals, deals_mapping)
    adapters.target(deals, deals_mapping)
    adapters.close()

    assert [type(client) for client in closed] == [HubSpotClient, HttpJsonClient]


def test_apply_needs_a_database() -> None:
    with pytest.raises(ContractError, match="DATABASE_URL"):
        composition.open_adapters(settings(SYNC_WRITE_MODE="apply"))

    composition.open_adapters(
        settings(SYNC_WRITE_MODE="apply", DATABASE_URL="postgresql://localhost/sync")
    )
    composition.open_adapters(settings())
