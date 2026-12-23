"""State store in Postgres, shared by every process of a project."""

import uuid
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime
from importlib import resources

import psycopg
from psycopg.rows import TupleRow

from kit.errors import TransportError
from kit.state.port import DeadLetter, DeadLetterStatus, RunSummary, require_utc

# Bounds so that a blocked or half-open database fails a run instead of hanging its worker.
# libpq ignores the TCP settings a platform does not support.
CONNECT_TIMEOUT_SECONDS = 10
KEEPALIVES_IDLE_SECONDS = 30
KEEPALIVES_INTERVAL_SECONDS = 10
KEEPALIVES_COUNT = 3
TCP_USER_TIMEOUT_MS = 30_000
STATEMENT_TIMEOUT_MS = 30_000
LOCK_TIMEOUT_MS = 10_000


class PostgresStateStore:
    """`StateStore` over Postgres: one connection and one transaction per operation.

    Lock expiry and timestamps use the database clock, so that processes agree.
    Every method raises `TransportError` when the database fails.
    """

    def __init__(self, dsn: str, *, lock_timeout_ms: int = LOCK_TIMEOUT_MS) -> None:
        """Keep the connection string. Nothing is opened yet.

        Args:
            dsn: libpq connection string; it may hold a password, so it is never logged.
            lock_timeout_ms: Longest wait for a database lock.
        """
        self._dsn = dsn
        self._lock_timeout_ms = lock_timeout_ms

    def ensure_schema(self) -> None:
        """Apply, in file-name order, the migrations not applied yet."""
        with self._transaction() as connection:
            _lock_migrations(connection)
            connection.execute(
                "CREATE TABLE IF NOT EXISTS sync_schema_migration ("
                "name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
            )
        folder = resources.files("kit.state").joinpath("migrations")
        scripts = {entry.name: entry for entry in folder.iterdir() if entry.name.endswith(".sql")}
        for name in sorted(scripts):
            self._apply_migration(name, scripts[name].read_bytes())

    def get_cursor(self, flow_id: str) -> datetime | None:
        """See `StateStore.get_cursor`."""
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT value FROM sync_cursor WHERE flow_id = %s", (flow_id,)
            ).fetchone()
        return None if row is None else require_utc(row[0])

    def set_cursor(self, flow_id: str, value: datetime) -> None:
        """See `StateStore.set_cursor`."""
        moment = require_utc(value)
        with self._transaction() as connection:
            connection.execute(
                "INSERT INTO sync_cursor (flow_id, value) VALUES (%s, %s) "
                "ON CONFLICT (flow_id) DO UPDATE SET value = EXCLUDED.value",
                (flow_id, moment),
            )

    def acquire_lock(self, flow_id: str, ttl_seconds: int) -> str | None:
        """See `StateStore.acquire_lock`."""
        token = uuid.uuid4().hex
        with self._transaction() as connection:
            row = connection.execute(
                "INSERT INTO sync_lock (flow_id, token, expires_at) "
                "VALUES (%s, %s, now() + make_interval(secs => %s)) "
                "ON CONFLICT (flow_id) DO UPDATE "
                "SET token = EXCLUDED.token, expires_at = EXCLUDED.expires_at "
                "WHERE sync_lock.expires_at < now() "
                "RETURNING token",
                (flow_id, token, ttl_seconds),
            ).fetchone()
        return None if row is None else token

    def release_lock(self, flow_id: str, token: str) -> None:
        """See `StateStore.release_lock`."""
        with self._transaction() as connection:
            connection.execute(
                "DELETE FROM sync_lock WHERE flow_id = %s AND token = %s", (flow_id, token)
            )

    def renew_lock(self, flow_id: str, token: str, ttl_seconds: int) -> bool:
        """See `StateStore.renew_lock`."""
        with self._transaction() as connection:
            renewed = connection.execute(
                "UPDATE sync_lock SET expires_at = now() + make_interval(secs => %s) "
                "WHERE flow_id = %s AND token = %s AND expires_at >= now()",
                (ttl_seconds, flow_id, token),
            ).rowcount
        return renewed == 1

    def last_hash(self, scope: str, key: str) -> str | None:
        """See `StateStore.last_hash`."""
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT hash FROM sync_hash WHERE scope = %s AND key = %s", (scope, key)
            ).fetchone()
        return None if row is None else str(row[0])

    def save_hashes(self, scope: str, hashes: Mapping[str, str]) -> None:
        """See `StateStore.save_hashes`."""
        # Flows that share a scope lock its rows in one order, so they cannot deadlock.
        with self._transaction() as connection:
            connection.cursor().executemany(
                "INSERT INTO sync_hash (scope, key, hash) VALUES (%s, %s, %s) "
                "ON CONFLICT (scope, key) DO UPDATE SET hash = EXCLUDED.hash",
                [(scope, key, value) for key, value in sorted(hashes.items())],
            )

    def add_dead_letter(self, flow_id: str, key: str | None, reason: str, source_ref: str) -> int:
        """See `StateStore.add_dead_letter`."""
        # The no-op update makes RETURNING give the id of the pending row on conflict.
        with self._transaction() as connection:
            row = connection.execute(
                "INSERT INTO sync_dead_letter (flow_id, key, reason, source_ref) "
                "VALUES (%s, %s, %s, %s) "
                "ON CONFLICT (flow_id, source_ref) WHERE status = 'pending' "
                "DO UPDATE SET flow_id = EXCLUDED.flow_id "
                "RETURNING id",
                (flow_id, key, reason, source_ref),
            ).fetchone()
        if row is None:
            raise TransportError("state store: dead letter insert returned no id")
        return int(row[0])

    def list_dead_letters(self, flow_id: str, *, pending_only: bool = True) -> list[DeadLetter]:
        """See `StateStore.list_dead_letters`."""
        with self._transaction() as connection:
            rows = connection.execute(
                "SELECT id, flow_id, key, reason, source_ref, status, created_at, closed_at "
                "FROM sync_dead_letter "
                "WHERE flow_id = %s AND (status = 'pending' OR NOT %s) ORDER BY id",
                (flow_id, pending_only),
            ).fetchall()
        return [DeadLetter(*row) for row in rows]

    def mark_replayed(self, dead_letter_id: int) -> None:
        """See `StateStore.mark_replayed`."""
        self._close(dead_letter_id, "replayed")

    def mark_expired(self, dead_letter_id: int) -> None:
        """See `StateStore.mark_expired`."""
        self._close(dead_letter_id, "expired")

    def record_run(self, summary: RunSummary) -> None:
        """See `StateStore.record_run`."""
        with self._transaction() as connection:
            connection.execute(
                "INSERT INTO sync_run (flow_id, started_at, finished_at, status, read, "
                "written, skipped_unchanged, rejected, dry_run) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    summary.flow_id,
                    summary.started_at,
                    summary.finished_at,
                    summary.status,
                    summary.read,
                    summary.written,
                    summary.skipped_unchanged,
                    summary.rejected,
                    summary.dry_run,
                ),
            )

    def last_run(self, flow_id: str) -> RunSummary | None:
        """See `StateStore.last_run`."""
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT flow_id, started_at, finished_at, status, read, written, "
                "skipped_unchanged, rejected, dry_run "
                "FROM sync_run WHERE flow_id = %s ORDER BY id DESC LIMIT 1",
                (flow_id,),
            ).fetchone()
        return None if row is None else RunSummary(*row)

    def seen_file(self, flow_id: str, digest: str) -> bool:
        """See `StateStore.seen_file`."""
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT 1 FROM sync_file WHERE flow_id = %s AND digest = %s", (flow_id, digest)
            ).fetchone()
        return row is not None

    def remember_file(self, flow_id: str, digest: str, name: str) -> None:
        """See `StateStore.remember_file`."""
        with self._transaction() as connection:
            connection.execute(
                "INSERT INTO sync_file (flow_id, digest, name) VALUES (%s, %s, %s) "
                "ON CONFLICT (flow_id, digest) DO NOTHING",
                (flow_id, digest, name),
            )

    def save_write_back(self, flow_id: str, ref: str, target_id: str) -> None:
        """See `StateStore.save_write_back`."""
        with self._transaction() as connection:
            connection.execute(
                "INSERT INTO sync_write_back (flow_id, ref, target_id) VALUES (%s, %s, %s) "
                "ON CONFLICT (flow_id, ref) DO UPDATE SET target_id = EXCLUDED.target_id",
                (flow_id, ref, target_id),
            )

    def pending_write_backs(self, flow_id: str) -> dict[str, str]:
        """See `StateStore.pending_write_backs`."""
        with self._transaction() as connection:
            rows = connection.execute(
                "SELECT ref, target_id FROM sync_write_back "
                "WHERE flow_id = %s ORDER BY created_at, ref",
                (flow_id,),
            ).fetchall()
        return {str(ref): str(target_id) for ref, target_id in rows}

    def clear_write_back(self, flow_id: str, ref: str) -> None:
        """See `StateStore.clear_write_back`."""
        with self._transaction() as connection:
            connection.execute(
                "DELETE FROM sync_write_back WHERE flow_id = %s AND ref = %s", (flow_id, ref)
            )

    def _apply_migration(self, name: str, script: bytes) -> None:
        with self._transaction() as connection:
            _lock_migrations(connection)
            applied = connection.execute(
                "SELECT 1 FROM sync_schema_migration WHERE name = %s", (name,)
            ).fetchone()
            if applied is not None:
                return
            connection.execute(script)
            connection.execute("INSERT INTO sync_schema_migration (name) VALUES (%s)", (name,))

    def _close(self, dead_letter_id: int, status: DeadLetterStatus) -> None:
        with self._transaction() as connection:
            closed = connection.execute(
                "UPDATE sync_dead_letter SET status = %s, closed_at = now() "
                "WHERE id = %s AND status = 'pending'",
                (status, dead_letter_id),
            ).rowcount
        if closed == 0:
            raise LookupError(f"no pending dead letter {dead_letter_id}")

    @contextmanager
    def _transaction(self) -> Iterator[psycopg.Connection[TupleRow]]:
        """Open a connection, commit on success, roll back on error, then close it."""
        try:
            # No `options=` here: it would replace the options of the DSN.
            with psycopg.connect(
                self._dsn,
                connect_timeout=CONNECT_TIMEOUT_SECONDS,
                keepalives_idle=KEEPALIVES_IDLE_SECONDS,
                keepalives_interval=KEEPALIVES_INTERVAL_SECONDS,
                keepalives_count=KEEPALIVES_COUNT,
                tcp_user_timeout=TCP_USER_TIMEOUT_MS,
            ) as connection:
                # Local to the transaction. `SET LOCAL` takes no parameter, `set_config` does.
                connection.execute(
                    "SELECT set_config('statement_timeout', %s, true), "
                    "set_config('lock_timeout', %s, true)",
                    (f"{STATEMENT_TIMEOUT_MS}ms", f"{self._lock_timeout_ms}ms"),
                )
                yield connection
        except psycopg.Error as error:
            # The driver message can quote the connection string or stored keys: keep neither.
            raise TransportError(
                f"state store: {type(error).__name__} (SQLSTATE {error.sqlstate})"
            ) from None


def _lock_migrations(connection: psycopg.Connection[TupleRow]) -> None:
    """Serialize processes that start together, until the transaction ends."""
    connection.execute("SELECT pg_advisory_xact_lock(hashtext('sync_schema_migration'))")
