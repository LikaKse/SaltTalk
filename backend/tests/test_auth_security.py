"""D-03: анонимные credentials и защита профилей Academy."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from app.academy import admin_cli
from app.academy.content import MODULES, TERMS_BY_ID
from app.academy.options import option_identity
from app.config import Settings
from app.main import create_app
from app.storage import Database


def _client(tmp_path: Path, name: str = "auth.sqlite3") -> tuple[TestClient, Path]:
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


def _register(client: TestClient, client_id: str | None = None) -> tuple[str, str, dict[str, str]]:
    response = client.post("/api/academy/agents", json={} if client_id is None else {"client_id": client_id})
    assert response.status_code == 200, response.text
    data = response.json()
    return data["client_id"], data["credential"], {"X-Academy-Credential": data["credential"]}


def test_new_agent_gets_anon_profile_and_hashed_credential(tmp_path: Path) -> None:
    client, db_path = _client(tmp_path)
    with client:
        client_id, credential, headers = _register(client)
        assert client_id.startswith("academy-")
        assert len(credential) >= 32
        profile = client.get(f"/api/academy/profile/{client_id}", headers=headers)
        assert profile.status_code == 200
        data = profile.json()
        assert data["nickname"] == "1337"
        assert data["xp"] == 0
        assert data["rank"]["title"] == "Новичок сети"
        assert data["onboarding"]["status"] == "not_started"
        assert data["onboarding"]["completed"] is False
        assert data["onboarding"]["step"] == 0

        # Bearer-вариант заголовка тоже поддерживается.
        bearer = client.get(
            f"/api/academy/profile/{client_id}",
            headers={"Authorization": f"Bearer {credential}"},
        )
        assert bearer.status_code == 200
        assert bearer.json()["client_id"] == client_id

        # В ответах профиля нет credential/хеша.
        assert credential not in json.dumps(data)
        assert "secret_hash" not in json.dumps(data)

        # В SQLite хранится только scrypt-хеш, не открытый секрет.
        con = sqlite3.connect(db_path)
        columns = [row[1] for row in con.execute("PRAGMA table_info(academy_credentials)")]
        assert "secret_hash" in columns
        row = con.execute(
            "SELECT secret_hash FROM academy_credentials WHERE client_id = ?", (client_id,)
        ).fetchone()
        con.close()
        assert row is not None
        assert row[0].startswith("scrypt$")
        assert credential not in row[0]

        # Повторная регистрация с тем же client_id не позволяет присвоить профиль.
        conflict = client.post("/api/academy/agents", json={"client_id": client_id})
        assert conflict.status_code == 409
        assert client.get(f"/api/academy/profile/{client_id}", headers=headers).status_code == 200


def test_all_private_academy_endpoints_reject_missing_or_invalid_credentials(tmp_path: Path) -> None:
    client, _ = _client(tmp_path)
    with client:
        client_id, _, _ = _register(client, "private-victim")
        lesson_id = MODULES[0]["lessons"][0]["id"]
        requests = [
            ("GET", f"/api/academy/profile/{client_id}", None),
            ("POST", "/api/academy/profile", {"client_id": client_id, "nickname": "Взлом"}),
            ("POST", "/api/academy/terms/computer/study", {"client_id": client_id, "option_id": "opt-invalid"}),
            ("POST", "/api/academy/terms/computer/status", {"client_id": client_id, "status": "mastered"}),
            ("POST", f"/api/academy/lessons/{lesson_id}/complete", {"client_id": client_id, "option_id": "opt-invalid"}),
            ("POST", "/api/academy/onboarding", {"client_id": client_id, "action": "skip"}),
            ("POST", "/api/academy/levels/2/test", {"client_id": client_id, "option_id": "opt-invalid"}),
            (
                "POST",
                "/api/academy/missions/phishing-detective/complete",
                {"client_id": client_id, "option_ids": ["opt-invalid"]},
            ),
            ("POST", "/api/academy/arena/matches", {"client_id": client_id, "mode": "word", "difficulty": "easy"}),
            ("GET", f"/api/academy/arena/matches/none?client_id={client_id}", None),
            (
                "POST",
                "/api/academy/arena/matches/none/answer",
                {"client_id": client_id, "round_index": 0, "answer": "x"},
            ),
            ("POST", "/api/academy/arena/matches/none/next", {"client_id": client_id}),
            ("GET", f"/api/academy/review/{client_id}", None),
            ("POST", "/api/academy/pvp/ticket", {"client_id": client_id}),
            ("POST", "/api/academy/reset", {"client_id": client_id}),
        ]
        for method, url, payload in requests:
            missing = client.request(method, url, json=payload)
            assert missing.status_code == 401, (method, url, missing.text)
            invalid = client.request(
                method, url, json=payload, headers={"X-Academy-Credential": "invalid-marker"}
            )
            assert invalid.status_code == 401, (method, url, invalid.text)
            assert "invalid-marker" not in invalid.text

        # Публичные игровые данные остаются доступны без credentials.
        assert client.get("/api/academy/content").status_code == 200
        assert client.get(f"/api/academy/leaderboard/{client_id}").status_code == 200


def test_cross_profile_requests_and_foreign_bot_match_are_denied(tmp_path: Path) -> None:
    client, _ = _client(tmp_path)
    with client:
        alpha_id, alpha_cred, alpha_headers = _register(client, "alpha-agent")
        beta_id, beta_cred, beta_headers = _register(client, "beta-agent")
        assert client.post(
            "/api/academy/profile", json={"client_id": beta_id, "nickname": "Бета"}, headers=beta_headers
        ).status_code == 200

        # Чужие credentials с подменой client_id.
        for method, url, payload in [
            ("GET", f"/api/academy/profile/{beta_id}", None),
            ("POST", "/api/academy/profile", {"client_id": beta_id, "nickname": "Чужой"}),
            ("POST", "/api/academy/terms/computer/study", {"client_id": beta_id, "option_id": "opt-invalid"}),
            ("POST", "/api/academy/onboarding", {"client_id": beta_id, "action": "complete"}),
            ("POST", "/api/academy/levels/2/test", {"client_id": beta_id, "option_id": "opt-invalid"}),
            ("GET", f"/api/academy/review/{beta_id}", None),
            ("POST", "/api/academy/pvp/ticket", {"client_id": beta_id}),
            ("POST", "/api/academy/reset", {"client_id": beta_id}),
        ]:
            response = client.request(method, url, json=payload, headers=alpha_headers)
            assert response.status_code == 401, (method, url, response.text)

        # client_id другого профиля в URL с собственным credential тоже не подходит.
        assert client.get(
            f"/api/academy/profile/{alpha_id}", headers=beta_headers
        ).status_code == 401
        assert client.get(
            f"/api/academy/profile/{beta_id}", headers={"X-Academy-Credential": beta_cred}
        ).status_code == 200
        assert client.get(
            f"/api/academy/profile/{beta_id}", headers=alpha_headers
        ).status_code == 401

        # Чужой VS BOT матч нельзя читать, отвечать или завершать.
        created = client.post(
            "/api/academy/arena/matches",
            json={"client_id": alpha_id, "mode": "word", "difficulty": "easy"},
            headers=alpha_headers,
        )
        assert created.status_code == 200
        match = created.json()
        match_id = match["match_id"]
        assert client.get(
            f"/api/academy/arena/matches/{match_id}?client_id={beta_id}", headers=beta_headers
        ).status_code == 404
        assert client.post(
            f"/api/academy/arena/matches/{match_id}/answer",
            json={"client_id": beta_id, "round_index": 0, "answer": "x"},
            headers=beta_headers,
        ).status_code == 404
        assert client.post(
            f"/api/academy/arena/matches/{match_id}/next",
            json={"client_id": beta_id},
            headers=beta_headers,
        ).status_code == 404
        # Попытка указать alpha_id без его credential отклоняется авторизацией.
        assert client.post(
            f"/api/academy/arena/matches/{match_id}/next",
            json={"client_id": alpha_id},
            headers=beta_headers,
        ).status_code == 401
        # Владелец продолжает работать со своим матчем.
        own = client.get(
            f"/api/academy/arena/matches/{match_id}?client_id={alpha_id}", headers=alpha_headers
        )
        assert own.status_code == 200
        assert own.json()["match_id"] == match_id
        # Чужой профиль не изменился.
        beta_profile = client.get(f"/api/academy/profile/{beta_id}", headers=beta_headers).json()
        assert beta_profile["nickname"] == "Бета"
        assert beta_profile["xp"] == 0
        assert "alpha-agent" != beta_id and alpha_cred != beta_cred


def test_admin_rotation_and_revocation_preserve_progress_without_public_claim(tmp_path: Path) -> None:
    client, _ = _client(tmp_path)
    with client:
        client_id, old_credential, old_headers = _register(client, "rotate-agent")
        assert client.post(
            "/api/academy/profile",
            json={"client_id": client_id, "nickname": "Гамма"},
            headers=old_headers,
        ).status_code == 200
        correct = TERMS_BY_ID["computer"]["correct_index"]
        term = TERMS_BY_ID["computer"]
        correct_option_id = option_identity(
            "term:computer", correct, term["options"][correct]
        )
        studied = client.post(
            "/api/academy/terms/computer/study",
            json={"client_id": client_id, "option_id": correct_option_id},
            headers=old_headers,
        )
        assert studied.status_code == 200
        before = studied.json()["profile"]
        assert before["stats"]["cards_unlocked"] == 1
        before_xp = before["xp"]

        # Нельзя ротировать/присвоить профиль через публичные endpoints, зная client_id.
        for url in (
            "/api/academy/agents/rotate",
            "/api/academy/credentials/rotate",
            "/api/academy/profile/claim",
            f"/api/academy/agents/{client_id}/rotate",
        ):
            response = client.post(url, json={"client_id": client_id})
            assert response.status_code in (404, 405), (url, response.text)
        conflict = client.post("/api/academy/agents", json={"client_id": client_id})
        assert conflict.status_code == 409
        assert client.get(f"/api/academy/profile/{client_id}", headers=old_headers).status_code == 200

        service = client.app.state.academy_service
        rotated = service.admin_issue_credential(client_id)
        new_credential = rotated["credential"]
        assert new_credential != old_credential
        assert rotated["profile"]["nickname"] == "Гамма"
        assert rotated["profile"]["xp"] == before_xp
        assert rotated["profile"]["stats"]["cards_unlocked"] == 1

        # Старый секрет больше не принимается, новый работает, прогресс сохранён.
        assert client.get(f"/api/academy/profile/{client_id}", headers=old_headers).status_code == 401
        new_headers = {"X-Academy-Credential": new_credential}
        after_rotate = client.get(f"/api/academy/profile/{client_id}", headers=new_headers)
        assert after_rotate.status_code == 200
        assert after_rotate.json()["nickname"] == "Гамма"
        assert after_rotate.json()["xp"] == before_xp
        assert after_rotate.json()["cards"][0]["term_id"] == "computer"

        # Отзыв не удаляет профиль и прогресс; доступ пропадает до локального восстановления.
        service.admin_revoke_credential(client_id)
        assert client.get(f"/api/academy/profile/{client_id}", headers=new_headers).status_code == 401
        con = sqlite3.connect(tmp_path / "auth.sqlite3")
        row = con.execute(
            "SELECT nickname, xp FROM academy_profiles WHERE client_id = ?", (client_id,)
        ).fetchone()
        card_count = con.execute(
            "SELECT COUNT(*) FROM academy_cards WHERE client_id = ?", (client_id,)
        ).fetchone()[0]
        con.close()
        assert row == ("Гамма", before_xp)
        assert card_count == 1

        recovered = service.admin_issue_credential(client_id)
        recovered_headers = {"X-Academy-Credential": recovered["credential"]}
        assert client.get(f"/api/academy/profile/{client_id}", headers=recovered_headers).json()["nickname"] == "Гамма"

        # Сброс прогресса не уничтожает credentials и профиль.
        assert client.post(
            "/api/academy/reset", json={"client_id": client_id}, headers=recovered_headers
        ).status_code == 200
        assert client.get(f"/api/academy/profile/{client_id}", headers=recovered_headers).status_code == 200


def test_legacy_profile_without_credentials_is_untouched_and_recoverable_locally(
    tmp_path: Path, capsys
) -> None:
    db_path = tmp_path / "legacy.sqlite3"
    database = Database(str(db_path))
    with database.transaction() as connection:
        connection.execute(
            """
            INSERT INTO academy_profiles
                (client_id, nickname, xp, created_at, updated_at, unlocked_level,
                 onboarding_step, onboarding_completed, onboarding_completed_at, pvp_rating)
            VALUES ('legacy-agent', 'Старый агент', 77, 1, 1, 1, 4, 0, NULL, 1000)
            """
        )
        connection.execute(
            """
            INSERT INTO academy_cards
                (client_id, term_id, status, unlocked_at, updated_at, review_count)
            VALUES ('legacy-agent', 'computer', 'mastered', 1, 1, 1)
            """
        )

    settings = Settings(
        database_path=str(db_path),
        ai_provider="mock",
        openai_api_key=None,
        cache_enabled=False,
        user_rate_limit_requests=0,
        monitoring_scheduler_enabled=False,
    )
    with TestClient(create_app(settings=settings)) as client:
        # Предъявление старого client_id или произвольного секрета не доказывает владение.
        assert client.get("/api/academy/profile/legacy-agent").status_code == 401
        assert client.get(
            "/api/academy/profile/legacy-agent",
            headers={"X-Academy-Credential": "legacy-agent"},
        ).status_code == 401
        # Публичный endpoint не присваивает старый профиль.
        conflict = client.post("/api/academy/agents", json={"client_id": "legacy-agent"})
        assert conflict.status_code == 409
        con = sqlite3.connect(db_path)
        assert con.execute(
            "SELECT COUNT(*) FROM academy_credentials WHERE client_id = 'legacy-agent'"
        ).fetchone()[0] == 0
        assert con.execute(
            "SELECT nickname, xp FROM academy_profiles WHERE client_id = 'legacy-agent'"
        ).fetchone() == ("Старый агент", 77)
        con.close()

        # Таблица лидеров публичная, но не раскрывает client_id, credentials и приватную историю.
        public_board = client.get("/api/academy/leaderboard/legacy-agent")
        assert public_board.status_code == 200
        board = public_board.json()
        assert board["total_players"] == 1
        assert board["your_position"] is None
        entry = board["entries"][0]
        assert entry["nickname"] == "Старый агент"
        assert entry["is_current"] is False
        allowed = {
            "position", "nickname", "rank_id", "rank_title", "xp", "pvp_rating",
            "pvp_matches", "pvp_wins", "pvp_losses", "pvp_draws", "is_current",
        }
        assert set(entry) <= allowed
        assert "client_id" not in entry
        assert "secret_hash" not in json.dumps(board)
        assert "academy_credentials" not in json.dumps(board)

        # Локальный администратор восстанавливает доступ, прогресс сохраняется.
        code = admin_cli.main(
            ["--database", str(db_path), "issue", "--client-id", "legacy-agent"]
        )
        assert code == 0
        issued = json.loads(capsys.readouterr().out)
        credential = issued["credential"]
        headers = {"X-Academy-Credential": credential}
        recovered = client.get("/api/academy/profile/legacy-agent", headers=headers)
        assert recovered.status_code == 200
        data = recovered.json()
        assert data["nickname"] == "Старый агент"
        assert data["xp"] == 77
        assert data["stats"]["cards_mastered"] == 1
        assert data["onboarding"]["step"] == 4
        assert data["onboarding"]["training_passed"] is False

        # После авторизованного запроса таблица лидеров корректно отмечает текущего игрока.
        authed_board = client.get("/api/academy/leaderboard/legacy-agent", headers=headers).json()
        assert authed_board["your_position"] == 1
        assert authed_board["entries"][0]["is_current"] is True

        # Локальный отзыв не удаляет прогресс.
        assert admin_cli.main(
            ["--database", str(db_path), "revoke", "--client-id", "legacy-agent"]
        ) == 0
        assert client.get("/api/academy/profile/legacy-agent", headers=headers).status_code == 401
        con = sqlite3.connect(db_path)
        assert con.execute(
            "SELECT xp FROM academy_profiles WHERE client_id = 'legacy-agent'"
        ).fetchone()[0] == 77
        con.close()
