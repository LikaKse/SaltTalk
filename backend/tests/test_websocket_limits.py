"""D-11: ограничения размера и структуры PvP WebSocket-сообщений."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from app.academy import PvpManager
from app.academy.service import AcademyService
from app.config import Settings, load_settings
from app.salt import decode_salty
from app.storage import Database

ROOT = Path(__file__).resolve().parents[2]


class FrameWebSocket:
    def __init__(self) -> None:
        self.incoming: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.outgoing: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.closed_code: int | None = None

    async def accept(self) -> None:
        return None

    async def close(self, code: int = 1000) -> None:
        self.closed_code = code

    async def send_json(self, payload: dict[str, Any]) -> None:
        await self.outgoing.put(payload)

    async def receive(self) -> dict[str, Any]:
        return await self.incoming.get()

    async def send_raw(
        self,
        *,
        text: str | None = None,
        data: bytes | None = None,
    ) -> None:
        if data is not None:
            await self.incoming.put(
                {"type": "websocket.receive", "text": None, "bytes": data}
            )
        else:
            await self.incoming.put(
                {"type": "websocket.receive", "text": text or "", "bytes": None}
            )

    async def send_json_message(self, payload: Any) -> None:
        await self.send_raw(text=json.dumps(payload, ensure_ascii=False))

    async def disconnect(self, code: int = 1000) -> None:
        await self.incoming.put({"type": "websocket.disconnect", "code": code})

    async def next_event(self, timeout: float = 3.0) -> dict[str, Any]:
        return await asyncio.wait_for(self.outgoing.get(), timeout=timeout)

    async def wait_for(self, event_type: str, timeout: float = 3.0) -> dict[str, Any]:
        deadline = asyncio.get_running_loop().time() + timeout
        while True:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                raise TimeoutError(f"Не дождались {event_type}")
            event = await self.next_event(remaining)
            if event.get("type") == event_type:
                return event


def _setup(tmp_path: Path, *, max_message_bytes: int | None = None) -> tuple[PvpManager, AcademyService]:
    service = AcademyService(Database(str(tmp_path / "ws-limits.sqlite3")))
    if max_message_bytes is None:
        return PvpManager(service), service
    return PvpManager(service, max_message_bytes=max_message_bytes), service


async def _connect_authenticated(
    manager: PvpManager,
    service: AcademyService,
    client_id: str,
) -> tuple[FrameWebSocket, asyncio.Task[Any]]:
    service.create_agent(client_id)
    ticket = service.issue_pvp_ticket(client_id)["ticket"]
    ws = FrameWebSocket()
    task = asyncio.create_task(manager.handle_websocket(ws, client_id))
    await ws.send_json_message({"type": "authenticate", "ticket": ticket})
    hello = await ws.next_event()
    assert hello["type"] == "hello"
    return ws, task


def test_ws_max_size_configuration_consistency() -> None:
    defaults = load_settings({})
    assert defaults.academy_ws_max_message_bytes == 16384
    configured = load_settings({"ACADEMY_WS_MAX_MESSAGE_BYTES": "8192"})
    assert configured.academy_ws_max_message_bytes == 8192
    dockerfile = (ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
    assert '"--ws-max-size", "16384"' in dockerfile
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert 'ACADEMY_WS_MAX_MESSAGE_BYTES: "${ACADEMY_WS_MAX_MESSAGE_BYTES:-16384}"' in compose
    # HTTP client_max_body_size в Nginx не является заменой WS-лимиту.
    nginx = (ROOT / "deploy" / "nginx" / "default.conf").read_text(encoding="utf-8")
    assert "proxy_http_version 1.1;" in nginx
    assert "client_max_body_size" in nginx


def test_ws_exact_limit_accepts_padded_json_and_oversize_closes_1009(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    manager, service = _setup(tmp_path, max_message_bytes=256)

    async def scenario() -> None:
        ws, task = await _connect_authenticated(manager, service, "limit-agent")
        base = json.dumps({"type": "ping"})
        padded = base + " " * (256 - len(base.encode("utf-8")))
        assert len(padded.encode("utf-8")) == 256
        await ws.send_raw(text=padded)
        assert (await ws.next_event())["type"] == "pong"

        marker = "TOO_LARGE_MARKER_12345"
        oversized = json.dumps({"type": "ping", "pad": marker + "x" * 400})
        assert len(oversized.encode("utf-8")) > 256
        await ws.send_raw(text=oversized)
        event = await ws.next_event()
        assert event["type"] == "error"
        assert "большое" in event["detail"].lower()
        await asyncio.wait_for(task, timeout=2.0)
        assert ws.closed_code == 1009
        # Содержимое вредоносного payload не попадает в логи.
        assert marker not in caplog.text
        assert marker not in json.dumps(event, ensure_ascii=False)

    asyncio.run(scenario())


def test_ws_auth_limits_ticket_and_message_size(tmp_path: Path) -> None:
    manager, service = _setup(tmp_path, max_message_bytes=1024)
    service.create_agent("auth-limit-agent")

    async def scenario() -> None:
        too_long_ticket = FrameWebSocket()
        task1 = asyncio.create_task(manager.handle_websocket(too_long_ticket, "auth-limit-agent"))
        await too_long_ticket.send_json_message(
            {"type": "authenticate", "ticket": "t" * 600}
        )
        event1 = await too_long_ticket.next_event()
        assert event1["type"] == "error"
        await task1
        assert too_long_ticket.closed_code == 4401

        oversized_auth = FrameWebSocket()
        task2 = asyncio.create_task(manager.handle_websocket(oversized_auth, "auth-limit-agent"))
        await oversized_auth.send_raw(
            text=json.dumps({"type": "authenticate", "ticket": "x" * 1200})
        )
        event2 = await oversized_auth.next_event()
        assert event2["type"] == "error"
        await task2
        assert oversized_auth.closed_code == 1009

        # Нетипичная структура auth (вложенный объект вместо строки) отклоняется.
        nested = FrameWebSocket()
        task3 = asyncio.create_task(manager.handle_websocket(nested, "auth-limit-agent"))
        await nested.send_json_message(
            {"type": "authenticate", "ticket": {"nested": "bad"}}
        )
        event3 = await nested.next_event()
        assert event3["type"] == "error"
        await task3
        assert nested.closed_code == 4401

    asyncio.run(scenario())


def test_ws_invalid_json_binary_bad_structure_unknown_and_rate_limit(tmp_path: Path) -> None:
    manager, service = _setup(tmp_path, max_message_bytes=4096)

    async def scenario() -> None:
        ws, task = await _connect_authenticated(manager, service, "robust-agent")

        await ws.send_raw(text="{not json")
        assert (await ws.next_event())["type"] == "error"

        await ws.send_raw(data=b"\x00\x01\x02")
        binary_event = await ws.next_event()
        assert binary_event["type"] == "error"
        assert "текстов" in binary_event["detail"].lower()

        await ws.send_json_message({"type": "unknown-event", "payload": {"a": 1}})
        unknown = await ws.next_event()
        assert unknown["type"] == "error"
        assert "неизвестное событие" in unknown["detail"].lower()

        await ws.send_json_message(
            {"type": "queue", "difficulty": {"nested": "bad"}}
        )
        assert (await ws.next_event())["type"] == "error"
        await ws.send_json_message({"type": "ping", "extra": {"nested": True}})
        assert (await ws.next_event())["type"] == "error"

        # Слишком длинный ответ (301 символ) и слишком длинный ticket-подобный текст.
        await ws.send_json_message(
            {"type": "submit_answer", "round_index": 0, "answer": "а" * 301}
        )
        long_answer = await ws.next_event()
        assert long_answer["type"] == "error"
        assert "некорректное" in long_answer["detail"].lower()
        # 300 кириллических символов = 600 байт, допустимый предел поля.
        await ws.send_json_message(
            {"type": "submit_answer", "round_index": 0, "answer": "я" * 300}
        )
        # Вне активного матча это ошибка матча, но не отказ валидации payload.
        not_in_match = await ws.next_event()
        assert not_in_match["type"] == "error"
        assert "активном матче" in not_in_match["detail"].lower()

        # Соединение живо после всех некорректных сообщений.
        await ws.send_json_message({"type": "ping"})
        assert (await ws.next_event())["type"] == "pong"
        await ws.disconnect()
        await asyncio.wait_for(task, timeout=2.0)

        # Rate limit сохранён на новом соединении: 25 сообщений в окне, 26-е отклоняется.
        rate_ws, rate_task = await _connect_authenticated(manager, service, "rate-ws-agent")
        for _ in range(25):
            await rate_ws.send_json_message({"type": "ping"})
        events = [await rate_ws.next_event() for _ in range(25)]
        assert all(item["type"] == "pong" for item in events)
        await rate_ws.send_json_message({"type": "ping"})
        limited = await rate_ws.next_event()
        assert limited["type"] == "error"
        assert "много сообщений" in limited["detail"].lower()
        await rate_ws.disconnect()
        await asyncio.wait_for(rate_task, timeout=2.0)

    asyncio.run(scenario())


def test_ws_rejected_payload_does_not_break_other_match(tmp_path: Path) -> None:
    manager, service = _setup(tmp_path)

    async def scenario() -> None:
        ws_a, task_a = await _connect_authenticated(manager, service, "match-a")
        ws_b, task_b = await _connect_authenticated(manager, service, "match-b")
        await ws_a.send_json_message({"type": "create_room", "difficulty": "easy"})
        created = await ws_a.wait_for("room_created")
        code = created["room_code"]
        await ws_b.send_json_message({"type": "join_room", "room_code": code})
        state_a = await ws_a.wait_for("match_state")
        state_b = await ws_b.wait_for("match_state")
        assert state_a["prompt"] == state_b["prompt"]
        assert "correct_answer" not in state_a

        attacker, attacker_task = await _connect_authenticated(manager, service, "attacker")
        await attacker.send_raw(text="x" * 17000)
        attacker_event = await attacker.next_event()
        assert attacker_event["type"] == "error"
        await asyncio.wait_for(attacker_task, timeout=2.0)
        assert attacker.closed_code == 1009

        # Основной матч продолжает работать: невалидный ответ A не ломает B и комнату.
        await ws_a.send_json_message(
            {"type": "submit_answer", "round_index": 0, "answer": "z" * 301}
        )
        assert (await ws_a.next_event())["type"] == "error"
        answer = decode_salty(state_a["prompt"])
        await ws_a.send_json_message(
            {"type": "submit_answer", "round_index": 0, "answer": answer}
        )
        accepted = await ws_a.wait_for("answer_accepted")
        assert accepted["received"] is True
        await ws_b.send_json_message(
            {"type": "submit_answer", "round_index": 0, "answer": answer}
        )
        await ws_b.wait_for("answer_accepted")
        revealed = await ws_b.wait_for("match_state")
        while revealed.get("last_round") is None:
            revealed = await ws_b.wait_for("match_state")
        assert revealed["last_round"]["correct_answer"] == answer
        assert code in manager.rooms

        await ws_a.disconnect()
        await ws_b.disconnect()
        await asyncio.wait_for(asyncio.gather(task_a, task_b), timeout=2.0)

    asyncio.run(scenario())
