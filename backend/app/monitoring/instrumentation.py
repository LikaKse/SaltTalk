"""Инструментирование реальных вызовов AI-провайдера и retry-политики."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import TypeVar

from ..ai.base import AINotConfiguredError, AIProviderError, ModelUsage
from ..config import Settings
from .service import (
    TelemetryContext,
    TelemetryService,
    classify_provider_error,
    safe_stage,
)

T = TypeVar("T")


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
) -> T:
    """Вызывает провайдера, применяет retry и фиксирует фактические метрики.

    Повторные попытки не выполняются при AINotConfiguredError; при ошибках
    AIProviderError число повторов ограничено AI_MAX_RETRIES (по умолчанию 0).
    """
    attempts = max(0, int(settings.ai_max_retries)) + 1
    for attempt in range(1, attempts + 1):
        started = time.perf_counter()
        try:
            result = await call()
        except Exception as exc:
            duration = time.perf_counter() - started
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
                )
                telemetry.record_error(
                    context,
                    stage=stage,
                    error_type=error_type,
                    operation=operation,
                )
            should_retry = (
                isinstance(exc, AIProviderError)
                and not isinstance(exc, AINotConfiguredError)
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
                if settings.ai_retry_backoff_seconds > 0:
                    await asyncio.sleep(settings.ai_retry_backoff_seconds)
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
