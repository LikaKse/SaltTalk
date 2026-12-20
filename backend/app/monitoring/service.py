"""Сервис телеметрии: метрики Prometheus, SQLite-события, стоимость и запросы."""

from __future__ import annotations

import asyncio
import re
import time
import uuid
from dataclasses import dataclass
from typing import Any, Literal

from ..ai.base import AINotConfiguredError, AIProviderError, AIProviderTimeoutError, ModelUsage
from ..config import Settings
from ..rag import RetrievalError
from ..storage import StorageError
from .metrics import Metrics
from .periods import (
    Period,
    TelemetryQueryError,
    iso_from_timestamp,
    previous_period,
    resolve_period,
)
from .pricing import ModelPricing
from .repository import TelemetryRepository

SAFE_TOOL_NAMES = frozenset(
    {
        "translate_text",
        "decode_text",
        "search_knowledge",
        "get_translation_history",
        "count_translations",
        "save_translation",
        "monitoring_observer",
    }
)
SAFE_OPERATIONS = frozenset(
    {
        "agent_chat",
        "agent_confirm",
        "ai_generate",
        "synthetic_error",
        "synthetic_delay",
        "system",
    }
)
SAFE_STATUSES = frozenset(
    {
        "completed",
        "requires_confirmation",
        "tool_call_limit",
        "model_turn_limit",
        "deadline_exceeded",
        "cancelled",
        "error",
    }
)
SAFE_ERROR_TYPES = frozenset(
    {
        "provider_not_configured",
        "provider_timeout",
        "provider_http_error",
        "provider_connection_error",
        "provider_response_error",
        "provider_error",
        "tool_execution_error",
        "storage_error",
        "retrieval_error",
        "invalid_arguments",
        "invalid_arguments_json",
        "arguments_too_large",
        "unknown_tool",
        "tool_not_allowed",
        "result_too_large",
        "client_id_required",
        "conversation_id_required",
        "confirmation_not_found",
        "confirmation_expired",
        "confirmation_already_used",
        "conversation_pending",
        "conversation_not_found",
        "validation_error",
        "synthetic_error",
        "rate_limit_exceeded",
        "budget_exceeded",
        "queue_full",
        "queue_timeout",
        "request_cancelled",
        "unexpected_error",
    }
)
SAFE_STAGES = frozenset(
    {
        "model_call",
        "tool_execution",
        "agent_run",
        "confirmation",
        "storage",
        "request_validation",
        "synthetic_test",
        "rate_limit",
        "budget",
        "queue",
        "http",
        "unknown",
    }
)
SAFE_ERROR_CODES = SAFE_ERROR_TYPES | frozenset({"unknown"})
SAFE_COST_REASONS = frozenset(
    {
        "usage_missing",
        "usage_partial",
        "usage_unavailable",
        "usage_incomplete",
        "price_unavailable",
    }
)
_SAFE_LABEL_RE = re.compile(r"[^A-Za-z0-9_.:-]+")


def _safe_label(value: str, *, fallback: str = "other", max_length: int = 64) -> str:
    cleaned = _SAFE_LABEL_RE.sub("_", value.strip())[:max_length].strip("_")
    return cleaned or fallback


def safe_tool_name(name: str) -> str:
    return name if name in SAFE_TOOL_NAMES else "unknown"


def safe_operation(operation: str) -> str:
    return operation if operation in SAFE_OPERATIONS else "other"


def safe_status(status: str) -> str:
    return status if status in SAFE_STATUSES else "other"


def safe_error_type(error_type: str | None) -> str:
    if error_type in SAFE_ERROR_TYPES:
        return str(error_type)
    return "unexpected_error" if error_type is None else "other"


def safe_stage(stage: str | None) -> str:
    if stage in SAFE_STAGES:
        return str(stage)
    return "unknown"


def safe_error_code(code: str | None) -> str:
    if code in SAFE_ERROR_CODES:
        return str(code)
    return "unknown"


def classify_provider_error(exc: BaseException) -> str:
    if isinstance(exc, AINotConfiguredError):
        return "provider_not_configured"
    if isinstance(exc, AIProviderTimeoutError):
        return "provider_timeout"
    if isinstance(exc, StorageError):
        return "storage_error"
    if isinstance(exc, RetrievalError):
        return "retrieval_error"
    if isinstance(exc, AIProviderError):
        message = str(exc).lower()
        if "вовремя" in message or "timeout" in message:
            return "provider_timeout"
        if "http" in message:
            return "provider_http_error"
        if "подключиться" in message:
            return "provider_connection_error"
        if (
            "json" in message
            or "формат" in message
            or "пуст" in message
            or "не вернул" in message
        ):
            return "provider_response_error"
        return "provider_error"
    return "unexpected_error"


def classify_http_error(status_code: int, detail: str) -> tuple[str, str]:
    lowered = detail.lower()
    if status_code == 404:
        if "подтвержд" in lowered:
            return "confirmation", "confirmation_not_found"
        return "confirmation", "conversation_not_found"
    if status_code == 409:
        if "незавершённое подтверждение" in lowered or "незавершенное подтверждение" in lowered:
            return "confirmation", "conversation_pending"
        return "confirmation", "confirmation_already_used"
    if status_code == 410:
        return "confirmation", "confirmation_expired"
    if status_code == 422:
        return "request_validation", "validation_error"
    if status_code == 503:
        if "хранилищ" in lowered:
            return "storage", "storage_error"
        return "model_call", "provider_not_configured"
    if status_code == 429:
        if "бюджет" in lowered:
            return "budget", "budget_exceeded"
        return "rate_limit", "rate_limit_exceeded"
    if status_code == 502:
        return "model_call", "provider_error"
    if status_code == 504:
        return "model_call", "provider_timeout"
    if status_code == 499:
        return "http", "request_cancelled"
    return "http", "unexpected_error"


@dataclass
class TelemetryContext:
    request_id: str
    operation: str
    test_event: bool = False
    synthetic_label: str | None = None
    last_error_stage: str | None = None
    last_error_type: str | None = None


class TelemetryService:
    def __init__(
        self,
        *,
        repository: TelemetryRepository,
        settings: Settings,
        metrics: Metrics | None = None,
        pricing: ModelPricing | None = None,
        limits: Any = None,
        clock: Any = time.time,
    ) -> None:
        self.repository = repository
        self.settings = settings
        self.metrics = metrics or Metrics()
        self.pricing = pricing or ModelPricing.from_json(settings.model_pricing_json)
        self._limits = limits
        self._clock = clock

    def start_context(
        self,
        operation: str,
        *,
        test_event: bool = False,
        synthetic_label: str | None = None,
    ) -> TelemetryContext:
        return TelemetryContext(
            request_id=uuid.uuid4().hex,
            operation=safe_operation(operation),
            test_event=test_event,
            synthetic_label=synthetic_label,
        )

    @staticmethod
    def _test_label(context: TelemetryContext | None) -> str:
        return "true" if context is not None and context.test_event else "false"

    def record_cache_hit(self, cache: str) -> None:
        self.metrics.record_cache_hit(cache)

    def record_cache_miss(self, cache: str) -> None:
        self.metrics.record_cache_miss(cache)

    def record_provider_error(
        self,
        *,
        provider: str,
        model: str,
        is_mock: bool,
        error_type: str,
    ) -> None:
        provider_label = _safe_label(provider, fallback="other", max_length=32)
        model_label = _safe_label(model, fallback="unknown", max_length=80)
        mock_label = "true" if is_mock else "false"
        safe_type = safe_error_type(error_type)
        self.metrics.provider_errors_total.labels(
            provider=provider_label,
            model=model_label,
            is_mock=mock_label,
            error_type=safe_type,
        ).inc()
        if safe_type == "provider_timeout":
            self.metrics.provider_timeout_total.labels(
                provider=provider_label,
                model=model_label,
                is_mock=mock_label,
            ).inc()

    def estimate_model_cost(
        self,
        *,
        provider: str,
        model: str,
        usage: ModelUsage | None,
    ) -> Any:
        return self.pricing.estimate(provider=provider, model=model, usage=usage)

    def reserve_budget_for_usage(
        self,
        *,
        provider: str,
        model: str,
        estimated_usage: ModelUsage | None,
    ) -> str | None:
        """Резервирует ожидаемую стоимость вызова, если usage и цена известны."""
        if self._limits is None or estimated_usage is None:
            return None
        estimate = self.estimate_model_cost(
            provider=provider,
            model=model,
            usage=estimated_usage,
        )
        if estimate.estimated_cost is None or estimate.currency is None:
            return None
        return self._limits.reserve_budget(
            estimate.estimated_cost,
            estimate.currency,
            now=float(self._clock()),
        )

    def release_budget_reservation(self, reservation_id: str | None) -> None:
        if self._limits is None or not reservation_id:
            return
        try:
            self._limits.release_budget_reservation(
                reservation_id,
                now=float(self._clock()),
            )
        except Exception:
            pass

    def settle_cancelled_budget_reservation(self, reservation_id: str | None) -> bool:
        """Консервативно закрывает резерв отменённого внешнего вызова."""
        if self._limits is None or not reservation_id:
            return False
        try:
            return bool(
                self._limits.settle_cancelled_reservation(
                    reservation_id,
                    now=float(self._clock()),
                )
            )
        except Exception:
            return False

    def record_cancelled_unknown_cost(self) -> None:
        """Фиксирует неизвестную стоимость отменённого вызова без резерва."""
        if self._limits is None:
            return
        try:
            self._limits.record_model_cost(
                None,
                None,
                now=float(self._clock()),
            )
        except Exception:
            pass

    def record_model_call(
        self,
        context: TelemetryContext | None,
        *,
        provider: str,
        model: str,
        is_mock: bool,
        duration_seconds: float,
        status: str,
        usage: ModelUsage | None,
        attempt: int = 1,
        error_type: str | None = None,
        error_stage: str | None = None,
        reservation_id: str | None = None,
        charge_budget: bool = True,
    ) -> None:
        provider_label = _safe_label(provider, fallback="other", max_length=32)
        model_label = _safe_label(model, fallback="unknown", max_length=80)
        status_label = "ok" if status == "ok" else "error"
        test_label = self._test_label(context)
        is_mock_label = "true" if is_mock else "false"
        operation = context.operation if context is not None else "system"
        request_id = context.request_id if context is not None else uuid.uuid4().hex
        test_event = bool(context.test_event) if context is not None else False
        synthetic_label = context.synthetic_label if context is not None else None

        self.metrics.model_requests_total.labels(
            provider=provider_label,
            model=model_label,
            is_mock=is_mock_label,
            status=status_label,
            test_event=test_label,
        ).inc()
        self.metrics.model_request_duration_seconds.labels(
            provider=provider_label,
            model=model_label,
            is_mock=is_mock_label,
            status=status_label,
            test_event=test_label,
        ).observe(max(0.0, float(duration_seconds)))

        input_tokens = usage.input_tokens if usage is not None else None
        output_tokens = usage.output_tokens if usage is not None else None
        total_tokens = usage.total_tokens if usage is not None else None
        has_usage = any(
            value is not None for value in (input_tokens, output_tokens, total_tokens)
        )
        usage_source = "provider" if has_usage else "unavailable"
        for direction, value in (
            ("input", input_tokens),
            ("output", output_tokens),
            ("total", total_tokens),
        ):
            if value is not None:
                self.metrics.model_tokens_total.labels(
                    direction=direction,
                    provider=provider_label,
                    model=model_label,
                    is_mock=is_mock_label,
                    source=usage_source,
                    test_event=test_label,
                ).inc(value)
        if not has_usage:
            self.metrics.model_usage_unavailable_total.labels(
                provider=provider_label,
                model=model_label,
                is_mock=is_mock_label,
                reason="usage_missing",
                test_event=test_label,
            ).inc()
        elif (
            input_tokens is None
            or output_tokens is None
            or total_tokens is None
        ):
            self.metrics.model_usage_unavailable_total.labels(
                provider=provider_label,
                model=model_label,
                is_mock=is_mock_label,
                reason="usage_partial",
                test_event=test_label,
            ).inc()

        cost = self.pricing.estimate(provider=provider, model=model, usage=usage)
        if cost.estimated_cost is not None and cost.currency is not None:
            self.metrics.model_estimated_cost_total.labels(
                provider=provider_label,
                model=model_label,
                is_mock=is_mock_label,
                currency=_safe_label(cost.currency, fallback="unknown", max_length=16),
                price_source=cost.pricing_source,
                test_event=test_label,
            ).inc(cost.estimated_cost)
        else:
            reason = cost.reason or "price_unavailable"
            if reason not in SAFE_COST_REASONS:
                reason = "price_unavailable"
            self.metrics.model_cost_unavailable_total.labels(
                provider=provider_label,
                model=model_label,
                is_mock=is_mock_label,
                reason=reason,
                test_event=test_label,
            ).inc()

        now = float(self._clock())
        if self._limits is not None and charge_budget:
            try:
                if reservation_id:
                    self._limits.commit_budget_reservation(
                        reservation_id,
                        cost.estimated_cost,
                        cost.currency,
                        now=now,
                    )
                else:
                    self._limits.record_model_cost(
                        cost.estimated_cost,
                        cost.currency,
                        now=now,
                    )
            except Exception:
                # Учёт бюджета не должен ломать основной AI-сценарий.
                pass
        try:
            self.repository.insert_model_call(
                request_id=request_id,
                created_at=now,
                operation=operation,
                provider=provider_label,
                model=model_label,
                is_mock=is_mock,
                attempt=max(1, int(attempt)),
                duration_seconds=max(0.0, float(duration_seconds)),
                status=status_label,
                error_type=safe_error_type(error_type) if error_type else None,
                error_stage=safe_stage(error_stage) if error_stage else None,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                total_tokens=total_tokens,
                usage_source=usage_source,
                estimated_cost=cost.estimated_cost,
                currency=cost.currency,
                pricing_source=cost.pricing_source,
                test_event=test_event,
                synthetic_label=synthetic_label,
            )
        except StorageError:
            # Сбой телеметрии не должен ломать основной пользовательский сценарий.
            pass

    def record_tool_call(
        self,
        context: TelemetryContext | None,
        *,
        tool: str,
        status: Literal["ok", "error", "pending_confirmation"] | str,
        duration_seconds: float,
        error_code: str | None = None,
        error_stage: str | None = None,
    ) -> None:
        tool_label = safe_tool_name(tool)
        status_label = (
            status
            if status in {"ok", "error", "pending_confirmation"}
            else "error"
        )
        error_label = safe_error_code(error_code) if error_code else None
        test_label = self._test_label(context)
        self.metrics.tool_calls_total.labels(
            tool=tool_label,
            status=status_label,
            test_event=test_label,
        ).inc()
        self.metrics.tool_duration_seconds.labels(
            tool=tool_label,
            status=status_label,
            test_event=test_label,
        ).observe(max(0.0, float(duration_seconds)))
        if status_label == "error":
            self.metrics.tool_errors_total.labels(
                tool=tool_label,
                error_code=error_label or "unknown",
                test_event=test_label,
            ).inc()
        if context is not None:
            try:
                self.repository.insert_tool_call(
                    request_id=context.request_id,
                    created_at=float(self._clock()),
                    tool=tool_label,
                    status=status_label,
                    duration_seconds=max(0.0, float(duration_seconds)),
                    error_code=error_label,
                    error_stage=safe_stage(error_stage or "tool_execution")
                    if status_label == "error"
                    else None,
                    test_event=context.test_event,
                    synthetic_label=context.synthetic_label,
                )
            except StorageError:
                pass

    def record_error(
        self,
        context: TelemetryContext | None,
        *,
        stage: str,
        error_type: str,
        operation: str | None = None,
    ) -> None:
        stage_label = safe_stage(stage)
        type_label = safe_error_type(error_type)
        operation_label = safe_operation(
            operation or (context.operation if context is not None else "system")
        )
        self.metrics.errors_total.labels(
            stage=stage_label,
            error_type=type_label,
            operation=operation_label,
            test_event=self._test_label(context),
        ).inc()
        if context is not None:
            context.last_error_stage = stage_label
            context.last_error_type = type_label

    def record_retry_attempt(
        self,
        context: TelemetryContext | None,
        *,
        provider: str,
        model: str,
        is_mock: bool,
        stage: str = "model_call",
    ) -> None:
        self.metrics.model_retry_attempts_total.labels(
            provider=_safe_label(provider, fallback="other", max_length=32),
            model=_safe_label(model, fallback="unknown", max_length=80),
            is_mock="true" if is_mock else "false",
            stage=safe_stage(stage),
            test_event=self._test_label(context),
        ).inc()

    def record_retry_outcome(
        self,
        context: TelemetryContext | None,
        *,
        provider: str,
        model: str,
        is_mock: bool,
        outcome: str,
    ) -> None:
        outcome_label = "success" if outcome == "success" else "failure"
        self.metrics.model_retry_outcomes_total.labels(
            provider=_safe_label(provider, fallback="other", max_length=32),
            model=_safe_label(model, fallback="unknown", max_length=80),
            is_mock="true" if is_mock else "false",
            outcome=outcome_label,
            test_event=self._test_label(context),
        ).inc()

    def finalize_request(
        self,
        context: TelemetryContext,
        *,
        provider: str,
        model: str,
        is_mock: bool,
        status: str,
        http_status: int | None,
        duration_seconds: float,
        error_stage: str | None = None,
        error_type: str | None = None,
    ) -> None:
        status_label = safe_status(status)
        provider_label = _safe_label(provider, fallback="other", max_length=32)
        model_label = _safe_label(model, fallback="unknown", max_length=80)
        test_label = self._test_label(context)
        self.metrics.agent_requests_total.labels(
            operation=context.operation,
            provider=provider_label,
            model=model_label,
            is_mock="true" if is_mock else "false",
            status=status_label,
            test_event=test_label,
        ).inc()
        self.metrics.agent_request_duration_seconds.labels(
            operation=context.operation,
            provider=provider_label,
            model=model_label,
            is_mock="true" if is_mock else "false",
            status=status_label,
            test_event=test_label,
        ).observe(max(0.0, float(duration_seconds)))

        try:
            calls = self.repository.model_calls_for_request(context.request_id)
            tool_call_count = self.repository.count_tool_calls_for_request(
                context.request_id
            )
        except StorageError:
            calls = []
            tool_call_count = 0
        input_values = [call["input_tokens"] for call in calls if call["input_tokens"] is not None]
        output_values = [call["output_tokens"] for call in calls if call["output_tokens"] is not None]
        total_values = [call["total_tokens"] for call in calls if call["total_tokens"] is not None]
        input_tokens = sum(input_values) if input_values else None
        output_tokens = sum(output_values) if output_values else None
        total_tokens = sum(total_values) if total_values else None
        usage_source = "provider" if any(
            call["usage_source"] == "provider" for call in calls
        ) else "unavailable"
        cost_rows = [
            call for call in calls if call["estimated_cost"] is not None and call["currency"]
        ]
        currencies = {call["currency"] for call in cost_rows}
        estimated_cost: float | None
        currency: str | None
        if cost_rows and len(currencies) == 1:
            estimated_cost = sum(float(call["estimated_cost"]) for call in cost_rows)
            currency = next(iter(currencies))
            pricing_source = "configured"
        else:
            estimated_cost = None
            currency = None
            pricing_source = "configured" if cost_rows else "unavailable"
        model_duration = (
            sum(float(call["duration_seconds"]) for call in calls) if calls else None
        )
        retry_count = sum(1 for call in calls if int(call["attempt"]) > 1)
        retry_outcome: str | None = None
        if retry_count > 0:
            retry_outcome = "success" if status_label != "error" else "failure"
        if status_label in {"error", "cancelled"}:
            final_stage = safe_stage(error_stage or context.last_error_stage or "unknown")
            final_type = safe_error_type(error_type or context.last_error_type)
        else:
            final_stage = None
            final_type = None

        try:
            self.repository.insert_request(
                request_id=context.request_id,
                created_at=float(self._clock()),
                operation=context.operation,
                provider=provider_label,
                model=model_label,
                is_mock=is_mock,
                status=status_label,
                http_status=http_status,
                error_stage=final_stage,
                error_type=final_type,
                duration_seconds=max(0.0, float(duration_seconds)),
                model_duration_seconds=model_duration,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                total_tokens=total_tokens,
                usage_source=usage_source,
                estimated_cost=estimated_cost,
                currency=currency,
                pricing_source=pricing_source,
                retry_count=retry_count,
                retry_outcome=retry_outcome,
                tool_call_count=tool_call_count,
                test_event=context.test_event,
                synthetic_label=context.synthetic_label,
            )
        except StorageError:
            pass

    async def record_synthetic_event(
        self,
        kind: str,
        *,
        delay_seconds: float = 0.0,
    ) -> dict[str, Any]:
        if kind not in {"error", "delay"}:
            raise TelemetryQueryError("kind должен быть error или delay")
        safe_delay = max(0.0, min(5.0, float(delay_seconds)))
        context = self.start_context(
            f"synthetic_{kind}",
            test_event=True,
            synthetic_label=f"controlled_test_{kind}",
        )
        started = time.perf_counter()
        if kind == "delay":
            if safe_delay > 0:
                await asyncio.sleep(safe_delay)
            duration = max(safe_delay, time.perf_counter() - started)
            status = "completed"
            error_stage: str | None = None
            error_type: str | None = None
        else:
            duration = 0.0
            status = "error"
            error_stage = "synthetic_test"
            error_type = "synthetic_error"
        self.metrics.synthetic_events_total.labels(kind=kind).inc()
        self.record_model_call(
            context,
            provider="test",
            model="controlled-fault",
            is_mock=True,
            duration_seconds=duration,
            status="ok" if kind == "delay" else "error",
            usage=None,
            attempt=1,
            error_type=error_type,
            error_stage=error_stage,
        )
        if kind == "error":
            self.record_error(
                context,
                stage="synthetic_test",
                error_type="synthetic_error",
                operation=context.operation,
            )
        self.finalize_request(
            context,
            provider="test",
            model="controlled-fault",
            is_mock=True,
            status=status,
            http_status=200,
            duration_seconds=duration,
            error_stage=error_stage,
            error_type=error_type,
        )
        return {
            "request_id": context.request_id,
            "kind": kind,
            "test_event": True,
            "synthetic_label": context.synthetic_label,
            "status": status,
            "duration_seconds": round(duration, 6),
        }

    # --- Запросы к API телеметрии -------------------------------------------

    def _period(
        self,
        *,
        period: str | None,
        start: str | None,
        end: str | None,
        now: float | None,
    ) -> Period:
        return resolve_period(
            period=period,
            start=start,
            end=end,
            now=float(self._clock() if now is None else now),
        )

    def get_summary(
        self,
        *,
        period: str | None = None,
        start: str | None = None,
        end: str | None = None,
        include_test_events: bool = False,
        now: float | None = None,
    ) -> dict[str, Any]:
        resolved = self._period(period=period, start=start, end=end, now=now)
        requests = self.repository.request_aggregate(
            resolved.start, resolved.end, include_test=include_test_events
        )
        models = self.repository.model_aggregate(
            resolved.start, resolved.end, include_test=include_test_events
        )
        tools = self.repository.tool_aggregate(
            resolved.start, resolved.end, include_test=include_test_events
        )
        requests_count = requests.get("requests_count", 0)
        errors_count = requests.get("errors_count", 0)
        error_rate = (
            errors_count / requests_count if requests_count > 0 else None
        )
        calls_count = models.get("calls_count", 0)
        input_tokens = models.get("input_tokens")
        output_tokens = models.get("output_tokens")
        total_tokens = models.get("total_tokens")
        tokens_available = any(
            value is not None for value in (input_tokens, output_tokens, total_tokens)
        )
        costs = models.get("costs", [])
        if len(costs) == 1:
            cost_total = costs[0]["estimated_cost"]
            currency = costs[0]["currency"]
            pricing_source = "configured"
        else:
            cost_total = None
            currency = None
            pricing_source = "configured" if costs else "unavailable"
        cost_available = bool(costs)
        missing_data: list[str] = []
        if requests_count == 0:
            missing_data.append("no_requests_in_period")
        if calls_count == 0:
            missing_data.append("no_model_calls_in_period")
        if calls_count > 0 and not tokens_available:
            missing_data.append("usage_unavailable")
        elif models.get("usage_unavailable_calls", 0) > 0:
            missing_data.append("usage_unavailable_for_some_calls")
        if calls_count > 0 and not cost_available:
            missing_data.append("estimated_cost_unavailable")
        elif models.get("cost_unavailable_calls", 0) > 0:
            missing_data.append("cost_unavailable_for_some_calls")
        tool_items = tools.get("items", [])
        tool_calls_count = sum(int(item["calls"]) for item in tool_items)
        retry_attempts = max(
            int(requests.get("retry_attempts", 0)),
            int(models.get("retry_attempts", 0)),
        )
        avg_response = models.get("avg_duration_seconds")
        max_response = models.get("max_duration_seconds")
        return {
            "period": resolved.to_dict(),
            "include_test_events": include_test_events,
            "requests_count": requests_count,
            "total_requests": requests_count,
            "model_calls_count": calls_count,
            "total_model_calls": calls_count,
            "errors_count": errors_count,
            "error_rate": error_rate,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": total_tokens,
            "estimated_cost": cost_total,
            "currency": currency,
            "pricing_source": pricing_source,
            "tokens": {
                "input": input_tokens,
                "output": output_tokens,
                "total": total_tokens,
                "available": tokens_available,
                "calls_with_usage": calls_count - int(models.get("usage_unavailable_calls", 0)),
                "calls_missing_usage": int(models.get("usage_unavailable_calls", 0)),
            },
            "cost": {
                "available": cost_available,
                "estimated_cost": cost_total,
                "currency": currency,
                "by_currency": costs,
                "calls_with_cost": int(models.get("cost_available_calls", 0)),
                "calls_without_cost": int(models.get("cost_unavailable_calls", 0)),
                "pricing_source": pricing_source,
            },
            "avg_response_time_seconds": avg_response,
            "max_response_time_seconds": max_response,
            "avg_request_duration_seconds": requests.get("avg_duration_seconds"),
            "max_request_duration_seconds": requests.get("max_duration_seconds"),
            "retry_attempts": retry_attempts,
            "retry_successes": int(requests.get("retry_successes", 0)),
            "retry_failures": int(requests.get("retry_failures", 0)),
            "retried_requests": int(models.get("retried_requests", 0)),
            "tool_calls_count": tool_calls_count,
            "missing_data": missing_data,
        }

    def get_comparison(
        self,
        *,
        period: str | None = None,
        start: str | None = None,
        end: str | None = None,
        include_test_events: bool = False,
        now: float | None = None,
    ) -> dict[str, Any]:
        resolved = self._period(period=period, start=start, end=end, now=now)
        prev = previous_period(resolved)
        current = self.get_summary(
            start=iso_from_timestamp(resolved.start),
            end=iso_from_timestamp(resolved.end),
            include_test_events=include_test_events,
            now=now,
        )
        previous = self.get_summary(
            start=iso_from_timestamp(prev.start),
            end=iso_from_timestamp(prev.end),
            include_test_events=include_test_events,
            now=now,
        )
        fields = (
            "requests_count",
            "errors_count",
            "error_rate",
            "input_tokens",
            "output_tokens",
            "total_tokens",
            "estimated_cost",
            "avg_response_time_seconds",
            "max_response_time_seconds",
            "retry_attempts",
            "tool_calls_count",
        )
        changes: dict[str, dict[str, Any]] = {}
        for field in fields:
            cur = current.get(field)
            old = previous.get(field)
            if isinstance(cur, (int, float)) and isinstance(old, (int, float)):
                delta = cur - old
                percent = (delta / old * 100.0) if old != 0 else None
                changes[field] = {
                    "current": cur,
                    "previous": old,
                    "delta": delta,
                    "percent_change": percent,
                }
            else:
                changes[field] = {
                    "current": cur,
                    "previous": old,
                    "delta": None,
                    "percent_change": None,
                }
        missing = list(current.get("missing_data", []))
        if previous.get("requests_count", 0) == 0:
            missing.append("no_previous_period_data")
        return {
            "period": current["period"],
            "previous_period": previous["period"],
            "current": current,
            "previous": previous,
            "changes": changes,
            "include_test_events": include_test_events,
            "missing_data": missing,
        }

    @staticmethod
    def _request_item(row: dict[str, Any]) -> dict[str, Any]:
        item = dict(row)
        item["created_at"] = iso_from_timestamp(float(item["created_at"]))
        item["is_mock"] = bool(item["is_mock"])
        item["test_event"] = bool(item["test_event"])
        return item

    def get_requests(
        self,
        *,
        period: str | None = None,
        start: str | None = None,
        end: str | None = None,
        include_test_events: bool = False,
        limit: int = 50,
        order_by: str = "created_at",
        now: float | None = None,
    ) -> dict[str, Any]:
        resolved = self._period(period=period, start=start, end=end, now=now)
        safe_limit = max(1, min(100, int(limit)))
        rows = self.repository.list_requests(
            resolved.start,
            resolved.end,
            include_test=include_test_events,
            limit=safe_limit,
            order_by=order_by,
        )
        return {
            "period": resolved.to_dict(),
            "include_test_events": include_test_events,
            "limit": safe_limit,
            "count": len(rows),
            "items": [self._request_item(row) for row in rows],
        }

    def get_expensive_requests(
        self,
        *,
        period: str | None = None,
        start: str | None = None,
        end: str | None = None,
        include_test_events: bool = False,
        limit: int = 10,
        now: float | None = None,
    ) -> dict[str, Any]:
        resolved = self._period(period=period, start=start, end=end, now=now)
        safe_limit = max(1, min(20, int(limit)))
        rows = self.repository.list_expensive_requests(
            resolved.start,
            resolved.end,
            include_test=include_test_events,
            limit=safe_limit,
        )
        summary = self.get_summary(
            start=iso_from_timestamp(resolved.start),
            end=iso_from_timestamp(resolved.end),
            include_test_events=include_test_events,
            now=now,
        )
        return {
            "period": resolved.to_dict(),
            "include_test_events": include_test_events,
            "limit": safe_limit,
            "cost_available": summary["cost"]["available"],
            "currency": summary["currency"],
            "requests_without_cost": summary["cost"]["calls_without_cost"],
            "items": [
                self._request_item(row)
                for row in rows
            ],
        }

    def get_slowest_requests(
        self,
        *,
        period: str | None = None,
        start: str | None = None,
        end: str | None = None,
        include_test_events: bool = False,
        limit: int = 10,
        now: float | None = None,
    ) -> dict[str, Any]:
        resolved = self._period(period=period, start=start, end=end, now=now)
        safe_limit = max(1, min(20, int(limit)))
        rows = self.repository.list_requests(
            resolved.start,
            resolved.end,
            include_test=include_test_events,
            limit=safe_limit,
            order_by="duration",
        )
        return {
            "period": resolved.to_dict(),
            "include_test_events": include_test_events,
            "limit": safe_limit,
            "items": [self._request_item(row) for row in rows],
        }

    def get_tool_stats(
        self,
        *,
        period: str | None = None,
        start: str | None = None,
        end: str | None = None,
        include_test_events: bool = False,
        now: float | None = None,
    ) -> dict[str, Any]:
        resolved = self._period(period=period, start=start, end=end, now=now)
        data = self.repository.tool_aggregate(
            resolved.start, resolved.end, include_test=include_test_events
        )
        items = data.get("items", [])
        return {
            "period": resolved.to_dict(),
            "include_test_events": include_test_events,
            "total_calls": sum(int(item["calls"]) for item in items),
            "successes": sum(int(item["successes"]) for item in items),
            "errors": sum(int(item["errors"]) for item in items),
            "pending_confirmation": sum(
                int(item["pending_confirmation"]) for item in items
            ),
            "items": items,
        }

    def get_error_stats(
        self,
        *,
        period: str | None = None,
        start: str | None = None,
        end: str | None = None,
        include_test_events: bool = False,
        now: float | None = None,
    ) -> dict[str, Any]:
        resolved = self._period(period=period, start=start, end=end, now=now)
        summary = self.get_summary(
            start=iso_from_timestamp(resolved.start),
            end=iso_from_timestamp(resolved.end),
            include_test_events=include_test_events,
            now=now,
        )
        breakdown = self.repository.error_aggregate(
            resolved.start, resolved.end, include_test=include_test_events
        )
        return {
            "period": resolved.to_dict(),
            "include_test_events": include_test_events,
            "requests_count": summary["requests_count"],
            "errors_count": summary["errors_count"],
            "error_rate": summary["error_rate"],
            "request_errors": breakdown.get("request_errors", []),
            "model_errors": breakdown.get("model_errors", []),
            "tool_errors": breakdown.get("tool_errors", []),
            "retry_attempts": summary["retry_attempts"],
            "retry_successes": summary["retry_successes"],
            "retry_failures": summary["retry_failures"],
            "retried_requests": summary["retried_requests"],
        }

    def get_reports(self, *, limit: int = 10) -> dict[str, Any]:
        safe_limit = max(1, min(20, int(limit)))
        items = self.repository.list_reports(limit=safe_limit)
        for item in items:
            item["created_at"] = iso_from_timestamp(float(item["created_at"]))
            item["period_start"] = iso_from_timestamp(float(item["period_start"]))
            item["period_end"] = iso_from_timestamp(float(item["period_end"]))
            item["test_event"] = bool(item["test_event"])
        return {"count": len(items), "items": items}

    def get_alerts(self, *, limit: int = 20) -> dict[str, Any]:
        safe_limit = max(1, min(50, int(limit)))
        items = self.repository.list_alerts(limit=safe_limit)
        for item in items:
            item["triggered_at"] = iso_from_timestamp(float(item["triggered_at"]))
            item["window_start"] = iso_from_timestamp(float(item["window_start"]))
            item["window_end"] = iso_from_timestamp(float(item["window_end"]))
            item["test_event"] = bool(item["test_event"])
        return {"count": len(items), "items": items}
