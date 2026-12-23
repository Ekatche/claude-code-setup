"""Run one flow: lock, window, read, map, diff, write, record."""

import hashlib
import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from kit.contracts.models import Flow, MappingFile, TargetValues
from kit.errors import RowRejected, RunAborted
from kit.mapping.engine import MappedRecord, apply_mapping
from kit.runner import write_back
from kit.runner.outgoing import outgoing_records
from kit.runner.ports import RecordSource, RecordTarget, RejectedItem, SourceItem, WriteOutcome
from kit.runner.report import report_run, report_window_capped, report_write_back_pending
from kit.runner.window import ReadWindow, read_window
from kit.runner.write_mode import WriteMode
from kit.state.port import RunStatus, RunSummary, StateStore, require_utc

LEASE_SECONDS = 3600
BATCH_SIZE = 100


@dataclass(frozen=True)
class _Pending:
    """A mapped record that has to be written."""

    ref: str
    identity: str
    record: MappedRecord
    digest: str


@dataclass(frozen=True)
class _Rejection:
    """A row that becomes a dead letter."""

    key: str | None
    reason: str
    ref: str


@dataclass
class _Tally:
    """Counts of a run, filled as it goes."""

    read: int = 0
    written: int = 0
    skipped: int = 0
    rejected: int = 0
    refused: int = 0  # dead letters of write-backs: not rows, so outside the abort ratio


@dataclass(frozen=True)
class _Run:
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
    tally: _Tally = field(default_factory=_Tally)

    @property
    def source_side(self) -> str:
        return "erp" if self.flow.direction == "erp_to_hubspot" else "hubspot"

    @property
    def scope(self) -> str:
        """Scope of the hashes, shared by every flow of one direction on one object."""
        return f"{self.mapping.object.hubspot}:{self.mapping.object.erp}:{self.source_side}"


def run_flow(
    flow: Flow,
    mapping: MappingFile,
    source: RecordSource,
    target: RecordTarget,
    state: StateStore,
    *,
    write_mode: WriteMode,
    now: datetime,
    since_override: datetime | None = None,
) -> RunSummary:
    """Run one flow once.

    Args:
        flow: Flow to run.
        mapping: Mapping of the flow.
        source: Where the records are read.
        target: Where they are written.
        state: Cursor, lock, hashes, dead letters and run journal.
        write_mode: `dry_run` writes nothing outside the dead letters and the journal.
        now: Time of the run; end of the window and next cursor, unless the window is capped.
        since_override: Start of the window, instead of the one the cursor gives.

    Returns:
        The summary of the run; `failed` with zero counts when the flow is already locked.

    Raises:
        RunAborted: Too many rows were rejected, or the lock was lost.
        KitError: The source, the target or the state store failed as a whole.
    """
    token = state.acquire_lock(flow.id, LEASE_SECONDS) if flow.lock else None
    run = _Run(flow, mapping, source, target, state, write_mode, require_utc(now), token)
    if flow.lock and token is None:
        summary = _summary(run, "failed")
        report_run(summary, reason="locked")
        return summary
    try:
        return _recorded(run, since_override)
    finally:
        if token is not None:
            state.release_lock(flow.id, token)


def _recorded(run: _Run, since_override: datetime | None) -> RunSummary:
    """Execute the run and journal it, whether it ends or raises."""
    try:
        status, reason = _execute(run, since_override)
    except BaseException as error:  # an interrupted run is recorded too; always re-raised
        summary = _summary(run, "failed")
        try:
            run.state.record_run(summary)
            report_run(
                summary,
                reason=error.reason if isinstance(error, RunAborted) else type(error).__name__,
            )
        finally:
            if run.write_mode == "apply":
                run.source.commit(success=False)
        raise
    summary = _summary(run, status)
    run.state.record_run(summary)
    report_run(summary, reason=reason)
    return summary


def _summary(run: _Run, status: RunStatus) -> RunSummary:
    elapsed = timedelta(seconds=time.monotonic() - run.started)
    return RunSummary(
        flow_id=run.flow.id,
        started_at=run.now,
        finished_at=run.now + elapsed,
        status=status,
        read=run.tally.read,
        written=run.tally.written,
        skipped_unchanged=run.tally.skipped,
        rejected=run.tally.rejected + run.tally.refused,
        dry_run=run.write_mode == "dry_run",
    )


def _execute(run: _Run, since_override: datetime | None) -> tuple[RunStatus, str | None]:
    """Read, then write; return the status and why it failed, if it did."""
    if run.write_mode == "apply":
        run.tally.refused += write_back.drain(run.flow.id, run.source, run.state)
    window = _window(run, since_override)
    pending = _screen(run, window)
    if run.write_mode == "dry_run":
        run.tally.written = len(pending)
        return _finished_status(run), None
    for start in range(0, len(pending), BATCH_SIZE):
        _write_batch(run, pending[start : start + BATCH_SIZE])
        _renew(run)
    if _over_ratio(run):
        run.source.commit(success=False)
        return "failed", "reject_ratio"
    _renew(run)
    run.source.commit(success=True)
    run.state.set_cursor(run.flow.id, window.until)
    return _finished_status(run), None


def _finished_status(run: _Run) -> RunStatus:
    """Status of a run that reached its end."""
    return "partial" if run.tally.rejected or run.tally.refused else "success"


def _window(run: _Run, since_override: datetime | None) -> ReadWindow:
    cursor = run.state.get_cursor(run.flow.id)
    window = read_window(run.flow.window, cursor, run.now, since_override)
    if window.capped:
        report_window_capped(run.flow.id, window.since, window.until)
    return window


def _screen(run: _Run, window: ReadWindow) -> list[_Pending]:
    """Read and map the whole window, then store the dead letters unless the run aborts."""
    pending: list[_Pending] = []
    rejections: list[_Rejection] = []
    seen: set[str] = set()
    awaiting = run.state.pending_write_backs(run.flow.id)
    streak = longest = 0
    for item in run.source.read(window.since, window.until):
        run.tally.read += 1
        result = _translate(run, item, seen)
        if isinstance(result, _Rejection):
            rejections.append(result)
            streak += 1
            longest = max(longest, streak)
            continue
        streak = 0
        if result.record.key is None and result.ref in awaiting:  # created, id not stored yet
            report_write_back_pending(run.flow.id, result.ref)
            run.tally.skipped += 1
        elif run.state.last_hash(run.scope, result.identity) == result.digest:
            run.tally.skipped += 1
        else:
            pending.append(result)
    run.tally.rejected = len(rejections)
    if longest >= run.flow.abort.consecutive:
        raise RunAborted("consecutive_rejects")
    if _over_ratio(run):
        raise RunAborted("reject_ratio")
    for rejection in rejections:
        run.state.add_dead_letter(run.flow.id, rejection.key, rejection.reason, rejection.ref)
    return pending


def _translate(run: _Run, item: SourceItem | RejectedItem, seen: set[str]) -> _Pending | _Rejection:
    """Map one item and give it an identity no earlier row of the run has."""
    if isinstance(item, RejectedItem):
        return _Rejection(None, item.reason, item.ref)
    try:
        record = apply_mapping(run.mapping, item.row, run.flow.direction)
    except RowRejected as error:
        return _Rejection(error.key, error.reason, item.ref)
    identity = record.key if record.key is not None else item.ref
    if identity in seen:
        return _Rejection(record.key, "duplicate_key_in_batch", item.ref)
    seen.add(identity)
    return _Pending(item.ref, identity, record, _digest(record.values))


def _digest(values: TargetValues) -> str:
    return hashlib.sha256(json.dumps(sorted(values.items())).encode()).hexdigest()


def _over_ratio(run: _Run) -> bool:
    """Tell whether enough rows were read, and too many of them rejected."""
    abort = run.flow.abort
    read = run.tally.read
    return read >= abort.min_rows and run.tally.rejected > abort.reject_ratio * read


def _write_batch(run: _Run, batch: list[_Pending]) -> None:
    """Write one batch, remember what succeeded and write the new ids back."""
    records = outgoing_records(run.target, [entry.record for entry in batch])
    outcomes = run.target.write(records, run.flow.operations)
    done: list[tuple[_Pending, WriteOutcome]] = []
    for entry, outcome in zip(batch, outcomes, strict=True):
        if outcome.error is None:
            done.append((entry, outcome))
            continue
        run.state.add_dead_letter(run.flow.id, entry.record.key, outcome.error, entry.ref)
        run.tally.rejected += 1
    creations = _creations(run, done)
    # Ids, then hashes, then the source: no failure may lose an id or create a record twice.
    run.tally.refused += write_back.save_due(run.flow.id, creations, run.state)
    run.state.save_hashes(run.scope, {entry.identity: entry.digest for entry, _ in done})
    run.tally.written += len(done)
    run.tally.refused += write_back.deliver(run.flow.id, creations, run.source, run.state)


def _creations(run: _Run, done: list[tuple[_Pending, WriteOutcome]]) -> list[write_back.Creation]:
    """List the created records whose id the mapping sends back to the source."""
    wanted = run.mapping.write_back
    if wanted is None or getattr(wanted, run.source_side) is None:
        return []
    return [
        write_back.Creation(entry.ref, entry.record.key, outcome.target_id)
        for entry, outcome in done
        if outcome.created
    ]


def _renew(run: _Run) -> None:
    """Extend the lease of the run.

    Raises:
        RunAborted: The lease expired or another run holds it.
    """
    if run.token is None:
        return
    if not run.state.renew_lock(run.flow.id, run.token, LEASE_SECONDS):
        raise RunAborted("lock_lost")
