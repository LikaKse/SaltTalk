"""Базовые типы AI-провайдеров SaltTalk."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal


@dataclass(frozen=True)
class ModelUsage:
    """Usage, фактически возвращённый AI-провайдером.

    Поля остаются None, если провайдер не вернул соответствующие данные.
    """

    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    source: str = "provider"


@dataclass(frozen=True)
class GeneratedIdea:
    """Результат работы провайдера до перевода на солёный язык."""

    plain_phrase: str
    explanation: str
    usage: ModelUsage | None = None


class AIProviderError(RuntimeError):
    """Провайдер не смог получить корректный ответ."""


class AIProviderTransientError(AIProviderError):
    """Временная ошибка провайдера: timeout, сеть, HTTP 429/5xx."""


class AIProviderTimeoutError(AIProviderTransientError):
    """Провайдер не ответил в пределах таймаута."""


class AIProviderPermanentError(AIProviderError):
    """Постоянная ошибка провайдера: валидация, 4xx, некорректный формат."""


class AINotConfiguredError(AIProviderError):
    """Провайдер выбран, но не настроен (например, нет API-ключа)."""


@dataclass(frozen=True)
class ToolDefinition:
    """Описание инструмента для передачи модели в формате JSON Schema."""

    name: str
    description: str
    parameters: dict[str, Any]


@dataclass(frozen=True)
class ToolCallRequest:
    """Вызов инструмента, выбранный моделью. Аргументы остаются сырой JSON-строкой."""

    id: str
    name: str
    arguments_json: str


ChatRole = Literal["system", "user", "assistant", "tool"]


@dataclass(frozen=True)
class ChatMessage:
    """Нормализованное сообщение для tool-calling протокола."""

    role: ChatRole
    content: str | None = None
    tool_calls: tuple[ToolCallRequest, ...] = ()
    tool_call_id: str | None = None


@dataclass(frozen=True)
class ToolCallingCompletion:
    """Ответ модели: либо финальный текст, либо запрошенные вызовы инструментов."""

    content: str | None
    tool_calls: tuple[ToolCallRequest, ...] = ()
    usage: ModelUsage | None = None


class ToolCallingProvider(ABC):
    """Провайдер, поддерживающий протокол вызова инструментов.

    Не наследует AIProvider, чтобы не менять существующий интерфейс ``generate``
    и не ломать провайдеры, которые умеют только генерировать фразы.
    """

    name: str
    model: str
    is_mock: bool

    @property
    def available(self) -> bool:
        return True

    @property
    def notice(self) -> str | None:
        return None

    @property
    def agent_notice(self) -> str | None:
        """Честное предупреждение именно для ответа агента."""
        return self.notice

    @abstractmethod
    async def complete_with_tools(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[ToolDefinition],
        *,
        timeout_seconds: float | None = None,
    ) -> ToolCallingCompletion:
        """Возвращает финальный ответ или вызовы инструментов с аргументами."""

    def estimate_request_usage(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[ToolDefinition],
    ) -> ModelUsage | None:
        """Ожидаемый usage для предварительного резерва бюджета, если он известен."""
        del messages, tools
        return None


class AIProvider(ABC):
    """Интерфейс провайдера. Реальный вызов модели возможен только на backend."""

    name: str
    model: str
    is_mock: bool

    @property
    def available(self) -> bool:
        return True

    @property
    def notice(self) -> str | None:
        return None

    @abstractmethod
    async def generate(self, prompt: str) -> GeneratedIdea:
        """Возвращает обычную фразу и объяснение её смысла."""

    def estimate_usage(self, prompt: str) -> ModelUsage | None:
        """Ожидаемый usage генерации для резерва бюджета, если он известен."""
        del prompt
        return None
