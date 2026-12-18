"""Оркестрация чата агента, диалогов и подтверждений SaltTalk."""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from ..ai.base import (
    AINotConfiguredError,
    AIProviderError,
    ChatMessage,
    ToolCallRequest,
)
from ..config import Settings
from ..monitoring.service import TelemetryContext, TelemetryService
from ..schemas import AgentHistoryMessage
from ..storage import SQLiteStorage, StorageError
from .confirmations import (
    ConfirmationAlreadyUsedError,
    ConfirmationExpiredError,
    ConfirmationNotFoundError,
    ConfirmationResolution,
    PendingActionService,
)
from .loop import AgentRunOutcome, AgentRunner, AgentStatus, AgentToolTrace
from .types import PendingActionView, ToolContext

MAX_STORED_MESSAGES = 100
_VALID_ROLES = frozenset({"system", "user", "assistant", "tool"})


class AgentConversationNotFoundError(Exception):
    """Диалог не найден или принадлежит другому client_id."""


class AgentConversationPendingError(Exception):
    """В диалоге есть незавершённый вызов инструмента / pending confirmation."""


class AgentContinuationError(Exception):
    """Действие подтверждено, но продолжить диалог через AI-провайдера не удалось."""

    def __init__(self, detail: str, *, http_status: int) -> None:
        super().__init__(detail)
        self.detail = detail
        self.http_status = http_status


def _has_unresolved_tool_calls(messages: Sequence[ChatMessage]) -> bool:
    """Проверяет, что у каждого assistant tool_calls есть role=tool ответы."""
    pending_ids: set[str] = set()
    for message in messages:
        if message.role == "assistant":
            if pending_ids:
                return True
            pending_ids = {call.id for call in message.tool_calls}
        elif message.role == "tool":
            if pending_ids and message.tool_call_id in pending_ids:
                pending_ids.remove(message.tool_call_id)
        elif pending_ids:
            return True
    return bool(pending_ids)


@dataclass(frozen=True)
class AgentTurnResult:
    message: str
    status: AgentStatus
    tool_calls: tuple[AgentToolTrace, ...]
    pending_action: PendingActionView | None
    client_id: str | None
    conversation_id: str | None


def serialize_messages(messages: Sequence[ChatMessage]) -> str:
    payload = [
        {
            "role": message.role,
            "content": message.content,
            "tool_calls": [
                {
                    "id": call.id,
                    "name": call.name,
                    "arguments_json": call.arguments_json,
                }
                for call in message.tool_calls
            ],
            "tool_call_id": message.tool_call_id,
        }
        for message in messages
    ]
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def deserialize_messages(raw: str) -> list[ChatMessage]:
    try:
        parsed = json.loads(raw)
        if not isinstance(parsed, list):
            raise StorageError()
        messages: list[ChatMessage] = []
        for item in parsed:
            if not isinstance(item, dict):
                raise StorageError()
            role = item.get("role")
            content = item.get("content")
            tool_call_id = item.get("tool_call_id")
            raw_calls = item.get("tool_calls", [])
            if role not in _VALID_ROLES:
                raise StorageError()
            if content is not None and not isinstance(content, str):
                raise StorageError()
            if tool_call_id is not None and not isinstance(tool_call_id, str):
                raise StorageError()
            if not isinstance(raw_calls, list):
                raise StorageError()
            calls: list[ToolCallRequest] = []
            for call in raw_calls:
                if not isinstance(call, dict):
                    raise StorageError()
                call_id = call.get("id")
                name = call.get("name")
                arguments_json = call.get("arguments_json")
                if not all(isinstance(value, str) for value in (call_id, name, arguments_json)):
                    raise StorageError()
                calls.append(
                    ToolCallRequest(
                        id=call_id,
                        name=name,
                        arguments_json=arguments_json,
                    )
                )
            messages.append(
                ChatMessage(
                    role=role,
                    content=content,
                    tool_calls=tuple(calls),
                    tool_call_id=tool_call_id,
                )
            )
        return messages
    except StorageError:
        raise
    except (ValueError, TypeError) as exc:
        raise StorageError() from exc


def _bounded_messages_for_storage(messages: Sequence[ChatMessage]) -> list[ChatMessage]:
    if len(messages) <= MAX_STORED_MESSAGES:
        return list(messages)
    first = messages[0]
    if first.role == "system":
        return [first] + list(messages[-(MAX_STORED_MESSAGES - 1) :])
    return list(messages[-MAX_STORED_MESSAGES:])


class AgentService:
    def __init__(
        self,
        *,
        runner: AgentRunner,
        storage: SQLiteStorage,
        pending_service: PendingActionService,
        settings: Settings,
        telemetry: TelemetryService | None = None,
        clock: Any = time.time,
    ) -> None:
        self._runner = runner
        self._storage = storage
        self._pending_service = pending_service
        self._settings = settings
        self._telemetry = telemetry
        self._clock = clock

    async def chat(
        self,
        *,
        message: str,
        history: Sequence[AgentHistoryMessage] = (),
        client_id: str | None = None,
        conversation_id: str | None = None,
        telemetry_context: TelemetryContext | None = None,
    ) -> AgentTurnResult:
        if conversation_id is not None and client_id is None:
            raise ValueError("client_id обязателен при передаче conversation_id")

        resolved_client_id = client_id
        resolved_conversation_id = conversation_id
        persist_conversation = False

        if resolved_client_id is not None:
            now = float(self._clock())
            if resolved_conversation_id is None:
                resolved_conversation_id = f"conv_{uuid.uuid4().hex}"
            owned = self._storage.ensure_conversation(
                resolved_conversation_id,
                resolved_client_id,
                now,
            )
            if not owned:
                raise AgentConversationNotFoundError()
            existing = self._storage.get_conversation(
                resolved_conversation_id,
                resolved_client_id,
            )
            persist_conversation = True
            stored_messages = existing["messages_json"] if existing else "[]"
            if stored_messages and stored_messages != "[]":
                messages = deserialize_messages(stored_messages)
                if _has_unresolved_tool_calls(messages):
                    raise AgentConversationPendingError()
                messages.append(ChatMessage(role="user", content=message))
            else:
                messages = self._runner.build_messages(message, history)
        else:
            messages = self._runner.build_messages(message, history)

        context = ToolContext(
            client_id=resolved_client_id,
            conversation_id=resolved_conversation_id if persist_conversation else None,
            pending_service=self._pending_service,
        )
        outcome = await self._runner.run_messages(
            messages,
            context=context,
            telemetry_context=telemetry_context,
        )

        if persist_conversation and resolved_client_id and resolved_conversation_id:
            self._storage.save_conversation_messages(
                resolved_conversation_id,
                resolved_client_id,
                serialize_messages(_bounded_messages_for_storage(messages)),
                float(self._clock()),
            )

        return self._result_from_outcome(
            outcome,
            client_id=resolved_client_id,
            conversation_id=resolved_conversation_id if persist_conversation else None,
            leading_traces=(),
        )

    async def confirm(
        self,
        *,
        confirmation_id: str,
        client_id: str,
        approved: bool,
        conversation_id: str | None = None,
        telemetry_context: TelemetryContext | None = None,
    ) -> AgentTurnResult:
        operation = (
            telemetry_context.operation
            if telemetry_context is not None
            else "agent_confirm"
        )
        started = time.perf_counter()
        try:
            resolution = self._pending_service.confirm(
                confirmation_id=confirmation_id,
                client_id=client_id,
                approved=approved,
                conversation_id=conversation_id,
            )
        except ConfirmationNotFoundError as exc:
            if self._telemetry is not None:
                self._telemetry.record_error(
                    telemetry_context,
                    stage="confirmation",
                    error_type="confirmation_not_found",
                    operation=operation,
                )
            raise
        except ConfirmationExpiredError as exc:
            if self._telemetry is not None:
                self._telemetry.record_error(
                    telemetry_context,
                    stage="confirmation",
                    error_type="confirmation_expired",
                    operation=operation,
                )
            raise
        except ConfirmationAlreadyUsedError as exc:
            if self._telemetry is not None:
                self._telemetry.record_error(
                    telemetry_context,
                    stage="confirmation",
                    error_type="confirmation_already_used",
                    operation=operation,
                )
            raise
        except StorageError as exc:
            duration = time.perf_counter() - started
            if self._telemetry is not None:
                self._telemetry.record_tool_call(
                    telemetry_context,
                    tool="save_translation",
                    status="error",
                    duration_seconds=duration,
                    error_code="storage_error",
                    error_stage="tool_execution",
                )
                self._telemetry.record_error(
                    telemetry_context,
                    stage="storage",
                    error_type="storage_error",
                    operation=operation,
                )
            raise exc
        confirm_duration = time.perf_counter() - started
        if (
            resolution.decision == "approved"
            and self._telemetry is not None
            and telemetry_context is not None
        ):
            self._telemetry.record_tool_call(
                telemetry_context,
                tool="save_translation",
                status="ok",
                duration_seconds=confirm_duration,
            )
        conversation = self._storage.get_conversation(
            resolution.conversation_id,
            resolution.client_id,
        )
        if conversation is None:
            raise StorageError()
        messages = deserialize_messages(conversation["messages_json"])
        matching_call = any(
            message.role == "assistant"
            and any(call.id == resolution.tool_call_id for call in message.tool_calls)
            for message in messages
        )
        if not matching_call:
            raise StorageError()

        if resolution.decision == "approved":
            tool_payload: dict[str, Any] = {
                "ok": True,
                "data": resolution.result,
            }
            resolved_trace = self._resolved_trace(
                resolution,
                status="ok",
                result=resolution.result,
                error=None,
            )
        else:
            tool_payload = {
                "ok": False,
                "error": {
                    "code": "confirmation_rejected",
                    "message": "Пользователь отклонил действие.",
                },
            }
            resolved_trace = self._resolved_trace(
                resolution,
                status="error",
                result=None,
                error="Действие отклонено пользователем.",
            )

        messages.append(
            ChatMessage(
                role="tool",
                content=json.dumps(
                    tool_payload,
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
                tool_call_id=resolution.tool_call_id,
            )
        )
        # Сначала фиксируем фактический результат действия в истории диалога,
        # чтобы он сохранился независимо от последующего ответа AI-модели.
        self._storage.save_conversation_messages(
            resolution.conversation_id,
            resolution.client_id,
            serialize_messages(_bounded_messages_for_storage(messages)),
            float(self._clock()),
        )
        context = ToolContext(
            client_id=resolution.client_id,
            conversation_id=resolution.conversation_id,
            pending_service=self._pending_service,
        )
        action_label = (
            "Перевод сохранён"
            if resolution.decision == "approved"
            else "Действие отклонено"
        )
        try:
            outcome = await self._runner.run_messages(
                messages,
                context=context,
                telemetry_context=telemetry_context,
            )
        except AINotConfiguredError as exc:
            raise AgentContinuationError(
                f"{action_label}, но продолжить диалог не удалось: {exc}",
                http_status=503,
            ) from exc
        except AIProviderError as exc:
            raise AgentContinuationError(
                f"{action_label}, но продолжить диалог не удалось: {exc}",
                http_status=502,
            ) from exc
        self._storage.save_conversation_messages(
            resolution.conversation_id,
            resolution.client_id,
            serialize_messages(_bounded_messages_for_storage(messages)),
            float(self._clock()),
        )
        return self._result_from_outcome(
            outcome,
            client_id=resolution.client_id,
            conversation_id=resolution.conversation_id,
            leading_traces=(resolved_trace,),
        )

    @staticmethod
    def _resolved_trace(
        resolution: ConfirmationResolution,
        *,
        status: str,
        result: dict[str, Any] | None,
        error: str | None,
    ) -> AgentToolTrace:
        return AgentToolTrace(
            call_id=resolution.tool_call_id,
            tool=resolution.tool_name,
            status="ok" if status == "ok" else "error",  # type: ignore[arg-type]
            arguments=resolution.arguments,
            result=result,
            error=error,
        )

    @staticmethod
    def _result_from_outcome(
        outcome: AgentRunOutcome,
        *,
        client_id: str | None,
        conversation_id: str | None,
        leading_traces: Sequence[AgentToolTrace],
    ) -> AgentTurnResult:
        return AgentTurnResult(
            message=outcome.message,
            status=outcome.status,
            tool_calls=tuple(leading_traces) + outcome.tool_calls,
            pending_action=outcome.pending_action,
            client_id=client_id,
            conversation_id=conversation_id,
        )
