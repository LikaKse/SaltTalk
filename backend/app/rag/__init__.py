"""Локальный RAG SaltTalk без внешних зависимостей."""

from __future__ import annotations

from .loader import (
    DEFAULT_KNOWLEDGE_DIR,
    DEFAULT_MAX_CHUNK_CHARS,
    KnowledgeBaseError,
    KnowledgeChunk,
    chunk_markdown,
    load_knowledge_chunks,
)
from .retriever import KnowledgeRetriever, RetrievalError, SearchResult, tokenize

__all__ = [
    "DEFAULT_KNOWLEDGE_DIR",
    "DEFAULT_MAX_CHUNK_CHARS",
    "KnowledgeBaseError",
    "KnowledgeChunk",
    "KnowledgeRetriever",
    "RetrievalError",
    "SearchResult",
    "chunk_markdown",
    "load_knowledge_chunks",
    "tokenize",
]
