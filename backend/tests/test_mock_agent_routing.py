"""Регрессионные тесты маршрутизации mock-сценариев AI-напарника."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.salt import encode_salty
from conftest import AuthAutoTestClient

TECHNICAL_CHAT_MARKERS = (
    "mock",
    "provider",
    "model",
    "детерминирован",
    "сценари",
    "ai-модел",
)


def make_client(tmp_path: Path) -> TestClient:
    settings = Settings(
        ai_provider="mock",
        openai_api_key=None,
        database_path=str(tmp_path / "routing.sqlite3"),
        cache_enabled=False,
        user_rate_limit_requests=0,
    )
    return AuthAutoTestClient(create_app(settings=settings))


def assert_human_message(message: str) -> None:
    lowered = message.lower()
    for marker in TECHNICAL_CHAT_MARKERS:
        assert marker not in lowered, f"technical marker {marker!r} in {message!r}"


def translation_count(db_path: Path) -> int:
    with sqlite3.connect(db_path) as connection:
        return connection.execute("SELECT COUNT(*) FROM translations").fetchone()[0]


@pytest.mark.parametrize("message", ["Приветмир!", "Привет!", "Здравствуйте"])
def test_mock_greeting_returns_friendly_answer(tmp_path: Path, message: str) -> None:
    with make_client(tmp_path) as client:
        response = client.post("/api/agent/chat", json={"message": message})
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "completed"
        assert body["tool_calls"] == []
        assert "привет" in body["message"].lower()
        assert_human_message(body["message"])


def test_mock_remember_quoted_text_uses_confirmation_and_saves(tmp_path: Path) -> None:
    db_path = tmp_path / "routing.sqlite3"
    with make_client(tmp_path) as client:
        response = client.post(
            "/api/agent/chat",
            json={"message": 'запомни "я Гугбка боб"', "client_id": "client-a"},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "requires_confirmation"
        assert body["pending_confirmation"] is not None
        pending = body["pending_confirmation"]
        assert pending["tool"] == "save_translation"
        assert pending["arguments"] == {"text": "я Гугбка боб", "direction": "to_salty"}
        assert encode_salty("я Гугбка боб") in pending["summary"]
        assert body["tool_calls"][-1]["tool"] == "save_translation"
        assert body["tool_calls"][-1]["status"] == "pending_confirmation"
        assert "подтвержд" in body["message"].lower()
        assert_human_message(body["message"])
        assert translation_count(db_path) == 0

        confirmed = client.post(
            "/api/agent/confirm",
            json={
                "confirmation_id": pending["confirmation_id"],
                "client_id": "client-a",
                "approved": True,
                "conversation_id": body["conversation_id"],
            },
        )
        assert confirmed.status_code == 200
        confirmed_body = confirmed.json()
        assert confirmed_body["status"] == "completed"
        assert "Перевод сохранён" in confirmed_body["message"]
        assert "я Гугбка боб" in confirmed_body["message"]
        assert_human_message(confirmed_body["message"])
        assert translation_count(db_path) == 1


def test_mock_translation_scenario_unchanged(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        response = client.post(
            "/api/agent/chat",
            json={"message": "Переведи «Мама мыла раму!» на солёный язык"},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "completed"
        assert body["tool_calls"][0]["tool"] == "translate_text"
        assert body["tool_calls"][0]["status"] == "ok"
        assert body["message"] == (
            "Перевод на солёный язык: " + encode_salty("Мама мыла раму!")
        )
        assert_human_message(body["message"])


def test_mock_history_scenario_unchanged(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        saved = client.post(
            "/api/agent/chat",
            json={"message": 'запомни "мама"', "client_id": "client-a"},
        )
        assert saved.status_code == 200
        pending = saved.json()["pending_confirmation"]
        assert pending is not None
        confirmed = client.post(
            "/api/agent/confirm",
            json={
                "confirmation_id": pending["confirmation_id"],
                "client_id": "client-a",
                "approved": True,
                "conversation_id": saved.json()["conversation_id"],
            },
        )
        assert confirmed.status_code == 200

        history = client.post(
            "/api/agent/chat",
            json={"message": "Покажи историю переводов", "client_id": "client-a"},
        )
        assert history.status_code == 200
        body = history.json()
        assert body["status"] == "completed"
        assert body["tool_calls"][0]["tool"] == "get_translation_history"
        assert body["tool_calls"][0]["status"] == "ok"
        assert "мама" in body["message"]
        assert_human_message(body["message"])


def test_mock_unsupported_request_returns_human_fallback(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        response = client.post(
            "/api/agent/chat",
            json={"message": "Нарисуй кота в космосе"},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "completed"
        assert body["tool_calls"] == []
        assert "Пока не умею" in body["message"]
        assert_human_message(body["message"])


@pytest.mark.parametrize(
    ("message", "report_type", "period", "include_test"),
    [
        ("Как сейчас работает SaltTalk?", "summary", "1h", False),
        ("Сколько запросов было за последний час?", "summary", "1h", False),
        ("Есть ли ошибки?", "errors", "1h", False),
        ("Какие запросы были самыми медленными?", "slowest", "1h", False),
        ("Какие инструменты вызывались чаще всего?", "tools", "1h", False),
        ("Что изменилось после тестовой ошибки?", "comparison", "1h", True),
        ("Составь сводку мониторинга за последний час", "summary", "1h", False),
    ],
)
def test_mock_monitoring_questions_use_observer_tool(
    tmp_path: Path,
    message: str,
    report_type: str,
    period: str,
    include_test: bool,
) -> None:
    with make_client(tmp_path) as client:
        normal = client.post(
            "/api/agent/chat",
            json={"message": "Переведи «мама» на солёный язык"},
        )
        assert normal.status_code == 200

        response = client.post("/api/agent/chat", json={"message": message})
        assert response.status_code == 200
        body = response.json()
        observer_calls = [
            trace for trace in body["tool_calls"] if trace["tool"] == "monitoring_observer"
        ]
        assert len(observer_calls) == 1
        trace = observer_calls[0]
        assert trace["status"] == "ok"
        assert trace["arguments"]["report_type"] == report_type
        assert trace["arguments"]["period"] == period
        assert trace["arguments"]["include_test_events"] is include_test
        assert trace["result"]["report_type"] == report_type
        assert trace["result"]["include_test_events"] is include_test
        assert "Период:" in body["message"]
        assert "None" not in body["message"]
        if include_test:
            assert "include_test_events=true" in body["message"]
            assert "no_previous_period_data" in body["message"]


def test_mock_current_status_question_reports_real_telemetry_values(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        client.post(
            "/api/agent/chat",
            json={"message": "Переведи «мама» на солёный язык"},
        )
        before = client.get(
            "/internal/monitoring/summary", params={"period": "1h"}
        ).json()
        response = client.post(
            "/api/agent/chat",
            json={"message": "Как сейчас работает SaltTalk?"},
        )
        after = client.get(
            "/internal/monitoring/summary", params={"period": "1h"}
        ).json()
        assert response.status_code == 200
        body = response.json()
        trace = body["tool_calls"][0]
        assert trace["tool"] == "monitoring_observer"
        # Observer сообщает факты на момент своего вызова: до учёта самого вопроса.
        assert trace["result"]["facts"]["requests_count"] == before["requests_count"]
        assert f"Запросов: {before['requests_count']}" in body["message"]
        assert "input=нет данных" in body["message"]
        assert "usage_unavailable" in body["message"]
        assert after["requests_count"] >= before["requests_count"] + 1
