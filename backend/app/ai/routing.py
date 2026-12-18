"""Маршрутизация простых и сложных AI-сценариев на разные модели."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from ..config import Settings
from .base import AIProvider, ChatMessage, ToolCallingProvider

RouteTier = Literal["simple", "complex"]


@dataclass(frozen=True)
class ProviderRoute:
    tier: str
    provider: Any
    provider_name: str
    model: str
    is_mock: bool


_COMPLEX_AGENT_KEYWORDS = (
    "правил",
    "алгоритм",
    "база знаний",
    "rag",
    "истори",
    "сохран",
    "подтверд",
    "мониторинг",
    "метрик",
    "стоимост",
    "токен",
    "ошиб",
    "повтор",
    "сравн",
    "изменил",
    "инструмент",
    "наблюдател",
    "observer",
    "объясни",
    "почему",
    "расскажи",
    "как работает",
    "как устроен",
    "что умеет",
    "сколько сохран",
)


def _normalize(text: str | None) -> str:
    return " ".join((text or "").lower().replace("ё", "е").split())


def _last_user_text(messages: Sequence[ChatMessage]) -> str:
    for message in reversed(messages):
        if message.role == "user":
            return message.content or ""
    return ""


def classify_agent_route(messages: Sequence[ChatMessage]) -> RouteTier:
    """Простой короткий перевод/приветствие -> simple, остальное -> complex."""
    text = _normalize(_last_user_text(messages))
    if not text:
        return "simple"
    if len(text) > 220:
        return "complex"
    if any(keyword in text for keyword in _COMPLEX_AGENT_KEYWORDS):
        return "complex"
    non_system = [message for message in messages if message.role != "system"]
    if len(non_system) > 3:
        return "complex"
    simple_markers = (
        "переведи",
        "перевести",
        "декодируй",
        "расшифруй",
        "посоли",
        "привет",
        "здравствуй",
        "спасибо",
    )
    if any(marker in text for marker in simple_markers):
        return "simple"
    return "complex"


def classify_generate_route(prompt: str) -> RouteTier:
    text = _normalize(prompt)
    if len(text) <= 120 and not any(keyword in text for keyword in _COMPLEX_AGENT_KEYWORDS):
        return "simple"
    return "complex"


class RoutingProvider(AIProvider, ToolCallingProvider):
    """Провайдер, выбирающий simple/complex модель по сценарию запроса."""

    name: str
    is_mock: bool

    def __init__(
        self,
        *,
        simple_provider: Any,
        complex_provider: Any,
    ) -> None:
        self._simple = simple_provider
        self._complex = complex_provider
        self.name = complex_provider.name
        self.model = complex_provider.model
        self.is_mock = bool(complex_provider.is_mock)

    @property
    def available(self) -> bool:
        return bool(self._complex.available)

    @property
    def notice(self) -> str | None:
        return self._complex.notice

    @property
    def agent_notice(self) -> str | None:
        return getattr(self._complex, "agent_notice", self._complex.notice)

    def select_generate_route(self, prompt: str) -> ProviderRoute:
        tier = classify_generate_route(prompt)
        provider = self._simple if tier == "simple" else self._complex
        return ProviderRoute(
            tier=tier,
            provider=provider,
            provider_name=provider.name,
            model=provider.model,
            is_mock=bool(provider.is_mock),
        )

    def select_agent_route(self, messages: Sequence[ChatMessage]) -> ProviderRoute:
        tier = classify_agent_route(messages)
        provider = self._simple if tier == "simple" else self._complex
        return ProviderRoute(
            tier=tier,
            provider=provider,
            provider_name=provider.name,
            model=provider.model,
            is_mock=bool(provider.is_mock),
        )

    def estimate_usage(self, prompt: str) -> Any:
        route = self.select_generate_route(prompt)
        return route.provider.estimate_usage(prompt)

    def estimate_request_usage(self, messages: Sequence[ChatMessage], tools: Sequence[Any]) -> Any:
        route = self.select_agent_route(messages)
        return route.provider.estimate_request_usage(messages, tools)

    async def generate(self, prompt: str) -> Any:
        route = self.select_generate_route(prompt)
        return await route.provider.generate(prompt)

    async def complete_with_tools(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[Any],
        *,
        timeout_seconds: float | None = None,
    ) -> Any:
        route = self.select_agent_route(messages)
        return await route.provider.complete_with_tools(
            messages,
            tools,
            timeout_seconds=timeout_seconds,
        )


def resolve_generate_route(
    provider: Any,
    prompt: str,
    settings: Settings,
) -> ProviderRoute:
    del settings
    if isinstance(provider, RoutingProvider):
        return provider.select_generate_route(prompt)
    return ProviderRoute(
        tier="primary",
        provider=provider,
        provider_name=provider.name,
        model=provider.model,
        is_mock=bool(provider.is_mock),
    )


def resolve_agent_route(
    provider: Any,
    messages: Sequence[ChatMessage],
    settings: Settings,
) -> ProviderRoute:
    del settings
    if isinstance(provider, RoutingProvider):
        return provider.select_agent_route(messages)
    return ProviderRoute(
        tier="primary",
        provider=provider,
        provider_name=provider.name,
        model=provider.model,
        is_mock=bool(provider.is_mock),
    )
