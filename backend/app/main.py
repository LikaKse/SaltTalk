"""FastAPI-приложение SaltTalk."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from .agent import (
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
from .ai import (
    AINotConfiguredError,
    AIProvider,
    AIProviderError,
    ToolCallingProvider,
    build_provider,
    build_tool_calling_provider,
)
from .config import APP_VERSION, Settings, load_settings
from .rag import KnowledgeRetriever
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

    storage = SQLiteStorage(Database(resolved_settings.database_path))
    retriever = KnowledgeRetriever(resolved_settings.knowledge_dir)
    pending_service = PendingActionService(
        storage,
        ttl_seconds=resolved_settings.agent_confirmation_ttl_seconds,
    )
    tool_registry = agent_registry or build_default_tool_registry(
        storage=storage,
        retriever=retriever,
    )
    agent_runner = AgentRunner(
        provider=resolved_agent_provider,
        registry=tool_registry,
        settings=resolved_settings,
    )
    agent_service = AgentService(
        runner=agent_runner,
        storage=storage,
        pending_service=pending_service,
        settings=resolved_settings,
    )

    app = FastAPI(
        title="SaltTalk API",
        version=APP_VERSION,
        description=(
            "Backend переводчика на детский солёный язык, AI-помощника и "
            "AI-агента SaltTalk с инструментами, подтверждениями и локальным RAG. "
            "AI-провайдер вызывается только здесь; ключи читаются из окружения."
        ),
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(resolved_settings.cors_origins),
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.settings = resolved_settings
    app.state.ai_provider = ai_provider
    app.state.agent_provider = resolved_agent_provider
    app.state.tool_registry = tool_registry
    app.state.storage = storage
    app.state.retriever = retriever
    app.state.pending_service = pending_service
    app.state.agent_service = agent_service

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
            model=resolved_agent_provider.model,
            is_mock=resolved_agent_provider.is_mock,
            notice=resolved_agent_provider.agent_notice,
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
        try:
            idea = await ai_provider.generate(payload.prompt)
        except AINotConfiguredError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except AIProviderError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

        plain_phrase = idea.plain_phrase.strip()
        explanation = idea.explanation.strip()
        if not plain_phrase or not explanation:
            raise HTTPException(
                status_code=502,
                detail="AI-провайдер вернул пустую фразу или объяснение.",
            )

        return AiGenerateResponse(
            prompt=payload.prompt,
            plain_phrase=plain_phrase,
            salty_phrase=encode_salty(plain_phrase),
            explanation=explanation,
            provider=ai_provider.name,  # type: ignore[arg-type]
            model=ai_provider.model,
            is_mock=ai_provider.is_mock,
            notice=ai_provider.notice,
        )

    @app.post("/api/agent/chat", response_model=AgentChatResponse, tags=["agent"])
    async def agent_chat(payload: AgentChatRequest) -> AgentChatResponse:
        try:
            result = await agent_service.chat(
                message=payload.message,
                history=payload.history,
                client_id=payload.client_id,
                conversation_id=payload.conversation_id,
            )
        except AINotConfiguredError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except AIProviderError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        except AgentConversationNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Диалог не найден.") from exc
        except AgentConversationPendingError as exc:
            raise HTTPException(
                status_code=409,
                detail=(
                    "В диалоге есть незавершённое подтверждение. Сначала подтвердите "
                    "или отклоните действие перед новым сообщением."
                ),
            ) from exc
        except StorageError as exc:
            raise HTTPException(status_code=503, detail="Ошибка хранилища.") from exc
        return build_agent_response(result)

    @app.post("/api/agent/confirm", response_model=AgentChatResponse, tags=["agent"])
    async def agent_confirm(payload: AgentConfirmRequest) -> AgentChatResponse:
        try:
            result = await agent_service.confirm(
                confirmation_id=payload.confirmation_id,
                client_id=payload.client_id,
                approved=payload.approved,
                conversation_id=payload.conversation_id,
            )
        except ConfirmationNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Подтверждение не найдено.") from exc
        except ConfirmationExpiredError as exc:
            raise HTTPException(
                status_code=410,
                detail="Срок действия подтверждения истёк.",
            ) from exc
        except ConfirmationAlreadyUsedError as exc:
            raise HTTPException(
                status_code=409,
                detail="Подтверждение уже использовано.",
            ) from exc
        except AgentContinuationError as exc:
            raise HTTPException(
                status_code=exc.http_status,
                detail=exc.detail,
            ) from exc
        except AINotConfiguredError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except AIProviderError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        except AgentConversationNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Диалог не найден.") from exc
        except StorageError as exc:
            raise HTTPException(status_code=503, detail="Ошибка хранилища.") from exc
        return build_agent_response(result)

    return app


app = create_app()
