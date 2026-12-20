"""Ограниченный agent loop SaltTalk с read-only и подтверждаемыми инструментами."""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from ..ai.base import (
    AINotConfiguredError,
    AIProviderError,
    ChatMessage,
    ToolCallingProvider,
)
from ..ai.routing import ProviderRoute, resolve_agent_route
from ..config import Settings
from ..monitoring.instrumentation import call_model_with_observability
from ..monitoring.service import TelemetryContext, TelemetryService
from ..schemas import AgentHistoryMessage
from ..storage import StorageError
from .executor import (
    MAX_TOOL_NAME_TRACE_CHARS,
    PreparedToolCall,
    ToolExecutor,
    ToolOutcome,
)
from .prompts import AGENT_SYSTEM_PROMPT
from .tools import SaveTranslationArgs, ToolRegistry
from .types import PendingActionView, ToolContext

AgentStatus = Literal[
    "completed",
    "requires_confirmation",
    "tool_call_limit",
    "model_turn_limit",
    "deadline_exceeded",
]

_LIMIT_MESSAGES: dict[AgentStatus, str] = {
    "requires_confirmation": "Действие требует подтверждения пользователя.",
    "tool_call_limit": "Достигнут лимит вызовов инструментов. Запрос остановлен.",
    "model_turn_limit": "Достигнут лимит обращений к модели. Запрос остановлен.",
    "deadline_exceeded": "Превышен общий срок выполнения запроса агента.",
}
_SOURCE_CITATION_RE = re.compile(r"\[([A-Za-z0-9_-]+#[A-Za-z0-9_-]+)\]")
_NO_CONFIRMED_SOURCES_MESSAGE = (
    "В базе знаний SaltTalk нет подтверждённых источников для этого ответа."
)


def _collect_confirmed_source_ids(traces: Sequence[AgentToolTrace]) -> set[str]:
    ids: set[str] = set()
    for trace in traces:
        if trace.tool != "search_knowledge" or trace.status != "ok":
            continue
        if not isinstance(trace.result, dict):
            continue
        results = trace.result.get("results")
        if not isinstance(results, list):
            continue
        for item in results:
            if isinstance(item, dict) and isinstance(item.get("id"), str):
                ids.add(item["id"])
    return ids


def _raise_if_cancelled() -> None:
    """Прерывает sync-шаги loop, если клиент уже отменил запрос."""
    task = asyncio.current_task()
    if task is not None and task.cancelling():
        raise asyncio.CancelledError()


def _sanitize_final_citations(
    content: str,
    traces: Sequence[AgentToolTrace],
) -> str:
    allowed = _collect_confirmed_source_ids(traces)

    def replace(match: re.Match[str]) -> str:
        return match.group(0) if match.group(1) in allowed else ""

    sanitized = _SOURCE_CITATION_RE.sub(replace, content)
    sanitized = re.sub(r"[ \t]{2,}", " ", sanitized).strip()
    return sanitized or _NO_CONFIRMED_SOURCES_MESSAGE


@dataclass(frozen=True)
class AgentToolTrace:
    call_id: str
    tool: str
    status: Literal["ok", "error", "pending_confirmation"]
    arguments: dict[str, Any]
    result: dict[str, Any] | None
    error: str | None


@dataclass(frozen=True)
class AgentRunOutcome:
    message: str
    status: AgentStatus
    tool_calls: tuple[AgentToolTrace, ...] = ()
    pending_action: PendingActionView | None = None
    model: str | None = None


class AgentRunner:
    """Исполняет один ход агента с жёсткими лимитами вызовов, ходов и времени."""

    def __init__(
        self,
        *,
        provider: ToolCallingProvider,
        registry: ToolRegistry,
        settings: Settings,
        telemetry: TelemetryService | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._provider = provider
        self._registry = registry
        self._settings = settings
        self._telemetry = telemetry
        self._clock = clock
        self._executor = ToolExecutor(
            registry,
            max_argument_chars=settings.agent_max_tool_argument_chars,
            max_result_chars=settings.agent_max_tool_result_chars,
        )

    async def run(
        self,
        message: str,
        history: Sequence[AgentHistoryMessage] = (),
        *,
        context: ToolContext | None = None,
        telemetry_context: TelemetryContext | None = None,
    ) -> AgentRunOutcome:
        messages = self.build_messages(message, history)
        return await self.run_messages(
            messages,
            context=context,
            telemetry_context=telemetry_context,
        )

    def build_messages(
        self,
        message: str,
        history: Sequence[AgentHistoryMessage] = (),
    ) -> list[ChatMessage]:
        return self._build_messages(message, history)

    def select_route(self, messages: Sequence[ChatMessage]) -> ProviderRoute:
        return resolve_agent_route(self._provider, messages, self._settings)

    def is_cacheable_outcome(self, outcome: AgentRunOutcome) -> bool:
        if outcome.status != "completed" or outcome.pending_action is not None:
            return False
        stateful_tools = {"get_translation_history", "count_translations"}
        for trace in outcome.tool_calls:
            spec = self._registry.get(trace.tool)
            if spec is None or not spec.read_only:
                return False
            if trace.tool in stateful_tools:
                return False
            if trace.status != "ok":
                return False
        return True

    async def run_messages(
        self,
        messages: list[ChatMessage],
        *,
        context: ToolContext | None = None,
        telemetry_context: TelemetryContext | None = None,
    ) -> AgentRunOutcome:
        """Продолжает рассуждение по переданному списку сообщений (мутирует его)."""
        resolved_context = context or ToolContext()
        deadline = self._clock() + self._settings.agent_deadline_seconds
        tool_definitions = self._registry.definitions()
        traces: list[AgentToolTrace] = []
        tool_calls_used = 0
        model_turns = 0
        last_model: str | None = None

        while True:
            _raise_if_cancelled()
            if model_turns >= self._settings.agent_max_model_turns:
                return self._limit_outcome("model_turn_limit", traces, model=last_model)
            remaining = deadline - self._clock()
            if remaining <= 0:
                return self._limit_outcome("deadline_exceeded", traces, model=last_model)

            model_turns += 1
            route = self.select_route(messages)
            last_model = route.model
            selected_provider = route.provider
            estimated_usage = selected_provider.estimate_request_usage(
                messages,
                tool_definitions,
            )

            async def _call_provider() -> Any:
                try:
                    return await selected_provider.complete_with_tools(
                        messages,
                        tool_definitions,
                        timeout_seconds=remaining,
                    )
                except (AINotConfiguredError, AIProviderError):
                    raise
                except Exception as exc:
                    raise AIProviderError("AI-провайдер вернул ошибку.") from exc

            completion = await call_model_with_observability(
                telemetry=self._telemetry,
                context=telemetry_context,
                settings=self._settings,
                provider_name=route.provider_name,
                model=route.model,
                is_mock=route.is_mock,
                operation=(
                    telemetry_context.operation
                    if telemetry_context is not None
                    else "agent_chat"
                ),
                call=_call_provider,
                usage_extractor=lambda result: result.usage,
                timeout_seconds=remaining,
                estimated_usage=estimated_usage,
            )

            _raise_if_cancelled()
            if self._clock() >= deadline:
                return self._limit_outcome("deadline_exceeded", traces, model=last_model)

            requested_calls = tuple(completion.tool_calls)
            if requested_calls:
                if tool_calls_used + len(requested_calls) > self._settings.agent_max_tool_calls:
                    return self._limit_outcome("tool_call_limit", traces, model=last_model)

                processed: list[
                    tuple[
                        PreparedToolCall,
                        ToolOutcome | None,
                        PendingActionView | None,
                    ]
                ] = []
                pending_view: PendingActionView | None = None
                deadline_hit = False

                def add_processed(
                    prepared_item: PreparedToolCall,
                    outcome_item: ToolOutcome | None,
                    pending_item: PendingActionView | None,
                    started_at: float,
                ) -> None:
                    duration = time.perf_counter() - started_at
                    if pending_item is not None:
                        tool_status = "pending_confirmation"
                        tool_error = None
                    elif outcome_item is not None and outcome_item.ok:
                        tool_status = "ok"
                        tool_error = None
                    else:
                        tool_status = "error"
                        tool_error = (
                            outcome_item.error_code
                            if outcome_item is not None and outcome_item.error_code
                            else "tool_execution_error"
                        )
                    if self._telemetry is not None:
                        self._telemetry.record_tool_call(
                            telemetry_context,
                            tool=prepared_item.call.name,
                            status=tool_status,
                            duration_seconds=duration,
                            error_code=tool_error,
                            error_stage=(
                                "tool_execution" if tool_status == "error" else None
                            ),
                        )
                    processed.append((prepared_item, outcome_item, pending_item))

                for call in requested_calls:
                    _raise_if_cancelled()
                    if self._clock() >= deadline:
                        deadline_hit = True
                        break
                    call_started = time.perf_counter()
                    prepared = self._executor.prepare(call)
                    if prepared.error is not None:
                        add_processed(prepared, prepared.error, None, call_started)
                        continue
                    spec = prepared.spec
                    if spec is None:
                        add_processed(
                            prepared,
                            ToolOutcome(
                                ok=False,
                                arguments=prepared.arguments,
                                error_code="unknown_tool",
                                error_message="Инструмент не зарегистрирован.",
                            ),
                            None,
                            call_started,
                        )
                        continue
                    if spec.read_only:
                        outcome = self._executor.execute_prepared(
                            prepared,
                            resolved_context,
                        )
                        add_processed(prepared, outcome, None, call_started)
                        continue

                    if not spec.requires_confirmation:
                        add_processed(
                            prepared,
                            ToolOutcome(
                                ok=False,
                                arguments=prepared.arguments,
                                error_code="tool_not_allowed",
                                error_message=(
                                    "Изменяющие инструменты на этом этапе не поддерживаются."
                                ),
                            ),
                            None,
                            call_started,
                        )
                        continue

                    if not resolved_context.client_id:
                        add_processed(
                            prepared,
                            ToolOutcome(
                                ok=False,
                                arguments=prepared.arguments,
                                error_code="client_id_required",
                                error_message="Для сохранения нужен client_id.",
                            ),
                            None,
                            call_started,
                        )
                        continue
                    if not resolved_context.conversation_id:
                        add_processed(
                            prepared,
                            ToolOutcome(
                                ok=False,
                                arguments=prepared.arguments,
                                error_code="conversation_id_required",
                                error_message="Для сохранения нужен conversation_id.",
                            ),
                            None,
                            call_started,
                        )
                        continue

                    pending_service = resolved_context.pending_service
                    if pending_service is None:
                        add_processed(
                            prepared,
                            ToolOutcome(
                                ok=False,
                                arguments=prepared.arguments,
                                error_code="confirmation_unavailable",
                                error_message="Подтверждение действий недоступно.",
                            ),
                            None,
                            call_started,
                        )
                        continue

                    validated = prepared.validated
                    if not isinstance(validated, SaveTranslationArgs):
                        add_processed(
                            prepared,
                            ToolOutcome(
                                ok=False,
                                arguments=prepared.arguments,
                                error_code="tool_not_allowed",
                                error_message="Изменяющий инструмент не поддерживается.",
                            ),
                            None,
                            call_started,
                        )
                        continue
                    _raise_if_cancelled()
                    try:
                        pending_view = pending_service.create_save_translation_action(
                            client_id=resolved_context.client_id,
                            conversation_id=resolved_context.conversation_id,
                            tool_call_id=call.id,
                            args=validated,
                        )
                    except StorageError:
                        add_processed(
                            prepared,
                            ToolOutcome(
                                ok=False,
                                arguments=prepared.arguments,
                                error_code="storage_error",
                                error_message="Ошибка хранилища.",
                            ),
                            None,
                            call_started,
                        )
                        continue
                    except Exception:
                        add_processed(
                            prepared,
                            ToolOutcome(
                                ok=False,
                                arguments=prepared.arguments,
                                error_code="tool_execution_error",
                                error_message="Ошибка выполнения инструмента.",
                            ),
                            None,
                            call_started,
                        )
                        continue
                    add_processed(prepared, None, pending_view, call_started)
                    break

                if processed:
                    messages.append(
                        ChatMessage(
                            role="assistant",
                            content=completion.content,
                            tool_calls=tuple(item[0].call for item in processed),
                        )
                    )
                for prepared, outcome, pending_action in processed:
                    call = prepared.call
                    tool_calls_used += 1
                    if pending_action is not None:
                        traces.append(
                            AgentToolTrace(
                                call_id=call.id[:MAX_TOOL_NAME_TRACE_CHARS],
                                tool=call.name[:MAX_TOOL_NAME_TRACE_CHARS],
                                status="pending_confirmation",
                                arguments=prepared.arguments,
                                result=None,
                                error=None,
                            )
                        )
                        return AgentRunOutcome(
                            message=_LIMIT_MESSAGES["requires_confirmation"],
                            status="requires_confirmation",
                            tool_calls=tuple(traces),
                            pending_action=pending_action,
                            model=last_model,
                        )
                    if outcome is None:
                        continue
                    payload = outcome.to_model_payload()
                    tool_content = json.dumps(
                        payload,
                        ensure_ascii=False,
                        separators=(",", ":"),
                    )
                    messages.append(
                        ChatMessage(
                            role="tool",
                            content=tool_content,
                            tool_call_id=call.id,
                        )
                    )
                    traces.append(
                        AgentToolTrace(
                            call_id=call.id[:MAX_TOOL_NAME_TRACE_CHARS],
                            tool=call.name[:MAX_TOOL_NAME_TRACE_CHARS],
                            status="ok" if outcome.ok else "error",
                            arguments=outcome.arguments,
                            result=outcome.data if outcome.ok else None,
                            error=None if outcome.ok else outcome.error_message,
                        )
                    )

                if deadline_hit:
                    return self._limit_outcome("deadline_exceeded", traces, model=last_model)
                continue

            _raise_if_cancelled()
            final_content = (completion.content or "").strip()
            if not final_content:
                raise AIProviderError("AI-провайдер вернул пустой ответ.")
            final_content = _sanitize_final_citations(final_content, traces)
            messages.append(ChatMessage(role="assistant", content=final_content))
            return AgentRunOutcome(
                message=final_content,
                status="completed",
                tool_calls=tuple(traces),
                model=last_model,
            )

    def _build_messages(
        self,
        message: str,
        history: Sequence[AgentHistoryMessage],
    ) -> list[ChatMessage]:
        messages = [ChatMessage(role="system", content=AGENT_SYSTEM_PROMPT)]
        max_count = self._settings.agent_max_history_messages
        max_chars = self._settings.agent_max_history_chars
        selected: list[AgentHistoryMessage] = []
        total_chars = 0
        for item in reversed(history):
            if len(selected) >= max_count:
                break
            if total_chars + len(item.content) > max_chars:
                break
            selected.append(item)
            total_chars += len(item.content)
        selected.reverse()
        for item in selected:
            messages.append(ChatMessage(role=item.role, content=item.content))
        messages.append(ChatMessage(role="user", content=message))
        return messages

    def _limit_outcome(
        self,
        status: AgentStatus,
        traces: list[AgentToolTrace],
        *,
        model: str | None = None,
    ) -> AgentRunOutcome:
        return AgentRunOutcome(
            message=_LIMIT_MESSAGES[status],
            status=status,
            tool_calls=tuple(traces),
            model=model,
        )
