"""Names with a folder segment, over the local adapter."""

import os
import re
from pathlib import Path

import pytest

from kit.errors import TransportError
from kit.transports import local
from kit.transports.local import LocalFileTransport


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / "root" / "incoming").mkdir(parents=True)
    return tmp_path / "root"


def _put(path: Path, data: bytes = b"x", *, mtime: float = 1_000_000.0) -> None:
    path.write_bytes(data)
    os.utime(path, (mtime, mtime))


def test_list_returns_names_with_their_folder_in_order(root: Path) -> None:
    _put(root / "incoming" / "companies_2.csv", mtime=200.0)
    _put(root / "incoming" / "companies_1.csv", mtime=100.0)
    _put(root / "incoming" / "contacts.csv")
    _put(root / "companies_root.csv")
    transport = LocalFileTransport(root)

    found = transport.list("incoming/companies_*.csv")

    assert [item.name for item in found] == [
        "incoming/companies_1.csv",
        "incoming/companies_2.csv",
    ]
    assert transport.read(found[0].name) == b"x"
    assert [item.name for item in transport.list("companies_*.csv")] == ["companies_root.csv"]


@pytest.mark.parametrize(
    "pattern",
    [
        "*/a.csv",
        "inco?ing/a.csv",
        "[i]ncoming/*",
        "a/b/*.csv",
        "../*",
        "/a*",
        "incoming/",
        "",
        "a\\*",
    ],
)
def test_a_malformed_pattern_is_an_error_not_an_empty_list(root: Path, pattern: str) -> None:
    with pytest.raises(TransportError, match="invalid_pattern"):
        LocalFileTransport(root).list(pattern)


def test_a_missing_folder_lists_nothing_but_a_missing_root_fails(root: Path) -> None:
    assert LocalFileTransport(root).list("outgoing/*.csv") == []
    with pytest.raises(TransportError, match="io_error"):
        LocalFileTransport(root / "absent").list("outgoing/*.csv")


def test_a_file_that_cannot_be_read_by_name_is_counted_not_listed(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _put(root / "incoming" / "bad\\name.csv")

    assert LocalFileTransport(root).list("incoming/*") == []
    output = capsys.readouterr().out
    assert "unreadable_names_skipped" in output
    assert '"count": 1' in output
    assert "name.csv" not in output


def test_write_atomic_works_inside_an_existing_folder_only(root: Path) -> None:
    transport = LocalFileTransport(root)

    transport.write_atomic("incoming/out.csv", b"new")

    assert [path.name for path in (root / "incoming").iterdir()] == ["out.csv"]
    with pytest.raises(TransportError, match="io_error: FileNotFoundError"):
        transport.write_atomic("outgoing/out.csv", b"new")
    assert not (root / "outgoing").exists()


@pytest.mark.parametrize("target", ["elsewhere", "absent"])
def test_a_linked_folder_segment_is_refused_by_every_operation(
    root: Path, tmp_path: Path, target: str
) -> None:
    (tmp_path / "elsewhere").mkdir()
    _put(tmp_path / "elsewhere" / "a.csv")
    (root / "linked").symlink_to(tmp_path / target)
    transport = LocalFileTransport(root)

    with pytest.raises(TransportError, match="folder_invalid"):
        transport.list("linked/*")
    with pytest.raises(TransportError, match="folder_invalid"):
        transport.read("linked/a.csv")
    with pytest.raises(TransportError, match="folder_invalid"):
        transport.write_atomic("linked/b.csv", b"new")
    with pytest.raises(TransportError, match="folder_invalid"):
        transport.move("linked/a.csv", "processed")
    assert [path.name for path in (tmp_path / "elsewhere").iterdir()] == ["a.csv"]


@pytest.mark.parametrize("folder", ["processed", "failed"])
def test_move_archives_beside_the_inbox_and_the_name_reads_back(root: Path, folder: str) -> None:
    _put(root / "incoming" / "a.csv", b"abc")
    transport = LocalFileTransport(root)

    archived = transport.move("incoming/a.csv", "processed" if folder == "processed" else "failed")

    assert re.fullmatch(folder + r"/\d{8}T\d{6}Z_a\.csv", archived)
    assert (root / archived).read_bytes() == b"abc"
    assert not (root / "incoming" / folder).exists()
    assert transport.read(archived) == b"abc"
    assert [item.name for item in transport.list(f"{folder}/*_a.csv")] == [archived]


@pytest.mark.parametrize("name", ["processed/a.csv", "failed/a.csv", "Processed/a.csv"])
def test_an_archived_file_cannot_be_moved_again(root: Path, name: str) -> None:
    with pytest.raises(TransportError, match="already_archived"):
        LocalFileTransport(root).move(name, "failed")


def test_swapping_the_archive_folder_before_the_rename_moves_nothing_outside(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "elsewhere").mkdir()
    (root / "processed").mkdir()
    _put(root / "incoming" / "a.csv", b"abc")
    rename = os.rename

    def swap_then_rename(source: str, target: str, **dir_fds: int) -> None:
        rename(f"{root}/processed", f"{root}/kept")
        (root / "processed").symlink_to(tmp_path / "elsewhere")
        rename(source, target, **dir_fds)

    monkeypatch.setattr(local.os, "rename", swap_then_rename)

    LocalFileTransport(root).move("incoming/a.csv", "processed")

    assert list((tmp_path / "elsewhere").iterdir()) == []
    assert [path.read_bytes() for path in (root / "kept").iterdir()] == [b"abc"]
