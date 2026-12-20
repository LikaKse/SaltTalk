"""Стабильные идентификаторы и серверное перемешивание вариантов ответа."""

from __future__ import annotations

import hashlib
import random
from typing import Any

OPTION_SHUFFLE_SEED = "salttalk-academy-options-v1"


def option_identity(item_id: str, index: int, text: str) -> str:
    payload = f"{item_id}\x00{index}\x00{text}".encode("utf-8")
    return "opt_" + hashlib.sha256(payload).hexdigest()[:16]


def build_shuffled_options(
    item_id: str,
    options: list[str],
    *,
    correct_index: int | None = None,
    seed: str = OPTION_SHUFFLE_SEED,
) -> tuple[list[dict[str, str]], dict[str, int], str | None]:
    entries: list[dict[str, Any]] = []
    for index, text in enumerate(options):
        entries.append(
            {
                "id": option_identity(item_id, index, text),
                "text": text,
                "canonical_index": index,
            }
        )
    rng = random.Random(
        int.from_bytes(
            hashlib.sha256(f"{seed}:{item_id}".encode("utf-8")).digest()[:8],
            "big",
        )
    )
    shuffled = list(entries)
    rng.shuffle(shuffled)
    public = [{"id": entry["id"], "text": entry["text"]} for entry in shuffled]
    id_to_index = {entry["id"]: int(entry["canonical_index"]) for entry in entries}
    correct_id = (
        entries[correct_index]["id"]
        if correct_index is not None and 0 <= correct_index < len(entries)
        else None
    )
    return public, id_to_index, correct_id


def public_options(
    item_id: str,
    options: list[str],
    *,
    seed: str = OPTION_SHUFFLE_SEED,
) -> list[dict[str, str]]:
    public, _, _ = build_shuffled_options(item_id, options, seed=seed)
    return public


def resolve_option_id(item_id: str, options: list[str], option_id: str | None) -> int | None:
    if not isinstance(option_id, str) or not option_id:
        return None
    for index, text in enumerate(options):
        if option_identity(item_id, index, text) == option_id:
            return index
    return None


def correct_option_id_for(item_id: str, options: list[str], correct_index: int) -> str:
    return option_identity(item_id, correct_index, options[correct_index])
