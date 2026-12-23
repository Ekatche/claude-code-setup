"""Apply a mapping file to one source record. No I/O."""

from dataclasses import dataclass

from kit.contracts.models import (
    Direction,
    FieldRule,
    Key,
    MappingFile,
    SourceRow,
    System,
    TargetValues,
)
from kit.errors import RowRejected
from kit.mapping import transforms


@dataclass(frozen=True)
class MappedRecord:
    """A source record translated for the target system.

    Attributes:
        key: Normalized reconciliation key, `None` when the target assigns it on create.
        values: Value of each target field, the target key property included.
        if_empty: Target fields of `values` that never replace an existing value.
    """

    key: str | None
    values: TargetValues
    if_empty: frozenset[str]


def apply_mapping(mapping: MappingFile, row: SourceRow, direction: Direction) -> MappedRecord:
    """Translate one source record according to a mapping.

    Args:
        mapping: Rules of the flow.
        row: Record read from the source system.
        direction: Which system is the source.

    Returns:
        The key and the values to write to the target system.

    Raises:
        RowRejected: The record cannot be mapped; the detail never holds a source value.
        ContractError: A rule names an unknown transform.
    """
    source: System = "erp" if direction == "erp_to_hubspot" else "hubspot"
    target: System = "hubspot" if source == "erp" else "erp"
    key = _read_key(mapping, row, source, target)
    try:
        values, if_empty = _map_fields(mapping, row, source, target)
    except RowRejected as error:
        raise RowRejected(error.reason, error.detail, key) from None
    values[_field_name(mapping.key, target)] = key
    return MappedRecord(key=key, values=values, if_empty=if_empty)


def _map_fields(
    mapping: MappingFile, row: SourceRow, source: System, target: System
) -> tuple[TargetValues, frozenset[str]]:
    """Apply the field rules the source owns; return the values and the `if_empty` fields."""
    values: TargetValues = {}
    if_empty: set[str] = set()
    for rule in mapping.fields:
        if rule.owner != source:
            continue
        field = _field_name(rule, target)
        raw = row.get(_field_name(rule, source))
        if raw is None or not raw.strip():
            if rule.required:
                raise RowRejected("missing_required_field", field)
            values[field] = None
        else:
            value = _transform(rule.transforms, raw, field)
            if rule.map is None or value in rule.map:
                values[field] = value if rule.map is None else rule.map[value]
            elif rule.on_unmapped == "reject_row":
                raise RowRejected("unmapped_value", field)
            elif rule.on_unmapped == "default":
                values[field] = rule.default
            else:
                continue
        if rule.write == "if_empty":
            if_empty.add(field)
    return values, frozenset(if_empty)


def _field_name(names: FieldRule | Key, side: System) -> str:
    """Name of the field of a rule, or of the key, on one side."""
    return names.erp if side == "erp" else names.hubspot


def _read_key(mapping: MappingFile, row: SourceRow, source: System, target: System) -> str | None:
    """Read, strip and transform the key; `None` only when the target assigns it."""
    name = _field_name(mapping.key, source)
    key = (row.get(name) or "").strip()
    if key:
        key = _transform(mapping.key.transforms, key, _field_name(mapping.key, target))
    if key.strip():
        return key
    write_back = mapping.write_back
    if write_back is not None and getattr(write_back, source) == name:
        return None
    raise RowRejected("missing_key", name)


def _transform(names: tuple[str, ...], value: str, field: str) -> str:
    """Run the named transforms in order, naming the field in a rejection."""
    try:
        for name in names:
            value = transforms.get(name)(value)
    except RowRejected as error:
        raise RowRejected(error.reason, field) from None
    return value
