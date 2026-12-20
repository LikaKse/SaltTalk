"""Конфигурация backend SaltTalk.

Все значения читаются из переменных окружения. Файл ``.env`` в корне проекта
подхватывается только при обычном запуске приложения (не переопределяет уже
заданные переменные окружения). Секреты никогда не попадают в клиенты.
"""

from __future__ import annotations

import ipaddress
import json
import math
import os
import sys
import tempfile
import uuid
from dataclasses import dataclass, field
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
# Academy: дневной лимит бонусного XP за повторение терминов, rate limit мутаций
# и максимальный размер входящего WebSocket-сообщения PvP.
ACADEMY_DAILY_REPEAT_XP_LIMIT_DEFAULT = 50
ACADEMY_DAILY_REPEAT_XP_LIMIT_MAX = 100000
ACADEMY_MUTATION_RATE_LIMIT_REQUESTS_DEFAULT = 120
ACADEMY_MUTATION_RATE_LIMIT_REQUESTS_LIMIT = 100000
ACADEMY_MUTATION_RATE_LIMIT_WINDOW_SECONDS_DEFAULT = 60
ACADEMY_MUTATION_RATE_LIMIT_WINDOW_SECONDS_LIMIT = 86400
ACADEMY_WS_MAX_MESSAGE_BYTES_DEFAULT = 16384
ACADEMY_WS_MAX_MESSAGE_BYTES_MIN = 1024
ACADEMY_WS_MAX_MESSAGE_BYTES_LIMIT = 1048576

# AUD-05 / AUD-06 / ONLINE_DEMO: защита от массовой регистрации, злоупотреблений
# PvP/WebSocket и безопасные лимиты для небольшого демонстрационного окружения.
APP_MODE_LOCAL = "local"
APP_MODE_ONLINE_DEMO = "online_demo"
ALLOWED_APP_MODES = frozenset({APP_MODE_LOCAL, APP_MODE_ONLINE_DEMO})
REGISTRATION_RATE_LIMIT_REQUESTS_DEFAULT = 10
REGISTRATION_RATE_LIMIT_REQUESTS_LIMIT = 1000
REGISTRATION_WINDOW_SECONDS_DEFAULT = 600
REGISTRATION_WINDOW_SECONDS_LIMIT = 86400
ACADEMY_MAX_PROFILES_TOTAL_DEFAULT = 500
ACADEMY_MAX_PROFILES_TOTAL_LIMIT = 100000
PUBLIC_RATE_LIMIT_REQUESTS_DEFAULT = 300
PUBLIC_RATE_LIMIT_REQUESTS_LIMIT = 100000
PUBLIC_RATE_LIMIT_WINDOW_SECONDS_DEFAULT = 60
PUBLIC_RATE_LIMIT_WINDOW_SECONDS_LIMIT = 86400
AUTH_RATE_LIMIT_REQUESTS_DEFAULT = 1200
AUTH_RATE_LIMIT_REQUESTS_LIMIT = 100000
AUTH_RATE_LIMIT_WINDOW_SECONDS_DEFAULT = 60
AUTH_RATE_LIMIT_WINDOW_SECONDS_LIMIT = 86400
PVP_TICKET_RATE_LIMIT_REQUESTS_DEFAULT = 30
PVP_TICKET_RATE_LIMIT_REQUESTS_LIMIT = 10000
PVP_TICKET_RATE_LIMIT_WINDOW_SECONDS_DEFAULT = 60
PVP_TICKET_RATE_LIMIT_WINDOW_SECONDS_LIMIT = 86400
PVP_TICKET_IP_RATE_LIMIT_REQUESTS_DEFAULT = 120
PVP_TICKET_IP_RATE_LIMIT_REQUESTS_LIMIT = 50000
PVP_ROOM_CREATE_RATE_LIMIT_REQUESTS_DEFAULT = 10
PVP_ROOM_CREATE_RATE_LIMIT_REQUESTS_LIMIT = 10000
PVP_ROOM_RATE_LIMIT_WINDOW_SECONDS_DEFAULT = 60
PVP_ROOM_RATE_LIMIT_WINDOW_SECONDS_LIMIT = 86400
PVP_WS_CONNECT_RATE_LIMIT_REQUESTS_DEFAULT = 60
PVP_WS_CONNECT_RATE_LIMIT_REQUESTS_LIMIT = 50000
PVP_WS_CONNECT_RATE_LIMIT_WINDOW_SECONDS_DEFAULT = 60
PVP_WS_CONNECT_RATE_LIMIT_WINDOW_SECONDS_LIMIT = 86400
PVP_MAX_ACTIVE_ROOMS_DEFAULT = 100
PVP_MAX_ACTIVE_ROOMS_LIMIT = 10000
PVP_MAX_TOTAL_CONNECTIONS_DEFAULT = 200
PVP_MAX_TOTAL_CONNECTIONS_LIMIT = 50000
PVP_MAX_PENDING_CONNECTIONS_DEFAULT = 30
PVP_MAX_PENDING_CONNECTIONS_LIMIT = 1000
PVP_WAITING_ROOM_TTL_SECONDS_DEFAULT = 900.0
PVP_WAITING_ROOM_TTL_SECONDS_LIMIT = 86400.0
PVP_QUEUE_TTL_SECONDS_DEFAULT = 300.0
PVP_QUEUE_TTL_SECONDS_LIMIT = 3600.0
DEFAULT_TRUSTED_PROXY_CIDRS: tuple[str, ...] = ("127.0.0.1/32", "::1/128")
ONLINE_DEMO_SECRET_MIN_LENGTH = 24
GRAFANA_PASSWORD_MIN_LENGTH = 12
DEMO_ACCESS_CODE_MIN_LENGTH = 8
_WEAK_SECRET_MARKERS = (
    "change_me",
    "change-me",
    "changeme",
    "replace_me",
    "replace-me",
    "example",
    "placeholder",
    "admin",
    "password",
)


def _is_weak_secret(value: str | None, *, min_length: int) -> bool:
    cleaned = (value or "").strip()
    if len(cleaned) < min_length:
        return True
    lowered = cleaned.lower()
    return any(marker in lowered for marker in _WEAK_SECRET_MARKERS)

DEFAULT_DATABASE_PATH = Path(__file__).resolve().parents[1] / "data" / "salttalk.sqlite3"
DEFAULT_KNOWLEDGE_DIR = Path(__file__).resolve().parent / "rag" / "knowledge"


def is_test_environment() -> bool:
    """Определяет запуск внутри pytest, включая импорт модулей на этапе collection."""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return True
    return any(name == "pytest" or name.startswith("_pytest") for name in sys.modules)


def _default_settings_database_path() -> str:
    """Безопасный путь БД для Settings(): в тестах — уникальная временная БД."""
    if not is_test_environment():
        return str(DEFAULT_DATABASE_PATH)
    base_dir = os.environ.get("SALTALK_TEST_DB_DIR") or tempfile.gettempdir()
    return str(Path(base_dir) / f"salttalk-test-{os.getpid()}-{uuid.uuid4().hex}.sqlite3")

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
    database_path: str = field(default_factory=_default_settings_database_path)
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
    # Academy: экономика и защита WebSocket.
    academy_daily_repeat_xp_limit: int = ACADEMY_DAILY_REPEAT_XP_LIMIT_DEFAULT
    academy_mutation_rate_limit_requests: int = ACADEMY_MUTATION_RATE_LIMIT_REQUESTS_DEFAULT
    academy_mutation_rate_limit_window_seconds: int = ACADEMY_MUTATION_RATE_LIMIT_WINDOW_SECONDS_DEFAULT
    academy_ws_max_message_bytes: int = ACADEMY_WS_MAX_MESSAGE_BYTES_DEFAULT
    # AST-05/06/07: режим запуска, доверенные прокси и защита онлайн-демонстрации.
    mode: str = APP_MODE_LOCAL
    trusted_proxy_cidrs: tuple[str, ...] = DEFAULT_TRUSTED_PROXY_CIDRS
    require_https: bool = False
    demo_access_code: str | None = None
    grafana_admin_password: str | None = None
    # AUD-05: лимиты регистрации, публичных/AI-запросов, PvP и WebSocket.
    registration_rate_limit_requests: int = REGISTRATION_RATE_LIMIT_REQUESTS_DEFAULT
    registration_rate_limit_window_seconds: int = REGISTRATION_WINDOW_SECONDS_DEFAULT
    academy_max_profiles_total: int = ACADEMY_MAX_PROFILES_TOTAL_DEFAULT
    public_rate_limit_requests: int = PUBLIC_RATE_LIMIT_REQUESTS_DEFAULT
    public_rate_limit_window_seconds: int = PUBLIC_RATE_LIMIT_WINDOW_SECONDS_DEFAULT
    auth_rate_limit_requests: int = AUTH_RATE_LIMIT_REQUESTS_DEFAULT
    auth_rate_limit_window_seconds: int = AUTH_RATE_LIMIT_WINDOW_SECONDS_DEFAULT
    pvp_ticket_rate_limit_requests: int = PVP_TICKET_RATE_LIMIT_REQUESTS_DEFAULT
    pvp_ticket_rate_limit_window_seconds: int = PVP_TICKET_RATE_LIMIT_WINDOW_SECONDS_DEFAULT
    pvp_ticket_ip_rate_limit_requests: int = PVP_TICKET_IP_RATE_LIMIT_REQUESTS_DEFAULT
    pvp_room_create_rate_limit_requests: int = PVP_ROOM_CREATE_RATE_LIMIT_REQUESTS_DEFAULT
    pvp_room_rate_limit_window_seconds: int = PVP_ROOM_RATE_LIMIT_WINDOW_SECONDS_DEFAULT
    pvp_ws_connect_rate_limit_requests: int = PVP_WS_CONNECT_RATE_LIMIT_REQUESTS_DEFAULT
    pvp_ws_connect_rate_limit_window_seconds: int = PVP_WS_CONNECT_RATE_LIMIT_WINDOW_SECONDS_DEFAULT
    pvp_max_active_rooms: int = PVP_MAX_ACTIVE_ROOMS_DEFAULT
    pvp_max_total_connections: int = PVP_MAX_TOTAL_CONNECTIONS_DEFAULT
    pvp_max_pending_connections: int = PVP_MAX_PENDING_CONNECTIONS_DEFAULT
    pvp_waiting_room_ttl_seconds: float = PVP_WAITING_ROOM_TTL_SECONDS_DEFAULT
    pvp_queue_ttl_seconds: float = PVP_QUEUE_TTL_SECONDS_DEFAULT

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
        if not 0 <= self.academy_daily_repeat_xp_limit <= ACADEMY_DAILY_REPEAT_XP_LIMIT_MAX:
            raise ValueError(
                "ACADEMY_DAILY_REPEAT_XP_LIMIT должен быть от 0 до "
                f"{ACADEMY_DAILY_REPEAT_XP_LIMIT_MAX}"
            )
        if not 0 <= self.academy_mutation_rate_limit_requests <= ACADEMY_MUTATION_RATE_LIMIT_REQUESTS_LIMIT:
            raise ValueError(
                "ACADEMY_MUTATION_RATE_LIMIT_REQUESTS должен быть от 0 до "
                f"{ACADEMY_MUTATION_RATE_LIMIT_REQUESTS_LIMIT}"
            )
        if not 1 <= self.academy_mutation_rate_limit_window_seconds <= ACADEMY_MUTATION_RATE_LIMIT_WINDOW_SECONDS_LIMIT:
            raise ValueError(
                "ACADEMY_MUTATION_RATE_LIMIT_WINDOW_SECONDS должен быть от 1 до "
                f"{ACADEMY_MUTATION_RATE_LIMIT_WINDOW_SECONDS_LIMIT}"
            )
        if not ACADEMY_WS_MAX_MESSAGE_BYTES_MIN <= self.academy_ws_max_message_bytes <= ACADEMY_WS_MAX_MESSAGE_BYTES_LIMIT:
            raise ValueError(
                "ACADEMY_WS_MAX_MESSAGE_BYTES должен быть от "
                f"{ACADEMY_WS_MAX_MESSAGE_BYTES_MIN} до {ACADEMY_WS_MAX_MESSAGE_BYTES_LIMIT}"
            )
        normalized_mode = (self.mode or APP_MODE_LOCAL).strip().lower().replace("-", "_")
        if normalized_mode not in ALLOWED_APP_MODES:
            raise ValueError(
                "SALTALK_MODE должен быть одним из: " + ", ".join(sorted(ALLOWED_APP_MODES))
            )
        object.__setattr__(self, "mode", normalized_mode)
        if not self.trusted_proxy_cidrs:
            raise ValueError("TRUSTED_PROXY_CIDRS не должен быть пустым")
        for raw_cidr in self.trusted_proxy_cidrs:
            try:
                ipaddress.ip_network(str(raw_cidr).strip(), strict=False)
            except ValueError as exc:
                raise ValueError(
                    f"TRUSTED_PROXY_CIDRS: некорректная сеть {raw_cidr!r}"
                ) from exc
        if not 0 <= self.registration_rate_limit_requests <= REGISTRATION_RATE_LIMIT_REQUESTS_LIMIT:
            raise ValueError("REGISTRATION_RATE_LIMIT_REQUESTS вне допустимого диапазона")
        if not 1 <= self.registration_rate_limit_window_seconds <= REGISTRATION_WINDOW_SECONDS_LIMIT:
            raise ValueError("REGISTRATION_RATE_LIMIT_WINDOW_SECONDS вне допустимого диапазона")
        if not 0 <= self.academy_max_profiles_total <= ACADEMY_MAX_PROFILES_TOTAL_LIMIT:
            raise ValueError("ACADEMY_MAX_PROFILES_TOTAL вне допустимого диапазона")
        if not 0 <= self.public_rate_limit_requests <= PUBLIC_RATE_LIMIT_REQUESTS_LIMIT:
            raise ValueError("PUBLIC_RATE_LIMIT_REQUESTS вне допустимого диапазона")
        if not 1 <= self.public_rate_limit_window_seconds <= PUBLIC_RATE_LIMIT_WINDOW_SECONDS_LIMIT:
            raise ValueError("PUBLIC_RATE_LIMIT_WINDOW_SECONDS вне допустимого диапазона")
        if not 0 <= self.auth_rate_limit_requests <= AUTH_RATE_LIMIT_REQUESTS_LIMIT:
            raise ValueError("AUTH_RATE_LIMIT_REQUESTS вне допустимого диапазона")
        if not 1 <= self.auth_rate_limit_window_seconds <= AUTH_RATE_LIMIT_WINDOW_SECONDS_LIMIT:
            raise ValueError("AUTH_RATE_LIMIT_WINDOW_SECONDS вне допустимого диапазона")
        if not 0 <= self.pvp_ticket_rate_limit_requests <= PVP_TICKET_RATE_LIMIT_REQUESTS_LIMIT:
            raise ValueError("PVP_TICKET_RATE_LIMIT_REQUESTS вне допустимого диапазона")
        if not 1 <= self.pvp_ticket_rate_limit_window_seconds <= PVP_TICKET_RATE_LIMIT_WINDOW_SECONDS_LIMIT:
            raise ValueError("PVP_TICKET_RATE_LIMIT_WINDOW_SECONDS вне допустимого диапазона")
        if not 0 <= self.pvp_ticket_ip_rate_limit_requests <= PVP_TICKET_IP_RATE_LIMIT_REQUESTS_LIMIT:
            raise ValueError("PVP_TICKET_IP_RATE_LIMIT_REQUESTS вне допустимого диапазона")
        if not 0 <= self.pvp_room_create_rate_limit_requests <= PVP_ROOM_CREATE_RATE_LIMIT_REQUESTS_LIMIT:
            raise ValueError("PVP_ROOM_CREATE_RATE_LIMIT_REQUESTS вне допустимого диапазона")
        if not 1 <= self.pvp_room_rate_limit_window_seconds <= PVP_ROOM_RATE_LIMIT_WINDOW_SECONDS_LIMIT:
            raise ValueError("PVP_ROOM_RATE_LIMIT_WINDOW_SECONDS вне допустимого диапазона")
        if not 0 <= self.pvp_ws_connect_rate_limit_requests <= PVP_WS_CONNECT_RATE_LIMIT_REQUESTS_LIMIT:
            raise ValueError("PVP_WS_CONNECT_RATE_LIMIT_REQUESTS вне допустимого диапазона")
        if not 1 <= self.pvp_ws_connect_rate_limit_window_seconds <= PVP_WS_CONNECT_RATE_LIMIT_WINDOW_SECONDS_LIMIT:
            raise ValueError("PVP_WS_CONNECT_RATE_LIMIT_WINDOW_SECONDS вне допустимого диапазона")
        if not 1 <= self.pvp_max_active_rooms <= PVP_MAX_ACTIVE_ROOMS_LIMIT:
            raise ValueError("PVP_MAX_ACTIVE_ROOMS вне допустимого диапазона")
        if not 1 <= self.pvp_max_total_connections <= PVP_MAX_TOTAL_CONNECTIONS_LIMIT:
            raise ValueError("PVP_MAX_TOTAL_CONNECTIONS вне допустимого диапазона")
        if not 1 <= self.pvp_max_pending_connections <= PVP_MAX_PENDING_CONNECTIONS_LIMIT:
            raise ValueError("PVP_MAX_PENDING_CONNECTIONS вне допустимого диапазона")
        if (
            not math.isfinite(self.pvp_waiting_room_ttl_seconds)
            or self.pvp_waiting_room_ttl_seconds <= 0
            or self.pvp_waiting_room_ttl_seconds > PVP_WAITING_ROOM_TTL_SECONDS_LIMIT
        ):
            raise ValueError("PVP_WAITING_ROOM_TTL_SECONDS вне допустимого диапазона")
        if (
            not math.isfinite(self.pvp_queue_ttl_seconds)
            or self.pvp_queue_ttl_seconds <= 0
            or self.pvp_queue_ttl_seconds > PVP_QUEUE_TTL_SECONDS_LIMIT
        ):
            raise ValueError("PVP_QUEUE_TTL_SECONDS вне допустимого диапазона")
        if self.mode == APP_MODE_ONLINE_DEMO:
            self._validate_online_demo()

    def _validate_online_demo(self) -> None:
        if self.ai_provider != "mock":
            raise ValueError("ONLINE_DEMO требует AI_PROVIDER=mock (без платных AI-вызовов)")
        if self.openai_api_key:
            raise ValueError("ONLINE_DEMO не допускает OPENAI_API_KEY")
        try:
            resolved_db = Path(self.database_path).expanduser().resolve()
        except OSError:
            resolved_db = Path(self.database_path).expanduser()
        if resolved_db == DEFAULT_DATABASE_PATH.resolve() or resolved_db.name == "salttalk.sqlite3":
            raise ValueError(
                "ONLINE_DEMO должен использовать отдельную демонстрационную SQLite, "
                "а не пользовательскую salttalk.sqlite3"
            )
        if not self.require_https:
            raise ValueError("ONLINE_DEMO требует REQUIRE_HTTPS=true (HTTPS/WSS за доверенным proxy)")
        if self.monitoring_test_mode:
            raise ValueError("ONLINE_DEMO требует MONITORING_TEST_MODE=false")
        if _is_weak_secret(self.monitoring_api_token, min_length=ONLINE_DEMO_SECRET_MIN_LENGTH):
            raise ValueError(
                "ONLINE_DEMO требует безопасный MONITORING_API_TOKEN "
                f"(минимум {ONLINE_DEMO_SECRET_MIN_LENGTH} символов, без слабых значений)"
            )
        if _is_weak_secret(self.grafana_admin_password, min_length=GRAFANA_PASSWORD_MIN_LENGTH):
            raise ValueError(
                "ONLINE_DEMO требует безопасный GRAFANA_ADMIN_PASSWORD "
                f"(минимум {GRAFANA_PASSWORD_MIN_LENGTH} символов, без admin/change_me)"
            )
        if _is_weak_secret(self.demo_access_code, min_length=DEMO_ACCESS_CODE_MIN_LENGTH):
            raise ValueError(
                "ONLINE_DEMO требует DEMO_ACCESS_CODE для ограничения доступа приглашённых "
                f"(минимум {DEMO_ACCESS_CODE_MIN_LENGTH} символов, без слабых значений)"
            )
        required_positive = (
            ("USER_RATE_LIMIT_REQUESTS", self.user_rate_limit_requests),
            ("REGISTRATION_RATE_LIMIT_REQUESTS", self.registration_rate_limit_requests),
            ("ACADEMY_MAX_PROFILES_TOTAL", self.academy_max_profiles_total),
            ("PUBLIC_RATE_LIMIT_REQUESTS", self.public_rate_limit_requests),
            ("AUTH_RATE_LIMIT_REQUESTS", self.auth_rate_limit_requests),
            ("PVP_TICKET_RATE_LIMIT_REQUESTS", self.pvp_ticket_rate_limit_requests),
            ("PVP_TICKET_IP_RATE_LIMIT_REQUESTS", self.pvp_ticket_ip_rate_limit_requests),
            ("PVP_ROOM_CREATE_RATE_LIMIT_REQUESTS", self.pvp_room_create_rate_limit_requests),
            ("PVP_WS_CONNECT_RATE_LIMIT_REQUESTS", self.pvp_ws_connect_rate_limit_requests),
            ("PVP_MAX_ACTIVE_ROOMS", self.pvp_max_active_rooms),
            ("PVP_MAX_TOTAL_CONNECTIONS", self.pvp_max_total_connections),
            ("PVP_MAX_PENDING_CONNECTIONS", self.pvp_max_pending_connections),
            ("ACADEMY_MUTATION_RATE_LIMIT_REQUESTS", self.academy_mutation_rate_limit_requests),
        )
        for name, value in required_positive:
            if int(value) <= 0:
                raise ValueError(f"ONLINE_DEMO требует обязательный ресурсный лимит {name} > 0")
        if not self.trusted_proxy_cidrs:
            raise ValueError("ONLINE_DEMO требует явный TRUSTED_PROXY_CIDRS")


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


def _parse_trusted_proxies(raw: str | None) -> tuple[str, ...]:
    if raw is None:
        return DEFAULT_TRUSTED_PROXY_CIDRS
    cleaned = raw.strip()
    if not cleaned:
        return ()
    return tuple(item.strip() for item in cleaned.split(",") if item.strip())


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
    online_flag = _parse_bool(
        "ONLINE_DEMO", _clean(source.get("ONLINE_DEMO")), default=False
    )
    raw_mode = _clean(source.get("SALTALK_MODE")) or (
        APP_MODE_ONLINE_DEMO if online_flag else APP_MODE_LOCAL
    )
    mode = raw_mode.strip().lower().replace("-", "_")
    if mode not in ALLOWED_APP_MODES:
        raise ValueError("SALTALK_MODE должен быть local или online_demo")
    if mode == APP_MODE_ONLINE_DEMO and _clean(source.get("AI_PROVIDER")) is None:
        ai_provider = "mock"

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
        academy_daily_repeat_xp_limit=_parse_bounded_int(
            "ACADEMY_DAILY_REPEAT_XP_LIMIT",
            _clean(source.get("ACADEMY_DAILY_REPEAT_XP_LIMIT")),
            default=ACADEMY_DAILY_REPEAT_XP_LIMIT_DEFAULT,
            minimum=0,
            maximum=ACADEMY_DAILY_REPEAT_XP_LIMIT_MAX,
        ),
        academy_mutation_rate_limit_requests=_parse_bounded_int(
            "ACADEMY_MUTATION_RATE_LIMIT_REQUESTS",
            _clean(source.get("ACADEMY_MUTATION_RATE_LIMIT_REQUESTS")),
            default=ACADEMY_MUTATION_RATE_LIMIT_REQUESTS_DEFAULT,
            minimum=0,
            maximum=ACADEMY_MUTATION_RATE_LIMIT_REQUESTS_LIMIT,
        ),
        academy_mutation_rate_limit_window_seconds=_parse_bounded_int(
            "ACADEMY_MUTATION_RATE_LIMIT_WINDOW_SECONDS",
            _clean(source.get("ACADEMY_MUTATION_RATE_LIMIT_WINDOW_SECONDS")),
            default=ACADEMY_MUTATION_RATE_LIMIT_WINDOW_SECONDS_DEFAULT,
            minimum=1,
            maximum=ACADEMY_MUTATION_RATE_LIMIT_WINDOW_SECONDS_LIMIT,
        ),
        academy_ws_max_message_bytes=_parse_bounded_int(
            "ACADEMY_WS_MAX_MESSAGE_BYTES",
            _clean(source.get("ACADEMY_WS_MAX_MESSAGE_BYTES")),
            default=ACADEMY_WS_MAX_MESSAGE_BYTES_DEFAULT,
            minimum=ACADEMY_WS_MAX_MESSAGE_BYTES_MIN,
            maximum=ACADEMY_WS_MAX_MESSAGE_BYTES_LIMIT,
        ),
        mode=mode,
        trusted_proxy_cidrs=_parse_trusted_proxies(source.get("TRUSTED_PROXY_CIDRS")),
        require_https=_parse_bool(
            "REQUIRE_HTTPS",
            _clean(source.get("REQUIRE_HTTPS")),
            default=False,
        ),
        demo_access_code=_clean(source.get("DEMO_ACCESS_CODE")),
        grafana_admin_password=_clean(source.get("GRAFANA_ADMIN_PASSWORD")),
        registration_rate_limit_requests=_parse_bounded_int(
            "REGISTRATION_RATE_LIMIT_REQUESTS",
            _clean(source.get("REGISTRATION_RATE_LIMIT_REQUESTS")),
            default=REGISTRATION_RATE_LIMIT_REQUESTS_DEFAULT,
            minimum=0,
            maximum=REGISTRATION_RATE_LIMIT_REQUESTS_LIMIT,
        ),
        registration_rate_limit_window_seconds=_parse_bounded_int(
            "REGISTRATION_RATE_LIMIT_WINDOW_SECONDS",
            _clean(source.get("REGISTRATION_RATE_LIMIT_WINDOW_SECONDS")),
            default=REGISTRATION_WINDOW_SECONDS_DEFAULT,
            minimum=1,
            maximum=REGISTRATION_WINDOW_SECONDS_LIMIT,
        ),
        academy_max_profiles_total=_parse_bounded_int(
            "ACADEMY_MAX_PROFILES_TOTAL",
            _clean(source.get("ACADEMY_MAX_PROFILES_TOTAL")),
            default=ACADEMY_MAX_PROFILES_TOTAL_DEFAULT,
            minimum=0,
            maximum=ACADEMY_MAX_PROFILES_TOTAL_LIMIT,
        ),
        public_rate_limit_requests=_parse_bounded_int(
            "PUBLIC_RATE_LIMIT_REQUESTS",
            _clean(source.get("PUBLIC_RATE_LIMIT_REQUESTS")),
            default=PUBLIC_RATE_LIMIT_REQUESTS_DEFAULT,
            minimum=0,
            maximum=PUBLIC_RATE_LIMIT_REQUESTS_LIMIT,
        ),
        public_rate_limit_window_seconds=_parse_bounded_int(
            "PUBLIC_RATE_LIMIT_WINDOW_SECONDS",
            _clean(source.get("PUBLIC_RATE_LIMIT_WINDOW_SECONDS")),
            default=PUBLIC_RATE_LIMIT_WINDOW_SECONDS_DEFAULT,
            minimum=1,
            maximum=PUBLIC_RATE_LIMIT_WINDOW_SECONDS_LIMIT,
        ),
        auth_rate_limit_requests=_parse_bounded_int(
            "AUTH_RATE_LIMIT_REQUESTS",
            _clean(source.get("AUTH_RATE_LIMIT_REQUESTS")),
            default=AUTH_RATE_LIMIT_REQUESTS_DEFAULT,
            minimum=0,
            maximum=AUTH_RATE_LIMIT_REQUESTS_LIMIT,
        ),
        auth_rate_limit_window_seconds=_parse_bounded_int(
            "AUTH_RATE_LIMIT_WINDOW_SECONDS",
            _clean(source.get("AUTH_RATE_LIMIT_WINDOW_SECONDS")),
            default=AUTH_RATE_LIMIT_WINDOW_SECONDS_DEFAULT,
            minimum=1,
            maximum=AUTH_RATE_LIMIT_WINDOW_SECONDS_LIMIT,
        ),
        pvp_ticket_rate_limit_requests=_parse_bounded_int(
            "PVP_TICKET_RATE_LIMIT_REQUESTS",
            _clean(source.get("PVP_TICKET_RATE_LIMIT_REQUESTS")),
            default=PVP_TICKET_RATE_LIMIT_REQUESTS_DEFAULT,
            minimum=0,
            maximum=PVP_TICKET_RATE_LIMIT_REQUESTS_LIMIT,
        ),
        pvp_ticket_rate_limit_window_seconds=_parse_bounded_int(
            "PVP_TICKET_RATE_LIMIT_WINDOW_SECONDS",
            _clean(source.get("PVP_TICKET_RATE_LIMIT_WINDOW_SECONDS")),
            default=PVP_TICKET_RATE_LIMIT_WINDOW_SECONDS_DEFAULT,
            minimum=1,
            maximum=PVP_TICKET_RATE_LIMIT_WINDOW_SECONDS_LIMIT,
        ),
        pvp_ticket_ip_rate_limit_requests=_parse_bounded_int(
            "PVP_TICKET_IP_RATE_LIMIT_REQUESTS",
            _clean(source.get("PVP_TICKET_IP_RATE_LIMIT_REQUESTS")),
            default=PVP_TICKET_IP_RATE_LIMIT_REQUESTS_DEFAULT,
            minimum=0,
            maximum=PVP_TICKET_IP_RATE_LIMIT_REQUESTS_LIMIT,
        ),
        pvp_room_create_rate_limit_requests=_parse_bounded_int(
            "PVP_ROOM_CREATE_RATE_LIMIT_REQUESTS",
            _clean(source.get("PVP_ROOM_CREATE_RATE_LIMIT_REQUESTS")),
            default=PVP_ROOM_CREATE_RATE_LIMIT_REQUESTS_DEFAULT,
            minimum=0,
            maximum=PVP_ROOM_CREATE_RATE_LIMIT_REQUESTS_LIMIT,
        ),
        pvp_room_rate_limit_window_seconds=_parse_bounded_int(
            "PVP_ROOM_RATE_LIMIT_WINDOW_SECONDS",
            _clean(source.get("PVP_ROOM_RATE_LIMIT_WINDOW_SECONDS")),
            default=PVP_ROOM_RATE_LIMIT_WINDOW_SECONDS_DEFAULT,
            minimum=1,
            maximum=PVP_ROOM_RATE_LIMIT_WINDOW_SECONDS_LIMIT,
        ),
        pvp_ws_connect_rate_limit_requests=_parse_bounded_int(
            "PVP_WS_CONNECT_RATE_LIMIT_REQUESTS",
            _clean(source.get("PVP_WS_CONNECT_RATE_LIMIT_REQUESTS")),
            default=PVP_WS_CONNECT_RATE_LIMIT_REQUESTS_DEFAULT,
            minimum=0,
            maximum=PVP_WS_CONNECT_RATE_LIMIT_REQUESTS_LIMIT,
        ),
        pvp_ws_connect_rate_limit_window_seconds=_parse_bounded_int(
            "PVP_WS_CONNECT_RATE_LIMIT_WINDOW_SECONDS",
            _clean(source.get("PVP_WS_CONNECT_RATE_LIMIT_WINDOW_SECONDS")),
            default=PVP_WS_CONNECT_RATE_LIMIT_WINDOW_SECONDS_DEFAULT,
            minimum=1,
            maximum=PVP_WS_CONNECT_RATE_LIMIT_WINDOW_SECONDS_LIMIT,
        ),
        pvp_max_active_rooms=_parse_bounded_int(
            "PVP_MAX_ACTIVE_ROOMS",
            _clean(source.get("PVP_MAX_ACTIVE_ROOMS")),
            default=PVP_MAX_ACTIVE_ROOMS_DEFAULT,
            minimum=1,
            maximum=PVP_MAX_ACTIVE_ROOMS_LIMIT,
        ),
        pvp_max_total_connections=_parse_bounded_int(
            "PVP_MAX_TOTAL_CONNECTIONS",
            _clean(source.get("PVP_MAX_TOTAL_CONNECTIONS")),
            default=PVP_MAX_TOTAL_CONNECTIONS_DEFAULT,
            minimum=1,
            maximum=PVP_MAX_TOTAL_CONNECTIONS_LIMIT,
        ),
        pvp_max_pending_connections=_parse_bounded_int(
            "PVP_MAX_PENDING_CONNECTIONS",
            _clean(source.get("PVP_MAX_PENDING_CONNECTIONS")),
            default=PVP_MAX_PENDING_CONNECTIONS_DEFAULT,
            minimum=1,
            maximum=PVP_MAX_PENDING_CONNECTIONS_LIMIT,
        ),
        pvp_waiting_room_ttl_seconds=_parse_bounded_float(
            "PVP_WAITING_ROOM_TTL_SECONDS",
            _clean(source.get("PVP_WAITING_ROOM_TTL_SECONDS")),
            default=PVP_WAITING_ROOM_TTL_SECONDS_DEFAULT,
            minimum=0.0,
            maximum=PVP_WAITING_ROOM_TTL_SECONDS_LIMIT,
        ),
        pvp_queue_ttl_seconds=_parse_bounded_float(
            "PVP_QUEUE_TTL_SECONDS",
            _clean(source.get("PVP_QUEUE_TTL_SECONDS")),
            default=PVP_QUEUE_TTL_SECONDS_DEFAULT,
            minimum=0.0,
            maximum=PVP_QUEUE_TTL_SECONDS_LIMIT,
        ),
    )
