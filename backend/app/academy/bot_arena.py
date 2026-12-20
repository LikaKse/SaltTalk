"""Серверная тренировочная арена VS BOT: генерация заданий, раунды, таймер и награды."""

from __future__ import annotations

import json
import random
import sqlite3
import time
import uuid
from typing import Any

from ..salt import encode_salty
from ..storage import Database, StorageError
from .service import (
    AcademyConflictError,
    AcademyNotFoundError,
    AcademyService,
    AcademyValidationError,
)

BOT_ROUNDS = 6
BOT_ROUND_SECONDS = 30.0
BOT_POINTS_CORRECT = 100
BOT_POINTS_WRONG = 25
BOT_MODES = {"word", "code", "sentence", "mixed"}
BOT_DIFFICULTIES = {"easy", "normal", "hard"}
BOT_CORRECT_BY_DIFFICULTY = {"easy": 2, "normal": 3, "hard": 4}

BOT_BANKS: dict[str, list[dict[str, Any]]] = json.loads(r"""{"word": [{"text": "кот", "level": 1, "kind": "funny"}, {"text": "соль", "level": 1, "kind": "funny"}, {"text": "код", "level": 1, "kind": "funny"}, {"text": "хакер", "level": 1, "kind": "funny"}, {"text": "маска", "level": 1, "kind": "funny"}, {"text": "сеть", "level": 1, "kind": "funny"}, {"text": "агент", "level": 1, "kind": "funny"}, {"text": "друг", "level": 1, "kind": "funny"}, {"text": "луна", "level": 1, "kind": "funny"}, {"text": "игра", "level": 1, "kind": "funny"}, {"text": "победа", "level": 1, "kind": "funny"}, {"text": "тайна", "level": 1, "kind": "funny"}, {"text": "компьютер", "level": 1, "kind": "basic", "termId": "computer"}, {"text": "клавиатура", "level": 1, "kind": "basic", "termId": "keyboard"}, {"text": "мышь", "level": 1, "kind": "basic", "termId": "mouse"}, {"text": "экран", "level": 1, "kind": "basic", "termId": "screen"}, {"text": "файл", "level": 1, "kind": "basic", "termId": "file"}, {"text": "папка", "level": 1, "kind": "basic", "termId": "folder"}, {"text": "программа", "level": 1, "kind": "basic", "termId": "program"}, {"text": "браузер", "level": 1, "kind": "basic", "termId": "browser"}, {"text": "интернет", "level": 1, "kind": "basic", "termId": "internet"}, {"text": "терминал", "level": 1, "kind": "basic", "termId": "terminal"}, {"text": "сервер", "level": 2, "kind": "professional", "termId": "server"}, {"text": "клиент", "level": 2, "kind": "professional", "termId": "client"}, {"text": "команда", "level": 2, "kind": "professional", "termId": "command"}, {"text": "база", "level": 2, "kind": "professional", "termId": "database"}, {"text": "оболочка", "level": 2, "kind": "professional", "termId": "shell"}, {"text": "протокол", "level": 3, "kind": "professional", "termId": "protocol"}, {"text": "пакет", "level": 3, "kind": "professional", "termId": "packet"}, {"text": "порт", "level": 3, "kind": "professional", "termId": "port"}, {"text": "домен", "level": 3, "kind": "professional", "termId": "dns"}, {"text": "прокси", "level": 3, "kind": "professional", "termId": "proxy"}, {"text": "докер", "level": 3, "kind": "professional", "termId": "docker"}, {"text": "под", "level": 3, "kind": "professional", "termId": "pod"}, {"text": "пароль", "level": 4, "kind": "professional", "termId": "password"}, {"text": "шифрование", "level": 4, "kind": "professional", "termId": "encryption"}, {"text": "фишинг", "level": 4, "kind": "professional", "termId": "phishing"}, {"text": "токен", "level": 4, "kind": "professional", "termId": "token"}, {"text": "вирус", "level": 4, "kind": "professional", "termId": "malware"}, {"text": "уязвимость", "level": 4, "kind": "professional", "termId": "vulnerability"}, {"text": "хеш", "level": 4, "kind": "professional", "termId": "hash"}, {"text": "эксплойт", "level": 5, "kind": "professional", "termId": "exploit"}, {"text": "нагрузка", "level": 5, "kind": "professional", "termId": "payload"}, {"text": "бэкдор", "level": 5, "kind": "professional", "termId": "backdoor"}, {"text": "перебор", "level": 5, "kind": "professional", "termId": "brute-force"}], "code": [{"text": "мама", "level": 1, "kind": "funny"}, {"text": "кот спит", "level": 1, "kind": "funny"}, {"text": "привет", "level": 1, "kind": "funny"}, {"text": "секрет", "level": 1, "kind": "funny"}, {"text": "соль", "level": 1, "kind": "funny"}, {"text": "игра", "level": 1, "kind": "funny"}, {"text": "победа", "level": 1, "kind": "funny"}, {"text": "агент", "level": 1, "kind": "funny"}, {"text": "маска", "level": 1, "kind": "funny"}, {"text": "код", "level": 1, "kind": "funny"}, {"text": "луна", "level": 1, "kind": "funny"}, {"text": "друг", "level": 1, "kind": "funny"}, {"text": "файл", "level": 1, "kind": "basic", "termId": "file"}, {"text": "папка", "level": 1, "kind": "basic", "termId": "folder"}, {"text": "экран", "level": 1, "kind": "basic", "termId": "screen"}, {"text": "мышь", "level": 1, "kind": "basic", "termId": "mouse"}, {"text": "терминал", "level": 1, "kind": "professional", "termId": "terminal"}, {"text": "браузер", "level": 1, "kind": "professional", "termId": "browser"}, {"text": "интернет", "level": 1, "kind": "professional", "termId": "internet"}, {"text": "сервер", "level": 2, "kind": "professional", "termId": "server"}, {"text": "клиент", "level": 2, "kind": "professional", "termId": "client"}, {"text": "команда", "level": 2, "kind": "professional", "termId": "command"}, {"text": "база", "level": 2, "kind": "professional", "termId": "database"}, {"text": "протокол", "level": 3, "kind": "professional", "termId": "protocol"}, {"text": "пакет", "level": 3, "kind": "professional", "termId": "packet"}, {"text": "порт", "level": 3, "kind": "professional", "termId": "port"}, {"text": "под", "level": 3, "kind": "professional", "termId": "pod"}, {"text": "домен", "level": 3, "kind": "professional", "termId": "dns"}, {"text": "пароль", "level": 4, "kind": "professional", "termId": "password"}, {"text": "фишинг", "level": 4, "kind": "professional", "termId": "phishing"}, {"text": "шифрование", "level": 4, "kind": "professional", "termId": "encryption"}, {"text": "токен", "level": 4, "kind": "professional", "termId": "token"}, {"text": "вирус", "level": 4, "kind": "professional", "termId": "malware"}, {"text": "уязвимость", "level": 4, "kind": "professional", "termId": "vulnerability"}, {"text": "эксплойт", "level": 5, "kind": "professional", "termId": "exploit"}, {"text": "бэкдор", "level": 5, "kind": "professional", "termId": "backdoor"}, {"text": "перебор", "level": 5, "kind": "professional", "termId": "brute-force"}], "sentence": [{"text": "Мама мыла раму!", "level": 1, "kind": "funny"}, {"text": "Кот любит соль.", "level": 1, "kind": "funny"}, {"text": "Космический пельмень", "level": 1, "kind": "funny"}, {"text": "Сегодня отличный день!", "level": 1, "kind": "funny"}, {"text": "Удачи в битве!", "level": 1, "kind": "funny"}, {"text": "Кот Анонимус охраняет сеть.", "level": 1, "kind": "funny"}, {"text": "Секретная сеть ждёт тебя.", "level": 1, "kind": "funny"}, {"text": "Открой файл.", "level": 1, "kind": "phrase", "termId": "file"}, {"text": "Открой браузер.", "level": 1, "kind": "phrase", "termId": "browser"}, {"text": "Включи интернет.", "level": 1, "kind": "phrase", "termId": "internet"}, {"text": "Открой терминал.", "level": 1, "kind": "phrase", "termId": "terminal"}, {"text": "Создай папку.", "level": 1, "kind": "phrase", "termId": "folder"}, {"text": "Запусти программу.", "level": 1, "kind": "phrase", "termId": "program"}, {"text": "Проверь экран.", "level": 1, "kind": "phrase", "termId": "screen"}, {"text": "Проверь сервер.", "level": 2, "kind": "phrase", "termId": "server"}, {"text": "Отправь команду.", "level": 2, "kind": "phrase", "termId": "command"}, {"text": "Открой базу данных.", "level": 2, "kind": "phrase", "termId": "database"}, {"text": "Вызови API.", "level": 2, "kind": "phrase", "termId": "api"}, {"text": "Проверь интерфейс.", "level": 2, "kind": "phrase", "termId": "frontend"}, {"text": "Запусти Docker.", "level": 3, "kind": "phrase", "termId": "docker"}, {"text": "Проверь IP-адрес.", "level": 3, "kind": "phrase", "termId": "ip-address"}, {"text": "Настрой DNS.", "level": 3, "kind": "phrase", "termId": "dns"}, {"text": "Проверь порт.", "level": 3, "kind": "phrase", "termId": "port"}, {"text": "Отправь пакет.", "level": 3, "kind": "phrase", "termId": "packet"}, {"text": "Включи VPN.", "level": 3, "kind": "phrase", "termId": "vpn"}, {"text": "Проверь протокол.", "level": 3, "kind": "phrase", "termId": "protocol"}, {"text": "Запусти Kubernetes.", "level": 3, "kind": "phrase", "termId": "kubernetes"}, {"text": "Запусти Pod.", "level": 3, "kind": "phrase", "termId": "pod"}, {"text": "Защити свой пароль.", "level": 4, "kind": "phrase", "termId": "password"}, {"text": "Включи шифрование.", "level": 4, "kind": "phrase", "termId": "encryption"}, {"text": "Распознай фишинг.", "level": 4, "kind": "phrase", "termId": "phishing"}, {"text": "Создай токен.", "level": 4, "kind": "phrase", "termId": "token"}, {"text": "Найди вирус.", "level": 4, "kind": "phrase", "termId": "malware"}, {"text": "Закрой уязвимость.", "level": 4, "kind": "phrase", "termId": "vulnerability"}, {"text": "Настрой firewall.", "level": 4, "kind": "phrase", "termId": "firewall"}, {"text": "Найди эксплойт.", "level": 5, "kind": "phrase", "termId": "exploit"}, {"text": "Проверь payload.", "level": 5, "kind": "phrase", "termId": "payload"}, {"text": "Закрой zero-day.", "level": 5, "kind": "phrase", "termId": "zero-day"}, {"text": "Избегай SQL Injection.", "level": 5, "kind": "phrase", "termId": "sql-injection"}, {"text": "Защитись от XSS.", "level": 5, "kind": "phrase", "termId": "xss"}, {"text": "Ограничь brute force.", "level": 5, "kind": "phrase", "termId": "brute-force"}, {"text": "Не повышай привилегии.", "level": 5, "kind": "phrase", "termId": "privilege-escalation"}]}""")


def _mulberry32(seed: int):
    value = seed & 0xFFFFFFFF

    def rand() -> float:
        nonlocal value
        value = (value + 0x6D2B79F5) & 0xFFFFFFFF
        t = value
        t = ((t ^ (t >> 15)) * (t | 1)) & 0xFFFFFFFF
        t = (t ^ ((t + (((t ^ (t >> 7)) * (t | 61)) & 0xFFFFFFFF)) & 0xFFFFFFFF)) & 0xFFFFFFFF
        return ((t ^ (t >> 14)) & 0xFFFFFFFF) / 4294967296.0

    return rand


def _shuffle(items: list[Any], rng) -> list[Any]:
    copy = list(items)
    for i in range(len(copy) - 1, 0, -1):
        j = int(rng() * (i + 1))
        copy[i], copy[j] = copy[j], copy[i]
    return copy


def _unique(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        key = value.lower()
        if key not in seen:
            seen.add(key)
            result.append(value)
    return result


def _encode_missing_repeat(text: str) -> str:
    vowels = set("аеёиоуыэюяАЕЁИОУЫЭЮЯ")
    return "".join(ch + ("с" if ch in vowels else "") for ch in text)


def _encode_no_salt(text: str) -> str:
    vowels = set("аеёиоуыэюяАЕЁИОУЫЭЮЯ")
    return "".join(ch + (ch if ch in vowels else "") for ch in text)


def _encode_wrong_vowel(text: str) -> str:
    vowels = set("аеёиоуыэюяАЕЁИОУЫЭЮЯ")
    out: list[str] = []
    for ch in text:
        out.append(ch)
        if ch in vowels:
            lower = ch.lower()
            replacement = "о" if lower == "а" else "а"
            out.append("с")
            out.append(replacement if ch == lower else replacement.upper())
    return "".join(out)


def _encode_extra_salt(text: str) -> str:
    import re
    return re.sub(r"с([аеёиоуыэюя])", lambda m: "с" + m.group(1) + "с" + m.group(1), encode_salty(text), flags=re.IGNORECASE)


def _filter_entries(entries: list[dict[str, Any]], difficulty: str, profile: dict[str, Any]) -> list[dict[str, Any]]:
    cap = {"easy": 2, "normal": 3, "hard": 5}[difficulty]
    unlocked = int(profile["unlocked_level"])
    studied = set(profile["studied_terms"])
    allowed = [
        entry for entry in entries
        if int(entry["level"]) <= min(cap, unlocked)
        and (not entry.get("termId") or int(entry["level"]) == 1 or entry["termId"] in studied)
    ]
    if allowed:
        return allowed
    return [entry for entry in entries if int(entry["level"]) == 1 and not entry.get("termId")]


def _pick_entries(entries: list[dict[str, Any]], count: int, rng) -> list[dict[str, Any]]:
    shuffled = _shuffle(entries, rng)
    result: list[dict[str, Any]] = []
    while len(result) < count and shuffled:
        result.extend(shuffled)
    return result[:count]


def _choice_question(question_id: str, qtype: str, prompt: str, correct: str, distractors: list[str], rng) -> dict[str, Any]:
    candidates = [value for value in _unique([correct, *distractors]) if value != correct][:3]
    raw_options = _shuffle([correct, *candidates], rng)
    options = [{"id": f"opt-{index}", "text": text} for index, text in enumerate(raw_options)]
    correct_option = next((opt for opt in options if opt["text"] == correct), options[0])
    is_word = qtype == "word"
    return {
        "id": question_id,
        "type": qtype,
        "typeLabel": "Взлом слов" if is_word else "Взлом предложений",
        "promptTitle": "Переведи слово на секретный язык" if is_word else "Найди правильный перевод",
        "prompt": prompt,
        "instruction": "Выбери правильный вариант на солёном языке." if is_word else "Выбери, как это предложение звучит на секретном языке.",
        "hint": "После каждой гласной добавь «с» и ту же гласную: мама → масамаса." if is_word else "Каждая гласная превращается в тройку «гласная + с + та же гласная».",
        "explanation": "Правило: после каждой гласной добавляется «с» и та же гласная. Согласные и знаки не меняются.",
        "answerKind": "choice",
        "options": options,
        "correctOptionId": correct_option["id"],
        "correctDisplay": correct,
    }


def _code_question(question_id: str, plain: str) -> dict[str, Any]:
    return {
        "id": question_id,
        "type": "code",
        "typeLabel": "Взлом шифра",
        "promptTitle": "Расшифруй секретное послание",
        "prompt": encode_salty(plain),
        "instruction": "Введи послание обычными словами.",
        "hint": "Ищи тройки «гласная + с + та же гласная» и заменяй их одной гласной: масамаса → мама.",
        "explanation": "Правило: тройка «гласная + с + та же гласная» сворачивается в одну гласную.",
        "answerKind": "input",
        "correctAnswer": plain,
        "correctDisplay": plain,
    }


def _build_question(qtype: str, index: int, value: str, rng) -> dict[str, Any]:
    if qtype == "word":
        return _choice_question(
            f"word-{index}-{value}", "word", value, encode_salty(value),
            [_encode_missing_repeat(value), _encode_no_salt(value), _encode_wrong_vowel(value), _encode_extra_salt(value)], rng,
        )
    if qtype == "sentence":
        return _choice_question(
            f"sentence-{index}-{value}", "sentence", value, encode_salty(value),
            [_encode_missing_repeat(value), _encode_no_salt(value), _encode_wrong_vowel(value), _encode_extra_salt(value)], rng,
        )
    return _code_question(f"code-{index}-{value}", value)


def generate_bot_questions(profile: dict[str, Any], mode: str, difficulty: str, seed: int) -> tuple[list[dict[str, Any]], list[bool]]:
    rng = _mulberry32(seed)
    types = (
        _shuffle(["word", "code", "sentence", "word", "code", "sentence"], rng)
        if mode == "mixed"
        else [mode] * BOT_ROUNDS
    )
    counts = {key: types.count(key) for key in ("word", "code", "sentence")}
    pools = {
        key: _pick_entries(_filter_entries(BOT_BANKS[key], difficulty, profile), counts[key], rng)
        for key in ("word", "code", "sentence")
    }
    counters = {key: 0 for key in ("word", "code", "sentence")}
    questions: list[dict[str, Any]] = []
    for index, qtype in enumerate(types):
        pool = pools[qtype]
        value = str(pool[counters[qtype] % len(pool)]["text"]) if pool else "кот"
        counters[qtype] += 1
        questions.append(_build_question(qtype, index, value, rng))
    bot_correct = BOT_CORRECT_BY_DIFFICULTY[difficulty]
    bot_plan = _shuffle([True] * bot_correct + [False] * (BOT_ROUNDS - bot_correct), rng)
    return questions, bot_plan


def normalize_answer(value: str) -> str:
    import re
    text = value.strip().lower().replace("ё", "е")
    text = re.sub(r"[^\w\s]", " ", text, flags=re.UNICODE)
    return " ".join(text.split())


def public_question(question: dict[str, Any]) -> dict[str, Any]:
    result = {
        "id": question["id"],
        "type": question["type"],
        "typeLabel": question["typeLabel"],
        "promptTitle": question["promptTitle"],
        "prompt": question["prompt"],
        "instruction": question["instruction"],
        "hint": question["hint"],
        "answerKind": question["answerKind"],
    }
    if question.get("options") is not None:
        result["options"] = [{"id": opt["id"], "text": opt["text"]} for opt in question["options"]]
    return result


class BotArenaEngine:
    def __init__(self, database: Database, service: AcademyService) -> None:
        self._db = database
        self._service = service

    def _public_state(self, state: dict[str, Any]) -> dict[str, Any]:
        q = state.get("questions", [])
        idx = int(state.get("round_index", 0))
        current = q[idx] if idx < len(q) and state.get("status") == "active" else None
        return {
            "match_id": state["match_id"],
            "mode": state["mode"],
            "difficulty": state["difficulty"],
            "status": state.get("status", "active"),
            "phase": state.get("phase", "answering"),
            "trial": bool(state.get("trial", False)),
            "round_index": idx,
            "total_rounds": BOT_ROUNDS,
            "score": int(state.get("score", 0)),
            "bot_score": int(state.get("bot_score", 0)),
            "correct_count": int(state.get("correct_count", 0)),
            "wrong_count": int(state.get("wrong_count", 0)),
            "streak": int(state.get("streak", 0)),
            "max_streak": int(state.get("max_streak", 0)),
            "round_correct": list(state.get("round_correct", [])),
            "round_seconds": int(BOT_ROUND_SECONDS),
            "deadline_ts": state.get("deadline_ts") if state.get("phase") == "answering" and state.get("status") == "active" else None,
            "question": public_question(current) if current is not None and state.get("status") == "active" else None,
            "last_round": state.get("last_round"),
            "result": state.get("result"),
        }

    def _load_owned(self, connection: sqlite3.Connection, match_id: str, client_id: str) -> tuple[sqlite3.Row, dict[str, Any]]:
        row = connection.execute(
            "SELECT * FROM academy_bot_matches WHERE match_id = ?", (match_id,)
        ).fetchone()
        if row is None or row["client_id"] != client_id:
            raise AcademyNotFoundError("Тренировочный матч не найден.")
        try:
            state = json.loads(row["state_json"])
        except (TypeError, ValueError) as exc:
            raise StorageError() from exc
        return row, state

    def _save(self, connection: sqlite3.Connection, row: sqlite3.Row, state: dict[str, Any], now: float) -> None:
        result = state.get("result")
        connection.execute(
            """
            UPDATE academy_bot_matches
            SET status = ?, state_json = ?, result_json = ?, updated_at = ?
            WHERE match_id = ?
            """,
            (
                "finished" if state.get("status") == "finished" else "active",
                json.dumps(state, ensure_ascii=False),
                json.dumps(result, ensure_ascii=False) if result is not None else None,
                now,
                row["match_id"],
            ),
        )

    def _apply_timeout(self, state: dict[str, Any], now: float) -> None:
        if state.get("phase") != "answering" or state.get("status") != "active":
            return
        idx = int(state["round_index"])
        question = state["questions"][idx]
        bot_correct = bool(state["bot_plan"][idx])
        before = int(state["score"])
        points = -min(BOT_POINTS_WRONG, before)
        state["score"] = max(0, before - BOT_POINTS_WRONG)
        state["wrong_count"] = int(state.get("wrong_count", 0)) + 1
        state["streak"] = 0
        state["round_correct"] = [*state.get("round_correct", []), False]
        bot_points = BOT_POINTS_CORRECT if bot_correct else 0
        state["bot_score"] = int(state.get("bot_score", 0)) + bot_points
        state["last_round"] = {
            "round_index": idx,
            "correct": False,
            "points": points,
            "penalty": BOT_POINTS_WRONG,
            "correct_display": question["correctDisplay"],
            "explanation": question["explanation"],
            "bot_correct": bot_correct,
            "bot_points": bot_points,
            "timed_out": True,
        }
        state["phase"] = "feedback"
        state["deadline_ts"] = None
        state["updated_at"] = now

    def create_match(
        self,
        client_id: str,
        mode: str,
        difficulty: str,
        *,
        trial: bool = False,
    ) -> dict[str, Any]:
        if mode not in BOT_MODES:
            raise AcademyValidationError("Неизвестный режим арены.")
        if difficulty not in BOT_DIFFICULTIES:
            raise AcademyValidationError("Неизвестная сложность.")
        profile = self._service.get_pvp_profile(client_id)
        seed = random.SystemRandom().randint(1, 2_147_483_647)
        questions, bot_plan = generate_bot_questions(profile, mode, difficulty, seed)
        now = time.time()
        match_id = f"bot-{uuid.uuid4().hex}"
        state = {
            "match_id": match_id,
            "client_id": client_id,
            "mode": mode,
            "difficulty": difficulty,
            "trial": bool(trial),
            "seed": seed,
            "questions": questions,
            "bot_plan": bot_plan,
            "round_index": 0,
            "phase": "answering",
            "status": "active",
            "score": 0,
            "bot_score": 0,
            "correct_count": 0,
            "wrong_count": 0,
            "round_correct": [],
            "streak": 0,
            "max_streak": 0,
            "deadline_ts": now + BOT_ROUND_SECONDS,
            "round_started": now,
            "last_round": None,
            "result": None,
            "created_at": now,
            "updated_at": now,
        }
        try:
            with self._db.transaction() as connection:
                connection.execute(
                    """
                    INSERT INTO academy_bot_matches
                        (match_id, client_id, mode, difficulty, seed, status, state_json, result_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, 'active', ?, NULL, ?, ?)
                    """,
                    (match_id, client_id, mode, difficulty, seed, json.dumps(state, ensure_ascii=False), now, now),
                )
        except sqlite3.Error as exc:
            raise StorageError() from exc
        return self._public_state(state)

    def get_match(self, match_id: str, client_id: str) -> dict[str, Any]:
        now = time.time()
        try:
            with self._db.transaction() as connection:
                row, state = self._load_owned(connection, match_id, client_id)
                if state.get("status") == "active" and state.get("phase") == "answering" and now >= float(state["deadline_ts"]):
                    self._apply_timeout(state, now)
                    self._save(connection, row, state, now)
                return self._public_state(state)
        except sqlite3.Error as exc:
            raise StorageError() from exc

    def answer(self, match_id: str, client_id: str, round_index: int, answer: str) -> dict[str, Any]:
        if not str(answer).strip() or len(str(answer)) > 300:
            raise AcademyValidationError("Некорректный ответ.")
        now = time.time()
        try:
            with self._db.transaction() as connection:
                row, state = self._load_owned(connection, match_id, client_id)
                if state.get("status") == "finished":
                    raise AcademyConflictError("Матч уже завершён.")
                if int(round_index) != int(state["round_index"]):
                    raise AcademyConflictError("Неверный номер раунда.")
                if state.get("phase") != "answering":
                    raise AcademyConflictError("Раунд уже завершён.")
                if now >= float(state["deadline_ts"]):
                    self._apply_timeout(state, now)
                    self._save(connection, row, state, now)
                    return self._public_state(state)
                q = state["questions"][int(state["round_index"])]
                if q["answerKind"] == "choice":
                    correct = str(answer) == str(q["correctOptionId"])
                else:
                    correct = normalize_answer(str(answer)) == normalize_answer(str(q["correctAnswer"]))
                bot_correct = bool(state["bot_plan"][int(state["round_index"])])
                before = int(state["score"])
                points = BOT_POINTS_CORRECT if correct else -min(BOT_POINTS_WRONG, before)
                state["score"] = before + points if correct else max(0, before - BOT_POINTS_WRONG)
                bot_points = BOT_POINTS_CORRECT if bot_correct else 0
                state["bot_score"] = int(state.get("bot_score", 0)) + bot_points
                if correct:
                    state["correct_count"] = int(state.get("correct_count", 0)) + 1
                    state["streak"] = int(state.get("streak", 0)) + 1
                    state["max_streak"] = max(int(state.get("max_streak", 0)), state["streak"])
                else:
                    state["wrong_count"] = int(state.get("wrong_count", 0)) + 1
                    state["streak"] = 0
                state["round_correct"] = [*state.get("round_correct", []), correct]
                state["last_round"] = {
                    "round_index": int(state["round_index"]),
                    "correct": correct,
                    "points": points,
                    "penalty": 0 if correct else BOT_POINTS_WRONG,
                    "correct_display": q["correctDisplay"],
                    "explanation": q["explanation"],
                    "bot_correct": bot_correct,
                    "bot_points": bot_points,
                    "timed_out": False,
                }
                state["phase"] = "feedback"
                state["deadline_ts"] = None
                state["updated_at"] = now
                self._save(connection, row, state, now)
                return self._public_state(state)
        except sqlite3.Error as exc:
            raise StorageError() from exc

    def next_round(self, match_id: str, client_id: str) -> dict[str, Any]:
        now = time.time()
        try:
            with self._db.transaction() as connection:
                row, state = self._load_owned(connection, match_id, client_id)
                if state.get("status") == "finished":
                    return self._public_state(state)
                if state.get("phase") == "answering":
                    if now >= float(state["deadline_ts"]):
                        self._apply_timeout(state, now)
                        self._save(connection, row, state, now)
                        return self._public_state(state)
                    raise AcademyConflictError("Раунд ещё не завершён.")
                idx = int(state["round_index"])
                if idx + 1 >= BOT_ROUNDS:
                    if state.get("trial") and state.get("client_id") == client_id:
                        self._service.mark_onboarding_trial_completed(
                            connection,
                            client_id,
                            match_id,
                            now,
                        )
                    result = self._service.apply_arena_result(
                        connection,
                        client_id,
                        match_id=match_id,
                        mode=state["mode"],
                        difficulty=state["difficulty"],
                        score=int(state["score"]),
                        bot_score=int(state["bot_score"]),
                        correct=int(state["correct_count"]),
                        wrong=int(state["wrong_count"]),
                        max_streak=int(state["max_streak"]),
                        now=now,
                    )
                    result["rank_title"] = result["profile"]["rank"]["title"]
                    state["status"] = "finished"
                    state["phase"] = "finished"
                    state["result"] = result
                    state["deadline_ts"] = None
                    state["updated_at"] = now
                    self._save(connection, row, state, now)
                    return self._public_state(state)
                state["round_index"] = idx + 1
                state["phase"] = "answering"
                state["round_started"] = now
                state["deadline_ts"] = now + BOT_ROUND_SECONDS
                state["last_round"] = None
                state["updated_at"] = now
                self._save(connection, row, state, now)
                return self._public_state(state)
        except sqlite3.Error as exc:
            raise StorageError() from exc
