"""Source and target ports of a run, and their value objects. No I/O."""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from kit.contracts.models import SourceRow
from kit.mapping.engine import MappedRecord

# Reason of a record or file whose values may be older than what the target holds.
OUTDATED = "newer_file_processed"


@dataclass(frozen=True)
class SourceItem:
    """One record read from a source.

    Attributes:
        ref: Opaque pointer to the record, holding no field value. A ref is never reused for
            another record: a file ref carries the file name, its digest and the line.
        row: The record.
        outdated: Whether the source gave newer records since this one, as a whole; only a
            replay reads such a record.
        unfinished: Whether some of those newer records may have been written without the runner
            knowing it: the run that read them did not complete.
    """

    ref: str
    row: SourceRow
    outdated: bool = False
    unfinished: bool = False


@dataclass(frozen=True)
class RejectedItem:
    """A record the source could not read.

    Attributes:
        ref: Opaque pointer to the record.
        reason: Stable code of the rejection.
    """

    ref: str
    reason: str


@dataclass(frozen=True)
class WriteOutcome:
    """What the target did with one record.

    Attributes:
        key: Reconciliation key of the record.
        target_id: Id of the record in the target system.
        created: Whether the write created the record.
        error: Stable code when the record was refused, holding no field value.
    """

    key: str | None
    target_id: str | None
    created: bool
    error: str | None


class RecordSource(Protocol):
    """Where a run reads its records."""

    def read(self, since: datetime | None, until: datetime) -> Iterator[SourceItem | RejectedItem]:
        """Yield the records of a window, in any order; `since` is `None` on the first run."""
        ...

    def read_refs(self, refs: Sequence[str]) -> Iterator[SourceItem | RejectedItem]:
        """Read again the records behind dead-letter references, for a replay.

        A reference whose file or record no longer exists gives
        `RejectedItem(ref, "source_gone")`. A reference to a whole file that can now be read
        gives its records instead, under their own refs; once they are all handled,
        `commit` counts that file as processed.
        """
        ...

    def replay_batch(self, refs: Sequence[str]) -> list[str]:
        """Give the refs one replay may read together, oldest value first; the others wait.

        A replay calls it once, under the lock of the flow, right before `read_refs`.
        """
        ...

    def start_writing(self) -> None:
        """Note, before the first write of an applied run, that the target may change.

        From then on a replay treats what was read as newer than what came before it, whether
        or not the run ends well. It is not processed yet: `commit` tells. Until then no older
        record is replayed, whatever its key.
        """
        ...

    def commit(self, *, success: bool) -> None:
        """Close what the last `read` or `read_refs` opened, by the outcome of the run."""
        ...

    def write_back(self, ref: str, target_id: str) -> None:
        """Store on the source record `ref` the id the target gave to it.

        Raises:
            RowRejected: `write_back_refused`, this one record is refused: a `HubSpotError`
                other than `auth` and 408, or for a REST source a 4xx other than 401, 403, 408
                and 429.
            KitError: Anything else is an outage of the source and propagates.
        """
        ...


class RecordTarget(Protocol):
    """Where a run writes its records."""

    def existing(
        self, keys: Sequence[str], fields: Sequence[str]
    ) -> dict[str, dict[str, str | None]]:
        """Return the current value of these fields, per key that exists."""
        ...

    def write(
        self, records: Sequence[MappedRecord], operations: frozenset[str]
    ) -> list[WriteOutcome]:
        """Create or update records, as `operations` allows.

        Returns:
            One outcome per record, in the order of `records`. A record forbidden by
            `operations` is not written and comes back with an error code.

        Raises:
            PartialWrite: The target as a whole failed after it had handled some records.
            KitError: The target as a whole failed; no record is to blame.
        """
        ...
