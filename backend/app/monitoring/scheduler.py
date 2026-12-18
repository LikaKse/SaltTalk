"""Фоновые задачи мониторинга: ежедневный отчёт и проверка алертов."""

from __future__ import annotations

import asyncio
from contextlib import suppress
from typing import Any

from ..config import Settings
from .alerts import AlertService
from .reports import generate_daily_report
from .service import TelemetryService
from .telegram import TelegramNotifier


class MonitoringScheduler:
    def __init__(
        self,
        *,
        telemetry: TelemetryService,
        settings: Settings,
        notifier: TelegramNotifier,
        alerts: AlertService,
    ) -> None:
        self._telemetry = telemetry
        self._settings = settings
        self._notifier = notifier
        self._alerts = alerts
        self._tasks: list[asyncio.Task[Any]] = []
        self._stopping = False

    def start(self) -> None:
        if not self._settings.monitoring_scheduler_enabled or self._tasks:
            return
        self._stopping = False
        self._tasks.append(asyncio.create_task(self._report_loop()))
        self._tasks.append(asyncio.create_task(self._alert_loop()))

    async def stop(self) -> None:
        self._stopping = True
        tasks = self._tasks
        self._tasks = []
        for task in tasks:
            task.cancel()
        for task in tasks:
            with suppress(asyncio.CancelledError):
                await task

    async def run_daily_report_once(
        self,
        *,
        now: float | None = None,
        include_test_events: bool = False,
    ) -> dict[str, Any]:
        return await generate_daily_report(
            telemetry=self._telemetry,
            notifier=self._notifier,
            settings=self._settings,
            now=now,
            include_test_events=include_test_events,
        )

    async def run_alerts_once(
        self,
        *,
        now: float | None = None,
        include_test_events: bool = False,
    ) -> list[dict[str, Any]]:
        return await self._alerts.evaluate(
            now=now,
            include_test_events=include_test_events,
        )

    async def _report_loop(self) -> None:
        while not self._stopping:
            await asyncio.sleep(self._settings.daily_report_interval_seconds)
            if self._stopping:
                return
            try:
                await self.run_daily_report_once()
            except Exception:
                # Ошибка отчёта не должна останавливать фоновый планировщик.
                continue

    async def _alert_loop(self) -> None:
        while not self._stopping:
            await asyncio.sleep(self._settings.alert_evaluation_interval_seconds)
            if self._stopping:
                return
            try:
                await self.run_alerts_once()
            except Exception:
                continue
