"""A replay never leaves an older value over a newer one, nor drops a row in silence."""

import json
from collections.abc import Callable

import pytest

from kit.errors import TransportError
from tests.kit.replay_world import NO_VALUE, NUMBERS_ONLY, UPPER, SpyTransport, World, world
from tests.kit.test_adapters import FLOW, MAPPING

__all__ = ["world"]  # the fixture

NEWER = "newer_file_processed"


def test_rows_lettered_by_a_dry_replay_are_settled_with_their_file(world: World) -> None:
    for day in ("day1", "day2"):
        world.drop(day, ("A1", day), ("2", day), refused=True)
        world.run()
    world.encoding, world.mapping = "latin-1", NUMBERS_ONLY
    world.replay("dry_run")
    assert ("day1", 2, "invalid_number") in world.letters()
    world.mapping = MAPPING

    first = world.replay()
    assert world.target.held["A1"] == "day1"
    assert (first.replayed, world.letters()) == (3, [("day2", 0, "undecodable_file")])

    for _ in range(2):
        last = world.replay()
        assert (world.target.held["A1"], last.pending) == ("day2", 0)


def replay_while_reading(world: World) -> None:
    world.replay(transport=SpyTransport(world.inbox.root, on_first_read=world.run))


def replay_while_locking(world: World) -> None:
    """The normal run ends after the replay is asked for, just before it gets the lock."""
    take = world.state.acquire_lock

    def acquire(flow_id: str, ttl_seconds: int) -> str | None:
        world.state.acquire_lock = take  # type: ignore[method-assign]
        world.run()
        return take(flow_id, ttl_seconds)

    world.state.acquire_lock = acquire  # type: ignore[method-assign]
    world.replay()


@pytest.mark.parametrize("replay", [replay_while_reading, replay_while_locking])
def test_a_run_that_ends_while_a_replay_starts_keeps_its_values(
    world: World, replay: Callable[[World], None]
) -> None:
    world.target.errors = {"C1": "conflict"}
    world.drop("day0", ("C1", "day0"), ("C2", "day0"))
    world.run()
    world.target.errors = {}
    world.drop("day1", ("C1", "day1"), refused=True)
    world.run()
    world.drop("day2", ("C1", "day2"), ("C2", "day2"))

    replay(world)
    world.run()

    assert world.target.held == {"C1": "day2", "C2": "day2"}
    assert [letter[0] for letter in world.letters()] == ["day1"]


def test_a_keyless_row_never_overwrites_a_newer_file(world: World) -> None:
    world.mapping = NUMBERS_ONLY
    world.drop("day1", ("A1", "day1"))
    world.run()
    world.mapping = MAPPING
    world.drop("day2", ("A1", "day2"))
    world.run()

    for _ in range(2):
        result = world.replay()
        assert world.target.held == {"A1": "day2"}
        assert (result.summary.written, result.pending) == (0, 1)
        assert world.letters() == [("day1", 2, NEWER)]


@pytest.mark.parametrize("twin", [False, True])
def test_a_keyless_row_of_the_newest_file_is_replayed(world: World, twin: bool) -> None:
    world.mapping = NUMBERS_ONLY
    world.drop("day1", ("A1", "day1"), twin=twin)
    world.run()
    world.mapping = MAPPING

    result = world.replay()

    assert world.target.held == {"A1": "day1"}
    assert (result.replayed, result.pending) == (1, 0)


def test_a_file_recovered_by_a_replay_counts_as_processed(world: World) -> None:
    world.mapping = NUMBERS_ONLY
    world.drop("day1", ("A1", "day1"))
    world.run()
    world.drop("day2", ("A1", "day2"), refused=True)
    world.run()
    world.encoding, world.mapping = "latin-1", MAPPING
    world.replay()

    world.replay()
    assert world.target.held["A1"] == "day2"
    assert world.letters() == [("day1", 2, NEWER)]

    world.target.writes.clear()
    world.inbox.drop("companies_again.csv", b"code;name\nA1;day2\nZ;\xe9\n")
    assert (world.run().read, world.target.writes) == (0, [])


def test_a_row_whose_key_the_correction_changes_never_overwrites_a_newer_file(
    world: World,
) -> None:
    world.target.errors = {"a1": "conflict"}
    world.drop("day1", ("a1", "day1"))
    world.run()
    world.mapping = UPPER
    world.drop("day2", ("a1", "day2"))
    world.run()

    for _ in range(2):
        world.replay()
        assert world.target.held == {"A1": "day2"}
        assert world.letters() == [("day1", 2, NEWER)]


def test_a_blocked_keyless_row_never_learns_its_key(world: World) -> None:
    world.mapping = NUMBERS_ONLY
    world.drop("day1", ("A1", "day1"))
    world.run()
    world.mapping = MAPPING
    world.drop("day2", ("A1", "day2"))
    world.run()

    world.mapping = NO_VALUE  # knows the key, then rejects the row
    world.replay()
    world.mapping = MAPPING
    world.replay()

    assert world.target.held == {"A1": "day2"}
    assert world.letters() == [("day1", 2, NEWER)]


def test_rows_of_a_file_still_in_the_inbox_wait_for_their_run(world: World) -> None:
    world.drop("day1", ("A1", "day1"), refused=True)
    world.run()
    world.mapping = NUMBERS_ONLY
    world.drop("day2", ("A1", "day2"))
    world.run("dry_run")
    world.mapping = MAPPING

    world.replay()
    assert world.target.held == {}
    world.encoding = "latin-1"
    world.replay()
    assert world.target.held["A1"] == "day1"
    world.run()
    world.replay()

    assert world.target.held["A1"] == "day2"


def test_a_newer_row_is_kept_whatever_the_order_of_the_letters(world: World) -> None:
    world.mapping = NO_VALUE
    world.drop("day1", ("A1", "day1"), refused=True)
    world.run()
    world.drop("day2", ("A1", "day2"))
    world.run("dry_run")  # the letter of day 2 is older than the one of day 1
    world.encoding = "latin-1"
    world.replay()
    world.run()
    world.mapping = MAPPING

    for _ in range(3):
        world.replay()

    assert (world.target.held["A1"], world.letters()) == ("day2", [])


def test_an_older_letter_is_kept_when_the_newest_of_its_key_proves_to_be_another_record(
    world: World,
) -> None:
    world.mapping = UPPER
    world.target.errors = {"A1": "conflict"}
    world.drop("day1", ("A1", "day1"))
    world.run()
    world.drop("day2", ("a1", "day2"))
    world.run()
    world.target.errors = {}
    world.mapping = MAPPING

    world.replay()
    world.replay()

    assert world.target.held.get("A1") == "day1" or world.letters()


def test_a_replay_reads_the_chosen_file_once(world: World) -> None:
    world.drop("day1", ("A1", "day1"), refused=True)
    world.run()
    world.encoding = "latin-1"
    transport = SpyTransport(world.inbox.root)

    world.replay(transport=transport)

    assert len(transport.reads) == 1


def test_a_locked_replay_reads_no_file(world: World) -> None:
    world.drop("day1", ("A1", "day1"), refused=True)
    world.run()
    assert world.state.acquire_lock(FLOW, 60)
    transport = SpyTransport(world.inbox.root)

    result = world.replay(transport=transport)

    assert (result.summary.status, result.pending, transport.reads) == ("failed", 1, [])


def test_an_outage_while_choosing_the_file_is_reported(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail() -> None:
        raise TransportError("io_error: OSError")

    world.drop("day1", ("A1", "day1"), refused=True)
    world.run()
    capsys.readouterr()

    with pytest.raises(TransportError):
        world.replay(transport=SpyTransport(world.inbox.root, on_first_read=fail))

    [report] = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert (report["event"], report["status"]) == ("flow_run", "failed")
    assert world.letters() == [("day1", 0, "undecodable_file")]
    assert world.state.acquire_lock(FLOW, 60) is not None
