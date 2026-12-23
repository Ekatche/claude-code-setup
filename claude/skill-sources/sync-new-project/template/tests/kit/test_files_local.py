import os
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from kit.errors import TransportError
from kit.transports import files, local
from kit.transports.files import RemoteFile, read_capped, ready_files
from kit.transports.local import LocalFileTransport

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    return inbox


def _put(root: Path, name: str, data: bytes = b"x", *, mtime: float = 1_000_000.0) -> None:
    path = root / name
    path.write_bytes(data)
    os.utime(path, (mtime, mtime))


def test_list_filters_by_pattern_and_sorts_by_date_then_name(root: Path) -> None:
    _put(root, "c.csv", b"abc", mtime=100.0)
    _put(root, "b.csv", mtime=200.0)
    _put(root, "a.csv", mtime=200.0)
    _put(root, "notes.txt")
    (root / "folder.csv").mkdir()

    found = LocalFileTransport(root).list("*.csv")

    assert [item.name for item in found] == ["c.csv", "a.csv", "b.csv"]
    assert found[0] == RemoteFile("c.csv", 3, datetime.fromtimestamp(100.0, UTC))


def test_list_and_read_ignore_symlinks_pointing_outside(root: Path, tmp_path: Path) -> None:
    (tmp_path / "outside.csv").write_bytes(b"secret")
    (root / "link.csv").symlink_to(tmp_path / "outside.csv")
    transport = LocalFileTransport(root)

    assert transport.list("*") == []
    with pytest.raises(TransportError, match="not_a_file"):
        transport.read("link.csv")


def test_read_does_not_follow_a_link_put_in_place_after_the_check(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "outside.csv").write_bytes(b"secret")
    (root / "link.csv").symlink_to(tmp_path / "outside.csv")
    regular = (tmp_path / "outside.csv").stat()
    # Any check made on the path sees a regular file, as before the swap.
    monkeypatch.setattr(Path, "lstat", lambda _: regular)

    with pytest.raises(TransportError, match="not_a_file"):
        LocalFileTransport(root).read("link.csv")


@pytest.mark.parametrize("create", [os.mkfifo, os.mkdir])
def test_read_refuses_what_is_not_a_regular_file(
    root: Path, create: Callable[[Path], None]
) -> None:
    create(root / "a.csv")

    with pytest.raises(TransportError, match="not_a_file"):
        LocalFileTransport(root).read("a.csv")


def test_write_atomic_does_not_write_through_a_linked_tmp(root: Path, tmp_path: Path) -> None:
    (tmp_path / "victim").write_bytes(b"kept")
    (root / "out.csv.tmp").symlink_to(tmp_path / "victim")

    LocalFileTransport(root).write_atomic("out.csv", b"new")

    assert (tmp_path / "victim").read_bytes() == b"kept"
    assert not (root / "out.csv").is_symlink()
    assert (root / "out.csv").read_bytes() == b"new"


@pytest.mark.parametrize("kind", ["linked_folder", "dangling_link", "file"])
def test_move_refuses_an_archive_folder_that_is_not_a_folder(
    root: Path, tmp_path: Path, kind: str
) -> None:
    elsewhere = tmp_path / "elsewhere"
    if kind == "file":
        _put(root, "processed")
    else:
        (root / "processed").symlink_to(elsewhere)
    if kind == "linked_folder":
        elsewhere.mkdir()
    _put(root, "a.csv", b"abc")

    with pytest.raises(TransportError, match="archive_folder_invalid"):
        LocalFileTransport(root).move("a.csv", "processed")
    assert (root / "a.csv").read_bytes() == b"abc"
    assert not elsewhere.exists() or list(elsewhere.iterdir()) == []


def test_missing_root_is_a_transport_error(tmp_path: Path) -> None:
    with pytest.raises(TransportError, match="io_error"):
        LocalFileTransport(tmp_path / "absent").list("*")


def test_read_returns_the_content(root: Path) -> None:
    _put(root, "a.csv", b"abc")

    assert LocalFileTransport(root).read("a.csv") == b"abc"


def test_read_refuses_a_file_over_the_cap(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(files, "MAX_FILE_BYTES", 4)
    _put(root, "big.csv", b"12345")

    with pytest.raises(TransportError, match="file_too_large"):
        LocalFileTransport(root).read("big.csv")


def test_read_capped_stops_a_stream_longer_than_announced(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(files, "MAX_FILE_BYTES", 10)
    served: list[int] = []

    def endless(size: int) -> bytes:
        served.append(size)
        return b"x" * size

    with pytest.raises(TransportError, match="file_too_large"):
        read_capped(endless)
    assert sum(served) == 11


def test_write_atomic_leaves_only_the_final_file(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    LocalFileTransport(root).write_atomic("out.csv", b"secret-content")

    assert [path.name for path in root.iterdir()] == ["out.csv"]
    assert (root / "out.csv").read_bytes() == b"secret-content"
    output = capsys.readouterr().out
    assert "out.csv" in output
    assert "secret-content" not in output


def test_write_atomic_replaces_a_stale_tmp(root: Path) -> None:
    _put(root, "out.csv.tmp", b"stale")

    LocalFileTransport(root).write_atomic("out.csv", b"new")

    assert [path.name for path in root.iterdir()] == ["out.csv"]
    assert (root / "out.csv").read_bytes() == b"new"


def test_write_atomic_never_overwrites(root: Path) -> None:
    _put(root, "out.csv", b"old")

    with pytest.raises(TransportError, match="target_exists"):
        LocalFileTransport(root).write_atomic("out.csv", b"new")
    assert (root / "out.csv").read_bytes() == b"old"


def test_write_atomic_removes_the_tmp_when_the_rename_fails(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_: object) -> None:
        raise PermissionError("denied")

    monkeypatch.setattr(local.os, "rename", fail)

    with pytest.raises(TransportError, match="io_error: PermissionError"):
        LocalFileTransport(root).write_atomic("out.csv", b"new")
    assert list(root.iterdir()) == []


def test_failed_cleanup_is_logged_and_keeps_the_original_error(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail_rename(*_: object) -> None:
        monkeypatch.setattr(Path, "unlink", fail_unlink)
        raise PermissionError("denied")

    def fail_unlink(*_: object, **__: object) -> None:
        raise OSError("busy")

    monkeypatch.setattr(local.os, "rename", fail_rename)

    with pytest.raises(TransportError, match="io_error: PermissionError"):
        LocalFileTransport(root).write_atomic("out.csv", b"new")
    assert "tmp_cleanup_failed" in capsys.readouterr().out


@pytest.mark.parametrize("folder", ["processed", "failed"])
def test_move_archives_with_a_utc_timestamp(root: Path, folder: files.ArchiveFolder) -> None:
    _put(root, "a.csv", b"abc")

    archived = LocalFileTransport(root).move("a.csv", folder)

    assert re.fullmatch(r"\d{8}T\d{6}Z_a\.csv", archived)
    assert (root / folder / archived).read_bytes() == b"abc"
    assert not (root / "a.csv").exists()


def test_move_refuses_to_overwrite_an_archive(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(local, "archive_name", lambda name: f"20260101T000000Z_{name}")
    transport = LocalFileTransport(root)
    _put(root, "a.csv", b"first")
    archived = transport.move("a.csv", "processed")
    _put(root, "a.csv", b"second")

    with pytest.raises(TransportError, match="archive_name_taken"):
        transport.move("a.csv", "processed")
    assert (root / "processed" / archived).read_bytes() == b"first"
    assert (root / "a.csv").read_bytes() == b"second"


@pytest.mark.parametrize("name", ["../x", "/etc/passwd", "a/b", "..", ".", "", "a\\b", "a\0b"])
def test_names_escaping_the_root_are_refused(root: Path, name: str) -> None:
    (root.parent / "x").write_bytes(b"outside")
    transport = LocalFileTransport(root)

    with pytest.raises(TransportError, match="invalid_name"):
        transport.read(name)
    with pytest.raises(TransportError, match="invalid_name"):
        transport.write_atomic(name, b"new")
    with pytest.raises(TransportError, match="invalid_name"):
        transport.move(name, "processed")
    assert (root.parent / "x").read_bytes() == b"outside"


def test_ready_files_drops_partial_and_young_files() -> None:
    def remote(name: str, age: int) -> RemoteFile:
        return RemoteFile(name, 1, NOW - timedelta(seconds=age))

    listed = [
        remote("old.csv", 120),
        remote("exact.csv", 60),
        remote("young.csv", 59),
        remote("upload.tmp", 120),
        remote("upload.PART", 120),
    ]

    ready = ready_files(listed, now=NOW, min_age_seconds=60)

    assert [item.name for item in ready] == ["old.csv", "exact.csv"]
