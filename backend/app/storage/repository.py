"""Параметризованные операции SQLite для переводов, диалогов и подтверждений."""

from __future__ import annotations

import json
import sqlite3
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from .database import Database, StorageError

PendingStatus = Literal["pending", "executed", "rejected", "expired", "failed"]
PendingResolutionKind = Literal[
    "approved",
    "rejected",
    "not_found",
    "expired",
    "already_processed",
]
ActionExecutor = Callable[
    [sqlite3.Connection, str, dict[str, Any], str, float],
    dict[str, Any],
]


@dataclass(frozen=True)
class PendingResolution:
    kind: PendingResolutionKind
    conversation_id: str | None = None
    client_id: str | None = None
    tool_name: str | None = None
    arguments: dict[str, Any] | None = None
    tool_call_id: str | None = None
    result: dict[str, Any] | None = None


class SQLiteStorage:
    def __init__(self, database: Database) -> None:
        self._db = database

    # --- Сохранённые переводы -------------------------------------------------

    def insert_translation(
        self,
        connection: sqlite3.Connection,
        *,
        client_id: str,
        source_text: str,
        translated_text: str,
        direction: str,
        created_at: str,
    ) -> dict[str, Any]:
        record_id = uuid.uuid4().hex
        try:
            connection.execute(
                """
                INSERT INTO translations
                    (id, client_id, source_text, translated_text, direction, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    record_id,
                    client_id,
                    source_text,
                    translated_text,
                    direction,
                    created_at,
                ),
            )
        except sqlite3.Error as exc:
            raise StorageError() from exc
        return {
            "id": record_id,
            "source_text": source_text,
            "translated_text": translated_text,
            "direction": direction,
            "created_at": created_at,
        }

    def list_translations(self, client_id: str, limit: int) -> list[dict[str, Any]]:
        try:
            with self._db.connection() as connection:
                rows = connection.execute(
                    """
                    SELECT id, source_text, translated_text, direction, created_at
                    FROM translations
                    WHERE client_id = ?
                    ORDER BY created_at DESC, rowid DESC
                    LIMIT ?
                    """,
                    (client_id, limit),
                ).fetchall()
        except sqlite3.Error as exc:
            raise StorageError() from exc
        return [dict(row) for row in rows]

    def count_translations(
        self,
        client_id: str,
        *,
        direction: str | None = None,
    ) -> int:
        try:
            with self._db.connection() as connection:
                if direction is None:
                    row = connection.execute(
                        "SELECT COUNT(*) AS count FROM translations WHERE client_id = ?",
                        (client_id,),
                    ).fetchone()
                else:
                    row = connection.execute(
                        """
                        SELECT COUNT(*) AS count
                        FROM translations
                        WHERE client_id = ? AND direction = ?
                        """,
                        (client_id, direction),
                    ).fetchone()
        except sqlite3.Error as exc:
            raise StorageError() from exc
        return int(row["count"]) if row is not None else 0

    # --- Диалоги --------------------------------------------------------------

    def ensure_conversation(
        self,
        conversation_id: str,
        client_id: str,
        now: float,
    ) -> bool:
        """Создаёт диалог или подтверждает, что он принадлежит client_id."""
        try:
            with self._db.transaction() as connection:
                row = connection.execute(
                    "SELECT client_id FROM conversations WHERE id = ?",
                    (conversation_id,),
                ).fetchone()
                if row is not None:
                    return bool(row["client_id"] == client_id)
                connection.execute(
                    """
                    INSERT INTO conversations
                        (id, client_id, messages_json, created_at, updated_at)
                    VALUES (?, ?, '[]', ?, ?)
                    """,
                    (conversation_id, client_id, now, now),
                )
        except sqlite3.Error as exc:
            raise StorageError() from exc
        return True

    def get_conversation(
        self,
        conversation_id: str,
        client_id: str,
    ) -> dict[str, Any] | None:
        try:
            with self._db.connection() as connection:
                row = connection.execute(
                    """
                    SELECT id, client_id, messages_json, created_at, updated_at
                    FROM conversations
                    WHERE id = ? AND client_id = ?
                    """,
                    (conversation_id, client_id),
                ).fetchone()
        except sqlite3.Error as exc:
            raise StorageError() from exc
        return dict(row) if row is not None else None

    def save_conversation_messages(
        self,
        conversation_id: str,
        client_id: str,
        messages_json: str,
        now: float,
    ) -> None:
        try:
            with self._db.transaction() as connection:
                cursor = connection.execute(
                    """
                    UPDATE conversations
                    SET messages_json = ?, updated_at = ?
                    WHERE id = ? AND client_id = ?
                    """,
                    (messages_json, now, conversation_id, client_id),
                )
                if cursor.rowcount != 1:
                    raise StorageError()
        except StorageError:
            raise
        except sqlite3.Error as exc:
            raise StorageError() from exc

    # --- Подтверждения изменяющих действий ------------------------------------

    def create_pending_action(
        self,
        *,
        token_hash: str,
        client_id: str,
        conversation_id: str,
        tool_name: str,
        arguments_json: str,
        summary: str,
        tool_call_id: str,
        now: float,
        expires_at: float,
    ) -> float:
        try:
            with self._db.transaction() as connection:
                connection.execute(
                    """
                    INSERT INTO pending_actions
                        (id, token_hash, client_id, conversation_id, tool_name,
                         arguments_json, summary, tool_call_id, status,
                         created_at, expires_at, used_at, result_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, NULL, NULL)
                    """,
                    (
                        uuid.uuid4().hex,
                        token_hash,
                        client_id,
                        conversation_id,
                        tool_name,
                        arguments_json,
                        summary,
                        tool_call_id,
                        now,
                        expires_at,
                    ),
                )
        except sqlite3.Error as exc:
            raise StorageError() from exc
        return expires_at

    def resolve_pending_action(
        self,
        *,
        token_hash: str,
        client_id: str,
        conversation_id: str | None,
        approved: bool,
        now: float,
        execute: ActionExecutor,
    ) -> PendingResolution:
        """Атомарно проверяет и исполняет/отклоняет pending action.

        Строка блокируется через BEGIN IMMEDIATE, поэтому при конкурентных
        подтверждениях только один запрос получает право на действие.
        """
        try:
            with self._db.transaction() as connection:
                row = connection.execute(
                    "SELECT * FROM pending_actions WHERE token_hash = ?",
                    (token_hash,),
                ).fetchone()
                if row is None or row["client_id"] != client_id:
                    return PendingResolution(kind="not_found")
                if (
                    conversation_id is not None
                    and row["conversation_id"] != conversation_id
                ):
                    return PendingResolution(kind="not_found")

                status = str(row["status"])
                if status == "expired":
                    return PendingResolution(kind="expired")
                if status != "pending":
                    return PendingResolution(kind="already_processed")

                if now >= float(row["expires_at"]):
                    connection.execute(
                        """
                        UPDATE pending_actions
                        SET status = 'expired', used_at = ?
                        WHERE id = ? AND status = 'pending'
                        """,
                        (now, row["id"]),
                    )
                    return PendingResolution(kind="expired")

                try:
                    stored_arguments = json.loads(row["arguments_json"])
                except (ValueError, TypeError) as exc:
                    raise StorageError() from exc
                if not isinstance(stored_arguments, dict):
                    raise StorageError()

                if not approved:
                    connection.execute(
                        """
                        UPDATE pending_actions
                        SET status = 'rejected', used_at = ?
                        WHERE id = ? AND status = 'pending'
                        """,
                        (now, row["id"]),
                    )
                    return PendingResolution(
                        kind="rejected",
                        conversation_id=row["conversation_id"],
                        client_id=row["client_id"],
                        tool_name=row["tool_name"],
                        arguments=stored_arguments,
                        tool_call_id=row["tool_call_id"],
                    )

                result = execute(
                    connection,
                    row["tool_name"],
                    stored_arguments,
                    row["client_id"],
                    now,
                )
                result_json = json.dumps(
                    result,
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
                cursor = connection.execute(
                    """
                    UPDATE pending_actions
                    SET status = 'executed', used_at = ?, result_json = ?
                    WHERE id = ? AND status = 'pending'
                    """,
                    (now, result_json, row["id"]),
                )
                if cursor.rowcount != 1:
                    raise StorageError()
                return PendingResolution(
                    kind="approved",
                    conversation_id=row["conversation_id"],
                    client_id=row["client_id"],
                    tool_name=row["tool_name"],
                    arguments=stored_arguments,
                    tool_call_id=row["tool_call_id"],
                    result=result,
                )
        except StorageError:
            raise
        except sqlite3.Error as exc:
            raise StorageError() from exc
