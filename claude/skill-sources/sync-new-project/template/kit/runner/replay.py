"""Run a flow on the records behind its pending dead letters, then close those that passed."""

from dataclasses import dataclass
from datetime import datetime

from kit.contracts.models import Flow, MappingFile
from kit.runner.ports import RecordSource, RecordTarget
from kit.runner.run import Replay, run_flow
from kit.runner.write_mode import WriteMode
from kit.state.port import DeadLetter, RunSummary, StateStore

_UNKNOWN_ID = "missing_target_id"  # the record was created: reading it again could create it twice


@dataclass(frozen=True)
class ReplayResult:
    """Outcome of a replay.

    Attributes:
        summary: Summary of the run.
        replayed: Dead letters closed because their record passed.
        expired: Dead letters closed because their record is gone.
        pending: Dead letters of the flow still pending.
    """

    summary: RunSummary
    replayed: int
    expired: int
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

    A record that awaits its write-back is not read: the run drains its write-back, and the
    dead letter is closed once the source has the id. A `missing_target_id` dead letter is
    left to a person. Nothing is marked in `dry_run`, nor when the run fails.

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
        KitError: The source, the target or the state store failed as a whole.
    """
    letters = [
        letter for letter in state.list_dead_letters(flow.id) if letter.reason != _UNKNOWN_ID
    ]
    awaiting = state.pending_write_backs(flow.id)
    replay = Replay([item.source_ref for item in letters if item.source_ref not in awaiting])
    summary = run_flow(
        flow, mapping, source, target, state, write_mode=write_mode, now=now, replay=replay
    )
    replayed = expired = 0
    if write_mode == "apply" and summary.status != "failed":
        replayed, expired = _close(flow.id, letters, replay, state)
    return ReplayResult(summary, replayed, expired, len(state.list_dead_letters(flow.id)))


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
