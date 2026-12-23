"""The dead letters of one replay: chosen and closed by the run, under the lock of the flow."""

from collections.abc import Collection, Iterator, Sequence
from dataclasses import dataclass, field

from kit.runner.ports import RejectedItem, SourceItem
from kit.runner.writing import Run
from kit.state.port import UNKNOWN_ID, DeadLetter


@dataclass
class Replay:
    """Read the records of the pending dead letters instead of a window.

    Attributes:
        gone: References whose record no longer exists.
        replayed: Dead letters closed because their record passed.
        expired: Dead letters closed because their record is gone.
        superseded: Dead letters closed because a newer value of their key was written.
    """

    gone: set[str] = field(default_factory=set)
    replayed: int = 0
    expired: int = 0
    superseded: int = 0
    _letters: dict[str, DeadLetter] = field(default_factory=dict)  # by ref: what may close
    _stale: set[str] = field(default_factory=set)  # refs with a newer letter of their key
    _read: set[str] = field(default_factory=set)

    def open(self, run: Run, held: Collection[str]) -> Iterator[SourceItem | RejectedItem]:
        """Choose the letters of this replay and give their records.

        Of several letters with one key, only the one of the newest export is read. A letter
        that waits for a person is not, nor is one the source leaves to a later replay.

        Args:
            run: The run, which holds the lock.
            held: References that awaited their write-back when the run started.
        """
        listed = run.state.list_dead_letters(run.flow.id)
        fixed = {letter.source_ref for letter in listed if letter.reason == UNKNOWN_ID}
        due = [item.source_ref for item in listed if item.source_ref not in {*fixed, *held}]
        batch = run.source.replay_batch(due)
        ordered = _by_export(listed, batch, {*fixed, *held})
        newest = {letter.key: letter.source_ref for letter in ordered if letter.key is not None}
        self._letters = {
            letter.source_ref: letter for letter in ordered if letter.source_ref not in fixed
        }
        self._stale = {
            ref
            for ref, letter in self._letters.items()
            if letter.key is not None and newest[letter.key] != ref
        }
        return self._noted(run.source.read_refs([ref for ref in batch if ref not in self._stale]))

    def outdates(self, item: SourceItem, key: str | None) -> bool:
        """Tell whether a record may be older than what the target holds.

        A key written from a newer file closes the letters that hold it. Nothing closes a
        letter without key, or under a key that a correction of the mapping has changed: such
        a record passes only while no newer file was processed.

        A file whose run did not complete may have written keys the runner knows nothing of:
        no letter was closed for them. Until it completes, no older record passes at all.
        """
        if item.unfinished:
            return True
        letter = self._letters.get(item.ref)
        known = None if letter is None else letter.key
        return item.outdated and (known is None or known != key)

    def close(self, run: Run) -> None:
        """Close the letters the run settled; the records it refused keep theirs.

        An older letter of a key that was not written stays too: its record may be the only
        one left with this key.
        """
        awaiting = run.state.pending_write_backs(run.flow.id)
        pending = {letter.id for letter in run.state.list_dead_letters(run.flow.id)}
        for ref, letter in self._letters.items():
            if letter.id not in pending:
                self.superseded += ref in self._stale
            elif ref in awaiting or ref in run.tally.failed or ref in self._stale - self._read:
                continue
            elif ref in self.gone:
                run.state.mark_expired(letter.id)
                self.expired += 1
            else:
                run.state.mark_replayed(letter.id)
                self.replayed += 1

    def _noted(
        self, items: Iterator[SourceItem | RejectedItem]
    ) -> Iterator[SourceItem | RejectedItem]:
        for item in items:
            self._read.add(item.ref)
            yield item


def _by_export(
    listed: Sequence[DeadLetter], batch: Sequence[str], others: Collection[str]
) -> list[DeadLetter]:
    """Give the letters of a batch, in its order, among the others that stay where they are."""
    letters = {letter.source_ref: letter for letter in listed}
    chosen = set(batch)
    following = iter(batch)
    return [
        letters[next(following)] if letter.source_ref in chosen else letter
        for letter in listed
        if letter.source_ref in chosen or letter.source_ref in others
    ]
