"""A row whose key is known never overwrites what an unfinished newer file may have written."""

from collections.abc import Callable
from itertools import count

import httpx
import pytest

from kit.errors import TransportError
from kit.runner.adapters import HubSpotTarget
from tests.kit.hubspot_support import batch, body_of, make, record, refusal
from tests.kit.replay_world import World, world
from tests.kit.test_adapters import FLOW, MAPPING

__all__ = ["world"]  # the fixture

NEWER = "newer_file_processed"
BLOCKED = [("day1", 2, NEWER)]


def refuse_rows_of_day1(world: World, *codes: str) -> None:
    """Give day 1 one dead letter per code, each with its key, then fix the cause."""
    world.target.errors = dict.fromkeys(codes, "conflict")
    world.drop("day1", *((code, "day1") for code in codes))
    world.run()
    world.target.errors = {}


def fail(world: World) -> None:
    with pytest.raises(TransportError):
        world.run()


def half_of_the_batch_is_written(world: World) -> None:
    """Trigger a: the outcomes of the first half are lost with the failure of the second."""
    world.target.fails_after, world.target.loses_answer = 1, True
    fail(world)
    world.target.fails_after, world.target.loses_answer = None, False


def the_answer_is_lost(world: World) -> None:
    """Trigger b: the whole batch is applied, then the call times out."""
    world.target.loses_answer = True
    fail(world)
    world.target.loses_answer = False


def the_state_store_fails(world: World) -> None:
    """Trigger c: nothing can be remembered of a batch that was written."""

    def down(*_: object) -> None:
        raise TransportError("state store: down")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(world.state, "save_hashes", down)
        fail(world)


def fail_to_remember(world: World, when: Callable[[int, str], bool]) -> None:
    """Run while the store refuses some of what it is asked to remember of files."""
    remember, calls = world.state.remember_file, count(1)

    def failing(flow_id: str, digest: str, name: str) -> None:
        if when(next(calls), name):
            raise TransportError("state store: down")
        remember(flow_id, digest, name)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(world.state, "remember_file", failing)
        fail(world)


TRIGGERS = pytest.mark.parametrize(
    "interrupt", [half_of_the_batch_is_written, the_answer_is_lost, the_state_store_fails]
)


@TRIGGERS
def test_a_keyed_row_never_overwrites_an_unfinished_file(
    world: World, interrupt: Callable[[World], None]
) -> None:
    refuse_rows_of_day1(world, "A1")
    world.drop("day2", ("A1", "day2"), ("B1", "day2"))
    interrupt(world)

    for _ in range(2):
        world.replay()

        assert world.target.held["A1"] == "day2"
        assert world.letters() == BLOCKED


@TRIGGERS
def test_a_keyed_row_stays_blocked_when_the_unfinished_file_is_replaced(
    world: World, interrupt: Callable[[World], None]
) -> None:
    refuse_rows_of_day1(world, "A1")
    world.drop("day2", ("A1", "day2"), ("B1", "day2"))
    interrupt(world)
    world.drop("day2", ("B1", "day3"))  # one fixed name for every export

    for _ in range(2):
        world.replay()
        world.run()

    assert world.target.held == {"A1": "day2", "B1": "day3"}
    assert world.letters() == BLOCKED


@TRIGGERS
def test_a_file_that_completes_releases_the_keyed_rows_before_it(
    world: World, interrupt: Callable[[World], None]
) -> None:
    refuse_rows_of_day1(world, "A1", "C1")
    world.drop("day2", ("A1", "day2"), ("B1", "day2"))
    interrupt(world)
    world.replay()
    assert world.letters() == [*BLOCKED, ("day1", 3, NEWER)]

    world.run()
    assert world.letters() == [("day1", 3, NEWER)]  # the run closed A1 without a replay
    result = world.replay()

    assert world.target.held == {"A1": "day2", "B1": "day2", "C1": "day1"}
    assert (result.replayed, result.summary.written, world.letters()) == (1, 1, [])


def test_a_batch_the_client_halves_reports_the_half_it_wrote(world: World) -> None:
    held: dict[str, str] = {}
    refused = {"A1", "C1"}
    down = False

    def handler(request: httpx.Request) -> httpx.Response:
        if "account-info" in request.url.path:
            return httpx.Response(200, json={"portalId": 1})
        inputs = body_of(request)["inputs"]
        codes = {entry["id"] for entry in inputs}
        if down and held and "A1" not in codes:
            return refusal(429, "RATE_LIMITS")
        if codes & refused:
            return refusal(400, "VALIDATION_ERROR")
        held.update({entry["id"]: entry["properties"]["name"] for entry in inputs})
        return batch([record(f"id-{code}", erp_id=code) for code in codes])

    world.target = HubSpotTarget(make(handler), MAPPING, expected_account=1)  # type: ignore[assignment]
    world.drop("day1", ("A1", "day1"), ("C1", "day1"))
    world.run()
    refused, down = {"B1"}, True
    world.drop("day2", ("A1", "day2"), ("B1", "day2"), ("C1", "day2"))
    fail(world)
    # The run knows it wrote A1: the older letter of that key is closed at once.
    assert (held, world.letters()) == ({"A1": "day2"}, [("day1", 3, "validation_error")])
    last = world.state.last_run(FLOW)
    assert last is not None and (last.status, last.written) == ("failed", 1)

    refused, down = set(), False
    world.replay()

    assert (held, world.letters()) == ({"A1": "day2"}, [("day1", 3, NEWER)])


def test_a_file_started_after_two_archives_releases_both(world: World) -> None:
    refuse_rows_of_day1(world, "C1")
    world.drop("day2", ("A1", "day2"))
    the_answer_is_lost(world)
    world.inbox.drop("companies_late.csv", b"code;name\nD1;late\n", age=2_000_000)
    world.run()  # an older export arrives late and is archived in between
    the_answer_is_lost(world)

    world.replay()
    assert world.letters() == BLOCKED
    world.run()
    world.replay()

    assert world.target.held == {"A1": "day2", "C1": "day1", "D1": "late"}
    assert world.letters() == []


def test_one_file_that_completes_does_not_release_what_another_one_blocks(world: World) -> None:
    refuse_rows_of_day1(world, "A1")
    world.drop("day2", ("A1", "day2"))
    the_answer_is_lost(world)
    world.lose("day2")
    world.drop("day3", ("B1", "day3"))
    the_answer_is_lost(world)
    world.run()

    world.replay()

    assert world.target.held["A1"] == "day2"
    assert world.letters() == BLOCKED


def test_a_failed_recovery_blocks_the_keyed_rows_before_it_until_it_completes(
    world: World,
) -> None:
    refuse_rows_of_day1(world, "A1", "C1")
    world.drop("day2", ("A1", "day2"), refused=True)
    world.run()
    world.encoding = "latin-1"
    world.target.loses_answer = True
    with pytest.raises(TransportError):
        world.replay()
    world.target.loses_answer = False

    world.encoding = "utf-8"  # day 2 cannot be read: its rows let those of day 1 pass
    world.replay()
    assert world.target.held["A1"] == "day2"
    assert world.letters()[:2] == [*BLOCKED, ("day1", 3, NEWER)]

    world.encoding = "latin-1"
    world.replay()  # not blocked by its own mark
    world.replay()
    assert world.target.held == {"A1": "day2", "C1": "day1", "Z": "\xe9"}
    assert world.letters() == []


@pytest.mark.parametrize("failing_call", range(1, 5))
def test_a_start_that_is_half_remembered_never_unblocks_nor_blocks_for_good(
    world: World, failing_call: int
) -> None:
    """The state store fails while the run says it starts: nothing was written yet."""
    refuse_rows_of_day1(world, "C1")
    world.drop("day2", ("A1", "day2"))
    fail_to_remember(world, lambda number, _: number == failing_call)
    assert world.target.held == {}

    world.run()
    world.replay()

    assert (world.target.held, world.letters()) == ({"A1": "day2", "C1": "day1"}, [])


@pytest.mark.parametrize("failing_call", range(1, 5))
def test_the_content_of_a_refused_file_is_never_taken_for_the_one_started_after_it(
    world: World, failing_call: int
) -> None:
    world.drop("day1", ("A1", "day1"), refused=True)
    world.run()
    world.encoding = "latin-1"
    world.drop("again", ("A1", "day1"), refused=True)
    fail_to_remember(world, lambda number, _: number == failing_call)
    world.lose("again")
    world.drop("day2", ("A1", "day2"), ("B1", "day2"))
    world.target.fails_after = 1
    fail(world)
    world.target.fails_after = None

    world.replay()

    assert world.target.held["A1"] == "day2"
    assert world.letters() == [("day1", 0, NEWER)]


def test_a_file_archived_but_not_remembered_does_not_block_for_good(world: World) -> None:
    refuse_rows_of_day1(world, "C1")
    world.drop("day2", ("A1", "day2"))
    fail_to_remember(world, lambda _, name: name.startswith("incoming/"))  # moved, then forgotten
    assert world.inbox.files("incoming") == []

    world.replay()

    assert (world.target.held, world.letters()) == ({"A1": "day2", "C1": "day1"}, [])


def test_a_completed_file_that_starts_again_is_unfinished_again(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    refuse_rows_of_day1(world, "A1")
    world.drop("day2", ("A1", "day2"))
    world.target.errors = {"A1": "conflict"}

    def down(*_: object) -> None:
        raise TransportError("transport: down")

    with monkeypatch.context() as patch:
        patch.setattr("kit.transports.local.LocalFileTransport.move", down)
        fail(world)  # every row was handled, but the file stays in the inbox
    world.target.errors = {}
    the_answer_is_lost(world)

    world.replay()

    assert world.target.held["A1"] == "day2"
    assert ("day1", 2, NEWER) in world.letters()


def test_a_row_is_not_blocked_by_the_unfinished_run_of_its_own_content(world: World) -> None:
    world.drop("day1", ("A1", "day1"), ("B1", "day1"))
    world.target.errors = {"A1": "conflict"}
    fail_to_remember(world, lambda _, name: name.startswith("incoming/"))
    world.target.errors = {}
    world.drop("day1", ("A1", "day1"), ("B1", "day1"))  # read again: it was not remembered
    the_answer_is_lost(world)
    world.lose("day1")

    result = world.replay()

    assert (result.replayed, world.letters()) == (1, [])
