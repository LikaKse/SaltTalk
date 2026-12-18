"""Конфигурация backend SaltTalk.

Все значения читаются из переменных окружения. Файл ``.env`` в корне проекта
подхватывается только при обычном запуске приложения (не переопределяет уже
заданные переменные окружения). Секреты никогда не попадают в клиенты.
"""

from __future__ import annotations

import json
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
AI_MAX_RETRIES_LIMIT = 5
AI_RETRY_BACKOFF_SECONDS_MAX = 30.0
ALERT_WINDOW_MINUTES_LIMIT = 1440
ALERT_COOLDOWN_SECONDS_LIMIT = 86400
ALERT_EVALUATION_INTERVAL_LIMIT = 3600.0
DAILY_REPORT_INTERVAL_LIMIT = 604800.0
# Day 34: кэширование, лимиты, routing, concurrency и очередь.
CACHE_TTL_SECONDS_MAX = 604800.0
USER_RATE_LIMIT_REQUESTS_LIMIT = 100000
USER_RATE_LIMIT_WINDOW_SECONDS_LIMIT = 86400
AI_MAX_CONCURRENCY_LIMIT = 64
AI_QUEUE_MAX_SIZE_LIMIT = 1000
AI_QUEUE_TIMEOUT_SECONDS_MAX = 120.0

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
    # Day 33: monitoring, retries, cost config, notifications and alerts.
    ai_max_retries: int = 0
    ai_retry_backoff_seconds: float = 0.2
    model_pricing_json: str = "{}"
    monitoring_api_token: str | None = None
    monitoring_test_mode: bool = False
    telegram_bot_token: str | None = None
    telegram_chat_id: str | None = None
    alert_error_rate_threshold: float = 0.25
    alert_daily_budget: float | None = None
    alert_currency: str = "USD"
    alert_response_time_seconds: float = 15.0
    alert_window_minutes: int = 15
    alert_cooldown_seconds: int = 300
    alert_evaluation_interval_seconds: float = 60.0
    daily_report_interval_seconds: float = 86400.0
    monitoring_scheduler_enabled: bool = True
    # Day 34: кэширование ответов, лимиты, бюджет, routing и очередь AI-вызовов.
    cache_enabled: bool = True
    cache_ttl_seconds: float = 300.0
    user_rate_limit_requests: int = 60
    user_rate_limit_window_seconds: int = 60
    service_daily_budget: float | None = None
    service_daily_budget_currency: str = "USD"
    ai_routing_enabled: bool = True
    ai_simple_model: str | None = None
    ai_complex_model: str | None = None
    ai_max_concurrency: int = 4
    ai_queue_max_size: int = 16
    ai_queue_timeout_seconds: float = 5.0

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
        if not 0 <= self.ai_max_retries <= AI_MAX_RETRIES_LIMIT:
            raise ValueError(f"AI_MAX_RETRIES должен быть от 0 до {AI_MAX_RETRIES_LIMIT}")
        if (
            not math.isfinite(self.ai_retry_backoff_seconds)
            or self.ai_retry_backoff_seconds < 0
            or self.ai_retry_backoff_seconds > AI_RETRY_BACKOFF_SECONDS_MAX
        ):
            raise ValueError(
                "AI_RETRY_BACKOFF_SECONDS должен быть от 0 до "
                f"{AI_RETRY_BACKOFF_SECONDS_MAX:g}"
            )
        _validate_model_pricing_json(self.model_pricing_json)
        if (
            not math.isfinite(self.alert_error_rate_threshold)
            or not 0 <= self.alert_error_rate_threshold <= 1
        ):
            raise ValueError("ALERT_ERROR_RATE_THRESHOLD должен быть от 0 до 1")
        if self.alert_daily_budget is not None and (
            not math.isfinite(self.alert_daily_budget) or self.alert_daily_budget <= 0
        ):
            raise ValueError("ALERT_DAILY_BUDGET должен быть больше 0 или пустым")
        if not self.alert_currency or not self.alert_currency.strip():
            raise ValueError("ALERT_CURRENCY не должен быть пустым")
        if (
            not math.isfinite(self.alert_response_time_seconds)
            or self.alert_response_time_seconds < 0
            or self.alert_response_time_seconds > 3600
        ):
            raise ValueError("ALERT_RESPONSE_TIME_SECONDS должен быть от 0 до 3600")
        if not 1 <= self.alert_window_minutes <= ALERT_WINDOW_MINUTES_LIMIT:
            raise ValueError(
                f"ALERT_WINDOW_MINUTES должен быть от 1 до {ALERT_WINDOW_MINUTES_LIMIT}"
            )
        if not 1 <= self.alert_cooldown_seconds <= ALERT_COOLDOWN_SECONDS_LIMIT:
            raise ValueError(
                f"ALERT_COOLDOWN_SECONDS должен быть от 1 до {ALERT_COOLDOWN_SECONDS_LIMIT}"
            )
        if (
            not math.isfinite(self.alert_evaluation_interval_seconds)
            or self.alert_evaluation_interval_seconds <= 0
            or self.alert_evaluation_interval_seconds > ALERT_EVALUATION_INTERVAL_LIMIT
        ):
            raise ValueError(
                "ALERT_EVALUATION_INTERVAL_SECONDS должен быть больше 0 и не больше "
                f"{ALERT_EVALUATION_INTERVAL_LIMIT:g}"
            )
        if (
            not math.isfinite(self.daily_report_interval_seconds)
            or self.daily_report_interval_seconds <= 0
            or self.daily_report_interval_seconds > DAILY_REPORT_INTERVAL_LIMIT
        ):
            raise ValueError(
                "DAILY_REPORT_INTERVAL_SECONDS должен быть больше 0 и не больше "
                f"{DAILY_REPORT_INTERVAL_LIMIT:g}"
            )
        if (
            not math.isfinite(self.cache_ttl_seconds)
            or self.cache_ttl_seconds <= 0
            or self.cache_ttl_seconds > CACHE_TTL_SECONDS_MAX
        ):
            raise ValueError(
                "CACHE_TTL_SECONDS должен быть больше 0 и не больше "
                f"{CACHE_TTL_SECONDS_MAX:g}"
            )
        if not 0 <= self.user_rate_limit_requests <= USER_RATE_LIMIT_REQUESTS_LIMIT:
            raise ValueError(
                "USER_RATE_LIMIT_REQUESTS должен быть от 0 до "
                f"{USER_RATE_LIMIT_REQUESTS_LIMIT}"
            )
        if not 1 <= self.user_rate_limit_window_seconds <= USER_RATE_LIMIT_WINDOW_SECONDS_LIMIT:
            raise ValueError(
                "USER_RATE_LIMIT_WINDOW_SECONDS должен быть от 1 до "
                f"{USER_RATE_LIMIT_WINDOW_SECONDS_LIMIT}"
            )
        if self.service_daily_budget is not None and (
            not math.isfinite(self.service_daily_budget) or self.service_daily_budget <= 0
        ):
            raise ValueError("SERVICE_DAILY_BUDGET должен быть больше 0 или пустым")
        if not self.service_daily_budget_currency or not self.service_daily_budget_currency.strip():
            raise ValueError("SERVICE_DAILY_BUDGET_CURRENCY не должен быть пустым")
        if not 1 <= self.ai_max_concurrency <= AI_MAX_CONCURRENCY_LIMIT:
            raise ValueError(
                f"AI_MAX_CONCURRENCY должен быть от 1 до {AI_MAX_CONCURRENCY_LIMIT}"
            )
        if not 0 <= self.ai_queue_max_size <= AI_QUEUE_MAX_SIZE_LIMIT:
            raise ValueError(
                f"AI_QUEUE_MAX_SIZE должен быть от 0 до {AI_QUEUE_MAX_SIZE_LIMIT}"
            )
        if (
            not math.isfinite(self.ai_queue_timeout_seconds)
            or self.ai_queue_timeout_seconds <= 0
            or self.ai_queue_timeout_seconds > AI_QUEUE_TIMEOUT_SECONDS_MAX
        ):
            raise ValueError(
                "AI_QUEUE_TIMEOUT_SECONDS должен быть больше 0 и не больше "
                f"{AI_QUEUE_TIMEOUT_SECONDS_MAX:g}"
            )


def _validate_model_pricing_json(raw: str) -> None:
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("MODEL_PRICING_JSON должен быть корректным JSON") from exc
    if not isinstance(parsed, dict):
        raise ValueError("MODEL_PRICING_JSON должен быть JSON-объектом")
    for key, value in parsed.items():
        if not isinstance(key, str) or not key.strip():
            raise ValueError("MODEL_PRICING_JSON: ключ модели должен быть непустой строкой")
        if not isinstance(value, dict):
            raise ValueError("MODEL_PRICING_JSON: цена модели должна быть объектом")
        for field in ("input_per_million", "output_per_million"):
            amount = value.get(field)
            if (
                isinstance(amount, bool)
                or not isinstance(amount, (int, float))
                or not math.isfinite(float(amount))
                or float(amount) < 0
            ):
                raise ValueError(
                    f"MODEL_PRICING_JSON: {key}.{field} должно быть неотрицательным числом"
                )
        currency = value.get("currency")
        if not isinstance(currency, str) or not currency.strip():
            raise ValueError(
                f"MODEL_PRICING_JSON: {key}.currency должна быть непустой строкой"
            )


def _parse_bool(name: str, raw: str | None, *, default: bool) -> bool:
    if raw is None:
        return default
    lowered = raw.strip().lower()
    if lowered in {"1", "true", "yes", "on"}:
        return True
    if lowered in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name} должен быть true/false")


def _parse_non_negative_float(
    name: str,
    raw: str | None,
    *,
    default: float,
    maximum: float,
) -> float:
    if raw is None:
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise ValueError(f"{name} должен быть числом от 0 до {maximum:g}") from exc
    if not math.isfinite(value) or value < 0 or value > maximum:
        raise ValueError(f"{name} должен быть числом от 0 до {maximum:g}")
    return value


def _parse_optional_positive_float(name: str, raw: str | None) -> float | None:
    if raw is None:
        return None
    try:
        value = float(raw)
    except ValueError as exc:
        raise ValueError(f"{name} должен быть положительным числом") from exc
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} должен быть положительным числом")
    return value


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
        ai_max_retries=_parse_bounded_int(
            "AI_MAX_RETRIES",
            _clean(source.get("AI_MAX_RETRIES")),
            default=0,
            minimum=0,
            maximum=AI_MAX_RETRIES_LIMIT,
        ),
        ai_retry_backoff_seconds=_parse_non_negative_float(
            "AI_RETRY_BACKOFF_SECONDS",
            _clean(source.get("AI_RETRY_BACKOFF_SECONDS")),
            default=0.2,
            maximum=AI_RETRY_BACKOFF_SECONDS_MAX,
        ),
        model_pricing_json=_clean(source.get("MODEL_PRICING_JSON")) or "{}",
        monitoring_api_token=_clean(source.get("MONITORING_API_TOKEN")),
        monitoring_test_mode=_parse_bool(
            "MONITORING_TEST_MODE",
            _clean(source.get("MONITORING_TEST_MODE")),
            default=False,
        ),
        telegram_bot_token=_clean(source.get("TELEGRAM_BOT_TOKEN")),
        telegram_chat_id=_clean(source.get("TELEGRAM_CHAT_ID")),
        alert_error_rate_threshold=_parse_non_negative_float(
            "ALERT_ERROR_RATE_THRESHOLD",
            _clean(source.get("ALERT_ERROR_RATE_THRESHOLD")),
            default=0.25,
            maximum=1.0,
        ),
        alert_daily_budget=_parse_optional_positive_float(
            "ALERT_DAILY_BUDGET",
            _clean(source.get("ALERT_DAILY_BUDGET")),
        ),
        alert_currency=_clean(source.get("ALERT_CURRENCY")) or "USD",
        alert_response_time_seconds=_parse_non_negative_float(
            "ALERT_RESPONSE_TIME_SECONDS",
            _clean(source.get("ALERT_RESPONSE_TIME_SECONDS")),
            default=15.0,
            maximum=3600.0,
        ),
        alert_window_minutes=_parse_bounded_int(
            "ALERT_WINDOW_MINUTES",
            _clean(source.get("ALERT_WINDOW_MINUTES")),
            default=15,
            minimum=1,
            maximum=ALERT_WINDOW_MINUTES_LIMIT,
        ),
        alert_cooldown_seconds=_parse_bounded_int(
            "ALERT_COOLDOWN_SECONDS",
            _clean(source.get("ALERT_COOLDOWN_SECONDS")),
            default=300,
            minimum=1,
            maximum=ALERT_COOLDOWN_SECONDS_LIMIT,
        ),
        alert_evaluation_interval_seconds=_parse_bounded_float(
            "ALERT_EVALUATION_INTERVAL_SECONDS",
            _clean(source.get("ALERT_EVALUATION_INTERVAL_SECONDS")),
            default=60.0,
            minimum=0.0,
            maximum=ALERT_EVALUATION_INTERVAL_LIMIT,
        ),
        daily_report_interval_seconds=_parse_bounded_float(
            "DAILY_REPORT_INTERVAL_SECONDS",
            _clean(source.get("DAILY_REPORT_INTERVAL_SECONDS")),
            default=86400.0,
            minimum=0.0,
            maximum=DAILY_REPORT_INTERVAL_LIMIT,
        ),
        monitoring_scheduler_enabled=_parse_bool(
            "MONITORING_SCHEDULER_ENABLED",
            _clean(source.get("MONITORING_SCHEDULER_ENABLED")),
            default=True,
        ),
        cache_enabled=_parse_bool(
            "CACHE_ENABLED",
            _clean(source.get("CACHE_ENABLED")),
            default=True,
        ),
        cache_ttl_seconds=_parse_bounded_float(
            "CACHE_TTL_SECONDS",
            _clean(source.get("CACHE_TTL_SECONDS")),
            default=300.0,
            minimum=0.0,
            maximum=CACHE_TTL_SECONDS_MAX,
        ),
        user_rate_limit_requests=_parse_bounded_int(
            "USER_RATE_LIMIT_REQUESTS",
            _clean(source.get("USER_RATE_LIMIT_REQUESTS")),
            default=60,
            minimum=0,
            maximum=USER_RATE_LIMIT_REQUESTS_LIMIT,
        ),
        user_rate_limit_window_seconds=_parse_bounded_int(
            "USER_RATE_LIMIT_WINDOW_SECONDS",
            _clean(source.get("USER_RATE_LIMIT_WINDOW_SECONDS")),
            default=60,
            minimum=1,
            maximum=USER_RATE_LIMIT_WINDOW_SECONDS_LIMIT,
        ),
        service_daily_budget=_parse_optional_positive_float(
            "SERVICE_DAILY_BUDGET",
            _clean(source.get("SERVICE_DAILY_BUDGET")),
        ),
        service_daily_budget_currency=(
            _clean(source.get("SERVICE_DAILY_BUDGET_CURRENCY")) or "USD"
        ),
        ai_routing_enabled=_parse_bool(
            "AI_ROUTING_ENABLED",
            _clean(source.get("AI_ROUTING_ENABLED")),
            default=True,
        ),
        ai_simple_model=_clean(source.get("AI_SIMPLE_MODEL")),
        ai_complex_model=_clean(source.get("AI_COMPLEX_MODEL")),
        ai_max_concurrency=_parse_bounded_int(
            "AI_MAX_CONCURRENCY",
            _clean(source.get("AI_MAX_CONCURRENCY")),
            default=4,
            minimum=1,
            maximum=AI_MAX_CONCURRENCY_LIMIT,
        ),
        ai_queue_max_size=_parse_bounded_int(
            "AI_QUEUE_MAX_SIZE",
            _clean(source.get("AI_QUEUE_MAX_SIZE")),
            default=16,
            minimum=0,
            maximum=AI_QUEUE_MAX_SIZE_LIMIT,
        ),
        ai_queue_timeout_seconds=_parse_bounded_float(
            "AI_QUEUE_TIMEOUT_SECONDS",
            _clean(source.get("AI_QUEUE_TIMEOUT_SECONDS")),
            default=5.0,
            minimum=0.0,
            maximum=AI_QUEUE_TIMEOUT_SECONDS_MAX,
        ),
    )
