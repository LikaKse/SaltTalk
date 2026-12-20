"""D-06 / D-07: серверный жизненный цикл онбординга и награды."""

from __future__ import annotations

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi.testclient import TestClient

from app.academy.bot_arena import BotArenaEngine
from app.academy.content import TERMS_BY_ID
from app.academy.options import option_identity
from app.academy.service import AcademyService
from app.config import Settings
from app.main import create_app
from app.storage import Database
from app.storage.database import MIGRATIONS


def _client(tmp_path: Path, name: str = "onboarding.sqlite3") -> tuple[TestClient, Path]:
    db_path = tmp_path / name
    settings = Settings(
        database_path=str(db_path),
        ai_provider="mock",
        openai_api_key=None,
        cache_enabled=False,
        user_rate_limit_requests=0,
        monitoring_scheduler_enabled=False,
    )
    return TestClient(create_app(settings=settings)), db_path


def _register(client: TestClient, client_id: str) -> dict[str, str]:
    response = client.post("/api/academy/agents", json={"client_id": client_id})
    assert response.status_code == 200, response.text
    return {"X-Academy-Credential": response.json()["credential"]}


def _post(client: TestClient, client_id: str, headers: dict[str, str], **payload):
    return client.post(
        "/api/academy/onboarding",
        json={"client_id": client_id, **payload},
        headers=headers,
    )


def _finish_bot_match(
    client: TestClient,
    client_id: str,
    headers: dict[str, str],
    *,
    trial: bool = False,
    correct: bool = False,
) -> dict:
    from app.salt import decode_salty, encode_salty

    response = client.post(
        "/api/academy/arena/matches",
        json={
            "client_id": client_id,
            "mode": "mixed",
            "difficulty": "easy",
            "trial": trial,
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text
    state = response.json()
    while state["status"] == "active":
        if state["phase"] == "answering":
            question = state["question"]
            if correct and question["answerKind"] == "choice":
                expected = encode_salty(question["prompt"])
                answer = next(o["id"] for o in question["options"] if o["text"] == expected)
            elif correct:
                answer = decode_salty(question["prompt"])
            else:
                answer = "неверно"
            response = client.post(
                f"/api/academy/arena/matches/{state['match_id']}/answer",
                json={
                    "client_id": client_id,
                    "round_index": state["round_index"],
                    "answer": answer,
                },
                headers=headers,
            )
        else:
            response = client.post(
                f"/api/academy/arena/matches/{state['match_id']}/next",
                json={"client_id": client_id},
                headers=headers,
            )
        assert response.status_code == 200, response.text
        state = response.json()
    return state


def _service_finish_trial(service: AcademyService, db: Database, client_id: str) -> dict:
    engine = BotArenaEngine(db, service)
    state = engine.create_match(client_id, "mixed", "easy", trial=True)
    while state["status"] == "active":
        if state["phase"] == "answering":
            state = engine.answer(state["match_id"], client_id, state["round_index"], "неверно")
        else:
            state = engine.next_round(state["match_id"], client_id)
    return state


def test_skip_fake_complete_training_gate_and_single_reward(tmp_path: Path) -> None:
    client, _ = _client(tmp_path)
    with client:
        headers = _register(client, "onboard-agent")
        initial = client.get("/api/academy/profile/onboard-agent", headers=headers).json()
        assert initial["onboarding"] == {
            "status": "not_started",
            "completed": False,
            "skipped": False,
            "step": 0,
            "training_passed": False,
            "trial_completed": False,
        }
        assert initial["xp"] == 0
        assert not any(item["unlocked"] for item in initial["achievements"])

        # Нельзя завершить обучение без обязательных шагов и тренировки.
        fake_complete = _post(client, "onboard-agent", headers, action="complete")
        assert fake_complete.status_code == 409
        # Нельзя подделать completed=true: поле запрещено схемой.
        legacy_payload = client.post(
            "/api/academy/onboarding",
            json={"client_id": "onboard-agent", "step": 10, "completed": True},
            headers=headers,
        )
        assert legacy_payload.status_code == 422
        profile = client.get("/api/academy/profile/onboard-agent", headers=headers).json()
        assert profile["xp"] == 0
        assert profile["onboarding"]["status"] == "not_started"

        # Пропуск не даёт XP и достижение, но меняет статус.
        skipped = _post(client, "onboard-agent", headers, action="skip")
        assert skipped.status_code == 200
        assert skipped.json()["profile"]["onboarding"]["status"] == "skipped"
        assert skipped.json()["profile"]["onboarding"]["skipped"] is True
        assert skipped.json()["profile"]["onboarding"]["completed"] is False
        assert skipped.json()["new_achievements"] == []
        assert skipped.json()["achievement_xp"] == 0
        profile = skipped.json()["profile"]
        assert profile["xp"] == 0
        assert not any(item["unlocked"] for item in profile["achievements"])
        assert all(item["kind"] != "onboarding" for item in profile["history"])
        # После пропуска завершение всё ещё недоступно.
        assert _post(client, "onboard-agent", headers, action="complete").status_code == 409

        # Перезапуск после пропуска возможен через действие progress (HowTo).
        resumed = _post(client, "onboard-agent", headers, action="progress", step=1)
        assert resumed.status_code == 200
        assert resumed.json()["profile"]["onboarding"]["status"] == "in_progress"
        assert resumed.json()["profile"]["onboarding"]["step"] == 1
        # Пропуск во время повторного прохождения снова останавливает автопоказ.
        assert _post(client, "onboard-agent", headers, action="skip").json()["profile"]["onboarding"]["status"] == "skipped"
        assert _post(client, "onboard-agent", headers, action="progress", step=1).json()["profile"]["onboarding"]["step"] == 1

        # Нельзя перепрыгивать шаги.
        assert _post(client, "onboard-agent", headers, action="progress", step=3).status_code == 409
        for step in range(2, 8):
            advanced = _post(client, "onboard-agent", headers, action="progress", step=step)
            assert advanced.status_code == 200, advanced.text
            assert advanced.json()["profile"]["onboarding"]["step"] == step
        # Шаг 8 закрыт до подтверждённой сервером тренировочной задачи.
        blocked = _post(client, "onboard-agent", headers, action="progress", step=8)
        assert blocked.status_code == 409

        # D-07: неверный ответ проверяется backend и не засчитывается.
        wrong = _post(client, "onboard-agent", headers, action="training", answer="кот")
        assert wrong.status_code == 200
        wrong_body = wrong.json()
        assert wrong_body["correct"] is False
        assert "гласной" in wrong_body["explanation"]
        assert "с" in wrong_body["explanation"]
        assert wrong_body["profile"]["onboarding"]["training_passed"] is False
        assert wrong_body["profile"]["xp"] == 0
        assert _post(client, "onboard-agent", headers, action="progress", step=8).status_code == 409

        # Повторная попытка с верным ответом (нормализация регистра/пробелов).
        correct = _post(client, "onboard-agent", headers, action="training", answer="  КосОт ")
        assert correct.status_code == 200
        assert correct.json()["correct"] is True
        assert correct.json()["profile"]["onboarding"]["training_passed"] is True
        assert correct.json()["profile"]["onboarding"]["status"] == "in_progress"
        assert correct.json()["new_achievements"] == []
        assert _post(client, "onboard-agent", headers, action="progress", step=8).status_code == 200
        last_step = _post(client, "onboard-agent", headers, action="progress", step=9)
        assert last_step.status_code == 200
        assert last_step.json()["profile"]["onboarding"]["step"] == 9

        # AUD-08: без завершения пробного матча шага 9 complete отклоняется.
        no_trial = _post(client, "onboard-agent", headers, action="complete")
        assert no_trial.status_code == 409
        assert "пробный матч" in no_trial.json()["detail"].lower()
        assert client.get("/api/academy/profile/onboard-agent", headers=headers).json()["xp"] == 0

        # Обычный (не trial) матч не закрывает пробный матч онбординга.
        normal_match = _finish_bot_match(client, "onboard-agent", headers, trial=False, correct=False)
        assert normal_match["trial"] is False
        assert _post(client, "onboard-agent", headers, action="complete").status_code == 409
        assert client.get("/api/academy/profile/onboard-agent", headers=headers).json()["onboarding"]["trial_completed"] is False

        # Проигранный пробный матч всё равно засчитывается: победа не обязательна.
        trial_match = _finish_bot_match(client, "onboard-agent", headers, trial=True, correct=False)
        assert trial_match["status"] == "finished"
        assert trial_match["trial"] is True
        assert trial_match["result"]["won"] is False
        profile_after_trial = client.get("/api/academy/profile/onboard-agent", headers=headers).json()
        assert profile_after_trial["onboarding"]["trial_completed"] is True
        xp_before_complete = profile_after_trial["xp"]
        assert xp_before_complete == (
            normal_match["result"]["xp_awarded"] + trial_match["result"]["xp_awarded"]
        )

        # Полное завершение: 15 XP и достижение ровно один раз.
        completed = _post(client, "onboard-agent", headers, action="complete")
        assert completed.status_code == 200
        body = completed.json()
        assert body["completed"] is True
        assert body["step"] == 10
        assert body["profile"]["onboarding"]["status"] == "completed"
        assert body["profile"]["onboarding"]["completed"] is True
        assert body["profile"]["onboarding"]["trial_completed"] is True
        assert body["profile"]["xp"] == xp_before_complete + 15
        assert body["achievement_xp"] == 15
        assert [item["id"] for item in body["new_achievements"]] == ["first-agent"]
        first_agent = next(a for a in body["profile"]["achievements"] if a["id"] == "first-agent")
        assert first_agent["unlocked"] is True
        onboarding_history = [item for item in body["profile"]["history"] if item["kind"] == "onboarding"]
        assert len(onboarding_history) == 1

        # Повторное завершение, прогресс и тренировка после completed не дублируют награду.
        for action, kwargs in (
            ("complete", {}),
            ("progress", {"step": 9}),
            ("training", {"answer": "косот"}),
            ("skip", {}),
        ):
            repeat = _post(client, "onboard-agent", headers, action=action, **kwargs)
            assert repeat.status_code == 200, repeat.text
            assert repeat.json()["new_achievements"] == []
            assert repeat.json()["achievement_xp"] == 0
        after = client.get("/api/academy/profile/onboard-agent", headers=headers).json()
        assert after["xp"] == xp_before_complete + 15
        assert after["onboarding"]["status"] == "completed"
        assert after["onboarding"]["step"] == 10
        assert len([item for item in after["history"] if item["kind"] == "onboarding"]) == 1

        # Обычный прогресс (карточки, никнейм) сохраняется при повторном прохождении.
        assert client.post(
            "/api/academy/profile",
            json={"client_id": "onboard-agent", "nickname": "Выпускник"},
            headers=headers,
        ).status_code == 200
        term = TERMS_BY_ID["computer"]
        correct_option_id = option_identity(
            "term:computer", term["correct_index"], term["options"][term["correct_index"]]
        )
        studied = client.post(
            "/api/academy/terms/computer/study",
            json={"client_id": "onboard-agent", "option_id": correct_option_id},
            headers=headers,
        )
        assert studied.status_code == 200
        xp_before_replay = studied.json()["profile"]["xp"]
        replay_complete = _post(client, "onboard-agent", headers, action="complete")
        assert replay_complete.json()["profile"]["xp"] == xp_before_replay
        assert replay_complete.json()["profile"]["nickname"] == "Выпускник"
        assert replay_complete.json()["profile"]["stats"]["cards_unlocked"] == 1


def test_parallel_completion_awards_once(tmp_path: Path) -> None:
    db = Database(str(tmp_path / "race.sqlite3"))
    service = AcademyService(db)
    service.create_agent("race-agent")
    for step in range(1, 8):
        service.update_onboarding("race-agent", "progress", step=step)
    assert service.update_onboarding("race-agent", "training", answer="косот")["correct"] is True
    service.update_onboarding("race-agent", "progress", step=8)
    service.update_onboarding("race-agent", "progress", step=9)
    trial_result = _service_finish_trial(service, db, "race-agent")
    xp_before_complete = service.get_profile("race-agent")["xp"]
    assert trial_result["result"]["won"] is False

    def finish(_: int) -> dict:
        return service.update_onboarding("race-agent", "complete")

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(finish, range(2)))

    assert all(result["completed"] is True for result in results)
    assert sum(result["achievement_xp"] for result in results) == 15
    assert sum(1 for result in results if result["new_achievements"]) == 1
    profile = service.get_profile("race-agent")
    assert profile["xp"] == xp_before_complete + 15
    assert profile["onboarding"]["status"] == "completed"
    assert profile["onboarding"]["trial_completed"] is True

    con = sqlite3.connect(tmp_path / "race.sqlite3")
    assert con.execute(
        "SELECT COUNT(*) FROM academy_achievements WHERE client_id = 'race-agent' AND achievement_id = 'first-agent'"
    ).fetchone()[0] == 1
    assert con.execute(
        "SELECT COUNT(*) FROM academy_history WHERE client_id = 'race-agent' AND kind = 'onboarding'"
    ).fetchone()[0] == 1
    con.close()


def test_migration_9_backfills_states_and_preserves_historical_rewards(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy-v8.sqlite3"
    con = sqlite3.connect(db_path)
    con.execute("PRAGMA foreign_keys = ON")
    for version in range(1, 9):
        for statement in MIGRATIONS[version]:
            con.execute(statement)
        con.execute(f"PRAGMA user_version = {version}")
    con.execute(
        """
        INSERT INTO academy_profiles
            (client_id, nickname, xp, created_at, updated_at, unlocked_level,
             onboarding_step, onboarding_completed, onboarding_completed_at, pvp_rating)
        VALUES ('legacy-done', 'Ветеран', 60, 1, 1, 2, 10, 1, 123, 1000)
        """
    )
    con.execute(
        """
        INSERT INTO academy_profiles
            (client_id, nickname, xp, created_at, updated_at, unlocked_level,
             onboarding_step, onboarding_completed, onboarding_completed_at, pvp_rating)
        VALUES ('legacy-progress', 'В пути', 20, 1, 1, 1, 4, 0, NULL, 1000)
        """
    )
    con.execute(
        """
        INSERT INTO academy_profiles
            (client_id, nickname, xp, created_at, updated_at, unlocked_level,
             onboarding_step, onboarding_completed, onboarding_completed_at, pvp_rating)
        VALUES ('legacy-new', 'Новый', 0, 1, 1, 1, 0, 0, NULL, 1000)
        """
    )
    con.execute(
        "INSERT INTO academy_achievements (client_id, achievement_id, unlocked_at) VALUES ('legacy-done', 'first-agent', 123)"
    )
    con.execute(
        """
        INSERT INTO academy_history (id, client_id, kind, title, xp_delta, details_json, created_at)
        VALUES ('old-history', 'legacy-done', 'achievement', 'Достижение: Первые шаги агента', 15, NULL, 123)
        """
    )
    con.commit()
    con.close()

    db = Database(str(db_path))
    with db.transaction():
        pass
    con = sqlite3.connect(db_path)
    assert con.execute("PRAGMA user_version").fetchone()[0] == 11
    rows = {
        row[0]: row[1:]
        for row in con.execute(
            "SELECT client_id, onboarding_status, onboarding_training_passed, xp, nickname FROM academy_profiles"
        )
    }
    assert rows["legacy-done"] == ("completed", 1, 60, "Ветеран")
    assert rows["legacy-progress"] == ("in_progress", 0, 20, "В пути")
    assert rows["legacy-new"] == ("not_started", 0, 0, "Новый")
    trial_rows = {
        row[0]: row[1:]
        for row in con.execute(
            "SELECT client_id, onboarding_trial_completed, onboarding_trial_match_id FROM academy_profiles"
        )
    }
    # AUD-08: исторические завершённые онбординги не аннулируются.
    assert trial_rows["legacy-done"] == (1, None)
    assert trial_rows["legacy-progress"] == (0, None)
    assert trial_rows["legacy-new"] == (0, None)
    assert con.execute("SELECT COUNT(*) FROM academy_credentials").fetchone()[0] == 0
    assert con.execute(
        "SELECT COUNT(*) FROM academy_achievements WHERE client_id = 'legacy-done' AND achievement_id = 'first-agent'"
    ).fetchone()[0] == 1
    assert con.execute("SELECT COUNT(*) FROM academy_history WHERE id = 'old-history'").fetchone()[0] == 1
    con.close()

    service = AcademyService(db)
    done = service.get_profile("legacy-done")
    assert done["onboarding"]["status"] == "completed"
    assert done["onboarding"]["training_passed"] is True
    assert done["onboarding"]["trial_completed"] is True
    assert done["xp"] == 60
    assert next(a for a in done["achievements"] if a["id"] == "first-agent")["unlocked"] is True

    # Повторный complete не отнимает и не дублирует исторические награды.
    repeat = service.update_onboarding("legacy-done", "complete")
    assert repeat["new_achievements"] == []
    assert repeat["achievement_xp"] == 0
    assert service.get_profile("legacy-done")["xp"] == 60
    # Старый незавершённый профиль продолжает с сохранённого шага.
    resumed = service.update_onboarding("legacy-progress", "progress", step=5)
    assert resumed["profile"]["onboarding"]["step"] == 5
    assert resumed["profile"]["xp"] == 20


def test_onboarding_trial_gates_spoofing_resume_restart_and_reset(tmp_path: Path) -> None:
    client, _ = _client(tmp_path, "trial-gate.sqlite3")
    with client:
        headers_a = _register(client, "trial-owner-a")
        headers_b = _register(client, "trial-owner-b")
        for client_id, headers in (("trial-owner-a", headers_a), ("trial-owner-b", headers_b)):
            for step in range(1, 8):
                assert _post(client, client_id, headers, action="progress", step=step).status_code == 200
            odd = client.get("/api/academy/content").json()["onboarding_training"]["options"]
            wrong_id = next(
                option["id"] for option in odd if option["text"] != "косот"
            )
            correct_id = next(option["id"] for option in odd if option["text"] == "косот")
            assert _post(client, client_id, headers, action="training", option_id=wrong_id).json()["correct"] is False
            assert _post(client, client_id, headers, action="training", option_id=correct_id).json()["correct"] is True
            assert _post(client, client_id, headers, action="progress", step=8).status_code == 200
            assert _post(client, client_id, headers, action="progress", step=9).status_code == 200

        # Чужой пробный матч нельзя использовать: A завершает trial, B всё ещё не может complete.
        state_a = client.post(
            "/api/academy/arena/matches",
            json={"client_id": "trial-owner-a", "mode": "word", "difficulty": "easy", "trial": True},
            headers=headers_a,
        ).json()
        assert state_a["trial"] is True
        # Выход из матча и продолжение: сервер помнит активный матч.
        first_round = client.post(
            f"/api/academy/arena/matches/{state_a['match_id']}/answer",
            json={"client_id": "trial-owner-a", "round_index": 0, "answer": "неверно"},
            headers=headers_a,
        )
        assert first_round.status_code == 200
        resumed = client.get(
            f"/api/academy/arena/matches/{state_a['match_id']}?client_id=trial-owner-a",
            headers=headers_a,
        )
        assert resumed.status_code == 200
        assert resumed.json()["phase"] == "feedback"
        # B не может завершить матч A.
        foreign = client.post(
            f"/api/academy/arena/matches/{state_a['match_id']}/next",
            json={"client_id": "trial-owner-b"},
            headers=headers_b,
        )
        assert foreign.status_code == 404
        # Повторный запуск trial создаёт новый матч и позволяет завершить старый/новый.
        restarted = client.post(
            "/api/academy/arena/matches",
            json={"client_id": "trial-owner-a", "mode": "mixed", "difficulty": "easy", "trial": True},
            headers=headers_a,
        )
        assert restarted.status_code == 200
        assert restarted.json()["match_id"] != state_a["match_id"]
        finished_a = _finish_bot_match(client, "trial-owner-a", headers_a, trial=True, correct=False)
        assert finished_a["status"] == "finished"
        assert _post(client, "trial-owner-a", headers_a, action="complete").status_code == 200
        # B свой trial ещё не завершал — complete запрещён.
        blocked_b = _post(client, "trial-owner-b", headers_b, action="complete")
        assert blocked_b.status_code == 409

        # Подмена match_id в БД чужим завершённым матчем не обходит проверку профиля.
        db_path = tmp_path / "trial-gate.sqlite3"
        con = sqlite3.connect(db_path)
        trial_id_a = con.execute(
            "SELECT onboarding_trial_match_id FROM academy_profiles WHERE client_id = 'trial-owner-a'"
        ).fetchone()[0]
        assert trial_id_a == finished_a["match_id"]
        con.execute(
            "UPDATE academy_profiles SET onboarding_trial_completed = 1, onboarding_trial_match_id = ? "
            "WHERE client_id = 'trial-owner-b'",
            (trial_id_a,),
        )
        con.commit()
        con.close()
        assert _post(client, "trial-owner-b", headers_b, action="complete").status_code == 409

        # Reset очищает trial-состояние вместе с онбордингом.
        reset = client.post("/api/academy/reset", json={"client_id": "trial-owner-a"}, headers=headers_a)
        assert reset.status_code == 200
        assert reset.json()["profile"]["onboarding"]["trial_completed"] is False
        assert reset.json()["profile"]["onboarding"]["status"] == "not_started"
