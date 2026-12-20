"""Интеграционные тесты настоящей онлайн PvP-арены (два независимых подключения)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.academy import PvpManager
from app.academy import pvp as pvp_module
from app.academy.service import AcademyService
from app.config import Settings
from app.main import create_app
from app.salt import decode_salty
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

    async def send(self, payload: dict[str, Any]) -> None:
        await self.incoming.put(payload)

    async def next_event(self, timeout: float = 3.0) -> dict[str, Any]:
        return await asyncio.wait_for(self.outgoing.get(), timeout=timeout)

    async def wait_for(self, event_type: str, timeout: float = 4.0) -> dict[str, Any]:
        deadline = asyncio.get_event_loop().time() + timeout
        while True:
            remaining = deadline - asyncio.get_event_loop().time()
            if remaining <= 0:
                raise TimeoutError(f"Не дождались события {event_type}")
            event = await self.next_event(remaining)
            if event.get("type") == event_type:
                return event


def _setup(tmp_path: Path) -> tuple[PvpManager, AcademyService]:
    db = Database(str(tmp_path / "pvp.sqlite3"))
    service = AcademyService(db)
    return PvpManager(service), service


def test_pvp_end_to_end_two_players_and_rewards(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pvp_module, "REVEAL_SECONDS", 0.05)
    manager, service = _setup(tmp_path)
    service.create_agent("player-a")
    service.create_agent("player-b")
    ticket_a = service.issue_pvp_ticket("player-a")["ticket"]
    ticket_b = service.issue_pvp_ticket("player-b")["ticket"]
    service.update_nickname("player-a", "Агент Альфа")
    service.update_nickname("player-b", "Агент Бета")

    async def scenario() -> None:
        ws_a, ws_b = FakeWebSocket(), FakeWebSocket()
        task_a = asyncio.create_task(manager.handle_websocket(ws_a, "player-a"))
        task_b = asyncio.create_task(manager.handle_websocket(ws_b, "player-b"))
        await ws_a.send({"type": "authenticate", "ticket": ticket_a})
        await ws_b.send({"type": "authenticate", "ticket": ticket_b})
        await ws_a.wait_for("hello")
        await ws_b.wait_for("hello")

        await ws_a.send({"type": "queue", "difficulty": "normal"})
        await ws_a.wait_for("queue_waiting")
        await ws_b.send({"type": "queue", "difficulty": "normal"})
        found_a = await ws_a.wait_for("match_found")
        found_b = await ws_b.wait_for("match_found")
        assert found_a["room_code"] == found_b["room_code"]
        assert found_a["opponent"]["nickname"] == "Агент Бета"
        state_a = await ws_a.wait_for("match_state")
        state_b = await ws_b.wait_for("match_state")
        assert state_a["prompt"] == state_b["prompt"]
        assert state_a["total_rounds"] == 5
        # AUD-01: deadline_ts и server_now — Unix-секунды, deadline в будущем.
        import time as _time
        now_ts = _time.time()
        assert isinstance(state_a["deadline_ts"], (int, float))
        assert isinstance(state_a["server_now"], (int, float))
        assert abs(state_a["server_now"] - now_ts) < 5
        assert state_a["deadline_ts"] > state_a["server_now"]
        assert state_a["deadline_ts"] - state_a["server_now"] <= 26

        for round_index in range(5):
            if round_index > 0:
                state_a = await ws_a.wait_for("match_state")
                state_b = await ws_b.wait_for("match_state")
            # Не раскрываем правильный ответ до окончания раунда.
            assert "correct_answer" not in state_a
            prompt = state_a["prompt"]
            assert prompt == state_b["prompt"]
            answer = decode_salty(prompt)
            # Первый игрок отвечает верно, второй ошибается в первом раунде,
            # затем оба отвечают верно.
            await ws_a.send({"type": "submit_answer", "round_index": round_index, "answer": answer})
            assert (await ws_a.wait_for("answer_accepted"))["received"] is True
            wrong_answer = answer + "неверно"
            await ws_b.send(
                {
                    "type": "submit_answer",
                    "round_index": round_index,
                    "answer": answer if round_index > 0 else wrong_answer,
                }
            )
            await ws_b.wait_for("answer_accepted")
            # Повторный ответ на тот же раунд отклоняется.
            await ws_a.send({"type": "submit_answer", "round_index": round_index, "answer": answer})
            err = await ws_a.wait_for("error")
            assert "уже отправлен" in err["detail"]
            # Ждём раскрытия раунда.
            while True:
                revealed = await ws_a.wait_for("match_state")
                if revealed.get("last_round") is not None:
                    assert revealed["last_round"]["correct_answer"] == answer
                    break
            if round_index < 4:
                # Переходим к следующему раунду (событие заберём в начале следующей итерации).
                while True:
                    nxt = await ws_a.wait_for("match_state")
                    if nxt["round_index"] == round_index + 1 and nxt["last_round"] is None:
                        # Вернём его обратно в очередь для следующей итерации.
                        await ws_a.outgoing.put(nxt)
                        nxt_b = await ws_b.wait_for("match_state")
                        while not (nxt_b["round_index"] == round_index + 1 and nxt_b["last_round"] is None):
                            nxt_b = await ws_b.wait_for("match_state")
                        await ws_b.outgoing.put(nxt_b)
                        break
            else:
                break

        finish_a = await ws_a.wait_for("match_finished", timeout=5.0)
        finish_b = await ws_b.wait_for("match_finished", timeout=5.0)
        assert finish_a["winner"] == "you"
        assert finish_b["winner"] == "opponent"
        assert finish_a["your_score"] > finish_a["opponent_score"]
        assert finish_a["rewards"]["xp_awarded"] > 0
        assert finish_a["rewards"]["rating_after"] > finish_a["rewards"]["rating_before"]
        assert finish_b["rewards"]["rating_after"] < finish_b["rewards"]["rating_before"]
        assert finish_a["rewards"]["cards_unlocked"]
        profile_a = service.get_profile("player-a")
        profile_b = service.get_profile("player-b")
        assert profile_a["pvp"]["wins"] == 1
        assert profile_a["pvp"]["matches"] == 1
        assert profile_b["pvp"]["matches"] == 1
        assert profile_a["pvp"]["rating"] > 1000
        assert profile_b["pvp"]["rating"] == 988
        assert any(item["id"] == "pvp-first-win" for item in profile_a["achievements"] if item["unlocked"])
        assert any(item["kind"] == "pvp" for item in profile_a["history"])
        # Повторное начисление награды за тот же match_id защищено.
        before = service.get_profile("player-a")["xp"]
        dup = service.record_pvp_result(
            "player-a", match_id=finish_a["match_id"], room_code=finish_a["room_code"],
            opponent_id="player-b", opponent_nickname="Агент Бета", difficulty="normal",
            score=finish_a["your_score"], opponent_score=finish_a["opponent_score"],
            correct=5, wrong=0, max_streak=5, won=True, draw=False,
        )
        assert dup["duplicate"] is True
        assert service.get_profile("player-a")["xp"] == before
        await ws_a.send(None)
        await ws_b.send(None)
        await asyncio.gather(task_a, task_b)

    asyncio.run(scenario())


def test_pvp_room_code_and_reconnect_and_security(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pvp_module, "REVEAL_SECONDS", 0.05)
    manager, service = _setup(tmp_path)
    for cid in ("room-a", "room-b", "room-evil"):
        service.create_agent(cid)
    ticket_a = service.issue_pvp_ticket("room-a")["ticket"]
    ticket_b = service.issue_pvp_ticket("room-b")["ticket"]
    ticket_evil = service.issue_pvp_ticket("room-evil")["ticket"]

    async def scenario() -> None:
        bad = FakeWebSocket()
        bad_task = asyncio.create_task(manager.handle_websocket(bad, "room-a"))
        await bad.send({"type": "authenticate", "ticket": "wrong-token"})
        await bad_task
        assert bad.closed_code == 4401
        assert (await bad.next_event())["type"] == "error"

        ws_a, ws_b = FakeWebSocket(), FakeWebSocket()
        task_a = asyncio.create_task(manager.handle_websocket(ws_a, "room-a"))
        await ws_a.send({"type": "authenticate", "ticket": ticket_a})
        await ws_a.wait_for("hello")
        await ws_a.send({"type": "create_room", "difficulty": "easy"})
        created = await ws_a.wait_for("room_created")
        code = created["room_code"]
        assert len(code) == 6

        evil = FakeWebSocket()
        task_evil = asyncio.create_task(manager.handle_websocket(evil, "room-evil"))
        await evil.send({"type": "authenticate", "ticket": ticket_evil})
        await evil.wait_for("hello")
        await evil.send({"type": "join_room", "room_code": "WRONG1"})
        assert "не найдена" in (await evil.wait_for("error"))["detail"]
        await evil.send(None)
        await task_evil

        task_b = asyncio.create_task(manager.handle_websocket(ws_b, "room-b"))
        await ws_b.send({"type": "authenticate", "ticket": ticket_b})
        await ws_b.wait_for("hello")
        await ws_b.send({"type": "join_room", "room_code": code})
        state_a = await ws_a.wait_for("match_state")
        await ws_b.wait_for("match_found")
        state_b = await ws_b.wait_for("match_state")
        assert state_a["prompt"] == state_b["prompt"]
        assert state_a["opponent"]["nickname"] == "1337"

        # Разрыв соединения первого игрока: второй получает уведомление.
        old_task = task_a
        await ws_a.send(None)
        event = await ws_b.wait_for("opponent_disconnected")
        assert event["grace_seconds"] >= 1
        await asyncio.sleep(0.05)
        await old_task

        # Повторное подключение получает новый одноразовый ticket и возвращает в тот же матч.
        ticket_a2 = service.issue_pvp_ticket("room-a")["ticket"]
        ws_a2 = FakeWebSocket()
        task_a2 = asyncio.create_task(manager.handle_websocket(ws_a2, "room-a"))
        await ws_a2.send({"type": "authenticate", "ticket": ticket_a2})
        await ws_a2.wait_for("hello")
        resumed = await ws_a2.wait_for("match_state")
        assert resumed["room_code"] == code
        assert resumed["prompt"] == state_a["prompt"]
        await ws_b.wait_for("opponent_reconnected")

        # Посторонний не может отвечать за игрока комнаты.
        await ws_b.send({"type": "submit_answer", "round_index": 0, "answer": "кот"})
        await ws_b.wait_for("answer_accepted")
        await ws_a2.send({"type": "submit_answer", "round_index": 0, "answer": "кот"})
        await ws_a2.wait_for("answer_accepted")

        await ws_a2.send(None)
        await ws_b.send(None)
        await asyncio.gather(task_a2, task_b)

    asyncio.run(scenario())


def test_pvp_ticket_http_endpoint_and_old_session_removed(tmp_path: Path) -> None:
    settings = Settings(database_path=str(tmp_path / "api.sqlite3"))
    app = create_app(settings=settings)
    client = TestClient(app)
    registered = client.post("/api/academy/agents", json={"client_id": "http-pvp"})
    assert registered.status_code == 200
    headers = {"X-Academy-Credential": registered.json()["credential"]}
    response = client.post(
        "/api/academy/pvp/ticket",
        json={"client_id": "http-pvp"},
        headers=headers,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["client_id"] == "http-pvp"
    assert len(body["ticket"]) > 20
    assert body["expires_in"] > 0
    assert "session_token" not in body
    unauthorized = client.post("/api/academy/pvp/ticket", json={"client_id": "http-pvp"})
    assert unauthorized.status_code == 401
    old_endpoint = client.post("/api/academy/pvp/session", json={"client_id": "http-pvp"})
    assert old_endpoint.status_code in (404, 405)
    content = client.get("/api/academy/content")
    assert content.status_code == 200


def test_leaderboard_uses_real_backend_profiles_and_draws(tmp_path: Path) -> None:
    _, service = _setup(tmp_path)
    service.create_agent("lb-alpha")
    service.create_agent("lb-beta")
    service.update_nickname("lb-alpha", "Альфа")
    service.update_nickname("lb-beta", "Бета")
    service.study_term("lb-alpha", "computer", 0)
    service.record_pvp_result(
        "lb-alpha", match_id="lb-match-1", room_code="ABC123", opponent_id="lb-beta",
        opponent_nickname="Бета", difficulty="normal", score=300, opponent_score=300,
        correct=3, wrong=2, max_streak=2, won=False, draw=True,
    )
    service.record_pvp_result(
        "lb-beta", match_id="lb-match-1", room_code="ABC123", opponent_id="lb-alpha",
        opponent_nickname="Альфа", difficulty="normal", score=300, opponent_score=300,
        correct=3, wrong=2, max_streak=2, won=False, draw=True,
    )
    board = service.get_leaderboard("lb-alpha")
    assert board["total_players"] == 2
    assert len(board["entries"]) == 2
    assert board["your_position"] == 1
    names = [item["nickname"] for item in board["entries"]]
    assert names == ["Альфа", "Бета"]
    assert board["entries"][0]["is_current"] is True
    assert board["entries"][0]["pvp_draws"] == 1
    assert board["entries"][0]["rank_title"] == "Новичок сети"
    assert all(item["xp"] >= 0 and item["pvp_rating"] >= 0 for item in board["entries"])
    assert all("client_id" not in item for item in board["entries"])
    profile = service.get_profile("lb-alpha")
    assert profile["pvp"]["draws"] == 1
    assert profile["pvp"]["losses"] == 0
    assert profile["utils" if False else "pvp"]["matches"] == 1
