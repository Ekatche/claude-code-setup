import json
import signal
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from kit.errors import TransportError
from kit.scheduler import service
from kit.scheduler.plan import Job
from kit.settings import Settings
from kit.state.memory import InMemoryStateStore
from kit.state.port import RunStatus, RunSummary
from tests.kit.fakes import Clock
from tests.kit.test_scheduler_plan import flow, flows

CHAIN = flows(
    flow("first"),
    flow("second", trigger={"type": "schedule"}, after=["first"]),
    flow("third", trigger={"type": "schedule"}, after=["second"]),
)


class Runs:
    """`run_one` that journals each run, as the runner does."""

    def __init__(self, status: RunStatus = "success") -> None:
        self.state = InMemoryStateStore(Clock())
        self.status: RunStatus = status
        self.ran: list[str] = []

    def __call__(self, flow_id: str) -> RunSummary:
        self.ran.append(flow_id)
        now = datetime.now(UTC)
        summary = RunSummary(flow_id, now, now, self.status, 0, 0, 0, 0, True)
        self.state.record_run(summary)
        return summary


def events(output: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in output.splitlines()]


@pytest.mark.parametrize(
    ("status", "ran"), [("success", ["first", "second", "third"]), ("failed", ["first"])]
)
def test_chained_flows_follow_a_run_that_succeeded(status: RunStatus, ran: list[str]) -> None:
    runs = Runs(status)

    service.Dispatcher(CHAIN, runs.state, runs, applied_only=False).tick("first")

    assert runs.ran == ran


def test_a_tick_is_skipped_while_the_upstream_has_not_run(
    capsys: pytest.CaptureFixture[str],
) -> None:
    runs = Runs()
    contracts = flows(flow("first"), flow("second", after=["first"]))

    service.Dispatcher(contracts, runs.state, runs, applied_only=False).tick("second")

    assert runs.ran == []
    assert events(capsys.readouterr().out)[0]["event"] == "tick_skipped"


def test_a_run_that_raises_is_logged_with_its_code(capsys: pytest.CaptureFixture[str]) -> None:
    def failing(flow_id: str) -> RunSummary:
        raise TransportError("state store: OperationalError")

    service.Dispatcher(CHAIN, Runs().state, failing, applied_only=False).tick("first")

    [event] = events(capsys.readouterr().out)
    assert (event["event"], event["flow_id"]) == ("flow_failed", "first")
    assert event["code"] == "state store: OperationalError"


def test_an_unexpected_error_is_logged_by_type_only(capsys: pytest.CaptureFixture[str]) -> None:
    def failing(flow_id: str) -> RunSummary:
        raise RuntimeError("Acme Corp 0100000000")

    service.Dispatcher(CHAIN, Runs().state, failing, applied_only=False).tick("first")

    output = capsys.readouterr().out
    assert events(output)[0]["code"] == "RuntimeError"
    assert "Acme Corp" not in output


def test_nothing_starts_once_the_scheduler_is_stopping() -> None:
    runs = Runs()
    dispatcher = service.Dispatcher(CHAIN, runs.state, runs, applied_only=False)

    dispatcher.stop()
    dispatcher.tick("first")

    assert runs.ran == []


def test_one_flow_never_overlaps_itself() -> None:
    state = Runs().state
    running, release = threading.Event(), threading.Event()
    active: list[int] = []
    peak: list[int] = []

    def slow(flow_id: str) -> RunSummary:
        active.append(1)
        peak.append(len(active))
        running.set()
        release.wait(5)
        active.pop()
        now = datetime.now(UTC)
        return RunSummary(flow_id, now, now, "failed", 0, 0, 0, 0, True)

    dispatcher = service.Dispatcher(CHAIN, state, slow, applied_only=False)
    threads = [threading.Thread(target=dispatcher.tick, args=("first",)) for _ in range(2)]
    threads[0].start()
    running.wait(5)
    threads[1].start()
    release.set()
    for thread in threads:
        thread.join(5)

    assert peak == [1, 1]


def test_a_restricted_weekday_fires_on_that_crontab_day() -> None:
    trigger = service.cron_trigger(Job("first", "0 8 * * 1-5", "Europe/Paris"))
    saturday = datetime(2026, 1, 3, tzinfo=ZoneInfo("Europe/Paris"))

    fired = trigger.get_next_fire_time(None, saturday)

    assert fired == datetime(2026, 1, 5, 8, tzinfo=ZoneInfo("Europe/Paris"))


def test_day_of_month_or_weekday_fires_as_in_crontab() -> None:
    trigger = service.cron_trigger(Job("first", "0 8 15 * 1", "Europe/Paris"))
    start = datetime(2026, 1, 13, tzinfo=ZoneInfo("Europe/Paris"))

    fired = trigger.get_next_fire_time(None, start)

    assert fired == datetime(2026, 1, 15, 8, tzinfo=ZoneInfo("Europe/Paris"))


@pytest.mark.parametrize(
    "trigger",
    [
        {"type": "schedule", "cron": "61 * * * *"},
        {"type": "schedule", "cron": "0 * * * *", "timezone": "Europe/Nowhere"},
    ],
)
def test_a_schedule_that_cannot_be_read_is_reported(trigger: dict[str, str]) -> None:
    [problem] = service.check_schedules(flows(flow("first", trigger=trigger)))

    assert problem.startswith("flows.yaml: first: trigger:")


class FakeScheduler:
    """Scheduler that receives SIGTERM as soon as it starts."""

    instance: "FakeScheduler"

    def __init__(self) -> None:
        self.jobs: list[tuple[list[str], dict[str, Any]]] = []
        self.funcs: list[Callable[..., None]] = []
        self.running = False
        self.shut_down = threading.Event()
        FakeScheduler.instance = self

    def add_job(self, func: Callable[..., None], **options: Any) -> None:
        self.funcs.append(func)
        self.jobs.append((options["args"], options))

    def start(self) -> None:
        self.running = True
        signal.raise_signal(signal.SIGTERM)
        assert self.shut_down.wait(5)

    def shutdown(self, wait: bool = True) -> None:
        assert wait
        self.shut_down.set()


def test_sigterm_waits_for_the_running_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service, "BlockingScheduler", FakeScheduler)
    before = signal.getsignal(signal.SIGTERM)
    runs = Runs()

    service.run_scheduler(CHAIN, Settings.from_env({}), state=runs.state, run_one=runs)

    [(args, options)] = FakeScheduler.instance.jobs
    assert args == ["first"]
    assert (options["max_instances"], options["coalesce"]) == (1, True)
    assert FakeScheduler.instance.shut_down.is_set()
    assert signal.getsignal(signal.SIGTERM) == before


@pytest.mark.parametrize(("mode", "ran"), [("apply", []), ("dry_run", ["second"])])
def test_the_write_mode_decides_which_upstream_runs_count(
    mode: str, ran: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    runs = Runs()
    runs("first")  # a dry run
    runs.ran.clear()
    contracts = flows(flow("first"), flow("second", after=["first"]))

    class Ticking(FakeScheduler):
        def start(self) -> None:
            self.funcs[1](*self.jobs[1][0])

    monkeypatch.setattr(service, "BlockingScheduler", Ticking)
    settings = Settings.from_env({"SYNC_WRITE_MODE": mode})

    service.run_scheduler(contracts, settings, state=runs.state, run_one=runs)

    assert runs.ran == ran
