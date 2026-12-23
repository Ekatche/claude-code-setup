"""What the local adapter refuses to read, write through or archive into."""

import os
from collections.abc import Callable
from pathlib import Path

import pytest

from kit.errors import TransportError
from kit.transports import local
from kit.transports.local import LocalFileTransport


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / "root" / "incoming").mkdir(parents=True)
    return tmp_path / "root"


@pytest.mark.parametrize("create", [os.mkfifo, os.mkdir])
def test_read_refuses_what_is_not_a_regular_file(
    root: Path, create: Callable[[Path], None]
) -> None:
    create(root / "incoming" / "a.csv")

    with pytest.raises(TransportError, match="not_a_file"):
        LocalFileTransport(root).read("incoming/a.csv")


def test_write_atomic_does_not_write_through_a_linked_tmp(root: Path, tmp_path: Path) -> None:
    (tmp_path / "victim").write_bytes(b"kept")
    (root / "incoming" / "out.csv.tmp").symlink_to(tmp_path / "victim")

    LocalFileTransport(root).write_atomic("incoming/out.csv", b"new")

    assert (tmp_path / "victim").read_bytes() == b"kept"
    assert not (root / "incoming" / "out.csv").is_symlink()
    assert (root / "incoming" / "out.csv").read_bytes() == b"new"


def test_write_atomic_refuses_a_tmp_linked_after_the_stale_one_was_removed(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "victim").write_bytes(b"kept")
    unlink = os.unlink
    planted: list[str] = []

    def unlink_then_plant(path: str, *, dir_fd: int) -> None:
        if planted:
            unlink(path, dir_fd=dir_fd)
            return
        planted.append(path)
        os.symlink(tmp_path / "victim", path, dir_fd=dir_fd)

    monkeypatch.setattr(local.os, "unlink", unlink_then_plant)

    with pytest.raises(TransportError, match="io_error: FileExistsError"):
        LocalFileTransport(root).write_atomic("incoming/out.csv", b"new")
    assert (tmp_path / "victim").read_bytes() == b"kept"
    assert list((root / "incoming").iterdir()) == []


@pytest.mark.parametrize("kind", ["linked_folder", "dangling_link", "file"])
def test_move_refuses_an_archive_folder_that_is_not_a_folder(
    root: Path, tmp_path: Path, kind: str
) -> None:
    elsewhere = tmp_path / "elsewhere"
    if kind == "file":
        (root / "processed").write_bytes(b"x")
    else:
        (root / "processed").symlink_to(elsewhere)
    if kind == "linked_folder":
        elsewhere.mkdir()
    (root / "incoming" / "a.csv").write_bytes(b"abc")

    with pytest.raises(TransportError, match="archive_folder_invalid"):
        LocalFileTransport(root).move("incoming/a.csv", "processed")
    assert (root / "incoming" / "a.csv").read_bytes() == b"abc"
    assert not elsewhere.exists() or list(elsewhere.iterdir()) == []
