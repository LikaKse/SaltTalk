"""API-тесты SaltTalk: /health, перевод и AI с mock-провайдером."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.salt import decode_salty, encode_salty


@pytest.fixture
def client() -> TestClient:
    settings = Settings(ai_provider="mock", openai_api_key=None, cache_enabled=False, user_rate_limit_requests=0)
    with TestClient(create_app(settings=settings)) as test_client:
        yield test_client


def test_health_reports_mock_honestly(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "salttalk-api",
        "version": "0.1.0",
        "ai": {
            "provider": "mock",
            "model": "mock-salt-v1",
            "is_mock": True,
            "available": True,
            "notice": (
                "Mock-режим: AI-модель не вызывалась. Фраза выбрана из локальных "
                "заготовок backend, API-ключ не требуется."
            ),
        },
    }


def test_translate_to_salty(client: TestClient) -> None:
    response = client.post("/api/translate", json={"text": "Мама мыла раму!"})

    assert response.status_code == 200
    body = response.json()
    assert body["text"] == "Мама мыла раму!"
    assert body["direction"] == "to_salty"
    assert body["translated"] == encode_salty("Мама мыла раму!")
    assert body["translated"] == "Масамаса мысыласа расамусу!"


def test_translate_decode_from_salty(client: TestClient) -> None:
    response = client.post("/api/translate/decode", json={"text": "масамаса"})

    assert response.status_code == 200
    assert response.json() == {
        "text": "масамаса",
        "translated": "мама",
        "direction": "from_salty",
    }


def test_translate_preserves_punctuation_digits_emoji_and_spaces(client: TestClient) -> None:
    source = "  Ёжик №1, привет!\n🧂🌊  "
    encoded = client.post("/api/translate", json={"text": source})
    assert encoded.status_code == 200
    salty = encoded.json()["translated"]
    assert salty == encode_salty(source)
    assert salty.startswith("  ") and salty.endswith("  ")
    assert "🧂🌊" in salty
    assert ", " in salty and "!\n" in salty

    decoded = client.post("/api/translate/decode", json={"text": salty})
    assert decoded.status_code == 200
    assert decoded.json()["translated"] == source


def test_translate_empty_text_is_allowed(client: TestClient) -> None:
    for path, direction in (
        ("/api/translate", "to_salty"),
        ("/api/translate/decode", "from_salty"),
    ):
        response = client.post(path, json={"text": ""})
        assert response.status_code == 200
        assert response.json() == {"text": "", "translated": "", "direction": direction}


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"text": None},
        {"text": 123},
        {"text": "мама", "unexpected": True},
        {"text": "а" * 10_001},
    ],
)
def test_translate_validation_errors(client: TestClient, payload: dict[str, object]) -> None:
    response = client.post("/api/translate", json=payload)
    assert response.status_code == 422


def test_ai_generate_with_mock_provider(client: TestClient) -> None:
    response = client.post("/api/ai/generate", json={"prompt": "Придумай фразу про кота"})

    assert response.status_code == 200
    body = response.json()
    assert body["prompt"] == "Придумай фразу про кота"
    assert body["provider"] == "mock"
    assert body["model"] == "mock-salt-v1"
    assert body["is_mock"] is True
    assert "Mock-режим" in body["notice"]
    assert "AI-модель не вызывалась" in body["notice"]
    assert "кот" in body["plain_phrase"].lower()
    assert body["salty_phrase"] == encode_salty(body["plain_phrase"])
    assert decode_salty(body["salty_phrase"]) == body["plain_phrase"]
    assert body["explanation"]
    assert "с" in body["salty_phrase"]


def test_ai_generate_mock_fallback_and_determinism(client: TestClient) -> None:
    payload = {"prompt": "  Что-нибудь про космос и звёзды  "}
    first = client.post("/api/ai/generate", json=payload)
    second = client.post("/api/ai/generate", json=payload)

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json() == second.json()
    body = first.json()
    assert body["prompt"] == "Что-нибудь про космос и звёзды"
    assert body["is_mock"] is True
    assert decode_salty(body["salty_phrase"]) == body["plain_phrase"]


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"prompt": ""},
        {"prompt": "   \n\t "},
        {"prompt": 42},
        {"prompt": "а" * 1_001},
        {"prompt": "привет", "extra": "no"},
    ],
)
def test_ai_generate_validation_errors(client: TestClient, payload: dict[str, object]) -> None:
    response = client.post("/api/ai/generate", json=payload)
    assert response.status_code == 422


def test_explicit_openai_without_key_returns_503_not_mock() -> None:
    settings = Settings(ai_provider="openai", openai_api_key=None, cache_enabled=False, user_rate_limit_requests=0)
    with TestClient(create_app(settings=settings)) as test_client:
        health = test_client.get("/health")
        assert health.status_code == 200
        health_body = health.json()
        assert health_body["status"] == "degraded"
        assert health_body["ai"]["provider"] == "openai"
        assert health_body["ai"]["is_mock"] is False
        assert health_body["ai"]["available"] is False
        assert "OPENAI_API_KEY" in health_body["ai"]["notice"]

        response = test_client.post("/api/ai/generate", json={"prompt": "Про кота"})
        assert response.status_code == 503
        detail = response.json()["detail"]
        assert "OPENAI_API_KEY" in detail
        assert "mock" in detail.lower()


def test_auto_provider_uses_mock_without_key() -> None:
    settings = Settings(ai_provider="auto", openai_api_key=None, cache_enabled=False, user_rate_limit_requests=0)
    with TestClient(create_app(settings=settings)) as test_client:
        body = test_client.get("/health").json()
        assert body["ai"]["provider"] == "mock"
        assert body["ai"]["is_mock"] is True


def test_auto_provider_selects_openai_when_key_is_present() -> None:
    settings = Settings(ai_provider="auto", openai_api_key="test-key-not-used", cache_enabled=False, user_rate_limit_requests=0)
    with TestClient(create_app(settings=settings)) as test_client:
        body = test_client.get("/health").json()
        assert body["status"] == "ok"
        assert body["ai"]["provider"] == "openai"
        assert body["ai"]["is_mock"] is False
        assert body["ai"]["available"] is True
        assert body["ai"]["model"] == "gpt-4o-mini"
        assert body["ai"]["notice"] is None


def test_ai_error_from_provider_maps_to_502() -> None:
    from app.ai import AIProvider, AIProviderError, GeneratedIdea

    class FailingProvider(AIProvider):
        name = "mock"
        model = "failing-provider"
        is_mock = True

        async def generate(self, prompt: str) -> GeneratedIdea:
            raise AIProviderError("AI-провайдер вернул ошибку HTTP 500.")

    settings = Settings(ai_provider="mock", openai_api_key=None, cache_enabled=False, user_rate_limit_requests=0)
    with TestClient(create_app(settings=settings, provider=FailingProvider())) as test_client:
        response = test_client.post("/api/ai/generate", json={"prompt": "Про море"})

    assert response.status_code == 502
    assert response.json()["detail"] == "AI-провайдер вернул ошибку HTTP 500."
