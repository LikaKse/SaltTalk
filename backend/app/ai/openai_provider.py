"""Реальный AI-провайдер через OpenAI-совместимый Chat Completions API.

Ключ передаётся только из переменной окружения backend и никогда не возвращается
клиенту. Провайдер просит модель придумать обычную фразу и объяснение; перевод
на солёный язык выполняет детерминированный алгоритм backend.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

import httpx

from .base import (
    AINotConfiguredError,
    AIProvider,
    AIProviderError,
    AIProviderPermanentError,
    AIProviderTimeoutError,
    AIProviderTransientError,
    ChatMessage,
    GeneratedIdea,
    ModelUsage,
    ToolCallingCompletion,
    ToolCallingProvider,
    ToolCallRequest,
    ToolDefinition,
)

SYSTEM_PROMPT = (
    "Ты — помощник детского переводчика SaltTalk. По запросу пользователя придумай "
    "одну короткую забавную фразу на обычном русском языке (до 140 символов) и "
    "объясни её смысл одним-двумя простыми предложениями. Не переводи фразу на "
    "солёный язык: это сделает backend. Верни строго JSON-объект без markdown и "
    'пояснений: {"plain_phrase": "...", "explanation": "..."}.'
)


def _extract_json_object(raw_content: str) -> dict[str, Any]:
    content = raw_content.strip()
    if content.startswith("```"):
        lines = content.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        content = "\n".join(lines).strip()

    try:
        parsed = json.loads(content)
    except json.JSONDecodeError:
        start = content.find("{")
        end = content.rfind("}")
        if start == -1 or end <= start:
            raise AIProviderPermanentError("AI-провайдер вернул ответ не в формате JSON.") from None
        try:
            parsed = json.loads(content[start : end + 1])
        except json.JSONDecodeError as exc:
            raise AIProviderPermanentError("AI-провайдер вернул некорректный JSON.") from exc

    if not isinstance(parsed, dict):
        raise AIProviderPermanentError("AI-провайдер вернул JSON не в виде объекта.")
    return parsed


def _token_count(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _parse_usage(data: Any) -> ModelUsage | None:
    if not isinstance(data, dict):
        return None
    raw_usage = data.get("usage")
    if not isinstance(raw_usage, dict):
        return None
    input_tokens = _token_count(
        raw_usage.get("prompt_tokens", raw_usage.get("input_tokens"))
    )
    output_tokens = _token_count(
        raw_usage.get("completion_tokens", raw_usage.get("output_tokens"))
    )
    total_tokens = _token_count(raw_usage.get("total_tokens"))
    if total_tokens is None and input_tokens is not None and output_tokens is not None:
        total_tokens = input_tokens + output_tokens
    if input_tokens is None and output_tokens is None and total_tokens is None:
        return None
    return ModelUsage(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=total_tokens,
        source="provider",
    )


class OpenAIProvider(AIProvider, ToolCallingProvider):
    name = "openai"
    is_mock = False

    def __init__(
        self,
        *,
        api_key: str | None,
        model: str,
        base_url: str,
        timeout_seconds: float = 30.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._api_key = api_key.strip() if api_key else None
        self.model = model
        self._base_url = base_url.rstrip("/")
        self._timeout_seconds = timeout_seconds
        self._http_client = http_client

    @property
    def available(self) -> bool:
        return bool(self._api_key)

    @property
    def notice(self) -> str | None:
        if self.available:
            return None
        return "AI-провайдер openai недоступен: не задан OPENAI_API_KEY на backend."

    async def generate(self, prompt: str) -> GeneratedIdea:
        if not self._api_key:
            raise AINotConfiguredError(
                "AI-провайдер openai не настроен: задайте OPENAI_API_KEY на backend "
                "или используйте AI_PROVIDER=mock."
            )

        url = f"{self._base_url}/chat/completions"
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.8,
            "response_format": {"type": "json_object"},
        }
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

        try:
            if self._http_client is not None:
                response = await self._http_client.post(
                    url, json=payload, headers=headers, timeout=self._timeout_seconds
                )
            else:
                async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
                    response = await client.post(url, json=payload, headers=headers)
        except httpx.TimeoutException as exc:
            raise AIProviderTimeoutError("AI-провайдер не ответил вовремя.") from exc
        except httpx.HTTPError as exc:
            raise AIProviderTransientError("Не удалось подключиться к AI-провайдеру.") from exc

        if response.status_code >= 400:
            error_cls = (
                AIProviderTransientError
                if response.status_code in {408, 425, 429} or response.status_code >= 500
                else AIProviderPermanentError
            )
            raise error_cls(
                f"AI-провайдер вернул ошибку HTTP {response.status_code}."
            )

        try:
            data = response.json()
            content = data["choices"][0]["message"]["content"]
            usage = _parse_usage(data)
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise AIProviderPermanentError("AI-провайдер вернул ответ неожиданного формата.") from exc

        if not isinstance(content, str) or not content.strip():
            raise AIProviderPermanentError("AI-провайдер вернул пустой ответ.")

        parsed = _extract_json_object(content)
        plain_phrase = parsed.get("plain_phrase")
        explanation = parsed.get("explanation")
        if not isinstance(plain_phrase, str) or not plain_phrase.strip():
            raise AIProviderPermanentError("AI-провайдер не вернул поле plain_phrase.")
        if not isinstance(explanation, str) or not explanation.strip():
            raise AIProviderPermanentError("AI-провайдер не вернул поле explanation.")

        return GeneratedIdea(
            plain_phrase=plain_phrase.strip(),
            explanation=explanation.strip(),
            usage=usage,
        )

    async def complete_with_tools(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[ToolDefinition],
        *,
        timeout_seconds: float | None = None,
    ) -> ToolCallingCompletion:
        """Вызывает Chat Completions с инструментами и разбирает tool_calls."""
        if not self._api_key:
            raise AINotConfiguredError(
                "AI-провайдер openai не настроен: задайте OPENAI_API_KEY на backend "
                "или используйте AI_PROVIDER=mock."
            )

        url = f"{self._base_url}/chat/completions"
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [_to_openai_message(message) for message in messages],
            "temperature": 0.2,
        }
        if tools:
            payload["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.parameters,
                    },
                }
                for tool in tools
            ]
            payload["tool_choice"] = "auto"

        request_timeout = self._timeout_seconds
        if timeout_seconds is not None:
            request_timeout = max(0.001, min(self._timeout_seconds, timeout_seconds))
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

        try:
            if self._http_client is not None:
                response = await self._http_client.post(
                    url, json=payload, headers=headers, timeout=request_timeout
                )
            else:
                async with httpx.AsyncClient(timeout=request_timeout) as client:
                    response = await client.post(url, json=payload, headers=headers)
        except httpx.TimeoutException as exc:
            raise AIProviderTimeoutError("AI-провайдер не ответил вовремя.") from exc
        except httpx.HTTPError as exc:
            raise AIProviderTransientError("Не удалось подключиться к AI-провайдеру.") from exc

        if response.status_code >= 400:
            error_cls = (
                AIProviderTransientError
                if response.status_code in {408, 425, 429} or response.status_code >= 500
                else AIProviderPermanentError
            )
            raise error_cls(
                f"AI-провайдер вернул ошибку HTTP {response.status_code}."
            )

        try:
            data = response.json()
            message = data["choices"][0]["message"]
            usage = _parse_usage(data)
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise AIProviderPermanentError("AI-провайдер вернул ответ неожиданного формата.") from exc

        if not isinstance(message, dict):
            raise AIProviderPermanentError("AI-провайдер вернул ответ неожиданного формата.")

        raw_content = message.get("content")
        if raw_content is not None and not isinstance(raw_content, str):
            raise AIProviderPermanentError("AI-провайдер вернул ответ неожиданного формата.")
        content = raw_content.strip() if isinstance(raw_content, str) and raw_content.strip() else None

        raw_tool_calls = message.get("tool_calls")
        if raw_tool_calls is None:
            raw_tool_calls = []
        if not isinstance(raw_tool_calls, list):
            raise AIProviderPermanentError("AI-провайдер вернул ответ неожиданного формата.")

        tool_calls: list[ToolCallRequest] = []
        for raw_call in raw_tool_calls:
            tool_calls.append(_parse_tool_call(raw_call))

        if not tool_calls and content is None:
            raise AIProviderPermanentError("AI-провайдер вернул пустой ответ.")

        return ToolCallingCompletion(
            content=content,
            tool_calls=tuple(tool_calls),
            usage=usage,
        )


def _to_openai_message(message: ChatMessage) -> dict[str, Any]:
    if message.role == "tool":
        return {
            "role": "tool",
            "tool_call_id": message.tool_call_id or "",
            "content": message.content or "",
        }
    if message.role == "assistant" and message.tool_calls:
        converted: dict[str, Any] = {
            "role": "assistant",
            "content": message.content,
            "tool_calls": [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {"name": call.name, "arguments": call.arguments_json},
                }
                for call in message.tool_calls
            ],
        }
        return converted
    return {"role": message.role, "content": message.content or ""}


def _parse_tool_call(raw_call: object) -> ToolCallRequest:
    if not isinstance(raw_call, dict):
        raise AIProviderPermanentError("AI-провайдер вернул некорректный вызов инструмента.")
    call_id = raw_call.get("id")
    function = raw_call.get("function")
    if not isinstance(call_id, str) or not call_id.strip() or not isinstance(function, dict):
        raise AIProviderPermanentError("AI-провайдер вернул некорректный вызов инструмента.")
    name = function.get("name")
    if not isinstance(name, str) or not name.strip():
        raise AIProviderPermanentError("AI-провайдер вернул некорректный вызов инструмента.")
    raw_arguments = function.get("arguments")
    if isinstance(raw_arguments, str):
        arguments_json = raw_arguments
    elif isinstance(raw_arguments, dict):
        arguments_json = json.dumps(raw_arguments, ensure_ascii=False)
    else:
        raise AIProviderPermanentError("AI-провайдер вернул некорректный вызов инструмента.")
    return ToolCallRequest(
        id=call_id.strip(),
        name=name.strip(),
        arguments_json=arguments_json,
    )
