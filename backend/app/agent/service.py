"""Оркестрация чата агента, диалогов и подтверждений SaltTalk."""

from __future__ import annotations

import hashlib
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
from ..agent.prompts import AGENT_PROMPT_VERSION, AGENT_SYSTEM_PROMPT
from ..config import Settings
from ..monitoring.service import TelemetryContext, TelemetryService
from ..reliability import (
    BudgetExceededError,
    ConcurrencyLimiter,
    QueueRejectedError,
    ResponseCache,
    build_cache_key,
)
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
    model: str | None = None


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


def _message_chars(message: ChatMessage) -> int:
    total = len(message.content or "")
    for call in message.tool_calls:
        total += len(call.name) + len(call.arguments_json)
    return total


def _select_recent_history(
    messages: list[ChatMessage],
    *,
    max_messages: int,
    max_chars: int,
) -> list[ChatMessage]:
    """Оставляет для модели только недавние завершённые реплики в пределах лимитов."""
    if not messages or max_messages <= 0 or max_chars <= 0:
        return []
    starts = [index for index, item in enumerate(messages) if item.role == "user"]
    if not starts:
        starts = [0]
    chosen = messages[starts[-1] :]
    for index in reversed(starts[:-1]):
        candidate = messages[index:]
        if len(candidate) > max_messages:
            break
        if sum(_message_chars(item) for item in candidate) > max_chars:
            break
        chosen = candidate
    return chosen


def _serialize_cached_outcome(outcome: AgentRunOutcome) -> dict[str, Any]:
    return {
        "message": outcome.message,
        "status": outcome.status,
        "model": outcome.model,
        "tool_calls": [
            {
                "call_id": trace.call_id,
                "tool": trace.tool,
                "status": trace.status,
                "arguments": trace.arguments,
                "result": trace.result,
                "error": trace.error,
            }
            for trace in outcome.tool_calls
        ],
    }


def _outcome_from_cache(payload: dict[str, Any]) -> AgentRunOutcome | None:
    message = payload.get("message")
    status = payload.get("status")
    raw_calls = payload.get("tool_calls")
    model = payload.get("model")
    if status != "completed" or not isinstance(message, str) or not isinstance(raw_calls, list):
        return None
    if model is not None and not isinstance(model, str):
        return None
    traces: list[AgentToolTrace] = []
    for item in raw_calls:
        if not isinstance(item, dict):
            return None
        call_id = item.get("call_id")
        tool = item.get("tool")
        tool_status = item.get("status")
        arguments = item.get("arguments")
        result = item.get("result")
        error = item.get("error")
        if (
            not isinstance(call_id, str)
            or not isinstance(tool, str)
            or tool_status not in {"ok", "error", "pending_confirmation"}
            or not isinstance(arguments, dict)
            or (result is not None and not isinstance(result, dict))
            or (error is not None and not isinstance(error, str))
        ):
            return None
        traces.append(
            AgentToolTrace(
                call_id=call_id,
                tool=tool,
                status=tool_status,  # type: ignore[arg-type]
                arguments=arguments,
                result=result,
                error=error,
            )
        )
    return AgentRunOutcome(
        message=message,
        status="completed",
        tool_calls=tuple(traces),
        pending_action=None,
        model=model,
    )


class AgentService:
    def __init__(
        self,
        *,
        runner: AgentRunner,
        storage: SQLiteStorage,
        pending_service: PendingActionService,
        settings: Settings,
        telemetry: TelemetryService | None = None,
        cache: ResponseCache | None = None,
        concurrency: ConcurrencyLimiter | None = None,
        clock: Any = time.time,
    ) -> None:
        self._runner = runner
        self._storage = storage
        self._pending_service = pending_service
        self._settings = settings
        self._telemetry = telemetry
        self._cache = cache
        self._concurrency = concurrency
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
                stored = deserialize_messages(stored_messages)
                if _has_unresolved_tool_calls(stored):
                    raise AgentConversationPendingError()
                while stored and stored[0].role == "system":
                    stored = stored[1:]
                trimmed = _select_recent_history(
                    stored,
                    max_messages=self._settings.agent_max_history_messages,
                    max_chars=self._settings.agent_max_history_chars,
                )
                messages = [
                    ChatMessage(role="system", content=AGENT_SYSTEM_PROMPT),
                    *trimmed,
                    ChatMessage(role="user", content=message),
                ]
            else:
                messages = self._runner.build_messages(message, history)
        else:
            messages = self._runner.build_messages(message, history)

        route = self._runner.select_route(messages)
        cache_key: str | None = None
        cache_enabled = self._cache is not None and self._cache.enabled
        if cache_enabled and self._cache is not None:
            history_for_key = [
                (item.role, item.content or "")
                for item in messages[1:-1]
            ]
            scope_raw = resolved_client_id or "anonymous"
            scope = "client:" + hashlib.sha256(scope_raw.encode("utf-8")).hexdigest()[:24]
            cache_key = build_cache_key(
                kind="agent_chat",
                request=message,
                history=history_for_key,
                provider=route.provider_name,
                model=route.model,
                generation_params={"temperature": 0.2},
                prompt_version=AGENT_PROMPT_VERSION,
                scope=scope,
            )
            cached = self._cache.get(cache_key)
            cached_outcome = _outcome_from_cache(cached) if cached is not None else None
            if cached_outcome is not None:
                if self._telemetry is not None:
                    self._telemetry.record_cache_hit("agent_chat")
                if persist_conversation and resolved_client_id and resolved_conversation_id:
                    messages.append(
                        ChatMessage(role="assistant", content=cached_outcome.message)
                    )
                    self._storage.save_conversation_messages(
                        resolved_conversation_id,
                        resolved_client_id,
                        serialize_messages(_bounded_messages_for_storage(messages)),
                        float(self._clock()),
                    )
                return self._result_from_outcome(
                    cached_outcome,
                    client_id=resolved_client_id,
                    conversation_id=resolved_conversation_id if persist_conversation else None,
                    leading_traces=(),
                )
            if self._telemetry is not None:
                self._telemetry.record_cache_miss("agent_chat")

        context = ToolContext(
            client_id=resolved_client_id,
            conversation_id=resolved_conversation_id if persist_conversation else None,
            pending_service=self._pending_service,
        )
        if self._concurrency is not None:
            async with self._concurrency.slot():
                outcome = await self._runner.run_messages(
                    messages,
                    context=context,
                    telemetry_context=telemetry_context,
                )
        else:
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
        if (
            cache_key is not None
            and self._cache is not None
            and self._runner.is_cacheable_outcome(outcome)
        ):
            self._cache.set(cache_key, _serialize_cached_outcome(outcome))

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
            if self._concurrency is not None:
                async with self._concurrency.slot():
                    outcome = await self._runner.run_messages(
                        messages,
                        context=context,
                        telemetry_context=telemetry_context,
                    )
            else:
                outcome = await self._runner.run_messages(
                    messages,
                    context=context,
                    telemetry_context=telemetry_context,
                )
        except BudgetExceededError as exc:
            raise AgentContinuationError(
                f"{action_label}, но продолжить диалог не удалось: {exc}",
                http_status=429,
            ) from exc
        except QueueRejectedError as exc:
            raise AgentContinuationError(
                f"{action_label}, но продолжить диалог не удалось: {exc}",
                http_status=503,
            ) from exc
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
            model=outcome.model,
        )
