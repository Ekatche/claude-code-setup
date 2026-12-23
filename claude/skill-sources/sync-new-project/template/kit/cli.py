"""Command line of a project: `python -m kit <command>`, run from the project root."""

import argparse
import importlib
import sys
import tomllib
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol, cast

from pydantic import ValidationError

from kit.contracts.loader import load_flows, load_mapping, validate_project
from kit.contracts.models import Flow, FlowsFile, MappingFile
from kit.errors import ContractError, CursorMissing, WriteNotAllowed, error_code
from kit.observability.log import get_logger
from kit.runner.ports import RecordSource, RecordTarget
from kit.runner.replay import replay_flow
from kit.runner.run import run_flow
from kit.runner.write_mode import WriteMode, resolve_write_mode
from kit.scheduler import service
from kit.settings import Settings
from kit.state.port import RunSummary, StateStore
from kit.state.postgres import PostgresStateStore

_LOGGER = get_logger(__name__)
_FAILED = 1
_USAGE = 2  # unknown flow, bad argument or configuration


class Adapters(Protocol):
    """What the composition root of a project opens for the flows of one process."""

    def source(self, flow: Flow, mapping: MappingFile, state: StateStore) -> RecordSource: ...

    def target(self, flow: Flow, mapping: MappingFile) -> RecordTarget: ...

    def close(self) -> None: ...


class CompositionRoot(Protocol):
    """Module `<project_package>.entrypoints.composition`."""

    def build_state(self, settings: Settings) -> StateStore: ...

    def open_adapters(self, settings: Settings) -> Adapters: ...


@dataclass(frozen=True)
class _Project:
    """An opened project: its contracts, its settings and what its flows work with."""

    root: Path
    flows: FlowsFile
    settings: Settings
    state: StateStore
    adapters: Adapters

    def flow(self, flow_id: str) -> Flow:
        return next(flow for flow in self.flows.flows if flow.id == flow_id)


def main(argv: Sequence[str], environ: Mapping[str, str]) -> int:
    """Run one command.

    Args:
        argv: Arguments after the program name.
        environ: Variables of the process.

    Returns:
        0 on success, 1 when a run failed or `validate` found a problem, 2 for an unknown
        flow, a bad argument or an invalid configuration.
    """
    try:
        arguments = _parser().parse_args(argv)
    except SystemExit as stop:  # argparse has printed its message
        return stop.code if isinstance(stop.code, int) else _USAGE
    try:
        if arguments.command == "validate":
            return _validate(Path.cwd())
        with _open(Path.cwd(), environ) as project:
            return _dispatch(arguments, project)
    except ContractError as error:
        for problem in error.problems:
            print(problem, file=sys.stderr)
        return _USAGE
    except CursorMissing as error:
        print(
            f"failed: {error.reason}: no cursor yet; start this flow once with "
            "`run <flow> --apply --since <ISO 8601 instant>`",
            file=sys.stderr,
        )
        return _FAILED
    except WriteNotAllowed as error:
        print(error, file=sys.stderr)
        return _FAILED
    except Exception as error:  # noqa: BLE001 (a traceback could print an environment value)
        print(f"failed: {error_code(error)}", file=sys.stderr)
        _LOGGER.error("command_failed", extra={"fields": {"code": error_code(error)}})
        return _FAILED


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m kit", allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("validate", help="check flows.yaml and the mappings")
    commands.add_parser("scheduler", help="run the flows on their schedule")
    for name, text in (("run", "run one flow"), ("replay", "replay its dead letters")):
        command = commands.add_parser(name, help=text, allow_abbrev=False)
        command.add_argument("flow_id")
        command.add_argument("--apply", action="store_true", help="write (default: dry run)")
        if name == "run":
            command.add_argument("--since", type=_instant, help="ISO 8601 with its offset")
    commands.add_parser("dead-letters", help="list the pending ones").add_argument("flow_id")
    return parser


def _instant(text: str) -> datetime:
    try:
        value = datetime.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError("not an ISO 8601 date and time") from None
    if value.utcoffset() is None:
        raise argparse.ArgumentTypeError("a timezone offset is required")
    if value > datetime.now(UTC):
        raise argparse.ArgumentTypeError("the instant is in the future")
    return value


def _composition(root: Path) -> CompositionRoot:
    """Import the composition root of the project; this registers its transforms.

    Raises:
        ContractError: pyproject.toml does not name the project package.
    """
    try:
        document = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
        package = document["tool"]["kit"]["project_package"]
    except (OSError, tomllib.TOMLDecodeError, KeyError) as error:
        raise ContractError(["pyproject.toml: [tool.kit] project_package is required"]) from error
    module = importlib.import_module(f"{package}.entrypoints.composition")
    return cast(CompositionRoot, module)


def _problems(root: Path) -> list[str]:
    problems = validate_project(root)
    try:
        flows = load_flows(root / "flows.yaml")
    except ContractError:  # already among the problems
        return problems
    return problems + service.check_schedules(flows)


def _validate(root: Path) -> int:
    _composition(root)
    problems = _problems(root)
    for problem in problems:
        print(problem)
    return _FAILED if problems else 0


@contextmanager
def _open(root: Path, environ: Mapping[str, str]) -> Iterator[_Project]:
    """Check the contracts and the settings, then open the project; close it on exit.

    Raises:
        ContractError: A contract or a setting is invalid.
    """
    composition = _composition(root)
    if problems := _problems(root):
        raise ContractError(problems)
    try:
        settings = Settings.from_env(environ)
    except ValidationError as error:  # `str` hides the input values; `errors()` does not
        raise ContractError([str(error)]) from None
    state = composition.build_state(settings)
    if isinstance(state, PostgresStateStore):
        state.ensure_schema()
    adapters = composition.open_adapters(settings)
    try:
        yield _Project(root, load_flows(root / "flows.yaml"), settings, state, adapters)
    finally:
        adapters.close()


def _dispatch(arguments: argparse.Namespace, project: _Project) -> int:
    if arguments.command == "scheduler":
        return _schedule(project)
    flow_id: str = arguments.flow_id
    if flow_id not in {flow.id for flow in project.flows.flows}:
        print(f"unknown flow: {flow_id}", file=sys.stderr)
        return _USAGE
    flow = project.flow(flow_id)
    if arguments.command == "dead-letters":
        return _dead_letters(project, flow)
    if arguments.command == "replay":
        return _replay(project, flow, apply=arguments.apply)
    mode = resolve_write_mode(project.settings, manual=True, apply_flag=arguments.apply)
    summary = _run(project, flow, mode, since=arguments.since)
    print(_describe(summary))
    return _FAILED if summary.status == "failed" else 0


def _run(
    project: _Project, flow: Flow, write_mode: WriteMode, since: datetime | None = None
) -> RunSummary:
    mapping = load_mapping(project.root / flow.mapping)
    return run_flow(
        flow,
        mapping,
        project.adapters.source(flow, mapping, project.state),
        project.adapters.target(flow, mapping),
        project.state,
        write_mode=write_mode,
        now=datetime.now(UTC),
        since_override=since,
    )


def _describe(summary: RunSummary) -> str:
    return (
        f"flow={summary.flow_id} status={summary.status} dry_run={str(summary.dry_run).lower()} "
        f"read={summary.read} written={summary.written} "
        f"skipped={summary.skipped_unchanged} rejected={summary.rejected}"
    )


def _dead_letters(project: _Project, flow: Flow) -> int:
    for letter in project.state.list_dead_letters(flow.id):
        print(f"{letter.id} {letter.reason} {letter.source_ref}")
    return 0


def _replay(project: _Project, flow: Flow, *, apply: bool) -> int:
    mode = resolve_write_mode(project.settings, manual=True, apply_flag=apply)
    mapping = load_mapping(project.root / flow.mapping)
    result = replay_flow(
        flow,
        mapping,
        project.adapters.source(flow, mapping, project.state),
        project.adapters.target(flow, mapping),
        project.state,
        write_mode=mode,
        now=datetime.now(UTC),
    )
    print(
        f"{_describe(result.summary)} replayed={result.replayed} "
        f"expired={result.expired} superseded={result.superseded} pending={result.pending}"
    )
    return _FAILED if result.summary.status == "failed" else 0


def _schedule(project: _Project) -> int:
    mode = resolve_write_mode(project.settings, manual=False, apply_flag=False)
    service.run_scheduler(
        project.flows,
        project.settings,
        state=project.state,
        run_one=lambda flow_id: _run(project, project.flow(flow_id), mode),
    )
    return 0
