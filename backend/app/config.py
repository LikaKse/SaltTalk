"""Конфигурация backend SaltTalk.

Все значения читаются из переменных окружения. Файл ``.env`` в корне проекта
подхватывается только при обычном запуске приложения (не переопределяет уже
заданные переменные окружения). Секреты никогда не попадают в клиенты.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from dotenv import load_dotenv

APP_VERSION = "0.1.0"
PROJECT_ROOT = Path(__file__).resolve().parents[2]

DEFAULT_CORS_ORIGINS: tuple[str, ...] = (
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
    "http://localhost:8081",
    "http://127.0.0.1:8081",
)

ALLOWED_AI_PROVIDERS = frozenset({"auto", "mock", "openai"})


@dataclass(frozen=True)
class Settings:
    ai_provider: str = "auto"
    openai_api_key: str | None = None
    openai_model: str = "gpt-4o-mini"
    openai_base_url: str = "https://api.openai.com/v1"
    ai_timeout_seconds: float = 30.0
    cors_origins: tuple[str, ...] = DEFAULT_CORS_ORIGINS


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def _parse_cors_origins(raw: str | None) -> tuple[str, ...]:
    if not raw:
        return DEFAULT_CORS_ORIGINS
    origins = tuple(item.strip() for item in raw.split(",") if item.strip())
    return origins or DEFAULT_CORS_ORIGINS


def _parse_timeout(raw: str | None) -> float:
    if not raw:
        return 30.0
    try:
        value = float(raw)
    except ValueError as exc:
        raise ValueError("AI_TIMEOUT_SECONDS должен быть числом") from exc
    if value <= 0:
        raise ValueError("AI_TIMEOUT_SECONDS должен быть больше нуля")
    return value


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    """Собирает настройки из окружения.

    Если ``env`` передан явно, файл ``.env`` не читается — это удобно для тестов.
    """
    if env is None:
        load_dotenv(PROJECT_ROOT / ".env", override=False)
        source: Mapping[str, str] = os.environ
    else:
        source = env

    ai_provider = (source.get("AI_PROVIDER") or "auto").strip().lower() or "auto"
    if ai_provider not in ALLOWED_AI_PROVIDERS:
        allowed = ", ".join(sorted(ALLOWED_AI_PROVIDERS))
        raise ValueError(f"Неизвестный AI_PROVIDER={ai_provider!r}. Допустимо: {allowed}")

    return Settings(
        ai_provider=ai_provider,
        openai_api_key=_clean(source.get("OPENAI_API_KEY")),
        openai_model=_clean(source.get("OPENAI_MODEL")) or "gpt-4o-mini",
        openai_base_url=_clean(source.get("OPENAI_BASE_URL")) or "https://api.openai.com/v1",
        ai_timeout_seconds=_parse_timeout(_clean(source.get("AI_TIMEOUT_SECONDS"))),
        cors_origins=_parse_cors_origins(_clean(source.get("CORS_ORIGINS"))),
    )
