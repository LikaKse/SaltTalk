"""Реальный AI-провайдер через OpenAI-совместимый Chat Completions API.

Ключ передаётся только из переменной окружения backend и никогда не возвращается
клиенту. Провайдер просит модель придумать обычную фразу и объяснение; перевод
на солёный язык выполняет детерминированный алгоритм backend.
"""

from __future__ import annotations

import json
from typing import Any

import httpx

from .base import AINotConfiguredError, AIProvider, AIProviderError, GeneratedIdea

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
            raise AIProviderError("AI-провайдер вернул ответ не в формате JSON.") from None
        try:
            parsed = json.loads(content[start : end + 1])
        except json.JSONDecodeError as exc:
            raise AIProviderError("AI-провайдер вернул некорректный JSON.") from exc

    if not isinstance(parsed, dict):
        raise AIProviderError("AI-провайдер вернул JSON не в виде объекта.")
    return parsed


class OpenAIProvider(AIProvider):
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
            raise AIProviderError("AI-провайдер не ответил вовремя.") from exc
        except httpx.HTTPError as exc:
            raise AIProviderError("Не удалось подключиться к AI-провайдеру.") from exc

        if response.status_code >= 400:
            raise AIProviderError(
                f"AI-провайдер вернул ошибку HTTP {response.status_code}."
            )

        try:
            data = response.json()
            content = data["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise AIProviderError("AI-провайдер вернул ответ неожиданного формата.") from exc

        if not isinstance(content, str) or not content.strip():
            raise AIProviderError("AI-провайдер вернул пустой ответ.")

        parsed = _extract_json_object(content)
        plain_phrase = parsed.get("plain_phrase")
        explanation = parsed.get("explanation")
        if not isinstance(plain_phrase, str) or not plain_phrase.strip():
            raise AIProviderError("AI-провайдер не вернул поле plain_phrase.")
        if not isinstance(explanation, str) or not explanation.strip():
            raise AIProviderError("AI-провайдер не вернул поле explanation.")

        return GeneratedIdea(
            plain_phrase=plain_phrase.strip(),
            explanation=explanation.strip(),
        )
