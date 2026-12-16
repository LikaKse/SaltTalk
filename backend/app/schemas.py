"""Pydantic-схемы API SaltTalk (источник истины для TypeScript-контрактов)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_TEXT_LENGTH = 10_000
MAX_PROMPT_LENGTH = 1_000


class TranslateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(
        max_length=MAX_TEXT_LENGTH,
        description="Текст для перевода. Пробелы и пустые строки сохраняются.",
    )


class TranslateResponse(BaseModel):
    text: str = Field(description="Исходный текст запроса.")
    translated: str = Field(description="Результат перевода.")
    direction: Literal["to_salty", "from_salty"] = Field(description="Направление перевода.")


class AiGenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: str = Field(
        min_length=1,
        max_length=MAX_PROMPT_LENGTH,
        description="Запрос пользователя: о чём придумать забавную фразу.",
    )

    @field_validator("prompt")
    @classmethod
    def validate_prompt_not_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("prompt не должен состоять только из пробелов")
        return cleaned


class AiStatus(BaseModel):
    provider: Literal["mock", "openai"]
    model: str
    is_mock: bool
    available: bool
    notice: str | None


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    service: Literal["salttalk-api"]
    version: str
    ai: AiStatus


class AiGenerateResponse(BaseModel):
    prompt: str
    plain_phrase: str = Field(description="Обычная русская фраза, придуманная провайдером.")
    salty_phrase: str = Field(description="Та же фраза, переведённая детерминированным алгоритмом.")
    explanation: str
    provider: Literal["mock", "openai"]
    model: str
    is_mock: bool
    notice: str | None
