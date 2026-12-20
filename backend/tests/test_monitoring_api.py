"""Тесты API телеметрии, Observer, отчётов, алертов и controlled failure."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.ai import (
    AIProviderError,
    ChatMessage,
    ModelUsage,
    OpenAIProvider,
    ToolCallingCompletion,
    ToolCallingProvider,
    ToolCallRequest,
    ToolDefinition,
)
from app.config import Settings
from app.main import create_app
from app.monitoring import (
    AgentObserver,
    AlertService,
    Metrics,
    ObserverArgs,
    TelegramNotifier,
    TelemetryRepository,
    TelemetryService,
    generate_daily_report,
)
from app.storage import Database
from conftest import AuthAutoTestClient


class ScriptedProvider(ToolCallingProvider):
    name = "mock"
    model = "scripted-monitoring"
    is_mock = True

    def __init__(self, outcomes: Sequence[Any]) -> None:
        self.outcomes = list(outcomes)
        self.calls = 0

    @property
    def notice(self) -> str:
        return "Тестовый mock-провайдер: AI-модель не вызывалась."

    async def complete_with_tools(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[ToolDefinition],
        *,
        timeout_seconds: float | None = None,
    ) -> ToolCallingCompletion:
        del messages, tools, timeout_seconds
        self.calls += 1
        outcome = self.outcomes[min(self.calls - 1, len(self.outcomes) - 1)]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def tool_turn(call_id: str, name: str, arguments: dict[str, Any]) -> ToolCallingCompletion:
    return ToolCallingCompletion(
        content=None,
        tool_calls=(
            ToolCallRequest(
                id=call_id,
                name=name,
                arguments_json=json.dumps(arguments, ensure_ascii=False),
            ),
        ),
    )


def final_turn(content: str) -> ToolCallingCompletion:
    return ToolCallingCompletion(content=content, tool_calls=())


def make_settings(tmp_path: Path, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "ai_provider": "mock",
        "openai_api_key": None,
        "database_path": str(tmp_path / "monitoring-api.sqlite3"),
        "cache_enabled": False,
        "user_rate_limit_requests": 0,
    }
    values.update(overrides)
    return Settings(**values)


def make_client(
    tmp_path: Path,
    *,
    provider: ToolCallingProvider | None = None,
    **overrides: Any,
) -> TestClient:
    return AuthAutoTestClient(
        create_app(settings=make_settings(tmp_path, **overrides), agent_provider=provider)
    )


def metric_lines(metrics_text: str, metric_name: str) -> list[str]:
    return [
        line
        for line in metrics_text.splitlines()
        if line.startswith(f"{metric_name}{{")
        and not line.endswith("_created")
    ]


def test_agent_api_usage_cost_metrics_and_telemetry_endpoints(tmp_path: Path) -> None:
    usage_prompts = iter(
        [
            {
                "choices": [
                    {
                        "message": {
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call-1",
                                    "type": "function",
                                    "function": {
                                        "name": "translate_text",
                                        "arguments": json.dumps({"text": "мама"}),
                                    },
                                }
                            ],
                        }
                    }
                ],
                "usage": {
                    "prompt_tokens": 100,
                    "completion_tokens": 20,
                    "total_tokens": 120,
                },
            },
            {
                "choices": [
                    {"message": {"content": "Готово: масамаса"}}
                ],
                "usage": {
                    "prompt_tokens": 50,
                    "completion_tokens": 10,
                    "total_tokens": 60,
                },
            },
        ]
    )
    seen_payloads: list[dict[str, Any]] = []

    def llm_handler(request: httpx.Request) -> httpx.Response:
        seen_payloads.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json=next(usage_prompts))

    settings = make_settings(
        tmp_path,
        model_pricing_json=json.dumps(
            {
                "openai/test-model": {
                    "input_per_million": 1.0,
                    "output_per_million": 2.0,
                    "currency": "USD",
                }
            }
        ),
    )
    marker = "СЕКРЕТНЫЙ_ТЕКСТ_ЗАПРОСА_123"

    async def run() -> dict[str, Any]:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(llm_handler)
        ) as llm_client:
            provider = OpenAIProvider(
                api_key="test-key",
                model="test-model",
                base_url="https://ai.example.test/v1",
                timeout_seconds=10,
                http_client=llm_client,
            )
            app = create_app(settings=settings, provider=provider)
            api_transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=api_transport,
                base_url="http://test",
            ) as client:
                chat = await client.post(
                    "/api/agent/chat",
                    json={"message": f"Переведи «мама» {marker}"},
                )
                assert chat.status_code == 200
                assert chat.json()["status"] == "completed"
                assert chat.json()["tool_calls"][0]["tool"] == "translate_text"

                metrics_response = await client.get("/metrics")
                summary = await client.get(
                    "/internal/monitoring/summary",
                    params={"period": "1h"},
                )
                expensive = await client.get(
                    "/internal/monitoring/requests/expensive",
                    params={"period": "1h", "limit": 5},
                )
                slowest = await client.get(
                    "/internal/monitoring/requests/slowest",
                    params={"period": "1h", "limit": 5},
                )
                tools = await client.get(
                    "/internal/monitoring/tools",
                    params={"period": "1h"},
                )
                errors = await client.get(
                    "/internal/monitoring/errors",
                    params={"period": "1h"},
                )
                requests_list = await client.get(
                    "/internal/monitoring/requests",
                    params={"period": "1h", "limit": 10},
                )
                invalid_period = await client.get(
                    "/internal/monitoring/summary",
                    params={"period": "30d"},
                )
                invalid_limit = await client.get(
                    "/internal/monitoring/requests",
                    params={"limit": 999},
                )
                invalid_range = await client.get(
                    "/internal/monitoring/summary",
                    params={
                        "start": "2026-01-01T00:00:00+00:00",
                        "end": "2026-01-09T00:00:00+00:00",
                    },
                )
                return {
                    "metrics": metrics_response,
                    "summary": summary,
                    "expensive": expensive,
                    "slowest": slowest,
                    "tools": tools,
                    "errors": errors,
                    "requests": requests_list,
                    "invalid_period": invalid_period,
                    "invalid_limit": invalid_limit,
                    "invalid_range": invalid_range,
                    "marker": marker,
                }

    result = asyncio.run(run())
    assert len(seen_payloads) == 2
    assert result["metrics"].status_code == 200
    metrics_text = result["metrics"].text
    token_lines = metric_lines(metrics_text, "salttalk_model_tokens_total")
    assert any('direction="input"' in line and " 150.0" in line for line in token_lines)
    assert any('direction="output"' in line and " 30.0" in line for line in token_lines)
    assert metric_lines(metrics_text, "salttalk_model_estimated_cost_total")
    assert 'price_source="configured"' in metrics_text
    assert "http_request_duration_seconds" in metrics_text
    assert result["marker"] not in metrics_text

    summary_response = result["summary"]
    assert summary_response.status_code == 200
    summary = summary_response.json()
    assert summary["period"]["label"] == "1h"
    assert summary["requests_count"] == 1
    assert summary["model_calls_count"] == 2
    assert summary["input_tokens"] == 150
    assert summary["output_tokens"] == 30
    assert summary["total_tokens"] == 180
    assert summary["estimated_cost"] == pytest.approx(0.00021)
    assert summary["currency"] == "USD"
    assert summary["pricing_source"] == "configured"
    assert summary["avg_response_time_seconds"] is not None
    assert summary["max_response_time_seconds"] is not None
    assert summary["errors_count"] == 0
    assert summary["missing_data"] == []

    expensive = result["expensive"]
    assert expensive.status_code == 200
    expensive_body = expensive.json()
    assert expensive_body["cost_available"] is True
    assert len(expensive_body["items"]) == 1
    assert expensive_body["items"][0]["estimated_cost"] == pytest.approx(0.00021)
    assert expensive_body["items"][0]["currency"] == "USD"
    assert "message" not in expensive_body["items"][0]
    assert result["marker"] not in expensive.text

    slowest = result["slowest"]
    assert slowest.status_code == 200
    assert len(slowest.json()["items"]) == 1

    tools_response = result["tools"]
    assert tools_response.status_code == 200
    tools_body = tools_response.json()
    assert tools_body["total_calls"] == 1
    assert tools_body["successes"] == 1
    assert tools_body["items"][0]["tool"] == "translate_text"

    errors_response = result["errors"]
    assert errors_response.status_code == 200
    errors_body = errors_response.json()
    assert errors_body["errors_count"] == 0
    assert errors_body["error_rate"] == 0.0

    requests_response = result["requests"]
    assert requests_response.status_code == 200
    requests_body = requests_response.json()
    assert requests_body["count"] == 1
    item = requests_body["items"][0]
    assert item["input_tokens"] == 150
    assert item["estimated_cost"] == pytest.approx(0.00021)
    assert "message" not in item and "prompt" not in item
    assert result["marker"] not in requests_response.text

    assert result["invalid_period"].status_code == 422
    assert result["invalid_limit"].status_code == 422
    assert result["invalid_range"].status_code == 422


def test_unknown_usage_and_cost_via_metrics_api(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        response = client.post(
            "/api/agent/chat",
            json={"message": "Переведи «мама» на солёный язык"},
        )
        assert response.status_code == 200
        summary = client.get("/internal/monitoring/summary", params={"period": "1h"})
        assert summary.status_code == 200
        body = summary.json()
        assert body["input_tokens"] is None
        assert body["output_tokens"] is None
        assert body["total_tokens"] is None
        assert body["estimated_cost"] is None
        assert body["currency"] is None
        assert body["pricing_source"] == "unavailable"
        assert body["cost"]["available"] is False
        assert "usage_unavailable" in body["missing_data"]
        assert "estimated_cost_unavailable" in body["missing_data"]

        metrics_text = client.get("/metrics").text
        assert "salttalk_model_usage_unavailable_total" in metrics_text
        assert 'reason="usage_missing"' in metrics_text
        assert "salttalk_model_cost_unavailable_total" in metrics_text
        assert 'reason="usage_unavailable"' in metrics_text
        assert not metric_lines(metrics_text, "salttalk_model_estimated_cost_total")


def test_metrics_and_observer_api_require_token_when_configured(tmp_path: Path) -> None:
    token = "monitoring-test-token-123"
    with make_client(tmp_path, monitoring_api_token=token) as client:
        assert client.get("/metrics").status_code == 401
        assert client.get(
            "/internal/monitoring/summary", params={"period": "1h"}
        ).status_code == 401
        assert client.get(
            "/metrics", headers={"Authorization": f"Bearer {token}"}
        ).status_code == 200
        assert client.get(
            "/metrics", headers={"X-Monitoring-Token": token}
        ).status_code == 200
        assert client.get(
            "/internal/monitoring/summary",
            params={"period": "1h"},
            headers={"Authorization": f"Bearer {token}"},
        ).status_code == 200


def test_retry_success_and_failure_metrics(tmp_path: Path) -> None:
    provider = ScriptedProvider(
        [
            AIProviderError("AI-провайдер вернул ошибку HTTP 503."),
            final_turn("Готово после повтора"),
        ]
    )
    with make_client(
        tmp_path,
        provider=provider,
        ai_max_retries=1,
        ai_retry_backoff_seconds=0.0,
    ) as client:
        response = client.post(
            "/api/agent/chat",
            json={"message": "Привет"},
        )
        assert response.status_code == 200
        assert response.json()["message"] == "Готово после повтора"
        assert provider.calls == 2
        summary = client.get(
            "/internal/monitoring/summary", params={"period": "1h"}
        ).json()
        assert summary["requests_count"] == 1
        assert summary["model_calls_count"] == 2
        assert summary["errors_count"] == 0
        assert summary["retry_attempts"] == 1
        assert summary["retry_successes"] == 1
        assert summary["retry_failures"] == 0
        metrics_text = client.get("/metrics").text
        assert metric_lines(metrics_text, "salttalk_model_retry_attempts_total")
        assert any(
            'outcome="success"' in line
            for line in metric_lines(
                metrics_text, "salttalk_model_retry_outcomes_total"
            )
        )
        errors = client.get(
            "/internal/monitoring/errors", params={"period": "1h"}
        ).json()
        assert errors["model_errors"][0]["error_type"] == "provider_http_error"

    failing_provider = ScriptedProvider(
        [AIProviderError("AI-провайдер вернул ошибку HTTP 500.")]
    )
    failing_dir = tmp_path / "failing"
    failing_dir.mkdir()
    with make_client(
        failing_dir,
        provider=failing_provider,
        ai_max_retries=1,
        ai_retry_backoff_seconds=0.0,
    ) as client:
        response = client.post(
            "/api/agent/chat",
            json={"message": "Привет"},
        )
        assert response.status_code == 502
        assert failing_provider.calls == 2
        summary = client.get(
            "/internal/monitoring/summary", params={"period": "1h"}
        ).json()
        assert summary["requests_count"] == 1
        assert summary["errors_count"] == 1
        assert summary["error_rate"] == 1.0
        assert summary["model_calls_count"] == 2
        assert summary["retry_attempts"] == 1
        assert summary["retry_failures"] == 1
        assert summary["retry_successes"] == 0
        metrics_text = client.get("/metrics").text
        assert any(
            'outcome="failure"' in line
            for line in metric_lines(
                metrics_text, "salttalk_model_retry_outcomes_total"
            )
        )
        errors = client.get(
            "/internal/monitoring/errors", params={"period": "1h"}
        ).json()
        assert errors["errors_count"] == 1
        assert errors["request_errors"][0]["error_type"] == "provider_http_error"
        assert errors["request_errors"][0]["stage"] == "model_call"


def test_tool_metrics_for_unknown_and_save_execution(tmp_path: Path) -> None:
    provider = ScriptedProvider(
        [
            tool_turn("call-1", "unknown_tool", {"x": 1}),
            final_turn("Инструмент недоступен"),
        ]
    )
    with make_client(tmp_path, provider=provider) as client:
        response = client.post("/api/agent/chat", json={"message": "Вызови неизвестное"})
        assert response.status_code == 200
        tools = client.get(
            "/internal/monitoring/tools", params={"period": "1h"}
        ).json()
        assert tools["total_calls"] == 1
        assert tools["errors"] == 1
        assert tools["items"][0]["tool"] == "unknown"
        assert tools["items"][0]["errors_by_code"] == {"unknown_tool": 1}
        errors = client.get(
            "/internal/monitoring/errors", params={"period": "1h"}
        ).json()
        assert errors["tool_errors"]

    with make_client(tmp_path) as client:
        chat = client.post(
            "/api/agent/chat",
            json={
                "message": "Сохрани «мама» на солёный язык",
                "client_id": "client-monitor",
            },
        )
        assert chat.status_code == 200
        pending = chat.json()["pending_confirmation"]
        tools_before = client.get(
            "/internal/monitoring/tools", params={"period": "1h"}
        ).json()
        save_before = next(
            item for item in tools_before["items"] if item["tool"] == "save_translation"
        )
        assert save_before["pending_confirmation"] == 1
        assert save_before["successes"] == 0
        confirmed = client.post(
            "/api/agent/confirm",
            json={
                "confirmation_id": pending["confirmation_id"],
                "client_id": "client-monitor",
                "approved": True,
                "conversation_id": chat.json()["conversation_id"],
            },
        )
        assert confirmed.status_code == 200
        tools_after = client.get(
            "/internal/monitoring/tools", params={"period": "1h"}
        ).json()
        save_after = next(
            item for item in tools_after["items"] if item["tool"] == "save_translation"
        )
        assert save_after["pending_confirmation"] == 1
        assert save_after["successes"] == 1
        metrics_text = client.get("/metrics").text
        assert any(
            'status="pending_confirmation"' in line
            for line in metric_lines(metrics_text, "salttalk_tool_calls_total")
        )
        assert any(
            'status="ok"' in line
            for line in metric_lines(metrics_text, "salttalk_tool_calls_total")
        )


def test_observer_tool_mock_scenarios_and_missing_data(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        # Недостаточно данных: запросов ещё нет.
        empty = client.post(
            "/api/agent/chat",
            json={"message": "Сколько токенов потрачено сегодня?"},
        )
        assert empty.status_code == 200
        empty_body = empty.json()
        trace = empty_body["tool_calls"][0]
        assert trace["tool"] == "monitoring_observer"
        assert trace["status"] == "ok"
        assert trace["result"]["facts"]["requests_count"] == 0
        assert "no_requests_in_period" in trace["result"]["missing_data"]
        assert "Период:" in empty_body["message"]
        assert "Недостающие данные" in empty_body["message"]

        # Два обычных запроса с инструментом.
        first = client.post(
            "/api/agent/chat",
            json={"message": "Переведи «мама» на солёный язык"},
        )
        second = client.post(
            "/api/agent/chat",
            json={"message": "Переведи «рама» на солёный язык"},
        )
        assert first.status_code == 200 and second.status_code == 200

        before_report = client.get(
            "/internal/monitoring/summary", params={"period": "1h"}
        ).json()
        report = client.post(
            "/api/agent/chat",
            json={"message": "Как сервис работал за последний час?"},
        )
        assert report.status_code == 200
        report_body = report.json()
        trace = report_body["tool_calls"][0]
        assert trace["tool"] == "monitoring_observer"
        assert trace["status"] == "ok"
        facts = trace["result"]["facts"]
        assert facts["requests_count"] == before_report["requests_count"]
        assert facts["requests_count"] >= 2
        assert facts["tool_calls_count"] == before_report["tool_calls_count"]
        assert "Период:" in report_body["message"]
        assert f"Запросов: {before_report['requests_count']}" in report_body["message"]
        assert "Токены:" in report_body["message"]
        assert "Недостающие данные" in report_body["message"]

        # Самые дорогие запросы: цена не настроена — честно сообщаем.
        expensive = client.post(
            "/api/agent/chat",
            json={"message": "Какие запросы были самыми дорогими?"},
        )
        assert expensive.status_code == 200
        expensive_body = expensive.json()
        trace = expensive_body["tool_calls"][0]
        assert trace["tool"] == "monitoring_observer"
        assert trace["result"]["report_type"] == "expensive"
        assert trace["result"]["facts"]["cost_available"] is False
        assert "стоимост" in expensive_body["message"].lower()

        # Сравнение с предыдущим периодом.
        comparison = client.post(
            "/api/agent/chat",
            json={"message": "Что изменилось по сравнению с предыдущим периодом?"},
        )
        assert comparison.status_code == 200
        comparison_body = comparison.json()
        assert comparison_body["tool_calls"][0]["result"]["report_type"] == "comparison"
        assert "Сравнение" in comparison_body["message"]


def test_observer_report_types_use_real_data(tmp_path: Path) -> None:
    settings = make_settings(
        tmp_path,
        model_pricing_json=json.dumps(
            {
                "openai/test-model": {
                    "input_per_million": 1.0,
                    "output_per_million": 2.0,
                    "currency": "USD",
                }
            }
        ),
    )
    database = Database(settings.database_path)
    telemetry = TelemetryService(
        repository=TelemetryRepository(database),
        settings=settings,
        metrics=Metrics(),
    )
    # Успешный запрос с usage и инструментом.
    ctx = telemetry.start_context("agent_chat")
    telemetry.record_model_call(
        ctx,
        provider="openai",
        model="test-model",
        is_mock=False,
        duration_seconds=0.5,
        status="ok",
        usage=ModelUsage(input_tokens=100, output_tokens=20, total_tokens=120),
    )
    telemetry.record_tool_call(
        ctx,
        tool="translate_text",
        status="ok",
        duration_seconds=0.05,
    )
    telemetry.finalize_request(
        ctx,
        provider="openai",
        model="test-model",
        is_mock=False,
        status="completed",
        http_status=200,
        duration_seconds=0.7,
    )
    # Ошибочный запрос.
    err_ctx = telemetry.start_context("agent_chat")
    telemetry.record_model_call(
        err_ctx,
        provider="openai",
        model="test-model",
        is_mock=False,
        duration_seconds=0.2,
        status="error",
        usage=None,
        error_type="provider_http_error",
        error_stage="model_call",
    )
    telemetry.record_error(
        err_ctx,
        stage="model_call",
        error_type="provider_http_error",
        operation="agent_chat",
    )
    telemetry.finalize_request(
        err_ctx,
        provider="openai",
        model="test-model",
        is_mock=False,
        status="error",
        http_status=502,
        duration_seconds=0.3,
    )
    observer = AgentObserver(telemetry)
    summary = observer.build_report(ObserverArgs(report_type="summary", period="1h"))
    assert summary["source"] == "telemetry_api"
    assert summary["period"]["label"] == "1h"
    assert summary["facts"]["requests_count"] == 2
    assert summary["facts"]["errors_count"] == 1
    assert summary["facts"]["error_rate"] == pytest.approx(0.5)
    assert summary["facts"]["total_tokens"] == 120
    assert summary["facts"]["estimated_cost"] == pytest.approx(0.00014)
    expensive = observer.build_report(
        ObserverArgs(report_type="expensive", period="1h", limit=3)
    )
    assert expensive["facts"]["items"][0]["estimated_cost"] == pytest.approx(0.00014)
    assert expensive["facts"]["items"][0]["currency"] == "USD"
    slowest = observer.build_report(ObserverArgs(report_type="slowest", period="1h"))
    assert slowest["facts"]["items"][0]["duration_seconds"] == pytest.approx(0.7)
    tools = observer.build_report(ObserverArgs(report_type="tools", period="1h"))
    assert tools["facts"]["total_calls"] == 1
    assert tools["facts"]["items"][0]["tool"] == "translate_text"
    errors = observer.build_report(ObserverArgs(report_type="errors", period="1h"))
    assert errors["facts"]["errors_count"] == 1
    assert errors["facts"]["error_rate"] == pytest.approx(0.5)
    assert errors["facts"]["request_errors"]
    full = observer.build_report(
        ObserverArgs(report_type="full", period="1h", limit=2)
    )
    assert full["facts"]["summary"]["requests_count"] == 2
    assert full["facts"]["tools"][0]["tool"] == "translate_text"


def test_daily_report_local_save_and_telegram_delivery(tmp_path: Path) -> None:
    settings = make_settings(
        tmp_path,
        model_pricing_json=json.dumps(
            {
                "openai/test-model": {
                    "input_per_million": 1.0,
                    "output_per_million": 2.0,
                    "currency": "USD",
                }
            }
        ),
    )
    database = Database(settings.database_path)
    telemetry = TelemetryService(
        repository=TelemetryRepository(database),
        settings=settings,
        metrics=Metrics(),
    )
    now = 1_800_000_000.0
    ctx = telemetry.start_context("agent_chat")
    telemetry.record_model_call(
        ctx,
        provider="openai",
        model="test-model",
        is_mock=False,
        duration_seconds=0.5,
        status="ok",
        usage=ModelUsage(input_tokens=1_000, output_tokens=500, total_tokens=1_500),
    )
    telemetry.record_tool_call(
        ctx,
        tool="translate_text",
        status="ok",
        duration_seconds=0.01,
    )
    telemetry.finalize_request(
        ctx,
        provider="openai",
        model="test-model",
        is_mock=False,
        status="completed",
        http_status=200,
        duration_seconds=0.6,
    )
    # created_at использует time.time(); для отчёта с fixed now используем
    # события в пределах 24 часов от текущего времени.
    now = time_now = __import__("time").time()
    report = asyncio.run(
        generate_daily_report(
            telemetry=telemetry,
            notifier=TelegramNotifier(bot_token=None, chat_id=None),
            settings=settings,
            now=now,
        )
    )
    assert report["delivery_status"] == "not_configured"
    assert report["delivery_error"] == "telegram_credentials_not_configured"
    payload = report["payload"]
    assert payload["report_type"] == "daily"
    assert payload["requests_count"] == 1
    assert payload["tokens"]["total"] == 1_500
    assert payload["cost"]["estimated_cost"] == pytest.approx(0.002)
    assert payload["cost"]["currency"] == "USD"
    assert payload["avg_response_time_seconds"] == pytest.approx(0.5)
    assert payload["max_response_time_seconds"] == pytest.approx(0.5)
    assert payload["error_rate"] == 0.0
    assert payload["retries"]["attempts"] == 0
    assert payload["expensive_requests"]
    assert payload["slowest_requests"]
    assert payload["tools"][0]["tool"] == "translate_text"
    assert "SaltTalk — ежедневный отчёт" in report["text"]
    assert "Запросов: 1" in report["text"]
    assert "Оценочная стоимость" in report["text"]

    saved = telemetry.get_reports()
    assert saved["count"] == 1
    assert saved["items"][0]["delivery_status"] == "not_configured"

    # Telegram доставка через httpx.MockTransport, без реального запроса.
    captured: list[dict[str, Any]] = []
    token = "test-telegram-token"

    def telegram_handler(request: httpx.Request) -> httpx.Response:
        captured.append(
            {
                "url": str(request.url),
                "payload": json.loads(request.content.decode("utf-8")),
            }
        )
        return httpx.Response(200, json={"ok": True})

    async def deliver() -> dict[str, Any]:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(telegram_handler)
        ) as client:
            notifier = TelegramNotifier(
                bot_token=token,
                chat_id="12345",
                http_client=client,
            )
            return await generate_daily_report(
                telemetry=telemetry,
                notifier=notifier,
                settings=settings,
                now=now,
            )

    delivered = asyncio.run(deliver())
    assert delivered["delivery_status"] == "delivered"
    assert delivered["delivery_error"] is None
    assert len(captured) == 1
    assert captured[0]["payload"]["chat_id"] == "12345"
    assert "SaltTalk — ежедневный отчёт" in captured[0]["payload"]["text"]
    assert token not in json.dumps(delivered["payload"])
    assert token not in (delivered["delivery_error"] or "")
    del time_now


def test_alert_thresholds_events_and_dedupe(tmp_path: Path) -> None:
    class FixedClock:
        def __init__(self, now: float) -> None:
            self.now = now

        def __call__(self) -> float:
            return self.now

    class RecordingNotifier:
        def __init__(self) -> None:
            self.messages: list[str] = []

        async def send_text(self, text: str):
            from app.monitoring.telegram import DeliveryResult

            self.messages.append(text)
            return DeliveryResult(status="delivered", error=None)

    now = 1_800_000_000.0
    clock = FixedClock(now)
    settings = make_settings(
        tmp_path,
        ai_provider="mock",
        alert_error_rate_threshold=0.25,
        alert_response_time_seconds=0.05,
        alert_daily_budget=1.0,
        alert_currency="USD",
        alert_window_minutes=60,
        alert_cooldown_seconds=300,
        model_pricing_json=json.dumps(
            {
                "openai/priced": {
                    "input_per_million": 1.0,
                    "output_per_million": 0.0,
                    "currency": "USD",
                }
            }
        ),
    )
    database = Database(settings.database_path)
    telemetry = TelemetryService(
        repository=TelemetryRepository(database),
        settings=settings,
        metrics=Metrics(),
        clock=clock,
    )
    notifier = RecordingNotifier()
    alert_service = AlertService(
        telemetry=telemetry,
        settings=settings,
        notifier=notifier,  # type: ignore[arg-type]
        clock=clock,
    )
    # Успешный запрос с ненулевой стоимостью 2.0 USD (2M input tokens).
    ok_ctx = telemetry.start_context("agent_chat")
    telemetry.record_model_call(
        ok_ctx,
        provider="openai",
        model="priced",
        is_mock=False,
        duration_seconds=0.2,
        status="ok",
        usage=ModelUsage(input_tokens=2_000_000, output_tokens=0, total_tokens=2_000_000),
    )
    telemetry.finalize_request(
        ok_ctx,
        provider="openai",
        model="priced",
        is_mock=False,
        status="completed",
        http_status=200,
        duration_seconds=0.2,
    )
    # Ошибочный запрос, чтобы error rate был 0.5.
    err_ctx = telemetry.start_context("agent_chat")
    telemetry.record_model_call(
        err_ctx,
        provider="openai",
        model="priced",
        is_mock=False,
        duration_seconds=0.01,
        status="error",
        usage=None,
        error_type="provider_http_error",
        error_stage="model_call",
    )
    telemetry.record_error(
        err_ctx,
        stage="model_call",
        error_type="provider_http_error",
        operation="agent_chat",
    )
    telemetry.finalize_request(
        err_ctx,
        provider="openai",
        model="priced",
        is_mock=False,
        status="error",
        http_status=502,
        duration_seconds=0.01,
    )

    alerts = asyncio.run(alert_service.evaluate(now=now))
    alert_types = {alert["alert_type"] for alert in alerts}
    assert "error_rate_spike" in alert_types
    assert "response_time_spike" in alert_types
    assert "daily_budget_exceeded" in alert_types
    assert len(notifier.messages) == len(alerts)
    for alert in alerts:
        assert alert["test_event"] is False
        assert alert["actual_value"] is not None
        assert alert["threshold"] is not None
        assert alert["message"]
        assert alert["delivery_status"] == "delivered"

    error_alert = next(a for a in alerts if a["alert_type"] == "error_rate_spike")
    assert error_alert["actual_value"] == pytest.approx(0.5)
    assert error_alert["threshold"] == pytest.approx(0.25)
    budget_alert = next(a for a in alerts if a["alert_type"] == "daily_budget_exceeded")
    assert budget_alert["actual_value"] == pytest.approx(2.0)
    assert budget_alert["threshold"] == pytest.approx(1.0)
    assert budget_alert["currency"] == "USD"

    # Повторный опрос в пределах cooldown не создаёт дубликаты и не шлёт повторно.
    repeated = asyncio.run(alert_service.evaluate(now=now))
    assert repeated == []
    assert telemetry.get_alerts()["count"] == len(alerts)


def test_controlled_failure_observer_alert_and_isolation(tmp_path: Path) -> None:
    with make_client(
        tmp_path,
        monitoring_test_mode=True,
        alert_error_rate_threshold=0.1,
        alert_response_time_seconds=0.005,
        alert_window_minutes=60,
        alert_cooldown_seconds=3600,
    ) as client:
        # Несколько нормальных запросов.
        for text in ("мама", "рама"):
            response = client.post(
                "/api/agent/chat",
                json={"message": f"Переведи «{text}» на солёный язык"},
            )
            assert response.status_code == 200
        normal_summary = client.get(
            "/internal/monitoring/summary", params={"period": "1h"}
        ).json()
        assert normal_summary["requests_count"] == 2

        error_event = client.post(
            "/internal/monitoring/simulate",
            json={"kind": "error"},
        )
        assert error_event.status_code == 200
        assert error_event.json()["test_event"] is True
        assert error_event.json()["status"] == "error"

        delay_event = client.post(
            "/internal/monitoring/simulate",
            json={"kind": "delay", "delay_seconds": 0.06},
        )
        assert delay_event.status_code == 200
        assert delay_event.json()["test_event"] is True
        assert delay_event.json()["duration_seconds"] >= 0.05

        # Тестовые события не попадают в обычную статистику.
        normal_after = client.get(
            "/internal/monitoring/summary", params={"period": "1h"}
        ).json()
        assert normal_after["requests_count"] == 2
        assert normal_after["errors_count"] == 0
        with_tests = client.get(
            "/internal/monitoring/summary",
            params={"period": "1h", "include_test_events": True},
        ).json()
        assert with_tests["requests_count"] == 4
        assert with_tests["errors_count"] == 1
        assert with_tests["error_rate"] == pytest.approx(0.25)
        assert with_tests["max_response_time_seconds"] >= 0.05

        metrics_text = client.get("/metrics").text
        assert 'test_event="true"' in metrics_text
        assert 'test_event="false"' in metrics_text
        assert "salttalk_synthetic_events_total" in metrics_text
        assert any(
            'kind="error"' in line
            for line in metric_lines(metrics_text, "salttalk_synthetic_events_total")
        )
        assert any(
            'kind="delay"' in line
            for line in metric_lines(metrics_text, "salttalk_synthetic_events_total")
        )

        # Observer получает реальные метрики через инструмент и видит тестовые события.
        observer_response = client.post(
            "/api/agent/chat",
            json={"message": "Как сервис работал за последний час с тестовыми событиями?"},
        )
        assert observer_response.status_code == 200
        observer_body = observer_response.json()
        trace = observer_body["tool_calls"][0]
        assert trace["tool"] == "monitoring_observer"
        assert trace["status"] == "ok"
        assert trace["result"]["include_test_events"] is True
        facts = trace["result"]["facts"]
        assert facts["requests_count"] == 4
        assert facts["errors_count"] == 1
        assert facts["error_rate"] == pytest.approx(0.25)
        assert facts["max_response_time_seconds"] >= 0.05
        assert "Период:" in observer_body["message"]
        assert "Ошибок: 1" in observer_body["message"]
        assert "25.00%" in observer_body["message"]

        # Формирование алерта по тестовым событиям (отдельно помечено test_event=true).
        alerts_response = client.post(
            "/internal/monitoring/alerts/evaluate",
            params={"include_test_events": True},
        )
        assert alerts_response.status_code == 200
        alerts_body = alerts_response.json()
        assert alerts_body["count"] >= 1
        alert_types = {item["alert_type"] for item in alerts_body["alerts"]}
        assert "error_rate_spike" in alert_types
        assert "response_time_spike" in alert_types
        assert all(item["test_event"] is True for item in alerts_body["alerts"])
        alerts_list = client.get("/internal/monitoring/alerts").json()
        assert alerts_list["count"] >= 1


def test_reports_and_simulation_disabled_behavior(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        assert (
            client.post(
                "/internal/monitoring/simulate",
                json={"kind": "error"},
            ).status_code
            == 404
        )
        report = client.post("/internal/monitoring/reports/daily")
        assert report.status_code == 200
        body = report.json()
        assert body["delivery_status"] == "not_configured"
        assert body["payload"]["requests_count"] == 0
        reports = client.get("/internal/monitoring/reports").json()
        assert reports["count"] == 1


def test_metrics_api_rejects_invalid_and_oversized_queries(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        assert (
            client.get(
                "/internal/monitoring/summary",
                params={"period": "30d"},
            ).status_code
            == 422
        )
        assert (
            client.get(
                "/internal/monitoring/summary",
                params={
                    "start": "2026-01-01T00:00:00Z",
                    "end": "2026-01-09T00:00:00Z",
                },
            ).status_code
            == 422
        )
        assert (
            client.get(
                "/internal/monitoring/summary",
                params={"start": "2026-01-01T00:00:00Z"},
            ).status_code
            == 422
        )
        assert (
            client.get(
                "/internal/monitoring/requests",
                params={"limit": 1000},
            ).status_code
            == 422
        )
        assert (
            client.get(
                "/internal/monitoring/requests/expensive",
                params={"limit": 50},
            ).status_code
            == 422
        )
