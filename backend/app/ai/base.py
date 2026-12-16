"""Базовые типы AI-провайдеров SaltTalk."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class GeneratedIdea:
    """Результат работы провайдера до перевода на солёный язык."""

    plain_phrase: str
    explanation: str


class AIProviderError(RuntimeError):
    """Провайдер не смог получить корректный ответ."""


class AINotConfiguredError(AIProviderError):
    """Провайдер выбран, но не настроен (например, нет API-ключа)."""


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
