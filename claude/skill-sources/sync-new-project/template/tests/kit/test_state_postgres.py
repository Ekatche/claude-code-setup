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
    assert rows == [("0001_init.sql",)]


def test_database_failure_is_a_transport_error(schema_dsn: str) -> None:
    state = PostgresStateStore(schema_dsn)

    with pytest.raises(TransportError, match="UndefinedTable"):
        state.get_cursor("contacts")
