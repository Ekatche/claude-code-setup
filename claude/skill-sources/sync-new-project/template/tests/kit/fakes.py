"""In-memory source and target for the runner tests, with an example flow and mapping."""

from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from kit.contracts.models import Flow, MappingFile
from kit.mapping.engine import MappedRecord
from kit.runner.ports import RejectedItem, SourceItem, WriteOutcome

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)

FLOW = Flow.model_validate(
    {
        "id": "erp-companies-to-hubspot",
        "direction": "erp_to_hubspot",
        "mapping": "mappings/erp-companies-to-hubspot.yaml",
        "source": {"transport": "local"},
        "trigger": {"type": "manual"},
        "window": {"overlap_seconds": 300, "max_seconds": 3600},
        "operations": ["create", "update"],
    }
)

MAPPING = MappingFile.model_validate(
    {
        "version": 1,
        "flow": "erp-companies-to-hubspot",
        "object": {"hubspot": "companies", "erp": "customer"},
        "key": {"hubspot": "erp_customer_id", "erp": "customer_code"},
        "fields": [
            {"hubspot": "name", "erp": "company_name", "owner": "erp", "required": True},
            {"hubspot": "country", "erp": "country_code", "owner": "erp", "map": {"FR": "France"}},
            {"hubspot": "phone", "erp": "phone", "owner": "erp", "write": "if_empty"},
        ],
    }
)


def item(code: str, ref: str | None = None, **changes: str | None) -> SourceItem:
    """Build a valid ERP record; `changes` override its fields."""
    row: dict[str, str | None] = {
        "customer_code": code,
        "company_name": f"Acme {code}",
        "country_code": "FR",
        "phone": "0100000000",
    }
    row.update(changes)
    return SourceItem(ref or f"customers.csv#{code}", row)


class Clock:
    """Clock that only moves when a test moves it."""

    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: int) -> None:
        self.now += timedelta(seconds=seconds)


@dataclass
class FakeSource:
    """`RecordSource` that yields fixed items and records what it is told."""

    items: list[SourceItem | RejectedItem]
    reads: list[tuple[datetime | None, datetime]] = field(default_factory=list)
    commits: list[bool] = field(default_factory=list)
    write_backs: list[tuple[str, str]] = field(default_factory=list)

    def read(self, since: datetime | None, until: datetime) -> Iterator[SourceItem | RejectedItem]:
        self.reads.append((since, until))
        yield from self.items

    def read_refs(self, refs: Sequence[str]) -> Iterator[SourceItem | RejectedItem]:
        yield from (entry for entry in self.items if entry.ref in refs)

    def replay_batch(self, refs: Sequence[str]) -> list[str]:
        return list(refs)

    def start_writing(self) -> None:
        """Do nothing: every item is current."""

    def commit(self, *, success: bool) -> None:
        self.commits.append(success)

    def write_back(self, ref: str, target_id: str) -> None:
        self.write_backs.append((ref, target_id))


@dataclass
class FakeTarget:
    """`RecordTarget` with an `existing` table and switchable per-key errors.

    A record whose key is not in the table is reported as created and added to it; a
    record without key gets a new id. `on_write` runs on every call to `write`, so a
    test can let time pass or raise.
    """

    table: dict[str, dict[str, str | None]] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    on_write: Callable[[], None] = lambda: None
    writes: list[list[MappedRecord]] = field(default_factory=list)
    lookups: list[tuple[list[str], list[str]]] = field(default_factory=list)

    def existing(
        self, keys: Sequence[str], fields: Sequence[str]
    ) -> dict[str, dict[str, str | None]]:
        self.lookups.append((list(keys), list(fields)))
        return {key: self.table[key] for key in keys if key in self.table}

    def write(
        self, records: Sequence[MappedRecord], operations: frozenset[str]
    ) -> list[WriteOutcome]:
        self.on_write()
        self.writes.append(list(records))
        return [self._outcome(record) for record in records]

    def _outcome(self, record: MappedRecord) -> WriteOutcome:
        error = self.errors.get(record.key or "")
        if error is not None:
            return WriteOutcome(record.key, None, False, error)
        created = record.key not in self.table
        target_id = f"id-{record.key}" if record.key is not None else f"id-new-{len(self.table)}"
        self.table.setdefault(record.key or target_id, {})
        return WriteOutcome(record.key, target_id, created, None)


class ExplodingTarget(FakeTarget):
    """`FakeTarget` whose `write` raises the given error."""

    def __init__(self, error: BaseException | None = None) -> None:
        super().__init__()
        self.error = error or RuntimeError("boom")

    def write(
        self, records: Sequence[MappedRecord], operations: frozenset[str]
    ) -> list[WriteOutcome]:
        raise self.error
