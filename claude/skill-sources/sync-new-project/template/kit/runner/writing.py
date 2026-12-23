"""State of one run, and the writing of its batches."""

import time
from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from kit.contracts.models import Flow, MappingFile
from kit.errors import PartialWrite
from kit.mapping.engine import MappedRecord
from kit.runner import write_back
from kit.runner.outgoing import outgoing_records
from kit.runner.ports import RecordSource, RecordTarget, WriteOutcome
from kit.runner.write_mode import WriteMode
from kit.state.port import StateStore


@dataclass(frozen=True)
class Pending:
    """A mapped record that has to be written."""

    ref: str
    identity: str
    record: MappedRecord
    digest: str


@dataclass
class Tally:
    """Counts of a run, filled as it goes."""

    read: int = 0
    written: int = 0
    skipped: int = 0
    rejected: int = 0
    refused: int = 0  # dead letters of write-backs: not rows, so outside the abort ratio
    failed: list[str] = field(default_factory=list)  # refs sent to the dead letters
    reasons: Counter[str] = field(default_factory=Counter)  # error code to rejections
    unchanged: dict[str, str] = field(default_factory=dict)  # key to the ref that confirms it

    def refuse(self, refusals: Sequence[write_back.Refusal]) -> None:
        """Count records whose write-back became a dead letter."""
        self.refused += len(refusals)
        self.failed.extend(ref for ref, _ in refusals)
        self.reasons.update(reason for _, reason in refusals)


@dataclass(frozen=True)
class Run:
    """Everything one run works with."""

    flow: Flow
    mapping: MappingFile
    source: RecordSource
    target: RecordTarget
    state: StateStore
    write_mode: WriteMode
    now: datetime
    token: str | None
    started: float = field(default_factory=time.monotonic)
    tally: Tally = field(default_factory=Tally)

    @property
    def source_side(self) -> str:
        return "erp" if self.flow.direction == "erp_to_hubspot" else "hubspot"

    @property
    def scope(self) -> str:
        """Scope of the hashes, shared by every flow of one direction on one object."""
        return f"{self.mapping.object.hubspot}:{self.mapping.object.erp}:{self.source_side}"


def batches(pending: Sequence[Pending], size: int) -> Iterator[list[Pending]]:
    """Cut the records into writes: `size` updates at a time, then the creations one by one.

    A creation is not safe to send again, so its id is stored before the next one is sent: a
    killed run leaves at most one creation in doubt.
    """
    keyed = [entry for entry in pending if entry.record.key is not None]
    for start in range(0, len(keyed), size):
        yield keyed[start : start + size]
    yield from ([entry] for entry in pending if entry.record.key is None)


def write_batch(run: Run, batch: list[Pending]) -> None:
    """Write one batch, remember what succeeded and write the new ids back."""
    records = outgoing_records(run.target, [entry.record for entry in batch])
    try:
        outcomes = run.target.write(records, run.flow.operations)
    except PartialWrite as partial:
        _settle(run, batch[: len(partial.outcomes)], partial.outcomes)
        raise partial.cause from None
    _settle(run, batch, outcomes)


def _settle(run: Run, batch: list[Pending], outcomes: Sequence[WriteOutcome]) -> None:
    """Keep what the outcomes of written records require."""
    done: list[tuple[Pending, WriteOutcome]] = []
    for entry, outcome in zip(batch, outcomes, strict=True):
        if outcome.error is None:
            done.append((entry, outcome))
            continue
        run.state.add_dead_letter(run.flow.id, entry.record.key, outcome.error, entry.ref)
        run.tally.rejected += 1
        run.tally.failed.append(entry.ref)
        run.tally.reasons[outcome.error] += 1
    creations = _creations(run, done)
    # Ids, then hashes, then the source: no failure may lose an id or create a record twice.
    run.tally.refuse(write_back.save_due(run.flow.id, creations, run.state))
    run.state.save_hashes(run.scope, {entry.identity: entry.digest for entry, _ in done})
    run.tally.written += len(done)
    supersede(run, {entry.record.key: entry.ref for entry, _ in done if entry.record.key})
    run.tally.refuse(write_back.deliver(run.flow.id, creations, run.source, run.state))


def supersede(run: Run, current: dict[str, str]) -> None:
    """Close the dead letters older than the value the target now holds for these keys.

    The records this run rejected keep theirs, whatever their key.
    """
    run.state.supersede_dead_letters(run.flow.id, current, keep=run.tally.failed)


def _creations(run: Run, done: list[tuple[Pending, WriteOutcome]]) -> list[write_back.Creation]:
    """List the created records whose id the mapping sends back to the source."""
    wanted = run.mapping.write_back
    if wanted is None or getattr(wanted, run.source_side) is None:
        return []
    return [
        write_back.Creation(entry.ref, entry.record.key, outcome.target_id)
        for entry, outcome in done
        if outcome.created
    ]
