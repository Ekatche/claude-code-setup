"""A file flow whose exports, runs and replays a test chooses one by one."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from kit.contracts.models import AbortPolicy, MappingFile
from kit.errors import PartialWrite, TransportError
from kit.mapping.engine import MappedRecord
from kit.runner.adapters import CsvFileSource
from kit.runner.ports import WriteOutcome
from kit.runner.replay import ReplayResult, replay_flow
from kit.runner.run import run_flow
from kit.runner.write_mode import WriteMode
from kit.state.port import RunSummary
from kit.transports.local import LocalFileTransport
from tests.kit.fakes import FLOW as RUNNER_FLOW
from tests.kit.fakes import FakeTarget
from tests.kit.test_adapters import FLOW, MAPPING, PARAMS, Inbox

FLOW_OF_FILES = RUNNER_FLOW.model_copy(update={"id": FLOW})


def with_key(transform: str) -> MappingFile:
    """The mapping of the flow, with a transform on its key."""
    key = {"hubspot": "erp_id", "erp": "code", "transforms": [transform]}
    return MappingFile.model_validate({**MAPPING.model_dump(), "key": key})


# Rejects a key that is not a number, before the key is known: the dead letter has none.
NUMBERS_ONLY = with_key("to_number")
UPPER = with_key("upper")
# Rejects every row once its key is known.
NO_VALUE = MappingFile.model_validate(
    {
        **MAPPING.model_dump(),
        "fields": [{"hubspot": "name", "erp": "name", "owner": "erp", "map": {"-": "-"}}],
    }
)


@dataclass
class HoldingTarget(FakeTarget):
    """`FakeTarget` that keeps the name each key holds.

    With `fails_after`, a call handles that many records at most, then fails as an outage does.
    With `loses_answer`, a call that fails says nothing of what it handled: all, by default.
    """

    held: dict[str | None, str | None] = field(default_factory=dict)
    fails_after: int | None = None
    loses_answer: bool = False

    def write(
        self, records: Sequence[MappedRecord], operations: frozenset[str]
    ) -> list[WriteOutcome]:
        outcomes = self._hold(records[: self.fails_after], operations)
        if self.loses_answer:
            raise TransportError("target: timeout")
        if self.fails_after is None:
            return outcomes
        raise PartialWrite(outcomes, TransportError("target: status 503"))

    def _hold(
        self, records: Sequence[MappedRecord], operations: frozenset[str]
    ) -> list[WriteOutcome]:
        outcomes = FakeTarget.write(self, records, operations)
        for record, outcome in zip(records, outcomes, strict=True):
            if outcome.error is None:
                self.held[record.key] = record.values["name"]
        return outcomes


class SpyTransport(LocalFileTransport):
    """Local transport that notes its reads and calls a hook during the first one."""

    def __init__(self, root: Path, on_first_read: Callable[[], object] = lambda: None) -> None:
        super().__init__(root)
        self.reads: list[str] = []
        self._hook: Callable[[], object] | None = on_first_read

    def read(self, name: str) -> bytes:
        self.reads.append(name)
        data = super().read(name)
        if self._hook is not None:
            hook, self._hook = self._hook, None
            hook()
        return data


class World:
    """One flow over a temporary folder. Every archive gets its own second."""

    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        root.mkdir(exist_ok=True)
        self.inbox = Inbox(root)
        self.state = self.inbox.state
        self.target = HoldingTarget()
        self.encoding = "utf-8"
        self.mapping = MAPPING
        self.flow = FLOW_OF_FILES
        self._age = 1_000_000
        self._archived_at = datetime(2026, 1, 1, tzinfo=UTC)
        monkeypatch.setattr("kit.transports.local.archive_name", self._archive_name)

    def drop(
        self, name: str, *rows: tuple[str, str], refused: bool = False, twin: bool = False
    ) -> None:
        """Drop an export newer than the previous ones; a refused one is not UTF-8."""
        lines = ["code;name", *(f"{code};{value}" for code, value in rows)]
        if refused:
            lines.append("Z;\xe9")
        self._age -= 100
        data = "\n".join(lines).encode("latin-1") + b"\n"
        for copy in (name, f"{name}_twin")[: 2 if twin else 1]:
            self.inbox.drop(f"companies_{copy}.csv", data, age=self._age)

    def abort_from(self, min_rows: int) -> None:
        """Abort the runs that reject over half of at least this many rows."""
        abort = AbortPolicy(min_rows=min_rows)
        self.flow = self.flow.model_copy(update={"abort": abort})

    def run(self, mode: WriteMode = "apply") -> RunSummary:
        return run_flow(
            self.flow,
            self.mapping,
            self._source(LocalFileTransport(self.inbox.root)),
            self.target,
            self.state,
            write_mode=mode,
            now=datetime.now(UTC),
        )

    def replay(
        self, mode: WriteMode = "apply", transport: LocalFileTransport | None = None
    ) -> ReplayResult:
        return replay_flow(
            self.flow,
            self.mapping,
            self._source(transport or LocalFileTransport(self.inbox.root)),
            self.target,
            self.state,
            write_mode=mode,
            now=datetime.now(UTC),
        )

    def lose(self, name: str) -> None:
        """Remove an export that waits in the inbox."""
        (self.inbox.root / "incoming" / f"companies_{name}.csv").unlink()

    def letters(self) -> list[tuple[str, int, str]]:
        """File, line and reason of each pending dead letter."""
        pending = []
        for letter in self.state.list_dead_letters(FLOW):
            file, _, rest = letter.source_ref.partition("@")
            name = file.removeprefix("companies_").removesuffix(".csv")
            pending.append((name, int(rest.partition(":")[2]), letter.reason))
        return pending

    def _source(self, transport: LocalFileTransport) -> CsvFileSource:
        return CsvFileSource(
            transport,
            PARAMS.model_copy(update={"encoding": self.encoding}),
            self.state,
            flow_id=FLOW,
            mapping=self.mapping,
            now=lambda: datetime.now(UTC),
        )

    def _archive_name(self, name: str) -> str:
        self._archived_at += timedelta(seconds=1)
        return f"{self._archived_at:%Y%m%dT%H%M%SZ}_{name}"


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    return World(tmp_path, monkeypatch)
