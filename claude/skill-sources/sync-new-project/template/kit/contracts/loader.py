"""Read the contract files and validate a project."""

from collections import Counter
from pathlib import Path

import yaml
from pydantic import BaseModel, ValidationError
from yaml.constructor import ConstructorError

from kit.contracts.crossflow import LoadedFlow, check_shared_objects, check_unique_ids
from kit.contracts.models import Flow, FlowsFile, MappingFile
from kit.errors import ContractError
from kit.mapping import transforms

FILE_TRANSPORTS = frozenset({"sftp", "local"})


class _UniqueKeyLoader(yaml.SafeLoader):
    """Safe loader that refuses a key written twice in one mapping."""

    # Checked at composition: construction rewrites the nodes to apply `<<` merges.
    # The ignores cover a wrong stub: PyYAML passes the anchor name, not a dict.
    def compose_mapping_node(self, anchor: str | None) -> yaml.MappingNode:  # type: ignore[override]
        node = super().compose_mapping_node(anchor)  # type: ignore[arg-type]
        seen: set[tuple[str, str]] = set()
        for key, _ in node.value:
            if not isinstance(key, yaml.ScalarNode):
                continue
            if (key.tag, key.value) in seen:
                raise ConstructorError(None, None, "found a repeated key", key.start_mark)
            seen.add((key.tag, key.value))
        return node


def load_flows(path: Path) -> FlowsFile:
    """Load flows.yaml.

    Args:
        path: File to read.

    Returns:
        The validated flows.

    Raises:
        ContractError: The file cannot be read or breaks the contract.
    """
    return _load(path, FlowsFile, path.name)


def load_mapping(path: Path) -> MappingFile:
    """Load one mapping file.

    Args:
        path: File to read.

    Returns:
        The validated mapping.

    Raises:
        ContractError: The file cannot be read or breaks the contract.
    """
    return _load(path, MappingFile, path.name)


def validate_project(root: Path) -> list[str]:
    """Validate flows.yaml, its mapping files and the rules between them.

    Args:
        root: Project directory holding flows.yaml.

    Returns:
        One line per problem, empty when the project is valid.
    """
    try:
        flows = _load(root / "flows.yaml", FlowsFile, "flows.yaml").flows
    except ContractError as error:
        return error.problems
    problems = check_unique_ids(flows)
    loaded: list[LoadedFlow] = []
    for flow in flows:
        try:
            mapping = _load(root / flow.mapping, MappingFile, flow.mapping)
        except ContractError as error:
            problems.extend(error.problems)
            continue
        problems.extend(_check_mapping(flow, mapping))
        loaded.append((flow, mapping))
    return problems + check_shared_objects(loaded)


def _load[ModelT: BaseModel](path: Path, model: type[ModelT], name: str) -> ModelT:
    """Parse one YAML file into a model, naming it `name` in the problems."""
    try:
        document = yaml.load(path.read_text(encoding="utf-8"), Loader=_UniqueKeyLoader)
    except yaml.MarkedYAMLError as error:
        # str(error) quotes the offending line: keep only the position.
        line = f" at line {error.problem_mark.line + 1}" if error.problem_mark else ""
        raise ContractError([f"{name}: invalid YAML{line}: {error.problem}"]) from error
    except OSError as error:
        raise ContractError([f"{name}: cannot be read: {error.strerror}"]) from error
    # PyYAML also leaks built-in errors on odd scalars, bad explicit tags and very deep nesting.
    except (
        yaml.YAMLError,
        ArithmeticError,
        AttributeError,
        LookupError,
        TypeError,
        ValueError,
        RecursionError,
    ) as error:
        raise ContractError([f"{name}: invalid content: {type(error).__name__}"]) from error
    if not isinstance(document, dict):
        raise ContractError([f"{name}: the document must be a mapping"])
    try:
        return model.model_validate(document)
    except ValidationError as error:
        raise ContractError(
            [
                line
                for item in error.errors(include_url=False, include_input=False)
                for line in _problem_lines(name, item["loc"], item["msg"])
            ]
        ) from error


def _problem_lines(name: str, loc: tuple[int | str, ...], message: str) -> list[str]:
    """Name one validation error; a whole-file check gives one line per problem it found."""
    if loc:
        return [f"{name}: {'.'.join(str(part) for part in loc)}: {message}"]
    return [f"{name}: {line}" for line in message.removeprefix("Value error, ").splitlines()]


def _check_mapping(flow: Flow, mapping: MappingFile) -> list[str]:
    """Check one mapping against the flow that references it."""
    problems: list[str] = []
    if mapping.flow != flow.id:
        problems.append(
            f"{flow.mapping}: flow: names '{mapping.flow}' but is referenced by '{flow.id}'"
        )
    problems.extend(_check_transform_names(flow.mapping, mapping))
    problems.extend(_check_repeated_fields(flow.mapping, mapping))
    problems.extend(_check_key_fields(flow.mapping, mapping))
    source_side = "erp" if flow.direction == "erp_to_hubspot" else "hubspot"
    writes_source = mapping.write_back and getattr(mapping.write_back, source_side)
    read_only = flow.source.transport in FILE_TRANSPORTS and flow.write_back_target is None
    if writes_source and read_only:
        problems.append(
            f"{flow.mapping}: write_back.{source_side}: a {flow.source.transport} source "
            "is read-only, set write_back_target in flows.yaml"
        )
    return problems


def _check_transform_names(name: str, mapping: MappingFile) -> list[str]:
    """Check that the key and the field rules only name registered transforms."""
    used = [("key", mapping.key.transforms)]
    used += [(f"fields.{index}", rule.transforms) for index, rule in enumerate(mapping.fields)]
    return [
        f"{name}: {where}.transforms: unknown transform '{transform}'"
        for where, names in used
        for transform in names
        if transform not in transforms.names()
    ]


def _check_key_fields(name: str, mapping: MappingFile) -> list[str]:
    """Check that no field rule names a key property, which only the key may fill."""
    return [
        f"{name}: fields.{index}: {side} field '{field}' is the reconciliation key"
        for index, rule in enumerate(mapping.fields)
        for side, field, key in (
            ("hubspot", rule.hubspot, mapping.key.hubspot),
            ("erp", rule.erp, mapping.key.erp),
        )
        if field == key
    ]


def _check_repeated_fields(name: str, mapping: MappingFile) -> list[str]:
    """Check that each field, on either side, belongs to one rule only."""
    sides = {
        "hubspot": Counter(rule.hubspot for rule in mapping.fields),
        "erp": Counter(rule.erp for rule in mapping.fields),
    }
    return [
        f"{name}: fields: {side} field '{field}' is used by several rules"
        for side, counts in sides.items()
        for field, count in counts.items()
        if count > 1
    ]
