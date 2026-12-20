"""Внутренний API телеметрии, Observer и управляемых тестовых событий."""

from __future__ import annotations

import secrets
from typing import Any, Callable, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from ..config import APP_MODE_ONLINE_DEMO, Settings
from ..storage import StorageError
from .alerts import AlertService
from .periods import TelemetryQueryError
from .reports import generate_daily_report
from .scheduler import MonitoringScheduler
from .service import TelemetryService
from .telegram import TelegramNotifier


class MonitoringSimulationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["error", "delay"]
    delay_seconds: float = Field(default=0.5, ge=0.0, le=5.0)


def require_monitoring_access(request: Request) -> None:
    settings: Settings = request.app.state.settings
    token = settings.monitoring_api_token
    if not token:
        if settings.mode == APP_MODE_ONLINE_DEMO:
            raise HTTPException(
                status_code=401,
                detail="Monitoring token required.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return
    authorization = request.headers.get("authorization", "")
    supplied = ""
    if authorization.lower().startswith("bearer "):
        supplied = authorization[7:].strip()
    if not supplied:
        supplied = request.headers.get("x-monitoring-token", "").strip()
    if not supplied or not secrets.compare_digest(supplied, token):
        raise HTTPException(
            status_code=401,
            detail="Monitoring token required.",
            headers={"WWW-Authenticate": "Bearer"},
        )


def _query(call: Callable[[], Any]) -> Any:
    try:
        return call()
    except TelemetryQueryError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except StorageError as exc:
        raise HTTPException(status_code=503, detail="Ошибка хранилища.") from exc


def create_monitoring_router(
    *,
    telemetry: TelemetryService,
    settings: Settings,
    alerts: AlertService,
    scheduler: MonitoringScheduler,
    notifier: TelegramNotifier,
) -> APIRouter:
    router = APIRouter(
        prefix="/internal/monitoring",
        tags=["monitoring"],
        dependencies=[Depends(require_monitoring_access)],
    )

    @router.get("/summary")
    async def monitoring_summary(
        period: str = "24h",
        start: str | None = None,
        end: str | None = None,
        include_test_events: bool = False,
    ) -> dict[str, Any]:
        return _query(
            lambda: telemetry.get_summary(
                period=period,
                start=start,
                end=end,
                include_test_events=include_test_events,
            )
        )

    @router.get("/comparison")
    async def monitoring_comparison(
        period: str = "24h",
        start: str | None = None,
        end: str | None = None,
        include_test_events: bool = False,
    ) -> dict[str, Any]:
        return _query(
            lambda: telemetry.get_comparison(
                period=period,
                start=start,
                end=end,
                include_test_events=include_test_events,
            )
        )

    @router.get("/requests")
    async def monitoring_requests(
        period: str = "24h",
        start: str | None = None,
        end: str | None = None,
        include_test_events: bool = False,
        limit: int = Query(default=50, ge=1, le=100),
    ) -> dict[str, Any]:
        return _query(
            lambda: telemetry.get_requests(
                period=period,
                start=start,
                end=end,
                include_test_events=include_test_events,
                limit=limit,
            )
        )

    @router.get("/requests/expensive")
    async def monitoring_expensive_requests(
        period: str = "24h",
        start: str | None = None,
        end: str | None = None,
        include_test_events: bool = False,
        limit: int = Query(default=10, ge=1, le=20),
    ) -> dict[str, Any]:
        return _query(
            lambda: telemetry.get_expensive_requests(
                period=period,
                start=start,
                end=end,
                include_test_events=include_test_events,
                limit=limit,
            )
        )

    @router.get("/requests/slowest")
    async def monitoring_slowest_requests(
        period: str = "24h",
        start: str | None = None,
        end: str | None = None,
        include_test_events: bool = False,
        limit: int = Query(default=10, ge=1, le=20),
    ) -> dict[str, Any]:
        return _query(
            lambda: telemetry.get_slowest_requests(
                period=period,
                start=start,
                end=end,
                include_test_events=include_test_events,
                limit=limit,
            )
        )

    @router.get("/tools")
    async def monitoring_tools(
        period: str = "24h",
        start: str | None = None,
        end: str | None = None,
        include_test_events: bool = False,
    ) -> dict[str, Any]:
        return _query(
            lambda: telemetry.get_tool_stats(
                period=period,
                start=start,
                end=end,
                include_test_events=include_test_events,
            )
        )

    @router.get("/errors")
    async def monitoring_errors(
        period: str = "24h",
        start: str | None = None,
        end: str | None = None,
        include_test_events: bool = False,
    ) -> dict[str, Any]:
        return _query(
            lambda: telemetry.get_error_stats(
                period=period,
                start=start,
                end=end,
                include_test_events=include_test_events,
            )
        )

    @router.get("/reports")
    async def monitoring_reports(
        limit: int = Query(default=10, ge=1, le=20),
    ) -> dict[str, Any]:
        return _query(lambda: telemetry.get_reports(limit=limit))

    @router.post("/reports/daily")
    async def monitoring_generate_daily_report(
        include_test_events: bool = False,
    ) -> dict[str, Any]:
        try:
            report = await generate_daily_report(
                telemetry=telemetry,
                notifier=notifier,
                settings=settings,
                include_test_events=include_test_events,
            )
        except TelemetryQueryError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except StorageError as exc:
            raise HTTPException(status_code=503, detail="Ошибка хранилища.") from exc
        return report

    @router.get("/alerts")
    async def monitoring_alerts(
        limit: int = Query(default=20, ge=1, le=50),
    ) -> dict[str, Any]:
        return _query(lambda: telemetry.get_alerts(limit=limit))

    @router.post("/alerts/evaluate")
    async def monitoring_evaluate_alerts(
        include_test_events: bool = False,
    ) -> dict[str, Any]:
        try:
            created = await alerts.evaluate(include_test_events=include_test_events)
        except TelemetryQueryError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except StorageError as exc:
            raise HTTPException(status_code=503, detail="Ошибка хранилища.") from exc
        return {"count": len(created), "alerts": created}

    @router.post("/simulate")
    async def monitoring_simulate(
        payload: MonitoringSimulationRequest,
    ) -> dict[str, Any]:
        if not settings.monitoring_test_mode:
            raise HTTPException(status_code=404, detail="Not found.")
        try:
            event = await telemetry.record_synthetic_event(
                payload.kind,
                delay_seconds=payload.delay_seconds,
            )
        except TelemetryQueryError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except StorageError as exc:
            raise HTTPException(status_code=503, detail="Ошибка хранилища.") from exc
        return {
            **event,
            "alerts_evaluate_endpoint": "/internal/monitoring/alerts/evaluate",
            "scheduler_available": scheduler is not None,
        }

    return router
