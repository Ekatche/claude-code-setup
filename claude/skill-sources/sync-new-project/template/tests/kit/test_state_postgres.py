import os
import time
import uuid
from collections.abc import Callable, Iterator

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from kit.errors import TransportError
from kit.state.port import StateStore
from kit.state.postgres import PostgresStateStore
from tests.kit import state_contract
from tests.kit.state_contract import Wait

pytestmark = pytest.mark.integration


@pytest.fixture
def schema_dsn() -> Iterator[str]:
    """Yield a DSN bound to a schema created for this test and dropped after it."""
    dsn = os.environ["DATABASE_URL"]
    schema = f"state_test_{uuid.uuid4().hex}"
    identifier = sql.Identifier(schema)
    with psycopg.connect(dsn, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE SCHEMA {}").format(identifier))
    try:
        yield make_conninfo(dsn, options=f"-c search_path={schema}")
    finally:
        with psycopg.connect(dsn, autocommit=True) as connection:
            connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(identifier))


@pytest.fixture
def store(schema_dsn: str) -> PostgresStateStore:
    state = PostgresStateStore(schema_dsn)
    state.ensure_schema()
    return state


@pytest.mark.parametrize("check", state_contract.CHECKS)
def test_contract(check: Callable[[StateStore], None], store: PostgresStateStore) -> None:
    check(store)


@pytest.mark.parametrize("check", state_contract.TIMED_CHECKS)
def test_timed_contract(
    check: Callable[[StateStore, Wait], None], store: PostgresStateStore
) -> None:
    check(store, time.sleep)


def test_ensure_schema_applies_each_migration_once(schema_dsn: str) -> None:
    state = PostgresStateStore(schema_dsn)

    state.ensure_schema()
    state.ensure_schema()

    with psycopg.connect(schema_dsn) as connection:
        rows = connection.execute("SELECT name FROM sync_schema_migration").fetchall()
    assert rows == [("0001_init.sql",), ("0002_write_back.sql",), ("0003_superseded.sql",)]


def test_database_failure_is_a_transport_error(schema_dsn: str) -> None:
    state = PostgresStateStore(schema_dsn)

    with pytest.raises(TransportError, match="UndefinedTable"):
        state.get_cursor("contacts")


def test_operations_run_with_bounded_waits(store: PostgresStateStore) -> None:
    with store._transaction() as connection:
        row = connection.execute(
            "SELECT current_setting('statement_timeout'), current_setting('lock_timeout')"
        ).fetchone()

    assert row == ("30s", "10s")


def test_blocked_statement_fails_within_the_lock_timeout(
    schema_dsn: str, store: PostgresStateStore
) -> None:
    impatient = PostgresStateStore(schema_dsn, lock_timeout_ms=200)
    with psycopg.connect(schema_dsn) as blocker:
        blocker.execute("LOCK TABLE sync_cursor IN ACCESS EXCLUSIVE MODE")
        started = time.monotonic()

        with pytest.raises(TransportError, match="LockNotAvailable"):
            impatient.get_cursor("contacts")

    assert time.monotonic() - started < 5


def test_hashes_are_written_in_key_order(schema_dsn: str, store: PostgresStateStore) -> None:
    # Two flows sharing a scope must lock its rows in the same order, or they deadlock.
    with psycopg.connect(schema_dsn) as connection:
        connection.execute("CREATE TABLE written (id serial, key text)")
        connection.execute(
            "CREATE FUNCTION log_key() RETURNS trigger LANGUAGE plpgsql AS "
            "'BEGIN INSERT INTO written (key) VALUES (NEW.key); RETURN NEW; END'"
        )
        connection.execute(
            "CREATE TRIGGER log_key BEFORE INSERT ON sync_hash "
            "FOR EACH ROW EXECUTE FUNCTION log_key()"
        )

    store.save_hashes("contact:erp", {"C": "3", "A": "1", "B": "2"})

    with psycopg.connect(schema_dsn) as connection:
        rows = connection.execute("SELECT key FROM written ORDER BY id").fetchall()
    assert rows == [("A",), ("B",), ("C",)]
