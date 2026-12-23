"""A file whose run wrote rows, then failed, holds newer values than the ones before it."""

from collections.abc import Callable

import pytest

from kit.errors import TransportError
from tests.kit.replay_world import NUMBERS_ONLY, World, world
from tests.kit.test_adapters import FLOW, MAPPING

__all__ = ["world"]  # the fixture

NEWER = "newer_file_processed"
REFUSED = {"R1": "conflict", "R2": "conflict", "R3": "conflict"}


def drop_day2(world: World) -> None:
    world.drop("day2", ("A1", "day2"), *((code, "day2") for code in REFUSED))


def abort_on_ratio(world: World) -> None:
    """Write A1, then abort on the rows the target refuses."""
    world.abort_from(4)
    world.target.errors = dict(REFUSED)
    assert world.run().status == "failed"
    world.target.errors = {}


def fail_halfway(world: World) -> None:
    """Write A1, then lose the target."""
    world.target.fails_after = 1
    with pytest.raises(TransportError):
        world.run()
    world.target.fails_after = None


INTERRUPTIONS = pytest.mark.parametrize("interrupt", [abort_on_ratio, fail_halfway])


def refuse_day1(world: World) -> None:
    """Refuse the file as a whole, then fix the cause."""
    world.drop("day1", ("A1", "day1"), refused=True)
    world.run()
    world.encoding = "latin-1"


def reject_row_of_day1(world: World) -> None:
    """Reject the row before its key is known, then fix the cause."""
    world.mapping = NUMBERS_ONLY
    world.drop("day1", ("A1", "day1"))
    world.run()
    world.mapping = MAPPING


def letters_of_day1(world: World) -> list[tuple[str, int, str]]:
    return [letter for letter in world.letters() if letter[0] == "day1"]


@INTERRUPTIONS
def test_a_refused_file_never_overwrites_a_file_that_was_started(
    world: World, interrupt: Callable[[World], None]
) -> None:
    refuse_day1(world)
    drop_day2(world)
    interrupt(world)
    assert world.inbox.files("incoming") == ["companies_day2.csv"]

    world.replay()

    assert world.target.held["A1"] == "day2"
    assert letters_of_day1(world) == [("day1", 0, NEWER)]


@INTERRUPTIONS
def test_a_keyless_row_never_overwrites_a_file_that_was_started(
    world: World, interrupt: Callable[[World], None]
) -> None:
    reject_row_of_day1(world)
    drop_day2(world)
    interrupt(world)

    world.replay()

    assert world.target.held["A1"] == "day2"
    assert letters_of_day1(world) == [("day1", 2, NEWER)]


@INTERRUPTIONS
def test_a_started_file_counts_even_when_another_export_takes_its_place(
    world: World, interrupt: Callable[[World], None]
) -> None:
    refuse_day1(world)
    drop_day2(world)
    interrupt(world)
    world.drop("day2", ("B1", "day3"))  # one fixed name for every export

    for _ in range(2):
        world.replay()
        world.run()

    assert world.target.held == {"A1": "day2", "B1": "day3"}
    assert letters_of_day1(world) == [("day1", 0, NEWER)]


@INTERRUPTIONS
def test_a_started_file_is_read_by_the_next_run_and_completes(
    world: World, interrupt: Callable[[World], None]
) -> None:
    reject_row_of_day1(world)
    drop_day2(world)
    interrupt(world)

    summary = world.run()
    world.replay()

    assert (summary.status, summary.read) == ("success", 4)
    assert world.target.held == dict.fromkeys(["A1", *REFUSED], "day2")
    assert world.inbox.files("incoming") == []
    assert world.letters() == [("day1", 2, NEWER)]


def test_a_recovery_that_failed_counts_as_started_and_is_not_blocked_by_itself(
    world: World,
) -> None:
    reject_row_of_day1(world)
    world.drop("day2", ("A1", "day2"), ("B1", "day2"), refused=True)
    world.run()
    world.encoding = "latin-1"
    world.target.fails_after = 1
    with pytest.raises(TransportError):
        world.replay()
    world.target.fails_after = None

    world.encoding = "utf-8"  # day 2 cannot be read: its rows let those of day 1 pass
    world.replay()
    assert world.target.held == {"A1": "day2"}
    assert letters_of_day1(world) == [("day1", 2, NEWER)]

    world.encoding = "latin-1"
    world.replay()
    assert world.target.held == {"A1": "day2", "B1": "day2", "Z": "\xe9"}
    assert world.letters() == [("day1", 2, NEWER)]


def test_a_file_processed_after_a_failed_recovery_is_as_recent_as_its_run(world: World) -> None:
    refuse_day1(world)
    world.target.fails_after = 0
    with pytest.raises(TransportError):
        world.replay()
    world.target.fails_after = None
    world.drop("day2", ("B1", "day2"))
    world.run()
    world.mapping = NUMBERS_ONLY
    world.drop("day1", ("A1", "day1"), refused=True)  # the same file, on purpose
    world.run()
    world.mapping = MAPPING

    world.replay()

    assert world.target.held["A1"] == "day1"
    assert world.letters() == []


def test_a_refused_file_is_not_blocked_by_a_run_of_its_own_content(world: World) -> None:
    refuse_day1(world)
    world.drop("day1_again", ("A1", "day1"), refused=True)
    fail_halfway(world)
    (world.inbox.root / "incoming" / "companies_day1_again.csv").unlink()

    result = world.replay()

    assert (result.replayed, world.letters()) == (1, [])


def test_two_started_files_block_the_content_of_the_first(world: World) -> None:
    refuse_day1(world)
    for name, value, refused in (("again", "day1", True), ("day2", "day2", False)):
        world.drop(name, ("A1", value), refused=refused)
        fail_halfway(world)
        (world.inbox.root / "incoming" / f"companies_{name}.csv").unlink()

    world.replay()

    assert world.target.held["A1"] == "day2"
    assert world.letters() == [("day1", 0, NEWER)]


def test_a_dry_run_marks_nothing(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    refuse_day1(world)
    remembered: list[str] = []
    drop_day2(world)

    with monkeypatch.context() as patch:
        patch.setattr(world.state, "remember_file", lambda *call: remembered.append(call[2]))
        world.run("dry_run")
        world.replay("dry_run")
    assert remembered == []

    world.replay()
    assert world.target.held["A1"] == "day1"


def test_the_oldest_refused_file_is_recovered_first_whatever_the_order_of_the_letters(
    world: World,
) -> None:
    world.drop("day1", ("A1", "day1"), refused=True)
    world.run()
    world.drop("day2", ("A1", "day2"), refused=True)
    world.run()
    refs = {letter.source_ref for letter in world.state.list_dead_letters(FLOW)}
    for letter in world.state.list_dead_letters(FLOW):
        world.state.mark_expired(letter.id)
    for ref in sorted(refs, reverse=True):  # day 2 first
        world.state.add_dead_letter(FLOW, None, "undecodable_file", ref)
    world.encoding = "latin-1"

    world.replay()
    assert world.target.held["A1"] == "day1"
    world.replay()

    assert (world.target.held["A1"], world.letters()) == ("day2", [])
