"""Run one flow: lock, window, read, map, diff, write, record."""

import hashlib
import json
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta

from kit.contracts.models import AbortPolicy, Flow, MappingFile, TargetValues
from kit.errors import CursorMissing, RowRejected, RunAborted
from kit.mapping.engine import apply_mapping
from kit.runner import write_back
from kit.runner.ports import OUTDATED, RecordSource, RecordTarget, RejectedItem, SourceItem
from kit.runner.replay_letters import Replay
from kit.runner.report import report_run, report_window_capped, report_write_back_pending
from kit.runner.window import ReadWindow, read_window, reads_by_time
from kit.runner.write_mode import WriteMode
from kit.runner.writing import Pending, Run, batches, supersede, write_batch
from kit.state.port import UNKNOWN_ID, RunStatus, RunSummary, StateStore, require_utc

LEASE_SECONDS = 3600
BATCH_SIZE = 100


@dataclass(frozen=True)
class _Rejection:
    """A row that becomes a dead letter."""

    key: str | None
    reason: str
    ref: str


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
    replay: Replay | None = None,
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
        replay: Read the records of its dead letters only, chosen under the lock. The abort
            thresholds do not apply, the cursor does not move and the run is not journaled, so
            it never counts as a run of the flow.

    Returns:
        The summary of the run; `failed` with zero counts when the flow is already locked.

    Raises:
        CursorMissing: An applied run of a time window has neither cursor nor start.
        RunAborted: Too many rows were rejected, or the lock was lost.
        KitError: The source, the target or the state store failed as a whole.
    """
    if replay is not None:  # its rows were all rejected once: a high ratio is expected
        never = AbortPolicy(reject_ratio=1, consecutive=sys.maxsize)  # one ref can be a file
        flow = flow.model_copy(update={"abort": never})
    token = state.acquire_lock(flow.id, LEASE_SECONDS) if flow.lock else None
    run = Run(flow, mapping, source, target, state, write_mode, require_utc(now), token)
    if flow.lock and token is None:
        summary = _summary(run, "failed")
        report_run(summary, reason="locked")
        return summary
    try:
        return _recorded(run, since_override, replay)
    finally:
        if token is not None:
            state.release_lock(flow.id, token)


def _recorded(run: Run, since_override: datetime | None, replay: Replay | None) -> RunSummary:
    """Execute the run and journal it, whether it ends or raises."""
    try:
        status, reason = _execute(run, since_override, replay)
    except BaseException as error:  # an interrupted run is recorded too; always re-raised
        summary = _summary(run, "failed")
        try:
            if replay is None:
                run.state.record_run(summary)
            report_run(
                summary,
                reason=error.reason if isinstance(error, RunAborted) else type(error).__name__,
                rejected_by_reason=run.tally.reasons,
            )
        finally:
            if run.write_mode == "apply":
                run.source.commit(success=False)
        raise
    summary = _summary(run, status)
    if replay is None:
        run.state.record_run(summary)
    report_run(summary, reason=reason, rejected_by_reason=run.tally.reasons)
    return summary


def _summary(run: Run, status: RunStatus) -> RunSummary:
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


def _execute(
    run: Run, since_override: datetime | None, replay: Replay | None
) -> tuple[RunStatus, str | None]:
    """Read, then write; return the status and why it failed, if it did."""
    if replay is None and since_override is None:
        _require_cursor(run)
    held = {} if replay is None else run.state.pending_write_backs(run.flow.id)
    if run.write_mode == "apply":
        run.tally.refuse(write_back.drain(run.flow.id, run.source, run.state))
    if replay is None:
        window = _window(run, since_override)
        items = run.source.read(window.since, window.until)
    else:
        window = None
        items = replay.open(run, held)
    pending = _screen(run, items, replay)
    if run.write_mode == "dry_run":
        run.tally.written = len(pending)
        return _finished_status(run), None
    run.source.start_writing()
    supersede(run, run.tally.unchanged)
    for batch in batches(pending, BATCH_SIZE):
        write_batch(run, batch)
        _renew(run)
    if _over_ratio(run):
        run.source.commit(success=False)
        return "failed", "reject_ratio"
    _renew(run)
    run.source.commit(success=True)
    if replay is not None:
        replay.close(run)
    if window is not None and window.moves_cursor:
        run.state.set_cursor(run.flow.id, window.until)
    return _finished_status(run), None


def _finished_status(run: Run) -> RunStatus:
    """Status of a run that reached its end."""
    return "partial" if run.tally.rejected or run.tally.refused else "success"


def _require_cursor(run: Run) -> None:
    """Refuse to apply a time window nobody started: it would load the whole history.

    Raises:
        CursorMissing: The flow has no cursor yet.
    """
    if run.write_mode != "apply" or not reads_by_time(run.flow.source):
        return
    if run.state.get_cursor(run.flow.id) is None:
        raise CursorMissing


def _window(run: Run, since_override: datetime | None) -> ReadWindow:
    cursor = run.state.get_cursor(run.flow.id)
    by_time = reads_by_time(run.flow.source)
    window = read_window(run.flow.window, cursor, run.now, since_override, by_time=by_time)
    if window.capped:
        report_window_capped(run.flow.id, window.since, window.until)
    return window


def _screen(
    run: Run, items: Iterator[SourceItem | RejectedItem], replay: Replay | None
) -> list[Pending]:
    """Read and map every item, then store the dead letters unless the run aborts."""
    pending: list[Pending] = []
    rejections: list[_Rejection] = []
    seen: set[str] = set()
    awaiting = _awaiting_id(run)
    streak = longest = 0
    for item in items:
        run.tally.read += 1
        result = _translate(run, item, seen, replay)
        if isinstance(result, _Rejection):
            rejections.append(result)
            streak += 1
            longest = max(longest, streak)
            continue
        streak = 0
        if result.record.key is None and result.ref in awaiting:  # created, id not in the source
            report_write_back_pending(run.flow.id, result.ref)
            run.tally.skipped += 1
        elif run.state.last_hash(run.scope, result.identity) == result.digest:
            run.tally.skipped += 1
            if result.record.key is not None:
                run.tally.unchanged[result.record.key] = result.ref
        else:
            pending.append(result)
    run.tally.rejected = len(rejections)
    run.tally.reasons.update(rejection.reason for rejection in rejections)
    if longest >= run.flow.abort.consecutive:
        raise RunAborted("consecutive_rejects")
    if _over_ratio(run):
        raise RunAborted("reject_ratio")
    _store(run, rejections, replay)
    return pending


def _awaiting_id(run: Run) -> set[str]:
    """Refs of created records whose id the source does not hold yet, stored or unknown."""
    letters = run.state.list_dead_letters(run.flow.id)
    unknown = {letter.source_ref for letter in letters if letter.reason == UNKNOWN_ID}
    return unknown | set(run.state.pending_write_backs(run.flow.id))


def _store(run: Run, rejections: list[_Rejection], replay: Replay | None) -> None:
    """Keep the rejected rows as dead letters; a replay also notes what became of them."""
    for rejection in rejections:
        if replay is not None and rejection.reason == "source_gone":
            replay.gone.add(rejection.ref)
            continue
        run.state.add_dead_letter(run.flow.id, rejection.key, rejection.reason, rejection.ref)
        run.tally.failed.append(rejection.ref)


def _translate(
    run: Run, item: SourceItem | RejectedItem, seen: set[str], replay: Replay | None
) -> Pending | _Rejection:
    """Map one item and give it an identity no earlier row of the run has.

    An outdated record is rejected without its key: a letter that held it would be replayed.
    """
    if isinstance(item, RejectedItem):
        return _Rejection(None, item.reason, item.ref)
    try:
        record = apply_mapping(run.mapping, item.row, run.flow.direction)
    except RowRejected as error:
        if replay is not None and replay.outdates(item, error.key):
            return _Rejection(None, OUTDATED, item.ref)
        return _Rejection(error.key, error.reason, item.ref)
    if replay is not None and replay.outdates(item, record.key):
        return _Rejection(None, OUTDATED, item.ref)
    identity = record.key if record.key is not None else item.ref
    if identity in seen:
        return _Rejection(record.key, "duplicate_key_in_batch", item.ref)
    seen.add(identity)
    return Pending(item.ref, identity, record, _digest(record.values))


def _digest(values: TargetValues) -> str:
    return hashlib.sha256(json.dumps(sorted(values.items())).encode()).hexdigest()


def _over_ratio(run: Run) -> bool:
    """Tell whether enough rows were read, and too many of them rejected."""
    abort = run.flow.abort
    read = run.tally.read
    return read >= abort.min_rows and run.tally.rejected > abort.reject_ratio * read


def _renew(run: Run) -> None:
    """Extend the lease of the run.

    Raises:
        RunAborted: The lease expired or another run holds it.
    """
    if run.token is None:
        return
    if not run.state.renew_lock(run.flow.id, run.token, LEASE_SECONDS):
        raise RunAborted("lock_lost")
