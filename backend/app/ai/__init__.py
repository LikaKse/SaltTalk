"""Выбор и сборка AI-провайдера SaltTalk."""

from __future__ import annotations

from ..config import Settings
from .base import (
    AINotConfiguredError,
    AIProvider,
    AIProviderError,
    AIProviderPermanentError,
    AIProviderTimeoutError,
    AIProviderTransientError,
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
from .routing import (
    ProviderRoute,
    RoutingProvider,
    classify_agent_route,
    classify_generate_route,
    resolve_agent_route,
    resolve_generate_route,
)

__all__ = [
    "AINotConfiguredError",
    "AIProvider",
    "AIProviderError",
    "AIProviderPermanentError",
    "AIProviderTimeoutError",
    "AIProviderTransientError",
    "ChatMessage",
    "GeneratedIdea",
    "MOCK_AGENT_NOTICE",
    "MOCK_NOTICE",
    "MockAIProvider",
    "ModelUsage",
    "OpenAIProvider",
    "ProviderRoute",
    "RoutingProvider",
    "ToolCallingCompletion",
    "ToolCallingProvider",
    "ToolCallRequest",
    "ToolDefinition",
    "build_provider",
    "build_tool_calling_provider",
    "classify_agent_route",
    "classify_generate_route",
    "resolve_agent_route",
    "resolve_generate_route",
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
        simple_model = settings.ai_simple_model or "mock-salt-v1"
        complex_model = settings.ai_complex_model or "mock-salt-v1"
        if not settings.ai_routing_enabled or simple_model == complex_model:
            return MockAIProvider(model=complex_model)
        return RoutingProvider(
            simple_provider=MockAIProvider(model=simple_model),
            complex_provider=MockAIProvider(model=complex_model),
        )

    simple_model = settings.ai_simple_model or settings.openai_model
    complex_model = settings.ai_complex_model or settings.openai_model
    if not settings.ai_routing_enabled or simple_model == complex_model:
        return OpenAIProvider(
            api_key=settings.openai_api_key,
            model=complex_model,
            base_url=settings.openai_base_url,
            timeout_seconds=settings.ai_timeout_seconds,
        )
    return RoutingProvider(
        simple_provider=OpenAIProvider(
            api_key=settings.openai_api_key,
            model=simple_model,
            base_url=settings.openai_base_url,
            timeout_seconds=settings.ai_timeout_seconds,
        ),
        complex_provider=OpenAIProvider(
            api_key=settings.openai_api_key,
            model=complex_model,
            base_url=settings.openai_base_url,
            timeout_seconds=settings.ai_timeout_seconds,
        ),
    )


def build_tool_calling_provider(settings: Settings) -> ToolCallingProvider:
    """Создаёт провайдера с поддержкой tool calling по тем же настройкам."""
    provider = build_provider(settings)
    if not isinstance(provider, ToolCallingProvider):
        raise RuntimeError("Провайдер не поддерживает tool calling.")
    return provider
