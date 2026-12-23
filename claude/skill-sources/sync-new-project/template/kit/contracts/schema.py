"""Export the contract models as JSON Schemas."""

import json
from pathlib import Path

from pydantic import BaseModel

from kit.contracts.models import FlowsFile, MappingFile

SCHEMAS: dict[str, type[BaseModel]] = {
    "flows.schema.json": FlowsFile,
    "mapping.schema.json": MappingFile,
}


def export_schemas(dest: Path) -> None:
    """Write one JSON Schema per contract file.

    Args:
        dest: Existing directory that receives the schemas.
    """
    for name, model in SCHEMAS.items():
        text = json.dumps(model.model_json_schema(), indent=2, sort_keys=True)
        (dest / name).write_text(f"{text}\n", encoding="utf-8")
