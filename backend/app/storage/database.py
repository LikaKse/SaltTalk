"""Локальное SQLite-хранилище SaltTalk: подключение и миграции схемы."""

from __future__ import annotations

import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SCHEMA_VERSION = 3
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

MIGRATION_2: tuple[str, ...] = (
    """
    CREATE TABLE telemetry_requests (
        id TEXT PRIMARY KEY,
        created_at REAL NOT NULL,
        operation TEXT NOT NULL,
        provider TEXT NOT NULL,
        model TEXT NOT NULL,
        is_mock INTEGER NOT NULL,
        status TEXT NOT NULL,
        http_status INTEGER,
        error_stage TEXT,
        error_type TEXT,
        duration_seconds REAL NOT NULL,
        model_duration_seconds REAL,
        input_tokens INTEGER,
        output_tokens INTEGER,
        total_tokens INTEGER,
        usage_source TEXT NOT NULL,
        estimated_cost REAL,
        currency TEXT,
        pricing_source TEXT NOT NULL,
        retry_count INTEGER NOT NULL DEFAULT 0,
        retry_outcome TEXT,
        tool_call_count INTEGER NOT NULL DEFAULT 0,
        test_event INTEGER NOT NULL DEFAULT 0,
        synthetic_label TEXT
    )
    """,
    """
    CREATE INDEX idx_telemetry_requests_created
        ON telemetry_requests (created_at, test_event)
    """,
    """
    CREATE TABLE telemetry_model_calls (
        id TEXT PRIMARY KEY,
        request_id TEXT NOT NULL,
        created_at REAL NOT NULL,
        operation TEXT NOT NULL,
        provider TEXT NOT NULL,
        model TEXT NOT NULL,
        is_mock INTEGER NOT NULL,
        attempt INTEGER NOT NULL,
        duration_seconds REAL NOT NULL,
        status TEXT NOT NULL,
        error_type TEXT,
        error_stage TEXT,
        input_tokens INTEGER,
        output_tokens INTEGER,
        total_tokens INTEGER,
        usage_source TEXT NOT NULL,
        estimated_cost REAL,
        currency TEXT,
        pricing_source TEXT NOT NULL,
        test_event INTEGER NOT NULL DEFAULT 0,
        synthetic_label TEXT
    )
    """,
    """
    CREATE INDEX idx_telemetry_model_calls_request
        ON telemetry_model_calls (request_id)
    """,
    """
    CREATE INDEX idx_telemetry_model_calls_created
        ON telemetry_model_calls (created_at, test_event)
    """,
    """
    CREATE TABLE telemetry_tool_calls (
        id TEXT PRIMARY KEY,
        request_id TEXT NOT NULL,
        created_at REAL NOT NULL,
        tool TEXT NOT NULL,
        status TEXT NOT NULL,
        duration_seconds REAL NOT NULL,
        error_code TEXT,
        error_stage TEXT,
        test_event INTEGER NOT NULL DEFAULT 0,
        synthetic_label TEXT
    )
    """,
    """
    CREATE INDEX idx_telemetry_tool_calls_created
        ON telemetry_tool_calls (created_at, test_event)
    """,
    """
    CREATE INDEX idx_telemetry_tool_calls_request
        ON telemetry_tool_calls (request_id)
    """,
    """
    CREATE TABLE telemetry_alerts (
        id TEXT PRIMARY KEY,
        alert_type TEXT NOT NULL,
        triggered_at REAL NOT NULL,
        window_start REAL NOT NULL,
        window_end REAL NOT NULL,
        actual_value REAL,
        threshold REAL,
        currency TEXT,
        message TEXT NOT NULL,
        details_json TEXT NOT NULL,
        delivery_status TEXT NOT NULL,
        delivery_error TEXT,
        dedupe_key TEXT NOT NULL UNIQUE,
        test_event INTEGER NOT NULL DEFAULT 0
    )
    """,
    """
    CREATE INDEX idx_telemetry_alerts_triggered
        ON telemetry_alerts (triggered_at)
    """,
    """
    CREATE TABLE telemetry_reports (
        id TEXT PRIMARY KEY,
        report_type TEXT NOT NULL,
        created_at REAL NOT NULL,
        period_start REAL NOT NULL,
        period_end REAL NOT NULL,
        payload_json TEXT NOT NULL,
        delivery_status TEXT NOT NULL,
        delivery_error TEXT,
        test_event INTEGER NOT NULL DEFAULT 0
    )
    """,
    """
    CREATE INDEX idx_telemetry_reports_created
        ON telemetry_reports (created_at)
    """,
)

MIGRATION_3: tuple[str, ...] = (
    """
    CREATE TABLE response_cache (
        cache_key TEXT PRIMARY KEY,
        created_at REAL NOT NULL,
        expires_at REAL NOT NULL,
        payload_json TEXT NOT NULL
    )
    """,
    """
    CREATE INDEX idx_response_cache_expires
        ON response_cache (expires_at)
    """,
    """
    CREATE TABLE request_rate_limits (
        client_key TEXT NOT NULL,
        window_start INTEGER NOT NULL,
        request_count INTEGER NOT NULL,
        updated_at REAL NOT NULL,
        PRIMARY KEY (client_key, window_start)
    )
    """,
    """
    CREATE INDEX idx_request_rate_limits_window
        ON request_rate_limits (window_start)
    """,
    """
    CREATE TABLE daily_budget_usage (
        day TEXT NOT NULL,
        currency TEXT NOT NULL,
        spent_cost REAL NOT NULL DEFAULT 0,
        known_cost_calls INTEGER NOT NULL DEFAULT 0,
        unknown_cost_calls INTEGER NOT NULL DEFAULT 0,
        updated_at REAL NOT NULL,
        PRIMARY KEY (day, currency)
    )
    """,
    """
    CREATE TABLE daily_budget_holds (
        id TEXT PRIMARY KEY,
        day TEXT NOT NULL,
        currency TEXT NOT NULL,
        reserved_cost REAL NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('reserved', 'committed', 'released')),
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL
    )
    """,
    """
    CREATE INDEX idx_daily_budget_holds_day_status
        ON daily_budget_holds (day, currency, status)
    """,
)

MIGRATIONS: dict[int, tuple[str, ...]] = {
    1: MIGRATION_1,
    2: MIGRATION_2,
    3: MIGRATION_3,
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
