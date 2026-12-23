"""Behaviour every `StateStore` adapter must have, asserted through the port only."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone

import pytest

from kit.state.port import RunSummary, StateStore

Wait = Callable[[float], None]

MOMENT = datetime(2026, 1, 2, 3, 4, 5, 600000, tzinfo=UTC)
NAIVE = datetime(2026, 1, 2, 3, 4, 5)
TTL_SECONDS = 1
PAST_TTL_SECONDS = 1.2


def check_cursor_round_trips(store: StateStore) -> None:
    assert store.get_cursor("contacts") is None

    store.set_cursor("contacts", MOMENT)
    assert store.get_cursor("contacts") == MOMENT
    assert store.get_cursor("companies") is None

    store.set_cursor("contacts", MOMENT + timedelta(hours=1))
    assert store.get_cursor("contacts") == MOMENT + timedelta(hours=1)


def check_cursor_is_returned_in_utc(store: StateStore) -> None:
    store.set_cursor("contacts", MOMENT.astimezone(timezone(timedelta(hours=2))))

    cursor = store.get_cursor("contacts")

    assert cursor == MOMENT
    assert cursor is not None and cursor.utcoffset() == timedelta(0)


def check_naive_cursor_is_refused(store: StateStore) -> None:
    with pytest.raises(ValueError, match="timezone"):
        store.set_cursor("contacts", NAIVE)

    assert store.get_cursor("contacts") is None


def check_lock_is_exclusive_until_released(store: StateStore) -> None:
    token = store.acquire_lock("contacts", 60)
    assert token is not None
    assert store.acquire_lock("contacts", 60) is None
    assert store.acquire_lock("companies", 60) is not None

    store.release_lock("contacts", "not-the-token")
    assert store.acquire_lock("contacts", 60) is None

    store.release_lock("contacts", token)
    assert store.acquire_lock("contacts", 60) not in (None, token)


def check_expired_lock_is_taken_over(store: StateStore, wait: Wait) -> None:
    crashed = store.acquire_lock("contacts", TTL_SECONDS)
    wait(PAST_TTL_SECONDS)

    token = store.acquire_lock("contacts", 60)

    assert token not in (None, crashed)


def check_stale_token_keeps_the_later_lease(store: StateStore, wait: Wait) -> None:
    stale = store.acquire_lock("contacts", TTL_SECONDS)
    assert stale is not None
    wait(PAST_TTL_SECONDS)
    assert store.acquire_lock("contacts", 60) is not None

    store.release_lock("contacts", stale)

    assert store.acquire_lock("contacts", 60) is None


def check_stale_token_does_not_renew(store: StateStore) -> None:
    assert store.renew_lock("contacts", "not-the-token", 60) is False
    token = store.acquire_lock("contacts", 60)
    assert token is not None

    assert store.renew_lock("contacts", "not-the-token", 60) is False
    assert store.renew_lock("companies", token, 60) is False
    assert store.renew_lock("contacts", token, 60) is True


def check_renewed_lease_outlives_its_first_ttl(store: StateStore, wait: Wait) -> None:
    token = store.acquire_lock("contacts", TTL_SECONDS)
    assert token is not None
    assert store.renew_lock("contacts", token, 60) is True

    wait(PAST_TTL_SECONDS)

    assert store.acquire_lock("contacts", 60) is None


def check_stale_token_does_not_extend_the_lease(store: StateStore, wait: Wait) -> None:
    assert store.acquire_lock("contacts", TTL_SECONDS) is not None
    assert store.renew_lock("contacts", "not-the-token", 60) is False

    wait(PAST_TTL_SECONDS)

    assert store.acquire_lock("contacts", 60) is not None


def check_expired_lease_is_not_renewed(store: StateStore, wait: Wait) -> None:
    token = store.acquire_lock("contacts", TTL_SECONDS)
    assert token is not None
    wait(PAST_TTL_SECONDS)

    assert store.renew_lock("contacts", token, 60) is False
    assert store.acquire_lock("contacts", 60) is not None
    assert store.renew_lock("contacts", token, 60) is False


def check_hashes_round_trip_per_scope_and_key(store: StateStore) -> None:
    assert store.last_hash("contact:erp", "A1") is None

    store.save_hashes("contact:erp", {"A1": "h1", "A2": "h2"})
    store.save_hashes("contact:hubspot", {"A1": "other"})
    store.save_hashes("contact:erp", {"A1": "h3"})
    store.save_hashes("contact:erp", {})

    assert store.last_hash("contact:erp", "A1") == "h3"
    assert store.last_hash("contact:erp", "A2") == "h2"
    assert store.last_hash("contact:hubspot", "A1") == "other"
    assert store.last_hash("contact:hubspot", "A2") is None


def check_dead_letter_is_listed_until_closed(store: StateStore) -> None:
    first = store.add_dead_letter("contacts", "A1", "missing_required_field", "a.csv:2")
    second = store.add_dead_letter("contacts", None, "missing_key", "a.csv:3")
    store.add_dead_letter("companies", "C1", "missing_key", "b.csv:2")

    pending = store.list_dead_letters("contacts")
    assert [letter.id for letter in pending] == [first, second]
    assert pending[0].key == "A1"
    assert pending[0].reason == "missing_required_field"
    assert pending[0].source_ref == "a.csv:2"
    assert pending[0].status == "pending"
    assert pending[0].created_at.utcoffset() == timedelta(0)
    assert pending[0].closed_at is None
    assert pending[1].key is None

    store.mark_replayed(first)
    store.mark_expired(second)

    assert store.list_dead_letters("contacts") == []
    closed = store.list_dead_letters("contacts", pending_only=False)
    assert [letter.status for letter in closed] == ["replayed", "expired"]
    assert all(letter.closed_at is not None for letter in closed)


def check_pending_dead_letter_is_not_duplicated(store: StateStore) -> None:
    first = store.add_dead_letter("contacts", "A1", "missing_required_field", "a.csv:2")

    assert store.add_dead_letter("contacts", "A1", "missing_required_field", "a.csv:2") == first
    assert store.add_dead_letter("contacts", "A2", "invalid_value", "a.csv:2") == first
    [letter] = store.list_dead_letters("contacts")
    assert (letter.key, letter.reason) == ("A2", "invalid_value")
    assert store.add_dead_letter("contacts", None, "write_back_refused", "a.csv:2") == first
    assert store.list_dead_letters("contacts")[0].key == "A2"
    assert store.add_dead_letter("companies", "A1", "invalid_value", "a.csv:2") != first

    store.mark_replayed(first)
    assert store.add_dead_letter("contacts", "A1", "invalid_value", "a.csv:2") != first


def check_missing_target_id_is_never_replaced_nor_superseded(store: StateStore) -> None:
    store.add_dead_letter("contacts", "A1", "invalid_value", "a.csv:2")
    store.add_dead_letter("contacts", "A1", "missing_target_id", "a.csv:2")
    store.add_dead_letter("contacts", "A1", "invalid_value", "a.csv:2")

    store.supersede_dead_letters("contacts", {"A1": "b.csv:2"})

    [letter] = store.list_dead_letters("contacts")
    assert letter.reason == "missing_target_id"


def check_a_written_key_supersedes_its_other_letters(store: StateStore) -> None:
    for flow_id, key, ref in (
        ("contacts", "A1", "old"),
        ("contacts", "A1", "written"),
        ("contacts", "A1", "kept"),
        ("contacts", "A2", "other-key"),
        ("contacts", None, "no-key"),
        ("companies", "A1", "other-flow"),
    ):
        store.add_dead_letter(flow_id, key, "invalid_value", ref)

    store.supersede_dead_letters("contacts", {"A1": "written"}, keep=["kept"])

    closed = [
        letter
        for letter in store.list_dead_letters("contacts", pending_only=False)
        if letter.status != "pending"
    ]
    assert [(letter.source_ref, letter.status) for letter in closed] == [("old", "superseded")]
    assert closed[0].closed_at is not None
    assert len(store.list_dead_letters("companies")) == 1


def check_closing_a_dead_letter_needs_a_pending_one(store: StateStore) -> None:
    letter = store.add_dead_letter("contacts", "A1", "missing_key", "a.csv:2")
    store.mark_replayed(letter)

    with pytest.raises(LookupError):
        store.mark_expired(letter)
    with pytest.raises(LookupError):
        store.mark_replayed(letter + 1000)

    closed = store.list_dead_letters("contacts", pending_only=False)
    assert [entry.status for entry in closed] == ["replayed"]


def check_last_run_is_the_latest_recorded(store: StateStore) -> None:
    assert store.last_run("contacts") is None
    first = RunSummary(
        flow_id="contacts",
        started_at=MOMENT,
        finished_at=MOMENT + timedelta(seconds=5),
        status="success",
        read=10,
        written=7,
        skipped_unchanged=2,
        rejected=1,
        dry_run=False,
    )
    second = RunSummary(
        flow_id="contacts",
        started_at=MOMENT + timedelta(hours=1),
        finished_at=MOMENT + timedelta(hours=1, seconds=5),
        status="partial",
        read=4,
        written=0,
        skipped_unchanged=3,
        rejected=1,
        dry_run=True,
    )

    store.record_run(first)
    assert store.last_run("contacts") == first
    store.record_run(second)

    assert store.last_run("contacts") == second
    assert store.last_run("contacts", applied_only=True) == first
    assert store.last_run("companies") is None


def check_file_is_seen_once_remembered(store: StateStore) -> None:
    assert store.seen_file("contacts", "digest-1") is False

    store.remember_file("contacts", "digest-1", "contacts.csv")
    store.remember_file("contacts", "digest-1", "contacts-copy.csv")

    assert store.seen_file("contacts", "digest-1") is True
    assert store.seen_file("contacts", "digest-2") is False
    assert store.seen_file("companies", "digest-1") is False

    store.remember_file("companies", "digest-1", "companies.csv")
    assert store.seen_file("companies", "digest-1") is True


def check_write_back_is_pending_until_cleared(store: StateStore) -> None:
    assert store.pending_write_backs("contacts") == {}

    store.save_write_back("contacts", "a.csv#1", "101")
    store.save_write_back("contacts", "a.csv#2", "102")
    store.save_write_back("contacts", "a.csv#1", "103")
    store.save_write_back("companies", "a.csv#1", "201")
    assert store.pending_write_backs("contacts") == {"a.csv#1": "103", "a.csv#2": "102"}

    store.clear_write_back("contacts", "a.csv#1")
    store.clear_write_back("contacts", "unknown")
    assert store.pending_write_backs("contacts") == {"a.csv#2": "102"}
    assert store.pending_write_backs("companies") == {"a.csv#1": "201"}


CHECKS: tuple[Callable[[StateStore], None], ...] = (
    check_cursor_round_trips,
    check_cursor_is_returned_in_utc,
    check_naive_cursor_is_refused,
    check_lock_is_exclusive_until_released,
    check_stale_token_does_not_renew,
    check_hashes_round_trip_per_scope_and_key,
    check_dead_letter_is_listed_until_closed,
    check_pending_dead_letter_is_not_duplicated,
    check_closing_a_dead_letter_needs_a_pending_one,
    check_missing_target_id_is_never_replaced_nor_superseded,
    check_a_written_key_supersedes_its_other_letters,
    check_last_run_is_the_latest_recorded,
    check_file_is_seen_once_remembered,
    check_write_back_is_pending_until_cleared,
)

TIMED_CHECKS: tuple[Callable[[StateStore, Wait], None], ...] = (
    check_expired_lock_is_taken_over,
    check_stale_token_keeps_the_later_lease,
    check_renewed_lease_outlives_its_first_ttl,
    check_stale_token_does_not_extend_the_lease,
    check_expired_lease_is_not_renewed,
)
