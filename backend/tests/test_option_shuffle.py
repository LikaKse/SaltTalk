"""D-12: серверное перемешивание вариантов и проверка по стабильным ID."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.academy.bot_arena import generate_bot_questions, public_question
from app.academy.content import (
    LEVEL_CHECKS,
    LEVEL_CHECKS_BY_LEVEL,
    LESSONS_BY_ID,
    MISSIONS_BY_ID,
    MODULES,
    TERMS,
    TERMS_BY_ID,
    public_content,
)
from app.academy.options import OPTION_SHUFFLE_SEED, build_shuffled_options
from app.config import Settings
from app.main import create_app


def _public_item(content: dict, collection: str, item_id: str) -> dict:
    if collection == "terms":
        return next(item for item in content["terms"] if item["id"] == item_id)
    if collection == "lessons":
        return next(
            lesson
            for module in content["modules"]
            for lesson in module["lessons"]
            if lesson["id"] == item_id
        )
    if collection == "missions":
        return next(item for item in content["missions"] if item["id"] == item_id)
    if collection == "level_checks":
        return next(item for item in content["level_checks"] if item["level"] == item_id)
    raise AssertionError(collection)


def _option_id_by_text(options: list[dict], text: str) -> str:
    return next(option["id"] for option in options if option["text"] == text)


def _client(tmp_path: Path) -> tuple[TestClient, dict[str, str]]:
    settings = Settings(
        database_path=str(tmp_path / "shuffle.sqlite3"),
        ai_provider="mock",
        cache_enabled=False,
        user_rate_limit_requests=0,
        monitoring_scheduler_enabled=False,
    )
    client = TestClient(create_app(settings=settings))
    registered = client.post("/api/academy/agents", json={"client_id": "shuffle-agent"})
    assert registered.status_code == 200
    headers = {"X-Academy-Credential": registered.json()["credential"]}
    return client, headers


def test_fixed_seed_shuffle_is_deterministic_and_keeps_correct_mapping() -> None:
    options = ["Правильный", "Неверный 1", "Неверный 2", "Неверный 3"]
    first, map_first, correct_first = build_shuffled_options(
        "fixed-item", options, correct_index=0, seed="fixed-seed"
    )
    second, map_second, correct_second = build_shuffled_options(
        "fixed-item", options, correct_index=0, seed="fixed-seed"
    )
    assert first == second
    assert map_first == map_second
    assert correct_first == correct_second
    assert len(first) == len(options) == len({item["id"] for item in first}) == 4
    assert sorted(item["text"] for item in first) == sorted(options)
    assert next(item["text"] for item in first if item["id"] == correct_first) == "Правильный"
    assert map_first[correct_first] == 0

    positions = set()
    for index in range(40):
        shuffled, _, correct_id = build_shuffled_options(
            f"item-{index}", options, correct_index=0, seed="fixed-seed"
        )
        positions.add(next(i for i, item in enumerate(shuffled) if item["id"] == correct_id))
    assert positions == {0, 1, 2, 3}


def test_public_content_has_no_leaks_and_varied_stable_positions() -> None:
    first = public_content()
    second = public_content()
    assert first == second
    assert len(first["terms"]) == len(TERMS) == 52
    names = {term["term"] for term in first["terms"]}
    assert {
        "Kubernetes", "Firewall", "Encryption", "Phishing", "SQL Injection", "XSS",
    } <= names
    # AUD-04: Kubernetes и Pod — отдельные карточки, Pod также упомянут в объяснении Kubernetes.
    kubernetes = next(term for term in first["terms"] if term["id"] == "kubernetes")
    assert "Pod" in kubernetes["explanation"] or "Pod" in kubernetes["example"]
    pod = next(term for term in first["terms"] if term["id"] == "pod")
    assert pod["term"] == "Pod"
    assert "Kubernetes" in pod["explanation"]

    # AUD-03: тренировочная задача онбординга также приходит с серверными option_id.
    onboarding_training = first["onboarding_training"]
    assert onboarding_training["question"]
    assert len(onboarding_training["options"]) == 4
    assert all(set(item.keys()) == {"id", "text"} for item in onboarding_training["options"])
    assert sorted(item["text"] for item in onboarding_training["options"]) == sorted(
        ["кот", "ксот", "котот", "косот"]
    )
    assert len({item["id"] for item in onboarding_training["options"]}) == 4

    serialized = json.dumps(first, ensure_ascii=False)
    for forbidden in (
        "correct_index", "correct_indices", "accepted_answers",
        "correctOptionId", "correctAnswer", "correctDisplay", "correct_option",
    ):
        assert forbidden not in serialized

    term_positions = set()
    for source in TERMS:
        public_term = _public_item(first, "terms", source["id"])
        options = public_term["options"]
        assert len(options) == len(source["options"])
        assert all(set(item.keys()) == {"id", "text"} for item in options)
        assert len({item["id"] for item in options}) == len(options)
        assert sorted(item["text"] for item in options) == sorted(source["options"])
        correct_text = source["options"][source["correct_index"]]
        correct_id = _option_id_by_text(options, correct_text)
        term_positions.add(next(i for i, item in enumerate(options) if item["id"] == correct_id))
    assert len(term_positions) >= 3
    assert 0 in term_positions

    for module in MODULES:
        for source in module["lessons"]:
            public_lesson = _public_item(first, "lessons", source["id"])
            assert sorted(item["text"] for item in public_lesson["options"]) == sorted(source["options"])
            assert len({item["id"] for item in public_lesson["options"]}) == len(source["options"])
    for source in LEVEL_CHECKS:
        public_check = _public_item(first, "level_checks", source["level"])
        assert public_check["explanation"]
        assert sorted(item["text"] for item in public_check["options"]) == sorted(source["options"])
    for source in MISSIONS_BY_ID.values():
        public_mission = _public_item(first, "missions", source["id"])
        source_options = source["task"].get("options")
        if source_options:
            assert sorted(item["text"] for item in public_mission["task"]["options"]) == sorted(source_options)
        else:
            assert "options" not in public_mission["task"]


def test_http_academy_checks_stable_option_ids_and_explanations(tmp_path: Path) -> None:
    client, headers = _client(tmp_path)
    with client:
        content = client.get("/api/academy/content").json()
        # Термин: правильный вариант ищется по стабильному ID, а не по позиции.
        term = TERMS_BY_ID["computer"]
        public_term = _public_item(content, "terms", "computer")
        correct_text = term["options"][term["correct_index"]]
        correct_id = _option_id_by_text(public_term["options"], correct_text)
        wrong_id = next(option["id"] for option in public_term["options"] if option["id"] != correct_id)
        wrong = client.post(
            "/api/academy/terms/computer/study",
            json={"client_id": "shuffle-agent", "option_id": wrong_id},
            headers=headers,
        )
        assert wrong.status_code == 200
        assert wrong.json()["correct"] is False
        assert wrong.json()["correct_option_id"] == correct_id
        assert wrong.json()["correct_display"] == correct_text
        assert term["explanation"] in wrong.json()["message"]
        correct = client.post(
            "/api/academy/terms/computer/study",
            json={"client_id": "shuffle-agent", "option_id": correct_id},
            headers=headers,
        )
        assert correct.status_code == 200
        assert correct.json()["correct"] is True
        assert correct.json()["xp_awarded"] == 20
        assert correct.json()["correct_option_id"] == correct_id
        # Старый индекс вместо ID не принимается.
        legacy = client.post(
            "/api/academy/terms/computer/study",
            json={"client_id": "shuffle-agent", "answer_index": term["correct_index"]},
            headers=headers,
        )
        assert legacy.status_code == 422
        unknown = client.post(
            "/api/academy/terms/computer/study",
            json={"client_id": "shuffle-agent", "option_id": "opt_does_not_exist"},
            headers=headers,
        )
        assert unknown.status_code == 422

        # Урок: стабильный ID + объяснение + отображение правильного ответа.
        lesson = LESSONS_BY_ID["cs-basics"]
        public_lesson = _public_item(content, "lessons", "cs-basics")
        lesson_correct_text = lesson["options"][lesson["correct_index"]]
        lesson_correct_id = _option_id_by_text(public_lesson["options"], lesson_correct_text)
        lesson_result = client.post(
            "/api/academy/lessons/cs-basics/complete",
            json={"client_id": "shuffle-agent", "option_id": lesson_correct_id},
            headers=headers,
        )
        assert lesson_result.status_code == 200
        assert lesson_result.json()["correct"] is True
        assert lesson_result.json()["correct_option_id"] == lesson_correct_id
        assert lesson_result.json()["correct_display"] == lesson_correct_text
        assert lesson_result.json()["explanation"]

        # Проверка уровня: варианты перемешаны, объяснение приходит после ответа.
        check = LEVEL_CHECKS_BY_LEVEL[2]
        public_check = _public_item(content, "level_checks", 2)
        check_correct_text = check["options"][check["correct_index"]]
        check_correct_id = _option_id_by_text(public_check["options"], check_correct_text)
        level_result = client.post(
            "/api/academy/levels/2/test",
            json={"client_id": "shuffle-agent", "option_id": check_correct_id},
            headers=headers,
        )
        assert level_result.status_code == 200
        assert level_result.json()["correct"] is True
        assert level_result.json()["correct_option_id"] == check_correct_id
        assert level_result.json()["correct_display"] == check_correct_text
        assert level_result.json()["explanation"]
        assert level_result.json()["profile"]["unlocked_level"] == 2

        # Миссия single_choice: ID + объяснение.
        password_mission = MISSIONS_BY_ID["password-defender"]
        public_password = _public_item(content, "missions", "password-defender")
        password_correct_text = password_mission["task"]["options"][
            password_mission["task"]["correct_index"]
        ]
        password_correct_id = _option_id_by_text(public_password["task"]["options"], password_correct_text)
        mission_result = client.post(
            "/api/academy/missions/password-defender/complete",
            json={"client_id": "shuffle-agent", "option_id": password_correct_id},
            headers=headers,
        )
        assert mission_result.status_code == 200
        assert mission_result.json()["correct"] is True
        assert mission_result.json()["correct_display"] == password_correct_text
        assert password_mission["explanation"] in mission_result.json()["explanation"]

        # Миссия multi_select: набор стабильных ID, без дублей и чужих ID.
        phishing = MISSIONS_BY_ID["phishing-detective"]
        public_phishing = _public_item(content, "missions", "phishing-detective")
        correct_ids = [
            _option_id_by_text(
                public_phishing["task"]["options"],
                phishing["task"]["options"][index],
            )
            for index in phishing["task"]["correct_indices"]
        ]
        wrong_result = client.post(
            "/api/academy/missions/phishing-detective/complete",
            json={"client_id": "shuffle-agent", "option_ids": correct_ids[:1]},
            headers=headers,
        )
        assert wrong_result.status_code == 200
        assert wrong_result.json()["correct"] is False
        assert set(wrong_result.json()["correct_display"]) == {
            phishing["task"]["options"][index] for index in phishing["task"]["correct_indices"]
        }
        correct_multi = client.post(
            "/api/academy/missions/phishing-detective/complete",
            json={"client_id": "shuffle-agent", "option_ids": correct_ids},
            headers=headers,
        )
        assert correct_multi.status_code == 200
        assert correct_multi.json()["correct"] is True
        duplicate = client.post(
            "/api/academy/missions/phishing-detective/complete",
            json={"client_id": "shuffle-agent", "option_ids": [correct_ids[0], correct_ids[0]]},
            headers=headers,
        )
        assert duplicate.status_code == 422
        unknown_multi = client.post(
            "/api/academy/missions/phishing-detective/complete",
            json={"client_id": "shuffle-agent", "option_ids": ["opt_unknown"]},
            headers=headers,
        )
        assert unknown_multi.status_code == 422


def test_bot_arena_questions_are_seed_stable_unique_and_public_safe() -> None:
    profile = {
        "unlocked_level": 5,
        "studied_terms": [term["id"] for term in TERMS],
    }
    first_questions, first_plan = generate_bot_questions(profile, "word", "easy", 12345)
    second_questions, second_plan = generate_bot_questions(profile, "word", "easy", 12345)
    assert first_questions == second_questions
    assert first_plan == second_plan

    positions = set()
    for seed in range(1, 25):
        questions, _ = generate_bot_questions(profile, "word", "easy", seed)
        for question in questions:
            options = question["options"]
            assert len(options) == len({item["id"] for item in options}) == len(
                {item["text"] for item in options}
            )
            correct_index = next(
                index
                for index, item in enumerate(options)
                if item["id"] == question["correctOptionId"]
            )
            positions.add(correct_index)
            public = public_question(question)
            assert "correctOptionId" not in public
            assert "correctDisplay" not in public
            assert "explanation" not in public
            assert "correctAnswer" not in public
    assert positions == {0, 1, 2, 3}


def test_bot_arena_state_reload_keeps_option_order_and_feedback_explanation(
    tmp_path: Path,
) -> None:
    settings = Settings(
        database_path=str(tmp_path / "bot-shuffle.sqlite3"),
        ai_provider="mock",
        cache_enabled=False,
        user_rate_limit_requests=0,
        monitoring_scheduler_enabled=False,
    )
    with TestClient(create_app(settings=settings)) as client:
        reg = client.post("/api/academy/agents", json={"client_id": "bot-shuffle"})
        headers = {"X-Academy-Credential": reg.json()["credential"]}
        created = client.post(
            "/api/academy/arena/matches",
            json={"client_id": "bot-shuffle", "mode": "word", "difficulty": "easy"},
            headers=headers,
        )
        assert created.status_code == 200
        state = created.json()
        assert state["question"]["answerKind"] == "choice"
        options_before = state["question"]["options"]
        assert len(options_before) == len({item["id"] for item in options_before}) == 4
        assert "correctOptionId" not in json.dumps(state, ensure_ascii=False)
        assert "correctAnswer" not in json.dumps(state, ensure_ascii=False)

        reloaded = client.get(
            f"/api/academy/arena/matches/{state['match_id']}?client_id=bot-shuffle",
            headers=headers,
        ).json()
        assert reloaded["question"]["options"] == options_before
        assert reloaded["round_index"] == state["round_index"]

        # Правильный вариант определяется по ID, ответ проверяется сервером.
        from app.academy.bot_arena import normalize_answer
        from app.salt import decode_salty, encode_salty

        q = state["question"]
        expected = encode_salty(q["prompt"])
        correct_option = next(
            item for item in options_before if normalize_answer(item["text"]) == normalize_answer(expected)
        )
        answered = client.post(
            f"/api/academy/arena/matches/{state['match_id']}/answer",
            json={
                "client_id": "bot-shuffle",
                "round_index": state["round_index"],
                "answer": correct_option["id"],
            },
            headers=headers,
        )
        assert answered.status_code == 200
        feedback = answered.json()["last_round"]
        assert feedback["correct"] is True
        assert feedback["correct_display"] == expected
        assert feedback["explanation"]


def test_onboarding_training_uses_server_shuffle_stable_ids_and_retry(tmp_path: Path) -> None:
    first = public_content()
    second = public_content()
    training = first["onboarding_training"]
    assert training == second["onboarding_training"]
    assert training["question"] == "Как звучит слово «кот» на солёном языке?"
    options = training["options"]
    assert [item["text"] for item in options] == [
        item["text"] for item in second["onboarding_training"]["options"]
    ]
    assert len({item["id"] for item in options}) == 4
    serialized = json.dumps(training, ensure_ascii=False)
    for forbidden in ("correct", "explanation", "correct_index"):
        assert forbidden not in serialized

    client, headers = _client(tmp_path)
    with client:
        content = client.get("/api/academy/content").json()
        server_options = content["onboarding_training"]["options"]
        assert server_options == options
        correct_id = next(item["id"] for item in server_options if item["text"] == "косот")
        wrong_id = next(item["id"] for item in server_options if item["id"] != correct_id)

        for step in range(1, 8):
            response = client.post(
                "/api/academy/onboarding",
                json={"client_id": "shuffle-agent", "action": "progress", "step": step},
                headers=headers,
            )
            assert response.status_code == 200, response.text
        wrong = client.post(
            "/api/academy/onboarding",
            json={"client_id": "shuffle-agent", "action": "training", "option_id": wrong_id},
            headers=headers,
        )
        assert wrong.status_code == 200
        assert wrong.json()["correct"] is False
        assert wrong.json()["correct_option_id"] == correct_id
        assert wrong.json()["correct_display"] == "косот"
        assert "гласной" in wrong.json()["explanation"]
        # После ошибки можно повторить попытку.
        correct = client.post(
            "/api/academy/onboarding",
            json={"client_id": "shuffle-agent", "action": "training", "option_id": correct_id},
            headers=headers,
        )
        assert correct.status_code == 200
        assert correct.json()["correct"] is True
        assert correct.json()["correct_option_id"] == correct_id
        assert correct.json()["profile"]["onboarding"]["training_passed"] is True
        # Неизвестный option_id отклоняется и не засчитывается.
        unknown = client.post(
            "/api/academy/onboarding",
            json={"client_id": "shuffle-agent", "action": "training", "option_id": "opt_missing"},
            headers=headers,
        )
        assert unknown.status_code == 422
        # Старый клиентский answer_index запрещён схемой.
        legacy_index = client.post(
            "/api/academy/onboarding",
            json={"client_id": "shuffle-agent", "action": "training", "answer_index": 3},
            headers=headers,
        )
        assert legacy_index.status_code == 422
