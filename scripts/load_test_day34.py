#!/usr/bin/env python3
"""Локальный детерминированный нагрузочный сценарий Day 34.

Использует только локальный backend в ASGI-режиме, временную SQLite и
Mock/controlled provider. Не обращается к платным AI API, Telegram или Docker
volumes существующего SaltTalk.
"""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.ai import (  # noqa: E402
    AINotConfiguredError,
    AIProviderTimeoutError,
    AIProviderTransientError,
    ChatMessage,
    ModelUsage,
    ToolCallingCompletion,
    ToolCallingProvider,
    ToolDefinition,
)
from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402


class LocalMockProvider(ToolCallingProvider):
    """Управляемый локальный mock без внешней сети и случайных задержек."""

    name = "mock"
    model = "load-test-mock"
    is_mock = True

    def __init__(
        self,
        *,
        content: str = "Готово.",
        delay: float = 0.0,
        usage: ModelUsage | None = None,
        fail_times: int = 0,
        fail_error: Exception | None = None,
        block_events: tuple[asyncio.Event, asyncio.Event] | None = None,
    ) -> None:
        self.content = content
        self.delay = delay
        self.usage = usage
        self.fail_times = fail_times
        self.fail_error = fail_error or AIProviderTransientError(
            "AI-провайдер вернул ошибку HTTP 503."
        )
        self.block_events = block_events
        self.calls = 0
        self.active = 0
        self.max_active = 0
        self.cancelled = False

    def estimate_request_usage(self, messages, tools):
        del messages, tools
        return self.usage

    def estimate_usage(self, prompt: str):
        del prompt
        return self.usage

    async def complete_with_tools(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[ToolDefinition],
        *,
        timeout_seconds: float | None = None,
    ) -> ToolCallingCompletion:
        del messages, tools, timeout_seconds
        self.calls += 1
        call_number = self.calls
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            if self.block_events is not None and call_number == 1:
                started, release = self.block_events
                started.set()
                await release.wait()
            if self.delay:
                await asyncio.sleep(self.delay)
            if call_number <= self.fail_times:
                raise self.fail_error
            return ToolCallingCompletion(
                content=self.content,
                tool_calls=(),
                usage=self.usage,
            )
        except asyncio.CancelledError:
            self.cancelled = True
            raise
        finally:
            self.active -= 1


def parse_metric(text: str, name: str) -> float:
    total = 0.0
    for line in text.splitlines():
        if line.startswith("#") or not line.startswith(name):
            continue
        parts = line.rsplit(" ", 1)
        if len(parts) != 2:
            continue
        try:
            total += float(parts[1])
        except ValueError:
            continue
    return total


async def scenario_cache_and_sequential() -> dict[str, Any]:
    results: dict[str, Any] = {}
    for mode, cache_enabled in (("baseline_no_cache", False), ("day34_cache", True)):
        with tempfile.TemporaryDirectory(prefix="salttalk-load-") as tmp:
            provider = LocalMockProvider()
            settings = Settings(
                ai_provider="mock",
                database_path=str(Path(tmp) / "load.sqlite3"),
                cache_enabled=cache_enabled,
                cache_ttl_seconds=300,
                user_rate_limit_requests=0,
                monitoring_scheduler_enabled=False,
                ai_max_concurrency=4,
                ai_queue_max_size=16,
            )
            app = create_app(settings=settings, agent_provider=provider)
            started = time.perf_counter()
            durations: list[float] = []
            statuses: list[int] = []
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://test",
            ) as client:
                for _ in range(10):
                    call_started = time.perf_counter()
                    response = await client.post(
                        "/api/agent/chat",
                        json={"message": "Повторяющийся запрос", "client_id": "load-user"},
                    )
                    durations.append(time.perf_counter() - call_started)
                    statuses.append(response.status_code)
                elapsed = time.perf_counter() - started
                metrics_text = (await client.get("/metrics")).text
                summary = (
                    await client.get(
                        "/internal/monitoring/summary", params={"period": "1h"}
                    )
                ).json()
            results[mode] = {
                "requests": 10,
                "statuses_ok": sum(1 for code in statuses if code == 200),
                "model_calls": provider.calls,
                "cache_hits": parse_metric(metrics_text, "salttalk_cache_hits_total"),
                "cache_misses": parse_metric(metrics_text, "salttalk_cache_misses_total"),
                "errors": summary["errors_count"],
                "retry_attempts": summary["retry_attempts"],
                "avg_latency_ms": round(sum(durations) / len(durations) * 1000, 3),
                "total_elapsed_ms": round(elapsed * 1000, 3),
                "note": "latency локального mock, не скорость реальной AI-модели",
            }
    return results


async def scenario_parallel_users() -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="salttalk-load-") as tmp:
        provider = LocalMockProvider(delay=0.03)
        settings = Settings(
            ai_provider="mock",
            database_path=str(Path(tmp) / "load.sqlite3"),
            cache_enabled=False,
            user_rate_limit_requests=0,
            monitoring_scheduler_enabled=False,
            ai_max_concurrency=2,
            ai_queue_max_size=32,
            ai_queue_timeout_seconds=2.0,
        )
        app = create_app(settings=settings, agent_provider=provider)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            async def one(user: int, number: int) -> int:
                response = await client.post(
                    "/api/agent/chat",
                    json={
                        "message": f"Параллельный запрос {user}-{number}",
                        "client_id": f"parallel-user-{user}",
                    },
                )
                return response.status_code

            tasks = [
                one(user, number)
                for user in range(5)
                for number in range(4)
            ]
            statuses = await asyncio.gather(*tasks)
            metrics_text = (await client.get("/metrics")).text
            summary = (
                await client.get(
                    "/internal/monitoring/summary", params={"period": "1h"}
                )
            ).json()
        return {
            "requests": len(statuses),
            "statuses_ok": sum(1 for status in statuses if status == 200),
            "model_calls": provider.calls,
            "max_observed_concurrency": provider.max_active,
            "configured_concurrency": 2,
            "errors": summary["errors_count"],
            "avg_latency_ms": None,
            "active_after": parse_metric(metrics_text, "salttalk_ai_active_calls"),
            "queue_after": parse_metric(metrics_text, "salttalk_ai_queue_depth"),
        }


async def scenario_user_limit() -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="salttalk-load-") as tmp:
        provider = LocalMockProvider()
        settings = Settings(
            ai_provider="mock",
            database_path=str(Path(tmp) / "load.sqlite3"),
            cache_enabled=False,
            user_rate_limit_requests=3,
            user_rate_limit_window_seconds=60,
            monitoring_scheduler_enabled=False,
        )
        app = create_app(settings=settings, agent_provider=provider)
        statuses: list[int] = []
        details: list[str] = []
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            for index in range(5):
                response = await client.post(
                    "/api/agent/chat",
                    json={"message": f"Лимит {index}", "client_id": "limit-user"},
                )
                statuses.append(response.status_code)
                if response.status_code != 200:
                    details.append(response.json().get("detail", ""))
            metrics_text = (await client.get("/metrics")).text
        return {
            "requests": 5,
            "statuses": statuses,
            "statuses_ok": sum(1 for code in statuses if code == 200),
            "rejected": sum(1 for code in statuses if code == 429),
            "model_calls": provider.calls,
            "rate_limit_rejections": parse_metric(
                metrics_text, "salttalk_rate_limit_rejections_total"
            ),
            "user_message": details[0] if details else "",
        }


async def scenario_daily_budget() -> dict[str, Any]:
    results: dict[str, Any] = {}
    pricing = json.dumps(
        {
            "mock/load-test-mock": {
                "input_per_million": 1.0,
                "output_per_million": 2.0,
                "currency": "USD",
            }
        }
    )

    async def run_case(
        *,
        budget: float,
        requests_count: int,
        parallel: bool = False,
        delay: float = 0.0,
    ) -> dict[str, Any]:
        with tempfile.TemporaryDirectory(prefix="salttalk-load-") as tmp:
            provider = LocalMockProvider(
                delay=delay,
                usage=ModelUsage(input_tokens=1000, output_tokens=500, total_tokens=1500),
            )
            settings = Settings(
                ai_provider="mock",
                database_path=str(Path(tmp) / "load.sqlite3"),
                cache_enabled=False,
                user_rate_limit_requests=0,
                service_daily_budget=budget,
                service_daily_budget_currency="USD",
                model_pricing_json=pricing,
                monitoring_scheduler_enabled=False,
            )
            app = create_app(settings=settings, agent_provider=provider)
            statuses: list[int] = []
            details: list[str] = []
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://test",
            ) as client:
                if parallel:
                    responses = await asyncio.gather(
                        *[
                            client.post(
                                "/api/agent/chat",
                                json={"message": f"Бюджет параллельно {index}"},
                            )
                            for index in range(requests_count)
                        ]
                    )
                else:
                    responses = [
                        await client.post(
                            "/api/agent/chat",
                            json={"message": f"Бюджет {index}"},
                        )
                        for index in range(requests_count)
                    ]
                for response in responses:
                    statuses.append(response.status_code)
                    if response.status_code == 429:
                        details.append(response.json().get("detail", ""))
                metrics_text = (await client.get("/metrics")).text
                budget_status = app.state.limits.get_budget_status()
            return {
                "requests": requests_count,
                "statuses": statuses,
                "statuses_ok": sum(1 for code in statuses if code == 200),
                "rejected_429": sum(1 for code in statuses if code == 429),
                "model_calls": provider.calls,
                "spent_cost_usd": round(budget_status.spent_cost, 6),
                "reserved_cost_usd": round(budget_status.reserved_cost, 6),
                "budget_usd": budget_status.budget,
                "exhausted": budget_status.exhausted,
                "budget_rejections": parse_metric(
                    metrics_text, "salttalk_budget_limit_rejections_total"
                ),
                "user_message": details[0] if details else "",
            }

    results["too_small_budget_rejected_before_call"] = await run_case(
        budget=0.001, requests_count=1
    )
    results["partial_budget_sequential"] = await run_case(
        budget=0.003, requests_count=2
    )
    results["partial_budget_parallel"] = await run_case(
        budget=0.003, requests_count=5, parallel=True, delay=0.05
    )
    return results


async def scenario_timeout() -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="salttalk-load-") as tmp:
        provider = LocalMockProvider(delay=1.0)
        settings = Settings(
            ai_provider="mock",
            database_path=str(Path(tmp) / "load.sqlite3"),
            cache_enabled=False,
            user_rate_limit_requests=0,
            ai_timeout_seconds=0.05,
            ai_max_retries=0,
            monitoring_scheduler_enabled=False,
        )
        app = create_app(settings=settings, agent_provider=provider)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            response = await client.post(
                "/api/agent/chat", json={"message": "Таймаут"}
            )
            metrics_text = (await client.get("/metrics")).text
            errors = (
                await client.get("/internal/monitoring/errors", params={"period": "1h"})
            ).json()
        return {
            "status": response.status_code,
            "detail": response.json().get("detail", ""),
            "cancelled": provider.cancelled,
            "model_calls": provider.calls,
            "provider_timeouts": parse_metric(
                metrics_text, "salttalk_provider_timeout_total"
            ),
            "error_types": [item["error_type"] for item in errors.get("model_errors", [])],
            "active_after": parse_metric(metrics_text, "salttalk_ai_active_calls"),
        }


async def scenario_provider_failure_and_retry() -> dict[str, Any]:
    result: dict[str, Any] = {}
    with tempfile.TemporaryDirectory(prefix="salttalk-load-") as tmp:
        provider = LocalMockProvider(fail_times=2)
        settings = Settings(
            ai_provider="mock",
            database_path=str(Path(tmp) / "load.sqlite3"),
            cache_enabled=False,
            user_rate_limit_requests=0,
            ai_max_retries=2,
            ai_retry_backoff_seconds=0.0,
            monitoring_scheduler_enabled=False,
        )
        app = create_app(settings=settings, agent_provider=provider)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            response = await client.post("/api/agent/chat", json={"message": "Retry"})
            summary = (
                await client.get("/internal/monitoring/summary", params={"period": "1h"})
            ).json()
            metrics_text = (await client.get("/metrics")).text
        result["transient_retry_recovery"] = {
            "status": response.status_code,
            "model_calls": provider.calls,
            "retry_attempts": summary["retry_attempts"],
            "retry_successes": summary["retry_successes"],
            "provider_errors": parse_metric(
                metrics_text, "salttalk_provider_errors_total"
            ),
        }

    with tempfile.TemporaryDirectory(prefix="salttalk-load-") as tmp:
        provider = LocalMockProvider(
            fail_times=10,
            fail_error=AINotConfiguredError(
                "AI-провайдер openai не настроен: задайте OPENAI_API_KEY."
            ),
        )
        settings = Settings(
            ai_provider="mock",
            database_path=str(Path(tmp) / "load.sqlite3"),
            cache_enabled=False,
            user_rate_limit_requests=0,
            ai_max_retries=2,
            ai_retry_backoff_seconds=0.0,
            monitoring_scheduler_enabled=False,
        )
        app = create_app(settings=settings, agent_provider=provider)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            response = await client.post("/api/agent/chat", json={"message": "Unavailable"})
            errors = (
                await client.get("/internal/monitoring/errors", params={"period": "1h"})
            ).json()
        result["provider_unavailable"] = {
            "status": response.status_code,
            "detail": response.json().get("detail", ""),
            "model_calls": provider.calls,
            "not_retried": provider.calls == 1,
            "error_types": [item["error_type"] for item in errors.get("model_errors", [])],
        }
    return result


async def scenario_queue_overflow_and_recovery() -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="salttalk-load-") as tmp:
        started = asyncio.Event()
        release = asyncio.Event()
        provider = LocalMockProvider(block_events=(started, release))
        settings = Settings(
            ai_provider="mock",
            database_path=str(Path(tmp) / "load.sqlite3"),
            cache_enabled=False,
            user_rate_limit_requests=0,
            monitoring_scheduler_enabled=False,
            ai_max_concurrency=1,
            ai_queue_max_size=0,
            ai_queue_timeout_seconds=0.2,
        )
        app = create_app(settings=settings, agent_provider=provider)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            first_task = asyncio.create_task(
                client.post("/api/agent/chat", json={"message": "Первый"})
            )
            await asyncio.wait_for(started.wait(), timeout=1.0)
            rejected = await client.post("/api/agent/chat", json={"message": "Второй"})
            release.set()
            first = await asyncio.wait_for(first_task, timeout=2.0)
            metrics_text = (await client.get("/metrics")).text
            after = await client.post("/api/agent/chat", json={"message": "Третий"})
        return {
            "first_status": first.status_code,
            "queue_rejection_status": rejected.status_code,
            "queue_rejection_detail": rejected.json().get("detail", ""),
            "queue_rejections": parse_metric(
                metrics_text, "salttalk_ai_queue_rejections_total"
            ),
            "active_after": parse_metric(metrics_text, "salttalk_ai_active_calls"),
            "queue_after": parse_metric(metrics_text, "salttalk_ai_queue_depth"),
            "recovery_status": after.status_code,
            "model_calls": provider.calls,
        }


async def scenario_recovery_after_failure() -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="salttalk-load-") as tmp:
        provider = LocalMockProvider(fail_times=1)
        settings = Settings(
            ai_provider="mock",
            database_path=str(Path(tmp) / "load.sqlite3"),
            cache_enabled=False,
            user_rate_limit_requests=0,
            ai_max_retries=0,
            monitoring_scheduler_enabled=False,
        )
        app = create_app(settings=settings, agent_provider=provider)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            failed = await client.post("/api/agent/chat", json={"message": "Сбой"})
            recovered = await client.post("/api/agent/chat", json={"message": "Восстановление"})
            summary = (
                await client.get("/internal/monitoring/summary", params={"period": "1h"})
            ).json()
        return {
            "failed_status": failed.status_code,
            "recovery_status": recovered.status_code,
            "model_calls": provider.calls,
            "requests_recorded": summary["requests_count"],
            "errors_recorded": summary["errors_count"],
            "error_rate": summary["error_rate"],
        }


async def main() -> dict[str, Any]:
    report: dict[str, Any] = {
        "mode": "local mock/controlled provider, temp SQLite, no external AI",
        "scenarios": {},
    }
    report["scenarios"]["sequential_and_cache"] = await scenario_cache_and_sequential()
    report["scenarios"]["parallel_users"] = await scenario_parallel_users()
    report["scenarios"]["user_limit"] = await scenario_user_limit()
    report["scenarios"]["daily_budget"] = await scenario_daily_budget()
    report["scenarios"]["provider_timeout"] = await scenario_timeout()
    report["scenarios"]["provider_failure_and_retry"] = (
        await scenario_provider_failure_and_retry()
    )
    report["scenarios"]["queue_overflow"] = await scenario_queue_overflow_and_recovery()
    report["scenarios"]["recovery"] = await scenario_recovery_after_failure()
    return report


if __name__ == "__main__":
    result = asyncio.run(main())
    print(json.dumps(result, ensure_ascii=False, indent=2))
