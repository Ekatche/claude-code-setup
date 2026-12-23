"""Run a flow on the records behind its pending dead letters, then close those that passed."""

from dataclasses import dataclass
from datetime import datetime

from kit.contracts.models import Flow, MappingFile
from kit.runner.ports import RecordSource, RecordTarget
from kit.runner.replay_letters import Replay
from kit.runner.run import run_flow
from kit.runner.write_mode import WriteMode
from kit.state.port import RunSummary, StateStore


@dataclass(frozen=True)
class ReplayResult:
    """Outcome of a replay.

    Attributes:
        summary: Summary of the run.
        replayed: Dead letters closed because their record passed.
        expired: Dead letters closed because their record is gone.
        superseded: Dead letters closed because a newer value of their key was written.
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

    They are chosen and closed by the run, under the lock of the flow. Of several dead letters
    with one key, only the newest is replayed; the older ones are superseded once it is
    written. A record that awaits its write-back is not read: the run drains its write-back,
    and the dead letter is closed once the source has the id. The source may leave some
    records to a later replay. A `missing_target_id` dead letter is left to a person. Nothing
    is marked in `dry_run`, nor when the run fails.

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
    replay = Replay()
    summary = run_flow(
        flow, mapping, source, target, state, write_mode=write_mode, now=now, replay=replay
    )
    left = len(state.list_dead_letters(flow.id))
    return ReplayResult(summary, replay.replayed, replay.expired, replay.superseded, left)
