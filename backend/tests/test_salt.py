"""Unit-тесты детерминированного алгоритма SaltTalk."""

from __future__ import annotations

import pytest

from app.salt import RUSSIAN_VOWELS, decode_salty, encode_salty


def test_reference_example() -> None:
    assert encode_salty("мама") == "масамаса"
    assert decode_salty("масамаса") == "мама"


@pytest.mark.parametrize(
    ("plain", "salty"),
    [
        ("", ""),
        ("я", "яся"),
        ("Я", "ЯсЯ"),
        ("юла", "юсюласа"),
        ("Аня", "АсАняся"),
        ("Ёжик", "ЁсЁжисик"),
        ("привет", "присивесет"),
        ("Мама", "Масамаса"),
        ("соль", "сосоль"),
        ("сама", "сасамаса"),
        ("аса", "асасаса"),
        ("а а\n\tб", "аса аса\n\tб"),
        ("Привет, мир! 123 🧂🌊", "Присивесет, мисир! 123 🧂🌊"),
        ("Hello, world! 42", "Hello, world! 42"),
        ("без гласных: съешь ь ъ", "бесез гласаснысых: съесешь ь ъ"),
    ],
)
def test_encode_known_values(plain: str, salty: str) -> None:
    assert encode_salty(plain) == salty


@pytest.mark.parametrize(
    "text",
    [
        "",
        "мама",
        "Мама мыла раму.",
        "Аня и ёжик",
        "Съешь же ещё этих мягких французских булок, да выпей чаю.",
        "ЁЁЁ ЯЮЭЫОУИЕЁА аеёиоуыэюя",
        "асасаса сама соль ссссс",
        "аааааааааа",
        "Привет, мир! 123 🧂🌊",
        "Эмодзи: 👨‍👩‍👧‍👦 ❤️ 👍🏽",
        "Знаки: «ёлка», (яма), 100% — да!",
        "Hello, world! Latin vowels stay as is.",
        "табуляция\tи\nпереводы\r\nстрок",
    ],
)
def test_roundtrip_plain_to_salty_to_plain(text: str) -> None:
    encoded = encode_salty(text)
    assert decode_salty(encoded) == text
    assert decode_salty(encode_salty(decode_salty(encoded))) == decode_salty(encoded)


@pytest.mark.parametrize(
    "text",
    [
        "аса",
        "асасаса",
        "сосоль",
        "АсАняся",
        "Присивесет, мисир! 123 🧂🌊",
    ],
)
def test_roundtrip_salty_to_plain_to_salty(text: str) -> None:
    decoded = decode_salty(text)
    assert encode_salty(decoded) == text


def test_every_russian_vowel_is_encoded_and_preserves_case() -> None:
    lower = "аеёиоуыэюя"
    upper = lower.upper()
    consonants = "бвгджзйклмнпрстфхцчшщъь"
    assert encode_salty(lower) == "".join(char + "с" + char for char in lower)
    assert encode_salty(upper) == "".join(char + "с" + char for char in upper)
    assert encode_salty(consonants) == consonants
    assert decode_salty(encode_salty(lower + upper)) == lower + upper
    assert RUSSIAN_VOWELS == frozenset(lower + upper)
    assert RUSSIAN_VOWELS.isdisjoint(consonants)


def test_non_vowel_characters_are_untouched() -> None:
    source = "бвгджзйклмнпрстфхцчшщъь 0123456789 .,:;!?-—()[]{}«»\"' 🧂🌊👨‍👩‍👧‍👦\n\t"
    assert encode_salty(source) == source
    assert decode_salty(source) == source


def test_latin_vowels_are_not_russian_vowels() -> None:
    assert encode_salty("aeiouAEIOU") == "aeiouAEIOU"
    assert decode_salty("aсa") == "aсa"


def test_decoder_keeps_malformed_or_mismatched_triplets() -> None:
    assert decode_salty("асу") == "асу"
    assert decode_salty("Аса") == "Аса"
    assert decode_salty("абв") == "абв"
    assert decode_salty("с") == "с"
    assert decode_salty("ас") == "ас"


def test_salt_letter_inside_regular_words() -> None:
    assert encode_salty("сама") == "сасамаса"
    assert decode_salty("сасамаса") == "сама"
    assert encode_salty("аса") == "асасаса"
    assert decode_salty("асасаса") == "аса"


def test_whitespace_and_punctuation_positions_are_preserved() -> None:
    source = "  Привет,   мир!\n\nКак дела?  "
    encoded = encode_salty(source)
    assert encoded.startswith("  ")
    assert encoded.endswith("  ")
    assert "\n\n" in encoded
    assert "," in encoded and "!" in encoded and "?" in encoded
    assert [char for char in encoded if not char.isalpha()] == [
        char for char in source if not char.isalpha()
    ]
    assert decode_salty(encoded) == source
