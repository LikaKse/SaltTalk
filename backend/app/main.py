"""FastAPI-приложение SaltTalk."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from .ai import AIProvider, AIProviderError, AINotConfiguredError, build_provider
from .config import APP_VERSION, Settings, load_settings
from .salt import decode_salty, encode_salty
from .schemas import (
    AiGenerateRequest,
    AiGenerateResponse,
    AiStatus,
    HealthResponse,
    TranslateRequest,
    TranslateResponse,
)


def create_app(
    settings: Settings | None = None,
    provider: AIProvider | None = None,
) -> FastAPI:
    """Создаёт приложение. Настройки и провайдер можно подменить в тестах."""
    resolved_settings = settings or load_settings()
    ai_provider = provider or build_provider(resolved_settings)

    app = FastAPI(
        title="SaltTalk API",
        version=APP_VERSION,
        description=(
            "Backend переводчика на детский солёный язык и AI-помощника SaltTalk. "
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

    return app


app = create_app()
