"""D-10: дневной лимит XP за повторение и rate limit Academy API."""

from __future__ import annotations

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi.testclient import TestClient

from app.academy.content import MISSIONS_BY_ID, MODULES, TERMS_BY_ID
from app.academy.service import AcademyService
from app.config import Settings, load_settings
from app.main import create_app
from app.storage import Database
from app.storage.database import MIGRATION_1, MIGRATION_9, MIGRATIONS


def test_economy_settings_defaults_and_env() -> None:
    defaults = load_settings({"DATABASE_PATH": "x"})
    assert defaults.academy_daily_repeat_xp_limit == 50
    assert defaults.academy_mutation_rate_limit_requests == 120
    assert defaults.academy_mutation_rate_limit_window_seconds == 60
    assert defaults.academy_ws_max_message_bytes == 16384
    configured = load_settings(
        {
            "ACADEMY_DAILY_REPEAT_XP_LIMIT": "15",
            "ACADEMY_MUTATION_RATE_LIMIT_REQUESTS": "7",
            "ACADEMY_MUTATION_RATE_LIMIT_WINDOW_SECONDS": "30",
            "ACADEMY_WS_MAX_MESSAGE_BYTES": "4096",
        }
    )
    assert configured.academy_daily_repeat_xp_limit == 15
    assert configured.academy_mutation_rate_limit_requests == 7
    assert configured.academy_mutation_rate_limit_window_seconds == 30
    assert configured.academy_ws_max_message_bytes == 4096


def _service(tmp_path: Path, *, limit: int = 50, clock=None) -> tuple[AcademyService, Database]:
    settings = Settings(
        database_path=str(tmp_path / "economy.sqlite3"),
        ai_provider="mock",
        cache_enabled=False,
        user_rate_limit_requests=0,
        monitoring_scheduler_enabled=False,
        academy_daily_repeat_xp_limit=limit,
    )
    database = Database(settings.database_path)
    if clock is None:
        return AcademyService(database, settings=settings), database
    return AcademyService(database, settings=settings, clock=clock), database


def _correct(service: AcademyService, term_id: str = "computer"):
    term = TERMS_BY_ID[term_id]
    return service.study_term("agent", term_id, term["correct_index"])


def test_repeat_xp_cap_continues_learning_and_first_study_unaffected(tmp_path: Path) -> None:
    service, _ = _service(tmp_path)
    term = TERMS_BY_ID["computer"]
    first = service.study_term("agent", "computer", term["correct_index"])
    assert first["correct"] is True
    assert first["xp_awarded"] == 20
    assert first["daily_bonus_awarded"] == 0
    assert first["daily_bonus_reached"] is False
    assert first["profile"]["daily_bonus"]["repeat_xp_limit"] == 50
    assert first["profile"]["daily_bonus"]["repeat_xp_earned_today"] == 0
    assert first["profile"]["daily_bonus"]["repeat_xp_remaining"] == 50

    xp_before_repeats = first["profile"]["xp"]
    repeat_rewards = []
    for _ in range(10):
        result = service.study_term("agent", "computer", term["correct_index"])
        assert result["correct"] is True
        repeat_rewards.append(result["xp_awarded"])
    assert repeat_rewards == [5] * 10
    capped = service.study_term("agent", "computer", term["correct_index"])
    assert capped["correct"] is True
    assert capped["xp_awarded"] == 0
    assert capped["daily_bonus_awarded"] == 0
    assert capped["daily_bonus_reached"] is True
    assert capped["daily_bonus_remaining"] == 0
    assert "Дневной бонус за повторение получен" in capped["message"]
    assert "Продолжай тренироваться" in capped["message"]
    assert capped["profile"]["xp"] == xp_before_repeats + 50
    # Материал и повторения сохраняются, даже когда бонус исчерпан.
    card = next(item for item in capped["profile"]["cards"] if item["term_id"] == "computer")
    assert card["review_count"] == 11
    assert card["status"] == "learning"
    assert capped["profile"]["daily_bonus"]["repeat_xp_earned_today"] == 50
    assert capped["profile"]["daily_bonus"]["repeat_xp_remaining"] == 0

    # Первое изучение нового термина по-прежнему даёт полную награду.
    keyboard = TERMS_BY_ID["keyboard"]
    new_term = service.study_term("agent", "keyboard", keyboard["correct_index"])
    assert new_term["correct"] is True
    assert new_term["xp_awarded"] == 20
    assert new_term["already_unlocked"] is False
    assert new_term["daily_bonus_reached"] is True


def test_daily_limit_persists_across_restart_and_resets_on_utc_day_change(tmp_path: Path) -> None:
    now = [1_700_000_000.0]  # 2023-11-14 UTC
    settings = Settings(
        database_path=str(tmp_path / "clock.sqlite3"),
        ai_provider="mock",
        cache_enabled=False,
        user_rate_limit_requests=0,
        academy_daily_repeat_xp_limit=50,
    )
    term = TERMS_BY_ID["computer"]
    service1 = AcademyService(
        Database(settings.database_path), settings=settings, clock=lambda: now[0]
    )
    service1.study_term("agent", "computer", term["correct_index"])
    for _ in range(10):
        service1.study_term("agent", "computer", term["correct_index"])
    assert service1.study_term("agent", "computer", term["correct_index"])["xp_awarded"] == 0

    # Перезапуск backend не сбрасывает дневной лимит.
    service2 = AcademyService(
        Database(settings.database_path), settings=settings, clock=lambda: now[0]
    )
    assert service2.get_profile("agent")["daily_bonus"]["repeat_xp_remaining"] == 0
    assert service2.study_term("agent", "computer", term["correct_index"])["xp_awarded"] == 0

    # Смена дня UTC открывает новый дневной бонус.
    now[0] += 24 * 3600
    next_day = service2.study_term("agent", "computer", term["correct_index"])
    assert next_day["xp_awarded"] == 5
    assert next_day["daily_bonus_reached"] is False
    assert next_day["profile"]["daily_bonus"]["repeat_xp_remaining"] == 45
    with sqlite3.connect(tmp_path / "clock.sqlite3") as con:
        rows = con.execute(
            "SELECT day, xp_awarded FROM academy_daily_rewards WHERE client_id='agent' ORDER BY day"
        ).fetchall()
    assert len(rows) == 2
    assert rows[0][1] == 50
    assert rows[1][1] == 5


def test_parallel_repeat_requests_never_exceed_daily_limit(tmp_path: Path) -> None:
    service, db = _service(tmp_path, limit=50)
    term = TERMS_BY_ID["computer"]
    first = service.study_term("agent", "computer", term["correct_index"])
    xp_before = first["profile"]["xp"]

    def repeat(_: int) -> dict:
        return service.study_term("agent", "computer", term["correct_index"])

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(repeat, range(24)))

    assert all(item["correct"] is True for item in results)
    assert sum(item["xp_awarded"] for item in results) == 50
    profile = service.get_profile("agent")
    assert profile["xp"] == xp_before + 50
    assert profile["daily_bonus"]["repeat_xp_earned_today"] == 50
    assert profile["daily_bonus"]["repeat_xp_remaining"] == 0
    card = next(item for item in profile["cards"] if item["term_id"] == "computer")
    assert card["review_count"] == 24
    with sqlite3.connect(tmp_path / "economy.sqlite3") as con:
        row = con.execute(
            "SELECT xp_awarded FROM academy_daily_rewards WHERE client_id='agent' AND reward_type='card_repeat'"
        ).fetchone()
    assert row[0] == 50


def test_daily_limits_are_isolated_per_profile(tmp_path: Path) -> None:
    service, _ = _service(tmp_path, limit=5)
    term = TERMS_BY_ID["computer"]
    service.study_term("alpha", "computer", term["correct_index"])
    service.study_term("beta", "computer", term["correct_index"])
    assert service.study_term("alpha", "computer", term["correct_index"])["xp_awarded"] == 5
    assert service.study_term("alpha", "computer", term["correct_index"])["xp_awarded"] == 0
    assert service.study_term("beta", "computer", term["correct_index"])["xp_awarded"] == 5
    assert service.get_profile("alpha")["daily_bonus"]["repeat_xp_remaining"] == 0
    assert service.get_profile("beta")["daily_bonus"]["repeat_xp_remaining"] == 0


def test_cap_does_not_block_lessons_missions_arena_or_pvp_rewards(tmp_path: Path) -> None:
    service, _ = _service(tmp_path, limit=50)
    term = TERMS_BY_ID["computer"]
    service.study_term("agent", "computer", term["correct_index"])
    for _ in range(10):
        service.study_term("agent", "computer", term["correct_index"])
    assert service.get_profile("agent")["daily_bonus"]["repeat_xp_remaining"] == 0

    lesson = MODULES[0]["lessons"][0]
    lesson_result = service.complete_lesson("agent", lesson["id"], lesson["correct_index"])
    assert lesson_result["correct"] is True
    assert lesson_result["xp_awarded"] >= lesson["xp_reward"]

    # Миссия с текстовым вводом (не зависит от индексов вариантов).
    mission_result = service.complete_mission("agent", "encryption-lab", text="кот")
    assert mission_result["correct"] is True
    assert mission_result["xp_awarded"] == 40

    pvp_result = service.record_pvp_result(
        "agent",
        match_id="cap-pvp-1",
        room_code="CAP111",
        opponent_id="other",
        opponent_nickname="Другой",
        difficulty="easy",
        score=100,
        opponent_score=0,
        correct=1,
        wrong=0,
        max_streak=1,
        won=True,
        draw=False,
    )
    assert pvp_result["xp_awarded"] > 0

    with service._db.transaction() as connection:  # noqa: SLF001 - проверка внутреннего lifecycle арены
        arena_result = service.apply_arena_result(
            connection,
            "agent",
            match_id="cap-arena-1",
            mode="word",
            difficulty="easy",
            score=600,
            bot_score=200,
            correct=6,
            wrong=0,
            max_streak=6,
        )
    assert arena_result["xp_awarded"] > 0
    assert arena_result["correct"] == 6
    # Лимит повторений при этом не изменился.
    assert service.get_profile("agent")["daily_bonus"]["repeat_xp_remaining"] == 0


def test_reset_progress_does_not_reset_daily_repeat_limit(tmp_path: Path) -> None:
    service, _ = _service(tmp_path, limit=5)
    term = TERMS_BY_ID["computer"]
    service.study_term("agent", "computer", term["correct_index"])
    assert service.study_term("agent", "computer", term["correct_index"])["xp_awarded"] == 5
    assert service.study_term("agent", "computer", term["correct_index"])["xp_awarded"] == 0

    reset = service.reset_progress("agent")
    assert reset["profile"]["xp"] == 0
    assert reset["profile"]["daily_bonus"]["repeat_xp_earned_today"] == 5
    assert reset["profile"]["daily_bonus"]["repeat_xp_remaining"] == 0
    # Первое изучение заново даёт обычную награду, повторный бонус остаётся исчерпан.
    again_first = service.study_term("agent", "computer", term["correct_index"])
    assert again_first["xp_awarded"] == 20
    again_repeat = service.study_term("agent", "computer", term["correct_index"])
    assert again_repeat["xp_awarded"] == 0


def test_migration_10_is_additive_and_preserves_existing_xp(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy-v9.sqlite3"
    con = sqlite3.connect(db_path)
    con.execute("PRAGMA foreign_keys = ON")
    for version in range(1, 10):
        for statement in MIGRATIONS[version]:
            con.execute(statement)
        con.execute(f"PRAGMA user_version = {version}")
    con.execute(
        """
        INSERT INTO academy_profiles
            (client_id, nickname, xp, created_at, updated_at, unlocked_level,
             onboarding_step, onboarding_completed, onboarding_completed_at, pvp_rating,
             onboarding_status, onboarding_training_passed)
        VALUES ('legacy', 'Ветеран', 123, 1, 1, 1, 10, 1, 123, 1000, 'completed', 1)
        """
    )
    con.commit()
    con.close()

    database = Database(str(db_path))
    service = AcademyService(
        database,
        settings=Settings(
            academy_daily_repeat_xp_limit=50,
            database_path=str(db_path),
            cache_enabled=False,
        ),
    )
    profile = service.get_profile("legacy")
    assert profile["xp"] == 123
    assert profile["daily_bonus"]["repeat_xp_limit"] == 50
    assert profile["daily_bonus"]["repeat_xp_earned_today"] == 0
    con = sqlite3.connect(db_path)
    assert con.execute("PRAGMA user_version").fetchone()[0] == 11
    assert con.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='academy_daily_rewards'"
    ).fetchone()[0] == 1
    assert con.execute("SELECT xp FROM academy_profiles WHERE client_id='legacy'").fetchone()[0] == 123
    con.close()


def test_academy_mutation_rate_limit_separate_from_reads_and_pvp_tickets(tmp_path: Path) -> None:
    settings = Settings(
        database_path=str(tmp_path / "rate.sqlite3"),
        ai_provider="mock",
        cache_enabled=False,
        user_rate_limit_requests=0,
        monitoring_scheduler_enabled=False,
        academy_mutation_rate_limit_requests=2,
        academy_mutation_rate_limit_window_seconds=60,
    )
    with TestClient(create_app(settings=settings)) as client:
        client.app.state.limits._clock = lambda: 1_000_000.0
        reg = client.post("/api/academy/agents", json={"client_id": "rate-agent"})
        assert reg.status_code == 200
        headers = {"X-Academy-Credential": reg.json()["credential"]}
        for index in range(2):
            response = client.post(
                "/api/academy/profile",
                json={"client_id": "rate-agent", "nickname": f"Агент {index}"},
                headers=headers,
            )
            assert response.status_code == 200
        limited = client.post(
            "/api/academy/profile",
            json={"client_id": "rate-agent", "nickname": "Стоп"},
            headers=headers,
        )
        assert limited.status_code == 429
        assert "Retry-After" in limited.headers
        assert "лимит" in limited.json()["detail"].lower()
        # Чтение и PvP ticket не расходуют/не блокируются Academy-лимитом.
        assert client.get("/api/academy/profile/rate-agent", headers=headers).status_code == 200
        assert client.get("/api/academy/content").status_code == 200
        ticket = client.post(
            "/api/academy/pvp/ticket",
            json={"client_id": "rate-agent"},
            headers=headers,
        )
        assert ticket.status_code == 200
        # Другой профиль имеет собственный счётчик.
        other = client.post("/api/academy/agents", json={"client_id": "rate-other"})
        other_headers = {"X-Academy-Credential": other.json()["credential"]}
        assert client.post(
            "/api/academy/profile",
            json={"client_id": "rate-other", "nickname": "Другой"},
            headers=other_headers,
        ).status_code == 200


def test_onboarding_and_bot_arena_remain_usable_with_default_academy_limit(tmp_path: Path) -> None:
    settings = Settings(
        database_path=str(tmp_path / "normal.sqlite3"),
        ai_provider="mock",
        cache_enabled=False,
        user_rate_limit_requests=0,
        monitoring_scheduler_enabled=False,
    )
    with TestClient(create_app(settings=settings)) as client:
        reg = client.post("/api/academy/agents", json={"client_id": "normal-agent"})
        headers = {"X-Academy-Credential": reg.json()["credential"]}
        for step in range(1, 8):
            response = client.post(
                "/api/academy/onboarding",
                json={"client_id": "normal-agent", "action": "progress", "step": step},
                headers=headers,
            )
            assert response.status_code == 200, response.text
        assert client.post(
            "/api/academy/onboarding",
            json={"client_id": "normal-agent", "action": "training", "answer": "косот"},
            headers=headers,
        ).status_code == 200
        for step in (8, 9):
            assert client.post(
                "/api/academy/onboarding",
                json={"client_id": "normal-agent", "action": "progress", "step": step},
                headers=headers,
            ).status_code == 200
        match = client.post(
            "/api/academy/arena/matches",
            json={"client_id": "normal-agent", "mode": "word", "difficulty": "easy"},
            headers=headers,
        )
        assert match.status_code == 200
        match_id = match.json()["match_id"]
        for _ in range(6):
            state = client.get(
                f"/api/academy/arena/matches/{match_id}?client_id=normal-agent", headers=headers
            ).json()
            if state["phase"] == "feedback":
                assert client.post(
                    f"/api/academy/arena/matches/{match_id}/next",
                    json={"client_id": "normal-agent"},
                    headers=headers,
                ).status_code == 200
            else:
                question = state["question"]
                assert question is not None
                answer = (
                    question["options"][0]["id"]
                    if question["answerKind"] == "choice"
                    else "кот"
                )
                assert client.post(
                    f"/api/academy/arena/matches/{match_id}/answer",
                    json={
                        "client_id": "normal-agent",
                        "round_index": state["round_index"],
                        "answer": answer,
                    },
                    headers=headers,
                ).status_code == 200
        assert client.post(
            "/api/academy/arena/matches",
            json={"client_id": "normal-agent", "mode": "word", "difficulty": "easy"},
            headers=headers,
        ).status_code == 200
