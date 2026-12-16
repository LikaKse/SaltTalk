"""Pydantic-схемы API SaltTalk (источник истины для TypeScript-контрактов)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MAX_TEXT_LENGTH = 10_000
MAX_PROMPT_LENGTH = 1_000
MAX_AGENT_MESSAGE_LENGTH = 1_000
MAX_AGENT_HISTORY_ITEMS = 50
MAX_AGENT_HISTORY_MESSAGE_LENGTH = 2_000
MAX_CLIENT_ID_LENGTH = 128
MAX_CONVERSATION_ID_LENGTH = 128
MAX_CONFIRMATION_ID_LENGTH = 512
ANONYMOUS_ID_PATTERN = r"^[A-Za-z0-9_.:-]+$"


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


class AgentHistoryMessage(BaseModel):
    """Предыдущее сообщение диалога, переданное клиентом.

    Клиент может передавать только user/assistant: system и tool-сообщения
    формируются исключительно backend.
    """

    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=MAX_AGENT_HISTORY_MESSAGE_LENGTH)


class AgentChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(
        min_length=1,
        max_length=MAX_AGENT_MESSAGE_LENGTH,
        description="Сообщение пользователя агенту SaltTalk.",
    )
    history: list[AgentHistoryMessage] = Field(
        default_factory=list,
        max_length=MAX_AGENT_HISTORY_ITEMS,
        description="Необязательная ограниченная история предыдущих реплик.",
    )
    client_id: str | None = Field(
        default=None,
        max_length=MAX_CLIENT_ID_LENGTH,
        pattern=ANONYMOUS_ID_PATTERN,
        description=(
            "Необязательный анонимный идентификатор клиента для изоляции сохранённых "
            "переводов и подтверждений. Не является аутентификацией."
        ),
    )
    conversation_id: str | None = Field(
        default=None,
        max_length=MAX_CONVERSATION_ID_LENGTH,
        pattern=ANONYMOUS_ID_PATTERN,
        description="Необязательный идентификатор диалога, выданный backend ранее.",
    )

    @field_validator("message")
    @classmethod
    def validate_message_not_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("message не должен состоять только из пробелов")
        return cleaned

    @model_validator(mode="after")
    def validate_conversation_owner(self) -> "AgentChatRequest":
        if self.conversation_id is not None and self.client_id is None:
            raise ValueError("client_id обязателен при передаче conversation_id")
        return self


class AgentPendingConfirmation(BaseModel):
    confirmation_id: str = Field(description="Непрозрачный одноразовый токен подтверждения.")
    tool: str
    arguments: dict[str, Any]
    summary: str
    expires_at: str


class AgentSource(BaseModel):
    id: str
    title: str
    text: str
    score: float | None = None


class AgentConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmation_id: str = Field(
        min_length=1,
        max_length=MAX_CONFIRMATION_ID_LENGTH,
        description="Токен из pending_confirmation.confirmation_id.",
    )
    client_id: str = Field(
        min_length=1,
        max_length=MAX_CLIENT_ID_LENGTH,
        pattern=ANONYMOUS_ID_PATTERN,
        description="Анонимный client_id, которому принадлежит подтверждение.",
    )
    approved: bool = Field(description="true — подтвердить действие, false — отклонить.")
    conversation_id: str | None = Field(
        default=None,
        max_length=MAX_CONVERSATION_ID_LENGTH,
        pattern=ANONYMOUS_ID_PATTERN,
        description="Необязательный id диалога; если передан, должен совпадать с сохранённым.",
    )

    @field_validator("confirmation_id")
    @classmethod
    def validate_confirmation_id_not_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("confirmation_id не должен состоять только из пробелов")
        return cleaned


class AgentToolCallTrace(BaseModel):
    id: str
    tool: str
    status: Literal["ok", "error", "pending_confirmation"]
    arguments: dict[str, Any] = Field(default_factory=dict)
    result: dict[str, Any] | None = None
    error: str | None = None


class AgentChatResponse(BaseModel):
    message: str = Field(description="Финальный ответ агента или честное сообщение об остановке.")
    status: Literal[
        "completed",
        "requires_confirmation",
        "tool_call_limit",
        "model_turn_limit",
        "deadline_exceeded",
    ]
    tool_calls: list[AgentToolCallTrace] = Field(default_factory=list)
    client_id: str | None = None
    conversation_id: str | None = None
    pending_confirmation: AgentPendingConfirmation | None = None
    sources: list[AgentSource] = Field(default_factory=list)
    provider: Literal["mock", "openai"]
    model: str
    is_mock: bool
    notice: str | None
