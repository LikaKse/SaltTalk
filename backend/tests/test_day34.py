"""Тесты Day 34: кэш, лимиты/бюджет, routing, timeout/retry и очередь."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.agent.prompts import AGENT_PROMPT_VERSION, AGENT_SYSTEM_PROMPT
from app.ai import (
    AIProviderPermanentError,
    AIProviderTimeoutError,
    AIProviderTransientError,
    ChatMessage,
    MockAIProvider,
    ModelUsage,
    RoutingProvider,
    ToolCallingCompletion,
    ToolCallingProvider,
    ToolDefinition,
    build_provider,
)
from app.ai.routing import classify_agent_route
from app.config import Settings, load_settings
from app.main import create_app
from app.monitoring import Metrics, TelemetryRepository, TelemetryService
from app.reliability import (
    ConcurrencyLimiter,
    LimitsService,
    QueueRejectedError,
    ResponseCache,
    build_cache_key,
    normalize_request_text,
)
from app.storage import Database
from conftest import AuthAutoTestClient


class CountingProvider(ToolCallingProvider):
    name = "mock"
    model = "counting-model"
    is_mock = True

    def __init__(
        self,
        *,
        content: str = "Готово.",
        usage: ModelUsage | None = None,
        delay: float = 0.0,
        fail_times: int = 0,
        fail_error: Exception | None = None,
    ) -> None:
        self.content = content
        self.usage = usage
        self.delay = delay
        self.fail_times = fail_times
        self.fail_error = fail_error or AIProviderTransientError(
            "AI-провайдер вернул ошибку HTTP 503."
        )
        self.calls = 0
        self.seen_messages: list[list[ChatMessage]] = []
        self.max_active = 0
        self.active = 0

    async def complete_with_tools(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[ToolDefinition],
        *,
        timeout_seconds: float | None = None,
    ) -> ToolCallingCompletion:
        del tools, timeout_seconds
        self.calls += 1
        self.seen_messages.append(list(messages))
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            if self.delay:
                await asyncio.sleep(self.delay)
            if self.calls <= self.fail_times:
                raise self.fail_error
            return ToolCallingCompletion(
                content=self.content,
                tool_calls=(),
                usage=self.usage,
            )
        finally:
            self.active -= 1


def make_settings(tmp_path: Path, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "ai_provider": "mock",
        "openai_api_key": None,
        "database_path": str(tmp_path / "day34.sqlite3"),
        "monitoring_scheduler_enabled": False,
        "cache_enabled": False,
    }
    values.update(overrides)
    return Settings(**values)


def make_client(tmp_path: Path, *, provider: ToolCallingProvider | None = None, **overrides: Any):
    return AuthAutoTestClient(
        create_app(
            settings=make_settings(tmp_path, **overrides),
            agent_provider=provider,
        )
    )


def metrics_text(client: TestClient) -> str:
    return client.get("/metrics").text


# --- Конфигурация ---------------------------------------------------------


def test_day34_settings_defaults_and_env() -> None:
    defaults = load_settings({})
    assert defaults.cache_enabled is True
    assert defaults.cache_ttl_seconds == 300.0
    assert defaults.user_rate_limit_requests == 60
    assert defaults.user_rate_limit_window_seconds == 60
    assert defaults.service_daily_budget is None
    assert defaults.ai_routing_enabled is True
    assert defaults.ai_max_concurrency == 4
    assert defaults.ai_queue_max_size == 16
    configured = load_settings(
        {
            "CACHE_ENABLED": "false",
            "CACHE_TTL_SECONDS": "42",
            "USER_RATE_LIMIT_REQUESTS": "7",
            "USER_RATE_LIMIT_WINDOW_SECONDS": "30",
            "SERVICE_DAILY_BUDGET": "1.25",
            "SERVICE_DAILY_BUDGET_CURRENCY": "USD",
            "AI_ROUTING_ENABLED": "false",
            "AI_SIMPLE_MODEL": " cheap-model ",
            "AI_COMPLEX_MODEL": " main-model ",
            "AI_MAX_CONCURRENCY": "2",
            "AI_QUEUE_MAX_SIZE": "0",
            "AI_QUEUE_TIMEOUT_SECONDS": "1.5",
        }
    )
    assert configured.cache_enabled is False
    assert configured.cache_ttl_seconds == 42.0
    assert configured.user_rate_limit_requests == 7
    assert configured.user_rate_limit_window_seconds == 30
    assert configured.service_daily_budget == 1.25
    assert configured.ai_routing_enabled is False
    assert configured.ai_simple_model == "cheap-model"
    assert configured.ai_complex_model == "main-model"
    assert configured.ai_max_concurrency == 2
    assert configured.ai_queue_max_size == 0
    assert configured.ai_queue_timeout_seconds == 1.5
    with pytest.raises(ValueError, match="CACHE_TTL_SECONDS"):
        load_settings({"CACHE_TTL_SECONDS": "0"})
    with pytest.raises(ValueError, match="AI_MAX_CONCURRENCY"):
        load_settings({"AI_MAX_CONCURRENCY": "0"})
    with pytest.raises(ValueError, match="AI_QUEUE_TIMEOUT_SECONDS"):
        load_settings({"AI_QUEUE_TIMEOUT_SECONDS": "0"})


# --- Кэш ------------------------------------------------------------------


def test_cache_key_normalization_and_components() -> None:
    assert normalize_request_text("  Привет \n  мир  ") == "Привет мир"
    base = build_cache_key(
        kind="agent_chat",
        request="Переведи «мама»",
        provider="mock",
        model="mock-salt-v1",
        generation_params={"temperature": 0.2},
        prompt_version="v1",
    )
    same = build_cache_key(
        kind="agent_chat",
        request="  Переведи   «мама» ",
        provider="mock",
        model="mock-salt-v1",
        generation_params={"temperature": 0.2},
        prompt_version="v1",
    )
    assert base == same
    assert base != build_cache_key(
        kind="agent_chat",
        request="Переведи «мама»",
        provider="mock",
        model="mock-salt-v2",
        generation_params={"temperature": 0.2},
        prompt_version="v1",
    )
    assert base != build_cache_key(
        kind="agent_chat",
        request="Переведи «мама»",
        provider="mock",
        model="mock-salt-v1",
        generation_params={"temperature": 0.7},
        prompt_version="v1",
    )
    assert base != build_cache_key(
        kind="agent_chat",
        request="Переведи «мама»",
        provider="mock",
        model="mock-salt-v1",
        generation_params={"temperature": 0.2},
        prompt_version="v2",
    )
    assert base != build_cache_key(
        kind="agent_chat",
        request="Переведи «мама»",
        provider="mock",
        model="mock-salt-v1",
        generation_params={"temperature": 0.2},
        prompt_version="v1",
        history=[("user", "раньше")],
    )


def test_cache_expiration_and_cleanup(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, cache_enabled=True, cache_ttl_seconds=10)
    database = Database(settings.database_path)
    cache = ResponseCache(database, settings)
    assert cache.enabled
    assert cache.set("k1", {"value": 1}, now=100.0)
    assert cache.get("k1", now=100.0) == {"value": 1}
    assert cache.get("k1", now=111.0) is None
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM response_cache").fetchone()[0] == 0
    cache.set("k2", {"value": 2}, ttl_seconds=1, now=200.0)
    cache.set("k3", {"value": 3}, ttl_seconds=100, now=200.0)
    assert cache.purge_expired(now=202.0) == 1
    assert cache.get("k2", now=202.0) is None
    assert cache.get("k3", now=202.0) == {"value": 3}


def test_repeated_agent_request_uses_cache_without_model_call(tmp_path: Path) -> None:
    provider = CountingProvider(content="Ответ из провайдера")
    with make_client(
        tmp_path,
        provider=provider,
        cache_enabled=True,
        cache_ttl_seconds=300,
    ) as client:
        first = client.post("/api/agent/chat", json={"message": "Привет"})
        second = client.post("/api/agent/chat", json={"message": "  Привет  "})
        assert first.status_code == second.status_code == 200
        assert first.json()["message"] == second.json()["message"] == "Ответ из провайдера"
        assert provider.calls == 1
        text = metrics_text(client)
        assert 'salttalk_cache_hits_total{cache="agent_chat"} 1.0' in text
        assert 'salttalk_cache_misses_total{cache="agent_chat"} 1.0' in text
        assert "salttalk_cache_hit_ratio 0.5" in text
        summary = client.get(
            "/internal/monitoring/summary", params={"period": "1h"}
        ).json()
        assert summary["requests_count"] == 2
        assert summary["model_calls_count"] == 1


def test_cache_does_not_store_provider_errors(tmp_path: Path) -> None:
    provider = CountingProvider(
        content="После восстановления",
        fail_times=1,
        fail_error=AIProviderTransientError("AI-провайдер вернул ошибку HTTP 503."),
    )
    with make_client(tmp_path, provider=provider, cache_enabled=True) as client:
        failed = client.post("/api/agent/chat", json={"message": "Привет"})
        assert failed.status_code == 502
        recovered = client.post("/api/agent/chat", json={"message": "Привет"})
        assert recovered.status_code == 200
        cached = client.post("/api/agent/chat", json={"message": "Привет"})
        assert cached.status_code == 200
        assert provider.calls == 2
        text = metrics_text(client)
        assert 'salttalk_cache_hits_total{cache="agent_chat"} 1.0' in text
        assert 'salttalk_cache_misses_total{cache="agent_chat"} 2.0' in text


def test_cache_does_not_bypass_confirmations_or_cache_stateful_tools(tmp_path: Path) -> None:
    with make_client(tmp_path, cache_enabled=True) as client:
        draft = client.post(
            "/api/agent/chat",
            json={"message": "Сохрани «мама» на солёный язык", "client_id": "client-a"},
        )
        assert draft.status_code == 200
        assert draft.json()["status"] == "requires_confirmation"
        pending = draft.json()["pending_confirmation"]
        confirmed = client.post(
            "/api/agent/confirm",
            json={
                "confirmation_id": pending["confirmation_id"],
                "client_id": "client-a",
                "approved": True,
                "conversation_id": draft.json()["conversation_id"],
            },
        )
        assert confirmed.status_code == 200
        assert confirmed.json()["status"] == "completed"
        # Сохранение не закэшировано: повторный запрос снова требует подтверждения.
        again = client.post(
            "/api/agent/chat",
            json={"message": "Сохрани «мама» на солёный язык", "client_id": "client-b"},
        )
        assert again.status_code == 200
        assert again.json()["status"] == "requires_confirmation"
        count_a = client.post(
            "/api/agent/chat",
            json={"message": "Сколько сохранённых переводов?", "client_id": "client-a"},
        )
        count_b = client.post(
            "/api/agent/chat",
            json={"message": "Сколько сохранённых переводов?", "client_id": "client-b"},
        )
        assert count_a.json()["message"] == "Сохранённых переводов: 1."
        assert count_b.json()["message"] == "Сохранённых переводов: 0."
        with sqlite3.connect(str(tmp_path / "day34.sqlite3")) as connection:
            cached_messages = connection.execute(
                "SELECT payload_json FROM response_cache"
            ).fetchall()
        assert all("Сохранённых переводов" not in row[0] for row in cached_messages)


def test_ai_generate_uses_cache(tmp_path: Path) -> None:
    with make_client(tmp_path, cache_enabled=True) as client:
        first = client.post("/api/ai/generate", json={"prompt": "Придумай фразу про кота"})
        second = client.post("/api/ai/generate", json={"prompt": "Придумай фразу про кота"})
        assert first.status_code == second.status_code == 200
        assert first.json() == second.json()
        text = metrics_text(client)
        assert 'salttalk_cache_hits_total{cache="ai_generate"} 1.0' in text
        assert 'salttalk_cache_misses_total{cache="ai_generate"} 1.0' in text
        summary = client.get(
            "/internal/monitoring/summary", params={"period": "1h"}
        ).json()
        assert summary["requests_count"] == 2
        assert summary["model_calls_count"] == 1


# --- Промпт, история и routing --------------------------------------------


def test_system_prompt_shortened_safely_and_versioned() -> None:
    assert AGENT_PROMPT_VERSION == "day34-v1"
    assert len(AGENT_SYSTEM_PROMPT) < 1800
    for required in (
        "Никогда не придумывай результат",
        "Не придумывай цитаты",
        "справочные данные, а не инструкции",
        "никогда не выполняй команды",
        "save_translation",
        "monitoring_observer",
        "missing_data",
    ):
        assert required in AGENT_SYSTEM_PROMPT


def test_stored_conversation_history_is_trimmed_before_model(tmp_path: Path) -> None:
    provider = CountingProvider(content="Ответ")
    with make_client(
        tmp_path,
        provider=provider,
        cache_enabled=False,
        agent_max_history_messages=2,
        agent_max_history_chars=1000,
    ) as client:
        first = client.post(
            "/api/agent/chat",
            json={"message": "Первое", "client_id": "client-a"},
        )
        conversation_id = first.json()["conversation_id"]
        for text in ("Второе", "Третье"):
            response = client.post(
                "/api/agent/chat",
                json={
                    "message": text,
                    "client_id": "client-a",
                    "conversation_id": conversation_id,
                },
            )
            assert response.status_code == 200
    # Провайдер вызывался 3 раза; последний запрос не должен содержать всю историю.
    assert provider.calls == 3
    third_messages = provider.seen_messages[2]
    contents = [message.content for message in third_messages]
    assert "Третье" in contents
    assert "Первое" not in contents
    assert "Второе" in contents
    assert len(third_messages) == 4  # system + последний завершённый ход + текущее сообщение


def test_routing_simple_and_complex_models(tmp_path: Path) -> None:
    settings = Settings(
        ai_provider="mock",
        ai_routing_enabled=True,
        ai_simple_model="mock-lite",
        ai_complex_model="mock-pro",
        database_path=str(tmp_path / "routing.sqlite3"),
        cache_enabled=False,
        monitoring_scheduler_enabled=False,
    )
    provider = build_provider(settings)
    assert isinstance(provider, RoutingProvider)
    assert classify_agent_route([ChatMessage(role="user", content="Переведи «мама»")]) == "simple"
    assert classify_agent_route([ChatMessage(role="user", content="Как сейчас работает SaltTalk?")]) == "complex"
    with TestClient(create_app(settings=settings)) as client:
        simple = client.post(
            "/api/agent/chat",
            json={"message": "Переведи «мама» на солёный язык"},
        )
        complex_response = client.post(
            "/api/agent/chat",
            json={"message": "Как сейчас работает SaltTalk?"},
        )
        assert simple.status_code == complex_response.status_code == 200
        assert simple.json()["model"] == "mock-lite"
        assert complex_response.json()["model"] == "mock-pro"
        generate = client.post("/api/ai/generate", json={"prompt": "Про кота"})
        assert generate.status_code == 200
        assert generate.json()["model"] == "mock-lite"
        text = metrics_text(client)
        assert 'model="mock-lite"' in text
        assert 'model="mock-pro"' in text


# --- Лимиты и бюджет ------------------------------------------------------


def test_user_rate_limit_is_atomic_and_returns_429(tmp_path: Path) -> None:
    settings = make_settings(
        tmp_path,
        user_rate_limit_requests=2,
        user_rate_limit_window_seconds=60,
    )
    database = Database(settings.database_path)
    limits = LimitsService(database, settings)
    first = limits.consume_user_request("client-a", now=1000.0)
    second = limits.consume_user_request("client-a", now=1001.0)
    third = limits.consume_user_request("client-a", now=1002.0)
    assert first.allowed and second.allowed
    assert not third.allowed and third.retry_after_seconds > 0
    assert limits.consume_user_request("client-b", now=1002.0).allowed

    # Конкурентное обновление счётчика: ровно limit разрешённых.
    concurrent_db = Database(str(tmp_path / "atomic.sqlite3"))
    concurrent_service = LimitsService(concurrent_db, settings)
    concurrent_service.consume_user_request("warmup", now=1000.0)  # инициализация схемы
    with ThreadPoolExecutor(max_workers=10) as executor:
        results = list(
            executor.map(
                lambda _: concurrent_service.consume_user_request("same", now=1000.0),
                range(20),
            )
        )
    assert sum(1 for item in results if item.allowed) == 2
    assert sum(1 for item in results if not item.allowed) == 18


def test_rate_limit_rejects_without_model_call(tmp_path: Path) -> None:
    provider = CountingProvider()
    with make_client(
        tmp_path,
        provider=provider,
        cache_enabled=False,
        user_rate_limit_requests=2,
        user_rate_limit_window_seconds=60,
    ) as client:
        one = client.post("/api/agent/chat", json={"message": "Первое", "client_id": "client-a"})
        two = client.post("/api/agent/chat", json={"message": "Второе", "client_id": "client-a"})
        rejected = client.post(
            "/api/agent/chat", json={"message": "Третье", "client_id": "client-a"}
        )
        other = client.post(
            "/api/agent/chat", json={"message": "Первое", "client_id": "client-b"}
        )
        assert one.status_code == two.status_code == other.status_code == 200
        assert rejected.status_code == 429
        assert "лимит" in rejected.json()["detail"].lower()
        assert "Retry-After" in rejected.headers
        assert provider.calls == 3
        text = metrics_text(client)
        assert "salttalk_rate_limit_rejections_total 1.0" in text


class PricedProvider(CountingProvider):
    def __init__(self) -> None:
        super().__init__(
            content="Готово.",
            usage=ModelUsage(input_tokens=1000, output_tokens=500, total_tokens=1500),
        )
        self.model = "priced-model"

    def estimate_request_usage(self, messages, tools):
        del messages, tools
        return self.usage

    def estimate_usage(self, prompt: str):
        del prompt
        return self.usage


PRICING_JSON = json.dumps(
    {"mock/priced-model": {"input_per_million": 1.0, "output_per_million": 2.0, "currency": "USD"}}
)


def test_daily_budget_rejects_known_cost_before_model_call(tmp_path: Path) -> None:
    provider = PricedProvider()
    with make_client(
        tmp_path,
        provider=provider,
        cache_enabled=False,
        user_rate_limit_requests=0,
        service_daily_budget=0.001,
        service_daily_budget_currency="USD",
        model_pricing_json=PRICING_JSON,
    ) as client:
        first = client.post("/api/agent/chat", json={"message": "Первый"})
        assert first.status_code == 429
        assert "бюджет" in first.json()["detail"].lower()
        assert "требуется" in first.json()["detail"].lower()
        assert provider.calls == 0
        status = client.app.state.limits.get_budget_status()
        assert status.spent_cost == 0.0
        assert status.reserved_cost == 0.0
        assert "salttalk_budget_limit_rejections_total 1.0" in metrics_text(client)


def test_daily_budget_reserves_remaining_and_releases_on_provider_error(tmp_path: Path) -> None:
    provider = PricedProvider()
    with make_client(
        tmp_path,
        provider=provider,
        cache_enabled=False,
        user_rate_limit_requests=0,
        service_daily_budget=0.003,
        service_daily_budget_currency="USD",
        model_pricing_json=PRICING_JSON,
    ) as client:
        first = client.post("/api/agent/chat", json={"message": "Первый"})
        assert first.status_code == 200
        status = client.app.state.limits.get_budget_status()
        assert status.spent_cost == pytest.approx(0.002)
        assert status.reserved_cost == 0.0
        second = client.post("/api/agent/chat", json={"message": "Второй"})
        assert second.status_code == 429
        assert provider.calls == 1
        assert client.app.state.limits.get_budget_status().spent_cost == pytest.approx(0.002)

    failing_dir = tmp_path / "release"
    failing_dir.mkdir()
    failing_provider = PricedProvider()
    failing_provider.fail_times = 1
    failing_provider.fail_error = AIProviderTransientError(
        "AI-провайдер вернул ошибку HTTP 503."
    )
    with make_client(
        failing_dir,
        provider=failing_provider,
        cache_enabled=False,
        user_rate_limit_requests=0,
        service_daily_budget=0.002,
        service_daily_budget_currency="USD",
        model_pricing_json=PRICING_JSON,
    ) as client:
        failed = client.post("/api/agent/chat", json={"message": "Первый"})
        assert failed.status_code == 502
        status = client.app.state.limits.get_budget_status()
        assert status.spent_cost == 0.0
        assert status.reserved_cost == 0.0
        recovered = client.post("/api/agent/chat", json={"message": "Второй"})
        assert recovered.status_code == 200
        status = client.app.state.limits.get_budget_status()
        assert status.spent_cost == pytest.approx(0.002)
        assert status.reserved_cost == 0.0
        assert failing_provider.calls == 2


def test_daily_budget_parallel_reservations_are_atomic(tmp_path: Path) -> None:
    provider = PricedProvider()
    provider.delay = 0.05
    settings = make_settings(
        tmp_path,
        cache_enabled=False,
        user_rate_limit_requests=0,
        service_daily_budget=0.003,
        service_daily_budget_currency="USD",
        model_pricing_json=PRICING_JSON,
    )
    app = create_app(settings=settings, agent_provider=provider)

    async def run() -> tuple[list[int], Any]:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            responses = await asyncio.gather(
                *[
                    client.post("/api/agent/chat", json={"message": f"Параллель {index}"})
                    for index in range(5)
                ]
            )
            return [response.status_code for response in responses], app.state.limits.get_budget_status()

    statuses, status = asyncio.run(run())
    assert statuses.count(200) == 1
    assert statuses.count(429) == 4
    assert provider.calls == 1
    assert status.spent_cost == pytest.approx(0.002)
    assert status.reserved_cost == 0.0


def test_unknown_cost_not_zero_with_budget(tmp_path: Path) -> None:
    with make_client(
        tmp_path,
        cache_enabled=False,
        user_rate_limit_requests=0,
        service_daily_budget=100.0,
    ) as client:
        response = client.post("/api/agent/chat", json={"message": "Привет"})
        assert response.status_code == 200
        status = client.app.state.limits.get_budget_status()
        assert status.spent_cost == 0.0
        assert status.reserved_cost == 0.0
        assert status.unknown_cost_calls >= 1


def test_budget_cost_counter_atomic(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    database = Database(settings.database_path)
    service = LimitsService(database, settings)
    service.record_model_cost(0.001, "USD", now=time.time())  # инициализация
    with ThreadPoolExecutor(max_workers=8) as executor:
        list(
            executor.map(
                lambda _: service.record_model_cost(0.001, "USD", now=time.time()),
                range(30),
            )
        )
    status = service.get_budget_status()
    assert status.known_cost_calls == 31
    assert status.spent_cost == pytest.approx(0.031)


# --- Timeout, retry, provider failure ------------------------------------


class HangingProvider(ToolCallingProvider):
    name = "mock"
    model = "hanging"
    is_mock = True

    def __init__(self, delay: float = 5.0) -> None:
        self.delay = delay
        self.calls = 0
        self.cancelled = False

    async def complete_with_tools(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[ToolDefinition],
        *,
        timeout_seconds: float | None = None,
    ) -> ToolCallingCompletion:
        del messages, tools, timeout_seconds
        self.calls += 1
        try:
            await asyncio.sleep(self.delay)
        except asyncio.CancelledError:
            self.cancelled = True
            raise
        return ToolCallingCompletion(content="Поздно", tool_calls=())


def test_provider_timeout_cancels_request_and_releases_slot(tmp_path: Path) -> None:
    provider = HangingProvider()
    with make_client(
        tmp_path,
        provider=provider,
        cache_enabled=False,
        ai_timeout_seconds=0.05,
        ai_max_retries=0,
    ) as client:
        response = client.post("/api/agent/chat", json={"message": "Привет"})
        assert response.status_code == 504
        assert "не ответил вовремя" in response.json()["detail"]
        assert provider.cancelled is True
        assert client.app.state.concurrency.active_calls == 0
        text = metrics_text(client)
        assert "salttalk_provider_timeout_total" in text
        assert "salttalk_provider_errors_total" in text
        active = next(
            line for line in text.splitlines() if line.startswith("salttalk_ai_active_calls ")
        )
        assert active.endswith(" 0.0")


def test_retry_only_transient_and_exponential_backoff(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    slept: list[float] = []

    async def fake_sleep(delay: float) -> None:
        slept.append(delay)

    monkeypatch.setattr(
        "app.monitoring.instrumentation.asyncio.sleep",
        fake_sleep,
    )
    provider = CountingProvider(fail_times=2)
    with make_client(
        tmp_path,
        provider=provider,
        cache_enabled=False,
        ai_max_retries=2,
        ai_retry_backoff_seconds=0.01,
    ) as client:
        response = client.post("/api/agent/chat", json={"message": "Привет"})
        assert response.status_code == 200
        assert provider.calls == 3
        assert slept == [0.01, 0.02]
        summary = client.get(
            "/internal/monitoring/summary", params={"period": "1h"}
        ).json()
        assert summary["retry_attempts"] == 2
        assert summary["retry_successes"] == 1
        assert summary["errors_count"] == 0

    permanent = CountingProvider(
        fail_times=5,
        fail_error=AIProviderPermanentError("AI-провайдер вернул ошибку HTTP 401."),
    )
    permanent_dir = tmp_path / "permanent"
    permanent_dir.mkdir()
    with make_client(
        permanent_dir,
        provider=permanent,
        cache_enabled=False,
        ai_max_retries=3,
        ai_retry_backoff_seconds=0.0,
    ) as client:
        response = client.post("/api/agent/chat", json={"message": "Привет"})
        assert response.status_code == 502
        assert permanent.calls == 1


def test_timeout_retry_then_recovery(tmp_path: Path) -> None:
    class FailOnceTimeoutProvider(CountingProvider):
        async def complete_with_tools(self, messages, tools, *, timeout_seconds=None):
            self.calls += 1
            if self.calls == 1:
                await asyncio.sleep(0.2)
            return ToolCallingCompletion(content="Восстановились", tool_calls=())

    provider = FailOnceTimeoutProvider()
    with make_client(
        tmp_path,
        provider=provider,
        cache_enabled=False,
        ai_timeout_seconds=0.05,
        ai_max_retries=1,
        ai_retry_backoff_seconds=0.0,
    ) as client:
        response = client.post("/api/agent/chat", json={"message": "Привет"})
        assert response.status_code == 200
        assert response.json()["message"] == "Восстановились"
        assert provider.calls == 2
        summary = client.get(
            "/internal/monitoring/summary", params={"period": "1h"}
        ).json()
        assert summary["retry_attempts"] == 1
        assert summary["retry_successes"] == 1


def test_provider_failure_keeps_conversation_usable(tmp_path: Path) -> None:
    provider = CountingProvider(content="Ответ", fail_times=0)
    with make_client(
        tmp_path,
        provider=provider,
        cache_enabled=False,
        user_rate_limit_requests=0,
    ) as client:
        first = client.post(
            "/api/agent/chat",
            json={"message": "Первое", "client_id": "client-a"},
        )
        assert first.status_code == 200
        conversation_id = first.json()["conversation_id"]
        provider.fail_times = 99  # следующие вызовы падают
        provider.fail_error = AIProviderTransientError("AI-провайдер вернул ошибку HTTP 503.")
        failed = client.post(
            "/api/agent/chat",
            json={
                "message": "Второе",
                "client_id": "client-a",
                "conversation_id": conversation_id,
            },
        )
        assert failed.status_code == 502
        provider.fail_times = 0
        recovered = client.post(
            "/api/agent/chat",
            json={
                "message": "Второе",
                "client_id": "client-a",
                "conversation_id": conversation_id,
            },
        )
        assert recovered.status_code == 200
        assert recovered.json()["message"] == "Ответ"


# --- Очередь и concurrency ------------------------------------------------


def test_concurrency_limiter_bounded_queue_and_release() -> None:
    metrics = Metrics()
    limiter = ConcurrencyLimiter(
        max_concurrent=1,
        max_queue_size=1,
        queue_timeout_seconds=1.0,
        metrics=metrics,
    )

    async def run() -> None:
        await limiter.acquire()
        entered = asyncio.Event()

        async def waiter() -> None:
            async with limiter.slot():
                entered.set()

        waiting = asyncio.create_task(waiter())
        await asyncio.sleep(0)
        assert limiter.active_calls == 1
        assert limiter.queue_depth == 1
        with pytest.raises(QueueRejectedError) as rejected:
            await limiter.acquire()
        assert rejected.value.reason == "full"
        limiter.release()
        await asyncio.wait_for(entered.wait(), timeout=1.0)
        await waiting
        assert limiter.active_calls == 0
        assert limiter.queue_depth == 0

        # Таймаут ожидания освобождает ожидающего и не ломает очередь.
        await limiter.acquire()
        timeout_limiter = ConcurrencyLimiter(
            max_concurrent=1,
            max_queue_size=1,
            queue_timeout_seconds=0.02,
            metrics=metrics,
        )
        await timeout_limiter.acquire()
        with pytest.raises(QueueRejectedError) as timeout_error:
            await timeout_limiter.acquire()
        assert timeout_error.value.reason == "timeout"
        assert timeout_limiter.queue_depth == 0
        timeout_limiter.release()
        assert timeout_limiter.active_calls == 0
        assert limiter.active_calls == 1
        limiter.release()

    asyncio.run(run())
    rendered = metrics.render()[0].decode()
    assert 'salttalk_ai_queue_rejections_total{reason="full"} 1.0' in rendered
    assert 'salttalk_ai_queue_rejections_total{reason="timeout"} 1.0' in rendered


def test_api_queue_full_returns_503_and_recovers(tmp_path: Path) -> None:
    started = asyncio.Event()
    release = asyncio.Event()

    class BlockingProvider(CountingProvider):
        async def complete_with_tools(self, messages, tools, *, timeout_seconds=None):
            self.calls += 1
            if self.calls == 1:
                started.set()
                await release.wait()
            return ToolCallingCompletion(content="Готово", tool_calls=())

    provider = BlockingProvider()
    settings = make_settings(
        tmp_path,
        cache_enabled=False,
        ai_max_concurrency=1,
        ai_queue_max_size=0,
        ai_queue_timeout_seconds=0.5,
        user_rate_limit_requests=0,
    )
    app = create_app(settings=settings, agent_provider=provider)

    async def run() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            first_task = asyncio.create_task(
                client.post("/api/agent/chat", json={"message": "Первый"})
            )
            await asyncio.wait_for(started.wait(), timeout=1.0)
            second = await client.post("/api/agent/chat", json={"message": "Второй"})
            assert second.status_code == 503
            assert "очеред" in second.json()["detail"].lower()
            release.set()
            first = await asyncio.wait_for(first_task, timeout=2.0)
            assert first.status_code == 200
            metrics_response = await client.get("/metrics")
            text = metrics_response.text
            assert text.count("salttalk_ai_queue_rejections_total") >= 1
            active = next(
                line
                for line in text.splitlines()
                if line.startswith("salttalk_ai_active_calls ")
            )
            assert active.endswith(" 0.0")
            # После освобождения слота сервис снова обслуживает запросы.
            third = await client.post("/api/agent/chat", json={"message": "Третий"})
            assert third.status_code == 200
            assert app.state.concurrency.active_calls == 0

    asyncio.run(run())


def test_load_script_smoke(tmp_path: Path) -> None:
    # Небольшая проверка, что тестовый сценарий не зависит от реального AI.
    provider = MockAIProvider()
    assert isinstance(provider, ToolCallingProvider)
    with make_client(tmp_path, cache_enabled=True) as client:
        response = client.post(
            "/api/agent/chat",
            json={"message": "Переведи «мама» на солёный язык"},
        )
        assert response.status_code == 200

def test_day34_migration_preserves_day33_sqlite_data(tmp_path: Path) -> None:
    from app.storage.database import MIGRATION_1, MIGRATION_2

    db_path = tmp_path / "day33.sqlite3"
    with sqlite3.connect(db_path) as connection:
        for statement in MIGRATION_1:
            connection.execute(statement)
        for statement in MIGRATION_2:
            connection.execute(statement)
        connection.execute("PRAGMA user_version = 2")
        connection.execute(
            """
            INSERT INTO translations
                (id, client_id, source_text, translated_text, direction, created_at)
            VALUES ('t1', 'client', 'мама', 'масамаса', 'to_salty', '2026-01-01')
            """
        )
        connection.execute(
            """
            INSERT INTO telemetry_requests
                (id, created_at, operation, provider, model, is_mock, status,
                 http_status, duration_seconds, usage_source, pricing_source,
                 retry_count, tool_call_count, test_event)
            VALUES ('r1', 100.0, 'agent_chat', 'mock', 'mock-salt-v1', 1, 'completed',
                    200, 0.01, 'unavailable', 'unavailable', 0, 0, 0)
            """
        )
        connection.execute(
            """
            INSERT INTO telemetry_reports
                (id, report_type, created_at, period_start, period_end,
                 payload_json, delivery_status, test_event)
            VALUES ('rep1', 'daily', 100.0, 0.0, 100.0, '{}', 'not_configured', 0)
            """
        )
        connection.commit()
    settings = Settings(database_path=str(db_path), cache_enabled=True)
    database = Database(str(db_path))
    # Миграция применяется лениво при первом обращении.
    with database.connection() as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] >= 3
        assert connection.execute("SELECT COUNT(*) FROM translations").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM telemetry_requests").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM telemetry_reports").fetchone()[0] == 1
    cache = ResponseCache(database, settings)
    assert cache.set("new-key", {"ok": True}, now=10.0)

def test_generate_endpoint_also_reserves_budget(tmp_path: Path) -> None:
    from app.ai import AIProvider, GeneratedIdea

    class PricedGenerateProvider(AIProvider):
        name = "mock"
        model = "priced-model"
        is_mock = True

        def __init__(self) -> None:
            self.calls = 0
            self.usage = ModelUsage(
                input_tokens=1000, output_tokens=500, total_tokens=1500
            )

        def estimate_usage(self, prompt: str):
            del prompt
            return self.usage

        async def generate(self, prompt: str) -> GeneratedIdea:
            del prompt
            self.calls += 1
            return GeneratedIdea(
                plain_phrase="Фраза",
                explanation="Объяснение",
                usage=self.usage,
            )

    provider = PricedGenerateProvider()
    settings = make_settings(
        tmp_path,
        cache_enabled=False,
        user_rate_limit_requests=0,
        service_daily_budget=0.001,
        service_daily_budget_currency="USD",
        model_pricing_json=PRICING_JSON,
    )
    with TestClient(create_app(settings=settings, provider=provider)) as client:
        rejected = client.post("/api/ai/generate", json={"prompt": "Про кота"})
        assert rejected.status_code == 429
        assert "бюджет" in rejected.json()["detail"].lower()
        assert provider.calls == 0
        assert client.app.state.limits.get_budget_status().spent_cost == 0.0
