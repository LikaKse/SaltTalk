"""Тесты SaltTalk: Secret Network Academy."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from app.academy.content import ACHIEVEMENTS, LEVEL_CHECKS_BY_LEVEL, MODULES, RANKS, TERMS, TERMS_BY_ID
from app.academy.options import option_identity
from app.academy.service import AcademyService
from app.config import Settings
from app.main import create_app
from app.salt import decode_salty, encode_salty
from app.storage import Database


REQUIRED_TERMS = [
    "Exploit", "Payload", "Root", "Shell", "Terminal", "Brute Force", "Phishing",
    "Firewall", "Encryption", "Zero-Day", "Vulnerability", "Backdoor", "Malware",
    "Ransomware", "Hash", "Token", "Authentication", "Authorization", "Proxy",
    "Packet", "Port", "DNS", "IP Address", "SQL Injection", "XSS", "API",
    "Backend", "Frontend", "Git", "Docker", "Kubernetes", "Pod",
]


def _service(tmp_path: Path) -> tuple[AcademyService, Database]:
    db = Database(str(tmp_path / "academy.sqlite3"))
    return AcademyService(db), db


def test_dictionary_has_all_required_terms_with_full_fields() -> None:
    names = {term["term"] for term in TERMS}
    assert set(REQUIRED_TERMS) <= names
    for term in TERMS:
        for field in (
            "id", "term", "translation", "explanation", "example",
            "category", "difficulty", "question", "options", "correct_index",
        ):
            assert field in term
        assert term["translation"]
        assert len(term["explanation"]) > 20
        assert len(term["example"]) > 20
        assert len(term["options"]) == 4
        assert 0 <= term["correct_index"] < 4
        assert "abbreviation" in term


def test_academy_modules_ranks_and_achievements() -> None:
    assert len(MODULES) == 8
    for module in MODULES:
        assert module["lessons"]
        for lesson in module["lessons"]:
            assert lesson["explanation"]
            assert lesson["examples"]
            assert lesson["related_terms"]
            assert all(term_id in TERMS_BY_ID for term_id in lesson["related_terms"])
            assert all(term_id in TERMS_BY_ID for term_id in lesson["card_rewards"])
            assert len(lesson["options"]) == 4
    assert [rank["title"] for rank in RANKS] == [
        "Новичок сети", "Code Explorer", "Cyber Defender",
        "Security Analyst", "Elite Guardian",
    ]
    assert len(ACHIEVEMENTS) >= 4


def test_profile_persists_nickname_cards_and_rewards(tmp_path: Path) -> None:
    service, db = _service(tmp_path)
    profile = service.get_profile("client-1")
    assert profile["nickname"] == "1337"
    assert profile["rank"]["title"] == "Новичок сети"
    assert profile["xp"] == 0
    assert profile["cards"] == []

    service.update_nickname("client-1", "Агент Соль")
    term = TERMS_BY_ID["computer"]
    first = service.study_term("client-1", "computer", term["correct_index"])
    assert first["correct"] is True
    assert first["already_unlocked"] is False
    assert first["xp_awarded"] == 20
    assert first["profile"]["nickname"] == "Агент Соль"
    assert [card["term_id"] for card in first["profile"]["cards"]] == ["computer"]
    # Достижение за первую карточку начисляет ещё 15 XP.
    assert first["achievement_xp"] == 15
    assert first["profile"]["xp"] == 35

    # Повторное получение карточки не дублирует её, но даёт бонус XP.
    repeat = service.study_term("client-1", "computer", term["correct_index"])
    assert repeat["already_unlocked"] is True
    assert repeat["xp_awarded"] == 5
    assert len(repeat["profile"]["cards"]) == 1
    assert repeat["profile"]["xp"] == 40

    # Неверный ответ не открывает карточку и не начисляет XP.
    payload = TERMS_BY_ID["keyboard"]
    wrong_index = (payload["correct_index"] + 1) % 4
    wrong = service.study_term("client-1", "keyboard", wrong_index)
    assert wrong["correct"] is False
    assert wrong["xp_awarded"] == 0

    mastered = service.set_card_status("client-1", "computer", "mastered")
    assert mastered["profile"]["cards"][0]["status"] == "mastered"
    assert mastered["profile"]["stats"]["cards_mastered"] == 1

    # Пересоздаём сервис на той же БД — прогресс сохраняется.
    reopened = AcademyService(Database(str(tmp_path / "academy.sqlite3")))
    persisted = reopened.get_profile("client-1")
    assert persisted["nickname"] == "Агент Соль"
    assert persisted["stats"]["cards_unlocked"] == 1
    assert persisted["stats"]["cards_mastered"] == 1


def test_lesson_rewards_cards_and_rank_up(tmp_path: Path) -> None:
    service, _ = _service(tmp_path)
    lesson_id = MODULES[0]["lessons"][0]["id"]
    correct_index = MODULES[0]["lessons"][0]["correct_index"]
    result = service.complete_lesson("client-2", lesson_id, correct_index)
    assert result["correct"] is True
    assert result["first_completion"] is True
    assert result["xp_awarded"] == 40
    assert set(result["unlocked_cards"]) == {"computer", "file", "program"}
    assert result["profile"]["stats"]["lessons_completed"] == 1
    # Повторное прохождение не дублирует карточки, но даёт бонус.
    repeat = service.complete_lesson("client-2", lesson_id, correct_index)
    assert repeat["first_completion"] is False
    assert repeat["xp_awarded"] == 5
    assert repeat["profile"]["stats"]["cards_unlocked"] == 3

    # Открываем ещё две базовые карточки, чтобы получить ранг Code Explorer.
    for term_id in ["keyboard", "mouse"]:
        term = TERMS_BY_ID[term_id]
        service.study_term("client-2", term_id, term["correct_index"])
    profile = service.get_profile("client-2")
    assert profile["stats"]["cards_unlocked"] >= 5
    assert profile["rank"]["title"] == "Code Explorer"


def test_http_academy_flow_and_validation(tmp_path: Path) -> None:
    settings = Settings(database_path=str(tmp_path / "api.sqlite3"))
    app = create_app(settings=settings)
    client = TestClient(app)

    content = client.get("/api/academy/content")
    assert content.status_code == 200
    data = content.json()
    assert len(data["terms"]) == len(TERMS) == 52
    assert "correct_index" not in data["terms"][0]
    assert "correct_index" not in data["modules"][0]["lessons"][0]

    registered = client.post("/api/academy/agents", json={"client_id": "test-client"})
    assert registered.status_code == 200
    credential = registered.json()["credential"]
    headers = {"X-Academy-Credential": credential}

    profile = client.get("/api/academy/profile/test-client", headers=headers)
    assert profile.status_code == 200
    assert profile.json()["nickname"] == "1337"

    updated = client.post(
        "/api/academy/profile",
        headers=headers,
        json={"client_id": "test-client", "nickname": "Новичок 1337"},
    )
    assert updated.status_code == 200
    assert updated.json()["profile"]["nickname"] == "Новичок 1337"

    correct = TERMS_BY_ID["computer"]["correct_index"]
    computer_content = next(item for item in data["terms"] if item["id"] == "computer")
    correct_option_id = next(
        option["id"]
        for option in computer_content["options"]
        if option["text"] == TERMS_BY_ID["computer"]["options"][correct]
    )
    answer = client.post(
        "/api/academy/terms/computer/study",
        headers=headers,
        json={"client_id": "test-client", "option_id": correct_option_id},
    )
    assert answer.status_code == 200
    assert answer.json()["correct"] is True
    assert answer.json()["profile"]["stats"]["cards_unlocked"] == 1

    status = client.post(
        "/api/academy/terms/computer/status",
        headers=headers,
        json={"client_id": "test-client", "status": "mastered"},
    )
    assert status.status_code == 200
    assert status.json()["profile"]["stats"]["cards_mastered"] == 1

    missing = client.post(
        "/api/academy/terms/unknown/study",
        headers=headers,
        json={"client_id": "test-client", "option_id": "opt-any"},
    )
    assert missing.status_code == 404
    bad = client.post(
        "/api/academy/terms/computer/study",
        headers=headers,
        json={"client_id": "test-client", "option_id": "opt-unknown"},
    )
    assert bad.status_code == 422

    # Старые эндпоинты перевода живы.
    translated = client.post("/api/translate", json={"text": "мама"})
    assert translated.status_code == 200
    assert translated.json()["translated"] == "масамаса"


def test_arena_rewards_depend_on_difficulty_and_are_idempotent(tmp_path: Path) -> None:
    settings = Settings(
        database_path=str(tmp_path / "arena.sqlite3"),
        ai_provider="mock",
        openai_api_key=None,
        cache_enabled=False,
        user_rate_limit_requests=0,
        monitoring_scheduler_enabled=False,
    )
    app = create_app(settings=settings)
    with TestClient(app) as client:
        registered = client.post("/api/academy/agents", json={"client_id": "arena-client"})
        assert registered.status_code == 200
        client.headers.update({"X-Academy-Credential": registered.json()["credential"]})
        for level in (2, 3, 4):
            check = LEVEL_CHECKS_BY_LEVEL[level]
            check_option_id = option_identity(
                f"level:{level}",
                check["correct_index"],
                check["options"][check["correct_index"]],
            )
            unlock = client.post(
                f"/api/academy/levels/{level}/test",
                json={"client_id": "arena-client", "option_id": check_option_id},
            )
            assert unlock.status_code == 200

        def play(mode: str, difficulty: str, correct: bool = True) -> dict:
            created = client.post(
                "/api/academy/arena/matches",
                json={"client_id": "arena-client", "mode": mode, "difficulty": difficulty},
            )
            assert created.status_code == 200
            state = created.json()
            match_id = state["match_id"]
            for round_index in range(6):
                assert state["question"] is not None
                assert "correctOptionId" not in state["question"]
                assert "correctAnswer" not in state["question"]
                question = state["question"]
                if question["answerKind"] == "choice":
                    expected = encode_salty(question["prompt"])
                    correct_id = next(o["id"] for o in question["options"] if o["text"] == expected)
                    answer = correct_id if correct else next(o["id"] for o in question["options"] if o["id"] != correct_id)
                else:
                    expected = decode_salty(question["prompt"])
                    answer = expected if correct else expected + "неверно"
                response = client.post(
                    f"/api/academy/arena/matches/{match_id}/answer",
                    json={"client_id": "arena-client", "round_index": round_index, "answer": answer},
                )
                assert response.status_code == 200
                state = response.json()
                assert state["phase"] == "feedback"
                assert state["last_round"] is not None
                nxt = client.post(
                    f"/api/academy/arena/matches/{match_id}/next",
                    json={"client_id": "arena-client"},
                )
                assert nxt.status_code == 200
                state = nxt.json()
            assert state["status"] == "finished"
            return state

        easy = play("word", "easy")["result"]
        assert easy["duplicate"] is False
        assert easy["won"] is True
        assert easy["xp_awarded"] > 0
        assert len(easy["cards_unlocked"]) == 1
        xp_after_first = easy["profile"]["xp"]
        cards_after_first = easy["profile"]["stats"]["cards_unlocked"]
        assert easy["profile"]["stats"]["arena_matches"] == 1
        assert easy["profile"]["stats"]["arena_wins"] == 1
        assert len(easy["profile"]["arena"]["recent"]) == 1

        # Повторный next по завершённому матчу не начисляет награды ещё раз.
        replay = client.post(
            f"/api/academy/arena/matches/{easy['match_id']}/next",
            json={"client_id": "arena-client"},
        )
        assert replay.status_code == 200
        assert replay.json()["result"]["match_id"] == easy["match_id"]
        profile_now = client.get("/api/academy/profile/arena-client").json()
        assert profile_now["xp"] == xp_after_first
        assert profile_now["stats"]["cards_unlocked"] == cards_after_first
        assert profile_now["stats"]["arena_matches"] == 1

        hard = play("mixed", "hard")["result"]
        assert hard["xp_awarded"] > easy["xp_awarded"]
        assert len(hard["cards_unlocked"]) == 2
        assert hard["profile"]["stats"]["arena_matches"] == 2
        assert hard["profile"]["stats"]["arena_wins"] == 2

        loss = play("code", "normal", correct=False)["result"]
        assert loss["won"] is False
        assert loss["cards_unlocked"] == []
        assert loss["profile"]["stats"]["arena_losses"] == 1


def test_missions_review_and_reset(tmp_path: Path) -> None:
    service, _ = _service(tmp_path)
    for level in (2, 3, 4):
        service.submit_level_check("mission-client", level, 0)
    content = service.get_content()
    assert len(content["missions"]) == 6
    for mission in content["missions"]:
        assert mission["story"] and mission["goal"] and mission["theory"]
        assert "correct_index" not in mission["task"]
        assert "correct_indices" not in mission["task"]
        assert "accepted_answers" not in mission["task"]

    phishing = next(m for m in content["missions"] if m["id"] == "phishing-detective")
    assert phishing["task"]["kind"] == "multi_select"
    wrong = service.complete_mission(
        "mission-client", "phishing-detective", selected_indices=[1],
    )
    assert wrong["correct"] is False
    assert wrong["xp_awarded"] == 0
    assert "фишинг" in wrong["explanation"].lower() or "подозр" in wrong["explanation"].lower()

    ok = service.complete_mission(
        "mission-client", "phishing-detective", selected_indices=[0, 2, 3],
    )
    assert ok["correct"] is True
    assert ok["first_completion"] is True
    assert ok["xp_awarded"] == 50
    assert "phishing" in ok["unlocked_cards"]
    assert ok["profile"]["stats"]["missions_completed"] == 1

    repeat = service.complete_mission(
        "mission-client", "phishing-detective", selected_indices=[0, 2, 3],
    )
    assert repeat["first_completion"] is False
    assert repeat["xp_awarded"] == 5

    encryption = service.complete_mission(
        "mission-client", "encryption-lab", text="кот",
    )
    assert encryption["correct"] is True
    network = service.complete_mission(
        "mission-client", "network-detective", selected_indices=[0, 1, 3],
    )
    assert network["correct"] is True

    review = service.get_review("mission-client")
    assert review["error_terms"] == []
    assert "phishing" not in review["recommended_terms"]
    assert review["next_mission"]["id"] == "password-defender"
    assert review["next_lesson"] is not None

    # Ошибка в словаре попадает в повторение ошибок.
    term = TERMS_BY_ID["keyboard"]
    service.study_term("mission-client", "keyboard", (term["correct_index"] + 1) % 4)
    review2 = service.get_review("mission-client")
    assert "keyboard" in review2["error_terms"]

    reset = service.reset_progress("mission-client")
    assert reset["profile"]["xp"] == 0
    assert reset["profile"]["stats"]["missions_completed"] == 0
    assert reset["profile"]["cards"] == []


def test_gradual_levels_and_onboarding(tmp_path: Path) -> None:
    service, _ = _service(tmp_path)
    profile = service.get_profile("new-agent")
    assert profile["unlocked_level"] == 1
    assert profile["onboarding"]["completed"] is False
    assert all(term["learning_level"] >= 1 for term in TERMS)

    # Продвинутые термины закрыты до базового уровня или теста.
    try:
        service.study_term("new-agent", "exploit", 0)
        raise AssertionError("exploit должен быть закрыт")
    except Exception as exc:
        assert "откроется" in str(exc)

    # Успешный тест открывает более высокий уровень.
    check = service.get_content()["level_checks"][-1]
    assert check["level"] == 5
    assert "correct_index" not in check
    result = service.submit_level_check("new-agent", 5, 0)
    assert result["correct"] is True
    assert result["unlocked_level"] == 5
    assert result["profile"]["unlocked_level"] == 5
    studied = service.study_term("new-agent", "exploit", TERMS_BY_ID["exploit"]["correct_index"])
    assert studied["correct"] is True

    # Онбординг сохраняется последовательно и выдаёт первое достижение только после
    # подтверждённой тренировочной задачи и всех обязательных шагов.
    for step in range(1, 8):
        saved = service.update_onboarding("new-agent", "progress", step=step)
        assert saved["profile"]["onboarding"]["step"] == step
        assert saved["profile"]["onboarding"]["completed"] is False
    wrong = service.update_onboarding("new-agent", "training", answer="кот")
    assert wrong["correct"] is False
    assert wrong["profile"]["onboarding"]["training_passed"] is False
    training = service.update_onboarding("new-agent", "training", answer="косот")
    assert training["correct"] is True
    assert training["profile"]["onboarding"]["training_passed"] is True
    service.update_onboarding("new-agent", "progress", step=8)
    service.update_onboarding("new-agent", "progress", step=9)
    # AUD-08: без завершённого пробного матча обучение не завершается.
    try:
        service.update_onboarding("new-agent", "complete")
        raise AssertionError("complete без пробного матча должен быть отклонён")
    except Exception as exc:
        assert "пробный матч" in str(exc).lower()
    from app.academy.bot_arena import BotArenaEngine
    engine = BotArenaEngine(service._db, service)  # noqa: SLF001 - тест lifecycle
    trial = engine.create_match("new-agent", "mixed", "easy", trial=True)
    while trial["status"] == "active":
        if trial["phase"] == "answering":
            trial = engine.answer(trial["match_id"], "new-agent", trial["round_index"], "неверно")
        else:
            trial = engine.next_round(trial["match_id"], "new-agent")
    assert trial["result"]["won"] is False
    assert service.get_profile("new-agent")["onboarding"]["trial_completed"] is True
    xp_before_complete = service.get_profile("new-agent")["xp"]
    done = service.update_onboarding("new-agent", "complete")
    assert done["profile"]["onboarding"]["status"] == "completed"
    assert done["profile"]["onboarding"]["completed"] is True
    assert any(item["id"] == "first-agent" for item in done["new_achievements"])
    assert done["profile"]["xp"] == xp_before_complete + 15
    reopened = AcademyService(Database(str(tmp_path / "academy.sqlite3")))
    assert reopened.get_profile("new-agent")["onboarding"]["completed"] is True


def test_pod_is_separate_term_and_used_in_game_pools() -> None:
    assert len(TERMS) == 52
    kubernetes = TERMS_BY_ID["kubernetes"]
    pod = TERMS_BY_ID["pod"]
    assert kubernetes["id"] != pod["id"]
    assert pod["term"] == "Pod"
    assert pod["translation"] == "Под"
    assert pod["learning_level"] == 3
    assert "минимальная единица запуска приложений" in pod["explanation"].lower()
    assert "kubernetes" in pod["explanation"].lower()
    assert "контейнер" in pod["explanation"].lower()
    assert pod["example"]
    assert pod["question"]
    assert len(pod["options"]) == 4
    assert 0 <= pod["correct_index"] < 4

    from app.academy.bot_arena import BOT_BANKS
    from app.academy.pvp import PVP_POOL

    assert any(item.get("term_id") == "pod" for item in PVP_POOL)
    for bank_name in ("word", "code", "sentence"):
        assert any(item.get("termId") == "pod" for item in BOT_BANKS[bank_name])


def test_pod_available_in_mixed_arena_card_bank_at_level_3(tmp_path: Path) -> None:
    service, _ = _service(tmp_path)
    check = LEVEL_CHECKS_BY_LEVEL[3]
    service.submit_level_check("pod-bank", 3, check["correct_index"])
    with service._db.transaction() as connection:  # noqa: SLF001
        first = service.apply_arena_result(
            connection,
            "pod-bank",
            match_id="pod-bank-1",
            mode="mixed",
            difficulty="easy",
            score=600,
            bot_score=100,
            correct=6,
            wrong=0,
            max_streak=6,
        )
        second = service.apply_arena_result(
            connection,
            "pod-bank",
            match_id="pod-bank-2",
            mode="mixed",
            difficulty="easy",
            score=600,
            bot_score=100,
            correct=6,
            wrong=0,
            max_streak=6,
        )
    assert first["cards_unlocked"] == ["port"]
    assert second["cards_unlocked"] == ["pod"]
    profile = service.get_profile("pod-bank")
    pod_card = next(card for card in profile["cards"] if card["term_id"] == "pod")
    assert TERMS_BY_ID["pod"]["term"] == "Pod"
    assert pod_card["status"] == "learning"
