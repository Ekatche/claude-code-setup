"""`RecordTarget` and `RecordSource` over the HubSpot port."""

from collections.abc import Iterator, Sequence
from datetime import UTC, datetime

from kit.contracts.models import MappingFile
from kit.errors import (
    HubSpotError,
    PartialUpsert,
    PartialWrite,
    RowRejected,
    TransportError,
    WriteNotAllowed,
)
from kit.hubspot.port import HubSpotPort, UpsertInput, UpsertOutcome
from kit.hubspot.wire import normalize_key
from kit.mapping.engine import MappedRecord
from kit.observability.log import get_logger
from kit.runner.ports import RejectedItem, SourceItem, WriteOutcome

# A first run reads everything.
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)

_logger = get_logger(__name__)


class _Account:
    """Refuse to go on until the account of the token is the expected one."""

    def __init__(self, port: HubSpotPort, expected: int) -> None:
        self._port = port
        self._expected = expected
        self._checked = False

    def check(self) -> None:
        """Ask for the account once.

        Raises:
            WriteNotAllowed: The token belongs to another account.
        """
        if not self._checked:
            if self._port.account_id() != self._expected:
                raise WriteNotAllowed("the HubSpot token belongs to another account")
            self._checked = True


class HubSpotTarget:
    """Upsert records on the unique property the mapping names as key."""

    def __init__(self, port: HubSpotPort, mapping: MappingFile, *, expected_account: int) -> None:
        self._port = port
        self._object = mapping.object.hubspot
        self._key = mapping.key.hubspot
        self._account = _Account(port, expected_account)

    def existing(
        self, keys: Sequence[str], fields: Sequence[str]
    ) -> dict[str, dict[str, str | None]]:
        """See `RecordTarget.existing`."""
        return self._port.batch_read_by_key(self._object, self._key, keys, fields)

    def write(
        self, records: Sequence[MappedRecord], operations: frozenset[str]
    ) -> list[WriteOutcome]:
        """See `RecordTarget.write`.

        Raises:
            WriteNotAllowed: The token belongs to another account.
            PartialWrite: HubSpot failed after it had answered for the first records.
        """
        self._account.check()
        refusals = self._refusals(records, operations)
        inputs = [
            UpsertInput(record.key, record.values)
            for record, refusal in zip(records, refusals, strict=True)
            if record.key is not None and refusal is None
        ]
        try:
            done = self._port.batch_upsert(self._object, self._key, inputs) if inputs else []
        except PartialUpsert as partial:
            known = _in_order(records, refusals, partial.outcomes)
            raise PartialWrite(known, partial.cause) from None
        return _in_order(records, refusals, done)

    def _refusals(
        self, records: Sequence[MappedRecord], operations: frozenset[str]
    ) -> list[str | None]:
        """Say, per record, why it cannot be sent, `None` when it can."""
        present = self._present(records, operations)
        taken: set[str] = set()
        refusals: list[str | None] = []
        for record in records:
            if record.key is None:  # HubSpot records are only created under their key
                refusals.append("missing_key")
                continue
            normalized = normalize_key(self._key, record.key)
            if present is not None and _operation(record.key, present) not in operations:
                refusals.append("operation_not_allowed")
            elif normalized in taken:  # the port refuses the whole batch for a repeated key
                refusals.append("duplicate_key_in_batch")
            else:
                taken.add(normalized)
                refusals.append(None)
        return refusals

    def _present(
        self, records: Sequence[MappedRecord], operations: frozenset[str]
    ) -> set[str] | None:
        """Give the keys that exist, `None` when both operations are allowed."""
        if {"create", "update"} <= operations:
            return None
        keys = [record.key for record in records if record.key is not None]
        return set(self._port.batch_read_by_key(self._object, self._key, keys, [self._key]))


class HubSpotSource:
    """Read the records changed in a window, and write the ids of the target back on them."""

    def __init__(self, port: HubSpotPort, mapping: MappingFile, *, expected_account: int) -> None:
        self._port = port
        self._object = mapping.object.hubspot
        owned = (rule.hubspot for rule in mapping.fields if rule.owner == "hubspot")
        self._properties = list(dict.fromkeys((mapping.key.hubspot, *owned)))
        self._write_back = mapping.write_back.hubspot if mapping.write_back else None
        self._account = _Account(port, expected_account)

    def read(self, since: datetime | None, until: datetime) -> Iterator[SourceItem | RejectedItem]:
        """See `RecordSource.read`. Records come in id order, not oldest first.

        Raises:
            WriteNotAllowed: The token belongs to another account.
        """
        self._account.check()
        records = self._port.search_modified_since(
            self._object, since or _EPOCH, until, self._properties
        )
        for record in records:
            if record.merged_from:
                fields = {
                    "object": self._object,
                    "hubspot_id": record.hubspot_id,
                    "merged_from": list(record.merged_from),
                }
                _logger.warning("merged_record_seen", extra={"fields": fields})
            yield SourceItem(f"{self._object}:{record.hubspot_id}", record.properties)

    def read_refs(self, refs: Sequence[str]) -> Iterator[SourceItem | RejectedItem]:
        """See `RecordSource.read_refs`.

        Raises:
            WriteNotAllowed: The token belongs to another account.
        """
        self._account.check()
        ids = [_record_id(ref) for ref in refs]
        found = self._port.batch_read_by_key(self._object, None, ids, self._properties)
        for ref, hubspot_id in zip(refs, ids, strict=True):
            row = found.get(hubspot_id)
            yield RejectedItem(ref, "source_gone") if row is None else SourceItem(ref, row)

    def replay_batch(self, refs: Sequence[str]) -> list[str]:
        """See `RecordSource.replay_batch`: records are independent, all are read."""
        return list(refs)

    def start_writing(self) -> None:
        """Do nothing: a record is always read with its current values."""

    def commit(self, *, success: bool) -> None:
        """Do nothing: a search opens nothing."""

    def write_back(self, ref: str, target_id: str) -> None:
        """See `RecordSource.write_back`.

        Raises:
            WriteNotAllowed: The token belongs to another account.
            TransportError: `write_back_unsupported` when the mapping names no property.
        """
        if self._write_back is None:
            raise TransportError("write_back_unsupported")
        self._account.check()
        try:
            self._port.update(self._object, _record_id(ref), {self._write_back: target_id})
        except HubSpotError as error:
            if error.category == "auth" or error.status == 408:  # a timeout is transient
                raise
            raise RowRejected("write_back_refused", error.category) from None


def _in_order(
    records: Sequence[MappedRecord],
    refusals: Sequence[str | None],
    done: Sequence[UpsertOutcome],
) -> list[WriteOutcome]:
    """Give one outcome per record, up to the first one that was sent and has no answer."""
    answers = iter(done)
    results: list[WriteOutcome] = []
    for record, refusal in zip(records, refusals, strict=True):
        if refusal is not None:
            results.append(WriteOutcome(record.key, None, False, refusal))
            continue
        answer = next(answers, None)
        if answer is None:
            break
        results.append(WriteOutcome(record.key, answer.hubspot_id, answer.created, answer.error))
    return results


def _operation(key: str, present: set[str]) -> str:
    return "update" if key in present else "create"


def _record_id(ref: str) -> str:
    """Give the record id of a `<object>:<hubspot id>` ref."""
    return ref.rpartition(":")[2]
