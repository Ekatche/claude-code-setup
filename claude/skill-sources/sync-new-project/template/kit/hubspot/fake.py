"""`HubSpotPort` in memory, for tests."""

import itertools
from collections.abc import Iterator, Sequence
from dataclasses import replace
from datetime import UTC, datetime

from kit.contracts.models import TargetValues
from kit.errors import HubSpotError
from kit.hubspot.port import HubSpotRecord, UpsertInput, UpsertOutcome
from kit.hubspot.wire import normalize_key


class FakeHubSpot:
    """Records kept per object type, under the key they were created with.

    Attributes:
        records: `records[object_type][key]`, readable and writable by tests.
    """

    def __init__(self, account: int = 1) -> None:
        """Start empty.

        Args:
            account: Account id to report.
        """
        self.records: dict[str, dict[str, HubSpotRecord]] = {}
        self._account = account
        self._ids = itertools.count(1)

    def account_id(self) -> int:
        """See `HubSpotPort.account_id`."""
        return self._account

    def batch_upsert(
        self, object_type: str, id_property: str, inputs: Sequence[UpsertInput]
    ) -> list[UpsertOutcome]:
        """See `HubSpotPort.batch_upsert`."""
        if len({normalize_key(id_property, item.key) for item in inputs}) != len(inputs):
            raise HubSpotError(400, "duplicate_in_batch")
        return [self._upsert(object_type, id_property, item) for item in inputs]

    def batch_read_by_key(
        self,
        object_type: str,
        id_property: str | None,
        keys: Sequence[str],
        properties: Sequence[str],
    ) -> dict[str, dict[str, str | None]]:
        """See `HubSpotPort.batch_read_by_key`."""
        found = {}
        for key in keys:
            stored = self._find(object_type, id_property, key)
            if stored is not None:
                record = self.records[object_type][stored]
                found[key] = {name: record.properties.get(name) for name in properties}
        return found

    def update(self, object_type: str, hubspot_id: str, values: TargetValues) -> None:
        """See `HubSpotPort.update`."""
        stored = self._find(object_type, None, hubspot_id)
        if stored is None:
            raise HubSpotError(404, "object_not_found")
        self._write(object_type, stored, values)

    def search_modified_since(
        self, object_type: str, since: datetime, until: datetime, properties: Sequence[str]
    ) -> Iterator[HubSpotRecord]:
        """See `HubSpotPort.search_modified_since`."""
        window = [
            record
            for record in self.records.get(object_type, {}).values()
            if since <= record.modified_at < until
        ]
        for record in sorted(window, key=lambda record: int(record.hubspot_id)):
            wanted = {name: record.properties.get(name) for name in properties}
            yield replace(record, properties=wanted)

    def _find(self, object_type: str, id_property: str | None, key: str) -> str | None:
        """Return the storage key of the record answering to `key`."""
        for stored, record in self.records.get(object_type, {}).items():
            value = None if id_property is None else record.properties.get(id_property)
            if value is not None and normalize_key(id_property, value) == normalize_key(
                id_property, key
            ):
                return stored
            if id_property is None and key in (record.hubspot_id, *record.merged_from):
                return stored
        return None

    def _upsert(self, object_type: str, id_property: str, item: UpsertInput) -> UpsertOutcome:
        stored = self._find(object_type, id_property, item.key)
        created = stored is None
        if stored is None:
            stored = item.key
            record = HubSpotRecord(str(next(self._ids)), {id_property: item.key}, datetime.now(UTC))
            self.records.setdefault(object_type, {})[stored] = record
        hubspot_id = self._write(object_type, stored, item.values)
        return UpsertOutcome(item.key, hubspot_id, created, None)

    def _write(self, object_type: str, stored: str, values: TargetValues) -> str:
        """Apply values as HubSpot does: `None` is not sent, `""` clears."""
        record = self.records[object_type][stored]
        changes = {name: value or None for name, value in values.items() if value is not None}
        self.records[object_type][stored] = replace(
            record, properties={**record.properties, **changes}, modified_at=datetime.now(UTC)
        )
        return record.hubspot_id
