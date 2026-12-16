"""Внутренние типы контекста инструментов и pending actions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ToolContext:
    client_id: str | None = None
    conversation_id: str | None = None
    pending_service: Any = None


@dataclass(frozen=True)
class PendingActionView:
    confirmation_id: str
    tool: str
    arguments: dict[str, Any]
    summary: str
    expires_at: str
