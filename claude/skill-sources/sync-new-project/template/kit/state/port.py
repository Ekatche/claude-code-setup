"""State store port and its value objects. No I/O."""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal, Protocol

RunStatus = Literal["success", "partial", "failed"]
DeadLetterStatus = Literal["pending", "replayed", "expired", "superseded"]
# The record was created but has no known id: only a person may close its dead letter.
UNKNOWN_ID = "missing_target_id"


def require_utc(value: datetime) -> datetime:
    """Convert an aware datetime to UTC.

    Args:
        value: Datetime that carries its timezone.

    Returns:
        The same instant in UTC.

    Raises:
        ValueError: The datetime is naive, so the instant is unknown.
    """
    if value.utcoffset() is None:
        raise ValueError("datetime without timezone")
    return value.astimezone(UTC)


@dataclass(frozen=True)
class DeadLetter:
    """A record that could not be processed. It never holds record content.

    Attributes:
        id: Identifier given by the store.
        flow_id: Flow that rejected the record.
        key: Reconciliation key, `None` when the record has none.
        reason: Stable code of the rejection.
        source_ref: Opaque pointer built by the source adapter, used to read the record again.
        status: `pending` until the record is replayed or can no longer be, or a newer value
            of its key supersedes it.
        created_at: When the record was first rejected.
        closed_at: When the dead letter left `pending`.
    """

    id: int
    flow_id: str
    key: str | None
    reason: str
    source_ref: str
    status: DeadLetterStatus
    created_at: datetime
    closed_at: datetime | None

    def __post_init__(self) -> None:
        """Keep both datetimes in UTC."""
        object.__setattr__(self, "created_at", require_utc(self.created_at))
        if self.closed_at is not None:
            object.__setattr__(self, "closed_at", require_utc(self.closed_at))


@dataclass(frozen=True)
class RunSummary:
    """Outcome of one flow run.

    Attributes:
        flow_id: Flow that ran.
        started_at: Start of the run.
        finished_at: End of the run.
        status: Overall outcome.
        read: Records read from the source.
        written: Records written to the target.
        skipped_unchanged: Records left alone because nothing changed.
        rejected: Records sent to the dead letters.
        dry_run: Whether the run was forbidden to write.
    """

    flow_id: str
    started_at: datetime
    finished_at: datetime
    status: RunStatus
    read: int
    written: int
    skipped_unchanged: int
    rejected: int
    dry_run: bool

    def __post_init__(self) -> None:
        """Keep both datetimes in UTC."""
        object.__setattr__(self, "started_at", require_utc(self.started_at))
        object.__setattr__(self, "finished_at", require_utc(self.finished_at))


class StateStore(Protocol):
    """What the kit remembers between runs, shared by every process of a project.

    Every datetime passed in must be timezone-aware; every datetime returned is in UTC.
    """

    def get_cursor(self, flow_id: str) -> datetime | None:
        """Return the cursor of a flow, `None` before the first `set_cursor`."""
        ...

    def set_cursor(self, flow_id: str, value: datetime) -> None:
        """Move the cursor of a flow.

        Raises:
            ValueError: `value` is naive.
        """
        ...

    def acquire_lock(self, flow_id: str, ttl_seconds: int) -> str | None:
        """Lease the lock of a flow.

        Args:
            flow_id: Flow to lock.
            ttl_seconds: Life of the lease, so a crashed run does not block forever.

        Returns:
            The token of the lease, or `None` when the lock is held.
        """
        ...

    def release_lock(self, flow_id: str, token: str) -> None:
        """Free the lease that holds this token; a stale token frees nothing."""
        ...

    def renew_lock(self, flow_id: str, token: str, ttl_seconds: int) -> bool:
        """Extend the lease that holds this token.

        Returns:
            `True` when the lease now lasts `ttl_seconds` more; `False`, with nothing
            changed, when it expired or another run holds the lock.
        """
        ...

    def last_hash(self, scope: str, key: str) -> str | None:
        """Return the hash last saved for a key in a scope, `None` if there is none."""
        ...

    def save_hashes(self, scope: str, hashes: Mapping[str, str]) -> None:
        """Save the hash of each key, replacing the previous one. The caller chooses the scope."""
        ...

    def add_dead_letter(self, flow_id: str, key: str | None, reason: str, source_ref: str) -> int:
        """Record a rejected record.

        A pending dead letter with this `flow_id` and `source_ref` takes the new reason and
        the new key instead of a second one being added. A `None` key keeps the known one,
        and the reason `UNKNOWN_ID` is never replaced.

        Returns:
            The id of the new dead letter, or of the pending one.
        """
        ...

    def list_dead_letters(self, flow_id: str, *, pending_only: bool = True) -> list[DeadLetter]:
        """Return the dead letters of a flow, oldest first."""
        ...

    def mark_replayed(self, dead_letter_id: int) -> None:
        """Close a pending dead letter whose record was processed.

        Raises:
            LookupError: No pending dead letter has this id.
        """
        ...

    def mark_expired(self, dead_letter_id: int) -> None:
        """Close a pending dead letter whose source is gone.

        Raises:
            LookupError: No pending dead letter has this id.
        """
        ...

    def supersede_dead_letters(
        self, flow_id: str, written: Mapping[str, str], *, keep: Collection[str] = ()
    ) -> None:
        """Close as `superseded` the pending dead letters a newer value makes obsolete.

        Args:
            flow_id: Flow of the dead letters.
            written: Source ref that holds the newest value of each key.
            keep: Source refs whose dead letters stay pending whatever their key.

        A dead letter of a key of `written`, from another ref, is closed, unless its reason
        is `UNKNOWN_ID`. One without key is never closed.
        """
        ...

    def record_run(self, summary: RunSummary) -> None:
        """Append a run to the journal."""
        ...

    def last_run(self, flow_id: str, *, applied_only: bool = False) -> RunSummary | None:
        """Return the most recently recorded run of a flow, `None` if there is none.

        With `applied_only`, dry runs are ignored.
        """
        ...

    def seen_file(self, flow_id: str, digest: str) -> bool:
        """Tell whether this flow already remembered a file with this digest."""
        ...

    def remember_file(self, flow_id: str, digest: str, name: str) -> None:
        """Remember a file this flow processed; the first name of a digest is kept."""
        ...

    def save_write_back(self, flow_id: str, ref: str, target_id: str) -> None:
        """Keep an id the source still has to store; a ref saved again takes the new id."""
        ...

    def pending_write_backs(self, flow_id: str) -> dict[str, str]:
        """Return the target id of each source ref of a flow that awaits its write-back."""
        ...

    def clear_write_back(self, flow_id: str, ref: str) -> None:
        """Forget a pending write-back; an unknown ref changes nothing."""
        ...
