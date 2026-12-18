"""Мониторинг SaltTalk: метрики, телеметрия, Observer, отчёты и алерты."""

from __future__ import annotations

from .alerts import AlertService
from .metrics import Metrics
from .observer import AgentObserver, ObserverArgs
from .periods import Period, TelemetryQueryError, resolve_period
from .pricing import CostEstimate, ModelPrice, ModelPricing
from .reports import format_report_text, generate_daily_report
from .repository import TelemetryRepository
from .scheduler import MonitoringScheduler
from .service import (
    TelemetryContext,
    TelemetryService,
    classify_http_error,
    classify_provider_error,
    safe_error_type,
    safe_operation,
    safe_stage,
    safe_status,
    safe_tool_name,
)
from .telegram import DeliveryResult, TelegramNotifier

__all__ = [
    "AgentObserver",
    "AlertService",
    "CostEstimate",
    "DeliveryResult",
    "Metrics",
    "ModelPrice",
    "ModelPricing",
    "MonitoringScheduler",
    "ObserverArgs",
    "Period",
    "TelegramNotifier",
    "TelemetryContext",
    "TelemetryQueryError",
    "TelemetryRepository",
    "TelemetryService",
    "classify_http_error",
    "classify_provider_error",
    "format_report_text",
    "generate_daily_report",
    "resolve_period",
    "safe_error_type",
    "safe_operation",
    "safe_stage",
    "safe_status",
    "safe_tool_name",
]
