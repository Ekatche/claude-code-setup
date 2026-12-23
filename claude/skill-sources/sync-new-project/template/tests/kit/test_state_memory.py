from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from kit.state.memory import InMemoryStateStore
from kit.state.port import RunSummary, StateStore
from tests.kit import state_contract
from tests.kit.state_contract import MOMENT, NAIVE, Wait


class FakeClock:
    def __init__(self) -> None:
        self.now = MOMENT

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


@pytest.mark.parametrize("check", state_contract.CHECKS)
def test_contract(check: Callable[[StateStore], None]) -> None:
    check(InMemoryStateStore(FakeClock()))


@pytest.mark.parametrize("check", state_contract.TIMED_CHECKS)
def test_timed_contract(check: Callable[[StateStore, Wait], None]) -> None:
    clock = FakeClock()
    check(InMemoryStateStore(clock), clock.advance)


def test_naive_clock_is_refused() -> None:
    store = InMemoryStateStore(lambda: NAIVE)

    with pytest.raises(ValueError, match="timezone"):
        store.acquire_lock("contacts", 60)


@pytest.mark.parametrize("field", ["started_at", "finished_at"])
def test_run_summary_refuses_a_naive_datetime(field: str) -> None:
    summary = RunSummary(
        flow_id="contacts",
        started_at=MOMENT,
        finished_at=MOMENT,
        status="success",
        read=0,
        written=0,
        skipped_unchanged=0,
        rejected=0,
        dry_run=True,
    )

    with pytest.raises(ValueError, match="timezone"):
        replace(summary, **{field: NAIVE})
