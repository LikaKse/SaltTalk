"""Тесты выбора AI-провайдера и OpenAI-совместимого адаптера без сети."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from app.ai import (
    AINotConfiguredError,
    AIProviderError,
    MockAIProvider,
    OpenAIProvider,
    build_provider,
)
from app.config import Settings, load_settings


def test_load_settings_defaults_to_auto_without_key() -> None:
    settings = load_settings({})
    assert settings.ai_provider == "auto"
    assert settings.openai_api_key is None
    assert settings.openai_model == "gpt-4o-mini"
    assert settings.openai_base_url == "https://api.openai.com/v1"
    assert "http://localhost:5173" in settings.cors_origins


def test_load_settings_reads_env_and_strips_values() -> None:
    settings = load_settings(
        {
            "AI_PROVIDER": " OpenAI ",
            "OPENAI_API_KEY": "  test-key  ",
            "OPENAI_MODEL": " custom-model ",
            "OPENAI_BASE_URL": " https://example.test/v1/ ",
            "AI_TIMEOUT_SECONDS": "12.5",
            "CORS_ORIGINS": "http://a.test, http://b.test ",
        }
    )
    assert settings.ai_provider == "openai"
    assert settings.openai_api_key == "test-key"
    assert settings.openai_model == "custom-model"
    assert settings.openai_base_url == "https://example.test/v1/"
    assert settings.ai_timeout_seconds == 12.5
    assert settings.cors_origins == ("http://a.test", "http://b.test")


def test_load_settings_rejects_invalid_provider_and_timeout() -> None:
    with pytest.raises(ValueError, match="AI_PROVIDER"):
        load_settings({"AI_PROVIDER": "unknown"})
    with pytest.raises(ValueError, match="AI_TIMEOUT_SECONDS"):
        load_settings({"AI_TIMEOUT_SECONDS": "0"})
    with pytest.raises(ValueError, match="AI_TIMEOUT_SECONDS"):
        load_settings({"AI_TIMEOUT_SECONDS": "abc"})


def test_build_provider_rejects_unknown_provider() -> None:
    with pytest.raises(ValueError, match="Неизвестный AI-провайдер"):
        build_provider(Settings(ai_provider="unknown", openai_api_key=None))


def test_build_provider_auto_without_key_is_mock() -> None:
    provider = build_provider(Settings(ai_provider="auto", openai_api_key=None))
    assert isinstance(provider, MockAIProvider)
    assert provider.is_mock is True
    assert provider.notice and "Mock-режим" in provider.notice


def test_build_provider_auto_with_key_is_openai() -> None:
    provider = build_provider(Settings(ai_provider="auto", openai_api_key="test-key"))
    assert isinstance(provider, OpenAIProvider)
    assert provider.is_mock is False
    assert provider.available is True


def test_openai_provider_without_key_raises_not_configured() -> None:
    provider = OpenAIProvider(api_key=None, model="gpt-4o-mini", base_url="https://example.test/v1")
    assert provider.available is False
    assert provider.notice and "OPENAI_API_KEY" in provider.notice
    with pytest.raises(AINotConfiguredError):
        asyncio.run(provider.generate("Про кота"))


def test_openai_provider_success_with_mock_transport() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        captured["payload"] = json.loads(request.content.decode("utf-8"))
        content = json.dumps(
            {
                "plain_phrase": "Кит надел солёную шляпу и уплыл по делам.",
                "explanation": "Кит выглядит деловито, хотя просто надел солёную шляпу.",
            },
            ensure_ascii=False,
        )
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": f"```json\n{content}\n```"}}]},
        )

    async def run() -> object:
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as http_client:
            provider = OpenAIProvider(
                api_key="test-key",
                model="test-model",
                base_url="https://ai.example.test/v1/",
                timeout_seconds=5,
                http_client=http_client,
            )
            return await provider.generate("Придумай фразу про кита")

    result = asyncio.run(run())

    assert result.plain_phrase == "Кит надел солёную шляпу и уплыл по делам."  # type: ignore[attr-defined]
    assert "солёную шляпу" in result.explanation  # type: ignore[attr-defined]
    assert captured["url"] == "https://ai.example.test/v1/chat/completions"
    assert captured["auth"] == "Bearer test-key"
    payload = captured["payload"]
    assert isinstance(payload, dict)
    assert payload["model"] == "test-model"
    assert payload["response_format"] == {"type": "json_object"}
    assert payload["messages"][1] == {
        "role": "user",
        "content": "Придумай фразу про кита",
    }


def test_openai_provider_maps_http_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "bad key"}})

    async def run() -> None:
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as http_client:
            provider = OpenAIProvider(
                api_key="wrong-key",
                model="test-model",
                base_url="https://ai.example.test/v1",
                http_client=http_client,
            )
            await provider.generate("Про море")

    with pytest.raises(AIProviderError, match="HTTP 401") as exc_info:
        asyncio.run(run())
    assert "wrong-key" not in str(exc_info.value)


def test_openai_provider_rejects_invalid_content() -> None:
    def make_handler(content: object) -> httpx.MockTransport:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

        return httpx.MockTransport(handler)

    async def run(content: object) -> None:
        async with httpx.AsyncClient(transport=make_handler(content)) as http_client:
            provider = OpenAIProvider(
                api_key="test-key",
                model="test-model",
                base_url="https://ai.example.test/v1",
                http_client=http_client,
            )
            await provider.generate("Про море")

    for bad_content in (
        "не json",
        json.dumps({"plain_phrase": "Фраза"}),
        json.dumps({"plain_phrase": "  ", "explanation": "Текст"}),
        json.dumps(["not", "object"]),
        None,
    ):
        with pytest.raises(AIProviderError):
            asyncio.run(run(bad_content))
