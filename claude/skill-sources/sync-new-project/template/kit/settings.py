"""Deployment settings read from environment variables. No I/O."""

from collections.abc import Mapping
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from kit.runner.write_mode import WriteMode


class Settings(BaseModel):
    """What one deployment configures; each field is the variable of the same name in upper case.

    Secrets are wrapped or left out of `repr`, and a validation error never repeats a value.
    """

    model_config = ConfigDict(frozen=True, hide_input_in_errors=True)

    sync_env: Literal["dev", "sandbox", "production"] = "dev"
    sync_write_mode: WriteMode = "dry_run"
    hubspot_access_token: SecretStr | None = None
    hubspot_portal_id: int | None = None
    hubspot_limit_per_10s: int = Field(default=100, ge=1)
    database_url: SecretStr | None = None
    file_transport: Literal["local", "sftp"] = "local"
    file_root: Path = Path("var/files")
    sftp_host: str | None = None
    sftp_port: int | None = None
    sftp_username: str | None = None
    sftp_password: SecretStr | None = None
    sftp_private_key_path: Path | None = None
    sftp_known_hosts_path: Path | None = None
    erp_base_url: str | None = Field(default=None, repr=False)  # may carry credentials
    erp_api_token: SecretStr | None = None

    @classmethod
    def from_env(cls, environ: Mapping[str, str]) -> Self:
        """Read the settings from environment variables.

        Args:
            environ: Variables of the process; an empty value is read as unset.

        Returns:
            The validated settings.

        Raises:
            pydantic.ValidationError: A value has the wrong type or is not an allowed one.
        """
        values = {name: environ.get(name.upper()) for name in cls.model_fields}
        return cls.model_validate({name: value for name, value in values.items() if value})
