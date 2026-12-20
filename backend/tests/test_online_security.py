"""AUD-05/06/07 и ONLINE_DEMO: защита регистрации, PvP/WebSocket, мониторинга и AI-данных."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.academy import AcademyService, PvpManager
from app.config import (
    APP_MODE_ONLINE_DEMO,
    DEFAULT_DATABASE_PATH,
    Settings,
    load_settings,
)
from app.logging_redaction import redact_secrets
from app.main import create_app
from app.network import resolve_client_ip
from app.reliability import LimitsService
from app.storage import Database


def make_settings(tmp_path: Path, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "ai_provider": "mock",
        "openai_api_key": None,
        "database_path": str(tmp_path / "security.sqlite3"),
        "cache_enabled": False,
        "user_rate_limit_requests": 0,
        "monitoring_scheduler_enabled": False,
        "monitoring_test_mode": False,
    }
    values.update(overrides)
    return Settings(**values)


def register(
    client: TestClient,
    client_id: str | None = None,
    *,
    headers: dict[str, str] | None = None,
) -> tuple[str, str, dict[str, str]]:
    payload = {} if client_id is None else {"client_id": client_id}
    response = client.post("/api/academy/agents", json=payload, headers=headers)
    assert response.status_code == 200, response.text
    data = response.json()
    return (
        data["client_id"],
        data["credential"],
        {"X-Academy-Credential": data["credential"]},
    )


class FakeWebSocket:
    def __init__(self) -> None:
        self.incoming: asyncio.Queue[Any] = asyncio.Queue()
        self.outgoing: list[dict[str, Any]] = []
        self.closed_code: int | None = None
        self.accepted = False

    async def accept(self) -> None:
        self.accepted = True

    async def close(self, code: int = 1000) -> None:
        self.closed_code = code

    async def send_json(self, payload: dict[str, Any]) -> None:
        self.outgoing.append(payload)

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

    async def send(self, payload: Any) -> None:
        await self.incoming.put(payload)

    async def wait_for(self, predicate, timeout: float = 3.0) -> dict[str, Any]:
        deadline = asyncio.get_event_loop().time() + timeout
        while True:
            for index, event in enumerate(self.outgoing):
                if predicate(event):
                    return self.outgoing.pop(index)
            remaining = deadline - asyncio.get_event_loop().time()
            if remaining <= 0:
                raise TimeoutError(f"event not found; got={self.outgoing}")
            await asyncio.sleep(0.01)


def _pvp_env(tmp_path: Path, **overrides: Any):
    settings = make_settings(tmp_path, **overrides)
    database = Database(settings.database_path)
    service = AcademyService(database, settings=settings)
    limits = LimitsService(database, settings)
    manager = PvpManager(
        service,
        settings=settings,
        limits=limits,
        clock=overrides.pop("_clock", time.time) if "_clock" in overrides else time.time,
    )
    return settings, database, service, limits, manager


async def _auth_ws(manager: PvpManager, client_id: str, ticket: str, ip: str = "198.51.100.1"):
    ws = FakeWebSocket()
    task = asyncio.create_task(
        manager.handle_websocket(ws, client_id, client_ip=ip)
    )
    await ws.send({"type": "authenticate", "ticket": ticket})
    hello = await ws.wait_for(lambda event: event.get("type") == "hello")
    assert hello["client_id"] == client_id
    return ws, task


# --- AUD-05: регистрация и доверенные proxy headers -----------------------


def test_registration_rate_limit_before_scrypt_and_retry_after(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = make_settings(
        tmp_path,
        registration_rate_limit_requests=2,
        registration_rate_limit_window_seconds=60,
    )
    app = create_app(settings=settings)
    hash_calls = {"count": 0}
    original_hash = AcademyService._hash_credential

    def counting_hash(self, credential: str, salt: bytes | None = None) -> str:
        hash_calls["count"] += 1
        return original_hash(self, credential, salt)

    monkeypatch.setattr(AcademyService, "_hash_credential", counting_hash)
    with TestClient(app, client=("198.51.100.10", 50000)) as client:
        first = client.post("/api/academy/agents", json={})
        second = client.post("/api/academy/agents", json={})
        rejected = client.post("/api/academy/agents", json={})
        assert first.status_code == second.status_code == 200
        assert rejected.status_code == 429
        assert int(rejected.headers.get("Retry-After", "0")) >= 1
        assert hash_calls["count"] == 2
        with sqlite3.connect(settings.database_path) as connection:
            assert connection.execute(
                "SELECT COUNT(*) FROM academy_profiles"
            ).fetchone()[0] == 2


def test_registration_global_quota_is_atomic_under_concurrency(tmp_path: Path) -> None:
    settings = make_settings(
        tmp_path,
        academy_max_profiles_total=3,
        registration_rate_limit_requests=100,
    )
    app = create_app(settings=settings)
    with TestClient(app, client=("198.51.100.11", 50000)) as client:
        with ThreadPoolExecutor(max_workers=6) as pool:
            statuses = list(
                pool.map(
                    lambda index: client.post(
                        "/api/academy/agents", json={"client_id": f"mass-{index}"}
                    ).status_code,
                    range(8),
                )
            )
        assert statuses.count(200) == 3
        assert statuses.count(429) == 5
        with sqlite3.connect(settings.database_path) as connection:
            assert connection.execute(
                "SELECT COUNT(*) FROM academy_profiles"
            ).fetchone()[0] == 3


def test_fake_proxy_headers_ignored_and_trusted_proxy_headers_used(
    tmp_path: Path,
) -> None:
    settings = make_settings(
        tmp_path,
        registration_rate_limit_requests=1,
        registration_rate_limit_window_seconds=60,
        trusted_proxy_cidrs=("127.0.0.1/32",),
    )
    app = create_app(settings=settings)
    # Недоверенный клиент не может подменить IP через XFF/X-Real-IP.
    with TestClient(app, client=("198.51.100.7", 40000)) as direct:
        first = direct.post(
            "/api/academy/agents",
            json={},
            headers={"X-Forwarded-For": "203.0.113.1", "X-Real-IP": "203.0.113.1"},
        )
        second = direct.post(
            "/api/academy/agents",
            json={},
            headers={"X-Forwarded-For": "203.0.113.2", "X-Real-IP": "203.0.113.2"},
        )
        assert first.status_code == 200
        assert second.status_code == 429

    # Доверенный reverse proxy передаёт реального клиента.
    with TestClient(app, client=("127.0.0.1", 40001)) as proxy:
        allowed = proxy.post(
            "/api/academy/agents",
            json={},
            headers={"X-Real-IP": "203.0.113.50"},
        )
        same_ip = proxy.post(
            "/api/academy/agents",
            json={},
            headers={"X-Real-IP": "203.0.113.50"},
        )
        chain_ok = proxy.post(
            "/api/academy/agents",
            json={},
            headers={"X-Forwarded-For": "10.0.0.1, 203.0.113.51"},
        )
        spoofed_left = proxy.post(
            "/api/academy/agents",
            json={},
            headers={"X-Forwarded-For": "203.0.113.99, 203.0.113.51"},
        )
        new_ip = proxy.post(
            "/api/academy/agents",
            json={},
            headers={"X-Forwarded-For": "203.0.113.52"},
        )
        assert allowed.status_code == 200
        assert same_ip.status_code == 429
        assert chain_ok.status_code == 200
        assert spoofed_left.status_code == 429
        assert new_ip.status_code == 200


def test_resolve_client_ip_helper_edge_cases() -> None:
    assert resolve_client_ip(
        "198.51.100.7",
        {"x-forwarded-for": "203.0.113.1"},
        ("127.0.0.1/32",),
    ) == "198.51.100.7"
    assert resolve_client_ip(
        "127.0.0.1",
        {"x-forwarded-for": "1.2.3.4, 203.0.113.5"},
        ("127.0.0.1/32",),
    ) == "203.0.113.5"
    assert resolve_client_ip(
        "127.0.0.1",
        {"x-real-ip": "not-an-ip", "x-forwarded-for": "203.0.113.6"},
        ("127.0.0.1/32",),
    ) == "203.0.113.6"
    assert resolve_client_ip("not-an-ip", {}, ("127.0.0.1/32",)) == "not-an-ip"


# --- AUD-05: PvP tickets, rooms, WebSocket --------------------------------


def test_pvp_ticket_rate_limit_is_atomic_and_tickets_are_cleaned(tmp_path: Path) -> None:
    settings = make_settings(
        tmp_path,
        pvp_ticket_rate_limit_requests=3,
        pvp_ticket_rate_limit_window_seconds=60,
        pvp_ticket_ip_rate_limit_requests=100,
        registration_rate_limit_requests=100,
    )
    app = create_app(settings=settings)
    with TestClient(app, client=("198.51.100.20", 50000)) as client:
        _, _, headers_a = register(client, "ticket-a")
        _, _, headers_b = register(client, "ticket-b")

        def issue(_: int) -> int:
            response = client.post(
                "/api/academy/pvp/ticket",
                json={"client_id": "ticket-a"},
                headers=headers_a,
            )
            return response.status_code

        with ThreadPoolExecutor(max_workers=5) as pool:
            statuses = list(pool.map(issue, range(8)))
        assert statuses.count(200) == 3
        assert statuses.count(429) == 5
        limited = client.post(
            "/api/academy/pvp/ticket",
            json={"client_id": "ticket-a"},
            headers=headers_a,
        )
        assert limited.status_code == 429
        assert "Retry-After" in limited.headers
        # Другой профиль не зависит от лимита первого.
        assert client.post(
            "/api/academy/pvp/ticket",
            json={"client_id": "ticket-b"},
            headers=headers_b,
        ).status_code == 200

        service = app.state.academy_service
        with sqlite3.connect(settings.database_path) as connection:
            before = connection.execute(
                "SELECT COUNT(*) FROM academy_pvp_tickets"
            ).fetchone()[0]
        assert before >= 4
        removed = service.cleanup_expired_pvp_tickets(now=time.time() + 3600)
        assert removed >= before
        with sqlite3.connect(settings.database_path) as connection:
            assert connection.execute(
                "SELECT COUNT(*) FROM academy_pvp_tickets"
            ).fetchone()[0] == 0


def test_pvp_ticket_rate_limit_returns_retry_after_and_rejects_spoofed_client_id(
    tmp_path: Path,
) -> None:
    settings = make_settings(
        tmp_path,
        pvp_ticket_rate_limit_requests=1,
        pvp_ticket_rate_limit_window_seconds=60,
    )
    app = create_app(settings=settings)
    with TestClient(app, client=("198.51.100.21", 50000)) as client:
        _, _, headers_a = register(client, "ticket-owner-a")
        _, _, headers_b = register(client, "ticket-owner-b")
        first = client.post(
            "/api/academy/pvp/ticket",
            json={"client_id": "ticket-owner-a"},
            headers=headers_a,
        )
        assert first.status_code == 200
        second = client.post(
            "/api/academy/pvp/ticket",
            json={"client_id": "ticket-owner-a"},
            headers=headers_a,
        )
        assert second.status_code == 429
        assert "Retry-After" in second.headers
        # Нельзя обойти профильный лимит, подставив чужой client_id со своим credential.
        spoof = client.post(
            "/api/academy/pvp/ticket",
            json={"client_id": "ticket-owner-b"},
            headers=headers_a,
        )
        assert spoof.status_code == 401
        assert client.post(
            "/api/academy/pvp/ticket",
            json={"client_id": "ticket-owner-b"},
            headers=headers_b,
        ).status_code == 200


def test_ws_unauthenticated_pending_and_total_connection_limits(tmp_path: Path) -> None:
    settings, _, service, _, manager = _pvp_env(
        tmp_path,
        pvp_max_pending_connections=1,
        pvp_max_total_connections=5,
        pvp_ws_connect_rate_limit_requests=100,
    )
    service.create_agent("ws-a")
    service.create_agent("ws-b")

    async def scenario() -> None:
        ws1 = FakeWebSocket()
        task1 = asyncio.create_task(
            manager.handle_websocket(ws1, "ws-a", client_ip="198.51.100.30")
        )
        await asyncio.sleep(0.02)
        assert len(manager._pending_ws) == 1
        ws2 = FakeWebSocket()
        await asyncio.wait_for(
            manager.handle_websocket(ws2, "ws-b", client_ip="198.51.100.31"),
            timeout=2,
        )
        assert ws2.closed_code == 1013
        assert any("незавершённых" in event.get("detail", "") for event in ws2.outgoing)
        await ws1.send(None)
        await asyncio.wait_for(task1, timeout=2)
        assert not manager._pending_ws
        assert not manager._open_ws

    asyncio.run(scenario())

    # Лимит одновременно активных аутентифицированных подключений.
    settings2, _, service2, _, manager2 = _pvp_env(
        tmp_path / "total",
        pvp_max_pending_connections=5,
        pvp_max_total_connections=1,
        pvp_ws_connect_rate_limit_requests=100,
    )
    service2.create_agent("ws-c")
    service2.create_agent("ws-d")
    ticket_c = service2.issue_pvp_ticket("ws-c")["ticket"]
    ticket_d = service2.issue_pvp_ticket("ws-d")["ticket"]

    async def scenario_total() -> None:
        ws_c, task_c = await _auth_ws(manager2, "ws-c", ticket_c, "198.51.100.32")
        ws_d = FakeWebSocket()
        await asyncio.wait_for(
            manager2.handle_websocket(ws_d, "ws-d", client_ip="198.51.100.33"),
            timeout=2,
        )
        assert ws_d.closed_code == 1013
        assert any("перегружен" in event.get("detail", "") for event in ws_d.outgoing)
        await ws_c.send(None)
        await asyncio.wait_for(task_c, timeout=2)

    asyncio.run(scenario_total())


def test_ws_connect_rate_limit_per_ip_blocks_before_auth(tmp_path: Path) -> None:
    clock = [1000.0]
    settings, _, service, _, manager = _pvp_env(
        tmp_path,
        pvp_ws_connect_rate_limit_requests=1,
        pvp_ws_connect_rate_limit_window_seconds=60,
        pvp_max_pending_connections=5,
        pvp_max_total_connections=10,
    )
    service.create_agent("ws-rate")

    async def scenario() -> None:
        first = FakeWebSocket()
        task = asyncio.create_task(
            manager.handle_websocket(first, "ws-rate", client_ip="198.51.100.40")
        )
        await asyncio.sleep(0.01)
        await first.send(None)
        await asyncio.wait_for(task, timeout=2)

        second = FakeWebSocket()
        await asyncio.wait_for(
            manager.handle_websocket(second, "ws-rate", client_ip="198.51.100.40"),
            timeout=2,
        )
        assert second.closed_code == 4429
        assert any("Слишком много попыток" in event.get("detail", "") for event in second.outgoing)

        # Другой IP не затронут лимитом первого.
        third = FakeWebSocket()
        task3 = asyncio.create_task(
            manager.handle_websocket(third, "ws-rate", client_ip="198.51.100.41")
        )
        await asyncio.sleep(0.02)
        assert third.accepted and third.closed_code is None
        await third.send(None)
        await asyncio.wait_for(task3, timeout=2)

    asyncio.run(scenario())


def test_pvp_rooms_limit_rate_cleanup_and_abandoned_queue(tmp_path: Path) -> None:
    clock = [1000.0]
    settings, database, service, _, manager = _pvp_env(
        tmp_path,
        pvp_max_active_rooms=1,
        pvp_room_create_rate_limit_requests=10,
        pvp_room_rate_limit_window_seconds=60,
        pvp_waiting_room_ttl_seconds=30,
        pvp_queue_ttl_seconds=20,
        pvp_ws_connect_rate_limit_requests=100,
    )
    manager._clock = lambda: clock[0]  # noqa: SLF001
    service._clock = lambda: clock[0]  # noqa: SLF001
    service.create_agent("room-a")
    service.create_agent("room-b")
    ticket_a = service.issue_pvp_ticket("room-a")["ticket"]
    ticket_b = service.issue_pvp_ticket("room-b")["ticket"]

    async def scenario() -> None:
        ws_a, task_a = await _auth_ws(manager, "room-a", ticket_a, "198.51.100.50")
        await ws_a.send({"type": "create_room", "difficulty": "easy"})
        created = await ws_a.wait_for(lambda event: event.get("type") == "room_created")
        code = created["room_code"]
        assert len(manager.rooms) == 1
        assert manager.client_room["room-a"] == code

        ws_b, task_b = await _auth_ws(manager, "room-b", ticket_b, "198.51.100.51")
        await ws_b.send({"type": "create_room", "difficulty": "easy"})
        error = await ws_b.wait_for(lambda event: event.get("type") == "error")
        assert "лимит активных" in error["detail"]
        assert len(manager.rooms) == 1

        # Просроченная waiting-комната и tickets очищаются автоматически.
        clock[0] += 31.0
        cleanup = await manager.cleanup_stale_rooms(now=clock[0])
        assert cleanup["rooms"] == 1
        assert cleanup["tickets"] >= 2
        assert manager.rooms == {}
        assert "room-a" not in manager.client_room
        await ws_a.wait_for(lambda event: event.get("type") == "queue_cancelled")
        with sqlite3.connect(settings.database_path) as connection:
            assert connection.execute(
                "SELECT COUNT(*) FROM academy_pvp_tickets"
            ).fetchone()[0] == 0

        await ws_a.send(None)
        await ws_b.send(None)
        await asyncio.gather(task_a, task_b)

    asyncio.run(scenario())

    # Rate limit создания комнат по профилю (после leave предыдущей).
    clock2 = [2000.0]
    settings2, _, service2, _, manager2 = _pvp_env(
        tmp_path / "room-rate",
        pvp_room_create_rate_limit_requests=1,
        pvp_room_rate_limit_window_seconds=60,
        pvp_ws_connect_rate_limit_requests=100,
    )
    manager2._clock = lambda: clock2[0]  # noqa: SLF001
    service2._clock = lambda: clock2[0]  # noqa: SLF001
    service2.create_agent("room-rate")
    ticket_r = service2.issue_pvp_ticket("room-rate")["ticket"]

    async def scenario_rate() -> None:
        ws, task = await _auth_ws(manager2, "room-rate", ticket_r, "198.51.100.52")
        await ws.send({"type": "create_room", "difficulty": "easy"})
        await ws.wait_for(lambda event: event.get("type") == "room_created")
        await ws.send({"type": "leave"})
        await asyncio.sleep(0.02)
        await ws.send({"type": "create_room", "difficulty": "easy"})
        error = await ws.wait_for(lambda event: event.get("type") == "error")
        assert "Слишком часто" in error["detail"]
        await ws.send(None)
        await asyncio.wait_for(task, timeout=2)

    asyncio.run(scenario_rate())

    # Очистка очереди matchmaking по TTL.
    clock3 = [3000.0]
    settings3, _, service3, _, manager3 = _pvp_env(
        tmp_path / "queue-clean",
        pvp_queue_ttl_seconds=10,
        pvp_ws_connect_rate_limit_requests=100,
    )
    manager3._clock = lambda: clock3[0]  # noqa: SLF001
    service3._clock = lambda: clock3[0]  # noqa: SLF001
    service3.create_agent("queue-a")
    ticket_q = service3.issue_pvp_ticket("queue-a")["ticket"]

    async def scenario_queue() -> None:
        ws, task = await _auth_ws(manager3, "queue-a", ticket_q, "198.51.100.53")
        await ws.send({"type": "queue", "difficulty": "easy"})
        await ws.wait_for(lambda event: event.get("type") == "queue_waiting")
        assert "queue-a" in manager3.waiting
        clock3[0] += 11.0
        cleanup = await manager3.cleanup_stale_rooms(now=clock3[0])
        assert cleanup["queue"] == 1
        assert manager3.waiting == {}
        await ws.wait_for(lambda event: event.get("type") == "queue_cancelled")
        await ws.send(None)
        await asyncio.wait_for(task, timeout=2)

    asyncio.run(scenario_queue())


# --- AUD-07: единая анонимная идентификация и приватные AI-данные ---------


def test_agent_private_data_requires_academy_credentials_and_isolation(
    tmp_path: Path,
) -> None:
    settings = make_settings(
        tmp_path,
        registration_rate_limit_requests=100,
        public_rate_limit_requests=100,
        auth_rate_limit_requests=100,
    )
    app = create_app(settings=settings)
    with TestClient(app, client=("198.51.100.60", 50000)) as client:
        _, _, headers_a = register(client, "ai-owner-a")
        _, _, headers_b = register(client, "ai-owner-b")

        # Нет credentials / неверные credentials / чужой client_id — 401.
        missing = client.post(
            "/api/agent/chat",
            json={"message": "Привет", "client_id": "ai-owner-a"},
        )
        assert missing.status_code == 401
        invalid = client.post(
            "/api/agent/chat",
            json={"message": "Привет", "client_id": "ai-owner-a"},
            headers={"X-Academy-Credential": "invalid-marker"},
        )
        assert invalid.status_code == 401
        assert "invalid-marker" not in invalid.text
        cross = client.post(
            "/api/agent/chat",
            json={"message": "Привет", "client_id": "ai-owner-b"},
            headers=headers_a,
        )
        assert cross.status_code == 401
        assert client.post(
            "/api/agent/confirm",
            json={
                "confirmation_id": "any",
                "client_id": "ai-owner-a",
                "approved": True,
            },
        ).status_code == 401

        # Публичный stateless agent-запрос без client_id не сохраняет приватные данные.
        stateless = client.post("/api/agent/chat", json={"message": "Привет"})
        assert stateless.status_code == 200
        assert stateless.json()["client_id"] is None
        assert stateless.json()["conversation_id"] is None
        with sqlite3.connect(settings.database_path) as connection:
            assert connection.execute("SELECT COUNT(*) FROM conversations").fetchone()[0] == 0
            assert connection.execute("SELECT COUNT(*) FROM translations").fetchone()[0] == 0

        # A создаёт pending action на сохранение перевода.
        draft = client.post(
            "/api/agent/chat",
            json={
                "message": "Сохрани «мама» на солёный язык",
                "client_id": "ai-owner-a",
            },
            headers=headers_a,
        )
        assert draft.status_code == 200
        draft_body = draft.json()
        assert draft_body["status"] == "requires_confirmation"
        pending = draft_body["pending_confirmation"]
        conversation_id = draft_body["conversation_id"]
        assert pending is not None

        # B не может подтвердить чужой pending action (404), A с чужим credential — 401.
        foreign_confirm = client.post(
            "/api/agent/confirm",
            json={
                "confirmation_id": pending["confirmation_id"],
                "client_id": "ai-owner-b",
                "approved": True,
            },
            headers=headers_b,
        )
        assert foreign_confirm.status_code == 404
        wrong_cred_confirm = client.post(
            "/api/agent/confirm",
            json={
                "confirmation_id": pending["confirmation_id"],
                "client_id": "ai-owner-a",
                "approved": True,
            },
            headers=headers_b,
        )
        assert wrong_cred_confirm.status_code == 401

        # B не может читать/продолжать чужой диалог и историю.
        foreign_chat = client.post(
            "/api/agent/chat",
            json={
                "message": "Продолжим",
                "client_id": "ai-owner-b",
                "conversation_id": conversation_id,
            },
            headers=headers_b,
        )
        assert foreign_chat.status_code == 404
        foreign_spoof = client.post(
            "/api/agent/chat",
            json={
                "message": "Продолжим",
                "client_id": "ai-owner-a",
                "conversation_id": conversation_id,
            },
            headers=headers_b,
        )
        assert foreign_spoof.status_code == 401

        # Владелец подтверждает действие; перевод сохраняется только у него.
        confirmed = client.post(
            "/api/agent/confirm",
            json={
                "confirmation_id": pending["confirmation_id"],
                "client_id": "ai-owner-a",
                "approved": True,
                "conversation_id": conversation_id,
            },
            headers=headers_a,
        )
        assert confirmed.status_code == 200, confirmed.text
        assert client.post(
            "/api/agent/chat",
            json={"message": "Сколько сохранённых переводов?", "client_id": "ai-owner-a"},
            headers=headers_a,
        ).json()["message"] == "Сохранённых переводов: 1."
        assert client.post(
            "/api/agent/chat",
            json={"message": "Сколько сохранённых переводов?", "client_id": "ai-owner-b"},
            headers=headers_b,
        ).json()["message"] == "Сохранённых переводов: 0."

        # Сброс/изменение чужого профиля запрещены, свой reset работает.
        assert client.post(
            "/api/academy/reset",
            json={"client_id": "ai-owner-a"},
            headers=headers_b,
        ).status_code == 401
        assert client.post(
            "/api/academy/reset",
            json={"client_id": "ai-owner-a"},
            headers=headers_a,
        ).status_code == 200
        with sqlite3.connect(settings.database_path) as connection:
            assert connection.execute(
                "SELECT COUNT(*) FROM translations WHERE client_id = 'ai-owner-a'"
            ).fetchone()[0] == 1


def test_legacy_ai_data_untouched_without_credentials_and_recoverable_by_admin(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path)
    database = Database(settings.database_path)
    with database.transaction() as connection:
        connection.execute(
            """
            INSERT INTO academy_profiles
                (client_id, nickname, xp, created_at, updated_at)
            VALUES ('legacy-ai-agent', 'Старый AI', 77, 1, 1)
            """
        )
        connection.execute(
            """
            INSERT INTO translations
                (id, client_id, source_text, translated_text, direction, created_at)
            VALUES ('legacy-tr', 'legacy-ai-agent', 'мама', 'масамаса', 'to_salty', '2026-01-01T00:00:00+00:00')
            """
        )
        connection.execute(
            """
            INSERT INTO conversations (id, client_id, messages_json, created_at, updated_at)
            VALUES ('legacy-conv', 'legacy-ai-agent', '[]', 1, 1)
            """
        )
    app = create_app(settings=settings)
    with TestClient(app, client=("198.51.100.65", 50000)) as client:
        no_cred = client.post(
            "/api/agent/chat",
            json={"message": "Покажи историю переводов", "client_id": "legacy-ai-agent"},
        )
        assert no_cred.status_code == 401
        old_id_as_secret = client.post(
            "/api/agent/chat",
            json={"message": "Покажи историю переводов", "client_id": "legacy-ai-agent"},
            headers={"X-Academy-Credential": "legacy-ai-agent"},
        )
        assert old_id_as_secret.status_code == 401
        conflict = client.post(
            "/api/academy/agents", json={"client_id": "legacy-ai-agent"}
        )
        assert conflict.status_code == 409
        with sqlite3.connect(settings.database_path) as connection:
            assert connection.execute(
                "SELECT COUNT(*) FROM translations WHERE client_id = 'legacy-ai-agent'"
            ).fetchone()[0] == 1
            assert connection.execute(
                "SELECT COUNT(*) FROM academy_credentials"
            ).fetchone()[0] == 0
        issued = app.state.academy_service.admin_issue_credential("legacy-ai-agent")
        recovered = client.post(
            "/api/agent/chat",
            json={"message": "Покажи историю переводов", "client_id": "legacy-ai-agent"},
            headers={"X-Academy-Credential": issued["credential"]},
        )
        assert recovered.status_code == 200, recovered.text
        assert "1" in recovered.json()["message"] or any(
            trace.get("tool") == "get_translation_history" for trace in recovered.json()["tool_calls"]
        )
        with sqlite3.connect(settings.database_path) as connection:
            assert connection.execute(
                "SELECT xp FROM academy_profiles WHERE client_id = 'legacy-ai-agent'"
            ).fetchone()[0] == 77


def test_ai_and_public_rate_limits_cannot_be_bypassed_by_client_id_or_headers(
    tmp_path: Path,
) -> None:
    settings = make_settings(
        tmp_path,
        user_rate_limit_requests=2,
        user_rate_limit_window_seconds=60,
        public_rate_limit_requests=100,
        auth_rate_limit_requests=100,
        registration_rate_limit_requests=100,
    )
    app = create_app(settings=settings)
    with TestClient(app, client=("198.51.100.70", 50000)) as client:
        _, _, headers_a = register(client, "limit-a")
        _, _, headers_b = register(client, "limit-b")
        for _ in range(2):
            response = client.post(
                "/api/agent/chat",
                json={"message": "Привет", "client_id": "limit-a"},
                headers=headers_a,
            )
            assert response.status_code == 200
        limited = client.post(
            "/api/agent/chat",
            json={"message": "Привет", "client_id": "limit-a"},
            headers=headers_a,
        )
        assert limited.status_code == 429
        assert "Retry-After" in limited.headers
        # Смена client_id в теле с прежним credential отклоняется, а не обходит лимит.
        spoof = client.post(
            "/api/agent/chat",
            json={"message": "Привет", "client_id": "limit-b"},
            headers=headers_a,
        )
        assert spoof.status_code == 401
        # Независимый подтверждённый пользователь имеет собственный лимит.
        assert client.post(
            "/api/agent/chat",
            json={"message": "Привет", "client_id": "limit-b"},
            headers=headers_b,
        ).status_code == 200

    settings2 = make_settings(
        tmp_path / "public",
        public_rate_limit_requests=2,
        public_rate_limit_window_seconds=60,
        trusted_proxy_cidrs=("127.0.0.1/32",),
    )
    app2 = create_app(settings=settings2)
    with TestClient(app2, client=("198.51.100.71", 50000)) as direct:
        assert direct.post("/api/translate", json={"text": "мама"}).status_code == 200
        assert direct.post("/api/translate", json={"text": "мама"}).status_code == 200
        limited = direct.post(
            "/api/translate",
            json={"text": "мама"},
            headers={"X-Forwarded-For": "203.0.113.250"},
        )
        assert limited.status_code == 429
        assert "Retry-After" in limited.headers
    with TestClient(app2, client=("127.0.0.1", 40010)) as proxy:
        allowed = proxy.post(
            "/api/translate",
            json={"text": "мама"},
            headers={"X-Real-IP": "203.0.113.251"},
        )
        assert allowed.status_code == 200


# --- AUD-06 / ONLINE_DEMO -------------------------------------------------


def _safe_online_env(tmp_path: Path) -> dict[str, str]:
    return {
        "SALTALK_MODE": "online_demo",
        "AI_PROVIDER": "mock",
        "OPENAI_API_KEY": "",
        "SALTALK_DB_PATH": str(tmp_path / "demo.sqlite3"),
        "MONITORING_API_TOKEN": "StrongMonitoringToken_2026_ABCDEF",
        "GRAFANA_ADMIN_PASSWORD": "StrongGrafanaPass_2026!",
        "DEMO_ACCESS_CODE": "InviteCode_2026!",
        "MONITORING_TEST_MODE": "false",
        "TRUSTED_PROXY_CIDRS": "127.0.0.1/32",
        "REQUIRE_HTTPS": "true",
        "USER_RATE_LIMIT_REQUESTS": "60",
        "REGISTRATION_RATE_LIMIT_REQUESTS": "5",
        "ACADEMY_MAX_PROFILES_TOTAL": "100",
        "PUBLIC_RATE_LIMIT_REQUESTS": "120",
        "AUTH_RATE_LIMIT_REQUESTS": "600",
        "PVP_TICKET_RATE_LIMIT_REQUESTS": "20",
        "PVP_TICKET_IP_RATE_LIMIT_REQUESTS": "60",
        "PVP_ROOM_CREATE_RATE_LIMIT_REQUESTS": "10",
        "PVP_WS_CONNECT_RATE_LIMIT_REQUESTS": "40",
        "PVP_MAX_ACTIVE_ROOMS": "25",
        "PVP_MAX_TOTAL_CONNECTIONS": "50",
        "PVP_MAX_PENDING_CONNECTIONS": "10",
    }


def test_online_demo_safe_config_and_unsafe_rejections(tmp_path: Path) -> None:
    env = _safe_online_env(tmp_path)
    settings = load_settings(env)
    assert settings.mode == APP_MODE_ONLINE_DEMO
    assert settings.ai_provider == "mock"
    assert settings.require_https is True
    # ONLINE_DEMO=1 без AI_PROVIDER по умолчанию переключает на mock.
    alias_env = dict(env)
    alias_env.pop("SALTALK_MODE")
    alias_env.pop("AI_PROVIDER")
    alias_env["ONLINE_DEMO"] = "1"
    assert load_settings(alias_env).mode == APP_MODE_ONLINE_DEMO
    assert load_settings(alias_env).ai_provider == "mock"

    unsafe_cases = [
        {"AI_PROVIDER": "openai"},
        {"AI_PROVIDER": "auto"},
        {"OPENAI_API_KEY": "sk-test-real-key"},
        {"SALTALK_DB_PATH": str(DEFAULT_DATABASE_PATH)},
        {"SALTALK_DB_PATH": str(tmp_path / "salttalk.sqlite3")},
        {"REQUIRE_HTTPS": "false"},
        {"MONITORING_API_TOKEN": ""},
        {"MONITORING_API_TOKEN": "short"},
        {"MONITORING_API_TOKEN": "CHANGE_ME_TOKEN_1234567890"},
        {"GRAFANA_ADMIN_PASSWORD": "admin"},
        {"GRAFANA_ADMIN_PASSWORD": "CHANGE_ME_STRONG_PASSWORD"},
        {"DEMO_ACCESS_CODE": ""},
        {"DEMO_ACCESS_CODE": "short"},
        {"MONITORING_TEST_MODE": "true"},
        {"USER_RATE_LIMIT_REQUESTS": "0"},
        {"REGISTRATION_RATE_LIMIT_REQUESTS": "0"},
        {"ACADEMY_MAX_PROFILES_TOTAL": "0"},
        {"PUBLIC_RATE_LIMIT_REQUESTS": "0"},
        {"PVP_TICKET_RATE_LIMIT_REQUESTS": "0"},
        {"PVP_MAX_ACTIVE_ROOMS": "0"},
        {"PVP_MAX_TOTAL_CONNECTIONS": "0"},
        {"PVP_MAX_PENDING_CONNECTIONS": "0"},
        {"TRUSTED_PROXY_CIDRS": ""},
    ]
    for overrides in unsafe_cases:
        candidate = dict(env)
        candidate.update(overrides)
        with pytest.raises(ValueError):
            load_settings(candidate)

    # Прямой Settings(...) также применяет проверки ONLINE_DEMO.
    with pytest.raises(ValueError):
        make_settings(
            tmp_path,
            mode=APP_MODE_ONLINE_DEMO,
            ai_provider="openai",
            monitoring_api_token="StrongMonitoringToken_2026_ABCDEF",
            grafana_admin_password="StrongGrafanaPass_2026!",
            demo_access_code="InviteCode_2026!",
            database_path=str(tmp_path / "direct-demo.sqlite3"),
        )


def test_monitoring_token_access_local_and_online_defense_in_depth(tmp_path: Path) -> None:
    token = "StrongMonitoringToken_2026_ABCDEF"
    local_settings = make_settings(tmp_path)
    with TestClient(create_app(settings=local_settings)) as client:
        assert client.get("/metrics").status_code == 200
        assert client.get("/internal/monitoring/summary").status_code == 200

    protected = make_settings(tmp_path / "protected", monitoring_api_token=token)
    with TestClient(create_app(settings=protected)) as client:
        assert client.get("/metrics").status_code == 401
        assert client.get("/internal/monitoring/summary").status_code == 401
        wrong = client.get(
            "/internal/monitoring/summary",
            headers={"Authorization": "Bearer wrong"},
        )
        assert wrong.status_code == 401
        assert client.get(
            "/metrics", headers={"Authorization": f"Bearer {token}"}
        ).status_code == 200
        assert client.get(
            "/internal/monitoring/summary",
            headers={"X-Monitoring-Token": token},
        ).status_code == 200

    online = make_settings(
        tmp_path / "online",
        mode=APP_MODE_ONLINE_DEMO,
        require_https=True,
        demo_access_code="InviteCode_2026!",
        monitoring_api_token=token,
        grafana_admin_password="StrongGrafanaPass_2026!",
        user_rate_limit_requests=60,
    )
    app = create_app(settings=online)
    # Защита в глубину: даже если токен пропал из runtime-настроек, online не открывает API.
    object.__setattr__(online, "monitoring_api_token", None)
    with TestClient(app, base_url="https://testserver") as client:
        assert client.get("/metrics").status_code == 401
        assert client.get("/internal/monitoring/summary").status_code == 401


def test_online_demo_access_code_https_health_and_monitoring(tmp_path: Path) -> None:
    env = _safe_online_env(tmp_path)
    settings = load_settings(env)
    app = create_app(settings=settings)
    token = env["MONITORING_API_TOKEN"]
    code = env["DEMO_ACCESS_CODE"]

    with TestClient(app, base_url="https://testserver") as client:
        health = client.get("/health")
        assert health.status_code == 200
        health_text = health.text
        for secret in (
            token,
            env["GRAFANA_ADMIN_PASSWORD"],
            code,
            str(tmp_path),
        ):
            assert secret not in health_text
        assert health.json()["ai"]["is_mock"] is True

        # Код приглашения обязателен для /api/*, но не для /health.
        denied = client.post("/api/translate", json={"text": "мама"})
        assert denied.status_code == 403
        wrong = client.post(
            "/api/translate",
            json={"text": "мама"},
            headers={"X-Demo-Access-Code": "wrong-code"},
        )
        assert wrong.status_code == 403
        allowed = client.post(
            "/api/translate",
            json={"text": "мама"},
            headers={"X-Demo-Access-Code": code},
        )
        assert allowed.status_code == 200

        # Регистрация также требует код и выдаёт mock-профиль.
        assert client.post("/api/academy/agents", json={}).status_code == 403
        registered = client.post(
            "/api/academy/agents",
            json={},
            headers={"X-Demo-Access-Code": code},
        )
        assert registered.status_code == 200

        # Мониторинг доступен только с токеном; simulate выключен.
        assert client.get("/metrics").status_code == 401
        assert client.get(
            "/metrics", headers={"Authorization": f"Bearer {token}"}
        ).status_code == 200
        assert client.get("/internal/monitoring/summary").status_code == 401
        assert client.get(
            "/internal/monitoring/summary",
            headers={"Authorization": f"Bearer {token}"},
        ).status_code == 200
        assert client.post(
            "/internal/monitoring/simulate",
            json={"kind": "error"},
            headers={"Authorization": f"Bearer {token}"},
        ).status_code == 404

    # Без HTTPS (и без доверенного X-Forwarded-Proto) /api/* отклоняется.
    with TestClient(app, base_url="http://testserver") as http_client:
        rejected = http_client.post(
            "/api/translate",
            json={"text": "мама"},
            headers={"X-Demo-Access-Code": code},
        )
        assert rejected.status_code == 400
        assert http_client.get("/health").status_code == 200


def test_logging_redaction_masks_new_secrets() -> None:
    raw = (
        "Authorization: Bearer super-secret-token "
        "X-Academy-Credential: cred-secret "
        "X-Demo-Access-Code: invite-secret "
        "X-Monitoring-Token: monitor-secret "
        "demo_access_code=invite2 monitoring_api_token=monitor2 "
        "grafana_admin_password=grafana2"
    )
    redacted = redact_secrets(raw)
    for secret in (
        "super-secret-token",
        "cred-secret",
        "invite-secret",
        "monitor-secret",
        "invite2",
        "monitor2",
        "grafana2",
    ):
        assert secret not in redacted
    assert "[REDACTED]" in redacted


# --- Статические проверки конфигурации ONLINE_DEMO / Nginx / Prometheus ---


def test_nginx_online_demo_and_prometheus_security_configuration() -> None:
    root = Path(__file__).resolve().parents[2]
    default_conf = (root / "deploy" / "nginx" / "default.conf").read_text(encoding="utf-8")
    online_conf = (root / "deploy" / "nginx" / "online-demo.conf").read_text(encoding="utf-8")
    compose = (root / "docker-compose.yml").read_text(encoding="utf-8")
    prometheus = (
        root / "monitoring" / "prometheus" / "prometheus.yml"
    ).read_text(encoding="utf-8")
    entrypoint = (
        root / "monitoring" / "prometheus" / "entrypoint.sh"
    ).read_text(encoding="utf-8")
    env_example = (root / "deploy" / "online-demo.env.example").read_text(encoding="utf-8")

    assert "$proxy_add_x_forwarded_for" not in default_conf
    assert "proxy_set_header X-Forwarded-For $remote_addr;" in default_conf
    assert "location = /metrics" in default_conf
    assert "location ^~ /internal/" in default_conf
    assert "listen 443 ssl;" in online_conf
    assert "return 301 https://$host$request_uri;" in online_conf
    assert "location = /metrics" in online_conf
    assert "location ^~ /internal/" in online_conf
    assert "$proxy_add_x_forwarded_for" not in online_conf

    assert "SALTALK_MODE" in compose
    assert "MONITORING_API_TOKEN" in compose
    assert "monitoring/prometheus/entrypoint.sh" in compose
    assert "credentials_file: /tmp/monitoring_token" in prometheus
    assert "MONITORING_API_TOKEN" in entrypoint
    assert "172.30.0.2" in compose
    assert "ipv4_address: 172.30.0.2" in compose
    assert "backend:" in compose and "expose:" in compose
    # Backend не имеет ports (только internal expose).
    backend_section = compose.split("  web:", 1)[0]
    assert "ports:" not in backend_section
    assert "${MONITORING_BIND:-127.0.0.1}:${PROMETHEUS_PORT:-9090}:9090" in compose
    assert "${MONITORING_BIND:-127.0.0.1}:${GRAFANA_PORT:-3000}:3000" in compose

    assert "SALTALK_MODE=online_demo" in env_example
    assert "AI_PROVIDER=mock" in env_example
    assert "OPENAI_API_KEY=\n" in env_example
    assert "SALTALK_DB_PATH=/data/salttalk-demo.sqlite3" in env_example
    assert "MONITORING_BIND=127.0.0.1" in env_example
    assert "CHANGE_ME" in env_example
    # В примере нет реальных секретов/ключей.
    assert "sk-" not in env_example.replace("sk-test", "")
