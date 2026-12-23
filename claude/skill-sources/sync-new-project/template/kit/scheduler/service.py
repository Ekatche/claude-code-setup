"""Fire the scheduled flows with APScheduler until the process is asked to stop."""

import signal
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from types import FrameType

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.base import BaseTrigger
from apscheduler.triggers.combining import OrTrigger
from apscheduler.triggers.cron import CronTrigger

from kit.contracts.models import FlowsFile
from kit.errors import error_code
from kit.observability.log import get_logger
from kit.scheduler.plan import Job, build_jobs, chained_after, ready_to_run, weekday_names
from kit.settings import Settings
from kit.state.port import RunSummary, StateStore

_LOGGER = get_logger(__name__)


def cron_trigger(job: Job) -> BaseTrigger:
    """Build the trigger that fires when crontab would.

    Raises:
        ValueError: A field of the cron is invalid.
        KeyError: The timezone is unknown.
    """
    minute, hour, day, month, weekday = job.cron.split()

    def on(day: str, weekday: str) -> CronTrigger:
        return CronTrigger(
            minute=minute,
            hour=hour,
            day=day,
            month=month,
            day_of_week=weekday,
            timezone=job.timezone,
        )

    if day.startswith("*") or weekday.startswith("*"):
        return on(day, weekday_names(weekday))
    # crontab fires on either one when both are restricted; APScheduler wants both.
    return OrTrigger([on(day, "*"), on("*", weekday_names(weekday))])


def check_schedules(flows: FlowsFile) -> list[str]:
    """Return one line per scheduled flow whose cron or timezone cannot be used."""
    problems: list[str] = []
    for job in build_jobs(flows):
        try:
            cron_trigger(job)
        except (ValueError, KeyError) as error:
            problems.append(f"flows.yaml: {job.flow_id}: trigger: {error}")
    return problems


class Dispatcher:
    """What a tick does: check the precondition, run the flow, then the chained ones."""

    def __init__(
        self,
        flows: FlowsFile,
        state: StateStore,
        run_one: Callable[[str], RunSummary],
        *,
        applied_only: bool,
    ) -> None:
        """Prepare one lock per flow, so that a flow never overlaps itself.

        With `applied_only`, a flow waits for applied runs of its upstream flows.
        """
        self._flows = flows
        self._by_id = {flow.id: flow for flow in flows.flows}
        self._state = state
        self._run_one = run_one
        self._locks = {flow_id: threading.Lock() for flow_id in self._by_id}
        self._applied_only = applied_only
        self._stopping = threading.Event()

    @property
    def stopping(self) -> bool:
        """Whether `stop` was called."""
        return self._stopping.is_set()

    def stop(self) -> None:
        """Start no further run; those in progress go on."""
        self._stopping.set()

    def tick(self, flow_id: str) -> None:
        """Run a flow if it is ready, then each chained flow. Never raises."""
        try:
            with self._locks[flow_id]:
                summary = self._run_if_ready(flow_id)
        except Exception as error:  # noqa: BLE001 (logged: one failure must not stop the others)
            fields = {"flow_id": flow_id, "code": error_code(error)}
            _LOGGER.error("flow_failed", extra={"fields": fields})
            return
        if summary is not None and summary.status != "failed":
            for chained in chained_after(self._flows, flow_id):
                self.tick(chained)

    def _run_if_ready(self, flow_id: str) -> RunSummary | None:
        if self._stopping.is_set():
            return None
        flow, now = self._by_id[flow_id], datetime.now(UTC)
        if not ready_to_run(flow, self._state, now=now, applied_only=self._applied_only):
            _LOGGER.info("tick_skipped", extra={"fields": {"flow_id": flow_id}})
            return None
        return self._run_one(flow_id)


def run_scheduler(
    flows: FlowsFile,
    settings: Settings,
    *,
    state: StateStore,
    run_one: Callable[[str], RunSummary],
) -> None:
    """Block and run the flows on their schedule until SIGTERM or SIGINT.

    Args:
        flows: Flows of the project, already validated.
        settings: Settings of the deployment; in `apply` mode, only applied runs release a
            chained or waiting flow.
        state: Store that holds the last run of each flow.
        run_one: Runs one flow and returns its summary.
    """
    applied_only = settings.sync_write_mode == "apply"
    dispatcher = Dispatcher(flows, state, run_one, applied_only=applied_only)
    scheduler = BlockingScheduler()
    jobs = build_jobs(flows)
    for job in jobs:
        scheduler.add_job(
            dispatcher.tick,
            trigger=cron_trigger(job),
            args=[job.flow_id],
            id=job.flow_id,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=None,  # a late tick still runs
        )
    fields: dict[str, object] = {
        "env": settings.sync_env,
        "write_mode": settings.sync_write_mode,
        "flows": [job.flow_id for job in jobs],
    }
    _LOGGER.info("scheduler_started", extra={"fields": fields})
    _serve(scheduler, dispatcher)


def _serve(scheduler: BlockingScheduler, dispatcher: Dispatcher) -> None:
    """Start the scheduler; on a stop signal, wait for the running flows."""
    # `shutdown` waits for the jobs, so it runs beside the main loop, not in the handler.
    stopper = threading.Thread(target=scheduler.shutdown, name="scheduler-shutdown")

    def stop(signum: int, frame: FrameType | None) -> None:
        # Not `scheduler.running`: it turns False before the running flows have ended.
        if dispatcher.stopping:
            return
        dispatcher.stop()
        if not scheduler.running:  # not started yet: nothing to wait for
            raise SystemExit(0)
        stopper.start()

    signals = (signal.SIGTERM, signal.SIGINT)
    previous = {number: signal.signal(number, stop) for number in signals}
    try:
        scheduler.start()
        if stopper.ident is not None:
            stopper.join()
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)
