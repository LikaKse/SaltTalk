"""Загрузка и разбиение локальной базы знаний SaltTalk по Markdown-заголовкам."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

DEFAULT_MAX_CHUNK_CHARS = 800
DEFAULT_KNOWLEDGE_DIR = Path(__file__).resolve().parent / "knowledge"

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_TRANSLIT = {
    "а": "a",
    "б": "b",
    "в": "v",
    "г": "g",
    "д": "d",
    "е": "e",
    "ё": "e",
    "ж": "zh",
    "з": "z",
    "и": "i",
    "й": "y",
    "к": "k",
    "л": "l",
    "м": "m",
    "н": "n",
    "о": "o",
    "п": "p",
    "р": "r",
    "с": "s",
    "т": "t",
    "у": "u",
    "ф": "f",
    "х": "h",
    "ц": "ts",
    "ч": "ch",
    "ш": "sh",
    "щ": "sch",
    "ъ": "",
    "ы": "y",
    "ь": "",
    "э": "e",
    "ю": "yu",
    "я": "ya",
}


class KnowledgeBaseError(RuntimeError):
    """Не удалось загрузить или разобрать локальную базу знаний."""


@dataclass(frozen=True)
class KnowledgeChunk:
    id: str
    title: str
    text: str
    source: str


def _slugify(value: str) -> str:
    lowered = value.lower()
    transliterated = "".join(_TRANSLIT.get(char, char) for char in lowered)
    slug = re.sub(r"[^a-z0-9]+", "-", transliterated).strip("-")
    return slug or "section"


def _hard_split(text: str, limit: int) -> list[str]:
    pieces: list[str] = []
    remaining = text.strip()
    while len(remaining) > limit:
        window = remaining[:limit]
        split_at = max(window.rfind(" "), window.rfind("\n"))
        if split_at < limit // 3:
            split_at = limit
        piece = remaining[:split_at].strip()
        if piece:
            pieces.append(piece)
        remaining = remaining[split_at:].strip()
    if remaining:
        pieces.append(remaining)
    return pieces


def _split_section(
    title: str,
    body: str,
    *,
    max_chars: int,
) -> list[str]:
    body = body.strip()
    if not body:
        return []
    prefix = f"{title}\n"
    if len(prefix) + 1 > max_chars // 2:
        prefix = ""
    budget = max_chars - len(prefix)
    if budget < 64:
        prefix = ""
        budget = max_chars

    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", body) if part.strip()]
    pieces: list[str] = []
    for paragraph in paragraphs:
        if len(paragraph) <= budget:
            pieces.append(paragraph)
        else:
            pieces.extend(_hard_split(paragraph, budget))

    packed: list[str] = []
    current = ""
    for piece in pieces:
        candidate = f"{current}\n\n{piece}" if current else piece
        if len(candidate) <= budget:
            current = candidate
        else:
            if current:
                packed.append(prefix + current)
            current = piece
    if current:
        packed.append(prefix + current)
    return [chunk[:max_chars] for chunk in packed if chunk.strip()]


def chunk_markdown(
    markdown: str,
    *,
    source: str,
    max_chars: int = DEFAULT_MAX_CHUNK_CHARS,
) -> list[KnowledgeChunk]:
    if max_chars < 64:
        raise ValueError("max_chars слишком мал")

    file_stem = Path(source).stem
    sections: list[tuple[str, str]] = []
    current_title = file_stem
    current_lines: list[str] = []
    has_heading = False

    def flush() -> None:
        nonlocal current_lines
        body = "\n".join(current_lines).strip()
        if has_heading or body:
            sections.append((current_title, body))
        current_lines = []

    for line in markdown.splitlines():
        match = _HEADING_RE.match(line.strip())
        if match:
            flush()
            has_heading = True
            current_title = match.group(2).strip()
        else:
            current_lines.append(line)
    flush()

    chunks: list[KnowledgeChunk] = []
    used_ids: dict[str, int] = {}
    for title, body in sections:
        if not body.strip():
            continue
        slug = _slugify(title)
        count = used_ids.get(slug, 0) + 1
        used_ids[slug] = count
        base_id = f"{file_stem}#{slug}" if count == 1 else f"{file_stem}#{slug}-{count}"
        parts = _split_section(title, body, max_chars=max_chars)
        for index, text in enumerate(parts):
            chunk_id = base_id if index == 0 else f"{base_id}-part-{index + 1}"
            chunks.append(
                KnowledgeChunk(
                    id=chunk_id,
                    title=title,
                    text=text,
                    source=source,
                )
            )
    return chunks


def load_knowledge_chunks(
    knowledge_dir: Path | str = DEFAULT_KNOWLEDGE_DIR,
    *,
    max_chars: int = DEFAULT_MAX_CHUNK_CHARS,
) -> list[KnowledgeChunk]:
    directory = Path(knowledge_dir)
    try:
        if not directory.is_dir():
            raise KnowledgeBaseError("Каталог базы знаний не найден.")
        files = sorted(directory.glob("*.md"))
        chunks: list[KnowledgeChunk] = []
        for path in files:
            try:
                markdown = path.read_text(encoding="utf-8")
            except (OSError, UnicodeError) as exc:
                raise KnowledgeBaseError("Не удалось прочитать файл базы знаний.") from exc
            chunks.extend(
                chunk_markdown(
                    markdown,
                    source=path.name,
                    max_chars=max_chars,
                )
            )
    except KnowledgeBaseError:
        raise
    except OSError as exc:
        raise KnowledgeBaseError("Не удалось загрузить базу знаний.") from exc
    return chunks
