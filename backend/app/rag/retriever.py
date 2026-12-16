"""Прозрачный локальный лексический BM25-поиск по базе знаний SaltTalk."""

from __future__ import annotations

import math
import re
import threading
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from .loader import (
    DEFAULT_KNOWLEDGE_DIR,
    DEFAULT_MAX_CHUNK_CHARS,
    KnowledgeBaseError,
    KnowledgeChunk,
    load_knowledge_chunks,
)


class RetrievalError(RuntimeError):
    """Безопасная ошибка поиска: внутренние детали не возвращаются клиенту."""

    def __init__(self, message: str = "Ошибка поиска по базе знаний.") -> None:
        super().__init__(message)


@dataclass(frozen=True)
class SearchResult:
    id: str
    title: str
    text: str
    score: float

    def to_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "title": self.title,
            "text": self.text,
            "score": round(self.score, 4),
        }


_WORD_RE = re.compile(r"[a-zа-я0-9]+")
_STOP_WORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "that",
        "the",
        "this",
        "to",
        "with",
        "а",
        "без",
        "бы",
        "в",
        "во",
        "вот",
        "вы",
        "где",
        "да",
        "для",
        "до",
        "его",
        "ее",
        "если",
        "есть",
        "же",
        "за",
        "здесь",
        "и",
        "из",
        "или",
        "им",
        "их",
        "к",
        "как",
        "какая",
        "какие",
        "какой",
        "ко",
        "когда",
        "кто",
        "ли",
        "мне",
        "может",
        "мы",
        "на",
        "над",
        "не",
        "нет",
        "но",
        "ну",
        "о",
        "об",
        "он",
        "она",
        "они",
        "от",
        "по",
        "под",
        "при",
        "про",
        "с",
        "со",
        "так",
        "там",
        "те",
        "то",
        "тут",
        "у",
        "уже",
        "что",
        "чтобы",
        "это",
        "я",
    }
)
_RU_ENDINGS = (
    "ировать",
    "овать",
    "ение",
    "ения",
    "ению",
    "ением",
    "ении",
    "ание",
    "ания",
    "анию",
    "анием",
    "ании",
    "ся",
    "сь",
    "иями",
    "ями",
    "ами",
    "ого",
    "его",
    "ому",
    "ему",
    "ыми",
    "ими",
    "иях",
    "ием",
    "ая",
    "яя",
    "ое",
    "ее",
    "ые",
    "ие",
    "ый",
    "ий",
    "ой",
    "ей",
    "ую",
    "юю",
    "ить",
    "ать",
    "ять",
    "еть",
    "ыть",
    "уть",
    "ют",
    "ут",
    "ат",
    "ят",
    "ит",
    "ет",
    "ов",
    "ев",
    "ам",
    "ям",
    "ах",
    "ях",
    "ом",
    "ем",
    "ию",
    "ия",
    "ых",
    "их",
    "ен",
    "а",
    "я",
    "о",
    "е",
    "ы",
    "и",
    "у",
    "ю",
    "ь",
)


def _stem(token: str) -> str:
    if not re.search(r"[а-я]", token):
        return token
    result = token
    for _ in range(2):
        changed = False
        for ending in _RU_ENDINGS:
            if len(result) > len(ending) + 2 and result.endswith(ending):
                result = result[: -len(ending)]
                changed = True
                break
        if not changed:
            break
    return result


def tokenize(text: str) -> list[str]:
    normalized = text.lower().replace("ё", "е")
    tokens: list[str] = []
    for raw in _WORD_RE.findall(normalized):
        if raw in _STOP_WORDS:
            continue
        stemmed = _stem(raw)
        if stemmed and stemmed not in _STOP_WORDS:
            tokens.append(stemmed)
    return tokens


class KnowledgeRetriever:
    """BM25-индекс по локальным Markdown-чанкам. Индекс строится лениво."""

    def __init__(
        self,
        knowledge_dir: Path | str = DEFAULT_KNOWLEDGE_DIR,
        *,
        max_chunk_chars: int = DEFAULT_MAX_CHUNK_CHARS,
        k1: float = 1.5,
        b: float = 0.75,
    ) -> None:
        self._knowledge_dir = Path(knowledge_dir)
        self._max_chunk_chars = max_chunk_chars
        self._k1 = k1
        self._b = b
        self._lock = threading.Lock()
        self._chunks: tuple[KnowledgeChunk, ...] | None = None
        self._term_frequencies: list[Counter[str]] = []
        self._document_frequencies: Counter[str] = Counter()
        self._average_length = 0.0

    @property
    def knowledge_dir(self) -> Path:
        return self._knowledge_dir

    def load(self) -> tuple[KnowledgeChunk, ...]:
        with self._lock:
            if self._chunks is None:
                try:
                    chunks = load_knowledge_chunks(
                        self._knowledge_dir,
                        max_chars=self._max_chunk_chars,
                    )
                except KnowledgeBaseError as exc:
                    raise RetrievalError() from exc
                self._chunks = tuple(chunks)
                self._build_index(self._chunks)
            return self._chunks

    def _build_index(self, chunks: tuple[KnowledgeChunk, ...]) -> None:
        frequencies: list[Counter[str]] = []
        document_frequencies: Counter[str] = Counter()
        total_length = 0
        for chunk in chunks:
            # Заголовок учитываем дважды, чтобы названия разделов помогали поиску.
            tokens = tokenize(f"{chunk.title} {chunk.title} {chunk.text}")
            frequency = Counter(tokens)
            frequencies.append(frequency)
            total_length += len(tokens)
            for term in frequency:
                document_frequencies[term] += 1
        self._term_frequencies = frequencies
        self._document_frequencies = document_frequencies
        self._average_length = total_length / len(chunks) if chunks else 0.0

    def search(self, query: str, top_k: int = 3) -> list[SearchResult]:
        cleaned_query = query.strip()
        if not cleaned_query:
            return []
        chunks = self.load()
        query_terms = tokenize(cleaned_query)
        if not query_terms or not chunks or self._average_length <= 0:
            return []

        limit = max(1, min(5, int(top_k)))
        document_count = len(chunks)
        scored: list[tuple[float, KnowledgeChunk]] = []
        for index, chunk in enumerate(chunks):
            frequency = self._term_frequencies[index]
            document_length = sum(frequency.values())
            score = 0.0
            for term in query_terms:
                term_frequency = frequency.get(term, 0)
                if not term_frequency:
                    continue
                document_frequency = self._document_frequencies.get(term, 0)
                idf = math.log(
                    1.0
                    + (document_count - document_frequency + 0.5)
                    / (document_frequency + 0.5)
                )
                denominator = term_frequency + self._k1 * (
                    1.0 - self._b + self._b * document_length / self._average_length
                )
                score += idf * (term_frequency * (self._k1 + 1.0) / denominator)
            if score > 0:
                scored.append((score, chunk))

        scored.sort(key=lambda item: (-item[0], item[1].id))
        return [
            SearchResult(
                id=chunk.id,
                title=chunk.title,
                text=chunk.text,
                score=score,
            )
            for score, chunk in scored[:limit]
        ]
