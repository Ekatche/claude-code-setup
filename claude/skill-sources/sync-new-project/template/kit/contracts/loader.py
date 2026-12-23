"""Read the contract files and validate a project."""

from pathlib import Path

import yaml
from pydantic import BaseModel, ValidationError

from kit.contracts.crossflow import LoadedFlow, check_flow_graph, check_shared_objects
from kit.contracts.models import Flow, FlowsFile, MappingFile
from kit.errors import ContractError

# Task 3 replaces this set with the transform registry.
KNOWN_TRANSFORMS: frozenset[str] = frozenset(
    {"trim", "upper", "lower", "collapse_spaces", "to_number", "to_iso_date"}
)
FILE_TRANSPORTS = frozenset({"sftp", "local"})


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
    problems = check_flow_graph(flows)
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
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.MarkedYAMLError as error:
        # str(error) quotes the offending line: keep only the position.
        line = f" at line {error.problem_mark.line + 1}" if error.problem_mark else ""
        raise ContractError([f"{name}: invalid YAML{line}: {error.problem}"]) from error
    except OSError as error:
        raise ContractError([f"{name}: cannot be read: {error.strerror}"]) from error
    # safe_load also leaks ValueError, KeyError and AttributeError on bad explicit tags.
    except (yaml.YAMLError, ValueError, KeyError, AttributeError) as error:
        raise ContractError([f"{name}: invalid content: {type(error).__name__}"]) from error
    if not isinstance(document, dict):
        raise ContractError([f"{name}: the document must be a mapping"])
    try:
        return model.model_validate(document)
    except ValidationError as error:
        raise ContractError(
            [
                f"{name}: {'.'.join(str(part) for part in item['loc'])}: {item['msg']}"
                for item in error.errors(include_url=False, include_input=False)
            ]
        ) from error


def _check_mapping(flow: Flow, mapping: MappingFile) -> list[str]:
    """Check one mapping against the flow that references it."""
    problems: list[str] = []
    if mapping.flow != flow.id:
        problems.append(
            f"{flow.mapping}: flow: names '{mapping.flow}' but is referenced by '{flow.id}'"
        )
    for index, rule in enumerate(mapping.fields):
        problems.extend(
            f"{flow.mapping}: fields.{index}.transforms: unknown transform '{transform}'"
            for transform in rule.transforms
            if transform not in KNOWN_TRANSFORMS
        )
    source_side = "erp" if flow.direction == "erp_to_hubspot" else "hubspot"
    writes_source = mapping.write_back and getattr(mapping.write_back, source_side)
    read_only = flow.source.transport in FILE_TRANSPORTS and flow.write_back_target is None
    if writes_source and read_only:
        problems.append(
            f"{flow.mapping}: write_back.{source_side}: a {flow.source.transport} source "
            "is read-only, set write_back_target in flows.yaml"
        )
    return problems
