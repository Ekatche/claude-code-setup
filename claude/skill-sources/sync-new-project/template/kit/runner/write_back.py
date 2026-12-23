"""Give the source the ids of created records, keeping each one until the source has it."""

from collections.abc import Sequence
from dataclasses import dataclass

from kit.errors import RowRejected
from kit.runner.ports import RecordSource
from kit.state.port import UNKNOWN_ID, StateStore

# Ref of a record that became a dead letter, and the code of why.
type Refusal = tuple[str, str]


@dataclass(frozen=True)
class Creation:
    """A created record whose id is due to the source.

    Attributes:
        ref: `SourceItem.ref` of the record.
        key: Reconciliation key, `None` when unknown.
        target_id: Id the target gave, `None` when it gave none.
    """

    ref: str
    key: str | None
    target_id: str | None


def save_due(flow_id: str, creations: Sequence[Creation], state: StateStore) -> list[Refusal]:
    """Store every id before any is written back; return the records that came without one."""
    missing: list[Refusal] = []
    for creation in creations:
        if creation.target_id is None:
            state.add_dead_letter(flow_id, creation.key, UNKNOWN_ID, creation.ref)
            missing.append((creation.ref, UNKNOWN_ID))
        else:
            state.save_write_back(flow_id, creation.ref, creation.target_id)
    return missing


def deliver(
    flow_id: str, creations: Sequence[Creation], source: RecordSource, state: StateStore
) -> list[Refusal]:
    """Write stored ids back; return the records the source refused.

    A refused record becomes a dead letter and keeps its entry.

    Raises:
        KitError: The source failed as a whole; the entries not delivered are kept.
    """
    refused: list[Refusal] = []
    for creation in creations:
        if creation.target_id is None:
            continue
        try:
            source.write_back(creation.ref, creation.target_id)
        except RowRejected as error:
            state.add_dead_letter(flow_id, creation.key, error.reason, creation.ref)
            refused.append((creation.ref, error.reason))
        else:
            state.clear_write_back(flow_id, creation.ref)
    return refused


def drain(flow_id: str, source: RecordSource, state: StateStore) -> list[Refusal]:
    """Retry the write-backs earlier runs left pending; see `deliver`."""
    pending = state.pending_write_backs(flow_id)
    creations = [Creation(ref, None, target_id) for ref, target_id in pending.items()]
    return deliver(flow_id, creations, source, state)
