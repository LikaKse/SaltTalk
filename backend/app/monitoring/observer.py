"""Agent Observer: формирует фактические ответы о состоянии SaltTalk по API телеметрии."""

from __future__ import annotations

import time
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .service import TelemetryService

ReportType = Literal[
    "summary",
    "comparison",
    "expensive",
    "slowest",
    "tools",
    "errors",
    "full",
]


class ObserverArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    report_type: ReportType = Field(
        default="summary",
        description=(
            "Тип отчёта: summary — сводка, comparison — сравнение с предыдущим периодом, "
            "expensive — самые дорогие запросы, slowest — самые медленные запросы, "
            "tools — статистика инструментов, errors — ошибки и повторы, full — всё вместе."
        ),
    )
    period: Literal["15m", "1h", "6h", "24h", "7d", "today"] = Field(
        default="1h",
        description="Период анализа (не более 7 дней).",
    )
    limit: int = Field(
        default=5,
        ge=1,
        le=10,
        description="Максимальное количество запросов/инструментов в списке.",
    )
    include_test_events: bool = Field(
        default=False,
        description="Включать ли явно помеченные контролируемые тестовые события.",
    )


def _compact_summary(summary: dict[str, Any]) -> dict[str, Any]:
    return {
        "requests_count": summary["requests_count"],
        "model_calls_count": summary["model_calls_count"],
        "errors_count": summary["errors_count"],
        "error_rate": summary["error_rate"],
        "input_tokens": summary["input_tokens"],
        "output_tokens": summary["output_tokens"],
        "total_tokens": summary["total_tokens"],
        "tokens_available": summary["tokens"]["available"],
        "estimated_cost": summary["estimated_cost"],
        "currency": summary["currency"],
        "pricing_source": summary["pricing_source"],
        "cost_available": summary["cost"]["available"],
        "calls_without_cost": summary["cost"]["calls_without_cost"],
        "avg_response_time_seconds": summary["avg_response_time_seconds"],
        "max_response_time_seconds": summary["max_response_time_seconds"],
        "avg_request_duration_seconds": summary["avg_request_duration_seconds"],
        "max_request_duration_seconds": summary["max_request_duration_seconds"],
        "retry_attempts": summary["retry_attempts"],
        "retry_successes": summary["retry_successes"],
        "retry_failures": summary["retry_failures"],
        "tool_calls_count": summary["tool_calls_count"],
    }


def _compact_request(item: dict[str, Any], *, include_cost: bool = True) -> dict[str, Any]:
    compact: dict[str, Any] = {
        "operation": item.get("operation"),
        "provider": item.get("provider"),
        "model": item.get("model"),
        "is_mock": item.get("is_mock"),
        "status": item.get("status"),
        "duration_seconds": item.get("duration_seconds"),
        "total_tokens": item.get("total_tokens"),
        "created_at": item.get("created_at"),
        "test_event": item.get("test_event"),
        "synthetic_label": item.get("synthetic_label"),
    }
    if include_cost:
        compact["estimated_cost"] = item.get("estimated_cost")
        compact["currency"] = item.get("currency")
        compact["pricing_source"] = item.get("pricing_source")
    return compact


class AgentObserver:
    """Отдельная функция наблюдателя, работающая только с фактическими метриками."""

    def __init__(self, telemetry: TelemetryService, *, clock: Any = time.time) -> None:
        self._telemetry = telemetry
        self._clock = clock

    def build_report(self, args: ObserverArgs, *, now: float | None = None) -> dict[str, Any]:
        current_now = float(self._clock() if now is None else now)
        include_test = args.include_test_events
        limit = args.limit
        report_type = args.report_type
        common = {
            "source": "telemetry_api",
            "report_type": report_type,
            "include_test_events": include_test,
            "prometheus_metrics_endpoint": "/metrics",
        }

        if report_type == "comparison":
            comparison = self._telemetry.get_comparison(
                period=args.period,
                include_test_events=include_test,
                now=current_now,
            )
            return {
                **common,
                "period": comparison["period"],
                "previous_period": comparison["previous_period"],
                "facts": {
                    "current": _compact_summary(comparison["current"]),
                    "previous": _compact_summary(comparison["previous"]),
                    "changes": comparison["changes"],
                    "missing_data": comparison["missing_data"],
                },
            }

        summary = self._telemetry.get_summary(
            period=args.period,
            include_test_events=include_test,
            now=current_now,
        )
        if report_type == "summary":
            return {
                **common,
                "period": summary["period"],
                "facts": _compact_summary(summary),
                "missing_data": summary["missing_data"],
            }
        if report_type == "expensive":
            expensive = self._telemetry.get_expensive_requests(
                period=args.period,
                include_test_events=include_test,
                limit=limit,
                now=current_now,
            )
            return {
                **common,
                "period": expensive["period"],
                "facts": {
                    "cost_available": expensive["cost_available"],
                    "currency": expensive["currency"],
                    "requests_without_cost": expensive["requests_without_cost"],
                    "items": [_compact_request(item) for item in expensive["items"]],
                },
                "missing_data": summary["missing_data"],
            }
        if report_type == "slowest":
            slowest = self._telemetry.get_slowest_requests(
                period=args.period,
                include_test_events=include_test,
                limit=limit,
                now=current_now,
            )
            return {
                **common,
                "period": slowest["period"],
                "facts": {
                    "items": [
                        _compact_request(item, include_cost=False)
                        for item in slowest["items"]
                    ]
                },
                "missing_data": summary["missing_data"],
            }
        if report_type == "tools":
            tools = self._telemetry.get_tool_stats(
                period=args.period,
                include_test_events=include_test,
                now=current_now,
            )
            return {
                **common,
                "period": tools["period"],
                "facts": {
                    "total_calls": tools["total_calls"],
                    "successes": tools["successes"],
                    "errors": tools["errors"],
                    "pending_confirmation": tools["pending_confirmation"],
                    "items": tools["items"][:limit],
                },
                "missing_data": summary["missing_data"],
            }
        if report_type == "errors":
            errors = self._telemetry.get_error_stats(
                period=args.period,
                include_test_events=include_test,
                now=current_now,
            )
            return {
                **common,
                "period": errors["period"],
                "facts": {
                    "requests_count": errors["requests_count"],
                    "errors_count": errors["errors_count"],
                    "error_rate": errors["error_rate"],
                    "retry_attempts": errors["retry_attempts"],
                    "retry_successes": errors["retry_successes"],
                    "retry_failures": errors["retry_failures"],
                    "retried_requests": errors["retried_requests"],
                    "request_errors": errors["request_errors"],
                    "model_errors": errors["model_errors"],
                    "tool_errors": errors["tool_errors"],
                },
                "missing_data": summary["missing_data"],
            }

        # full: компактная сводка + ограниченные списки.
        expensive = self._telemetry.get_expensive_requests(
            period=args.period,
            include_test_events=include_test,
            limit=limit,
            now=current_now,
        )
        slowest = self._telemetry.get_slowest_requests(
            period=args.period,
            include_test_events=include_test,
            limit=limit,
            now=current_now,
        )
        tools = self._telemetry.get_tool_stats(
            period=args.period,
            include_test_events=include_test,
            now=current_now,
        )
        errors = self._telemetry.get_error_stats(
            period=args.period,
            include_test_events=include_test,
            now=current_now,
        )
        return {
            **common,
            "period": summary["period"],
            "facts": {
                "summary": _compact_summary(summary),
                "expensive_requests": [
                    _compact_request(item) for item in expensive["items"][:limit]
                ],
                "slowest_requests": [
                    _compact_request(item, include_cost=False)
                    for item in slowest["items"][:limit]
                ],
                "tools": tools["items"][:limit],
                "errors": {
                    "request_errors": errors["request_errors"],
                    "model_errors": errors["model_errors"],
                    "tool_errors": errors["tool_errors"],
                },
            },
            "missing_data": summary["missing_data"],
        }
