"""Declarative models of the contracts. No I/O."""

from collections.abc import Mapping, Sequence
from graphlib import CycleError, TopologicalSorter
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Direction = Literal["erp_to_hubspot", "hubspot_to_erp"]
System = Literal["erp", "hubspot"]
Operation = Literal["create", "update"]

SourceRow = Mapping[str, str | None]
TargetValues = dict[str, str | None]

CRON_FIELDS = 5


class _Contract(BaseModel):
    """Base of every contract model: immutable, unknown keys refused."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class Trigger(_Contract):
    """What starts a flow."""

    type: Literal["schedule", "webhook", "manual"]
    cron: str | None = None
    timezone: str = "Europe/Paris"

    @field_validator("cron")
    @classmethod
    def _five_fields(cls, cron: str | None) -> str | None:
        if cron is not None and len(cron.split()) != CRON_FIELDS:
            raise ValueError("cron needs five whitespace-separated fields")
        return cron


class Window(_Contract):
    """Time window read by one run."""

    overlap_seconds: int = Field(default=300, ge=0)
    max_seconds: int = Field(default=604800, gt=0)

    @model_validator(mode="after")
    def _window_advances(self) -> Self:
        if self.overlap_seconds >= self.max_seconds:
            raise ValueError(
                f"overlap_seconds ({self.overlap_seconds}) must be lower than "
                f"max_seconds ({self.max_seconds})"
            )
        return self


class AbortPolicy(_Contract):
    """Thresholds of a systemic failure, which abort a run."""

    reject_ratio: float = Field(default=0.5, gt=0, le=1)
    min_rows: int = Field(default=20, ge=1)
    consecutive: int = Field(default=50, ge=1)


class Source(_Contract):
    """Where a flow reads its records."""

    transport: Literal["sftp", "local", "rest", "hubspot"]
    format: Literal["csv", "json"] | None = None
    pattern: str | None = None
    encoding: str = "utf-8"
    delimiter: str = ";"
    min_age_seconds: int = Field(default=60, ge=0)


class Flow(_Contract):
    """One synchronization flow."""

    id: str = Field(pattern=r"^[a-z][a-z0-9-]{1,60}$")
    direction: Direction
    mapping: str
    source: Source
    trigger: Trigger
    window: Window
    operations: frozenset[Operation] = Field(min_length=1)
    enabled: bool = True
    lock: bool = True
    after: tuple[str, ...] = ()
    on_row_error: Literal["dead_letter"] = "dead_letter"
    abort: AbortPolicy = AbortPolicy()
    after_max_age_seconds: int = Field(default=86400, gt=0)
    write_back_target: str | None = None

    @model_validator(mode="after")
    def _schedule_needs_cron(self) -> Self:
        if self.trigger.type == "schedule" and self.trigger.cron is None and not self.after:
            raise ValueError("a schedule trigger needs a cron unless the flow lists after")
        return self


def _after_problems(flows: Sequence[Flow]) -> list[str]:
    """Check that `after` names other known flows, without a cycle."""
    graph: dict[str, set[str]] = {flow.id: set() for flow in flows}
    problems: list[str] = []
    for flow in flows:
        for upstream in flow.after:
            if upstream == flow.id:
                problems.append(f"flow '{flow.id}': after: names itself")
            elif upstream in graph:
                graph[flow.id].add(upstream)
            else:
                problems.append(f"flow '{flow.id}': after: unknown flow '{upstream}'")
    try:
        TopologicalSorter(graph).prepare()
    except CycleError as error:
        problems.append(f"cycle in after: {' -> '.join(error.args[1])}")
    return problems


class FlowsFile(_Contract):
    """Content of flows.yaml."""

    version: Literal[1]
    flows: tuple[Flow, ...]

    @model_validator(mode="after")
    def _after_is_a_graph(self) -> Self:
        if problems := _after_problems(self.flows):
            raise ValueError("\n".join(problems))
        return self


class ObjectRef(_Contract):
    """The object synchronized, named on both sides."""

    hubspot: str
    erp: str


class Key(_Contract):
    """Reconciliation key, named on both sides."""

    hubspot: str
    erp: str
    transforms: tuple[str, ...] = ()


class WriteBack(_Contract):
    """Field that receives the id of a created record, per side."""

    erp: str | None = None
    hubspot: str | None = None


class FieldRule(_Contract):
    """How one field is synchronized."""

    hubspot: str
    erp: str
    owner: System
    write: Literal["always", "if_empty"] = "always"
    required: bool = False
    transforms: tuple[str, ...] = ()
    map: dict[str, str] | None = None
    on_unmapped: Literal["reject_row", "skip_field", "default"] = "reject_row"
    default: str | None = None

    @model_validator(mode="after")
    def _default_is_given(self) -> Self:
        if self.on_unmapped == "default" and self.default is None:
            raise ValueError("on_unmapped 'default' needs a default value")
        return self


class MappingFile(_Contract):
    """Content of one mapping file."""

    version: Literal[1]
    flow: str
    object: ObjectRef
    key: Key
    write_back: WriteBack | None = None
    fields: tuple[FieldRule, ...]
