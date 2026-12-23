"""SFTP transport tests.

The unmarked tests only use an in-process server on the loopback interface. The integration
tests need a real server, described by the `SFTP_*` variables of `.env.example`.
"""

import contextlib
import io
import os
import socket
import stat
import threading
import time
import uuid
from collections.abc import Iterator
from pathlib import Path

import paramiko
import pytest

from kit.errors import TransportError
from kit.transports import sftp
from kit.transports.sftp import SftpFileTransport

SECRET = "not-a-real-password"


class _StallingServer(paramiko.ServerInterface):
    """Accept the session, then never answer the request for the SFTP subsystem."""

    def __init__(self, release: threading.Event) -> None:
        self._release = release

    def check_auth_password(self, username: str, password: str) -> int:
        return int(paramiko.AUTH_SUCCESSFUL)

    def check_channel_request(self, kind: str, chanid: int) -> int:
        return int(paramiko.OPEN_SUCCEEDED)

    def check_channel_subsystem_request(self, channel: paramiko.Channel, name: str) -> bool:
        self._release.wait(10)
        return False


@pytest.fixture(scope="module")
def host_key() -> paramiko.RSAKey:
    return paramiko.RSAKey.generate(2048)


@pytest.fixture
def stalling_port(host_key: paramiko.RSAKey) -> Iterator[int]:
    """Yield the port of an in-process SSH server serving one connection."""
    release = threading.Event()
    listener = socket.create_server(("127.0.0.1", 0))
    transports: list[paramiko.Transport] = []

    def serve() -> None:
        connection, _ = listener.accept()
        transport = paramiko.Transport(connection)
        transports.append(transport)
        transport.add_server_key(host_key)
        transport.start_server(event=threading.Event(), server=_StallingServer(release))

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    yield int(listener.getsockname()[1])
    release.set()
    thread.join(5)
    for transport in transports:
        transport.close()
    listener.close()


def _known_hosts(path: Path, port: int, key: paramiko.PKey | None) -> Path:
    entries = paramiko.HostKeys()
    if key is not None:
        entries.add(f"[127.0.0.1]:{port}", key.get_name(), key)
    entries.save(str(path))
    return path


def _transport(port: int, known_hosts: Path, password: str | None = SECRET) -> SftpFileTransport:
    return SftpFileTransport(
        "127.0.0.1",
        port,
        "someone",
        password=password,
        private_key_path=None,
        root=".",
        known_hosts_path=known_hosts,
    )


def test_unknown_host_key_is_refused_and_not_recorded(stalling_port: int, tmp_path: Path) -> None:
    known_hosts = _known_hosts(tmp_path / "known_hosts", stalling_port, None)

    with pytest.raises(TransportError, match="unknown_host_key"):
        _transport(stalling_port, known_hosts).list("*")
    assert known_hosts.read_text() == ""


def test_changed_host_key_is_refused(stalling_port: int, tmp_path: Path) -> None:
    other = paramiko.RSAKey.generate(2048)
    known_hosts = _known_hosts(tmp_path / "known_hosts", stalling_port, other)

    with pytest.raises(TransportError, match="host_key_mismatch"):
        _transport(stalling_port, known_hosts).list("*")


def test_a_silent_subsystem_request_times_out(
    stalling_port: int,
    host_key: paramiko.RSAKey,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sftp, "CHANNEL_TIMEOUT_SECONDS", 0.5)
    known_hosts = _known_hosts(tmp_path / "known_hosts", stalling_port, host_key)

    started = time.monotonic()

    with pytest.raises(TransportError, match="sftp_failed") as caught:
        _transport(stalling_port, known_hosts).list("*")

    # The server itself gives up after 10 seconds: only our own timeout can be this fast.
    assert time.monotonic() - started < 5
    assert SECRET not in str(caught.value)


def test_a_silent_server_times_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sftp, "BANNER_TIMEOUT_SECONDS", 0.5)
    known_hosts = _known_hosts(tmp_path / "known_hosts", 0, None)
    with socket.create_server(("127.0.0.1", 0)) as listener:
        port = int(listener.getsockname()[1])

        with pytest.raises(TransportError, match="sftp_failed"):
            _transport(port, known_hosts).list("*")


def test_a_missing_known_hosts_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(TransportError, match="sftp_failed: FileNotFoundError"):
        _transport(1, tmp_path / "absent").list("*")


def test_names_escaping_the_root_are_refused_before_connecting(tmp_path: Path) -> None:
    transport = _transport(1, tmp_path / "absent")

    for name in ("../x", "/etc/passwd"):
        with pytest.raises(TransportError, match="invalid_name"):
            transport.read(name)
        with pytest.raises(TransportError, match="invalid_name"):
            transport.write_atomic(name, b"new")
        with pytest.raises(TransportError, match="invalid_name"):
            transport.move(name, "processed")


class _TruncatingServer:
    """Stand for an SFTP client whose server keeps fewer bytes than were sent."""

    def __init__(self) -> None:
        self.files: dict[str, int] = {}

    def lstat(self, path: str) -> paramiko.SFTPAttributes:
        if path not in self.files:
            raise FileNotFoundError(path)
        attributes = paramiko.SFTPAttributes()
        attributes.st_mode = stat.S_IFREG
        attributes.st_size = self.files[path]
        return attributes

    def open(self, path: str, mode: str) -> io.BytesIO:
        self.files[path] = 1
        return io.BytesIO()

    def remove(self, path: str) -> None:
        del self.files[path]


def test_a_truncated_upload_is_removed_and_never_renamed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = _TruncatingServer()
    transport = _transport(1, tmp_path / "known_hosts")
    monkeypatch.setattr(transport, "_session", lambda: contextlib.nullcontext(server))

    with pytest.raises(TransportError, match="incomplete_write"):
        transport.write_atomic("a.csv", b"data")
    assert server.files == {}


def test_repr_holds_no_credential(tmp_path: Path) -> None:
    assert SECRET not in repr(_transport(1, tmp_path / "known_hosts"))


def _connect_args(root: str, known_hosts: Path) -> SftpFileTransport:
    key = os.environ.get("SFTP_PRIVATE_KEY_PATH")
    return SftpFileTransport(
        os.environ["SFTP_HOST"],
        int(os.environ["SFTP_PORT"]),
        os.environ["SFTP_USERNAME"],
        password=os.environ.get("SFTP_PASSWORD") or None,
        private_key_path=Path(key) if key else None,
        root=root,
        known_hosts_path=known_hosts,
    )


@pytest.fixture
def remote_root() -> Iterator[str]:
    """Yield a directory created for this test under the login directory, then remove it."""
    name = f"transport-test-{uuid.uuid4().hex}"
    with paramiko.SSHClient() as client:
        client.load_host_keys(os.environ["SFTP_KNOWN_HOSTS_PATH"])
        client.connect(
            os.environ["SFTP_HOST"],
            port=int(os.environ["SFTP_PORT"]),
            username=os.environ["SFTP_USERNAME"],
            password=os.environ.get("SFTP_PASSWORD") or None,
            key_filename=os.environ.get("SFTP_PRIVATE_KEY_PATH") or None,
            allow_agent=False,
            look_for_keys=False,
            timeout=10,
        )
        with client.open_sftp() as session:
            session.mkdir(name)
            try:
                yield name
            finally:
                _remove_tree(session, name)


def _remove_tree(session: paramiko.SFTPClient, path: str) -> None:
    for folder in ("processed", "failed", "."):
        directory = f"{path}/{folder}"
        if folder != "." and folder not in session.listdir(path):
            continue
        for entry in session.listdir(directory):
            if entry not in ("processed", "failed"):
                session.remove(f"{directory}/{entry}")
        if folder != ".":
            session.rmdir(directory)
    session.rmdir(path)


@pytest.fixture
def transport(remote_root: str) -> SftpFileTransport:
    return _connect_args(remote_root, Path(os.environ["SFTP_KNOWN_HOSTS_PATH"]))


@pytest.mark.integration
def test_write_list_read_and_move(transport: SftpFileTransport) -> None:
    data = os.urandom(200_000)

    transport.write_atomic("a.csv", data)

    assert [(item.name, item.size) for item in transport.list("*")] == [("a.csv", len(data))]
    assert transport.read("a.csv") == data
    archived = transport.move("a.csv", "processed")
    assert archived.endswith("Z_a.csv")
    assert transport.list("*") == []


@pytest.mark.integration
def test_write_atomic_never_overwrites(transport: SftpFileTransport) -> None:
    transport.write_atomic("a.csv", b"old")

    with pytest.raises(TransportError, match="target_exists"):
        transport.write_atomic("a.csv", b"new")
    assert transport.read("a.csv") == b"old"


@pytest.mark.integration
def test_move_refuses_to_overwrite_an_archive(
    transport: SftpFileTransport, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sftp, "archive_name", lambda name: f"20260101T000000Z_{name}")
    transport.write_atomic("a.csv", b"first")
    transport.move("a.csv", "failed")
    transport.write_atomic("a.csv", b"second")

    with pytest.raises(TransportError, match="archive_name_taken"):
        transport.move("a.csv", "failed")
    assert transport.read("a.csv") == b"second"


@pytest.mark.integration
def test_missing_file_is_a_transport_error(transport: SftpFileTransport) -> None:
    with pytest.raises(TransportError, match="sftp_failed: FileNotFoundError"):
        transport.read("absent.csv")


@pytest.mark.integration
def test_unknown_host_key_of_the_real_server_is_refused(tmp_path: Path) -> None:
    empty = tmp_path / "known_hosts"
    empty.write_text("")

    with pytest.raises(TransportError, match="unknown_host_key"):
        _connect_args(".", empty).list("*")
