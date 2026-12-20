"""Централизованная изоляция SQLite для всех backend-тестов."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import Settings

_ID_PATTERN = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")


class AuthAutoTestClient(TestClient):
    """TestClient, который как Web/Mobile прикладывает Academy credential к stateful AI-запросам.

    Используется только существующими регрессионными тестами AI Partner; новые
    security-тесты AUD-07 используют обычный TestClient для проверки 401.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._auth_cache: dict[str, str] = {}

    def _credential_for(self, client_id: str) -> str | None:
        if not _ID_PATTERN.fullmatch(client_id):
            return None
        if client_id in self._auth_cache:
            return self._auth_cache[client_id]
        response = super().post("/api/academy/agents", json={"client_id": client_id})
        if response.status_code == 200:
            credential = response.json().get("credential")
        elif response.status_code == 409:
            try:
                credential = self.app.state.academy_service.admin_issue_credential(client_id)["credential"]
            except Exception:  # noqa: BLE001
                return None
        else:
            return None
        if isinstance(credential, str) and credential:
            self._auth_cache[client_id] = credential
            return credential
        return None

    def request(self, method: str, url: Any, *args: Any, **kwargs: Any):  # type: ignore[override]
        url_text = str(url)
        if "/api/agent/" in url_text:
            headers = dict(kwargs.get("headers") or {})
            has_auth = any(
                str(key).lower() in {"x-academy-credential", "authorization"}
                for key in headers
            )
            body = kwargs.get("json")
            if not has_auth and isinstance(body, dict):
                client_id = body.get("client_id")
                if isinstance(client_id, str):
                    credential = self._credential_for(client_id)
                    if credential:
                        headers["X-Academy-Credential"] = credential
            if headers:
                kwargs["headers"] = headers
        return super().request(method, url, *args, **kwargs)


@pytest.fixture(autouse=True)
def isolate_test_database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Каждый тест получает собственный временный каталог и путь БД по умолчанию."""
    db_path = tmp_path / "pytest-default.sqlite3"
    monkeypatch.setenv("SALTALK_DB_PATH", str(db_path))
    monkeypatch.setenv("SALTALK_TEST_DB_DIR", str(tmp_path))
    return db_path


@pytest.fixture
def make_settings(tmp_path: Path):
    """Фабрика изолированных Settings с явным временным database_path."""
    counter = {"value": 0}

    def factory(**overrides: Any) -> Settings:
        counter["value"] += 1
        values: dict[str, Any] = {
            "database_path": str(tmp_path / f"isolated-{counter['value']}.sqlite3"),
        }
        values.update(overrides)
        return Settings(**values)

    return factory
