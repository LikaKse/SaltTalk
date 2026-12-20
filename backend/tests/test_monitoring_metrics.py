"""Тесты метрик стоимости, usage, времени, инструментов и отсутствия ложных значений."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from pathlib import Path

import httpx
import pytest

from app.ai import ModelUsage, OpenAIProvider
from app.config import Settings, load_settings
from app.monitoring import Metrics, ModelPricing, TelemetryRepository, TelemetryService
from app.storage import Database, SCHEMA_VERSION, SQLiteStorage


def _metric_sample_lines(metrics: Metrics, metric_name: str) -> list[str]:
    text = metrics.render()[0].decode("utf-8")
    return [
        line
        for line in text.splitlines()
        if line.startswith(f"{metric_name}{{") and not line.endswith("_created")
    ]


def _service(tmp_path: Path, **overrides):
    settings_values = {
        "ai_provider": "mock",
        "openai_api_key": None,
        "database_path": str(tmp_path / "monitoring.sqlite3"),
    }
    settings_values.update(overrides)
    settings = Settings(**settings_values)
    database = Database(settings.database_path)
    repository = TelemetryRepository(database)
    metrics = Metrics()
    telemetry = TelemetryService(
        repository=repository,
        settings=settings,
        metrics=metrics,
    )
    return settings, database, repository, metrics, telemetry


def test_pricing_calculation_and_unknown_cost() -> None:
    pricing = ModelPricing.from_json(
        json.dumps(
            {
                "openai/gpt-4o-mini": {
                    "input_per_million": 0.15,
                    "output_per_million": 0.6,
                    "currency": "USD",
                }
            }
        )
    )
    usage = ModelUsage(input_tokens=1_000, output_tokens=500, total_tokens=1_500)
    estimate = pricing.estimate(provider="openai", model="gpt-4o-mini", usage=usage)
    assert estimate.pricing_source == "configured"
    assert estimate.currency == "USD"
    assert estimate.estimated_cost == pytest.approx(0.00045)
    assert estimate.reason is None

    no_usage = pricing.estimate(provider="openai", model="gpt-4o-mini", usage=None)
    assert no_usage.estimated_cost is None
    assert no_usage.currency is None
    assert no_usage.pricing_source == "unavailable"
    assert no_usage.reason == "usage_unavailable"

    partial_usage = pricing.estimate(
        provider="openai",
        model="gpt-4o-mini",
        usage=ModelUsage(input_tokens=10, total_tokens=10),
    )
    assert partial_usage.estimated_cost is None
    assert partial_usage.reason == "usage_incomplete"

    no_price = pricing.estimate(
        provider="openai",
        model="other-model",
        usage=usage,
    )
    assert no_price.estimated_cost is None
    assert no_price.pricing_source == "unavailable"
    assert no_price.reason == "price_unavailable"

    zero_price = ModelPricing.from_json(
        json.dumps(
            {
                "openai/free": {
                    "input_per_million": 0,
                    "output_per_million": 0,
                    "currency": "USD",
                }
            }
        )
    ).estimate(
        provider="openai",
        model="free",
        usage=ModelUsage(input_tokens=10, output_tokens=10, total_tokens=20),
    )
    assert zero_price.estimated_cost == 0.0
    assert zero_price.pricing_source == "configured"

    with pytest.raises(ValueError):
        ModelPricing.from_json("not-json")
    with pytest.raises(ValueError):
        ModelPricing.from_json('{"openai/x":{"input_per_million":-1,"output_per_million":1,"currency":"USD"}}')


def test_model_pricing_config_env_validation() -> None:
    configured = load_settings(
        {
            "MODEL_PRICING_JSON": json.dumps(
                {
                    "openai/gpt-4o-mini": {
                        "input_per_million": 0.15,
                        "output_per_million": 0.6,
                        "currency": "USD",
                    }
                }
            )
        }
    )
    assert "gpt-4o-mini" in configured.model_pricing_json
    with pytest.raises(ValueError):
        load_settings({"MODEL_PRICING_JSON": "{bad"})
    with pytest.raises(ValueError):
        load_settings(
            {
                "MODEL_PRICING_JSON": json.dumps(
                    {
                        "openai/x": {
                            "input_per_million": -1,
                            "output_per_million": 1,
                            "currency": "USD",
                        }
                    }
                )
            }
        )


def test_openai_provider_parses_usage_for_tools_and_generate() -> None:
    usage_payload = {
        "prompt_tokens": 100,
        "completion_tokens": 20,
        "total_tokens": 120,
    }
    captured_payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured_payloads.append(body)
        content = (
            json.dumps(
                {"plain_phrase": "Кот", "explanation": "Смысл"},
                ensure_ascii=False,
            )
            if "response_format" in body
            else None
        )
        message: dict = {"content": content}
        if "response_format" not in body:
            message = {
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
        return httpx.Response(
            200,
            json={"choices": [{"message": message}], "usage": usage_payload},
        )

    async def run() -> tuple[object, object]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAIProvider(
                api_key="test-key",
                model="test-model",
                base_url="https://ai.example.test/v1",
                http_client=client,
            )
            idea = await provider.generate("Придумай фразу")
            completion = await provider.complete_with_tools(
                [],
                [],
            )
            return idea, completion

    idea, completion = asyncio.run(run())
    assert idea.usage == ModelUsage(input_tokens=100, output_tokens=20, total_tokens=120)
    assert completion.usage == ModelUsage(
        input_tokens=100,
        output_tokens=20,
        total_tokens=120,
    )


def test_provider_without_usage_returns_none_instead_of_zero() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "Ответ"}}]},
        )

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAIProvider(
                api_key="test-key",
                model="test-model",
                base_url="https://ai.example.test/v1",
                http_client=client,
            )
            return await provider.complete_with_tools([], [])

    completion = asyncio.run(run())
    assert completion.usage is None


def test_telemetry_tokens_cost_timing_and_prometheus_metrics(tmp_path: Path) -> None:
    _, _, _, metrics, telemetry = _service(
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
    context = telemetry.start_context("agent_chat")
    telemetry.record_model_call(
        context,
        provider="openai",
        model="test-model",
        is_mock=False,
        duration_seconds=0.25,
        status="ok",
        usage=ModelUsage(input_tokens=100, output_tokens=20, total_tokens=120),
        attempt=1,
    )
    telemetry.record_model_call(
        context,
        provider="openai",
        model="test-model",
        is_mock=False,
        duration_seconds=0.1,
        status="ok",
        usage=ModelUsage(input_tokens=50, output_tokens=10, total_tokens=60),
        attempt=1,
    )
    telemetry.record_tool_call(
        context,
        tool="translate_text",
        status="ok",
        duration_seconds=0.02,
    )
    telemetry.finalize_request(
        context,
        provider="openai",
        model="test-model",
        is_mock=False,
        status="completed",
        http_status=200,
        duration_seconds=0.5,
    )

    summary = telemetry.get_summary(period="1h")
    assert summary["requests_count"] == 1
    assert summary["model_calls_count"] == 2
    assert summary["input_tokens"] == 150
    assert summary["output_tokens"] == 30
    assert summary["total_tokens"] == 180
    assert summary["estimated_cost"] == pytest.approx(0.00021)
    assert summary["currency"] == "USD"
    assert summary["pricing_source"] == "configured"
    assert summary["cost"]["available"] is True
    assert summary["tokens"]["available"] is True
    assert summary["missing_data"] == []
    assert summary["avg_response_time_seconds"] == pytest.approx(0.175)
    assert summary["max_response_time_seconds"] == pytest.approx(0.25)
    assert summary["avg_request_duration_seconds"] == pytest.approx(0.5)
    assert summary["tool_calls_count"] == 1

    token_lines = _metric_sample_lines(metrics, "salttalk_model_tokens_total")
    assert any('direction="input"' in line and " 150.0" in line for line in token_lines)
    assert any('direction="output"' in line and " 30.0" in line for line in token_lines)
    cost_lines = _metric_sample_lines(metrics, "salttalk_model_estimated_cost_total")
    assert any('currency="USD"' in line and 'price_source="configured"' in line for line in cost_lines)
    assert any(
        line.startswith("salttalk_model_request_duration_seconds_count")
        for line in metrics.render()[0].decode().splitlines()
    )
    assert _metric_sample_lines(metrics, "salttalk_tool_calls_total")
    assert _metric_sample_lines(metrics, "salttalk_agent_requests_total")
    assert _metric_sample_lines(metrics, "salttalk_http_request_duration_seconds") == []


def test_unknown_usage_and_cost_are_marked_unavailable_not_zero(tmp_path: Path) -> None:
    _, _, repository, metrics, telemetry = _service(
        tmp_path,
        model_pricing_json=json.dumps(
            {
                "mock/mock-salt-v1": {
                    "input_per_million": 1.0,
                    "output_per_million": 2.0,
                    "currency": "USD",
                }
            }
        ),
    )
    context = telemetry.start_context("agent_chat")
    telemetry.record_model_call(
        context,
        provider="mock",
        model="mock-salt-v1",
        is_mock=True,
        duration_seconds=0.01,
        status="ok",
        usage=None,
    )
    telemetry.record_tool_call(
        context,
        tool="translate_text",
        status="ok",
        duration_seconds=0.001,
    )
    telemetry.finalize_request(
        context,
        provider="mock",
        model="mock-salt-v1",
        is_mock=True,
        status="completed",
        http_status=200,
        duration_seconds=0.02,
    )
    summary = telemetry.get_summary(period="1h")
    assert summary["input_tokens"] is None
    assert summary["output_tokens"] is None
    assert summary["total_tokens"] is None
    assert summary["estimated_cost"] is None
    assert summary["currency"] is None
    assert summary["pricing_source"] == "unavailable"
    assert summary["cost"]["available"] is False
    assert summary["tokens"]["available"] is False
    assert "usage_unavailable" in summary["missing_data"]
    assert "estimated_cost_unavailable" in summary["missing_data"]

    usage_lines = _metric_sample_lines(metrics, "salttalk_model_usage_unavailable_total")
    assert any('reason="usage_missing"' in line for line in usage_lines)
    cost_unavailable = _metric_sample_lines(
        metrics, "salttalk_model_cost_unavailable_total"
    )
    assert any('reason="usage_unavailable"' in line for line in cost_unavailable)
    # Нулевая стоимость не должна появляться как подтверждённая.
    assert _metric_sample_lines(metrics, "salttalk_model_estimated_cost_total") == []

    calls = repository.model_calls_for_request(context.request_id)
    assert calls[0]["estimated_cost"] is None
    assert calls[0]["currency"] is None
    assert calls[0]["pricing_source"] == "unavailable"
    assert calls[0]["input_tokens"] is None


def test_pricing_missing_with_usage_marks_cost_unavailable(tmp_path: Path) -> None:
    _, _, _, metrics, telemetry = _service(tmp_path, model_pricing_json="{}")
    context = telemetry.start_context("ai_generate")
    telemetry.record_model_call(
        context,
        provider="openai",
        model="unpriced",
        is_mock=False,
        duration_seconds=0.1,
        status="ok",
        usage=ModelUsage(input_tokens=100, output_tokens=20, total_tokens=120),
    )
    telemetry.finalize_request(
        context,
        provider="openai",
        model="unpriced",
        is_mock=False,
        status="completed",
        http_status=200,
        duration_seconds=0.2,
    )
    summary = telemetry.get_summary(period="1h")
    assert summary["total_tokens"] == 120
    assert summary["estimated_cost"] is None
    assert summary["cost"]["available"] is False
    assert summary["pricing_source"] == "unavailable"
    assert "estimated_cost_unavailable" in summary["missing_data"]
    lines = _metric_sample_lines(metrics, "salttalk_model_cost_unavailable_total")
    assert any('reason="price_unavailable"' in line for line in lines)


def test_retry_attempts_and_unknown_tool_error_metrics(tmp_path: Path) -> None:
    _, _, _, metrics, telemetry = _service(tmp_path)
    context = telemetry.start_context("agent_chat")
    telemetry.record_model_call(
        context,
        provider="mock",
        model="retry-model",
        is_mock=True,
        duration_seconds=0.01,
        status="error",
        usage=None,
        attempt=1,
        error_type="provider_http_error",
        error_stage="model_call",
    )
    telemetry.record_retry_attempt(
        context,
        provider="mock",
        model="retry-model",
        is_mock=True,
    )
    telemetry.record_model_call(
        context,
        provider="mock",
        model="retry-model",
        is_mock=True,
        duration_seconds=0.01,
        status="ok",
        usage=None,
        attempt=2,
    )
    telemetry.record_retry_outcome(
        context,
        provider="mock",
        model="retry-model",
        is_mock=True,
        outcome="success",
    )
    telemetry.record_error(
        context,
        stage="model_call",
        error_type="provider_http_error",
        operation="agent_chat",
    )
    telemetry.record_tool_call(
        context,
        tool="not_registered_tool",
        status="error",
        duration_seconds=0.001,
        error_code="unknown_tool",
    )
    telemetry.finalize_request(
        context,
        provider="mock",
        model="retry-model",
        is_mock=True,
        status="completed",
        http_status=200,
        duration_seconds=0.05,
    )
    summary = telemetry.get_summary(period="1h")
    assert summary["model_calls_count"] == 2
    assert summary["retry_attempts"] == 1
    assert summary["retry_successes"] == 1
    assert summary["retry_failures"] == 0
    assert summary["tool_calls_count"] == 1
    assert summary["errors_count"] == 0

    retry_lines = _metric_sample_lines(metrics, "salttalk_model_retry_attempts_total")
    assert retry_lines
    outcome_lines = _metric_sample_lines(metrics, "salttalk_model_retry_outcomes_total")
    assert any('outcome="success"' in line for line in outcome_lines)
    error_lines = _metric_sample_lines(metrics, "salttalk_errors_total")
    assert any('stage="model_call"' in line for line in error_lines)
    tool_error_lines = _metric_sample_lines(metrics, "salttalk_tool_errors_total")
    assert any('error_code="unknown_tool"' in line for line in tool_error_lines)
    tool_lines = _metric_sample_lines(metrics, "salttalk_tool_calls_total")
    assert any('tool="unknown"' in line and 'status="error"' in line for line in tool_lines)

    tool_stats = telemetry.get_tool_stats(period="1h")
    assert tool_stats["total_calls"] == 1
    assert tool_stats["errors"] == 1
    assert tool_stats["items"][0]["tool"] == "unknown"
    assert tool_stats["items"][0]["errors_by_code"] == {"unknown_tool": 1}


def test_migration_v1_to_v2_preserves_existing_data(tmp_path: Path) -> None:
    from app.storage.database import MIGRATION_1

    db_path = tmp_path / "v1.sqlite3"
    with sqlite3.connect(db_path) as connection:
        for statement in MIGRATION_1:
            connection.execute(statement)
        connection.execute("PRAGMA user_version = 1")
        connection.execute(
            """
            INSERT INTO translations
                (id, client_id, source_text, translated_text, direction, created_at)
            VALUES ('old-id', 'client-old', 'мама', 'масамаса', 'to_salty', '2026-01-01T00:00:00+00:00')
            """
        )
        connection.commit()

    database = Database(str(db_path))
    storage = SQLiteStorage(database)
    assert storage.count_translations("client-old") == 1
    with sqlite3.connect(db_path) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        old_row = connection.execute(
            "SELECT source_text, translated_text FROM translations WHERE id = 'old-id'"
        ).fetchone()
    assert version == SCHEMA_VERSION == 11
    assert {
        "telemetry_requests",
        "telemetry_model_calls",
        "telemetry_tool_calls",
        "telemetry_alerts",
        "telemetry_reports",
        "response_cache",
        "request_rate_limits",
        "daily_budget_usage",
    } <= tables
    assert old_row == ("мама", "масамаса")

    telemetry = TelemetryService(
        repository=TelemetryRepository(database),
        settings=Settings(
            ai_provider="mock",
            database_path=str(db_path),
            model_pricing_json="{}",
        ),
        metrics=Metrics(),
    )
    summary = telemetry.get_summary(period="1h")
    assert summary["requests_count"] == 0
    assert storage.count_translations("client-old") == 1


def test_telemetry_schema_and_events_do_not_store_user_text_or_ids(tmp_path: Path) -> None:
    settings, database, _, _, telemetry = _service(tmp_path)
    secret_marker = "USER_SECRET_MARKER_12345"
    conversation_marker = "conv-secret-marker-123"
    client_marker = "client-secret-marker-456"
    context = telemetry.start_context("agent_chat")
    telemetry.record_model_call(
        context,
        provider="mock",
        model="mock-salt-v1",
        is_mock=True,
        duration_seconds=0.001,
        status="ok",
        usage=None,
    )
    telemetry.record_tool_call(
        context,
        tool="translate_text",
        status="ok",
        duration_seconds=0.001,
    )
    telemetry.finalize_request(
        context,
        provider="mock",
        model="mock-salt-v1",
        is_mock=True,
        status="completed",
        http_status=200,
        duration_seconds=0.002,
    )
    db_path = Path(settings.database_path)
    with sqlite3.connect(db_path) as connection:
        for table in (
            "telemetry_requests",
            "telemetry_model_calls",
            "telemetry_tool_calls",
        ):
            columns = {
                row[1]
                for row in connection.execute(f"PRAGMA table_info({table})").fetchall()
            }
            assert not columns & {
                "client_id",
                "conversation_id",
                "message",
                "prompt",
                "user_text",
                "arguments",
                "content",
            }
        for table in (
            "telemetry_requests",
            "telemetry_model_calls",
            "telemetry_tool_calls",
            "telemetry_alerts",
            "telemetry_reports",
        ):
            rows = connection.execute(f"SELECT * FROM {table}").fetchall()
            for row in rows:
                serialized = " ".join(
                    str(value) for value in row if value is not None
                )
                assert secret_marker not in serialized
                assert conversation_marker not in serialized
                assert client_marker not in serialized
    metrics_text = telemetry.metrics.render()[0].decode("utf-8")
    assert secret_marker not in metrics_text
    assert conversation_marker not in metrics_text
    assert client_marker not in metrics_text
