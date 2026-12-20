"""D-09: отмена AI-запросов на backend, очередь, бюджет и телеметрия."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from app.ai import (
    AIProviderTransientError,
    ChatMessage,
    ModelUsage,
    ToolCallingCompletion,
    ToolCallingProvider,
    ToolCallRequest,
    ToolDefinition,
)
from app.config import Settings
from app.main import create_app


class SlowProvider(ToolCallingProvider):
    name = "mock"
    model = "slow-model"
    is_mock = True

    def __init__(
        self,
        *,
        delay: float = 5.0,
        responses: Sequence[ToolCallingCompletion] | None = None,
        usage: ModelUsage | None = None,
        fail_times: int = 0,
        block_first: bool = False,
    ) -> None:
        self.delay = delay
        self.responses = list(responses or [])
        self.usage = usage
        self.fail_times = fail_times
        self.block_first = block_first
        self.calls = 0
        self.cancelled = 0
        self.started: asyncio.Event | None = None
        self.release: asyncio.Event | None = None

    def estimate_request_usage(self, messages: Sequence[ChatMessage], tools: Sequence[ToolDefinition]):
        del messages, tools
        return self.usage

    async def complete_with_tools(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[ToolDefinition],
        *,
        timeout_seconds: float | None = None,
    ) -> ToolCallingCompletion:
        del messages, tools, timeout_seconds
        self.calls += 1
        if self.started is not None:
            self.started.set()
        try:
            if self.block_first and self.calls == 1 and self.release is not None:
                await self.release.wait()
            elif self.delay:
                await asyncio.sleep(self.delay)
            if self.calls <= self.fail_times:
                raise AIProviderTransientError("AI-провайдер вернул ошибку HTTP 503.")
            if self.responses:
                return self.responses.pop(0)
            return ToolCallingCompletion(content="Готово.", tool_calls=(), usage=self.usage)
        except asyncio.CancelledError:
            self.cancelled += 1
            raise


def _settings(tmp_path: Path, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "ai_provider": "mock",
        "openai_api_key": None,
        "database_path": str(tmp_path / "cancel.sqlite3"),
        "monitoring_scheduler_enabled": False,
        "cache_enabled": False,
        "user_rate_limit_requests": 0,
    }
    values.update(overrides)
    return Settings(**values)


async def _wait_until(predicate, timeout: float = 2.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not predicate():
        if loop.time() >= deadline:
            raise AssertionError("condition timed out")
        await asyncio.sleep(0.01)


def test_cancel_active_chat_releases_slot_budget_and_records_cancelled_telemetry(
    tmp_path: Path,
) -> None:
    pricing = json.dumps(
        {"mock/slow-model": {"input_per_million": 1.0, "output_per_million": 2.0, "currency": "USD"}}
    )
    provider = SlowProvider(
        delay=5.0,
        usage=ModelUsage(input_tokens=1000, output_tokens=500, total_tokens=1500),
    )
    app = create_app(
        settings=_settings(
            tmp_path,
            service_daily_budget=0.003,
            service_daily_budget_currency="USD",
            model_pricing_json=pricing,
        ),
        agent_provider=provider,
    )
    service = app.state.agent_service
    telemetry = app.state.telemetry
    limits = app.state.limits

    async def scenario() -> None:
        provider.started = asyncio.Event()
        context = telemetry.start_context("agent_chat")
        task = asyncio.create_task(
            service.chat(
                message="Привет",
                client_id="cancel-client",
                telemetry_context=context,
            )
        )
        await asyncio.wait_for(provider.started.wait(), timeout=2.0)
        assert limits.get_budget_status().reserved_cost == pytest.approx(0.002)

        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        assert provider.cancelled == 1
        assert app.state.concurrency.active_calls == 0
        status = limits.get_budget_status()
        assert status.reserved_cost == 0.0
        # AUD-02: отмена после старта внешнего вызова консервативно списывает
        # ожидаемую стоимость резерва и фиксирует неизвестную стоимость.
        assert status.spent_cost == pytest.approx(0.002)
        assert status.unknown_cost_calls == 1
        assert status.known_cost_calls == 0
        with sqlite3.connect(tmp_path / "cancel.sqlite3") as con:
            hold_rows = con.execute(
                "SELECT status FROM daily_budget_holds"
            ).fetchall()
        assert hold_rows == [("committed",)]
        with sqlite3.connect(tmp_path / "cancel.sqlite3") as con:
            rows = con.execute(
                "SELECT status, error_type, input_tokens FROM telemetry_model_calls WHERE request_id = ?",
                (context.request_id,),
            ).fetchall()
        assert rows == [("error", "request_cancelled", None)]

    asyncio.run(scenario())


def test_cancel_prevents_retry(tmp_path: Path) -> None:
    provider = SlowProvider(delay=5.0, fail_times=10)
    app = create_app(
        settings=_settings(tmp_path, ai_max_retries=3, ai_retry_backoff_seconds=0.0),
        agent_provider=provider,
    )

    async def scenario() -> None:
        provider.started = asyncio.Event()
        task = asyncio.create_task(
            app.state.agent_service.chat(message="Привет", client_id="retry-client")
        )
        await asyncio.wait_for(provider.started.wait(), timeout=2.0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert provider.calls == 1
        assert provider.cancelled == 1

    asyncio.run(scenario())


def test_cancel_before_generation_in_queue_releases_waiter(tmp_path: Path) -> None:
    provider = SlowProvider(block_first=True)
    app = create_app(
        settings=_settings(
            tmp_path,
            ai_max_concurrency=1,
            ai_queue_max_size=1,
            ai_queue_timeout_seconds=5.0,
        ),
        agent_provider=provider,
    )
    service = app.state.agent_service
    concurrency = app.state.concurrency

    async def scenario() -> None:
        provider.started = asyncio.Event()
        provider.release = asyncio.Event()
        first = asyncio.create_task(service.chat(message="Первый", client_id="queue-a"))
        await asyncio.wait_for(provider.started.wait(), timeout=2.0)
        second = asyncio.create_task(service.chat(message="Второй", client_id="queue-b"))
        await _wait_until(lambda: concurrency.queue_depth == 1)
        assert concurrency.active_calls == 1
        second.cancel()
        with pytest.raises(asyncio.CancelledError):
            await second
        assert concurrency.queue_depth == 0
        assert concurrency.active_calls == 1
        assert provider.calls == 1
        provider.release.set()
        result = await asyncio.wait_for(first, timeout=2.0)
        assert result.status == "completed"
        assert concurrency.active_calls == 0
        assert provider.calls == 1

    asyncio.run(scenario())


def test_cancel_one_session_does_not_affect_another(tmp_path: Path) -> None:
    provider = SlowProvider(delay=0.2)
    app = create_app(settings=_settings(tmp_path), agent_provider=provider)
    service = app.state.agent_service

    async def scenario() -> None:
        first = asyncio.create_task(service.chat(message="Первый", client_id="session-a"))
        second = asyncio.create_task(service.chat(message="Второй", client_id="session-b"))
        await _wait_until(lambda: provider.calls == 2)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        result = await asyncio.wait_for(second, timeout=2.0)
        assert result.status == "completed"
        assert app.state.concurrency.active_calls == 0
        assert provider.cancelled == 1

    asyncio.run(scenario())


def test_cancel_during_tool_calling_does_not_create_confirmation_or_save(
    tmp_path: Path,
) -> None:
    # Первый вызов просит read-only инструмент, второй — медленный; отмена во время
    # второго вызова не должна оставлять неподтверждённых действий.
    tool_turn = ToolCallingCompletion(
        content=None,
        tool_calls=(
            ToolCallRequest(
                id="call-1",
                name="translate_text",
                arguments_json=json.dumps({"text": "мама"}, ensure_ascii=False),
            ),
        ),
    )
    provider = SlowProvider(delay=5.0)
    provider.responses = [tool_turn]
    app = create_app(settings=_settings(tmp_path), agent_provider=provider)
    service = app.state.agent_service

    async def scenario() -> None:
        provider.started = asyncio.Event()
        task = asyncio.create_task(
            service.chat(message="Переведи мама", client_id="tool-client")
        )
        # Первый ответ provider отдастся только после delay=5s; уменьшим ожидание.
        provider.delay = 0.05
        await asyncio.sleep(0.08)
        provider.delay = 5.0
        await _wait_until(lambda: provider.calls >= 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        with sqlite3.connect(tmp_path / "cancel.sqlite3") as con:
            assert con.execute("SELECT COUNT(*) FROM pending_actions").fetchone()[0] == 0
            assert con.execute("SELECT COUNT(*) FROM translations").fetchone()[0] == 0
        assert app.state.concurrency.active_calls == 0

    asyncio.run(scenario())


def test_cancel_before_pending_save_action_creates_nothing(tmp_path: Path) -> None:
    save_turn = ToolCallingCompletion(
        content=None,
        tool_calls=(
            ToolCallRequest(
                id="call-save",
                name="save_translation",
                arguments_json=json.dumps(
                    {"text": "мама", "direction": "to_salty"}, ensure_ascii=False
                ),
            ),
        ),
    )
    provider = SlowProvider(delay=5.0, responses=[save_turn])
    app = create_app(settings=_settings(tmp_path), agent_provider=provider)

    async def scenario() -> None:
        provider.started = asyncio.Event()
        task = asyncio.create_task(
            app.state.agent_service.chat(
                message="Сохрани мама", client_id="save-cancel-client"
            )
        )
        await asyncio.wait_for(provider.started.wait(), timeout=2.0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        with sqlite3.connect(tmp_path / "cancel.sqlite3") as con:
            assert con.execute("SELECT COUNT(*) FROM pending_actions").fetchone()[0] == 0
            assert con.execute("SELECT COUNT(*) FROM translations").fetchone()[0] == 0
        assert provider.cancelled == 1

    asyncio.run(scenario())


def test_cancelled_confirm_continuation_keeps_confirmed_action(tmp_path: Path) -> None:
    save_turn = ToolCallingCompletion(
        content=None,
        tool_calls=(
            ToolCallRequest(
                id="call-save",
                name="save_translation",
                arguments_json=json.dumps(
                    {"text": "мама", "direction": "to_salty"}, ensure_ascii=False
                ),
            ),
        ),
    )
    provider = SlowProvider(delay=0.0, responses=[save_turn])
    app = create_app(settings=_settings(tmp_path), agent_provider=provider)
    service = app.state.agent_service

    async def scenario() -> None:
        chat_result = await service.chat(
            message="Сохрани мама", client_id="confirm-client"
        )
        pending = chat_result.pending_action
        assert pending is not None
        provider.delay = 5.0
        provider.started = asyncio.Event()
        task = asyncio.create_task(
            service.confirm(
                confirmation_id=pending.confirmation_id,
                client_id="confirm-client",
                approved=True,
                conversation_id=chat_result.conversation_id,
            )
        )
        await asyncio.wait_for(provider.started.wait(), timeout=2.0)
        # Действие уже подтверждено и выполнено; отмена продолжения не откатывает его.
        with sqlite3.connect(tmp_path / "cancel.sqlite3") as con:
            assert con.execute("SELECT COUNT(*) FROM translations WHERE client_id = 'confirm-client'").fetchone()[0] == 1
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        with sqlite3.connect(tmp_path / "cancel.sqlite3") as con:
            assert con.execute("SELECT COUNT(*) FROM translations WHERE client_id = 'confirm-client'").fetchone()[0] == 1
        assert app.state.concurrency.active_calls == 0

    asyncio.run(scenario())


def test_http_disconnect_cancels_generation_and_marks_telemetry(tmp_path: Path) -> None:
    provider = SlowProvider(delay=5.0)
    settings = _settings(tmp_path)
    app = create_app(settings=settings, agent_provider=provider)

    async def scenario() -> None:
        provider.started = asyncio.Event()
        auth = app.state.academy_service.create_agent("disconnect-client")
        body = json.dumps(
            {"message": "Привет", "client_id": "disconnect-client"},
            ensure_ascii=False,
        ).encode("utf-8")
        incoming: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        await incoming.put(
            {
                "type": "http.request",
                "body": body,
                "more_body": False,
            }
        )
        sent: list[dict[str, Any]] = []

        async def receive() -> dict[str, Any]:
            return await incoming.get()

        async def send(message: dict[str, Any]) -> None:
            sent.append(message)

        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/api/agent/chat",
            "raw_path": b"/api/agent/chat",
            "query_string": b"",
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
                (b"host", b"testserver"),
                (b"x-academy-credential", auth["credential"].encode("utf-8")),
            ],
            "client": ("127.0.0.1", 12345),
            "server": ("testserver", 80),
        }
        task = asyncio.create_task(app(scope, receive, send))
        await asyncio.wait_for(provider.started.wait(), timeout=2.0)
        await incoming.put({"type": "http.disconnect"})
        await asyncio.wait_for(task, timeout=3.0)

        assert provider.cancelled == 1
        assert app.state.concurrency.active_calls == 0
        assert app.state.limits.get_budget_status().reserved_cost == 0.0
        with sqlite3.connect(settings.database_path) as con:
            row = con.execute(
                "SELECT status, http_status, error_type FROM telemetry_requests ORDER BY created_at DESC LIMIT 1"
            ).fetchone()
        assert row == ("cancelled", 499, "request_cancelled")

    asyncio.run(scenario())


def test_cancel_before_provider_invocation_releases_reservation_without_cost(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.monitoring import instrumentation
    from app.monitoring.instrumentation import call_model_with_observability

    pricing = json.dumps(
        {"mock/slow-model": {"input_per_million": 1.0, "output_per_million": 2.0, "currency": "USD"}}
    )
    settings = _settings(
        tmp_path,
        service_daily_budget=0.003,
        service_daily_budget_currency="USD",
        model_pricing_json=pricing,
    )
    app = create_app(settings=settings)
    provider = SlowProvider(
        delay=5.0,
        usage=ModelUsage(input_tokens=1000, output_tokens=500, total_tokens=1500),
    )

    async def cancel_before_call(awaitable, timeout):
        del timeout
        if hasattr(awaitable, "close"):
            awaitable.close()
        raise asyncio.CancelledError()

    monkeypatch.setattr(instrumentation.asyncio, "wait_for", cancel_before_call)

    async def scenario() -> None:
        context = app.state.telemetry.start_context("agent_chat")
        with pytest.raises(asyncio.CancelledError):
            await call_model_with_observability(
                telemetry=app.state.telemetry,
                context=context,
                settings=settings,
                provider_name="mock",
                model="slow-model",
                is_mock=True,
                operation="agent_chat",
                call=lambda: provider.complete_with_tools(
                    [ChatMessage(role="user", content="Привет")], []
                ),
                usage_extractor=lambda result: result.usage,
                estimated_usage=ModelUsage(
                    input_tokens=1000, output_tokens=500, total_tokens=1500
                ),
            )
        assert provider.calls == 0
        status = app.state.limits.get_budget_status()
        assert status.reserved_cost == 0.0
        assert status.spent_cost == 0.0
        assert status.unknown_cost_calls == 0
        with sqlite3.connect(tmp_path / "cancel.sqlite3") as con:
            assert con.execute("SELECT status FROM daily_budget_holds").fetchall() == [
                ("released",)
            ]

    asyncio.run(scenario())


def test_cancel_after_external_call_without_reservation_records_unknown_cost(
    tmp_path: Path,
) -> None:
    provider = SlowProvider(delay=5.0, usage=None)
    app = create_app(settings=_settings(tmp_path), agent_provider=provider)

    async def scenario() -> None:
        provider.started = asyncio.Event()
        task = asyncio.create_task(
            app.state.agent_service.chat(message="Привет", client_id="unknown-cost")
        )
        await asyncio.wait_for(provider.started.wait(), timeout=2.0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert provider.calls == 1
        assert provider.cancelled == 1
        status = app.state.limits.get_budget_status()
        assert status.reserved_cost == 0.0
        assert status.spent_cost == 0.0
        assert status.unknown_cost_calls == 1
        assert app.state.concurrency.active_calls == 0

    asyncio.run(scenario())


def test_cancel_concurrent_requests_and_exhausted_budget_not_bypassed(tmp_path: Path) -> None:
    from app.reliability.limits import BudgetExceededError

    pricing = json.dumps(
        {"mock/slow-model": {"input_per_million": 1.0, "output_per_million": 2.0, "currency": "USD"}}
    )
    provider = SlowProvider(
        delay=5.0,
        usage=ModelUsage(input_tokens=1000, output_tokens=500, total_tokens=1500),
    )
    app = create_app(
        settings=_settings(
            tmp_path,
            service_daily_budget=0.004,
            service_daily_budget_currency="USD",
            model_pricing_json=pricing,
        ),
        agent_provider=provider,
    )
    service = app.state.agent_service
    limits = app.state.limits

    async def scenario() -> None:
        first = asyncio.create_task(service.chat(message="Первый", client_id="conc-a"))
        second = asyncio.create_task(service.chat(message="Второй", client_id="conc-b"))
        await _wait_until(lambda: provider.calls == 2)
        assert limits.get_budget_status().reserved_cost == pytest.approx(0.004)
        first.cancel()
        second.cancel()
        results = await asyncio.gather(first, second, return_exceptions=True)
        assert all(isinstance(item, asyncio.CancelledError) for item in results)
        assert app.state.concurrency.active_calls == 0
        status = limits.get_budget_status()
        assert status.reserved_cost == 0.0
        assert status.spent_cost == pytest.approx(0.004)
        assert status.unknown_cost_calls == 2
        assert status.exhausted is True
        with sqlite3.connect(tmp_path / "cancel.sqlite3") as con:
            assert con.execute(
                "SELECT COUNT(*) FROM daily_budget_holds WHERE status = 'reserved'"
            ).fetchone()[0] == 0
            assert con.execute(
                "SELECT COUNT(*) FROM daily_budget_holds WHERE status = 'committed'"
            ).fetchone()[0] == 2
        # Исчерпанный отменёнными вызовами бюджет не обходится новым запросом.
        with pytest.raises(BudgetExceededError):
            await service.chat(message="Третий", client_id="conc-c")
        assert provider.calls == 2
        assert app.state.concurrency.active_calls == 0

    asyncio.run(scenario())


def test_repeated_cancel_and_repeated_settle_do_not_double_charge(tmp_path: Path) -> None:
    pricing = json.dumps(
        {"mock/slow-model": {"input_per_million": 1.0, "output_per_million": 2.0, "currency": "USD"}}
    )
    provider = SlowProvider(
        delay=5.0,
        usage=ModelUsage(input_tokens=1000, output_tokens=500, total_tokens=1500),
    )
    app = create_app(
        settings=_settings(
            tmp_path,
            service_daily_budget=0.01,
            service_daily_budget_currency="USD",
            model_pricing_json=pricing,
        ),
        agent_provider=provider,
    )
    limits = app.state.limits

    async def scenario() -> None:
        provider.started = asyncio.Event()
        task = asyncio.create_task(
            app.state.agent_service.chat(message="Привет", client_id="repeat-cancel")
        )
        await asyncio.wait_for(provider.started.wait(), timeout=2.0)
        task.cancel()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        # Повторная отмена уже завершённой задачи не запускает списание снова.
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        status = limits.get_budget_status()
        assert status.spent_cost == pytest.approx(0.002)
        assert status.unknown_cost_calls == 1
        # Идемпотентность settle на уровне хранилища.
        hold_id = limits.reserve_budget(0.002, "USD")
        assert hold_id is not None
        assert limits.settle_cancelled_reservation(hold_id) is True
        assert limits.settle_cancelled_reservation(hold_id) is False
        after_settle = limits.get_budget_status()
        assert after_settle.spent_cost == pytest.approx(0.004)
        assert after_settle.unknown_cost_calls == 2

    asyncio.run(scenario())


def test_known_usage_is_charged_by_actual_cost_without_unknown_marker(tmp_path: Path) -> None:
    pricing = json.dumps(
        {"mock/slow-model": {"input_per_million": 1.0, "output_per_million": 2.0, "currency": "USD"}}
    )
    provider = SlowProvider(
        delay=0.01,
        usage=ModelUsage(input_tokens=1000, output_tokens=500, total_tokens=1500),
    )
    app = create_app(
        settings=_settings(
            tmp_path,
            service_daily_budget=0.01,
            service_daily_budget_currency="USD",
            model_pricing_json=pricing,
        ),
        agent_provider=provider,
    )

    async def scenario() -> None:
        result = await app.state.agent_service.chat(message="Привет", client_id="known-usage")
        assert result.status == "completed"
        status = app.state.limits.get_budget_status()
        assert status.reserved_cost == 0.0
        assert status.spent_cost == pytest.approx(0.002)
        assert status.known_cost_calls == 1
        assert status.unknown_cost_calls == 0
        with sqlite3.connect(tmp_path / "cancel.sqlite3") as con:
            assert con.execute(
                "SELECT COUNT(*) FROM daily_budget_holds WHERE status = 'reserved'"
            ).fetchone()[0] == 0
            assert con.execute(
                "SELECT COUNT(*) FROM daily_budget_holds WHERE status = 'committed'"
            ).fetchone()[0] == 1

    asyncio.run(scenario())
