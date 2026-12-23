"""Apply the SQL migrations of the Postgres state store."""

from collections.abc import Callable
from contextlib import AbstractContextManager
from importlib import resources

import psycopg
from psycopg.rows import TupleRow

# Opens a connection, commits on success and rolls back on error.
Transaction = Callable[[], AbstractContextManager[psycopg.Connection[TupleRow]]]


def apply_migrations(transaction: Transaction) -> None:
    """Apply, in file-name order, the migrations not applied yet, one transaction each."""
    with transaction() as connection:
        _lock_migrations(connection)
        connection.execute(
            "CREATE TABLE IF NOT EXISTS sync_schema_migration ("
            "name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
        )
    folder = resources.files("kit.state").joinpath("migrations")
    scripts = {entry.name: entry for entry in folder.iterdir() if entry.name.endswith(".sql")}
    for name in sorted(scripts):
        _apply_migration(transaction, name, scripts[name].read_bytes())


def _apply_migration(transaction: Transaction, name: str, script: bytes) -> None:
    with transaction() as connection:
        _lock_migrations(connection)
        applied = connection.execute(
            "SELECT 1 FROM sync_schema_migration WHERE name = %s", (name,)
        ).fetchone()
        if applied is not None:
            return
        connection.execute(script)
        connection.execute("INSERT INTO sync_schema_migration (name) VALUES (%s)", (name,))


def _lock_migrations(connection: psycopg.Connection[TupleRow]) -> None:
    """Serialize processes that start together, until the transaction ends."""
    connection.execute("SELECT pg_advisory_xact_lock(hashtext('sync_schema_migration'))")
