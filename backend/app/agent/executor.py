"""Безопасное исполнение инструментов из ответа модели."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ValidationError

from ..ai.base import ToolCallRequest
from ..rag import RetrievalError
from ..storage import StorageError
from .tools import MissingClientIdError, ToolRegistry, ToolSpec
from .types import ToolContext

MAX_TOOL_NAME_TRACE_CHARS = 128


@dataclass(frozen=True)
class ToolOutcome:
    ok: bool
    arguments: dict[str, Any] = field(default_factory=dict)
    data: dict[str, Any] | None = None
    error_code: str | None = None
    error_message: str | None = None

    def to_model_payload(self) -> dict[str, Any]:
        if self.ok:
            return {"ok": True, "data": self.data}
        return {
            "ok": False,
            "error": {
                "code": self.error_code or "tool_error",
                "message": self.error_message or "Ошибка инструмента.",
            },
        }


@dataclass(frozen=True)
class PreparedToolCall:
    call: ToolCallRequest
    spec: ToolSpec | None = None
    validated: BaseModel | None = None
    arguments: dict[str, Any] = field(default_factory=dict)
    error: ToolOutcome | None = None


def _validation_error_message(exc: ValidationError) -> str:
    parts: list[str] = []
    for error in exc.errors()[:5]:
        location = ".".join(str(item) for item in error.get("loc", ()))
        message = str(error.get("msg", "некорректное значение"))
        parts.append(f"{location}: {message}" if location else message)
    return "Некорректные аргументы инструмента: " + "; ".join(parts)


class ToolExecutor:
    def __init__(
        self,
        registry: ToolRegistry,
        *,
        max_argument_chars: int,
        max_result_chars: int,
    ) -> None:
        self._registry = registry
        self._max_argument_chars = max_argument_chars
        self._max_result_chars = max_result_chars

    def prepare(self, call: ToolCallRequest) -> PreparedToolCall:
        """Проверяет имя инструмента и валидирует аргументы, ничего не исполняя."""
        if len(call.arguments_json) > self._max_argument_chars:
            return PreparedToolCall(
                call=call,
                error=self._error(
                    "arguments_too_large",
                    "Аргументы инструмента превышают допустимый размер.",
                ),
            )

        try:
            parsed = json.loads(call.arguments_json)
        except (ValueError, TypeError):
            return PreparedToolCall(
                call=call,
                error=self._error(
                    "invalid_arguments_json",
                    "Аргументы инструмента должны быть корректным JSON.",
                ),
            )
        if not isinstance(parsed, dict):
            return PreparedToolCall(
                call=call,
                error=self._error(
                    "invalid_arguments",
                    "Аргументы инструмента должны быть JSON-объектом.",
                ),
            )

        spec = self._registry.get(call.name)
        if spec is None:
            return PreparedToolCall(
                call=call,
                error=self._error("unknown_tool", "Инструмент не зарегистрирован."),
            )

        try:
            validated = spec.args_model.model_validate(parsed)
        except ValidationError as exc:
            return PreparedToolCall(
                call=call,
                spec=spec,
                error=self._error("invalid_arguments", _validation_error_message(exc)),
            )

        return PreparedToolCall(
            call=call,
            spec=spec,
            validated=validated,
            arguments=validated.model_dump(),
        )

    def execute_prepared(
        self,
        prepared: PreparedToolCall,
        context: ToolContext | None = None,
    ) -> ToolOutcome:
        if prepared.error is not None:
            return prepared.error
        spec = prepared.spec
        validated = prepared.validated
        if spec is None or validated is None:
            return self._error("unknown_tool", "Инструмент не зарегистрирован.")
        if not spec.read_only:
            return ToolOutcome(
                ok=False,
                arguments=prepared.arguments,
                error_code="tool_not_allowed",
                error_message="Прямое исполнение изменяющего инструмента запрещено.",
            )

        resolved_context = context or ToolContext()
        try:
            if spec.context_handler is not None:
                raw_result = spec.context_handler(validated, resolved_context)
            else:
                raw_result = spec.handler(validated)
            if not isinstance(raw_result, Mapping):
                raise TypeError("Обработчик вернул не словарь.")
            data = dict(raw_result)
            envelope = json.dumps(
                {"ok": True, "data": data},
                ensure_ascii=False,
                separators=(",", ":"),
            )
        except MissingClientIdError:
            return ToolOutcome(
                ok=False,
                arguments=prepared.arguments,
                error_code="client_id_required",
                error_message="Для этой операции нужен client_id.",
            )
        except StorageError:
            return ToolOutcome(
                ok=False,
                arguments=prepared.arguments,
                error_code="storage_error",
                error_message="Ошибка хранилища.",
            )
        except RetrievalError:
            return ToolOutcome(
                ok=False,
                arguments=prepared.arguments,
                error_code="retrieval_error",
                error_message="Ошибка поиска по базе знаний.",
            )
        except Exception:
            # Наружу не отдаём текст исключения: он может содержать внутренние детали.
            return ToolOutcome(
                ok=False,
                arguments=prepared.arguments,
                error_code="tool_execution_error",
                error_message="Ошибка выполнения инструмента.",
            )

        if len(envelope) > self._max_result_chars:
            return ToolOutcome(
                ok=False,
                arguments=prepared.arguments,
                error_code="result_too_large",
                error_message="Результат инструмента превышает допустимый размер.",
            )

        return ToolOutcome(ok=True, arguments=prepared.arguments, data=data)

    def execute(
        self,
        call: ToolCallRequest,
        context: ToolContext | None = None,
    ) -> ToolOutcome:
        prepared = self.prepare(call)
        if prepared.error is not None:
            return prepared.error
        return self.execute_prepared(prepared, context)

    @staticmethod
    def _error(code: str, message: str) -> ToolOutcome:
        return ToolOutcome(ok=False, error_code=code, error_message=message)
