import json
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from client_sync.entrypoints import composition
from kit.cli import main
from kit.contracts.models import Flow, MappingFile
from kit.errors import TransportError
from kit.runner.ports import RejectedItem, SourceItem
from kit.scheduler import service
from kit.state.memory import InMemoryStateStore
from kit.state.port import DeadLetter, StateStore
from tests.conftest import ROOT
from tests.helpers import edit_yaml
from tests.kit.fakes import FakeSource, FakeTarget, item

FLOW = "acme-companies-to-hubspot"
APPLY = {"SYNC_WRITE_MODE": "apply"}


class Adapters:
    """In-memory replacement of what the composition root opens."""

    def __init__(self) -> None:
        self.from_source = FakeSource([company("C1")])
        self.to_target = FakeTarget()
        self.closed = 0

    def source(self, flow: Flow, mapping: MappingFile, state: StateStore) -> FakeSource:
        return self.from_source

    def target(self, flow: Flow, mapping: MappingFile) -> FakeTarget:
        return self.to_target

    def close(self) -> None:
        self.closed += 1


def company(code: str, ref: str | None = None) -> SourceItem:
    return item(code, ref or f"companies.csv#{code}", company_name="Acme Secret Name")


@pytest.fixture
def state() -> InMemoryStateStore:
    return InMemoryStateStore(lambda: datetime.now(UTC))


@pytest.fixture
def adapters(
    project_copy: Path, state: InMemoryStateStore, monkeypatch: pytest.MonkeyPatch
) -> Adapters:
    fake = Adapters()
    shutil.copy(ROOT / "pyproject.toml", project_copy / "pyproject.toml")
    monkeypatch.chdir(project_copy)
    monkeypatch.setattr(composition, "build_state", lambda settings: state)
    monkeypatch.setattr(composition, "open_adapters", lambda settings: fake)
    return fake


def pending(state: InMemoryStateStore) -> list[tuple[str, str]]:
    return [(letter.source_ref, letter.reason) for letter in state.list_dead_letters(FLOW)]


def closed_letters(state: InMemoryStateStore) -> list[DeadLetter]:
    return state.list_dead_letters(FLOW, pending_only=False)


def test_validate_accepts_the_example_project(
    adapters: Adapters, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["validate"], {}) == 0
    assert capsys.readouterr().out == ""


def test_validate_prints_each_problem(
    adapters: Adapters, project_copy: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def break_flows(document: Any) -> None:
        document["flows"][0]["mapping"] = "mappings/missing.yaml"
        document["flows"][1]["trigger"]["cron"] = "99 * * * *"

    edit_yaml(project_copy / "flows.yaml", break_flows)

    assert main(["validate"], {}) == 1
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 2
    assert lines[0].startswith("mappings/missing.yaml: cannot be read")
    assert lines[1].startswith("flows.yaml: hubspot-deals-to-acme: trigger:")


def test_run_is_dry_without_apply(
    adapters: Adapters, state: InMemoryStateStore, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["run", FLOW], APPLY) == 0

    assert "status=success dry_run=true read=1 written=1" in capsys.readouterr().out
    assert adapters.to_target.writes == []
    assert state.get_cursor(FLOW) is None
    assert adapters.closed == 1


def test_run_writes_when_both_switches_say_so(
    adapters: Adapters, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["run", FLOW, "--apply", "--since", "2026-01-01T00:00:00+00:00"], APPLY) == 0

    assert "dry_run=false" in capsys.readouterr().out
    assert len(adapters.to_target.writes) == 1
    assert adapters.from_source.reads[0][0] == datetime(2026, 1, 1, tzinfo=UTC)


def test_apply_is_refused_in_a_dry_run_environment(
    adapters: Adapters, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["run", FLOW, "--apply"], {"SYNC_WRITE_MODE": "dry_run"}) == 1

    assert "SYNC_WRITE_MODE" in capsys.readouterr().err
    assert adapters.to_target.writes == []


@pytest.mark.parametrize("command", ["run", "dead-letters", "replay"])
def test_an_unknown_flow_exits_2(
    adapters: Adapters, command: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([command, "nope"], {}) == 2
    assert "unknown flow: nope" in capsys.readouterr().err


def test_since_needs_a_timezone(adapters: Adapters, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["run", FLOW, "--since", "2026-01-01T00:00:00"], {}) == 2
    assert "timezone" in capsys.readouterr().err


def test_a_setting_of_the_wrong_type_is_reported_without_its_value(
    adapters: Adapters, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["run", FLOW], {"HUBSPOT_PORTAL_ID": "pat-secret-value"}) == 2

    captured = capsys.readouterr()
    assert "hubspot_portal_id" in captured.err
    assert "pat-secret-value" not in captured.err + captured.out


def test_an_invalid_project_runs_nothing(
    adapters: Adapters, project_copy: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (project_copy / "mappings" / f"{FLOW}.yaml").unlink()

    assert main(["run", FLOW], {}) == 2
    assert adapters.from_source.reads == []


@pytest.mark.parametrize(
    ("error", "code"),
    [(TransportError("sftp: down"), "sftp: down"), (RuntimeError("Acme Secret"), "RuntimeError")],
)
def test_a_failed_run_exits_1_with_a_code_and_closes(
    adapters: Adapters, capsys: pytest.CaptureFixture[str], error: Exception, code: str
) -> None:
    def fail() -> None:
        raise error

    adapters.to_target.on_write = fail

    assert main(["run", FLOW, "--apply"], APPLY) == 1

    captured = capsys.readouterr()
    assert code in captured.err
    assert "Acme Secret" not in captured.err + captured.out
    assert adapters.closed == 1


def test_dead_letters_prints_no_record_value(
    adapters: Adapters, state: InMemoryStateStore, capsys: pytest.CaptureFixture[str]
) -> None:
    letter = state.add_dead_letter(FLOW, "C-KEY-1", "unmapped_value", "companies.csv#1")

    assert main(["dead-letters", FLOW], {}) == 0

    assert capsys.readouterr().out == f"{letter} unmapped_value companies.csv#1\n"


def test_replay_marks_what_passed_and_expires_what_is_gone(
    adapters: Adapters, state: InMemoryStateStore, capsys: pytest.CaptureFixture[str]
) -> None:
    for ref, reason in (("a", "refused"), ("b", "refused"), ("c", "refused")):
        state.add_dead_letter(FLOW, None, reason, ref)
    adapters.from_source.items = [
        company("C1", "a"),
        company("C2", "b"),
        RejectedItem("c", "source_gone"),
        company("C9", "not-a-dead-letter"),
    ]
    adapters.to_target.errors = {"C2": "still_refused"}

    assert main(["replay", FLOW, "--apply"], APPLY) == 0

    assert "replayed=1 expired=1 pending=1" in capsys.readouterr().out
    assert [letter.status for letter in closed_letters(state)] == ["replayed", "pending", "expired"]
    assert [record.key for record in adapters.to_target.writes[0]] == ["C1", "C2"]
    assert state.get_cursor(FLOW) is None
    assert state.last_run(FLOW) is None


def test_a_dry_replay_writes_and_marks_nothing(
    adapters: Adapters, state: InMemoryStateStore, capsys: pytest.CaptureFixture[str]
) -> None:
    state.add_dead_letter(FLOW, None, "refused", "a")
    adapters.from_source.items = [company("C1", "a")]

    assert main(["replay", FLOW], APPLY) == 0

    assert "dry_run=true" in capsys.readouterr().out
    assert adapters.to_target.writes == []
    assert pending(state) == [("a", "refused")]


def test_replay_is_not_stopped_by_the_abort_thresholds(
    adapters: Adapters, state: InMemoryStateStore
) -> None:
    refs = [f"r{number}" for number in range(60)]
    for ref in refs:
        state.add_dead_letter(FLOW, None, "unmapped_value", ref)
    adapters.from_source.items = [item(f"C{ref}", ref, company_name="") for ref in refs[:59]]
    adapters.from_source.items.append(company("C1", refs[59]))

    assert main(["replay", FLOW, "--apply"], APPLY) == 0

    assert len(pending(state)) == 59


def test_replay_leaves_a_refused_write_back_to_the_drain(
    adapters: Adapters, state: InMemoryStateStore
) -> None:
    state.save_write_back(FLOW, "a", "id-1")
    state.add_dead_letter(FLOW, None, "write_back_refused", "a")
    adapters.from_source.items = [company("C1", "a")]

    assert main(["replay", FLOW, "--apply"], APPLY) == 0

    assert adapters.from_source.write_backs == [("a", "id-1")]
    assert adapters.to_target.writes == []
    assert pending(state) == []


def test_replay_never_touches_a_record_whose_target_id_is_unknown(
    adapters: Adapters, state: InMemoryStateStore
) -> None:
    state.add_dead_letter(FLOW, None, "missing_target_id", "a")
    adapters.from_source.items = [company("C1", "a")]

    assert main(["replay", FLOW, "--apply"], APPLY) == 0

    assert adapters.to_target.writes == []
    assert pending(state) == [("a", "missing_target_id")]


def test_the_scheduler_runs_flows_in_the_environment_write_mode(
    adapters: Adapters, monkeypatch: pytest.MonkeyPatch
) -> None:
    def one_tick(flows: object, settings: object, *, state: object, run_one: Any) -> None:
        run_one(FLOW)
        assert adapters.closed == 0

    monkeypatch.setattr(service, "run_scheduler", one_tick)

    assert main(["scheduler"], APPLY) == 0

    assert len(adapters.to_target.writes) == 1
    assert adapters.closed == 1


def test_the_events_of_a_run_are_json_lines(
    adapters: Adapters, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["run", FLOW], {})

    first = capsys.readouterr().out.splitlines()[0]
    assert json.loads(first)["event"] == "flow_run"
