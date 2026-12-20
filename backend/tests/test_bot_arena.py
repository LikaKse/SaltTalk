"""D-02: серверная авторитетность тренировочной арены VS BOT."""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.academy import pvp as pvp_module  # noqa: F401 - убедиться, что модуль импортируется
from app.academy import bot_arena as bot_module
from app.config import Settings
from app.main import create_app
from app.salt import decode_salty, encode_salty


def _make_client(tmp_path: Path) -> TestClient:
    settings = Settings(
        database_path=str(tmp_path / "bot.sqlite3"),
        ai_provider="mock",
        openai_api_key=None,
        cache_enabled=False,
        user_rate_limit_requests=0,
        monitoring_scheduler_enabled=False,
    )
    return TestClient(create_app(settings=settings))


def _solve(question: dict, correct: bool = True) -> str:
    if question["answerKind"] == "choice":
        expected = encode_salty(question["prompt"])
        correct_id = next(o["id"] for o in question["options"] if o["text"] == expected)
        if correct:
            return correct_id
        return next(o["id"] for o in question["options"] if o["id"] != correct_id)
    expected = decode_salty(question["prompt"])
    return expected if correct else expected + " неверно"




def _register(client: TestClient, client_id: str) -> dict[str, str]:
    response = client.post("/api/academy/agents", json={"client_id": client_id})
    assert response.status_code == 200, response.text
    return {"X-Academy-Credential": response.json()["credential"]}


def _auth(client: TestClient, client_id: str) -> dict[str, str]:
    headers = _register(client, client_id)
    client.headers.update(headers)
    return headers


def _start(client: TestClient, client_id: str = "bot-agent", mode: str = "word", difficulty: str = "normal", headers: dict[str, str] | None = None) -> dict:
    response = client.post(
        "/api/academy/arena/matches",
        json={"client_id": client_id, "mode": mode, "difficulty": difficulty},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()


def _answer(
    client: TestClient,
    state: dict,
    answer: str,
    client_id: str = "bot-agent",
    round_index: int | None = None,
):
    return client.post(
        f"/api/academy/arena/matches/{state['match_id']}/answer",
        json={
            "client_id": client_id,
            "round_index": state["round_index"] if round_index is None else round_index,
            "answer": answer,
        },
    )


def test_public_state_never_exposes_answers_before_round_end(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        _auth(client, "bot-public")
        state = _start(client, "bot-public", "mixed", "normal")
        assert state["total_rounds"] == 6
        assert state["round_seconds"] == 30
        assert state["phase"] == "answering"
        assert state["question"] is not None
        question = state["question"]
        for forbidden in ("correctOptionId", "correctAnswer", "correctDisplay", "explanation"):
            assert forbidden not in question
        assert "questions" not in state
        serialized = str(state)
        assert "bot_plan" not in serialized
        assert "correctOptionId" not in serialized
        assert "correctAnswer" not in serialized


def test_old_client_reward_endpoint_is_gone(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        _auth(client, "forger")
        response = client.post(
            "/api/academy/arena/result",
            json={
                "client_id": "forger", "match_id": "fake", "mode": "mixed", "difficulty": "hard",
                "score": 9999, "bot_score": 0, "correct": 100, "wrong": 0, "max_streak": 100,
            },
        )
        assert response.status_code in (404, 405)
        profile = client.get("/api/academy/profile/forger").json()
        assert profile["xp"] == 0
        assert profile["stats"]["arena_matches"] == 0


def test_client_cannot_inject_scores_or_finish_without_rounds(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        _auth(client, "bot-cheat")
        state = _start(client, "bot-cheat", "word", "easy")
        # Клиентские поля score/bot_score/correct отклоняются схемой.
        injected = client.post(
            f"/api/academy/arena/matches/{state['match_id']}/answer",
            json={
                "client_id": "bot-cheat", "round_index": 0, "answer": "нет",
                "score": 9999, "bot_score": 0, "correct": 6, "wrong": 0, "max_streak": 6,
            },
        )
        assert injected.status_code == 422
        # Нельзя завершить матч, не пройдя раунды.
        early = client.post(
            f"/api/academy/arena/matches/{state['match_id']}/next",
            json={"client_id": "bot-cheat"},
        )
        assert early.status_code == 409
        # Чужие/несуществующие матчи недоступны.
        other_headers = _register(client, "other-agent")
        other = client.post(
            "/api/academy/arena/matches",
            json={"client_id": "other-agent", "mode": "word", "difficulty": "easy"},
            headers=other_headers,
        ).json()
        stolen = client.post(
            f"/api/academy/arena/matches/{other['match_id']}/next",
            json={"client_id": "bot-cheat"},
        )
        assert stolen.status_code == 404
        missing = client.get(
            "/api/academy/arena/matches/no-such-match?client_id=bot-cheat"
        )
        assert missing.status_code == 404


def test_scoring_round_errors_and_win_loss(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        _auth(client, "bot-score")
        state = _start(client, "bot-score", "word", "easy")
        mid = state["match_id"]
        q0 = state["question"]
        # Верный ответ +100.
        ok = _answer(client, state, _solve(q0, True), 'bot-score')
        assert ok.status_code == 200
        s = ok.json()
        assert s["score"] == 100
        assert s["last_round"]["correct"] is True
        assert s["last_round"]["points"] == 100
        # Повторный ответ на завершённый раунд.
        dup = _answer(client, state, _solve(q0, True), 'bot-score', round_index=0)
        assert dup.status_code == 409
        nxt = client.post(f"/api/academy/arena/matches/{mid}/next", json={"client_id": "bot-score"}).json()
        # Неверный ответ: штраф 25, но счёт не уходит ниже нуля.
        wrong = _answer(client, nxt, _solve(nxt["question"], False), 'bot-score', round_index=nxt["round_index"])
        assert wrong.status_code == 200
        s2 = wrong.json()
        assert s2["score"] == 75
        assert s2["last_round"]["correct"] is False
        assert s2["last_round"]["points"] == -25
        # Неверный round_index.
        bad_round = _answer(client, s2, "x", 'bot-score', round_index=5)
        assert bad_round.status_code == 409
        # Завершаем матч корректными ответами.
        state = s2
        while state["status"] == "active":
            if state["phase"] == "answering":
                state = _answer(client, state, _solve(state["question"], True), 'bot-score').json()
            else:
                state = client.post(
                    f"/api/academy/arena/matches/{mid}/next",
                    json={"client_id": "bot-score"},
                ).json()
        result = state["result"]
        assert state["status"] == "finished"
        assert result["correct"] == 5
        assert result["wrong"] == 1
        assert result["score"] == 475
        assert result["won"] is True
        assert result["xp_awarded"] > 0
        assert result["cards_unlocked"]
        profile = client.get("/api/academy/profile/bot-score").json()
        assert profile["stats"]["arena_matches"] == 1
        assert profile["xp"] >= result["xp_awarded"]


def test_timeout_is_enforced_by_server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bot_module, "BOT_ROUND_SECONDS", 0.05)
    with _make_client(tmp_path) as client:
        _auth(client, "bot-timeout")
        state = _start(client, "bot-timeout", "code", "normal")
        time.sleep(0.15)
        # Даже если клиент опоздал, сервер фиксирует таймаут и не принимает ответ.
        late = _answer(client, state, decode_salty(state["question"]["prompt"]), 'bot-timeout', round_index=0)
        assert late.status_code == 200
        s = late.json()
        assert s["phase"] == "feedback"
        assert s["last_round"]["timed_out"] is True
        assert s["last_round"]["correct"] is False
        assert s["last_round"]["points"] <= 0
        assert s["score"] == 0
        assert s["correct_count"] == 0
        assert s["wrong_count"] == 1


def test_concurrent_finalization_is_atomic_and_idempotent(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        _auth(client, "bot-race")
        state = _start(client, "bot-race", "word", "easy")
        mid = state["match_id"]
        for round_index in range(6):
            assert state["phase"] == "answering"
            answered = _answer(client, state, _solve(state["question"], True), 'bot-race', round_index=round_index)
            assert answered.status_code == 200
            state = answered.json()
            if round_index < 5:
                state = client.post(
                    f"/api/academy/arena/matches/{mid}/next",
                    json={"client_id": "bot-race"},
                ).json()
        assert state["phase"] == "feedback"

        def finalize() -> tuple[int, dict]:
            response = client.post(
                f"/api/academy/arena/matches/{mid}/next",
                json={"client_id": "bot-race"},
            )
            return response.status_code, response.json()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: finalize(), range(2)))
        assert all(code == 200 for code, _ in results)
        profile = client.get("/api/academy/profile/bot-race").json()
        assert profile["stats"]["arena_matches"] == 1
        assert profile["stats"]["arena_wins"] == 1
        assert profile["stats"]["arena_losses"] == 0
        # XP начислен ровно один раз: значение совпадает с результатом матча.
        result_payload = next((payload["result"] for _, payload in results if payload.get("result")), None)
        assert result_payload is not None
        assert profile["xp"] == result_payload["profile"]["xp"]


def test_rewards_persist_after_backend_restart(tmp_path: Path) -> None:
    db_path = tmp_path / "persist.sqlite3"
    settings = Settings(
        database_path=str(db_path), ai_provider="mock", openai_api_key=None,
        cache_enabled=False, user_rate_limit_requests=0, monitoring_scheduler_enabled=False,
    )
    with TestClient(create_app(settings=settings)) as client:
        headers = _auth(client, "bot-persist")
        state = _start(client, "bot-persist", "mixed", "normal")
        mid = state["match_id"]
        # Играем только первый раунд и выходим, затем перезапускаем backend.
        state = _answer(client, state, _solve(state["question"], True), 'bot-persist').json()
        assert state["phase"] == "feedback"
    with TestClient(create_app(settings=settings)) as client2:
        client2.headers.update(headers)
        resumed = client2.get(f"/api/academy/arena/matches/{mid}?client_id=bot-persist")
        assert resumed.status_code == 200
        assert resumed.json()["phase"] == "feedback"
        state = resumed.json()
        while state["status"] == "active":
            if state["phase"] == "answering":
                state = _answer(client2, state, _solve(state["question"], True), 'bot-persist', round_index=state["round_index"]).json()
            else:
                state = client2.post(
                    f"/api/academy/arena/matches/{mid}/next",
                    json={"client_id": "bot-persist"},
                ).json()
        result = state["result"]
    with TestClient(create_app(settings=settings)) as client3:
        client3.headers.update(headers)
        profile = client3.get("/api/academy/profile/bot-persist").json()
        assert profile["stats"]["arena_matches"] == 1
        assert profile["xp"] == result["profile"]["xp"]
        assert profile["arena"]["recent"][0]["matches" if False else "match_id"] == mid
