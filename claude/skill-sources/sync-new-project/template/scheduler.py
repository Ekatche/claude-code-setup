"""Run every flow on its schedule, one at a time, until the container is stopped."""

import logging
import signal
import threading
from collections.abc import Callable

from apscheduler.executors.pool import ThreadPoolExecutor
from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger

from flows.from_hubspot import deals
from flows.to_hubspot import companies
from lib.config import SyncError, setup_logging

logger = logging.getLogger(__name__)


def guarded(name: str, run: Callable[[], object]) -> Callable[[], None]:
    """Log the failure of a flow, so that the scheduler goes on."""

    def job() -> None:
        try:
            run()
        except SyncError as error:
            logger.error("ERROR %s: %s", name, error)
        except Exception:
            logger.exception("ERROR %s: unexpected failure, this is a bug", name)

    return job


def main() -> None:
    """Register one job per flow and block. Cron expressions are in UTC in the container."""
    setup_logging()
    scheduler = BlockingScheduler(
        executors={"default": ThreadPoolExecutor(max_workers=1)},
        # A run delayed by another flow still happens, once.
        job_defaults={"coalesce": True, "misfire_grace_time": None, "max_instances": 1},
    )
    scheduler.add_job(
        guarded(companies.FLOW, companies.run),
        CronTrigger.from_crontab("*/15 * * * *"),
        name=companies.FLOW,
    )
    scheduler.add_job(
        guarded(deals.FLOW, deals.run), CronTrigger.from_crontab("5 * * * *"), name=deals.FLOW
    )

    def stop(*_: object) -> None:
        # `shutdown` waits for the running flow, so it must not block the main loop.
        threading.Thread(target=scheduler.shutdown).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    scheduler.start()


if __name__ == "__main__":
    main()
