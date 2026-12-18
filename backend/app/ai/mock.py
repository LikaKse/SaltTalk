"""Детерминированный mock-провайдер для тестов и демонстрации без API-ключа.

Это не вызов AI-модели: провайдер выбирает одну из локальных заготовок по
ключевому слову в запросе. В ответах API всегда явно помечается как mock.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from typing import Any

from .base import (
    AIProvider,
    ChatMessage,
    GeneratedIdea,
    ToolCallingCompletion,
    ToolCallingProvider,
    ToolCallRequest,
    ToolDefinition,
)

MOCK_NOTICE = (
    "Mock-режим: AI-модель не вызывалась. Фраза выбрана из локальных "
    "заготовок backend, API-ключ не требуется."
)
MOCK_AGENT_NOTICE = (
    "Mock-режим агента: AI-модель не вызывалась. Инструменты выбраны "
    "детерминированными правилами backend; API-ключ не требуется. "
    "Реальные токены и стоимость неизвестны."
)

# (ключевые слова, обычная фраза, объяснение смысла)
_MOCK_TEMPLATES: tuple[tuple[tuple[str, ...], str, str], ...] = (
    (
        ("кот", "кош", "котён", "котен", "котик"),
        "Кот Барсик съел солёный огурец и гордо усами шевелит.",
        "Смысл в том, что кот ведёт себя как победитель после очень солёного "
        "перекуса: усы у него явно шевелятся неспроста.",
    ),
    (
        ("мор", "океан", "волн", "берег", "чайк"),
        "Чайка у моря стащила бублик и крикнула: «Спасибо, солёный!»",
        "Шутка в том, что чайка благодарит за угощение, хотя сама же его и "
        "стащила, а бублик оказался солёным.",
    ),
    (
        ("суп", "чай", "ед", "обед", "ужин", "сол", "перекус"),
        "Суп получился таким солёным, что даже ложка попросила стакан воды.",
        "Смысл в преувеличении: суп настолько пересолен, что даже ложка, которая "
        "обычно только помогает есть, не выдержала.",
    ),
    (
        ("слон", "зоопарк", "животн"),
        "Слон в зоопарке попросил добавки соли, а потом долго пил воду из шланга.",
        "Смысл в нелепости: слон сам просит ещё соли, а расплачивается за это "
        "целым шлангом воды.",
    ),
)

_DEFAULT_IDEA = GeneratedIdea(
    plain_phrase="Солёный ветер щекочет усы, а чайки распевают морские частушки.",
    explanation=(
        "Смысл в неожиданном образе: ветер и чайки ведут себя как озорные герои, "
        "поэтому обычная морская картинка звучит по-детски смешно."
    ),
)


_QUOTED_TEXT_RE = re.compile(r"«([^»]+)»|\"([^\"]+)\"|'([^']+)'")
_TRANSLATE_COMMAND_RE = re.compile(
    r"(?:переведи|перевести|закодируй|посоли|декодируй|расшифруй|сохрани|сохранить|"
    r"запомни|запомните|запомнить|запиши|запишите)\s+"
    r"(?:пожалуйста\s+)?(.+)",
    re.IGNORECASE,
)
_GREETING_RE = re.compile(
    r"^(?:привет(?:ик)?|здравствуй(?:те)?|хай|hello|hi|салют|доброе утро|"
    r"добрый день|добрый вечер)(?![a-z])"
)
_TARGET_PREFIXES = (
    "на солёный язык ",
    "на соленый язык ",
    "на солёный ",
    "на соленый ",
    "на обычный язык ",
    "на обычный ",
    "с солёного языка ",
    "с соленого языка ",
    "с солёного ",
    "с соленого ",
    "из солёного языка ",
    "из соленого языка ",
    "из солёного ",
    "из соленого ",
)
_TARGET_ONLY = frozenset(
    {
        "на солёный язык",
        "на соленый язык",
        "на солёный",
        "на соленый",
        "на обычный язык",
        "на обычный",
        "обратно",
    }
)
_TRAILING_SUFFIXES = (
    " на солёный язык",
    " на соленый язык",
    " на солёный",
    " на соленый",
    " на обычный язык",
    " на обычный",
    " обратно",
)


def _is_greeting(normalized: str) -> bool:
    return bool(_GREETING_RE.match(normalized.strip()))


def _extract_text(message: str) -> str:
    quoted = _QUOTED_TEXT_RE.search(message)
    if quoted:
        for group in quoted.groups():
            if group and group.strip():
                return group.strip()
    if ":" in message:
        after_colon = message.split(":", 1)[1].strip()
        if after_colon:
            return after_colon
    match = _TRANSLATE_COMMAND_RE.search(message)
    if not match:
        return ""
    candidate = match.group(1).strip()
    if candidate.lower() in _TARGET_ONLY:
        return ""
    low_candidate = candidate.lower()
    for prefix in _TARGET_PREFIXES:
        if low_candidate.startswith(prefix):
            candidate = candidate[len(prefix) :].strip()
            break
    if candidate.lower() in _TARGET_ONLY:
        return ""
    changed = True
    while changed and candidate:
        changed = False
        lowered = candidate.lower()
        for suffix in _TRAILING_SUFFIXES:
            if lowered.endswith(suffix):
                candidate = candidate[: -len(suffix)].strip()
                changed = True
                break
    return candidate.strip()


def _parse_tool_payload(content: str | None) -> dict[str, Any] | None:
    if not content:
        return None
    try:
        parsed = json.loads(content)
    except (ValueError, TypeError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _tool_error_message(payload: dict[str, Any] | None) -> str:
    if not isinstance(payload, dict):
        return "инструмент вернул некорректный результат"
    error = payload.get("error")
    if isinstance(error, dict) and isinstance(error.get("message"), str):
        return error["message"]
    return "неизвестная ошибка инструмента"


def _extracted_data(payload: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(payload, dict) or payload.get("ok") is not True:
        return None
    data = payload.get("data")
    return data if isinstance(data, dict) else None


class MockAIProvider(AIProvider, ToolCallingProvider):
    name = "mock"
    model = "mock-salt-v1"
    is_mock = True

    def __init__(self, model: str = "mock-salt-v1") -> None:
        self.model = model

    @property
    def notice(self) -> str:
        return MOCK_NOTICE

    @property
    def agent_notice(self) -> str:
        return MOCK_AGENT_NOTICE

    async def generate(self, prompt: str) -> GeneratedIdea:
        normalized = prompt.lower().replace("ё", "е")
        for keywords, phrase, explanation in _MOCK_TEMPLATES:
            for keyword in keywords:
                if keyword.replace("ё", "е") in normalized:
                    return GeneratedIdea(plain_phrase=phrase, explanation=explanation)
        return _DEFAULT_IDEA

    async def complete_with_tools(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[ToolDefinition],
        *,
        timeout_seconds: float | None = None,
    ) -> ToolCallingCompletion:
        """Детерминированные сценарии агента без вызова AI-модели.

        Поддерживаются перевод на солёный язык, декодирование и их
        последовательная комбинация «туда и обратно».
        """
        del timeout_seconds
        available_tools = {tool.name for tool in tools}
        user_index = -1
        for index, message in enumerate(messages):
            if message.role == "user":
                user_index = index
        if user_index < 0:
            return ToolCallingCompletion(
                content="Напишите, пожалуйста, что нужно перевести.",
                tool_calls=(),
            )

        user_text = messages[user_index].content or ""
        normalized = user_text.lower().replace("ё", "е")
        tool_messages = [
            message
            for message in messages[user_index + 1 :]
            if message.role == "tool"
        ]
        payloads = [_parse_tool_payload(message.content) for message in tool_messages]

        explicit_to_salty = any(
            keyword in normalized
            for keyword in ("на солёный", "на соленый", "посоли", "закодируй")
        )
        explicit_from_salty = any(
            keyword in normalized
            for keyword in (
                "на обычный",
                "с солёного",
                "с соленого",
                "из солёного",
                "из соленого",
                "декодируй",
                "расшифруй",
            )
        )
        has_translate_word = any(
            keyword in normalized for keyword in ("переведи", "перевести")
        )
        wants_encode = explicit_to_salty or (
            has_translate_word
            and not explicit_from_salty
            and "обратно" not in normalized
        )
        wants_decode = explicit_from_salty or "обратно" in normalized
        if has_translate_word and any(
            keyword in normalized for keyword in ("декодируй", "расшифруй")
        ):
            wants_encode = True
            wants_decode = True

        wants_save = bool(
            re.search(
                r"(?:сохрани|сохраните|запомни|запомните|запиши|запишите)"
                r"(?:\s|$|[,.!?:])",
                normalized,
            )
        ) or (
            any(verb in normalized for verb in ("сохранить", "запомнить", "записать"))
            and not normalized.startswith(("как ", "что ", "зачем "))
            and "?" not in normalized
        )
        wants_count = (
            "сколько" in normalized
            and any(keyword in normalized for keyword in ("сохран", "перевод", "истори"))
        ) or "количество сохран" in normalized
        wants_history = (
            any(
                keyword in normalized
                for keyword in (
                    "история",
                    "историю",
                    "покажи сохран",
                    "сохранённые переводы",
                    "сохраненные переводы",
                )
            )
            and not wants_count
        )

        if payloads and isinstance(payloads[-1], dict):
            last_payload = payloads[-1]
            error = last_payload.get("error")
            if (
                isinstance(error, dict)
                and error.get("code") == "confirmation_rejected"
            ):
                return ToolCallingCompletion(
                    content="Действие отменено пользователем.",
                    tool_calls=(),
                )

        if wants_save:
            return self._save_completion(
                user_text,
                normalized,
                payloads,
                available_tools,
                has_translate_word=has_translate_word,
                explicit_from_salty=explicit_from_salty,
            )
        if wants_count:
            return self._count_completion(payloads, available_tools)
        if wants_history:
            return self._history_completion(payloads, available_tools)

        if wants_encode and wants_decode:
            return self._roundtrip_completion(user_text, tool_messages, payloads, available_tools)
        if wants_encode:
            return self._single_completion(
                user_text,
                payloads,
                available_tools,
                tool_name="translate_text",
                success_prefix="Перевод на солёный язык",
            )
        if wants_decode:
            return self._single_completion(
                user_text,
                payloads,
                available_tools,
                tool_name="decode_text",
                success_prefix="Перевод на обычный язык",
            )

        observer_keywords = (
            "как сервис",
            "как сейчас работает",
            "как работает сервис",
            "состояние сервиса",
            "работал за",
            "токен",
            "стоимост",
            "самые дорогие",
            "дорог",
            "дольше всего",
            "медленн",
            "инструмент",
            "ошиб",
            "доля ошиб",
            "повторн",
            "изменилось",
            "сравн",
            "метрик",
            "мониторинг",
            "нагрузк",
            "сколько запросов",
            "количество запросов",
            "время ответа",
            "самые медленные",
        )
        if any(keyword in normalized for keyword in observer_keywords):
            return self._observer_completion(
                user_text,
                normalized,
                payloads,
                available_tools,
            )

        knowledge_keywords = (
            "salttalk",
            "солен",
            "солён",
            "алгоритм",
            "правил",
            "api",
            "эндпоинт",
            "ограничен",
            "декодир",
            "кодирован",
            "возможност",
            "функци",
            "как работает",
            "как устроен",
            "что умеет",
            "что умеешь",
            "кто ты",
            "зачем нужен",
            "база знаний",
            "rag",
            "сохран",
            "истори",
            "подтвержд",
        )
        if any(keyword in normalized for keyword in knowledge_keywords):
            return self._knowledge_completion(user_text, payloads, available_tools)

        if _is_greeting(normalized):
            return ToolCallingCompletion(
                content=(
                    "Привет! 👋 Я твой цифровой напарник SaltTalk. Готов посолить слова, "
                    "сохранить фразу или рассказать о правилах SaltTalk — с чего начнём?"
                ),
                tool_calls=(),
            )

        return ToolCallingCompletion(
            content=(
                "Пока не умею выполнять эту задачу. Попробуй попросить меня перевести "
                "фразу, сохранить перевод, показать историю или рассказать о SaltTalk."
            ),
            tool_calls=(),
        )

    def _tool_call(
        self,
        tool_name: str,
        text: str,
        call_number: int,
    ) -> ToolCallRequest:
        return self._make_call(tool_name, {"text": text}, call_number)

    def _make_call(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        call_number: int,
    ) -> ToolCallRequest:
        return ToolCallRequest(
            id=f"mock-call-{call_number}",
            name=tool_name,
            arguments_json=json.dumps(arguments, ensure_ascii=False),
        )

    def _save_completion(
        self,
        user_text: str,
        normalized: str,
        payloads: list[dict[str, Any] | None],
        available_tools: set[str],
        *,
        has_translate_word: bool,
        explicit_from_salty: bool,
    ) -> ToolCallingCompletion:
        if "save_translation" not in available_tools:
            return ToolCallingCompletion(
                content="Инструмент save_translation недоступен в этом окружении.",
                tool_calls=(),
            )
        explicit_to_salty = any(
            keyword in normalized
            for keyword in ("на солёный", "на соленый", "посоли", "закодируй")
        )
        direction = (
            "from_salty"
            if explicit_from_salty and not explicit_to_salty
            else "to_salty"
        )
        if payloads:
            last_payload = payloads[-1]
            data = _extracted_data(last_payload)
            if data is not None and isinstance(data.get("id"), str):
                source_text = data.get("source_text")
                translated_text = data.get("translated_text")
                return ToolCallingCompletion(
                    content=(
                        f"Перевод сохранён: {source_text} → {translated_text}"
                    ),
                    tool_calls=(),
                )
            if (
                data is not None
                and isinstance(data.get("translated"), str)
                and has_translate_word
                and direction == "to_salty"
            ):
                text = _extract_text(user_text)
                if not text:
                    return ToolCallingCompletion(
                        content="Уточните, пожалуйста, текст для сохранения.",
                        tool_calls=(),
                    )
                return ToolCallingCompletion(
                    content=None,
                    tool_calls=(
                        self._make_call(
                            "save_translation",
                            {"text": text, "direction": direction},
                            len(payloads) + 1,
                        ),
                    ),
                )
            error = last_payload.get("error") if isinstance(last_payload, dict) else None
            error_code = error.get("code") if isinstance(error, dict) else None
            if error_code in {
                "client_id_required",
                "conversation_id_required",
                "confirmation_unavailable",
            }:
                return ToolCallingCompletion(
                    content=(
                        "Чтобы сохранить перевод, нужно начать диалог в чате — "
                        "напиши сообщение ещё раз, и я попрошу подтверждение."
                    ),
                    tool_calls=(),
                )
            return ToolCallingCompletion(
                content=(
                    "Не удалось сохранить перевод: "
                    f"{_tool_error_message(last_payload)}."
                ),
                tool_calls=(),
            )

        text = _extract_text(user_text)
        if not text:
            return ToolCallingCompletion(
                content="Уточните, пожалуйста, текст для сохранения.",
                tool_calls=(),
            )
        if (
            has_translate_word
            and direction == "to_salty"
            and "translate_text" in available_tools
        ):
            return ToolCallingCompletion(
                content=None,
                tool_calls=(self._tool_call("translate_text", text, 1),),
            )
        return ToolCallingCompletion(
            content=None,
            tool_calls=(
                self._make_call(
                    "save_translation",
                    {"text": text, "direction": direction},
                    1,
                ),
            ),
        )

    def _observer_completion(
        self,
        user_text: str,
        normalized: str,
        payloads: list[dict[str, Any] | None],
        available_tools: set[str],
    ) -> ToolCallingCompletion:
        if "monitoring_observer" not in available_tools:
            return ToolCallingCompletion(
                content="Инструмент monitoring_observer недоступен в этом окружении.",
                tool_calls=(),
            )
        if "изменилось" in normalized or "сравн" in normalized:
            report_type = "comparison"
        elif "самые дорогие" in normalized or "дорог" in normalized:
            report_type = "expensive"
        elif (
            "дольше всего" in normalized
            or "медленн" in normalized
            or "время ответа" in normalized
        ):
            report_type = "slowest"
        elif "инструмент" in normalized:
            report_type = "tools"
        elif "ошиб" in normalized or "повторн" in normalized or "доля" in normalized:
            report_type = "errors"
        else:
            report_type = "summary"
        if "за последний час" in normalized or "последний час" in normalized:
            period = "1h"
        elif "сегодня" in normalized or "за день" in normalized:
            period = "today"
        elif "неделю" in normalized or "7 дней" in normalized:
            period = "7d"
        elif "6 час" in normalized:
            period = "6h"
        elif "24" in normalized or "сутки" in normalized:
            period = "24h"
        else:
            period = "1h"
        include_test = any(
            keyword in normalized for keyword in ("тестов", "синтет", "controlled")
        )
        if not payloads:
            return ToolCallingCompletion(
                content=None,
                tool_calls=(
                    self._make_call(
                        "monitoring_observer",
                        {
                            "report_type": report_type,
                            "period": period,
                            "limit": 5,
                            "include_test_events": include_test,
                        },
                        1,
                    ),
                ),
            )
        last_payload = payloads[-1]
        data = _extracted_data(last_payload)
        if data is None:
            return ToolCallingCompletion(
                content=(
                    "Не удалось получить метрики: "
                    f"{_tool_error_message(last_payload)}."
                ),
                tool_calls=(),
            )
        facts = data.get("facts")
        if not isinstance(facts, dict):
            return ToolCallingCompletion(
                content="Инструмент Observer вернул неожиданный результат.",
                tool_calls=(),
            )
        period_data = data.get("period") if isinstance(data.get("period"), dict) else {}
        period_label = (
            f"{period_data.get('start', '?')} — {period_data.get('end', '?')}"
            if period_data
            else "период не указан"
        )
        missing = data.get("missing_data")
        if not isinstance(missing, list):
            missing = facts.get("missing_data")
        missing_text = (
            f"\nНедостающие данные: {', '.join(str(item) for item in missing)}"
            if isinstance(missing, list) and missing
            else ""
        )
        test_note = (
            "\nУчитывались тестовые события (include_test_events=true)."
            if data.get("include_test_events") is True
            else ""
        )

        def _metric(value: Any) -> Any:
            return "нет данных" if value is None else value
        if report_type == "expensive":
            items = facts.get("items")
            if not isinstance(items, list) or not items:
                cost_note = (
                    "Данные о стоимости отсутствуют для части или всех запросов."
                    if facts.get("requests_without_cost", 0)
                    else "Стоимость запросов недоступна или запросов нет."
                )
                return ToolCallingCompletion(
                    content=f"Период: {period_label}. {cost_note}{missing_text}",
                    tool_calls=(),
                )
            lines = [f"Период: {period_label}. Самые дорогие запросы:"]
            for item in items[:3]:
                if isinstance(item, dict):
                    lines.append(
                        f"- {item.get('operation')} ({item.get('provider')}/"
                        f"{item.get('model')}): {item.get('estimated_cost')} "
                        f"{item.get('currency') or ''}, "
                        f"{item.get('total_tokens')} tokens, "
                        f"{item.get('duration_seconds')} s"
                    )
            if facts.get("requests_without_cost", 0):
                lines.append(
                    f"Запросов без оценки стоимости: {facts.get('requests_without_cost')}"
                )
            return ToolCallingCompletion(
                content="\n".join(lines) + missing_text,
                tool_calls=(),
            )
        if report_type == "slowest":
            items = facts.get("items")
            if not isinstance(items, list) or not items:
                return ToolCallingCompletion(
                    content=f"Период: {period_label}. Данных о запросах нет.{missing_text}",
                    tool_calls=(),
                )
            lines = [f"Период: {period_label}. Самые медленные запросы:"]
            for item in items[:3]:
                if isinstance(item, dict):
                    lines.append(
                        f"- {item.get('operation')} ({item.get('model')}): "
                        f"{item.get('duration_seconds')} s, "
                        f"status={item.get('status')}"
                    )
            return ToolCallingCompletion(
                content="\n".join(lines) + missing_text,
                tool_calls=(),
            )
        if report_type == "tools":
            items = facts.get("items")
            lines = [
                f"Период: {period_label}. Вызовов инструментов: "
                f"{facts.get('total_calls')}, успешных: {facts.get('successes')}, "
                f"ошибок: {facts.get('errors')}."
            ]
            if isinstance(items, list):
                for item in items[:5]:
                    if isinstance(item, dict):
                        lines.append(
                            f"- {item.get('tool')}: calls={item.get('calls')}, "
                            f"ok={item.get('successes')}, "
                            f"errors={item.get('errors')}"
                        )
            return ToolCallingCompletion(
                content="\n".join(lines) + missing_text,
                tool_calls=(),
            )
        if report_type == "comparison":
            changes = facts.get("changes")
            current = facts.get("current")
            previous = facts.get("previous")
            lines = [f"Период: {period_label}. Сравнение с предыдущим периодом:"]
            if isinstance(current, dict):
                cost = current.get("estimated_cost")
                currency = current.get("currency") or ""
                lines.append(
                    f"Запросов сейчас: {_metric(current.get('requests_count'))}, "
                    f"ошибок: {_metric(current.get('errors_count'))}, "
                    f"токенов total: {_metric(current.get('total_tokens'))}, "
                    f"стоимость: {_metric(cost)}"
                    + (f" {currency}" if currency else "")
                )
            if isinstance(previous, dict):
                lines.append(
                    f"В предыдущем периоде запросов: "
                    f"{_metric(previous.get('requests_count'))}, "
                    f"ошибок: {_metric(previous.get('errors_count'))}, "
                    f"токенов total: {_metric(previous.get('total_tokens'))}"
                )
            if isinstance(changes, dict):
                for field, label in (
                    ("requests_count", "Изменение числа запросов"),
                    ("errors_count", "Изменение числа ошибок"),
                ):
                    change = changes.get(field)
                    if isinstance(change, dict):
                        percent = change.get("percent_change")
                        percent_text = (
                            f"{percent:.2f}%"
                            if isinstance(percent, (int, float))
                            else "нет данных"
                        )
                        lines.append(
                            f"{label}: {_metric(change.get('delta'))} "
                            f"(percent={percent_text})"
                        )
            return ToolCallingCompletion(
                content="\n".join(lines) + test_note + missing_text,
                tool_calls=(),
            )
        if report_type == "errors":
            err = facts
            rate = err.get("error_rate")
            rate_text = f"{rate:.2%}" if isinstance(rate, (int, float)) else "нет данных"
            lines = [
                f"Период: {period_label}.",
                f"Запросов: {err.get('requests_count')}, ошибок: "
                f"{err.get('errors_count')}, доля ошибок: {rate_text}.",
                f"Повторы: attempts={err.get('retry_attempts')}, "
                f"success={err.get('retry_successes')}, "
                f"failure={err.get('retry_failures')}.",
            ]
            for key in ("request_errors", "model_errors", "tool_errors"):
                items = err.get(key)
                if isinstance(items, list) and items:
                    lines.append(f"{key}: {json.dumps(items, ensure_ascii=False)}")
            return ToolCallingCompletion(
                content="\n".join(lines) + test_note + missing_text,
                tool_calls=(),
            )
        summary = facts
        rate = summary.get("error_rate")
        rate_text = (
            f"{rate:.2%}" if isinstance(rate, (int, float)) else "нет данных"
        )
        cost_text = (
            f"{summary.get('estimated_cost')} {summary.get('currency') or ''} "
            f"(pricing_source={summary.get('pricing_source')})"
            if summary.get("cost_available")
            else "нет данных (стоимость недоступна)"
        )
        tokens = (
            f"input={_metric(summary.get('input_tokens'))}, "
            f"output={_metric(summary.get('output_tokens'))}, "
            f"total={_metric(summary.get('total_tokens'))}"
        )
        return ToolCallingCompletion(
            content=(
                f"Период: {period_label}.\n"
                f"Запросов: {summary.get('requests_count')}, "
                f"модельных вызовов: {summary.get('model_calls_count')}.\n"
                f"Ошибок: {summary.get('errors_count')}, доля ошибок: {rate_text}.\n"
                f"Токены: {tokens}.\n"
                f"Оценочная стоимость: {cost_text}.\n"
                f"Время ответа (среднее/макс): "
                f"{_metric(summary.get('avg_response_time_seconds'))} / "
                f"{_metric(summary.get('max_response_time_seconds'))} с.\n"
                f"Повторы: attempts={summary.get('retry_attempts')}, "
                f"success={summary.get('retry_successes')}, "
                f"failure={summary.get('retry_failures')}.\n"
                f"Вызовов инструментов: {summary.get('tool_calls_count')}."
                f"{test_note}{missing_text}"
            ),
            tool_calls=(),
        )

    def _history_completion(
        self,
        payloads: list[dict[str, Any] | None],
        available_tools: set[str],
    ) -> ToolCallingCompletion:
        if "get_translation_history" not in available_tools:
            return ToolCallingCompletion(
                content="Инструмент get_translation_history недоступен в этом окружении.",
                tool_calls=(),
            )
        if not payloads:
            return ToolCallingCompletion(
                content=None,
                tool_calls=(
                    self._make_call("get_translation_history", {"limit": 10}, 1),
                ),
            )
        last_payload = payloads[-1]
        data = _extracted_data(last_payload)
        if data is None:
            return ToolCallingCompletion(
                content=(
                    "Не удалось получить историю переводов: "
                    f"{_tool_error_message(last_payload)}."
                ),
                tool_calls=(),
            )
        items = data.get("items")
        if not isinstance(items, list):
            return ToolCallingCompletion(
                content="Инструмент истории вернул неожиданный результат.",
                tool_calls=(),
            )
        if not items:
            return ToolCallingCompletion(
                content="Сохранённых переводов пока нет.",
                tool_calls=(),
            )
        parts: list[str] = []
        for item in items[:5]:
            if not isinstance(item, dict):
                continue
            source = item.get("source_text")
            translated = item.get("translated_text")
            if isinstance(source, str) and isinstance(translated, str):
                parts.append(f"«{source}» → «{translated}»")
        if not parts:
            return ToolCallingCompletion(
                content="Сохранённых переводов пока нет.",
                tool_calls=(),
            )
        suffix = f" (показано {len(parts)} из {len(items)})" if len(items) > len(parts) else ""
        return ToolCallingCompletion(
            content="Сохранённые переводы: " + "; ".join(parts) + suffix + ".",
            tool_calls=(),
        )

    def _count_completion(
        self,
        payloads: list[dict[str, Any] | None],
        available_tools: set[str],
    ) -> ToolCallingCompletion:
        if "count_translations" not in available_tools:
            return ToolCallingCompletion(
                content="Инструмент count_translations недоступен в этом окружении.",
                tool_calls=(),
            )
        if not payloads:
            return ToolCallingCompletion(
                content=None,
                tool_calls=(self._make_call("count_translations", {}, 1),),
            )
        last_payload = payloads[-1]
        data = _extracted_data(last_payload)
        if data is None or not isinstance(data.get("count"), int):
            return ToolCallingCompletion(
                content=(
                    "Не удалось посчитать сохранённые переводы: "
                    f"{_tool_error_message(last_payload)}."
                ),
                tool_calls=(),
            )
        return ToolCallingCompletion(
            content=f"Сохранённых переводов: {data['count']}.",
            tool_calls=(),
        )

    def _knowledge_completion(
        self,
        user_text: str,
        payloads: list[dict[str, Any] | None],
        available_tools: set[str],
    ) -> ToolCallingCompletion:
        if "search_knowledge" not in available_tools:
            return ToolCallingCompletion(
                content="Инструмент search_knowledge недоступен в этом окружении.",
                tool_calls=(),
            )
        if not payloads:
            query = user_text.strip()[:500]
            return ToolCallingCompletion(
                content=None,
                tool_calls=(
                    self._make_call(
                        "search_knowledge",
                        {"query": query, "top_k": 3},
                        1,
                    ),
                ),
            )
        last_payload = payloads[-1]
        data = _extracted_data(last_payload)
        if data is None:
            return ToolCallingCompletion(
                content=(
                    "Не удалось выполнить поиск по базе знаний: "
                    f"{_tool_error_message(last_payload)}."
                ),
                tool_calls=(),
            )
        results = data.get("results")
        if not isinstance(results, list) or not results:
            return ToolCallingCompletion(
                content="В базе знаний SaltTalk нет информации по этому вопросу.",
                tool_calls=(),
            )
        parts: list[str] = []
        for item in results[:2]:
            if not isinstance(item, dict):
                continue
            text = item.get("text")
            chunk_id = item.get("id")
            if isinstance(text, str) and isinstance(chunk_id, str):
                parts.append(f"{text[:500]} [{chunk_id}]")
        if not parts:
            return ToolCallingCompletion(
                content="В базе знаний SaltTalk нет информации по этому вопросу.",
                tool_calls=(),
            )
        return ToolCallingCompletion(
            content="По базе знаний SaltTalk: " + "\n\n".join(parts),
            tool_calls=(),
        )

    def _single_completion(
        self,
        user_text: str,
        payloads: list[dict[str, Any] | None],
        available_tools: set[str],
        *,
        tool_name: str,
        success_prefix: str,
    ) -> ToolCallingCompletion:
        if tool_name not in available_tools:
            return ToolCallingCompletion(
                content=f"Инструмент {tool_name} недоступен в этом окружении.",
                tool_calls=(),
            )
        if payloads:
            payload = payloads[-1]
            data = _extracted_data(payload)
            if data is not None and isinstance(data.get("translated"), str):
                return ToolCallingCompletion(
                    content=f"{success_prefix}: {data['translated']}",
                    tool_calls=(),
                )
            return ToolCallingCompletion(
                content=f"Не удалось выполнить действие: {_tool_error_message(payload)}.",
                tool_calls=(),
            )
        text = _extract_text(user_text)
        if not text:
            return ToolCallingCompletion(
                content="Уточните, пожалуйста, текст для перевода.",
                tool_calls=(),
            )
        return ToolCallingCompletion(
            content=None,
            tool_calls=(self._tool_call(tool_name, text, 1),),
        )

    def _roundtrip_completion(
        self,
        user_text: str,
        tool_messages: list[ChatMessage],
        payloads: list[dict[str, Any] | None],
        available_tools: set[str],
    ) -> ToolCallingCompletion:
        if not {"translate_text", "decode_text"}.issubset(available_tools):
            return ToolCallingCompletion(
                content="Инструменты перевода недоступны в этом окружении.",
                tool_calls=(),
            )
        if not payloads:
            text = _extract_text(user_text)
            if not text:
                return ToolCallingCompletion(
                    content="Уточните, пожалуйста, текст для перевода.",
                    tool_calls=(),
                )
            return ToolCallingCompletion(
                content=None,
                tool_calls=(self._tool_call("translate_text", text, 1),),
            )
        first_data = _extracted_data(payloads[0])
        if first_data is None or not isinstance(first_data.get("translated"), str):
            return ToolCallingCompletion(
                content=f"Не удалось выполнить действие: {_tool_error_message(payloads[0])}.",
                tool_calls=(),
            )
        if len(payloads) == 1:
            return ToolCallingCompletion(
                content=None,
                tool_calls=(
                    self._tool_call(
                        "decode_text",
                        first_data["translated"],
                        len(tool_messages) + 1,
                    ),
                ),
            )
        second_data = _extracted_data(payloads[-1])
        if second_data is None or not isinstance(second_data.get("translated"), str):
            return ToolCallingCompletion(
                content=f"Не удалось выполнить действие: {_tool_error_message(payloads[-1])}.",
                tool_calls=(),
            )
        return ToolCallingCompletion(
            content=(
                f"Перевод на солёный язык: {first_data['translated']} "
                f"Обратный перевод: {second_data['translated']}"
            ),
            tool_calls=(),
        )
