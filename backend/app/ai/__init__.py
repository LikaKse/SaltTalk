"""Выбор и сборка AI-провайдера SaltTalk."""

from __future__ import annotations

from ..config import Settings
from .base import (
    AINotConfiguredError,
    AIProvider,
    AIProviderError,
    ChatMessage,
    GeneratedIdea,
    ModelUsage,
    ToolCallingCompletion,
    ToolCallingProvider,
    ToolCallRequest,
    ToolDefinition,
)
from .mock import MOCK_AGENT_NOTICE, MOCK_NOTICE, MockAIProvider
from .openai_provider import OpenAIProvider

__all__ = [
    "AINotConfiguredError",
    "AIProvider",
    "AIProviderError",
    "ChatMessage",
    "GeneratedIdea",
    "MOCK_AGENT_NOTICE",
    "MOCK_NOTICE",
    "MockAIProvider",
    "ModelUsage",
    "OpenAIProvider",
    "ToolCallingCompletion",
    "ToolCallingProvider",
    "ToolCallRequest",
    "ToolDefinition",
    "build_provider",
    "build_tool_calling_provider",
]


def build_provider(settings: Settings) -> AIProvider:
    """Создаёт провайдера по настройкам.

    ``auto`` выбирает реальный OpenAI-совместимый провайдер только при наличии
    ``OPENAI_API_KEY``; без ключа честно используется mock. Явный
    ``AI_PROVIDER=openai`` без ключа не подменяется mock: endpoint вернёт 503.
    """
    requested = settings.ai_provider
    if requested == "auto":
        resolved = "openai" if settings.openai_api_key else "mock"
    elif requested in {"mock", "openai"}:
        resolved = requested
    else:
        raise ValueError(f"Неизвестный AI-провайдер: {requested!r}")

    if resolved == "mock":
        return MockAIProvider()

    return OpenAIProvider(
        api_key=settings.openai_api_key,
        model=settings.openai_model,
        base_url=settings.openai_base_url,
        timeout_seconds=settings.ai_timeout_seconds,
    )


def build_tool_calling_provider(settings: Settings) -> ToolCallingProvider:
    """Создаёт провайдера с поддержкой tool calling по тем же настройкам."""
    provider = build_provider(settings)
    if not isinstance(provider, ToolCallingProvider):
        raise RuntimeError("Провайдер не поддерживает tool calling.")
    return provider
