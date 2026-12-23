"""Run a flow on the records behind its pending dead letters, then close those that passed."""

from dataclasses import dataclass
from datetime import datetime

from kit.contracts.models import Flow, MappingFile
from kit.runner.ports import RecordSource, RecordTarget
from kit.runner.run import Replay, run_flow
from kit.runner.write_mode import WriteMode
from kit.state.port import UNKNOWN_ID, DeadLetter, RunSummary, StateStore


@dataclass(frozen=True)
class ReplayResult:
    """Outcome of a replay.

    Attributes:
        summary: Summary of the run.
        replayed: Dead letters closed because their record passed.
        expired: Dead letters closed because their record is gone.
        superseded: Dead letters closed because a newer one has the same key.
        pending: Dead letters of the flow still pending.
    """

    summary: RunSummary
    replayed: int
    expired: int
    superseded: int
    pending: int


def replay_flow(
    flow: Flow,
    mapping: MappingFile,
    source: RecordSource,
    target: RecordTarget,
    state: StateStore,
    *,
    write_mode: WriteMode,
    now: datetime,
) -> ReplayResult:
    """Replay the pending dead letters of a flow.

    Of several dead letters with one key, only the newest is replayed and the older ones are
    superseded. A record that awaits its write-back is not read: the run drains its
    write-back, and the dead letter is closed once the source has the id. The source may
    leave some records to a later replay. A
    `missing_target_id` dead letter is left to a person. Nothing is marked in `dry_run`, nor
    when the run fails.

    Args:
        flow: Flow to replay.
        mapping: Mapping of the flow.
        source: Where the records are read.
        target: Where they are written.
        state: Store of the flow.
        write_mode: Mode of the run.
        now: Time of the run.
    Returns:
        What was closed and what is left.

    Raises:
        RunAborted: The lock was lost.
        KitError: A source, target or state store failed as a whole.
    """
    listed = state.list_dead_letters(flow.id)
    newest = {item.key: item for item in listed if item.key is not None}  # ids ascend
    letters = [letter for letter in listed if letter.reason != UNKNOWN_ID]
    stale = [item for item in letters if item.key is not None and newest[item.key] != item]
    letters = [letter for letter in letters if letter not in stale]
    letters, replay = _select(source, letters, state.pending_write_backs(flow.id))
    summary = run_flow(
        flow, mapping, source, target, state, write_mode=write_mode, now=now, replay=replay
    )
    replayed = expired = superseded = 0
    if write_mode == "apply" and summary.status != "failed":
        _supersede(flow.id, stale, newest, listed, state)
        superseded = len(stale)
        replayed, expired = _close(flow.id, letters, replay, state)
    left = len(state.list_dead_letters(flow.id))
    return ReplayResult(summary, replayed, expired, superseded, left)


def _select(
    source: RecordSource, letters: list[DeadLetter], held: dict[str, str]
) -> tuple[list[DeadLetter], Replay]:
    """Give the letters this run may close, and what it reads; the others stay untouched."""
    due = [letter.source_ref for letter in letters if letter.source_ref not in held]
    replay = Replay(source.replay_batch(due))
    later = set(due) - set(replay.refs)
    return [letter for letter in letters if letter.source_ref not in later], replay


def _supersede(
    flow_id: str,
    stale: list[DeadLetter],
    newest: dict[str, DeadLetter],
    listed: list[DeadLetter],
    state: StateStore,
) -> None:
    """Close the older dead letters of each key, never one added since they were listed."""
    known = {letter.id for letter in listed}
    added = [item.source_ref for item in state.list_dead_letters(flow_id) if item.id not in known]
    current = {item.key: newest[item.key].source_ref for item in stale if item.key is not None}
    state.supersede_dead_letters(flow_id, current, keep=added)


def _close(
    flow_id: str, letters: list[DeadLetter], replay: Replay, state: StateStore
) -> tuple[int, int]:
    """Mark the dead letters the run settled; return how many were replayed and expired."""
    awaiting = state.pending_write_backs(flow_id)
    # Listed again: another replay may have closed some of them meanwhile.
    still_pending = {letter.id for letter in state.list_dead_letters(flow_id)}
    replayed = expired = 0
    for letter in letters:
        ref = letter.source_ref
        if letter.id not in still_pending or ref in awaiting or ref in replay.failed:
            continue
        if ref in replay.gone:
            state.mark_expired(letter.id)
            expired += 1
        else:
            state.mark_replayed(letter.id)
            replayed += 1
    return replayed, expired
