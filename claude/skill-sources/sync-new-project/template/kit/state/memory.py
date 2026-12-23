"""State store kept in the memory of one process, for tests and local runs."""

import uuid
from collections.abc import Callable, Collection, Mapping
from dataclasses import replace
from datetime import datetime, timedelta

from kit.state.port import (
    UNKNOWN_ID,
    DeadLetter,
    DeadLetterStatus,
    RunSummary,
    require_utc,
)


class InMemoryStateStore:
    """`StateStore` that forgets everything when the process ends."""

    def __init__(self, clock: Callable[[], datetime]) -> None:
        """Start empty.

        Args:
            clock: Returns the current timezone-aware time.
        """
        self._clock = clock
        self._cursors: dict[str, datetime] = {}
        self._locks: dict[str, tuple[str, datetime]] = {}
        self._hashes: dict[tuple[str, str], str] = {}
        self._dead_letters: dict[int, DeadLetter] = {}
        self._runs: dict[str, RunSummary] = {}
        self._applied_runs: dict[str, RunSummary] = {}
        self._files: dict[tuple[str, str], str] = {}
        self._write_backs: dict[tuple[str, str], str] = {}

    def get_cursor(self, flow_id: str) -> datetime | None:
        """See `StateStore.get_cursor`."""
        return self._cursors.get(flow_id)

    def set_cursor(self, flow_id: str, value: datetime) -> None:
        """See `StateStore.set_cursor`."""
        self._cursors[flow_id] = require_utc(value)

    def acquire_lock(self, flow_id: str, ttl_seconds: int) -> str | None:
        """See `StateStore.acquire_lock`."""
        now = self._now()
        lease = self._locks.get(flow_id)
        if lease is not None and lease[1] >= now:
            return None
        token = uuid.uuid4().hex
        self._locks[flow_id] = (token, now + timedelta(seconds=ttl_seconds))
        return token

    def release_lock(self, flow_id: str, token: str) -> None:
        """See `StateStore.release_lock`."""
        lease = self._locks.get(flow_id)
        if lease is not None and lease[0] == token:
            del self._locks[flow_id]

    def renew_lock(self, flow_id: str, token: str, ttl_seconds: int) -> bool:
        """See `StateStore.renew_lock`."""
        now = self._now()
        lease = self._locks.get(flow_id)
        if lease is None or lease[0] != token or lease[1] < now:
            return False
        self._locks[flow_id] = (token, now + timedelta(seconds=ttl_seconds))
        return True

    def last_hash(self, scope: str, key: str) -> str | None:
        """See `StateStore.last_hash`."""
        return self._hashes.get((scope, key))

    def save_hashes(self, scope: str, hashes: Mapping[str, str]) -> None:
        """See `StateStore.save_hashes`."""
        self._hashes.update({(scope, key): value for key, value in hashes.items()})

    def add_dead_letter(self, flow_id: str, key: str | None, reason: str, source_ref: str) -> int:
        """See `StateStore.add_dead_letter`."""
        for letter in self.list_dead_letters(flow_id):
            if letter.source_ref == source_ref:
                self._dead_letters[letter.id] = replace(
                    letter,
                    key=letter.key if key is None else key,
                    reason=letter.reason if letter.reason == UNKNOWN_ID else reason,
                )
                return letter.id
        identifier = len(self._dead_letters) + 1
        self._dead_letters[identifier] = DeadLetter(
            identifier, flow_id, key, reason, source_ref, "pending", self._now(), None
        )
        return identifier

    def list_dead_letters(self, flow_id: str, *, pending_only: bool = True) -> list[DeadLetter]:
        """See `StateStore.list_dead_letters`."""
        return [
            letter
            for letter in self._dead_letters.values()
            if letter.flow_id == flow_id and (letter.status == "pending" or not pending_only)
        ]

    def mark_replayed(self, dead_letter_id: int) -> None:
        """See `StateStore.mark_replayed`."""
        self._close(dead_letter_id, "replayed")

    def mark_expired(self, dead_letter_id: int) -> None:
        """See `StateStore.mark_expired`."""
        self._close(dead_letter_id, "expired")

    def supersede_dead_letters(
        self, flow_id: str, written: Mapping[str, str], *, keep: Collection[str] = ()
    ) -> None:
        """See `StateStore.supersede_dead_letters`."""
        for letter in self.list_dead_letters(flow_id):
            if letter.key is None or letter.key not in written or letter.reason == UNKNOWN_ID:
                continue
            if letter.source_ref != written[letter.key] and letter.source_ref not in keep:
                self._close(letter.id, "superseded")

    def record_run(self, summary: RunSummary) -> None:
        """See `StateStore.record_run`."""
        self._runs[summary.flow_id] = summary
        if not summary.dry_run:
            self._applied_runs[summary.flow_id] = summary

    def last_run(self, flow_id: str, *, applied_only: bool = False) -> RunSummary | None:
        """See `StateStore.last_run`."""
        return (self._applied_runs if applied_only else self._runs).get(flow_id)

    def seen_file(self, flow_id: str, digest: str) -> bool:
        """See `StateStore.seen_file`."""
        return (flow_id, digest) in self._files

    def remember_file(self, flow_id: str, digest: str, name: str) -> None:
        """See `StateStore.remember_file`."""
        self._files.setdefault((flow_id, digest), name)

    def save_write_back(self, flow_id: str, ref: str, target_id: str) -> None:
        """See `StateStore.save_write_back`."""
        self._write_backs[(flow_id, ref)] = target_id

    def pending_write_backs(self, flow_id: str) -> dict[str, str]:
        """See `StateStore.pending_write_backs`."""
        return {
            ref: target_id
            for (owner, ref), target_id in self._write_backs.items()
            if owner == flow_id
        }

    def clear_write_back(self, flow_id: str, ref: str) -> None:
        """See `StateStore.clear_write_back`."""
        self._write_backs.pop((flow_id, ref), None)

    def _close(self, dead_letter_id: int, status: DeadLetterStatus) -> None:
        letter = self._dead_letters.get(dead_letter_id)
        if letter is None or letter.status != "pending":
            raise LookupError(f"no pending dead letter {dead_letter_id}")
        self._dead_letters[dead_letter_id] = replace(letter, status=status, closed_at=self._now())

    def _now(self) -> datetime:
        return require_utc(self._clock())
