"""Тесты SQLite-хранилища SaltTalk M3."""

from __future__ import annotations

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

from app.storage import Database, SCHEMA_VERSION, SQLiteStorage


def _insert(
    storage: SQLiteStorage,
    db: Database,
    *,
    client_id: str,
    source_text: str,
    translated_text: str,
    direction: str,
    created_at: str,
) -> dict:
    with db.transaction() as connection:
        return storage.insert_translation(
            connection,
            client_id=client_id,
            source_text=source_text,
            translated_text=translated_text,
            direction=direction,
            created_at=created_at,
        )


def test_schema_initialization_and_migration_version(tmp_path: Path) -> None:
    db_path = tmp_path / "test.sqlite3"
    storage = SQLiteStorage(Database(str(db_path)))

    assert storage.count_translations("client-a") == 0
    assert db_path.exists()

    with sqlite3.connect(db_path) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
    assert version == SCHEMA_VERSION
    assert {"translations", "pending_actions", "conversations"} <= tables


def test_translations_list_count_direction_and_client_isolation(tmp_path: Path) -> None:
    db = Database(str(tmp_path / "test.sqlite3"))
    storage = SQLiteStorage(db)
    _insert(
        storage,
        db,
        client_id="client-a",
        source_text="мама",
        translated_text="масамаса",
        direction="to_salty",
        created_at="2026-01-01T00:00:01+00:00",
    )
    _insert(
        storage,
        db,
        client_id="client-a",
        source_text="масамаса",
        translated_text="мама",
        direction="from_salty",
        created_at="2026-01-01T00:00:02+00:00",
    )
    _insert(
        storage,
        db,
        client_id="client-b",
        source_text="рама",
        translated_text="расамаса",
        direction="to_salty",
        created_at="2026-01-01T00:00:03+00:00",
    )

    assert storage.count_translations("client-a") == 2
    assert storage.count_translations("client-a", direction="to_salty") == 1
    assert storage.count_translations("client-a", direction="from_salty") == 1
    assert storage.count_translations("client-b") == 1

    items = storage.list_translations("client-a", 10)
    assert [item["source_text"] for item in items] == ["масамаса", "мама"]
    assert all(item["source_text"] != "рама" for item in items)
    assert len(storage.list_translations("client-a", 1)) == 1

    # Параметризованные запросы не уязвимы к SQL-инъекции в client_id.
    injection = "x' OR 1=1 --"
    assert storage.count_translations(injection) == 0
    assert storage.list_translations(injection, 10) == []


def test_sqlite_persists_translations_after_reconnect(tmp_path: Path) -> None:
    db_path = tmp_path / "persistent.sqlite3"
    first_storage = SQLiteStorage(Database(str(db_path)))
    with Database(str(db_path)).transaction() as connection:
        first_storage.insert_translation(
            connection,
            client_id="client-a",
            source_text="мама",
            translated_text="масамаса",
            direction="to_salty",
            created_at="2026-01-01T00:00:00+00:00",
        )

    reopened_db = Database(str(db_path))
    reopened_storage = SQLiteStorage(reopened_db)
    assert reopened_storage.count_translations("client-a") == 1
    items = reopened_storage.list_translations("client-a", 10)
    assert items[0]["translated_text"] == "масамаса"


def test_conversations_are_scoped_by_client(tmp_path: Path) -> None:
    storage = SQLiteStorage(Database(str(tmp_path / "test.sqlite3")))
    assert storage.ensure_conversation("conv-1", "client-a", 1.0) is True
    assert storage.ensure_conversation("conv-1", "client-a", 2.0) is True
    assert storage.ensure_conversation("conv-1", "client-b", 3.0) is False
    assert storage.get_conversation("conv-1", "client-a") is not None
    assert storage.get_conversation("conv-1", "client-b") is None

    storage.save_conversation_messages("conv-1", "client-a", '[{"role":"user"}]', 4.0)
    stored = storage.get_conversation("conv-1", "client-a")
    assert stored is not None
    assert stored["messages_json"] == '[{"role":"user"}]'


def test_in_memory_database_works() -> None:
    storage = SQLiteStorage(Database(":memory:"))
    assert storage.ensure_conversation("conv-mem", "client-a", 1.0) is True
    assert storage.count_translations("client-a") == 0


def test_concurrent_initialization_of_new_database_file(tmp_path: Path) -> None:
    db_path = tmp_path / "concurrent-start.sqlite3"
    workers = 8
    barrier = Barrier(workers)

    def initialize_and_count(_: int) -> int:
        storage = SQLiteStorage(Database(str(db_path)))
        barrier.wait(timeout=5)
        return storage.count_translations("client-a")

    with ThreadPoolExecutor(max_workers=workers) as executor:
        results = list(executor.map(initialize_and_count, range(workers)))

    assert results == [0] * workers
    with sqlite3.connect(db_path) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
    assert version == SCHEMA_VERSION
