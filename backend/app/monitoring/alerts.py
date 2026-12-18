"""Алерты по порогам ошибок, дневному бюджету и времени ответа."""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any

from ..config import Settings
from .periods import iso_from_timestamp
from .repository import TelemetryRepository
from .service import TelemetryService
from .telegram import TelegramNotifier


class AlertService:
    def __init__(
        self,
        *,
        telemetry: TelemetryService,
        settings: Settings,
        notifier: TelegramNotifier,
        clock: Any = time.time,
    ) -> None:
        self._telemetry = telemetry
        self._settings = settings
        self._notifier = notifier
        self._clock = clock
        self._repository: TelemetryRepository = telemetry.repository

    async def evaluate(
        self,
        *,
        now: float | None = None,
        include_test_events: bool = False,
    ) -> list[dict[str, Any]]:
        end = float(self._clock() if now is None else now)
        window_seconds = self._settings.alert_window_minutes * 60
        window_start = end - window_seconds
        window_summary = self._telemetry.get_summary(
            start=iso_from_timestamp(window_start),
            end=iso_from_timestamp(end),
            include_test_events=include_test_events,
            now=end,
        )
        candidates: list[dict[str, Any]] = []

        threshold = self._settings.alert_error_rate_threshold
        if threshold > 0 and window_summary["requests_count"] > 0:
            error_rate = window_summary["error_rate"]
            if error_rate is not None and error_rate >= threshold:
                candidates.append(
                    {
                        "alert_type": "error_rate_spike",
                        "actual_value": error_rate,
                        "threshold": threshold,
                        "currency": None,
                        "message": (
                            f"Доля ошибок {error_rate:.2%} за последние "
                            f"{self._settings.alert_window_minutes} мин превышает "
                            f"порог {threshold:.2%} "
                            f"(ошибок {window_summary['errors_count']} из "
                            f"{window_summary['requests_count']})."
                        ),
                        "details": {
                            "requests_count": window_summary["requests_count"],
                            "errors_count": window_summary["errors_count"],
                            "error_rate": error_rate,
                            "window_minutes": self._settings.alert_window_minutes,
                        },
                    }
                )

        response_threshold = self._settings.alert_response_time_seconds
        if response_threshold > 0:
            avg_response = window_summary["avg_response_time_seconds"]
            if avg_response is not None and avg_response >= response_threshold:
                candidates.append(
                    {
                        "alert_type": "response_time_spike",
                        "actual_value": avg_response,
                        "threshold": response_threshold,
                        "currency": None,
                        "message": (
                            f"Среднее время ответа модели {avg_response:.3f} с за последние "
                            f"{self._settings.alert_window_minutes} мин превышает порог "
                            f"{response_threshold:.3f} с."
                        ),
                        "details": {
                            "avg_response_time_seconds": avg_response,
                            "max_response_time_seconds": window_summary[
                                "max_response_time_seconds"
                            ],
                            "model_calls_count": window_summary["model_calls_count"],
                            "window_minutes": self._settings.alert_window_minutes,
                        },
                    }
                )

        budget = self._settings.alert_daily_budget
        if budget is not None:
            now_dt = datetime.fromtimestamp(end, tz=timezone.utc)
            day_start = now_dt.replace(
                hour=0, minute=0, second=0, microsecond=0
            ).timestamp()
            day_summary = self._telemetry.get_summary(
                start=iso_from_timestamp(day_start),
                end=iso_from_timestamp(end),
                include_test_events=include_test_events,
                now=end,
            )
            cost = day_summary["cost"]
            if (
                cost["available"]
                and cost["currency"] == self._settings.alert_currency
                and cost["estimated_cost"] is not None
                and cost["estimated_cost"] > budget
            ):
                actual_cost = float(cost["estimated_cost"])
                candidates.append(
                    {
                        "alert_type": "daily_budget_exceeded",
                        "actual_value": actual_cost,
                        "threshold": budget,
                        "currency": self._settings.alert_currency,
                        "message": (
                            f"Оценочная стоимость за сегодня {actual_cost:.6f} "
                            f"{self._settings.alert_currency} превышает дневной бюджет "
                            f"{budget:.6f} {self._settings.alert_currency}."
                        ),
                        "details": {
                            "estimated_cost": actual_cost,
                            "currency": self._settings.alert_currency,
                            "requests_count": day_summary["requests_count"],
                            "calls_without_cost": cost["calls_without_cost"],
                        },
                    }
                )

        created: list[dict[str, Any]] = []
        cooldown = max(1, int(self._settings.alert_cooldown_seconds))
        bucket = int(end // cooldown)
        for candidate in candidates:
            dedupe_key = (
                f"{candidate['alert_type']}:"
                f"{'test' if include_test_events else 'normal'}:{bucket}"
            )
            inserted = self._repository.insert_alert(
                alert_type=candidate["alert_type"],
                triggered_at=end,
                window_start=window_start,
                window_end=end,
                actual_value=candidate["actual_value"],
                threshold=candidate["threshold"],
                currency=candidate["currency"],
                message=candidate["message"],
                details=candidate["details"],
                delivery_status="pending",
                delivery_error=None,
                dedupe_key=dedupe_key,
                test_event=include_test_events,
            )
            if inserted is None:
                continue
            delivery = await self._notifier.send_text(candidate["message"])
            self._repository.update_alert_delivery(
                inserted["id"],
                delivery_status=delivery.status,
                delivery_error=delivery.error,
            )
            inserted["delivery_status"] = delivery.status
            inserted["delivery_error"] = delivery.error
            inserted["triggered_at"] = iso_from_timestamp(
                float(inserted["triggered_at"])
            )
            inserted["window_start"] = iso_from_timestamp(
                float(inserted["window_start"])
            )
            inserted["window_end"] = iso_from_timestamp(float(inserted["window_end"]))
            created.append(inserted)
        return created
