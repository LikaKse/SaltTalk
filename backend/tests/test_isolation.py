"""Регрессионные тесты D-01: изоляция SQLite в тестовом окружении."""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import DEFAULT_DATABASE_PATH, Settings, is_test_environment
from app.main import create_app
from app.storage import Database, StorageError


def _db_fingerprint(path: Path) -> dict[str, tuple[int, str] | None]:
    result: dict[str, tuple[int, str] | None] = {}
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(str(path) + suffix)
        if candidate.exists():
            data = candidate.read_bytes()
            result[suffix] = (len(data), hashlib.sha256(data).hexdigest())
        else:
            result[suffix] = None
    return result


def test_default_settings_in_tests_do_not_use_user_database(tmp_path: Path) -> None:
    assert is_test_environment()
    settings = Settings(ai_provider="mock")
    resolved = Path(settings.database_path).resolve()
    assert resolved != DEFAULT_DATABASE_PATH.resolve()
    assert tmp_path.resolve() in resolved.parents or resolved.parent == tmp_path.resolve()
    monkeypatch_db = tmp_path / "pytest-default.sqlite3"
    assert monkeypatch_db.parent == tmp_path


def test_user_database_write_blocked_in_test_environment(tmp_path: Path) -> None:
    before = _db_fingerprint(DEFAULT_DATABASE_PATH)
    # Даже при ошибочно сформированной конфигурации или прямом Database() доступ закрыт.
    with pytest.raises(StorageError, match="основную пользовательскую SQLite"):
        Database(str(DEFAULT_DATABASE_PATH))
    with pytest.raises(StorageError, match="основную пользовательскую SQLite"):
        create_app(
            settings=Settings(
                ai_provider="mock",
                openai_api_key=None,
                database_path=str(DEFAULT_DATABASE_PATH),
                monitoring_scheduler_enabled=False,
            )
        )
    assert _db_fingerprint(DEFAULT_DATABASE_PATH) == before


def test_default_settings_use_unique_isolated_databases() -> None:
    first = Settings(ai_provider="mock")
    second = Settings(ai_provider="mock")
    assert Path(first.database_path) != Path(second.database_path)
    assert Path(first.database_path) != DEFAULT_DATABASE_PATH
    assert Path(second.database_path) != DEFAULT_DATABASE_PATH


def test_isolated_app_instances_do_not_share_profiles() -> None:
    before = _db_fingerprint(DEFAULT_DATABASE_PATH)
    with TestClient(
        create_app(
            settings=Settings(
                ai_provider="mock",
                openai_api_key=None,
                cache_enabled=False,
                user_rate_limit_requests=0,
                monitoring_scheduler_enabled=False,
            )
        )
    ) as client_one, TestClient(
        create_app(
            settings=Settings(
                ai_provider="mock",
                openai_api_key=None,
                cache_enabled=False,
                user_rate_limit_requests=0,
                monitoring_scheduler_enabled=False,
            )
        )
    ) as client_two:
        reg_one = client_one.post("/api/academy/agents", json={"client_id": "isolated-a"})
        assert reg_one.status_code == 200
        client_one.headers.update({"X-Academy-Credential": reg_one.json()["credential"]})
        client_one.post("/api/academy/profile", json={"client_id": "isolated-a", "nickname": "Первый"})
        assert client_one.get("/api/academy/profile/isolated-a").json()["nickname"] == "Первый"
        # Второй экземпляр имеет собственную БД: тот же client_id — это отдельный профиль.
        reg_two = client_two.post("/api/academy/agents", json={"client_id": "isolated-a"})
        assert reg_two.status_code == 200
        client_two.headers.update({"X-Academy-Credential": reg_two.json()["credential"]})
        assert client_two.get("/api/academy/profile/isolated-a").json()["nickname"] == "1337"
    assert _db_fingerprint(DEFAULT_DATABASE_PATH) == before


def test_api_and_agent_tests_use_temporary_sqlite(tmp_path: Path) -> None:
    before = _db_fingerprint(DEFAULT_DATABASE_PATH)
    settings = Settings(
        ai_provider="mock",
        openai_api_key=None,
        cache_enabled=False,
        user_rate_limit_requests=0,
        monitoring_scheduler_enabled=False,
    )
    db_path = Path(settings.database_path).resolve()
    assert db_path != DEFAULT_DATABASE_PATH.resolve()
    assert tmp_path.resolve() in db_path.parents
    with TestClient(create_app(settings=settings)) as client:
        translated = client.post("/api/translate", json={"text": "мама"})
        assert translated.status_code == 200
        assert translated.json()["translated"] == "масамаса"
        registered = client.post(
            "/api/academy/agents", json={"client_id": "isolation-agent"}
        )
        assert registered.status_code == 200
        chat = client.post(
            "/api/agent/chat",
            json={"message": "Переведи «мама» на солёный язык", "client_id": "isolation-agent"},
            headers={"X-Academy-Credential": registered.json()["credential"]},
        )
        assert chat.status_code == 200
        assert chat.json()["status"] == "completed"
    assert db_path.exists()
    assert _db_fingerprint(DEFAULT_DATABASE_PATH) == before
