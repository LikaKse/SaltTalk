"""Локальное SQLite-хранилище SaltTalk: подключение и миграции схемы."""

from __future__ import annotations

import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SCHEMA_VERSION = 1
INITIALIZATION_TIMEOUT_SECONDS = 10.0
_INITIALIZATION_RETRY_DELAY_SECONDS = 0.01

MIGRATION_1: tuple[str, ...] = (
    """
    CREATE TABLE translations (
        id TEXT PRIMARY KEY,
        client_id TEXT NOT NULL,
        source_text TEXT NOT NULL,
        translated_text TEXT NOT NULL,
        direction TEXT NOT NULL CHECK (direction IN ('to_salty', 'from_salty')),
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE INDEX idx_translations_client_created
        ON translations (client_id, created_at DESC)
    """,
    """
    CREATE TABLE pending_actions (
        id TEXT PRIMARY KEY,
        token_hash TEXT NOT NULL UNIQUE,
        client_id TEXT NOT NULL,
        conversation_id TEXT NOT NULL,
        tool_name TEXT NOT NULL,
        arguments_json TEXT NOT NULL,
        summary TEXT NOT NULL,
        tool_call_id TEXT NOT NULL,
        status TEXT NOT NULL CHECK (
            status IN ('pending', 'executed', 'rejected', 'expired', 'failed')
        ),
        created_at REAL NOT NULL,
        expires_at REAL NOT NULL,
        used_at REAL,
        result_json TEXT
    )
    """,
    """
    CREATE INDEX idx_pending_actions_client
        ON pending_actions (client_id, status)
    """,
    """
    CREATE TABLE conversations (
        id TEXT PRIMARY KEY,
        client_id TEXT NOT NULL,
        messages_json TEXT NOT NULL,
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL
    )
    """,
)

MIGRATIONS: dict[int, tuple[str, ...]] = {
    1: MIGRATION_1,
}


class StorageError(RuntimeError):
    """Безопасная ошибка хранилища: внутренние детали не попадают клиенту."""

    def __init__(self, message: str = "Ошибка хранилища.") -> None:
        super().__init__(message)


class Database:
    """Обёртка над sqlite3 с ленивой инициализацией и явными транзакциями.

    Для файловой БД каждое обращение открывает отдельное соединение; SQLite
    сериализует конкурентные записи через ``BEGIN IMMEDIATE`` и ``busy_timeout``.
    Для ``:memory:`` используется одно общее соединение под блокировкой.
    """

    def __init__(self, path: str) -> None:
        self.path = path
        self._init_lock = threading.Lock()
        self._initialized = False
        self._memory_connection: sqlite3.Connection | None = None
        self._memory_lock = threading.RLock()

    @property
    def is_memory(self) -> bool:
        return self.path == ":memory:"

    def _configure(self, connection: sqlite3.Connection) -> None:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 5000")

    def _open_connection(self) -> tuple[sqlite3.Connection, bool]:
        if self.is_memory:
            if self._memory_connection is None:
                connection = sqlite3.connect(
                    ":memory:",
                    timeout=5.0,
                    isolation_level=None,
                    check_same_thread=False,
                )
                self._configure(connection)
                self._memory_connection = connection
            return self._memory_connection, False

        file_path = Path(self.path).expanduser()
        try:
            connection = sqlite3.connect(
                str(file_path),
                timeout=5.0,
                isolation_level=None,
            )
        except sqlite3.Error as exc:
            raise StorageError() from exc
        self._configure(connection)
        return connection, True

    def _ensure_initialized(self) -> None:
        with self._init_lock:
            if self._initialized:
                return
            if not self.is_memory:
                try:
                    Path(self.path).expanduser().parent.mkdir(parents=True, exist_ok=True)
                except OSError as exc:
                    raise StorageError() from exc

            deadline = time.monotonic() + INITIALIZATION_TIMEOUT_SECONDS
            while True:
                connection, owned = self._open_connection()
                retry = False
                try:
                    if not self.is_memory:
                        connection.execute("PRAGMA journal_mode = WAL")
                    connection.execute("BEGIN IMMEDIATE")
                    version = int(connection.execute("PRAGMA user_version").fetchone()[0])
                    if version > SCHEMA_VERSION:
                        raise StorageError()
                    for target_version in range(version + 1, SCHEMA_VERSION + 1):
                        for statement in MIGRATIONS[target_version]:
                            connection.execute(statement)
                        connection.execute(f"PRAGMA user_version = {target_version}")
                    connection.execute("COMMIT")
                    self._initialized = True
                    return
                except sqlite3.OperationalError as exc:
                    if connection.in_transaction:
                        try:
                            connection.execute("ROLLBACK")
                        except sqlite3.Error:
                            pass
                    message = str(exc).lower()
                    if (
                        ("locked" in message or "busy" in message)
                        and time.monotonic() < deadline
                    ):
                        retry = True
                    else:
                        raise StorageError() from exc
                except StorageError:
                    if connection.in_transaction:
                        try:
                            connection.execute("ROLLBACK")
                        except sqlite3.Error:
                            pass
                    raise
                except (sqlite3.Error, KeyError) as exc:
                    if connection.in_transaction:
                        try:
                            connection.execute("ROLLBACK")
                        except sqlite3.Error:
                            pass
                    raise StorageError() from exc
                finally:
                    if owned:
                        connection.close()
                if retry:
                    time.sleep(_INITIALIZATION_RETRY_DELAY_SECONDS)

    @contextmanager
    def transaction(self, *, immediate: bool = True) -> Iterator[sqlite3.Connection]:
        self._ensure_initialized()
        begin = "BEGIN IMMEDIATE" if immediate else "BEGIN"
        if self.is_memory:
            with self._memory_lock:
                connection = self._memory_connection
                assert connection is not None
                try:
                    connection.execute(begin)
                    yield connection
                    connection.execute("COMMIT")
                except BaseException:
                    if connection.in_transaction:
                        connection.execute("ROLLBACK")
                    raise
            return

        connection, _ = self._open_connection()
        try:
            connection.execute(begin)
            yield connection
            connection.execute("COMMIT")
        except BaseException:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise
        finally:
            connection.close()

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        self._ensure_initialized()
        if self.is_memory:
            with self._memory_lock:
                connection = self._memory_connection
                assert connection is not None
                yield connection
            return

        connection, _ = self._open_connection()
        try:
            yield connection
        finally:
            connection.close()
