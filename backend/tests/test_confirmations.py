"""Тесты pending actions и подтверждений изменяющих операций SaltTalk."""

from __future__ import annotations

import hashlib
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest

from app.agent import (
    ConfirmationAlreadyUsedError,
    ConfirmationExpiredError,
    ConfirmationNotFoundError,
    PendingActionService,
    SaveTranslationArgs,
)
from app.salt import decode_salty, encode_salty
from app.storage import Database, SQLiteStorage


class FakeClock:
    def __init__(self, now: float = 1_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def _setup(tmp_path: Path) -> tuple[SQLiteStorage, PendingActionService, FakeClock, Path]:
    db_path = tmp_path / "confirmations.sqlite3"
    storage = SQLiteStorage(Database(str(db_path)))
    clock = FakeClock()
    assert storage.ensure_conversation("conv-1", "client-a", clock.now) is True
    service = PendingActionService(storage, ttl_seconds=300.0, clock=clock)
    return storage, service, clock, db_path


def _create(
    service: PendingActionService,
    *,
    text: str = "мама",
    direction: str = "to_salty",
) -> object:
    return service.create_save_translation_action(
        client_id="client-a",
        conversation_id="conv-1",
        tool_call_id="call-1",
        args=SaveTranslationArgs(text=text, direction=direction),
    )


def test_pending_action_stores_only_token_hash_and_no_translation_result(
    tmp_path: Path,
) -> None:
    storage, service, _, db_path = _setup(tmp_path)
    view = _create(service)
    assert storage.count_translations("client-a") == 0

    with sqlite3.connect(db_path) as connection:
        columns = [
            row[1]
            for row in connection.execute("PRAGMA table_info(pending_actions)").fetchall()
        ]
        row = connection.execute("SELECT * FROM pending_actions").fetchone()

    assert "token_hash" in columns
    assert "confirmation_id" not in columns
    assert "token" not in columns
    assert row is not None
    values = [str(value) for value in row if value is not None]
    assert view.confirmation_id not in values
    assert "token_hash" in columns
    hash_index = columns.index("token_hash")
    assert row[hash_index] == hashlib.sha256(
        view.confirmation_id.encode("utf-8")
    ).hexdigest()

    arguments_index = columns.index("arguments_json")
    arguments_json = row[arguments_index]
    assert "translated" not in arguments_json
    assert "мама" in arguments_json
    assert view.arguments == {"text": "мама", "direction": "to_salty"}
    assert "масамаса" in view.summary
    assert view.expires_at.endswith("+00:00")


def test_approve_saves_server_computed_translation_and_is_single_use(tmp_path: Path) -> None:
    storage, service, _, _ = _setup(tmp_path)
    view = _create(service)

    resolution = service.confirm(
        confirmation_id=view.confirmation_id,
        client_id="client-a",
        approved=True,
        conversation_id="conv-1",
    )

    assert resolution.decision == "approved"
    assert resolution.result is not None
    assert resolution.result["source_text"] == "мама"
    assert resolution.result["translated_text"] == encode_salty("мама")
    assert resolution.result["direction"] == "to_salty"
    assert storage.count_translations("client-a") == 1
    items = storage.list_translations("client-a", 10)
    assert items[0]["translated_text"] == encode_salty("мама")

    with pytest.raises(ConfirmationAlreadyUsedError):
        service.confirm(
            confirmation_id=view.confirmation_id,
            client_id="client-a",
            approved=True,
        )
    assert storage.count_translations("client-a") == 1


def test_approve_from_salty_computes_decode_translation(tmp_path: Path) -> None:
    storage, service, _, _ = _setup(tmp_path)
    salty = encode_salty("мама")
    view = _create(service, text=salty, direction="from_salty")
    resolution = service.confirm(
        confirmation_id=view.confirmation_id,
        client_id="client-a",
        approved=True,
    )
    assert resolution.result is not None
    assert resolution.result["source_text"] == salty
    assert resolution.result["translated_text"] == decode_salty(salty) == "мама"
    assert resolution.result["direction"] == "from_salty"
    assert storage.count_translations("client-a") == 1


def test_reject_does_not_write_and_cannot_be_reused(tmp_path: Path) -> None:
    storage, service, _, _ = _setup(tmp_path)
    view = _create(service)
    resolution = service.confirm(
        confirmation_id=view.confirmation_id,
        client_id="client-a",
        approved=False,
    )
    assert resolution.decision == "rejected"
    assert resolution.result is None
    assert storage.count_translations("client-a") == 0

    with pytest.raises(ConfirmationAlreadyUsedError):
        service.confirm(
            confirmation_id=view.confirmation_id,
            client_id="client-a",
            approved=True,
        )
    assert storage.count_translations("client-a") == 0


def test_expired_pending_action_is_not_executed(tmp_path: Path) -> None:
    storage, service, clock, _ = _setup(tmp_path)
    view = _create(service)
    clock.now += 301.0

    with pytest.raises(ConfirmationExpiredError):
        service.confirm(
            confirmation_id=view.confirmation_id,
            client_id="client-a",
            approved=True,
        )
    assert storage.count_translations("client-a") == 0

    with pytest.raises(ConfirmationExpiredError):
        service.confirm(
            confirmation_id=view.confirmation_id,
            client_id="client-a",
            approved=True,
        )
    assert storage.count_translations("client-a") == 0


def test_foreign_client_and_wrong_conversation_are_rejected(tmp_path: Path) -> None:
    storage, service, _, _ = _setup(tmp_path)
    view = _create(service)

    with pytest.raises(ConfirmationNotFoundError):
        service.confirm(
            confirmation_id=view.confirmation_id,
            client_id="client-b",
            approved=True,
        )
    assert storage.count_translations("client-a") == 0
    assert storage.count_translations("client-b") == 0

    with pytest.raises(ConfirmationNotFoundError):
        service.confirm(
            confirmation_id=view.confirmation_id,
            client_id="client-a",
            approved=True,
            conversation_id="conv-other",
        )
    assert storage.count_translations("client-a") == 0

    # Владелец по-прежнему может подтвердить действие.
    resolution = service.confirm(
        confirmation_id=view.confirmation_id,
        client_id="client-a",
        approved=True,
        conversation_id="conv-1",
    )
    assert resolution.decision == "approved"
    assert storage.count_translations("client-a") == 1


def test_two_concurrent_confirmations_execute_only_once(tmp_path: Path) -> None:
    storage, service, _, _ = _setup(tmp_path)
    view = _create(service)
    barrier = Barrier(2)

    def worker() -> str:
        barrier.wait(timeout=5)
        try:
            resolution = service.confirm(
                confirmation_id=view.confirmation_id,
                client_id="client-a",
                approved=True,
            )
            return resolution.decision
        except ConfirmationAlreadyUsedError:
            return "already_used"

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: worker(), range(2)))

    assert sorted(results) == ["already_used", "approved"]
    assert storage.count_translations("client-a") == 1
