"""FastAPI-приложение SaltTalk."""

from __future__ import annotations

import time
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response

from .agent import (
    AGENT_SYSTEM_PROMPT,
    AgentContinuationError,
    AgentConversationNotFoundError,
    AgentConversationPendingError,
    AgentRunner,
    AgentService,
    AgentTurnResult,
    ConfirmationAlreadyUsedError,
    ConfirmationExpiredError,
    ConfirmationNotFoundError,
    PendingActionService,
    ToolRegistry,
    build_default_tool_registry,
)
from .agent.prompts import GENERATE_PROMPT_VERSION
from .ai import (
    AINotConfiguredError,
    AIProvider,
    AIProviderError,
    AIProviderTimeoutError,
    ToolCallingProvider,
    build_provider,
    build_tool_calling_provider,
    resolve_generate_route,
)
from .config import APP_VERSION, Settings, load_settings
from .monitoring import (
    AgentObserver,
    AlertService,
    Metrics,
    MonitoringScheduler,
    TelegramNotifier,
    TelemetryContext,
    TelemetryRepository,
    TelemetryService,
    classify_http_error,
    classify_provider_error,
)
from .monitoring.api import create_monitoring_router, require_monitoring_access
from .monitoring.instrumentation import call_model_with_observability
from .rag import KnowledgeRetriever
from .reliability import (
    BudgetExceededError,
    ConcurrencyLimiter,
    LimitsService,
    QueueRejectedError,
    RateLimitExceededError,
    ReliabilityError,
    ResponseCache,
    build_cache_key,
)
from .salt import decode_salty, encode_salty
from .schemas import (
    AgentChatRequest,
    AgentChatResponse,
    AgentConfirmRequest,
    AgentPendingConfirmation,
    AgentSource,
    AgentToolCallTrace,
    AiGenerateRequest,
    AiGenerateResponse,
    AiStatus,
    HealthResponse,
    TranslateRequest,
    TranslateResponse,
)
from .storage import Database, SQLiteStorage, StorageError


def _extract_sources(result: AgentTurnResult) -> list[AgentSource]:
    """Формирует источники только из реальных результатов search_knowledge."""
    seen: set[str] = set()
    sources: list[AgentSource] = []
    for trace in result.tool_calls:
        if trace.tool != "search_knowledge" or trace.status != "ok":
            continue
        if not isinstance(trace.result, dict):
            continue
        items = trace.result.get("results")
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            chunk_id = item.get("id")
            title = item.get("title")
            text = item.get("text")
            if (
                not isinstance(chunk_id, str)
                or not isinstance(title, str)
                or not isinstance(text, str)
                or chunk_id in seen
            ):
                continue
            raw_score = item.get("score")
            score = (
                float(raw_score)
                if isinstance(raw_score, (int, float)) and not isinstance(raw_score, bool)
                else None
            )
            seen.add(chunk_id)
            sources.append(
                AgentSource(
                    id=chunk_id,
                    title=title,
                    text=text,
                    score=score,
                )
            )
    return sources


def _detail_text(exc: HTTPException) -> str:
    detail = exc.detail
    if isinstance(detail, str):
        return detail
    return str(detail)


def create_app(
    settings: Settings | None = None,
    provider: AIProvider | None = None,
    agent_provider: ToolCallingProvider | None = None,
    agent_registry: ToolRegistry | None = None,
) -> FastAPI:
    """Создаёт приложение. Настройки и провайдер можно подменить в тестах."""
    resolved_settings = settings or load_settings()
    ai_provider = provider or build_provider(resolved_settings)
    if agent_provider is None:
        if isinstance(ai_provider, ToolCallingProvider):
            resolved_agent_provider: ToolCallingProvider = ai_provider
        else:
            resolved_agent_provider = build_tool_calling_provider(resolved_settings)
    else:
        resolved_agent_provider = agent_provider

    database = Database(resolved_settings.database_path)
    storage = SQLiteStorage(database)
    retriever = KnowledgeRetriever(resolved_settings.knowledge_dir)
    metrics = Metrics()
    limits = LimitsService(database, resolved_settings, metrics=metrics)
    cache = ResponseCache(database, resolved_settings)
    concurrency = ConcurrencyLimiter(
        max_concurrent=resolved_settings.ai_max_concurrency,
        max_queue_size=resolved_settings.ai_queue_max_size,
        queue_timeout_seconds=resolved_settings.ai_queue_timeout_seconds,
        metrics=metrics,
    )
    telemetry_repository = TelemetryRepository(database)
    telemetry = TelemetryService(
        repository=telemetry_repository,
        settings=resolved_settings,
        metrics=metrics,
        limits=limits,
    )
    notifier = TelegramNotifier(
        bot_token=resolved_settings.telegram_bot_token,
        chat_id=resolved_settings.telegram_chat_id,
    )
    alert_service = AlertService(
        telemetry=telemetry,
        settings=resolved_settings,
        notifier=notifier,
    )
    observer = AgentObserver(telemetry)
    scheduler = MonitoringScheduler(
        telemetry=telemetry,
        settings=resolved_settings,
        notifier=notifier,
        alerts=alert_service,
    )
    pending_service = PendingActionService(
        storage,
        ttl_seconds=resolved_settings.agent_confirmation_ttl_seconds,
    )
    tool_registry = agent_registry or build_default_tool_registry(
        storage=storage,
        retriever=retriever,
        observer=observer,
    )
    agent_runner = AgentRunner(
        provider=resolved_agent_provider,
        registry=tool_registry,
        settings=resolved_settings,
        telemetry=telemetry,
    )
    agent_service = AgentService(
        runner=agent_runner,
        storage=storage,
        pending_service=pending_service,
        settings=resolved_settings,
        telemetry=telemetry,
        cache=cache,
        concurrency=concurrency,
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        scheduler.start()
        try:
            yield
        finally:
            await scheduler.stop()

    app = FastAPI(
        title="SaltTalk API",
        version=APP_VERSION,
        description=(
            "Backend переводчика на детский солёный язык, AI-помощника и "
            "AI-агента SaltTalk с инструментами, подтверждениями, локальным RAG "
            "и мониторингом. AI-провайдер вызывается только здесь; ключи читаются "
            "из окружения."
        ),
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(resolved_settings.cors_origins),
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def http_metrics_middleware(request: Request, call_next: Any):
        started = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            return response
        finally:
            if request.url.path != "/metrics":
                route = request.scope.get("route")
                route_path = getattr(route, "path", None)
                if not isinstance(route_path, str):
                    route_path = "unmatched"
                metrics.http_request_duration_seconds.labels(
                    method=request.method,
                    route=route_path,
                    status=str(status_code),
                ).observe(time.perf_counter() - started)

    app.state.settings = resolved_settings
    app.state.ai_provider = ai_provider
    app.state.agent_provider = resolved_agent_provider
    app.state.tool_registry = tool_registry
    app.state.storage = storage
    app.state.retriever = retriever
    app.state.pending_service = pending_service
    app.state.agent_service = agent_service
    app.state.metrics = metrics
    app.state.limits = limits
    app.state.cache = cache
    app.state.concurrency = concurrency
    app.state.telemetry = telemetry
    app.state.telemetry_repository = telemetry_repository
    app.state.observer = observer
    app.state.notifier = notifier
    app.state.alert_service = alert_service
    app.state.scheduler = scheduler

    app.include_router(
        create_monitoring_router(
            telemetry=telemetry,
            settings=resolved_settings,
            alerts=alert_service,
            scheduler=scheduler,
            notifier=notifier,
        )
    )

    @app.get(
        "/metrics",
        include_in_schema=False,
        dependencies=[Depends(require_monitoring_access)],
    )
    async def prometheus_metrics() -> Response:
        content, content_type = metrics.render()
        return Response(content=content, media_type=content_type)

    def build_agent_response(result: AgentTurnResult) -> AgentChatResponse:
        pending = result.pending_action
        return AgentChatResponse(
            message=result.message,
            status=result.status,
            tool_calls=[
                AgentToolCallTrace(
                    id=trace.call_id,
                    tool=trace.tool,
                    status=trace.status,
                    arguments=trace.arguments,
                    result=trace.result,
                    error=trace.error,
                )
                for trace in result.tool_calls
            ],
            client_id=result.client_id,
            conversation_id=result.conversation_id,
            pending_confirmation=(
                AgentPendingConfirmation(
                    confirmation_id=pending.confirmation_id,
                    tool=pending.tool,
                    arguments=pending.arguments,
                    summary=pending.summary,
                    expires_at=pending.expires_at,
                )
                if pending is not None
                else None
            ),
            sources=_extract_sources(result),
            provider=resolved_agent_provider.name,  # type: ignore[arg-type]
            model=result.model or resolved_agent_provider.model,
            is_mock=resolved_agent_provider.is_mock,
            notice=resolved_agent_provider.agent_notice,
        )

    def record_endpoint_error(
        context: TelemetryContext,
        *,
        status_code: int,
        detail: str,
        operation: str,
    ) -> tuple[str, str]:
        stage, error_type = classify_http_error(status_code, detail)
        if context.last_error_stage is None:
            telemetry.record_error(
                context,
                stage=stage,
                error_type=error_type,
                operation=operation,
            )
        return (
            context.last_error_stage or stage,
            context.last_error_type or error_type,
        )

    def enforce_request_limits(
        context: TelemetryContext,
        *,
        operation: str,
        user_key: str | None,
    ) -> None:
        try:
            limits.assert_budget_available()
        except BudgetExceededError as exc:
            telemetry.record_error(
                context,
                stage="budget",
                error_type="budget_exceeded",
                operation=operation,
            )
            raise HTTPException(status_code=429, detail=str(exc)) from exc
        except ReliabilityError as exc:
            telemetry.record_error(
                context,
                stage="budget",
                error_type="unexpected_error",
                operation=operation,
            )
            raise HTTPException(status_code=503, detail="Ошибка хранилища.") from exc
        try:
            decision = limits.consume_user_request(user_key)
        except ReliabilityError as exc:
            telemetry.record_error(
                context,
                stage="rate_limit",
                error_type="unexpected_error",
                operation=operation,
            )
            raise HTTPException(status_code=503, detail="Ошибка хранилища.") from exc
        if not decision.allowed:
            metrics.rate_limit_rejections_total.inc()
            exc = RateLimitExceededError(
                limit=decision.limit,
                window_seconds=decision.window_seconds,
                retry_after_seconds=decision.retry_after_seconds,
            )
            telemetry.record_error(
                context,
                stage="rate_limit",
                error_type="rate_limit_exceeded",
                operation=operation,
            )
            raise HTTPException(
                status_code=429,
                detail=str(exc),
                headers={
                    "Retry-After": str(max(1, int(decision.retry_after_seconds))),
                },
            )

    def record_queue_error(
        context: TelemetryContext,
        *,
        operation: str,
        exc: QueueRejectedError,
    ) -> None:
        telemetry.record_error(
            context,
            stage="queue",
            error_type="queue_full" if exc.reason == "full" else "queue_timeout",
            operation=operation,
        )

    @app.get("/health", response_model=HealthResponse, tags=["system"])
    async def health() -> HealthResponse:
        ai_status = AiStatus(
            provider=ai_provider.name,  # type: ignore[arg-type]
            model=ai_provider.model,
            is_mock=ai_provider.is_mock,
            available=ai_provider.available,
            notice=ai_provider.notice,
        )
        return HealthResponse(
            status="ok" if ai_provider.available else "degraded",
            service="salttalk-api",
            version=APP_VERSION,
            ai=ai_status,
        )

    @app.post("/api/translate", response_model=TranslateResponse, tags=["translate"])
    async def translate_to_salty(payload: TranslateRequest) -> TranslateResponse:
        return TranslateResponse(
            text=payload.text,
            translated=encode_salty(payload.text),
            direction="to_salty",
        )

    @app.post("/api/translate/decode", response_model=TranslateResponse, tags=["translate"])
    async def translate_from_salty(payload: TranslateRequest) -> TranslateResponse:
        return TranslateResponse(
            text=payload.text,
            translated=decode_salty(payload.text),
            direction="from_salty",
        )

    @app.post("/api/ai/generate", response_model=AiGenerateResponse, tags=["ai"])
    async def generate_ai_phrase(payload: AiGenerateRequest) -> AiGenerateResponse:
        context = telemetry.start_context("ai_generate")
        started = time.perf_counter()
        request_status = "error"
        http_status = 500
        error_stage: str | None = None
        error_type: str | None = None
        try:
            try:
                enforce_request_limits(
                    context,
                    operation="ai_generate",
                    user_key="anonymous",
                )
            except HTTPException as exc:
                http_status = exc.status_code
                error_stage = context.last_error_stage
                error_type = context.last_error_type
                raise

            route = resolve_generate_route(
                ai_provider,
                payload.prompt,
                resolved_settings,
            )
            cache_key: str | None = None
            if cache.enabled:
                cache_key = build_cache_key(
                    kind="ai_generate",
                    request=payload.prompt,
                    provider=route.provider_name,
                    model=route.model,
                    generation_params={"temperature": 0.8},
                    prompt_version=GENERATE_PROMPT_VERSION,
                )
                cached = cache.get(cache_key)
                if (
                    cached is not None
                    and isinstance(cached.get("plain_phrase"), str)
                    and isinstance(cached.get("explanation"), str)
                ):
                    telemetry.record_cache_hit("ai_generate")
                    request_status = "completed"
                    http_status = 200
                    return AiGenerateResponse(
                        prompt=payload.prompt,
                        plain_phrase=cached["plain_phrase"],
                        salty_phrase=encode_salty(cached["plain_phrase"]),
                        explanation=cached["explanation"],
                        provider=route.provider_name,  # type: ignore[arg-type]
                        model=route.model,
                        is_mock=route.is_mock,
                        notice=getattr(route.provider, "notice", None),
                    )
                telemetry.record_cache_miss("ai_generate")

            async def _call_generate() -> Any:
                return await route.provider.generate(payload.prompt)

            try:
                if resolved_settings.ai_max_concurrency > 0:
                    async with concurrency.slot():
                        idea = await call_model_with_observability(
                            telemetry=telemetry,
                            context=context,
                            settings=resolved_settings,
                            provider_name=route.provider_name,
                            model=route.model,
                            is_mock=route.is_mock,
                            operation="ai_generate",
                            call=_call_generate,
                            usage_extractor=lambda result: result.usage,
                            timeout_seconds=resolved_settings.ai_timeout_seconds,
                            estimated_usage=route.provider.estimate_usage(payload.prompt),
                        )
                else:
                    idea = await call_model_with_observability(
                        telemetry=telemetry,
                        context=context,
                        settings=resolved_settings,
                        provider_name=route.provider_name,
                        model=route.model,
                        is_mock=route.is_mock,
                        operation="ai_generate",
                        call=_call_generate,
                        usage_extractor=lambda result: result.usage,
                        timeout_seconds=resolved_settings.ai_timeout_seconds,
                        estimated_usage=route.provider.estimate_usage(payload.prompt),
                    )
            except BudgetExceededError as exc:
                http_status = 429
                error_stage, error_type = record_endpoint_error(
                    context,
                    status_code=429,
                    detail=str(exc),
                    operation="ai_generate",
                )
                raise HTTPException(status_code=429, detail=str(exc)) from exc
            except QueueRejectedError as exc:
                record_queue_error(context, operation="ai_generate", exc=exc)
                http_status = 503
                error_stage = context.last_error_stage
                error_type = context.last_error_type
                raise HTTPException(
                    status_code=503,
                    detail=str(exc),
                    headers={"Retry-After": "1"},
                ) from exc
            except AINotConfiguredError as exc:
                http_status = 503
                error_stage, error_type = record_endpoint_error(
                    context,
                    status_code=503,
                    detail=str(exc),
                    operation="ai_generate",
                )
                raise HTTPException(status_code=503, detail=str(exc)) from exc
            except AIProviderTimeoutError as exc:
                http_status = 504
                error_stage, error_type = record_endpoint_error(
                    context,
                    status_code=504,
                    detail=str(exc),
                    operation="ai_generate",
                )
                raise HTTPException(status_code=504, detail=str(exc)) from exc
            except AIProviderError as exc:
                http_status = 502
                error_stage, error_type = record_endpoint_error(
                    context,
                    status_code=502,
                    detail=str(exc),
                    operation="ai_generate",
                )
                raise HTTPException(status_code=502, detail=str(exc)) from exc

            plain_phrase = idea.plain_phrase.strip()
            explanation = idea.explanation.strip()
            if not plain_phrase or not explanation:
                http_status = 502
                error_stage, error_type = record_endpoint_error(
                    context,
                    status_code=502,
                    detail="AI-провайдер вернул пустую фразу или объяснение.",
                    operation="ai_generate",
                )
                raise HTTPException(
                    status_code=502,
                    detail="AI-провайдер вернул пустую фразу или объяснение.",
                )
            if cache_key is not None:
                cache.set(
                    cache_key,
                    {
                        "plain_phrase": plain_phrase,
                        "explanation": explanation,
                    },
                )
            request_status = "completed"
            http_status = 200
            return AiGenerateResponse(
                prompt=payload.prompt,
                plain_phrase=plain_phrase,
                salty_phrase=encode_salty(plain_phrase),
                explanation=explanation,
                provider=route.provider_name,  # type: ignore[arg-type]
                model=route.model,
                is_mock=route.is_mock,
                notice=getattr(route.provider, "notice", None),
            )
        finally:
            telemetry.finalize_request(
                context,
                provider=ai_provider.name,
                model=ai_provider.model,
                is_mock=ai_provider.is_mock,
                status=request_status,
                http_status=http_status,
                duration_seconds=time.perf_counter() - started,
                error_stage=error_stage,
                error_type=error_type,
            )

    @app.post("/api/agent/chat", response_model=AgentChatResponse, tags=["agent"])
    async def agent_chat(payload: AgentChatRequest) -> AgentChatResponse:
        context = telemetry.start_context("agent_chat")
        started = time.perf_counter()
        request_status = "error"
        http_status = 500
        error_stage: str | None = None
        error_type: str | None = None
        try:
            try:
                enforce_request_limits(
                    context,
                    operation="agent_chat",
                    user_key=payload.client_id,
                )
                result = await agent_service.chat(
                    message=payload.message,
                    history=payload.history,
                    client_id=payload.client_id,
                    conversation_id=payload.conversation_id,
                    telemetry_context=context,
                )
            except HTTPException as exc:
                http_status = exc.status_code
                error_stage = context.last_error_stage
                error_type = context.last_error_type
                raise
            except BudgetExceededError as exc:
                http_status = 429
                error_stage, error_type = record_endpoint_error(
                    context,
                    status_code=429,
                    detail=str(exc),
                    operation="agent_chat",
                )
                raise HTTPException(status_code=429, detail=str(exc)) from exc
            except QueueRejectedError as exc:
                record_queue_error(context, operation="agent_chat", exc=exc)
                http_status = 503
                error_stage = context.last_error_stage
                error_type = context.last_error_type
                raise HTTPException(
                    status_code=503,
                    detail=str(exc),
                    headers={"Retry-After": "1"},
                ) from exc
            except AINotConfiguredError as exc:
                http_status = 503
                error_stage, error_type = record_endpoint_error(
                    context,
                    status_code=503,
                    detail=str(exc),
                    operation="agent_chat",
                )
                raise HTTPException(status_code=503, detail=str(exc)) from exc
            except AIProviderTimeoutError as exc:
                http_status = 504
                error_stage, error_type = record_endpoint_error(
                    context,
                    status_code=504,
                    detail=str(exc),
                    operation="agent_chat",
                )
                raise HTTPException(status_code=504, detail=str(exc)) from exc
            except AIProviderError as exc:
                http_status = 502
                error_stage, error_type = record_endpoint_error(
                    context,
                    status_code=502,
                    detail=str(exc),
                    operation="agent_chat",
                )
                raise HTTPException(status_code=502, detail=str(exc)) from exc
            except AgentConversationNotFoundError as exc:
                http_status = 404
                error_stage, error_type = record_endpoint_error(
                    context,
                    status_code=404,
                    detail="Диалог не найден.",
                    operation="agent_chat",
                )
                raise HTTPException(status_code=404, detail="Диалог не найден.") from exc
            except AgentConversationPendingError as exc:
                detail = (
                    "В диалоге есть незавершённое подтверждение. Сначала подтвердите "
                    "или отклоните действие перед новым сообщением."
                )
                http_status = 409
                error_stage, error_type = record_endpoint_error(
                    context,
                    status_code=409,
                    detail=detail,
                    operation="agent_chat",
                )
                raise HTTPException(status_code=409, detail=detail) from exc
            except StorageError as exc:
                http_status = 503
                error_stage, error_type = record_endpoint_error(
                    context,
                    status_code=503,
                    detail="Ошибка хранилища.",
                    operation="agent_chat",
                )
                raise HTTPException(status_code=503, detail="Ошибка хранилища.") from exc
            request_status = result.status
            http_status = 200
            return build_agent_response(result)
        finally:
            telemetry.finalize_request(
                context,
                provider=resolved_agent_provider.name,
                model=resolved_agent_provider.model,
                is_mock=resolved_agent_provider.is_mock,
                status=request_status,
                http_status=http_status,
                duration_seconds=time.perf_counter() - started,
                error_stage=error_stage,
                error_type=error_type,
            )

    @app.post("/api/agent/confirm", response_model=AgentChatResponse, tags=["agent"])
    async def agent_confirm(payload: AgentConfirmRequest) -> AgentChatResponse:
        context = telemetry.start_context("agent_confirm")
        started = time.perf_counter()
        request_status = "error"
        http_status = 500
        error_stage: str | None = None
        error_type: str | None = None
        try:
            try:
                enforce_request_limits(
                    context,
                    operation="agent_confirm",
                    user_key=payload.client_id,
                )
                result = await agent_service.confirm(
                    confirmation_id=payload.confirmation_id,
                    client_id=payload.client_id,
                    approved=payload.approved,
                    conversation_id=payload.conversation_id,
                    telemetry_context=context,
                )
            except HTTPException as exc:
                http_status = exc.status_code
                error_stage = context.last_error_stage
                error_type = context.last_error_type
                raise
            except ConfirmationNotFoundError as exc:
                http_status = 404
                error_stage, error_type = record_endpoint_error(
                    context,
                    status_code=404,
                    detail="Подтверждение не найдено.",
                    operation="agent_confirm",
                )
                raise HTTPException(status_code=404, detail="Подтверждение не найдено.") from exc
            except ConfirmationExpiredError as exc:
                http_status = 410
                error_stage, error_type = record_endpoint_error(
                    context,
                    status_code=410,
                    detail="Срок действия подтверждения истёк.",
                    operation="agent_confirm",
                )
                raise HTTPException(
                    status_code=410,
                    detail="Срок действия подтверждения истёк.",
                ) from exc
            except ConfirmationAlreadyUsedError as exc:
                http_status = 409
                error_stage, error_type = record_endpoint_error(
                    context,
                    status_code=409,
                    detail="Подтверждение уже использовано.",
                    operation="agent_confirm",
                )
                raise HTTPException(
                    status_code=409,
                    detail="Подтверждение уже использовано.",
                ) from exc
            except AgentContinuationError as exc:
                http_status = exc.http_status
                error_stage, error_type = record_endpoint_error(
                    context,
                    status_code=exc.http_status,
                    detail=exc.detail,
                    operation="agent_confirm",
                )
                raise HTTPException(
                    status_code=exc.http_status,
                    detail=exc.detail,
                ) from exc
            except AINotConfiguredError as exc:
                http_status = 503
                error_stage, error_type = record_endpoint_error(
                    context,
                    status_code=503,
                    detail=str(exc),
                    operation="agent_confirm",
                )
                raise HTTPException(status_code=503, detail=str(exc)) from exc
            except AIProviderTimeoutError as exc:
                http_status = 504
                error_stage, error_type = record_endpoint_error(
                    context,
                    status_code=504,
                    detail=str(exc),
                    operation="agent_confirm",
                )
                raise HTTPException(status_code=504, detail=str(exc)) from exc
            except AIProviderError as exc:
                http_status = 502
                error_stage, error_type = record_endpoint_error(
                    context,
                    status_code=502,
                    detail=str(exc),
                    operation="agent_confirm",
                )
                raise HTTPException(status_code=502, detail=str(exc)) from exc
            except AgentConversationNotFoundError as exc:
                http_status = 404
                error_stage, error_type = record_endpoint_error(
                    context,
                    status_code=404,
                    detail="Диалог не найден.",
                    operation="agent_confirm",
                )
                raise HTTPException(status_code=404, detail="Диалог не найден.") from exc
            except StorageError as exc:
                http_status = 503
                error_stage, error_type = record_endpoint_error(
                    context,
                    status_code=503,
                    detail="Ошибка хранилища.",
                    operation="agent_confirm",
                )
                raise HTTPException(status_code=503, detail="Ошибка хранилища.") from exc
            request_status = result.status
            http_status = 200
            return build_agent_response(result)
        finally:
            telemetry.finalize_request(
                context,
                provider=resolved_agent_provider.name,
                model=resolved_agent_provider.model,
                is_mock=resolved_agent_provider.is_mock,
                status=request_status,
                http_status=http_status,
                duration_seconds=time.perf_counter() - started,
                error_stage=error_stage,
                error_type=error_type,
            )

    return app


app = create_app()
