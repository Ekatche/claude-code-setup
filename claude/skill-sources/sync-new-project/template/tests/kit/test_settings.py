"""Settings read from the environment."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from kit.settings import Settings

ROOT = Path(__file__).resolve().parents[2]


def test_defaults_write_nothing() -> None:
    settings = Settings.from_env({})

    assert (settings.sync_env, settings.sync_write_mode) == ("dev", "dry_run")
    assert (settings.file_transport, settings.file_root) == ("local", Path("var/files"))
    assert settings.hubspot_limit_per_10s == 100
    assert settings.hubspot_portal_id is None


def test_the_example_environment_file_loads() -> None:
    lines = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    environ = dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))

    settings = Settings.from_env(environ)

    assert settings.hubspot_portal_id is None and settings.sftp_port is None


def test_values_are_converted_to_their_types() -> None:
    settings = Settings.from_env({"HUBSPOT_PORTAL_ID": "42", "SFTP_PORT": "22"})

    assert (settings.hubspot_portal_id, settings.sftp_port) == (42, 22)


def test_repr_shows_no_secret() -> None:
    names = (
        "HUBSPOT_ACCESS_TOKEN",
        "DATABASE_URL",
        "SFTP_PASSWORD",
        "ERP_API_TOKEN",
        "ERP_BASE_URL",
    )
    settings = Settings.from_env({name: f"hidden-{name}" for name in names})

    assert "hidden-" not in repr(settings) + str(settings)


@pytest.mark.parametrize("name", ["SYNC_ENV", "SYNC_WRITE_MODE", "HUBSPOT_PORTAL_ID"])
def test_a_wrong_value_is_refused_without_being_repeated(name: str) -> None:
    with pytest.raises(ValidationError) as caught:
        Settings.from_env({name: "pasted-secret"})

    assert "pasted-secret" not in str(caught.value)


@pytest.mark.parametrize("value", ["0", "-1"])
def test_a_hubspot_limit_below_one_is_refused(value: str) -> None:
    with pytest.raises(ValidationError, match="hubspot_limit_per_10s"):
        Settings.from_env({"HUBSPOT_LIMIT_PER_10S": value})
