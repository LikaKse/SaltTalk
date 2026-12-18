"""SQLite-кэш повторяющихся AI-ответов с TTL и безопасными ключами."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
import unicodedata
from collections.abc import Mapping, Sequence
from typing import Any

from ..config import Settings
from ..storage import Database

_WHITESPACE_RE = re.compile(r"\s+")


def normalize_request_text(text: str) -> str:
    """Нормализует пробелы и Unicode, не меняя регистр и смысл запроса."""
    normalized = unicodedata.normalize("NFKC", text or "")
    return _WHITESPACE_RE.sub(" ", normalized).strip()


def build_cache_key(
    *,
    kind: str,
    request: str,
    provider: str,
    model: str,
    generation_params: Mapping[str, Any],
    prompt_version: str,
    history: Sequence[tuple[str, str]] = (),
    scope: str | None = None,
) -> str:
    """Строит SHA-256 ключ по запросу, модели, параметрам и версии промпта."""
    payload = {
        "kind": kind,
        "request": normalize_request_text(request),
        "history": [
            [role, normalize_request_text(content)]
            for role, content in history
        ],
        "provider": provider,
        "model": model,
        "generation_params": {
            str(key): value for key, value in sorted(generation_params.items())
        },
        "prompt_version": prompt_version,
        "scope": scope or "",
    }
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class ResponseCache:
    """Локальный SQLite-кэш; ошибки кэша не ломают основной сценарий."""

    def __init__(
        self,
        database: Database,
        settings: Settings,
        *,
        clock: Any = time.time,
    ) -> None:
        self._db = database
        self._settings = settings
        self._clock = clock

    @property
    def enabled(self) -> bool:
        return bool(self._settings.cache_enabled and self._settings.cache_ttl_seconds > 0)

    def get(self, cache_key: str, *, now: float | None = None) -> dict[str, Any] | None:
        if not self.enabled:
            return None
        current = float(self._clock() if now is None else now)
        try:
            with self._db.transaction() as connection:
                row = connection.execute(
                    "SELECT expires_at, payload_json FROM response_cache WHERE cache_key = ?",
                    (cache_key,),
                ).fetchone()
                if row is None:
                    return None
                if float(row["expires_at"]) <= current:
                    connection.execute(
                        "DELETE FROM response_cache WHERE cache_key = ?",
                        (cache_key,),
                    )
                    return None
                parsed = json.loads(row["payload_json"])
                return parsed if isinstance(parsed, dict) else None
        except (sqlite3.Error, ValueError, TypeError):
            return None

    def set(
        self,
        cache_key: str,
        payload: Mapping[str, Any],
        *,
        ttl_seconds: float | None = None,
        now: float | None = None,
    ) -> bool:
        if not self.enabled:
            return False
        current = float(self._clock() if now is None else now)
        ttl = self._settings.cache_ttl_seconds if ttl_seconds is None else float(ttl_seconds)
        if ttl <= 0:
            return False
        expires_at = current + ttl
        try:
            serialized = json.dumps(
                dict(payload),
                ensure_ascii=False,
                separators=(",", ":"),
            )
            with self._db.transaction() as connection:
                connection.execute(
                    "DELETE FROM response_cache WHERE expires_at <= ?",
                    (current,),
                )
                connection.execute(
                    """
                    INSERT INTO response_cache
                        (cache_key, created_at, expires_at, payload_json)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(cache_key) DO UPDATE SET
                        created_at = excluded.created_at,
                        expires_at = excluded.expires_at,
                        payload_json = excluded.payload_json
                    """,
                    (cache_key, current, expires_at, serialized),
                )
            return True
        except (sqlite3.Error, TypeError, ValueError):
            return False

    def purge_expired(self, *, now: float | None = None) -> int:
        if not self.enabled:
            return 0
        current = float(self._clock() if now is None else now)
        try:
            with self._db.transaction() as connection:
                cursor = connection.execute(
                    "DELETE FROM response_cache WHERE expires_at <= ?",
                    (current,),
                )
                return int(cursor.rowcount or 0)
        except sqlite3.Error:
            return 0

    def delete(self, cache_key: str) -> None:
        if not self.enabled:
            return
        try:
            with self._db.transaction() as connection:
                connection.execute(
                    "DELETE FROM response_cache WHERE cache_key = ?",
                    (cache_key,),
                )
        except sqlite3.Error:
            return
