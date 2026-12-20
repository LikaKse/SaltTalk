"""Инструментирование реальных вызовов AI-провайдера и retry-политики."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import TypeVar

from ..ai.base import (
    AINotConfiguredError,
    AIProviderError,
    AIProviderPermanentError,
    AIProviderTimeoutError,
    AIProviderTransientError,
    ModelUsage,
)
from ..config import Settings
from .service import (
    TelemetryContext,
    TelemetryService,
    classify_provider_error,
)

T = TypeVar("T")

_MAX_RETRY_DELAY_SECONDS = 30.0


def is_transient_provider_error(exc: BaseException) -> bool:
    """Повторяем только временные ошибки; валидация/4xx/лимиты — нет."""
    if isinstance(exc, (AINotConfiguredError, AIProviderPermanentError)):
        return False
    if isinstance(exc, (AIProviderTimeoutError, AIProviderTransientError)):
        return True
    if isinstance(exc, AIProviderError):
        # Совместимость с провайдерами/тестами, бросающими базовый AIProviderError.
        message = str(exc).lower()
        if " http 4" in message or "http 4" in message:
            return "http 408" in message or "http 409" in message or "http 425" in message or "http 429" in message
        if "валидац" in message or "некорректн" in message or "формат" in message:
            return False
        return (
            "вовремя" in message
            or "timeout" in message
            or "подключиться" in message
            or "http 5" in message
            or "http 429" in message
            or "http 408" in message
        )
    return False


async def call_model_with_observability(
    *,
    telemetry: TelemetryService | None,
    context: TelemetryContext | None,
    settings: Settings,
    provider_name: str,
    model: str,
    is_mock: bool,
    operation: str,
    call: Callable[[], Awaitable[T]],
    usage_extractor: Callable[[T], ModelUsage | None],
    timeout_seconds: float | None = None,
    estimated_usage: ModelUsage | None = None,
) -> T:
    """Вызывает провайдера с таймаутом, retry только временных ошибок и метриками.

    Exponential backoff: ``AI_RETRY_BACKOFF_SECONDS * 2^(attempt-1)``.
    AINotConfiguredError, HTTP 4xx (кроме 408/409/425/429), ошибки формата и
    валидации не повторяются. Таймаут отменяет зависший вызов через asyncio.wait_for.
    """
    attempts = max(0, int(settings.ai_max_retries)) + 1
    effective_timeout = settings.ai_timeout_seconds
    if timeout_seconds is not None:
        effective_timeout = min(effective_timeout, max(0.001, float(timeout_seconds)))
    effective_timeout = max(0.001, float(effective_timeout))

    for attempt in range(1, attempts + 1):
        reservation_id: str | None = None
        if telemetry is not None and estimated_usage is not None:
            reservation_id = telemetry.reserve_budget_for_usage(
                provider=provider_name,
                model=model,
                estimated_usage=estimated_usage,
            )
        started = time.perf_counter()
        provider_call_started = False

        async def _invoke_provider() -> T:
            nonlocal provider_call_started
            provider_call_started = True
            return await call()

        try:
            try:
                result = await asyncio.wait_for(
                    _invoke_provider(), timeout=effective_timeout
                )
            except asyncio.TimeoutError as exc:
                raise AIProviderTimeoutError("AI-провайдер не ответил вовремя.") from exc
        except asyncio.CancelledError:
            # Отмена запроса клиентом. Не делаем retry. Если провайдер ещё не вызывался,
            # резерв освобождается без расхода. Если вызов уже отправлен, а usage не получен,
            # применяется консервативная политика: ожидаемая стоимость резерва списывается
            # как неизвестный расход (unknown_cost_calls), чтобы отмена не обходила бюджет.
            duration = time.perf_counter() - started
            if telemetry is not None:
                if provider_call_started:
                    if reservation_id:
                        # Идемпотентно закрывает резерв; повторная отмена не спишет дважды.
                        telemetry.settle_cancelled_budget_reservation(reservation_id)
                    else:
                        telemetry.record_cancelled_unknown_cost()
                elif reservation_id:
                    telemetry.release_budget_reservation(reservation_id)
            if telemetry is not None:
                telemetry.record_model_call(
                    context,
                    provider=provider_name,
                    model=model,
                    is_mock=is_mock,
                    duration_seconds=duration,
                    status="error",
                    usage=None,
                    attempt=attempt,
                    error_type="request_cancelled",
                    error_stage="model_call",
                    charge_budget=False,
                )
                telemetry.record_error(
                    context,
                    stage="model_call",
                    error_type="request_cancelled",
                    operation=operation,
                )
                telemetry.record_provider_error(
                    provider=provider_name,
                    model=model,
                    is_mock=is_mock,
                    error_type="request_cancelled",
                )
            raise
        except Exception as exc:
            duration = time.perf_counter() - started
            if telemetry is not None and reservation_id:
                telemetry.release_budget_reservation(reservation_id)
            error_type = classify_provider_error(exc)
            stage = "model_call"
            if telemetry is not None:
                telemetry.record_model_call(
                    context,
                    provider=provider_name,
                    model=model,
                    is_mock=is_mock,
                    duration_seconds=duration,
                    status="error",
                    usage=None,
                    attempt=attempt,
                    error_type=error_type,
                    error_stage=stage,
                    charge_budget=False,
                )
                telemetry.record_error(
                    context,
                    stage=stage,
                    error_type=error_type,
                    operation=operation,
                )
                telemetry.record_provider_error(
                    provider=provider_name,
                    model=model,
                    is_mock=is_mock,
                    error_type=error_type,
                )
            should_retry = (
                not isinstance(exc, AINotConfiguredError)
                and is_transient_provider_error(exc)
                and attempt < attempts
            )
            if should_retry:
                if telemetry is not None:
                    telemetry.record_retry_attempt(
                        context,
                        provider=provider_name,
                        model=model,
                        is_mock=is_mock,
                        stage=stage,
                    )
                backoff = min(
                    settings.ai_retry_backoff_seconds * (2 ** (attempt - 1)),
                    _MAX_RETRY_DELAY_SECONDS,
                )
                if backoff > 0:
                    await asyncio.sleep(backoff)
                continue
            if attempt > 1 and telemetry is not None:
                telemetry.record_retry_outcome(
                    context,
                    provider=provider_name,
                    model=model,
                    is_mock=is_mock,
                    outcome="failure",
                )
            raise
        else:
            duration = time.perf_counter() - started
            usage = usage_extractor(result)
            if telemetry is not None:
                telemetry.record_model_call(
                    context,
                    provider=provider_name,
                    model=model,
                    is_mock=is_mock,
                    duration_seconds=duration,
                    status="ok",
                    usage=usage,
                    attempt=attempt,
                    reservation_id=reservation_id,
                )
                if attempt > 1:
                    telemetry.record_retry_outcome(
                        context,
                        provider=provider_name,
                        model=model,
                        is_mock=is_mock,
                        outcome="success",
                    )
            return result
    raise AssertionError("unreachable")
