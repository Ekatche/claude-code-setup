"""`CsvFileSource` over a local folder and the in-memory state."""

import os
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest

from kit.contracts.models import MappingFile, Source
from kit.errors import TransportError
from kit.runner.adapters import CsvFileSource
from kit.runner.ports import RejectedItem, SourceItem
from kit.state.memory import InMemoryStateStore
from kit.transports.local import LocalFileTransport

FLOW = "companies"
GOOD = b"code;name\nC1;Alpha\nC2;Beta\n"
MAPPING = MappingFile.model_validate(
    {
        "version": 1,
        "flow": FLOW,
        "object": {"hubspot": "companies", "erp": "customer"},
        "key": {"hubspot": "erp_id", "erp": "code"},
        "fields": [
            {"hubspot": "name", "erp": "name", "owner": "erp"},
            {"hubspot": "note", "erp": "note", "owner": "hubspot"},
        ],
    }
)
PARAMS = Source(transport="local", format="csv", pattern="incoming/companies_*.csv")


class Inbox:
    """A temporary root with its source and state."""

    def __init__(self, root: Path) -> None:
        self.root = root
        (root / "incoming").mkdir()
        self.state = InMemoryStateStore(lambda: datetime.now(UTC))
        self.source = CsvFileSource(
            LocalFileTransport(root),
            PARAMS,
            self.state,
            flow_id=FLOW,
            mapping=MAPPING,
            now=lambda: datetime.now(UTC),
        )

    def drop(self, name: str, data: bytes, *, age: int = 3600) -> Path:
        path = self.root / "incoming" / name
        path.write_bytes(data)
        stamp = time.time() - age
        os.utime(path, (stamp, stamp))
        return path

    def read(self) -> list[SourceItem | RejectedItem]:
        return list(self.source.read(None, datetime.now(UTC)))

    def files(self, folder: str) -> list[str]:
        path = self.root / folder
        return sorted(item.name for item in path.iterdir()) if path.exists() else []


@pytest.fixture
def inbox(tmp_path: Path) -> Inbox:
    return Inbox(tmp_path)


def rows(items: list[SourceItem | RejectedItem]) -> list[str | None]:
    return [item.row["code"] for item in items if isinstance(item, SourceItem)]


def reasons(items: list[SourceItem | RejectedItem]) -> list[str]:
    return [item.reason for item in items if isinstance(item, RejectedItem)]


def test_a_file_is_read_once_and_archived_on_success(inbox: Inbox) -> None:
    inbox.drop("companies_1.csv", GOOD)

    items = inbox.read()
    inbox.source.commit(success=True)

    assert rows(items) == ["C1", "C2"]
    assert items[0].ref.startswith("companies_1.csv@")
    assert [item.ref.rsplit(":", 1)[1] for item in items] == ["2", "3"]
    assert inbox.files("incoming") == []
    assert len(inbox.files("processed")) == 1

    inbox.drop("companies_again.csv", GOOD)
    assert inbox.read() == []
    inbox.source.commit(success=True)
    assert inbox.files("incoming") == []
    assert len(inbox.files("processed")) == 2


def test_the_same_bytes_twice_in_one_inbox_are_read_once(inbox: Inbox) -> None:
    inbox.drop("companies_1.csv", GOOD)
    inbox.drop("companies_2.csv", GOOD)

    assert rows(inbox.read()) == ["C1", "C2"]
    inbox.source.commit(success=True)
    assert inbox.files("incoming") == []


def test_a_failed_run_leaves_the_files_in_place(inbox: Inbox) -> None:
    inbox.drop("companies_1.csv", GOOD)
    inbox.read()

    inbox.source.commit(success=False)

    assert inbox.files("incoming") == ["companies_1.csv"]
    assert rows(inbox.read()) == ["C1", "C2"]


def test_commit_can_be_called_again_after_archiving(inbox: Inbox) -> None:
    inbox.drop("companies_1.csv", GOOD)
    inbox.read()

    inbox.source.commit(success=True)
    inbox.source.commit(success=True)
    inbox.source.commit(success=False)

    assert len(inbox.files("processed")) == 1


def test_partial_and_too_young_files_are_left_alone(inbox: Inbox) -> None:
    inbox.drop("companies_1.csv.tmp", GOOD)
    inbox.drop("companies_2.csv", GOOD, age=0)

    assert inbox.read() == []
    inbox.source.commit(success=True)
    assert inbox.files("incoming") == ["companies_1.csv.tmp", "companies_2.csv"]


def test_a_row_with_a_wrong_cell_count_is_rejected_alone(inbox: Inbox) -> None:
    inbox.drop("companies_1.csv", b"code;name\nC1\nC2;Beta\n")

    items = inbox.read()

    assert reasons(items) == ["malformed_row"]
    assert items[0].ref.endswith(":2")
    assert rows(items) == ["C2"]


@pytest.mark.parametrize(
    ("data", "reason"),
    [
        (b"code;name\nC1;\xff\n", "undecodable_file"),
        (b"", "missing_header"),
        (b"code;code\nC1;C2\n", "duplicate_header"),
        (b'code;name\nC1;Alpha\nC2;"Beta\n', "malformed_csv"),
        (b"customer;name\nC1;Alpha\n", "missing_column"),
        (b"code;title\n", "missing_column"),
    ],
)
def test_a_refused_file_gives_one_rejection_and_is_archived_as_failed(
    inbox: Inbox, data: bytes, reason: str
) -> None:
    inbox.drop("companies_1.csv", data)

    items = inbox.read()
    inbox.source.commit(success=True)

    assert reasons(items) == [reason]
    assert rows(items) == []
    assert items[0].ref.endswith(":0")
    assert inbox.files("incoming") == []
    assert len(inbox.files("failed")) == 1
    assert list(inbox.source.read_refs([items[0].ref])) == [items[0]]


def test_read_refs_returns_the_named_line_until_the_file_is_gone(inbox: Inbox) -> None:
    inbox.drop("companies_1.csv", GOOD)
    line3 = inbox.read()[1]

    assert list(inbox.source.read_refs([line3.ref])) == [line3]  # still in the inbox
    inbox.source.commit(success=True)
    assert list(inbox.source.read_refs([line3.ref])) == [line3]

    for archived in (inbox.root / "processed").iterdir():
        archived.unlink()

    assert list(inbox.source.read_refs([line3.ref])) == [RejectedItem(line3.ref, "source_gone")]


def test_read_refs_does_not_take_another_content_under_the_same_name(inbox: Inbox) -> None:
    path = inbox.drop("companies_1.csv", GOOD)
    ref = inbox.read()[0].ref
    path.write_bytes(b"code;name\nC9;Other\n")

    assert list(inbox.source.read_refs([ref])) == [RejectedItem(ref, "source_gone")]


def test_a_file_source_cannot_be_written_back(inbox: Inbox) -> None:
    with pytest.raises(TransportError, match="write_back_unsupported"):
        inbox.source.write_back("companies_1.csv@000000000000:2", "7")


def test_one_unseen_file_is_read_per_run_oldest_first(inbox: Inbox) -> None:
    inbox.drop("companies_old.csv", GOOD)
    inbox.drop("companies_again.csv", GOOD, age=1800)
    inbox.drop("companies_new.csv", b"code;name\nC3;Gamma\n", age=600)

    assert rows(inbox.read()) == ["C1", "C2"]
    inbox.source.commit(success=True)
    assert inbox.files("incoming") == ["companies_new.csv"]

    assert rows(inbox.read()) == ["C3"]
    inbox.source.commit(success=True)
    assert inbox.files("incoming") == []


def test_an_oversized_file_is_refused_and_does_not_hold_the_others(
    inbox: Inbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    for module in (
        "kit.transports.files",
        "kit.runner.adapters.csv_file",
        "kit.runner.adapters.csv_archives",
    ):
        monkeypatch.setattr(f"{module}.MAX_FILE_BYTES", len(GOOD))
    inbox.drop("companies_big.csv", GOOD + b"C3;Gamma\n", age=7200)
    inbox.drop("companies_1.csv", GOOD)

    items = inbox.read()
    inbox.source.commit(success=True)

    assert reasons(items) == ["file_too_large"]
    assert items[0].ref.startswith("companies_big.csv@")
    assert items[0].ref.endswith(":0")
    assert rows(items) == ["C1", "C2"]
    assert inbox.files("incoming") == []
    assert len(inbox.files("failed")) == 1
    assert list(inbox.source.read_refs([items[0].ref])) == [items[0]]
