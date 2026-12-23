"""File transport over SFTP.

Each operation opens its own session and closes it: flows run far apart, so no connection is
left to drop between two steps, and callers have nothing to close. Host keys must already be
in the known hosts file.
"""

import builtins
import posixpath
import stat
import threading
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path

import paramiko

from kit.errors import TransportError
from kit.observability.log import get_logger
from kit.transports.files import (
    ArchiveFolder,
    RemoteFile,
    archive_name,
    check_name,
    check_size,
    matching,
    read_capped,
)

CONNECT_TIMEOUT_SECONDS = 10.0
BANNER_TIMEOUT_SECONDS = 15.0
AUTH_TIMEOUT_SECONDS = 15.0
CHANNEL_TIMEOUT_SECONDS = 15.0
OPERATION_TIMEOUT_SECONDS = 30.0

_logger = get_logger(__name__)


class _RefuseUnknownHost(paramiko.MissingHostKeyPolicy):
    """Reject a host absent from the known hosts file, and record nothing."""

    def missing_host_key(
        self, client: paramiko.SSHClient, hostname: str, key: paramiko.PKey
    ) -> None:
        raise TransportError("unknown_host_key")


@contextmanager
def _transport_errors() -> Iterator[None]:
    """Turn a library error into a `TransportError`.

    The cause is dropped: its message may hold the key path or other connection details.
    """
    try:
        yield
    except paramiko.BadHostKeyException:
        raise TransportError("host_key_mismatch") from None
    except (paramiko.SSHException, paramiko.SFTPError, OSError, EOFError, UnicodeError) as error:
        raise TransportError(f"sftp_failed: {type(error).__name__}") from None


def _open_sftp(client: paramiko.SSHClient) -> paramiko.SFTPClient:
    """Open the SFTP subsystem with every wait bounded."""
    transport = client.get_transport()
    if transport is None:
        raise TransportError("sftp_failed: not_connected")
    channel = transport.open_session(timeout=CHANNEL_TIMEOUT_SECONDS)
    channel.settimeout(OPERATION_TIMEOUT_SECONDS)
    # The subsystem request has no timeout of its own: closing the transport releases it.
    watchdog = threading.Timer(CHANNEL_TIMEOUT_SECONDS, transport.close)
    watchdog.start()
    try:
        channel.invoke_subsystem("sftp")
        return paramiko.SFTPClient(channel)
    finally:
        watchdog.cancel()


def _exists(sftp: paramiko.SFTPClient, path: str) -> bool:
    try:
        sftp.lstat(path)
    except FileNotFoundError:
        return False
    return True


def _file_size(sftp: paramiko.SFTPClient, path: str) -> int:
    """Give the size the server reports for a regular file."""
    attributes = sftp.lstat(path)
    if attributes.st_mode is None or not stat.S_ISREG(attributes.st_mode):
        raise TransportError("not_a_file")
    if attributes.st_size is None:
        raise TransportError("incomplete_attributes")
    return attributes.st_size


def _remote_files(entries: list[paramiko.SFTPAttributes]) -> Iterator[RemoteFile]:
    for entry in entries:
        if entry.st_mode is None:
            raise TransportError("incomplete_attributes")
        if not stat.S_ISREG(entry.st_mode):
            continue
        if entry.st_size is None or entry.st_mtime is None:
            raise TransportError("incomplete_attributes")
        modified_at = datetime.fromtimestamp(entry.st_mtime, UTC)
        yield RemoteFile(entry.filename, entry.st_size, modified_at)


def _ensure_folder(sftp: paramiko.SFTPClient, folder: str) -> None:
    """Create an archive folder, refusing a link or anything else under its name."""
    if not _exists(sftp, folder):
        sftp.mkdir(folder)
    mode = sftp.lstat(folder).st_mode
    if mode is None or not stat.S_ISDIR(mode):
        raise TransportError("archive_folder_invalid")


def _upload(sftp: paramiko.SFTPClient, temporary: str, target: str, data: bytes) -> None:
    # A file or a link left under this name is removed, never written through.
    with suppress(FileNotFoundError):
        sftp.remove(temporary)
    with sftp.open(temporary, "wx") as remote:  # `x` asks the server for an exclusive creation
        remote.write(data)
    # The library ignores a failure to close the file: check what the server kept.
    if _file_size(sftp, temporary) != len(data):
        raise TransportError("incomplete_write")
    # Plain SFTP rename: unlike `posix_rename`, it does not overwrite the target.
    sftp.rename(temporary, target)


def _remove_tmp(sftp: paramiko.SFTPClient, temporary: str) -> None:
    """Remove a partial file, without masking the error that led here."""
    try:
        sftp.remove(temporary)
    except FileNotFoundError:
        return
    except (paramiko.SSHException, paramiko.SFTPError, OSError, EOFError) as error:
        fields = {"file": posixpath.basename(temporary), "error_type": type(error).__name__}
        _logger.warning("tmp_cleanup_failed", extra={"fields": fields})


class SftpFileTransport:
    """`FileTransport` over one folder of an SFTP server."""

    def __init__(
        self,
        host: str,
        port: int,
        username: str,
        *,
        password: str | None,
        private_key_path: Path | None,
        root: str,
        known_hosts_path: Path,
    ) -> None:
        """Keep the connection settings; nothing is opened here.

        Args:
            host: Server name or address.
            port: Server port.
            username: Account name.
            password: Account password, if any.
            private_key_path: Private key file, if any.
            root: Remote folder holding the files.
            known_hosts_path: File listing the accepted host keys.
        """
        self._host = host
        self._port = port
        self._username = username
        self._password = password
        self._private_key_path = private_key_path
        self._root = root
        self._known_hosts_path = known_hosts_path

    def list(self, pattern: str) -> builtins.list[RemoteFile]:
        """Give the regular files matching a glob pattern, oldest first, then by name."""
        with self._session() as sftp:
            return matching(_remote_files(sftp.listdir_attr(self._root)), pattern)

    def read(self, name: str) -> bytes:
        """Give the content of a file of at most `MAX_FILE_BYTES`."""
        path = self._path(name)
        with self._session() as sftp:
            check_size(_file_size(sftp, path))
            with sftp.open(path, "rb") as remote:
                return read_capped(remote.read)

    def write_atomic(self, name: str, data: bytes) -> None:
        """Write `<name>.tmp`, then rename it. An existing `name` is never overwritten."""
        target = self._path(name)
        temporary = f"{target}.tmp"
        with self._session() as sftp:
            if _exists(sftp, target):
                raise TransportError("target_exists")
            try:
                _upload(sftp, temporary, target, data)
            except BaseException:
                _remove_tmp(sftp, temporary)
                raise
        _logger.info("file_written", extra={"fields": {"file": name, "size": len(data)}})

    def move(self, name: str, folder: ArchiveFolder) -> str:
        """Archive a file and give its archived name. An existing archive is never overwritten."""
        source = self._path(name)
        archived = archive_name(name)
        directory = posixpath.join(self._root, folder)
        target = posixpath.join(directory, archived)
        with self._session() as sftp:
            _file_size(sftp, source)
            _ensure_folder(sftp, directory)
            if _exists(sftp, target):
                raise TransportError("archive_name_taken")
            sftp.rename(source, target)
        fields = {"file": name, "folder": folder, "archived": archived}
        _logger.info("file_archived", extra={"fields": fields})
        return archived

    def _path(self, name: str) -> str:
        return posixpath.join(self._root, check_name(name))

    @contextmanager
    def _session(self) -> Iterator[paramiko.SFTPClient]:
        """Connect, yield an SFTP client and close the connection on every path."""
        client = paramiko.SSHClient()
        try:
            with _transport_errors():
                client.load_host_keys(str(self._known_hosts_path))
                client.set_missing_host_key_policy(_RefuseUnknownHost())
                self._connect(client)
                yield _open_sftp(client)
        finally:
            client.close()

    def _connect(self, client: paramiko.SSHClient) -> None:
        key_path = self._private_key_path
        client.connect(
            self._host,
            port=self._port,
            username=self._username,
            password=self._password,
            key_filename=None if key_path is None else str(key_path),
            allow_agent=False,
            look_for_keys=False,
            timeout=CONNECT_TIMEOUT_SECONDS,
            banner_timeout=BANNER_TIMEOUT_SECONDS,
            auth_timeout=AUTH_TIMEOUT_SECONDS,
            channel_timeout=CHANNEL_TIMEOUT_SECONDS,
        )
