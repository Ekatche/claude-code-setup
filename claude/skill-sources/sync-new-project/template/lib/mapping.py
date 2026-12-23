"""Mapping files: which source column goes to which HubSpot property. No I/O besides loading."""

import json
from collections.abc import Callable, Collection
from collections.abc import Mapping as ReadOnly
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lib.config import ConfigError


@dataclass(frozen=True)
class Mapping:
    """One mapping file."""

    object: str
    key_source: str
    key_hubspot: str
    fields: dict[str, str]


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Refuse a repeated name, which `json` would silently overwrite."""
    found = dict(pairs)
    if len(found) != len(pairs):
        raise ValueError("a name appears twice")
    return found


def _fault(data: Any) -> str | None:
    """Say what is wrong with the content of a mapping file, if anything."""
    if not isinstance(data, dict) or set(data) != {"object", "key", "fields"}:
        return 'it must hold exactly "object", "key" and "fields"'
    key, fields = data["key"], data["fields"]
    if not isinstance(key, dict) or set(key) != {"source", "hubspot"}:
        return '"key" must hold exactly "source" and "hubspot"'
    if not isinstance(fields, dict) or not fields:
        return '"fields" must list at least one column'
    names = [data["object"], *key.values(), *fields, *fields.values()]
    if not all(isinstance(name, str) and name for name in names):
        return "every name must be a non-empty text"
    targets = [key["hubspot"], *fields.values()]
    if len(set(targets)) != len(targets):
        return "two columns go to the same HubSpot property"
    return None


def load_mapping(path: str, converted: Collection[str] = ()) -> Mapping:
    """Read and check a mapping file; `converted` names the columns the flow file converts.

    Raises `ConfigError` when the file is missing, is not JSON, has another shape, or no longer
    lists a converted column.
    """
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=_unique)
    except OSError:
        raise ConfigError(f"{path} cannot be read: run from the project folder") from None
    except ValueError as error:
        raise ConfigError(f"{path} is not valid JSON ({error}): fix the file") from None
    fault = _fault(data)
    if fault:
        raise ConfigError(f"{path}: {fault}; fix the file")
    key = data["key"]
    for column in sorted(set(converted) - {key["source"], *data["fields"]}):
        raise ConfigError(
            f'{path} does not list column "{column}", which the flow file converts: use the '
            "same column name in both"
        )
    return Mapping(data["object"], key["source"], key["hubspot"], data["fields"])


def to_hubspot(
    row: ReadOnly[str, str],
    mapping: Mapping,
    convert: ReadOnly[str, Callable[[str], str]] | None = None,
) -> dict[str, str]:
    """Turn a source row into HubSpot properties, key included. Empty values are left out.

    `convert` gives, for a source column, the function that rewrites its value. Raises
    `ValueError` when a column is missing, the key is empty or a value cannot be converted;
    the message never holds a value.
    """
    for column in (mapping.key_source, *mapping.fields):
        if column not in row:
            raise ValueError(f'column "{column}" is missing')
    key = row[mapping.key_source].strip()
    if not key:
        raise ValueError(f'the key column "{mapping.key_source}" is empty')
    properties = {mapping.key_hubspot: key}
    for column, name in mapping.fields.items():
        value = row[column].strip()
        if not value:
            continue
        try:
            properties[name] = (convert or {}).get(column, str)(value)
        except ValueError:
            # The converter's own message would quote the value.
            raise ValueError(f'column "{column}" holds a value that cannot be converted') from None
    return properties


def to_source(properties: ReadOnly[str, str | None], mapping: Mapping) -> dict[str, str]:
    """Turn HubSpot properties into a source row; a missing property gives an empty text."""
    columns = {mapping.key_source: mapping.key_hubspot, **mapping.fields}
    return {column: properties.get(name) or "" for column, name in columns.items()}
