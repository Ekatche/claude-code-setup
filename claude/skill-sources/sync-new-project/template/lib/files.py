"""The exchange folder: local under `FILE_ROOT`, or on the SFTP server when `SFTP_HOST` is set.

Every path is relative to that folder, such as `incoming/companies.csv`.
"""

import os
import posixpath
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from fnmatch import fnmatch
from pathlib import Path

import paramiko

from lib.config import ConfigError, Outage, UnreadableFile, env

MAX_BYTES = 50 * 1024 * 1024


class _RefuseUnknownHost(paramiko.MissingHostKeyPolicy):
    """Reject a host absent from the known hosts file, and record nothing."""

    def missing_host_key(
        self, client: paramiko.SSHClient, hostname: str, key: paramiko.PKey
    ) -> None:
        raise ConfigError(
            "the SFTP server is not in the known hosts file: add its key to SFTP_KNOWN_HOSTS_PATH"
        )


def _remote() -> bool:
    return bool(env("SFTP_HOST", ""))


def _local(path: str) -> Path:
    return Path(env("FILE_ROOT", "var")) / path


@contextmanager
def _disk(path: str) -> Iterator[None]:
    """Turn a disk error of the local exchange folder into a readable one."""
    try:
        yield
    except OSError as error:
        raise Outage(
            f"{path} under FILE_ROOT could not be read, written or moved "
            f"({type(error).__name__}): check the folder and its rights"
        ) from None


def _connect(client: paramiko.SSHClient) -> None:
    """Log in with the known hosts file as the only source of accepted host keys."""
    try:
        client.load_host_keys(env("SFTP_KNOWN_HOSTS_PATH"))
    except (OSError, ValueError, paramiko.hostkeys.InvalidHostKey):
        raise ConfigError(
            "the file named by SFTP_KNOWN_HOSTS_PATH cannot be read: fix it"
        ) from None
    client.set_missing_host_key_policy(_RefuseUnknownHost())
    port = env("SFTP_PORT", "22")
    if not port.isdigit():
        raise ConfigError("environment variable SFTP_PORT is not a number: fix it in .env")
    client.connect(
        env("SFTP_HOST"),
        port=int(port),
        username=env("SFTP_USERNAME"),
        password=env("SFTP_PASSWORD", "") or None,
        key_filename=env("SFTP_PRIVATE_KEY_PATH", "") or None,
        allow_agent=False,
        look_for_keys=False,
        timeout=10,
        banner_timeout=15,
        auth_timeout=15,
        channel_timeout=15,
    )


@contextmanager
def _sftp() -> Iterator[paramiko.SFTPClient]:
    """Open one session and close it; library errors become readable ones."""
    client = paramiko.SSHClient()
    try:
        _connect(client)
        session = client.open_sftp()
        channel = session.get_channel()
        if channel is not None:
            channel.settimeout(30)
        yield session
    except paramiko.BadHostKeyException:
        raise ConfigError(
            "the SFTP server key differs from the known hosts file: check with the server owner"
        ) from None
    except paramiko.AuthenticationException:
        raise ConfigError(
            "the SFTP server refused the login: check SFTP_USERNAME and the password or key"
        ) from None
    except (paramiko.SSHException, OSError, EOFError) as error:
        raise Outage(
            f"the SFTP transfer failed ({type(error).__name__}): check SFTP_HOST, SFTP_PORT and "
            "the folder rights"
        ) from None
    finally:
        client.close()


def _exists(sftp: paramiko.SFTPClient, path: str) -> bool:
    try:
        sftp.stat(path)
    except FileNotFoundError:
        return False
    return True


def oldest(pattern: str) -> str | None:
    """Give the oldest file matching a pattern such as `incoming/*.csv`, or `None`."""
    folder, name = posixpath.split(pattern)
    if not _remote():
        if not _local(folder).is_dir():
            raise ConfigError(f"folder {_local(folder)} does not exist: create it or fix FILE_ROOT")
        found = [(p.stat().st_mtime, p.name) for p in _local(folder).glob(name) if p.is_file()]
    else:
        with _sftp() as sftp:
            try:
                entries = sftp.listdir_attr(folder or ".")
            except FileNotFoundError:
                raise ConfigError(f"folder {folder} is missing in the SFTP login folder") from None
            found = [
                (entry.st_mtime or 0, entry.filename)
                for entry in entries
                if stat.S_ISREG(entry.st_mode or 0) and fnmatch(entry.filename, name)
            ]
    return posixpath.join(folder, min(found)[1]) if found else None


def _check_size(path: str, size: int) -> None:
    if size > MAX_BYTES:
        raise UnreadableFile(f"{path} is over the 50 MB limit: split the export into smaller files")


def read(path: str) -> bytes:
    """Give the content of a file; over 50 MB it is an `UnreadableFile`."""
    if not _remote():
        with _disk(path):
            _check_size(path, _local(path).stat().st_size)
            return _local(path).read_bytes()
    with _sftp() as sftp:
        _check_size(path, sftp.stat(path).st_size or 0)
        with sftp.open(path, "rb") as remote:
            remote.prefetch()
            return bytes(remote.read())


def write(path: str, data: bytes) -> None:
    """Write under a temporary name, then rename, so that no partial file is ever picked up."""
    temporary = f"{path}.tmp"
    if not _remote():
        with _disk(path):
            _local(path).parent.mkdir(parents=True, exist_ok=True)
            _local(temporary).write_bytes(data)
            os.replace(_local(temporary), _local(path))
        return
    with _sftp() as sftp:
        with sftp.open(temporary, "wb") as remote:
            remote.write(data)
        # The library ignores a failure to close the file: check what the server kept.
        if sftp.stat(temporary).st_size != len(data):
            raise Outage(f"{path} was only partly written on the SFTP server: run the flow again")
        sftp.rename(temporary, path)


def _stamped(name: str) -> str:
    stem, suffix = posixpath.splitext(name)
    return f"{stem}-{datetime.now():%Y%m%d%H%M%S%f}{suffix}"


def move(path: str, folder: str) -> None:
    """Move a file into another folder of the exchange; a taken name gets a timestamp."""
    name = posixpath.basename(path)
    target = posixpath.join(folder, name)
    if not _remote():
        with _disk(path):
            _local(folder).mkdir(parents=True, exist_ok=True)
            if _local(target).exists():
                target = posixpath.join(folder, _stamped(name))
            _local(path).rename(_local(target))
        return
    with _sftp() as sftp:
        if not _exists(sftp, folder):
            sftp.mkdir(folder)
        if _exists(sftp, target):
            target = posixpath.join(folder, _stamped(name))
        sftp.rename(path, target)
