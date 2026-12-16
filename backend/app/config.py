"""Конфигурация backend SaltTalk.

Все значения читаются из переменных окружения. Файл ``.env`` в корне проекта
подхватывается только при обычном запуске приложения (не переопределяет уже
заданные переменные окружения). Секреты никогда не попадают в клиенты.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from dotenv import load_dotenv

APP_VERSION = "0.1.0"
PROJECT_ROOT = Path(__file__).resolve().parents[2]

# Безопасные значения и жёсткие верхние пределы ограничений AI-агента.
AGENT_MAX_TOOL_CALLS_DEFAULT = 5
AGENT_MAX_TOOL_CALLS_LIMIT = 10
AGENT_MAX_MODEL_TURNS_DEFAULT = 6
AGENT_MAX_MODEL_TURNS_LIMIT = 12
# Nginx proxy_read_timeout равен 45 секундам: deadline агента должен быть меньше.
AGENT_DEADLINE_SECONDS_DEFAULT = 30.0
AGENT_DEADLINE_SECONDS_LIMIT = 40.0
AGENT_MAX_HISTORY_MESSAGES_DEFAULT = 20
AGENT_MAX_HISTORY_MESSAGES_LIMIT = 50
AGENT_MAX_HISTORY_CHARS_DEFAULT = 8_000
AGENT_MAX_HISTORY_CHARS_LIMIT = 40_000
AGENT_MAX_TOOL_ARGUMENT_CHARS_DEFAULT = 20_000
AGENT_MAX_TOOL_ARGUMENT_CHARS_LIMIT = 50_000
AGENT_MAX_TOOL_RESULT_CHARS_DEFAULT = 8_000
AGENT_MAX_TOOL_RESULT_CHARS_LIMIT = 50_000
AGENT_CONFIRMATION_TTL_SECONDS_DEFAULT = 300.0
AGENT_CONFIRMATION_TTL_SECONDS_LIMIT = 1800.0

DEFAULT_DATABASE_PATH = Path(__file__).resolve().parents[1] / "data" / "salttalk.sqlite3"
DEFAULT_KNOWLEDGE_DIR = Path(__file__).resolve().parent / "rag" / "knowledge"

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
    agent_max_tool_calls: int = AGENT_MAX_TOOL_CALLS_DEFAULT
    agent_max_model_turns: int = AGENT_MAX_MODEL_TURNS_DEFAULT
    agent_deadline_seconds: float = AGENT_DEADLINE_SECONDS_DEFAULT
    agent_max_history_messages: int = AGENT_MAX_HISTORY_MESSAGES_DEFAULT
    agent_max_history_chars: int = AGENT_MAX_HISTORY_CHARS_DEFAULT
    agent_max_tool_argument_chars: int = AGENT_MAX_TOOL_ARGUMENT_CHARS_DEFAULT
    agent_max_tool_result_chars: int = AGENT_MAX_TOOL_RESULT_CHARS_DEFAULT
    database_path: str = str(DEFAULT_DATABASE_PATH)
    knowledge_dir: str = str(DEFAULT_KNOWLEDGE_DIR)
    agent_confirmation_ttl_seconds: float = AGENT_CONFIRMATION_TTL_SECONDS_DEFAULT

    def __post_init__(self) -> None:
        if not 1 <= self.agent_max_tool_calls <= AGENT_MAX_TOOL_CALLS_LIMIT:
            raise ValueError(
                f"AGENT_MAX_TOOL_CALLS должен быть от 1 до {AGENT_MAX_TOOL_CALLS_LIMIT}"
            )
        if not 1 <= self.agent_max_model_turns <= AGENT_MAX_MODEL_TURNS_LIMIT:
            raise ValueError(
                f"AGENT_MAX_MODEL_TURNS должен быть от 1 до {AGENT_MAX_MODEL_TURNS_LIMIT}"
            )
        if (
            not math.isfinite(self.agent_deadline_seconds)
            or self.agent_deadline_seconds <= 0
            or self.agent_deadline_seconds > AGENT_DEADLINE_SECONDS_LIMIT
        ):
            raise ValueError(
                "AGENT_DEADLINE_SECONDS должен быть больше 0 и не больше "
                f"{AGENT_DEADLINE_SECONDS_LIMIT:g} (меньше таймаута прокси 45 с)"
            )
        if not 0 <= self.agent_max_history_messages <= AGENT_MAX_HISTORY_MESSAGES_LIMIT:
            raise ValueError(
                "AGENT_MAX_HISTORY_MESSAGES должен быть от 0 до "
                f"{AGENT_MAX_HISTORY_MESSAGES_LIMIT}"
            )
        if not 0 <= self.agent_max_history_chars <= AGENT_MAX_HISTORY_CHARS_LIMIT:
            raise ValueError(
                "AGENT_MAX_HISTORY_CHARS должен быть от 0 до "
                f"{AGENT_MAX_HISTORY_CHARS_LIMIT}"
            )
        if not 1 <= self.agent_max_tool_argument_chars <= AGENT_MAX_TOOL_ARGUMENT_CHARS_LIMIT:
            raise ValueError(
                "AGENT_MAX_TOOL_ARGUMENT_CHARS должен быть от 1 до "
                f"{AGENT_MAX_TOOL_ARGUMENT_CHARS_LIMIT}"
            )
        if not 1 <= self.agent_max_tool_result_chars <= AGENT_MAX_TOOL_RESULT_CHARS_LIMIT:
            raise ValueError(
                "AGENT_MAX_TOOL_RESULT_CHARS должен быть от 1 до "
                f"{AGENT_MAX_TOOL_RESULT_CHARS_LIMIT}"
            )
        if (
            not math.isfinite(self.agent_confirmation_ttl_seconds)
            or self.agent_confirmation_ttl_seconds <= 0
            or self.agent_confirmation_ttl_seconds > AGENT_CONFIRMATION_TTL_SECONDS_LIMIT
        ):
            raise ValueError(
                "AGENT_CONFIRMATION_TTL_SECONDS должен быть больше 0 и не больше "
                f"{AGENT_CONFIRMATION_TTL_SECONDS_LIMIT:g}"
            )
        if not self.database_path or not self.database_path.strip():
            raise ValueError("SALTALK_DB_PATH не должен быть пустым")
        if not self.knowledge_dir or not self.knowledge_dir.strip():
            raise ValueError("SALTALK_KNOWLEDGE_DIR не должен быть пустым")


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


def _parse_bounded_int(
    name: str,
    raw: str | None,
    *,
    default: int,
    minimum: int,
    maximum: int,
) -> int:
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} должен быть целым числом от {minimum} до {maximum}") from exc
    if not minimum <= value <= maximum:
        raise ValueError(f"{name} должен быть целым числом от {minimum} до {maximum}")
    return value


def _parse_bounded_float(
    name: str,
    raw: str | None,
    *,
    default: float,
    minimum: float,
    maximum: float,
) -> float:
    if raw is None:
        return default
    error_message = (
        f"{name} должен быть числом больше {minimum:g} и не больше {maximum:g}"
    )
    try:
        value = float(raw)
    except ValueError as exc:
        raise ValueError(error_message) from exc
    if not math.isfinite(value) or value <= minimum or value > maximum:
        raise ValueError(error_message)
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
        agent_max_tool_calls=_parse_bounded_int(
            "AGENT_MAX_TOOL_CALLS",
            _clean(source.get("AGENT_MAX_TOOL_CALLS")),
            default=AGENT_MAX_TOOL_CALLS_DEFAULT,
            minimum=1,
            maximum=AGENT_MAX_TOOL_CALLS_LIMIT,
        ),
        agent_max_model_turns=_parse_bounded_int(
            "AGENT_MAX_MODEL_TURNS",
            _clean(source.get("AGENT_MAX_MODEL_TURNS")),
            default=AGENT_MAX_MODEL_TURNS_DEFAULT,
            minimum=1,
            maximum=AGENT_MAX_MODEL_TURNS_LIMIT,
        ),
        agent_deadline_seconds=_parse_bounded_float(
            "AGENT_DEADLINE_SECONDS",
            _clean(source.get("AGENT_DEADLINE_SECONDS")),
            default=AGENT_DEADLINE_SECONDS_DEFAULT,
            minimum=0.0,
            maximum=AGENT_DEADLINE_SECONDS_LIMIT,
        ),
        agent_max_history_messages=_parse_bounded_int(
            "AGENT_MAX_HISTORY_MESSAGES",
            _clean(source.get("AGENT_MAX_HISTORY_MESSAGES")),
            default=AGENT_MAX_HISTORY_MESSAGES_DEFAULT,
            minimum=0,
            maximum=AGENT_MAX_HISTORY_MESSAGES_LIMIT,
        ),
        agent_max_history_chars=_parse_bounded_int(
            "AGENT_MAX_HISTORY_CHARS",
            _clean(source.get("AGENT_MAX_HISTORY_CHARS")),
            default=AGENT_MAX_HISTORY_CHARS_DEFAULT,
            minimum=0,
            maximum=AGENT_MAX_HISTORY_CHARS_LIMIT,
        ),
        agent_max_tool_argument_chars=_parse_bounded_int(
            "AGENT_MAX_TOOL_ARGUMENT_CHARS",
            _clean(source.get("AGENT_MAX_TOOL_ARGUMENT_CHARS")),
            default=AGENT_MAX_TOOL_ARGUMENT_CHARS_DEFAULT,
            minimum=1,
            maximum=AGENT_MAX_TOOL_ARGUMENT_CHARS_LIMIT,
        ),
        agent_max_tool_result_chars=_parse_bounded_int(
            "AGENT_MAX_TOOL_RESULT_CHARS",
            _clean(source.get("AGENT_MAX_TOOL_RESULT_CHARS")),
            default=AGENT_MAX_TOOL_RESULT_CHARS_DEFAULT,
            minimum=1,
            maximum=AGENT_MAX_TOOL_RESULT_CHARS_LIMIT,
        ),
        database_path=(
            _clean(source.get("SALTALK_DB_PATH")) or str(DEFAULT_DATABASE_PATH)
        ),
        knowledge_dir=(
            _clean(source.get("SALTALK_KNOWLEDGE_DIR")) or str(DEFAULT_KNOWLEDGE_DIR)
        ),
        agent_confirmation_ttl_seconds=_parse_bounded_float(
            "AGENT_CONFIRMATION_TTL_SECONDS",
            _clean(source.get("AGENT_CONFIRMATION_TTL_SECONDS")),
            default=AGENT_CONFIRMATION_TTL_SECONDS_DEFAULT,
            minimum=0.0,
            maximum=AGENT_CONFIRMATION_TTL_SECONDS_LIMIT,
        ),
    )
