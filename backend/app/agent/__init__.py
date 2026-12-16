"""AI-агент SaltTalk: инструменты, подтверждения, RAG-интеграция и loop."""

from __future__ import annotations

from .confirmations import (
    ConfirmationAlreadyUsedError,
    ConfirmationError,
    ConfirmationExpiredError,
    ConfirmationNotFoundError,
    PendingActionService,
)
from .executor import PreparedToolCall, ToolExecutor, ToolOutcome
from .loop import AgentRunOutcome, AgentRunner, AgentToolTrace
from .prompts import AGENT_SYSTEM_PROMPT
from .service import (
    AgentContinuationError,
    AgentConversationNotFoundError,
    AgentConversationPendingError,
    AgentService,
    AgentTurnResult,
    deserialize_messages,
    serialize_messages,
)
from .tools import (
    CountTranslationsArgs,
    DecodeTextArgs,
    GetTranslationHistoryArgs,
    MissingClientIdError,
    SaveTranslationArgs,
    SearchKnowledgeArgs,
    ToolRegistry,
    ToolSpec,
    TranslateTextArgs,
    build_default_tool_registry,
    build_translation_preview,
    decode_text,
    translate_text,
)
from .types import PendingActionView, ToolContext

__all__ = [
    "AGENT_SYSTEM_PROMPT",
    "AgentContinuationError",
    "AgentConversationNotFoundError",
    "AgentConversationPendingError",
    "AgentRunOutcome",
    "AgentRunner",
    "AgentService",
    "AgentToolTrace",
    "AgentTurnResult",
    "ConfirmationAlreadyUsedError",
    "ConfirmationError",
    "ConfirmationExpiredError",
    "ConfirmationNotFoundError",
    "CountTranslationsArgs",
    "DecodeTextArgs",
    "GetTranslationHistoryArgs",
    "MissingClientIdError",
    "PendingActionService",
    "PendingActionView",
    "PreparedToolCall",
    "SaveTranslationArgs",
    "SearchKnowledgeArgs",
    "ToolContext",
    "ToolExecutor",
    "ToolOutcome",
    "ToolRegistry",
    "ToolSpec",
    "TranslateTextArgs",
    "build_default_tool_registry",
    "build_translation_preview",
    "decode_text",
    "deserialize_messages",
    "serialize_messages",
    "translate_text",
]
