"""Turn mapped records into what is sent to the target."""

from collections.abc import Sequence
from dataclasses import replace

from kit.contracts.models import TargetValues
from kit.mapping.engine import MappedRecord
from kit.runner.ports import RecordTarget


def outgoing_records(target: RecordTarget, records: Sequence[MappedRecord]) -> list[MappedRecord]:
    """Drop empty values, and `if_empty` fields the target already fills."""
    guarded = [record for record in records if record.key is not None and record.if_empty]
    current: dict[str, dict[str, str | None]] = {}
    if guarded:
        keys = [record.key for record in guarded if record.key is not None]
        fields = sorted(frozenset().union(*(record.if_empty for record in guarded)))
        current = target.existing(keys, fields)
    outgoing: list[MappedRecord] = []
    for record in records:
        filled = current.get(record.key, {}) if record.key is not None else {}
        values: TargetValues = {
            name: value
            for name, value in record.values.items()
            if value is not None and not (name in record.if_empty and filled.get(name))
        }
        outgoing.append(replace(record, values=values))
    return outgoing
