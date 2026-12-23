"""Composition root: choose and build the adapters of each flow from the settings."""

import threading
from datetime import UTC, datetime

from pydantic import SecretStr

from kit.contracts.models import Flow, MappingFile
from kit.errors import ContractError
from kit.hubspot.client import HubSpotClient
from kit.runner.adapters import CsvFileSource, HubSpotSource, HubSpotTarget
from kit.runner.ports import RecordSource, RecordTarget
from kit.settings import Settings
from kit.state.memory import InMemoryStateStore
from kit.state.port import StateStore
from kit.state.postgres import PostgresStateStore
from kit.transports.files import FileTransport
from kit.transports.local import LocalFileTransport
from kit.transports.rest import HttpJsonClient
from kit.transports.sftp import SftpFileTransport

from client_sync.domain import transforms as _transforms  # noqa: F401 (registers them)
from client_sync.infrastructure.acme_erp import AcmeOrderTarget

_SFTP_PORT = 22


def build_state(settings: Settings) -> StateStore:
    """Build the state store; without a database, memory is accepted in `dev` only.

    Args:
        settings: Settings of the deployment.

    Returns:
        The store.

    Raises:
        ContractError: `DATABASE_URL` is empty outside `dev`.
    """
    if settings.database_url is not None:
        return PostgresStateStore(settings.database_url.get_secret_value())
    if settings.sync_env == "dev":
        return InMemoryStateStore(_now)
    raise ContractError([f"DATABASE_URL is required when SYNC_ENV is {settings.sync_env}"])


def open_adapters(settings: Settings) -> "Adapters":
    """Open what the flows of one process read from and write to; the caller closes it.

    Raises:
        ContractError: The write mode is apply without a database to keep the state.
    """
    if settings.sync_write_mode == "apply" and settings.database_url is None:
        raise ContractError(["DATABASE_URL is required when SYNC_WRITE_MODE is apply"])
    return Adapters(settings)


class Adapters:
    """Sources and targets of the flows, over HTTP clients built once and shared.

    One HubSpot client means one rate limiter for every flow of the process.
    """

    def __init__(self, settings: Settings) -> None:
        """Keep the settings. No client is built yet."""
        self._settings = settings
        self._lock = threading.Lock()  # scheduled flows build their adapters from threads
        self._hubspot_client: HubSpotClient | None = None
        self._erp_client: HttpJsonClient | None = None

    def source(self, flow: Flow, mapping: MappingFile, state: StateStore) -> RecordSource:
        """Build the source of a flow.

        Args:
            flow: Flow to run.
            mapping: Mapping of the flow.
            state: Store that remembers the processed files.

        Returns:
            The source, for one run.

        Raises:
            ContractError: A variable is missing, or no adapter reads this source.
            TransportError: A value cannot be used by its transport.
        """
        source = flow.source
        if source.transport == "hubspot":
            client, account = self._hubspot()
            return HubSpotSource(client, mapping, expected_account=account)
        if source.transport in ("local", "sftp") and source.format == "csv" and source.pattern:
            return CsvFileSource(
                _files(self._settings),  # FILE_TRANSPORT chooses where files are
                source,
                state,
                flow_id=flow.id,
                mapping=mapping,
                now=_now,
            )
        raise ContractError(
            [f"{flow.id}: no adapter for a {source.transport} source of format {source.format}"]
        )

    def target(self, flow: Flow, mapping: MappingFile) -> RecordTarget:
        """Build the target of a flow: HubSpot or the ERP, as its direction says.

        Args:
            flow: Flow to run.
            mapping: Mapping of the flow.

        Returns:
            The target.

        Raises:
            ContractError: A variable is missing.
            TransportError: A value cannot be used by its transport.
        """
        if flow.direction == "erp_to_hubspot":
            client, account = self._hubspot()
            return HubSpotTarget(client, mapping, expected_account=account)
        return AcmeOrderTarget(self._erp())

    def close(self) -> None:
        """Close the clients this instance built."""
        if self._hubspot_client is not None:
            self._hubspot_client.close()
        if self._erp_client is not None:
            self._erp_client.close()

    def _hubspot(self) -> tuple[HubSpotClient, int]:
        """Give the HubSpot client, with the account it is expected to reach."""
        token = _secret(self._settings.hubspot_access_token)
        account = self._settings.hubspot_portal_id
        if token is None or account is None:
            given = {"HUBSPOT_ACCESS_TOKEN": token, "HUBSPOT_PORTAL_ID": account}
            raise ContractError(
                [f"{name} is required" for name, value in given.items() if value is None]
            )
        with self._lock:
            if self._hubspot_client is None:
                per_10s = self._settings.hubspot_limit_per_10s
                self._hubspot_client = HubSpotClient(token, per_10s=per_10s)
            return self._hubspot_client, account

    def _erp(self) -> HttpJsonClient:
        if self._settings.erp_base_url is None:
            raise ContractError(["ERP_BASE_URL is required"])
        with self._lock:
            if self._erp_client is None:
                self._erp_client = HttpJsonClient(
                    self._settings.erp_base_url,
                    token=_secret(self._settings.erp_api_token),
                    allow_insecure_http=self._settings.sync_env == "dev",
                )
            return self._erp_client


def _now() -> datetime:
    return datetime.now(UTC)


def _secret(value: SecretStr | None) -> str | None:
    return None if value is None else value.get_secret_value()


def _files(settings: Settings) -> FileTransport:
    if settings.file_transport == "local":
        return LocalFileTransport(settings.file_root)
    host = settings.sftp_host
    username = settings.sftp_username
    known_hosts = settings.sftp_known_hosts_path
    if host is None or username is None or known_hosts is None:
        given = {
            "SFTP_HOST": host,
            "SFTP_USERNAME": username,
            "SFTP_KNOWN_HOSTS_PATH": known_hosts,
        }
        raise ContractError(
            [f"{name} is required" for name, value in given.items() if value is None]
        )
    return SftpFileTransport(
        host,
        settings.sftp_port or _SFTP_PORT,
        username,
        password=_secret(settings.sftp_password),
        private_key_path=settings.sftp_private_key_path,
        root=str(settings.file_root),
        known_hosts_path=known_hosts,
    )
