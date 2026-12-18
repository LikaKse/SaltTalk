"""Ежедневный отчёт и его локальная/Telegram-доставка."""

from __future__ import annotations

import time
from typing import Any

from ..config import Settings
from .periods import iso_from_timestamp
from .service import TelemetryService
from .telegram import TelegramNotifier


def _fmt_number(value: int | float | None) -> str:
    if value is None:
        return "нет данных"
    if isinstance(value, float):
        return f"{value:.4f}"
    return str(value)


def format_report_text(report: dict[str, Any]) -> str:
    period = report["period"]
    summary = report["summary"]
    lines = [
        "SaltTalk — ежедневный отчёт",
        f"Период: {period['start']} — {period['end']}",
        f"Запросов: {summary['requests_count']}",
    ]
    tokens = summary["tokens"]
    lines.append(
        "Токены: "
        f"input={_fmt_number(tokens['input'])}, "
        f"output={_fmt_number(tokens['output'])}, "
        f"total={_fmt_number(tokens['total'])}"
    )
    cost = summary["cost"]
    lines.append(
        "Оценочная стоимость: "
        + (
            f"{_fmt_number(cost['estimated_cost'])} {cost['currency']} "
            f"(pricing_source={cost['pricing_source']})"
            if cost["available"]
            else "unavailable (нет usage или настроенной цены)"
        )
    )
    lines.append(
        "Время ответа (среднее/макс, с): "
        f"{_fmt_number(summary['avg_response_time_seconds'])} / "
        f"{_fmt_number(summary['max_response_time_seconds'])}"
    )
    error_rate = summary["error_rate"]
    lines.append(
        "Доля ошибок: "
        + (f"{error_rate:.2%}" if error_rate is not None else "нет данных")
    )
    lines.append(
        f"Повторы: attempts={summary['retry_attempts']}, "
        f"success={summary['retry_successes']}, "
        f"failure={summary['retry_failures']}"
    )
    for title, key in (
        ("Самые дорогие запросы", "expensive_requests"),
        ("Самые медленные запросы", "slowest_requests"),
    ):
        items = report.get(key, [])
        if items:
            lines.append(f"{title}:")
            for item in items[:3]:
                lines.append(
                    f"  - {item.get('operation')} "
                    f"{item.get('provider')}/{item.get('model')}: "
                    f"cost={_fmt_number(item.get('estimated_cost'))} "
                    f"{item.get('currency') or ''}, "
                    f"duration={_fmt_number(item.get('duration_seconds'))}s"
                )
    tools = report.get("tools", [])
    if tools:
        lines.append("Инструменты:")
        for tool in tools[:5]:
            lines.append(
                f"  - {tool['tool']}: calls={tool['calls']}, "
                f"ok={tool['successes']}, errors={tool['errors']}"
            )
    if report.get("missing_data"):
        lines.append("Недостающие данные: " + ", ".join(report["missing_data"]))
    return "\n".join(lines)


async def generate_daily_report(
    *,
    telemetry: TelemetryService,
    notifier: TelegramNotifier,
    settings: Settings,
    now: float | None = None,
    include_test_events: bool = False,
) -> dict[str, Any]:
    del settings
    end = float(time.time() if now is None else now)
    start = end - 24 * 3600
    summary = telemetry.get_summary(
        start=iso_from_timestamp(start),
        end=iso_from_timestamp(end),
        include_test_events=include_test_events,
        now=end,
    )
    expensive = telemetry.get_expensive_requests(
        start=iso_from_timestamp(start),
        end=iso_from_timestamp(end),
        include_test_events=include_test_events,
        limit=5,
        now=end,
    )
    slowest = telemetry.get_slowest_requests(
        start=iso_from_timestamp(start),
        end=iso_from_timestamp(end),
        include_test_events=include_test_events,
        limit=5,
        now=end,
    )
    tools = telemetry.get_tool_stats(
        start=iso_from_timestamp(start),
        end=iso_from_timestamp(end),
        include_test_events=include_test_events,
        now=end,
    )
    payload: dict[str, Any] = {
        "report_type": "daily",
        "period": summary["period"],
        "requests_count": summary["requests_count"],
        "tokens": summary["tokens"],
        "cost": summary["cost"],
        "avg_response_time_seconds": summary["avg_response_time_seconds"],
        "max_response_time_seconds": summary["max_response_time_seconds"],
        "error_rate": summary["error_rate"],
        "errors_count": summary["errors_count"],
        "retries": {
            "attempts": summary["retry_attempts"],
            "successes": summary["retry_successes"],
            "failures": summary["retry_failures"],
        },
        "expensive_requests": expensive["items"],
        "slowest_requests": slowest["items"],
        "tools": tools["items"][:10],
        "missing_data": summary["missing_data"],
        "include_test_events": include_test_events,
        "summary": summary,
    }
    text = format_report_text(payload)
    delivery = await notifier.send_text(text)
    saved = telemetry.repository.insert_report(
        report_type="daily",
        created_at=end,
        period_start=start,
        period_end=end,
        payload=payload,
        delivery_status=delivery.status,
        delivery_error=delivery.error,
        test_event=include_test_events,
    )
    return {
        **saved,
        "text": text,
    }
