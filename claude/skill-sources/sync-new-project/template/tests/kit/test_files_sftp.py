"""SFTP transport tests against a real server, described by the `SFTP_*` variables of
`.env.example`.
"""

import os
import stat
import uuid
from collections.abc import Iterator
from pathlib import Path

import paramiko
import pytest

from kit.errors import TransportError
from kit.transports import sftp
from kit.transports.sftp import SftpFileTransport

pytestmark = pytest.mark.integration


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
def session() -> Iterator[paramiko.SFTPClient]:
    """Yield a plain client, to arrange and inspect what the transport works on."""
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
        with client.open_sftp() as opened:
            yield opened


@pytest.fixture
def remote_root(session: paramiko.SFTPClient) -> Iterator[str]:
    """Yield a directory created for this test under the login directory, then remove it."""
    name = f"transport-test-{uuid.uuid4().hex}"
    session.mkdir(name)
    try:
        yield name
    finally:
        _remove_tree(session, name)


def _remove_tree(session: paramiko.SFTPClient, path: str) -> None:
    """Remove a folder and its content; links are removed, never followed."""
    for entry in session.listdir_attr(path):
        child = f"{path}/{entry.filename}"
        if stat.S_ISDIR(entry.st_mode or 0):
            _remove_tree(session, child)
        else:
            session.remove(child)
    session.rmdir(path)


@pytest.fixture
def transport(remote_root: str) -> SftpFileTransport:
    return _connect_args(remote_root, Path(os.environ["SFTP_KNOWN_HOSTS_PATH"]))


def test_write_list_read_and_move(transport: SftpFileTransport) -> None:
    data = os.urandom(200_000)

    transport.write_atomic("a.csv", data)

    assert [(item.name, item.size) for item in transport.list("*")] == [("a.csv", len(data))]
    assert transport.read("a.csv") == data
    archived = transport.move("a.csv", "processed")
    assert archived.endswith("Z_a.csv")
    assert transport.list("*") == []


def test_write_atomic_never_overwrites(transport: SftpFileTransport) -> None:
    transport.write_atomic("a.csv", b"old")

    with pytest.raises(TransportError, match="target_exists"):
        transport.write_atomic("a.csv", b"new")
    assert transport.read("a.csv") == b"old"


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


def test_missing_file_is_a_transport_error(transport: SftpFileTransport) -> None:
    with pytest.raises(TransportError, match="sftp_failed: FileNotFoundError"):
        transport.read("absent.csv")


def test_unknown_host_key_of_the_real_server_is_refused(tmp_path: Path) -> None:
    empty = tmp_path / "known_hosts"
    empty.write_text("")

    with pytest.raises(TransportError, match="unknown_host_key"):
        _connect_args(".", empty).list("*")


def _content(session: paramiko.SFTPClient, path: str) -> bytes:
    with session.open(path, "rb") as remote:
        return bytes(remote.read())


def _plant(session: paramiko.SFTPClient, path: str, data: bytes) -> None:
    with session.open(path, "wb") as remote:
        remote.write(data)


def _is_link(session: paramiko.SFTPClient, path: str) -> bool:
    return stat.S_ISLNK(session.lstat(path).st_mode or 0)


def test_write_atomic_does_not_write_through_a_linked_tmp(
    transport: SftpFileTransport, session: paramiko.SFTPClient, remote_root: str
) -> None:
    _plant(session, f"{remote_root}/victim", b"kept")
    session.symlink("victim", f"{remote_root}/a.csv.tmp")
    assert _is_link(session, f"{remote_root}/a.csv.tmp")

    transport.write_atomic("a.csv", b"new")

    assert _content(session, f"{remote_root}/victim") == b"kept"
    assert not _is_link(session, f"{remote_root}/a.csv")
    assert transport.read("a.csv") == b"new"


def test_read_refuses_a_symbolic_link(
    transport: SftpFileTransport, session: paramiko.SFTPClient, remote_root: str
) -> None:
    _plant(session, f"{remote_root}/victim", b"kept")
    session.symlink("victim", f"{remote_root}/link.csv")

    with pytest.raises(TransportError, match="not_a_file"):
        transport.read("link.csv")


@pytest.mark.parametrize("kind", ["linked_folder", "dangling_link", "file"])
def test_move_refuses_an_archive_folder_that_is_not_a_folder(
    transport: SftpFileTransport, session: paramiko.SFTPClient, remote_root: str, kind: str
) -> None:
    if kind == "file":
        _plant(session, f"{remote_root}/processed", b"x")
    else:
        session.symlink("elsewhere", f"{remote_root}/processed")
    if kind == "linked_folder":
        session.mkdir(f"{remote_root}/elsewhere")
    transport.write_atomic("a.csv", b"abc")

    with pytest.raises(TransportError, match="archive_folder_invalid"):
        transport.move("a.csv", "processed")
    assert transport.read("a.csv") == b"abc"
    if kind == "linked_folder":
        assert session.listdir(f"{remote_root}/elsewhere") == []
