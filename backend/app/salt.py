"""Детерминированный переводчик на детский «солёный язык».

Прямое преобразование: каждая русская гласная ``v`` заменяется на ``v + "с" + v``.
Исходная гласная и её повтор сохраняют регистр, вставляемая буква «с» — всегда
строчная. Все остальные символы (согласные, пробелы, знаки препинания, цифры,
эмодзи) остаются без изменений.

Обратное преобразование жадно распознаёт тройки ``v + "с" + v`` и сворачивает
их обратно в ``v``. Для любого текста выполняется ``decode_salty(encode_salty(x)) == x``.
"""

from __future__ import annotations

RUSSIAN_VOWELS: frozenset[str] = frozenset("аеёиоуыэюяАЕЁИОУЫЭЮЯ")
SALT_LETTER = "с"


def encode_salty(text: str) -> str:
    """Переводит обычный текст на солёный язык."""
    result: list[str] = []
    for char in text:
        result.append(char)
        if char in RUSSIAN_VOWELS:
            result.append(SALT_LETTER)
            result.append(char)
    return "".join(result)


def decode_salty(text: str) -> str:
    """Переводит солёный текст обратно на обычный.

    Корректно декодирует результат ``encode_salty``. Если тройка
    ``гласная + "с" + та же гласная`` не найдена, символ сохраняется как есть.
    """
    result: list[str] = []
    index = 0
    length = len(text)

    while index < length:
        char = text[index]
        if (
            char in RUSSIAN_VOWELS
            and index + 2 < length
            and text[index + 1] == SALT_LETTER
            and text[index + 2] == char
        ):
            result.append(char)
            index += 3
        else:
            result.append(char)
            index += 1

    return "".join(result)
