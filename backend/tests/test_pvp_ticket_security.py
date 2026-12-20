"""D-05: одноразовые WebSocket tickets и редакция секретов в логах."""

from __future__ import annotations

import asyncio
import io
import json
import logging
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.academy import PvpManager
from app.academy import pvp as pvp_module
from app.academy.service import AcademyService
from app.config import Settings
from app.logging_redaction import SecretRedactionFilter, install_log_redaction, redact_secrets
from app.main import create_app
from app.storage import Database


class FakeWebSocket:
    def __init__(self) -> None:
        self.incoming: asyncio.Queue[Any] = asyncio.Queue()
        self.outgoing: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.closed_code: int | None = None

    async def accept(self) -> None:
        return None

    async def close(self, code: int = 1000) -> None:
        self.closed_code = code

    async def send_json(self, payload: dict[str, Any]) -> None:
        await self.outgoing.put(payload)

    async def receive(self) -> dict[str, Any]:
        item = await self.incoming.get()
        if item is None:
            return {"type": "websocket.disconnect", "code": 1000}
        if isinstance(item, bytes):
            return {"type": "websocket.receive", "text": None, "bytes": item}
        if isinstance(item, str):
            return {"type": "websocket.receive", "text": item, "bytes": None}
        return {
            "type": "websocket.receive",
            "text": json.dumps(item, ensure_ascii=False),
            "bytes": None,
        }

    async def receive_json(self) -> Any:
        item = await self.incoming.get()
        if item is None:
            from fastapi import WebSocketDisconnect
            raise WebSocketDisconnect(code=1000)
        return item

    async def send(self, payload: Any) -> None:
        await self.incoming.put(payload)

    async def next_event(self, timeout: float = 3.0) -> dict[str, Any]:
        return await asyncio.wait_for(self.outgoing.get(), timeout=timeout)


def _setup(tmp_path: Path) -> tuple[PvpManager, AcademyService]:
    service = AcademyService(Database(str(tmp_path / "tickets.sqlite3")))
    return PvpManager(service), service


def test_ticket_ws_valid_expired_reused_wrong_profile_and_missing_auth(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manager, service = _setup(tmp_path)
    service.create_agent("ticket-a")
    service.create_agent("ticket-b")
    monkeypatch.setattr(pvp_module, "AUTH_TIMEOUT_SECONDS", 0.08)

    async def scenario() -> None:
        # Соединение без аутентификации закрывается по таймауту, данных комнаты нет.
        silent = FakeWebSocket()
        silent_task = asyncio.create_task(manager.handle_websocket(silent, "ticket-a"))
        first = await silent.next_event()
        assert first["type"] == "error"
        await silent_task
        assert silent.closed_code == 4401
        assert silent.outgoing.empty()

        # Игровое действие до аутентификации отклоняется, hello не отправляется.
        early = FakeWebSocket()
        early_task = asyncio.create_task(manager.handle_websocket(early, "ticket-a"))
        await early.send({"type": "queue", "difficulty": "normal"})
        event = await early.next_event()
        assert event["type"] == "error"
        assert "ticket" in event["detail"].lower() or "аутентификация" in event["detail"].lower()
        await early_task
        assert early.closed_code == 4401
        assert early.outgoing.empty()
        assert "ticket-a" not in manager.waiting

        # Ticket другого профиля не принимается.
        ticket_a = service.issue_pvp_ticket("ticket-a")["ticket"]
        wrong_profile = FakeWebSocket()
        wrong_task = asyncio.create_task(manager.handle_websocket(wrong_profile, "ticket-b"))
        await wrong_profile.send({"type": "authenticate", "ticket": ticket_a})
        event = await wrong_profile.next_event()
        assert event["type"] == "error"
        await wrong_task
        assert wrong_profile.closed_code == 4401

        # Валидный ticket для своего профиля потребляется атомарно и даёт hello.
        ws = FakeWebSocket()
        task = asyncio.create_task(manager.handle_websocket(ws, "ticket-a"))
        await ws.send({"type": "authenticate", "ticket": ticket_a})
        hello = await ws.next_event()
        assert hello["type"] == "hello"
        assert hello["client_id"] == "ticket-a"
        await ws.send(None)
        await task

        # Повторное использование того же ticket отклоняется.
        reused = FakeWebSocket()
        reused_task = asyncio.create_task(manager.handle_websocket(reused, "ticket-a"))
        await reused.send({"type": "authenticate", "ticket": ticket_a})
        event = await reused.next_event()
        assert event["type"] == "error"
        await reused_task
        assert reused.closed_code == 4401

        # Просроченный ticket отклоняется.
        expired_ticket = service.issue_pvp_ticket("ticket-b", ttl_seconds=0.01)["ticket"]
        await asyncio.sleep(0.03)
        expired = FakeWebSocket()
        expired_task = asyncio.create_task(manager.handle_websocket(expired, "ticket-b"))
        await expired.send({"type": "authenticate", "ticket": expired_ticket})
        event = await expired.next_event()
        assert event["type"] == "error"
        await expired_task
        assert expired.closed_code == 4401

        # Переподключение требует новый ticket; старый уже непригоден.
        ticket_reconnect = service.issue_pvp_ticket("ticket-a")["ticket"]
        ws1 = FakeWebSocket()
        task1 = asyncio.create_task(manager.handle_websocket(ws1, "ticket-a"))
        await ws1.send({"type": "authenticate", "ticket": ticket_reconnect})
        assert (await ws1.next_event())["type"] == "hello"
        await ws1.send(None)
        await task1
        second = FakeWebSocket()
        second_task = asyncio.create_task(manager.handle_websocket(second, "ticket-a"))
        await second.send({"type": "authenticate", "ticket": ticket_reconnect})
        event = await second.next_event()
        assert event["type"] == "error"
        await second_task
        assert second.closed_code == 4401
        fresh_ticket = service.issue_pvp_ticket("ticket-a")["ticket"]
        fresh = FakeWebSocket()
        fresh_task = asyncio.create_task(manager.handle_websocket(fresh, "ticket-a"))
        await fresh.send({"type": "authenticate", "ticket": fresh_ticket})
        assert (await fresh.next_event())["type"] == "hello"
        await fresh.send(None)
        await fresh_task

    asyncio.run(scenario())


def test_ws_disconnect_before_auth_closes_cleanly(tmp_path: Path) -> None:
    manager, service = _setup(tmp_path)
    service.create_agent("disconnect-agent")

    async def scenario() -> None:
        ws = FakeWebSocket()
        await ws.send(None)
        await manager.handle_websocket(ws, "disconnect-agent")
        assert ws.closed_code is None
        assert ws.outgoing.empty()

    asyncio.run(scenario())


def test_concurrent_ticket_use_allows_exactly_one_connection(tmp_path: Path) -> None:
    manager, service = _setup(tmp_path)
    service.create_agent("concurrent-agent")

    async def scenario() -> None:
        ticket = service.issue_pvp_ticket("concurrent-agent")["ticket"]
        ws_one, ws_two = FakeWebSocket(), FakeWebSocket()
        task_one = asyncio.create_task(manager.handle_websocket(ws_one, "concurrent-agent"))
        task_two = asyncio.create_task(manager.handle_websocket(ws_two, "concurrent-agent"))
        await asyncio.gather(
            ws_one.send({"type": "authenticate", "ticket": ticket}),
            ws_two.send({"type": "authenticate", "ticket": ticket}),
        )
        first_one, first_two = await asyncio.gather(ws_one.next_event(), ws_two.next_event())
        types = sorted([first_one["type"], first_two["type"]])
        assert types == ["error", "hello"]
        winner = ws_one if first_one["type"] == "hello" else ws_two
        loser = ws_two if winner is ws_one else ws_one
        assert loser.closed_code == 4401
        assert not service.consume_pvp_ticket("concurrent-agent", ticket)
        await winner.send(None)
        await asyncio.gather(task_one, task_two)

    asyncio.run(scenario())


def test_http_ticket_ws_auth_and_old_query_token_is_ignored(tmp_path: Path) -> None:
    settings = Settings(
        database_path=str(tmp_path / "ticket-http.sqlite3"),
        ai_provider="mock",
        openai_api_key=None,
        cache_enabled=False,
        user_rate_limit_requests=0,
        monitoring_scheduler_enabled=False,
    )
    with TestClient(create_app(settings=settings)) as client:
        registered = client.post("/api/academy/agents", json={"client_id": "ws-http"})
        assert registered.status_code == 200
        headers = {"X-Academy-Credential": registered.json()["credential"]}
        ticket_response = client.post(
            "/api/academy/pvp/ticket", json={"client_id": "ws-http"}, headers=headers
        )
        assert ticket_response.status_code == 200
        ticket = ticket_response.json()["ticket"]
        assert ticket not in str(ticket_response.url)

        # Штатный WebSocket URL не содержит токена/ticket в query string.
        with client.websocket_connect("/api/academy/pvp/ws/ws-http") as websocket:
            websocket.send_json({"type": "authenticate", "ticket": ticket})
            hello = websocket.receive_json()
            assert hello["type"] == "hello"
            assert hello["client_id"] == "ws-http"

        # Даже если клиент попытается передать старый query-параметр, он не аутентифицирует.
        marker = "QUERYTOKENMUSTNOTLEAK"
        with client.websocket_connect(f"/api/academy/pvp/ws/ws-http?token={marker}") as websocket:
            websocket.send_json({"type": "queue", "difficulty": "normal"})
            error = websocket.receive_json()
            assert error["type"] == "error"
            assert marker not in json.dumps(error)
            with pytest.raises(Exception):
                websocket.receive_json()


def test_logging_redaction_removes_credentials_tickets_and_authorization() -> None:
    markers = [
        "MARKER_CREDENTIAL_9f2a",
        "MARKER_TICKET_7b3c",
        "MARKER_BEARER_4d1e",
        "MARKER_JSON_6a8f",
    ]
    samples = [
        f"X-Academy-Credential: {markers[0]}",
        f"GET /api/academy/pvp/ws/agent?ticket={markers[1]} HTTP/1.1",
        f"Authorization: Bearer {markers[2]}",
        f'{{"type": "authenticate", "ticket": "{markers[3]}", "credential": "{markers[0]}"}}',
        f"password={markers[1]} token={markers[2]}",
    ]
    for sample in samples:
        redacted = redact_secrets(sample)
        for marker in markers:
            assert marker not in redacted
        assert "[REDACTED]" in redacted

    # Полезный мониторинг не отключается и не ломается.
    assert redact_secrets("GET /health 200 12ms") == "GET /health 200 12ms"

    install_log_redaction()
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    logger = logging.getLogger("uvicorn.access")
    logger.addHandler(handler)
    previous_level = logger.level
    logger.setLevel(logging.INFO)
    try:
        logger.info(
            "GET /api/academy/pvp/ws/ws-http?token=%s Authorization: Bearer %s",
            markers[1],
            markers[2],
        )
        logger.info(
            "payload credential=%s ticket=%s",
            markers[0],
            markers[3],
        )
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous_level)

    output = stream.getvalue()
    assert "GET /api/academy/pvp/ws/ws-http" in output
    for marker in markers:
        assert marker not in output

    # Отдельная проверка фильтра записи лога (включая args и dict).
    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        "ticket=%s credential=%s",
        (markers[1], markers[0]),
        None,
    )
    assert SecretRedactionFilter().filter(record) is True
    message = record.getMessage()
    assert markers[0] not in message and markers[1] not in message
    assert "[REDACTED]" in message

    # Uvicorn AccessFormatter ожидает кортеж из 5 аргументов — redaction сохраняет
    # структуру и не ломает access-логи, но вычищает секрет из query string.
    from uvicorn.logging import AccessFormatter

    uvicorn_record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        (
            "127.0.0.1:12345",
            "GET",
            f"/api/academy/pvp/ws/agent?token={markers[2]}",
            "1.1",
            101,
        ),
        None,
    )
    assert SecretRedactionFilter().filter(uvicorn_record) is True
    formatted = AccessFormatter(use_colors=False).format(uvicorn_record)
    assert "GET /api/academy/pvp/ws/agent?token=[REDACTED] HTTP/1.1" in formatted
    assert "101" in formatted
    assert markers[2] not in formatted
