"""Static checks of the compose files. Docker is not needed: the files are only parsed."""

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

DOCKER = Path(__file__).parent.parent / "docker"
BASE_FILE = DOCKER / "compose.yaml"
DEV_FILE = DOCKER / "compose.dev.yaml"

_SECRET_NAME = re.compile(r"(PASSWORD|SECRET|TOKEN|API_KEY|PRIVATE_KEY)$")
_SECRET_VALUE = re.compile(r"pat-[a-z]{2}\d-|\bsk-|\bgh[pousr]_|\bAKIA|PRIVATE KEY")
# Empty, a `${VAR}` or `${VAR:-}` reference, or a fallback that is visibly a fake.
_HARMLESS = re.compile(r"(\$\{[A-Z0-9_]+(:-(dev-only-[a-z-]+)?)?\}|dev-only-[a-z-]+)?")
_URL_PASSWORD = re.compile(r"://[^/@]*?:(?P<password>(\$\{[^}]*\}|[^@$])*)@")


def _load(path: Path) -> dict[str, Any]:
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(document, dict)
    return document


def _services(path: Path) -> dict[str, dict[str, Any]]:
    services: dict[str, dict[str, Any]] = _load(path)["services"]
    return services


def _leaks(name: str, value: str) -> bool:
    if _SECRET_VALUE.search(value):
        return True
    if _SECRET_NAME.search(name):
        return not _HARMLESS.fullmatch(value)
    url = _URL_PASSWORD.search(value)
    return url is not None and not _HARMLESS.fullmatch(url["password"])


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("POSTGRES_PASSWORD", "hunter2"),
        ("HUBSPOT_ACCESS_TOKEN", "${TOKEN:-pat-eu1-0000}"),
        ("DATABASE_URL", "postgresql://sync:hunter2@db:5432/sync"),
    ],
)
def test_the_secret_pattern_catches_literal_secrets(name: str, value: str) -> None:
    assert _leaks(name, value)


def test_base_file_runs_the_database_and_the_scheduler_only() -> None:
    assert set(_services(BASE_FILE)) == {"db", "scheduler"}


def test_dev_file_adds_the_simulators() -> None:
    assert set(_services(DEV_FILE)) - set(_services(BASE_FILE)) == {"sftp", "erp-stub"}


def test_every_service_has_a_healthcheck() -> None:
    merged: dict[str, set[str]] = {}
    for path in (BASE_FILE, DEV_FILE):
        for name, service in _services(path).items():
            merged.setdefault(name, set()).update(service)

    assert [name for name, keys in merged.items() if "healthcheck" not in keys] == []


@pytest.mark.parametrize("path", [BASE_FILE, DEV_FILE], ids=lambda path: path.name)
def test_no_environment_value_is_a_secret(path: Path) -> None:
    leaking = [
        f"{service}.{name}"
        for service, definition in _services(path).items()
        for name, value in definition.get("environment", {}).items()
        if _leaks(name, str(value))
    ]

    assert leaking == []


def test_base_file_publishes_no_port() -> None:
    assert [name for name, service in _services(BASE_FILE).items() if "ports" in service] == []


def test_dev_file_publishes_on_the_loopback_only() -> None:
    ports = [port for service in _services(DEV_FILE).values() for port in service.get("ports", [])]

    assert ports
    assert [port for port in ports if not str(port).startswith("127.0.0.1:")] == []


def test_dev_scheduler_is_a_dry_run_that_cannot_leave_the_host() -> None:
    scheduler = _services(DEV_FILE)["scheduler"]
    networks = _load(DEV_FILE)["networks"]

    assert scheduler["environment"]["SYNC_ENV"] == "dev"
    assert scheduler["environment"]["SYNC_WRITE_MODE"] == "dry_run"
    assert scheduler["networks"]
    assert [name for name in scheduler["networks"] if not networks[name].get("internal")] == []


def test_the_dev_stack_is_a_project_of_its_own() -> None:
    base, dev = _load(BASE_FILE).get("name"), _load(DEV_FILE).get("name")

    assert base and dev == f"{base}-dev"


def test_local_files_of_the_scheduler_outlive_its_container() -> None:
    volumes = _services(BASE_FILE)["scheduler"].get("volumes", [])
    mounted = [volume.split(":")[0] for volume in volumes if volume.split(":")[1] == "/app/var"]

    assert mounted
    assert set(mounted) <= set(_load(BASE_FILE)["volumes"])
