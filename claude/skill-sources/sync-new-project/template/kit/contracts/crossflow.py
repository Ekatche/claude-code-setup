"""Rules that involve several flows. Pure functions, each returning problems."""

from collections.abc import Sequence
from itertools import combinations

from kit.contracts.models import FieldRule, Flow, MappingFile

LoadedFlow = tuple[Flow, MappingFile]


def check_unique_ids(flows: Sequence[Flow]) -> list[str]:
    """Check that flow ids are unique."""
    ids = [flow.id for flow in flows]
    return [
        f"flows.yaml: duplicate flow id '{name}'"
        for name in sorted(set(ids))
        if ids.count(name) > 1
    ]


def check_shared_objects(loaded: Sequence[LoadedFlow]) -> list[str]:
    """Check that the mappings of one object pair agree with each other."""
    problems: list[str] = []
    for first, second in combinations(loaded, 2):
        if first[1].object == second[1].object:
            problems.extend(_check_pair(first, second))
    return problems


def _check_pair(first: LoadedFlow, second: LoadedFlow) -> list[str]:
    where = f"{first[0].mapping} and {second[0].mapping}"
    problems: list[str] = []
    if first[1].key != second[1].key:
        problems.append(f"{where}: key: must be equal for the same object")
    same_direction = first[0].direction == second[0].direction
    others = {(rule.hubspot, rule.erp): rule for rule in second[1].fields}
    for rule in first[1].fields:
        other = others.get((rule.hubspot, rule.erp))
        if other is None:
            continue
        field = f"{where}: field {rule.hubspot}/{rule.erp}"
        if rule.owner != other.owner:
            problems.append(f"{field}: owner: must be the same in every mapping")
        problem = _map_problem(rule, other, same_direction)
        if problem:
            problems.append(f"{field}: {problem}")
    return problems


def _map_problem(rule: FieldRule, other: FieldRule, same_direction: bool) -> str | None:
    if same_direction:
        if rule.map != other.map:
            return "map: must be equal between flows of the same direction"
        return None
    maps = (rule.map, other.map)
    if any(table is not None and len(set(table.values())) < len(table) for table in maps):
        return "map: cannot be inverted, two source values give the same target value"
    inverse = None if rule.map is None else {target: source for source, target in rule.map.items()}
    if other.map != inverse:
        return "map: must be the exact inverse between opposite directions"
    return None
