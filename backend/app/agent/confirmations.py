"""Pending actions и безопасное подтверждение изменяющих операций."""

from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import ValidationError

from ..storage import SQLiteStorage, StorageError
from .tools import SaveTranslationArgs, build_translation_preview
from .types import PendingActionView

CONFIRMATION_TOOL_NAME = "save_translation"


class ConfirmationError(Exception):
    """Базовая безопасная ошибка подтверждения."""


class ConfirmationNotFoundError(ConfirmationError):
    """Токен не найден или принадлежит другому client_id/диалогу."""


class ConfirmationExpiredError(ConfirmationError):
    """Срок действия подтверждения истёк."""


class ConfirmationAlreadyUsedError(ConfirmationError):
    """Подтверждение уже было исполнено или отклонено."""


@dataclass(frozen=True)
class ConfirmationResolution:
    decision: Literal["approved", "rejected"]
    conversation_id: str
    client_id: str
    tool_name: str
    arguments: dict[str, Any]
    tool_call_id: str
    result: dict[str, Any] | None


def _iso_timestamp(value: float) -> str:
    return datetime.fromtimestamp(value, tz=timezone.utc).isoformat()


def _preview(text: str, limit: int = 120) -> str:
    single_line = " ".join(text.split())
    if len(single_line) <= limit:
        return single_line
    return single_line[: limit - 1] + "…"


def hash_confirmation_id(confirmation_id: str) -> str:
    return hashlib.sha256(confirmation_id.encode("utf-8")).hexdigest()


class PendingActionService:
    """Создаёт pending actions и атомарно подтверждает/отклоняет их."""

    def __init__(
        self,
        storage: SQLiteStorage,
        *,
        ttl_seconds: float,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._storage = storage
        self._ttl_seconds = ttl_seconds
        self._clock = clock

    def create_save_translation_action(
        self,
        *,
        client_id: str,
        conversation_id: str,
        tool_call_id: str,
        args: SaveTranslationArgs,
    ) -> PendingActionView:
        preview = build_translation_preview(args)
        direction_label = (
            "обычный → солёный"
            if preview.direction == "to_salty"
            else "солёный → обычный"
        )
        summary = (
            f"Сохранить перевод ({direction_label}): "
            f"«{_preview(preview.source_text)}» → «{_preview(preview.translated_text)}»"
        )
        canonical_arguments = args.model_dump()
        arguments_json = json.dumps(
            canonical_arguments,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        confirmation_id = secrets.token_urlsafe(32)
        token_hash = hash_confirmation_id(confirmation_id)
        now = float(self._clock())
        expires_at = now + self._ttl_seconds
        self._storage.create_pending_action(
            token_hash=token_hash,
            client_id=client_id,
            conversation_id=conversation_id,
            tool_name=CONFIRMATION_TOOL_NAME,
            arguments_json=arguments_json,
            summary=summary,
            tool_call_id=tool_call_id,
            now=now,
            expires_at=expires_at,
        )
        return PendingActionView(
            confirmation_id=confirmation_id,
            tool=CONFIRMATION_TOOL_NAME,
            arguments=canonical_arguments,
            summary=summary,
            expires_at=_iso_timestamp(expires_at),
        )

    def confirm(
        self,
        *,
        confirmation_id: str,
        client_id: str,
        approved: bool,
        conversation_id: str | None = None,
    ) -> ConfirmationResolution:
        token_hash = hash_confirmation_id(confirmation_id)
        now = float(self._clock())
        resolution = self._storage.resolve_pending_action(
            token_hash=token_hash,
            client_id=client_id,
            conversation_id=conversation_id,
            approved=approved,
            now=now,
            execute=self._execute_saved_action,
        )
        if resolution.kind == "not_found":
            raise ConfirmationNotFoundError()
        if resolution.kind == "expired":
            raise ConfirmationExpiredError()
        if resolution.kind == "already_processed":
            raise ConfirmationAlreadyUsedError()

        if (
            resolution.conversation_id is None
            or resolution.client_id is None
            or resolution.tool_name is None
            or resolution.arguments is None
            or resolution.tool_call_id is None
        ):
            raise StorageError()

        return ConfirmationResolution(
            decision="approved" if resolution.kind == "approved" else "rejected",
            conversation_id=resolution.conversation_id,
            client_id=resolution.client_id,
            tool_name=resolution.tool_name,
            arguments=resolution.arguments,
            tool_call_id=resolution.tool_call_id,
            result=resolution.result if resolution.kind == "approved" else None,
        )

    def _execute_saved_action(
        self,
        connection: sqlite3.Connection,
        tool_name: str,
        arguments: dict[str, Any],
        client_id: str,
        now: float,
    ) -> dict[str, Any]:
        if tool_name != CONFIRMATION_TOOL_NAME:
            raise StorageError()
        try:
            args = SaveTranslationArgs.model_validate(arguments)
        except ValidationError as exc:
            raise StorageError() from exc
        preview = build_translation_preview(args)
        return self._storage.insert_translation(
            connection,
            client_id=client_id,
            source_text=preview.source_text,
            translated_text=preview.translated_text,
            direction=preview.direction,
            created_at=_iso_timestamp(now),
        )
