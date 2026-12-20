"""Тесты backend AI-агента SaltTalk (Day32 M2)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict, ValidationError

from app.agent import AgentRunner, ToolRegistry, ToolSpec, build_default_tool_registry
from app.ai import (
    AINotConfiguredError,
    AIProviderError,
    ChatMessage,
    ToolCallingCompletion,
    ToolCallingProvider,
    ToolCallRequest,
    ToolDefinition,
)
from app.config import (
    AGENT_DEADLINE_SECONDS_LIMIT,
    Settings,
    load_settings,
)
from app.main import create_app
from app.salt import decode_salty, encode_salty
from conftest import AuthAutoTestClient


class ScriptedProvider(ToolCallingProvider):
    """Управляемый mock-провайдер: не вызывает модель, отдаёт заранее заданные ответы."""

    name = "mock"
    model = "scripted-agent-v1"
    is_mock = True

    def __init__(
        self,
        responses: Sequence[ToolCallingCompletion] | None = None,
        *,
        error: Exception | None = None,
        on_call: Any = None,
        delay: float = 0.0,
    ) -> None:
        self.responses = list(responses or [])
        self.error = error
        self._on_call = on_call
        self.delay = delay
        self.calls: list[dict[str, Any]] = []

    @property
    def notice(self) -> str:
        return "Скриптовый mock-провайдер для тестов: AI-модель не вызывалась."

    async def complete_with_tools(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[ToolDefinition],
        *,
        timeout_seconds: float | None = None,
    ) -> ToolCallingCompletion:
        self.calls.append(
            {
                "messages": tuple(messages),
                "tools": tuple(tools),
                "timeout_seconds": timeout_seconds,
            }
        )
        if self._on_call is not None:
            self._on_call(len(self.calls))
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error is not None:
            raise self.error
        if not self.responses:
            return ToolCallingCompletion(content="Готово.", tool_calls=())
        return self.responses.pop(0)


def tool_call(call_id: str, name: str, arguments: dict[str, Any] | str) -> ToolCallRequest:
    if isinstance(arguments, str):
        arguments_json = arguments
    else:
        arguments_json = json.dumps(arguments, ensure_ascii=False)
    return ToolCallRequest(id=call_id, name=name, arguments_json=arguments_json)


def tool_turn(
    call_id: str,
    name: str,
    arguments: dict[str, Any] | str,
    *,
    content: str | None = None,
) -> ToolCallingCompletion:
    return ToolCallingCompletion(
        content=content,
        tool_calls=(tool_call(call_id, name, arguments),),
    )


def final_turn(content: str) -> ToolCallingCompletion:
    return ToolCallingCompletion(content=content, tool_calls=())


def chat(
    provider: ToolCallingProvider | None = None,
    message: str = "Переведи «Мама мыла раму!» на солёный язык",
    *,
    settings: Settings | None = None,
    registry: ToolRegistry | None = None,
    history: list[dict[str, str]] | None = None,
):
    resolved_settings = settings or Settings(ai_provider="mock", openai_api_key=None, cache_enabled=False, user_rate_limit_requests=0)
    app = create_app(
        settings=resolved_settings,
        agent_provider=provider,
        agent_registry=registry,
    )
    payload: dict[str, Any] = {"message": message}
    if history is not None:
        payload["history"] = history
    with AuthAutoTestClient(app) as client:
        return client.post("/api/agent/chat", json=payload)


@pytest.fixture
def mock_client() -> TestClient:
    settings = Settings(ai_provider="mock", openai_api_key=None, cache_enabled=False, user_rate_limit_requests=0)
    with AuthAutoTestClient(create_app(settings=settings)) as client:
        yield client


# 1. Успешный вызов translate_text через mock-сценарий.
def test_mock_agent_translate_text_success(mock_client: TestClient) -> None:
    payload = {"message": "Переведи «Мама мыла раму!» на солёный язык"}
    response = mock_client.post("/api/agent/chat", json=payload)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"
    assert body["provider"] == "mock"
    assert body["model"] == "mock-salt-v1"
    assert body["is_mock"] is True
    assert "Mock-режим агента" in body["notice"]
    assert "AI-модель не вызывалась" in body["notice"]
    assert body["message"] == (
        "Перевод на солёный язык: " + encode_salty("Мама мыла раму!")
    )
    assert len(body["tool_calls"]) == 1
    trace = body["tool_calls"][0]
    assert trace["tool"] == "translate_text"
    assert trace["status"] == "ok"
    assert trace["arguments"] == {"text": "Мама мыла раму!"}
    assert trace["result"]["translated"] == encode_salty("Мама мыла раму!")
    assert trace["result"]["direction"] == "to_salty"
    assert trace["error"] is None

    repeated = mock_client.post("/api/agent/chat", json=payload)
    assert repeated.status_code == 200
    assert repeated.json() == body


# 2. Успешный вызов decode_text.
def test_mock_agent_decode_text_success(mock_client: TestClient) -> None:
    salty = encode_salty("Мама мыла раму!")
    response = mock_client.post(
        "/api/agent/chat",
        json={"message": f"Декодируй «{salty}»"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"
    assert body["message"] == "Перевод на обычный язык: Мама мыла раму!"
    assert len(body["tool_calls"]) == 1
    trace = body["tool_calls"][0]
    assert trace["tool"] == "decode_text"
    assert trace["status"] == "ok"
    assert trace["result"] == {
        "text": salty,
        "translated": decode_salty(salty),
        "direction": "from_salty",
    }


# 3. Два последовательных вызова разных инструментов.
def test_mock_agent_sequential_two_different_tools(mock_client: TestClient) -> None:
    response = mock_client.post(
        "/api/agent/chat",
        json={"message": "Переведи «Мама мыла раму!» на солёный и верни обратно"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"
    assert [trace["tool"] for trace in body["tool_calls"]] == [
        "translate_text",
        "decode_text",
    ]
    assert [trace["id"] for trace in body["tool_calls"]] == [
        "mock-call-1",
        "mock-call-2",
    ]
    assert all(trace["status"] == "ok" for trace in body["tool_calls"])
    assert body["tool_calls"][1]["arguments"]["text"] == (
        body["tool_calls"][0]["result"]["translated"]
    )
    assert body["tool_calls"][1]["result"]["translated"] == "Мама мыла раму!"
    assert "Масамаса мысыласа расамусу!" in body["message"]
    assert "Обратный перевод: Мама мыла раму!" in body["message"]


# 4. Результат инструмента возвращается модели как tool-сообщение.
def test_tool_result_is_passed_back_to_model() -> None:
    provider = ScriptedProvider(
        [
            tool_turn("call-1", "translate_text", {"text": "мама"}),
            final_turn("Готово: масамаса"),
        ]
    )
    response = chat(provider, "Переведи мама")
    assert response.status_code == 200

    assert len(provider.calls) == 2
    first_messages = provider.calls[0]["messages"]
    assert [message.role for message in first_messages] == ["system", "user"]
    assert first_messages[-1].content == "Переведи мама"
    tools = provider.calls[0]["tools"]
    assert [tool.name for tool in tools] == [
        "translate_text",
        "decode_text",
        "search_knowledge",
        "get_translation_history",
        "count_translations",
        "save_translation",
        "monitoring_observer",
    ]
    assert tools[0].parameters["additionalProperties"] is False
    assert tools[0].parameters["required"] == ["text"]
    assert provider.calls[0]["timeout_seconds"] is not None
    assert 0 < provider.calls[0]["timeout_seconds"] <= 30.0

    second_messages = provider.calls[1]["messages"]
    assert [message.role for message in second_messages] == [
        "system",
        "user",
        "assistant",
        "tool",
    ]
    assistant = second_messages[2]
    assert assistant.tool_calls[0].id == "call-1"
    assert assistant.tool_calls[0].name == "translate_text"
    tool_message = second_messages[3]
    assert tool_message.role == "tool"
    assert tool_message.tool_call_id == "call-1"
    tool_payload = json.loads(tool_message.content or "")
    assert tool_payload == {
        "ok": True,
        "data": {
            "text": "мама",
            "translated": "масамаса",
            "direction": "to_salty",
        },
    }

    body = response.json()
    assert body["status"] == "completed"
    assert body["message"] == "Готово: масамаса"
    assert body["tool_calls"][0]["status"] == "ok"
    assert body["is_mock"] is True


# 5. Неизвестный инструмент не исполняется, ошибка возвращается модели.
def test_unknown_tool_returns_structured_error_to_model() -> None:
    provider = ScriptedProvider(
        [
            tool_turn("call-1", "os_system", {"command": "rm -rf /"}),
            final_turn("Не удалось выполнить действие: инструмент недоступен."),
        ]
    )
    response = chat(provider, "Запусти команду")
    assert response.status_code == 200

    tool_message = provider.calls[1]["messages"][-1]
    assert tool_message.role == "tool"
    payload = json.loads(tool_message.content or "")
    assert payload["ok"] is False
    assert payload["error"]["code"] == "unknown_tool"
    assert "rm -rf" not in tool_message.content  # аргументы не исполняются и не дублируются
    body = response.json()
    assert body["status"] == "completed"
    assert body["tool_calls"][0]["status"] == "error"
    assert body["tool_calls"][0]["tool"] == "os_system"
    assert body["tool_calls"][0]["result"] is None
    assert body["tool_calls"][0]["arguments"] == {}
    assert build_default_tool_registry().names == (
        "translate_text",
        "decode_text",
        "search_knowledge",
        "get_translation_history",
        "count_translations",
        "save_translation",
    )


# 6. Некорректные аргументы (включая невалидный JSON и не-объект) не исполняются.
class SpyArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str


def _spy_registry(tool_name: str = "translate_text") -> tuple[ToolRegistry, list[Any], list[str]]:
    called_arguments: list[Any] = []
    events: list[str] = []

    def handler(arguments: SpyArgs) -> dict[str, Any]:
        called_arguments.append(arguments)
        events.append("handler_called")
        return {"translated": arguments.text}

    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            name=tool_name,
            description="spy tool",
            args_model=SpyArgs,
            handler=handler,
        )
    )
    return registry, called_arguments, events


@pytest.mark.parametrize(
    ("raw_arguments", "expected_code"),
    [
        ("{}", "invalid_arguments"),
        (json.dumps({"text": 123}), "invalid_arguments"),
        ("not json", "invalid_arguments_json"),
        (json.dumps(["мама"]), "invalid_arguments"),
    ],
)
def test_invalid_arguments_returned_to_model(
    raw_arguments: str,
    expected_code: str,
) -> None:
    registry, called, events = _spy_registry()
    provider = ScriptedProvider(
        [
            tool_turn("call-1", "translate_text", raw_arguments),
            final_turn("Инструмент вернул ошибку аргументов."),
        ]
    )
    response = chat(provider, "Переведи", registry=registry)
    assert response.status_code == 200

    payload = json.loads(provider.calls[1]["messages"][-1].content or "")
    assert payload["ok"] is False
    assert payload["error"]["code"] == expected_code
    assert called == []
    assert events == []
    body = response.json()
    assert body["tool_calls"][0]["status"] == "error"
    assert body["tool_calls"][0]["result"] is None
    assert body["message"] == "Инструмент вернул ошибку аргументов."


# 7. Лишние поля запрещены extra="forbid".
def test_extra_fields_are_rejected_and_handler_not_executed() -> None:
    registry, called, events = _spy_registry()
    provider = ScriptedProvider(
        [
            tool_turn("call-1", "translate_text", {"text": "мама", "extra": "no"}),
            final_turn("Некорректные аргументы."),
        ]
    )
    response = chat(provider, "Переведи", registry=registry)
    assert response.status_code == 200

    payload = json.loads(provider.calls[1]["messages"][-1].content or "")
    assert payload["ok"] is False
    assert payload["error"]["code"] == "invalid_arguments"
    assert "extra" in payload["error"]["message"]
    assert called == []
    assert events == []
    assert response.json()["tool_calls"][0]["status"] == "error"


# 8. Исключение обработчика превращается в структурированную ошибку без утечки деталей.
def test_handler_exception_returns_structured_error_without_secret() -> None:
    called: list[int] = []

    def failing_handler(arguments: SpyArgs) -> dict[str, Any]:
        called.append(1)
        raise RuntimeError("SECRET_HANDLER_DETAIL")

    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            name="translate_text",
            description="failing tool",
            args_model=SpyArgs,
            handler=failing_handler,
        )
    )
    provider = ScriptedProvider(
        [
            tool_turn("call-1", "translate_text", {"text": "мама"}),
            final_turn("Не удалось выполнить инструмент."),
        ]
    )
    response = chat(provider, "Переведи", registry=registry)
    assert response.status_code == 200
    assert called == [1]

    payload = json.loads(provider.calls[1]["messages"][-1].content or "")
    assert payload == {
        "ok": False,
        "error": {
            "code": "tool_execution_error",
            "message": "Ошибка выполнения инструмента.",
        },
    }
    body = response.json()
    assert body["status"] == "completed"
    assert body["tool_calls"][0]["status"] == "error"
    assert body["tool_calls"][0]["result"] is None
    assert "SECRET_HANDLER_DETAIL" not in response.text
    assert "SECRET_HANDLER_DETAIL" not in json.dumps(provider.calls[1]["messages"][-1].content)


# 9. Ошибка провайдера и отсутствие деталей/секретов в ответе.
@pytest.mark.parametrize(
    ("error", "status_code", "expected_detail"),
    [
        (
            AIProviderError("AI-провайдер вернул ошибку HTTP 500."),
            502,
            "AI-провайдер вернул ошибку HTTP 500.",
        ),
        (
            AINotConfiguredError(
                "AI-провайдер openai не настроен: задайте OPENAI_API_KEY на backend "
                "или используйте AI_PROVIDER=mock."
            ),
            503,
            "AI-провайдер openai не настроен",
        ),
        (
            RuntimeError("SECRET_PROVIDER_DETAIL test-secret-value"),
            502,
            "AI-провайдер вернул ошибку.",
        ),
    ],
)
def test_provider_error_maps_and_does_not_leak_secret(
    error: Exception,
    status_code: int,
    expected_detail: str,
) -> None:
    provider = ScriptedProvider(error=error)
    response = chat(provider, "Привет")
    assert response.status_code == status_code
    detail = response.json()["detail"]
    assert expected_detail in detail
    assert "SECRET_PROVIDER_DETAIL" not in response.text
    assert "test-secret-value" not in response.text


# 10. Достижение лимита вызовов инструментов.
def test_tool_call_limit_stops_loop() -> None:
    settings = Settings(
        cache_enabled=False, user_rate_limit_requests=0,
        ai_provider="mock",
        openai_api_key=None,
        agent_max_tool_calls=2,
        agent_max_model_turns=10,
    )
    provider = ScriptedProvider(
        [tool_turn(f"call-{index}", "translate_text", {"text": "мама"}) for index in range(5)]
    )
    response = chat(provider, "Переводи", settings=settings)
    assert response.status_code == 200

    body = response.json()
    assert body["status"] == "tool_call_limit"
    assert "лимит вызовов инструментов" in body["message"]
    assert len(provider.calls) == 3
    assert len(body["tool_calls"]) == 2
    assert all(trace["status"] == "ok" for trace in body["tool_calls"])


def test_multiple_tool_calls_in_one_response_respect_limit() -> None:
    settings = Settings(
        cache_enabled=False, user_rate_limit_requests=0,
        ai_provider="mock",
        openai_api_key=None,
        agent_max_tool_calls=2,
        agent_max_model_turns=5,
    )
    provider = ScriptedProvider(
        [
            ToolCallingCompletion(
                content=None,
                tool_calls=(
                    tool_call("call-1", "translate_text", {"text": "мама"}),
                    tool_call("call-2", "decode_text", {"text": "масамаса"}),
                    tool_call("call-3", "translate_text", {"text": "рама"}),
                ),
            )
        ]
    )
    response = chat(provider, "Переведи всё", settings=settings)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "tool_call_limit"
    assert body["tool_calls"] == []
    assert len(provider.calls) == 1


# 11. Достижение лимита обращений к модели.
def test_model_turn_limit_stops_loop() -> None:
    settings = Settings(
        cache_enabled=False, user_rate_limit_requests=0,
        ai_provider="mock",
        openai_api_key=None,
        agent_max_tool_calls=10,
        agent_max_model_turns=2,
    )
    provider = ScriptedProvider(
        [tool_turn(f"call-{index}", "translate_text", {"text": "мама"}) for index in range(5)]
    )
    response = chat(provider, "Переводи", settings=settings)
    assert response.status_code == 200

    body = response.json()
    assert body["status"] == "model_turn_limit"
    assert "лимит обращений к модели" in body["message"]
    assert len(provider.calls) == 2
    assert len(body["tool_calls"]) == 2


# 12. Превышение общего deadline.
class ManualClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_deadline_exceeded_stops_loop_without_tool_execution() -> None:
    clock = ManualClock()

    def advance_after_model_call(_: int) -> None:
        clock.now += 2.0

    provider = ScriptedProvider(
        [tool_turn("call-1", "translate_text", {"text": "мама"})],
        on_call=advance_after_model_call,
    )
    settings = Settings(
        cache_enabled=False, user_rate_limit_requests=0,
        ai_provider="mock",
        openai_api_key=None,
        agent_deadline_seconds=1.0,
    )
    runner = AgentRunner(
        provider=provider,
        registry=build_default_tool_registry(),
        settings=settings,
        clock=clock,
    )
    outcome = asyncio.run(runner.run("Переведи мама"))

    assert outcome.status == "deadline_exceeded"
    assert "срок выполнения" in outcome.message
    assert outcome.tool_calls == ()
    assert len(provider.calls) == 1
    assert provider.calls[0]["timeout_seconds"] == 1.0


# 13. Существующие endpoint'ы и /health продолжают работать без изменений.
def test_existing_endpoints_unchanged_with_agent_enabled(mock_client: TestClient) -> None:
    health = mock_client.get("/health")
    assert health.status_code == 200
    health_body = health.json()
    assert health_body["status"] == "ok"
    assert health_body["service"] == "salttalk-api"
    assert health_body["ai"]["provider"] == "mock"
    assert health_body["ai"]["is_mock"] is True

    translated = mock_client.post("/api/translate", json={"text": "Мама мыла раму!"})
    assert translated.status_code == 200
    assert translated.json() == {
        "text": "Мама мыла раму!",
        "translated": encode_salty("Мама мыла раму!"),
        "direction": "to_salty",
    }

    decoded = mock_client.post(
        "/api/translate/decode",
        json={"text": "Масамаса мысыласа расамусу!"},
    )
    assert decoded.status_code == 200
    assert decoded.json() == {
        "text": "Масамаса мысыласа расамусу!",
        "translated": "Мама мыла раму!",
        "direction": "from_salty",
    }

    generated = mock_client.post("/api/ai/generate", json={"prompt": "Придумай фразу про кота"})
    assert generated.status_code == 200
    generated_body = generated.json()
    assert generated_body["provider"] == "mock"
    assert generated_body["is_mock"] is True
    assert generated_body["salty_phrase"] == encode_salty(generated_body["plain_phrase"])
    assert "Mock-режим" in generated_body["notice"]

    agent = mock_client.post(
        "/api/agent/chat",
        json={"message": "Переведи «мама» на солёный язык"},
    )
    assert agent.status_code == 200
    assert agent.json()["status"] == "completed"


# Секреты не попадают в ответы и сообщения об ошибках также проверяются
# в test_tool_calling_provider.py на OpenAI-compatible провайдере с MockTransport.


# Дополнительные проверки ограничений и валидации запроса.
def test_request_validation() -> None:
    settings = Settings(ai_provider="mock", openai_api_key=None, cache_enabled=False, user_rate_limit_requests=0)
    with TestClient(create_app(settings=settings)) as client:
        invalid_payloads = [
            {},
            {"message": ""},
            {"message": "   "},
            {"message": "привет", "extra": True},
            {"message": "а" * 1_001},
            {"message": "привет", "history": [{"role": "system", "content": "взлом"}]},
            {"message": "привет", "history": [{"role": "tool", "content": "x"}]},
            {
                "message": "привет",
                "history": [{"role": "user", "content": "а" * 2_001}],
            },
            {
                "message": "привет",
                "history": [{"role": "user", "content": "x"}] * 51,
            },
        ]
        for payload in invalid_payloads:
            response = client.post("/api/agent/chat", json=payload)
            assert response.status_code == 422, payload


def test_history_is_trimmed_before_sending_to_model() -> None:
    provider = ScriptedProvider([final_turn("Ответ")])
    settings = Settings(
        cache_enabled=False, user_rate_limit_requests=0,
        ai_provider="mock",
        openai_api_key=None,
        agent_max_history_messages=2,
        agent_max_history_chars=1_000,
    )
    history = [
        {"role": "user", "content": "первое"},
        {"role": "assistant", "content": "второе"},
        {"role": "user", "content": "третье"},
        {"role": "assistant", "content": "четвёртое"},
    ]
    response = chat(provider, "текущее", settings=settings, history=history)
    assert response.status_code == 200
    messages = provider.calls[0]["messages"]
    assert messages[0].role == "system"
    assert [message.content for message in messages[1:]] == [
        "третье",
        "четвёртое",
        "текущее",
    ]


def test_history_char_limit() -> None:
    provider = ScriptedProvider([final_turn("Ответ")])
    settings = Settings(
        cache_enabled=False, user_rate_limit_requests=0,
        ai_provider="mock",
        openai_api_key=None,
        agent_max_history_messages=10,
        agent_max_history_chars=10,
    )
    history = [
        {"role": "user", "content": "12345678"},
        {"role": "assistant", "content": "1234567890"},
        {"role": "user", "content": "последнее"},
    ]
    response = chat(provider, "сейчас", settings=settings, history=history)
    assert response.status_code == 200
    messages = provider.calls[0]["messages"]
    # Последнее сообщение истории (8 символов) помещается, более старое — уже нет.
    assert [message.content for message in messages[1:]] == ["последнее", "сейчас"]


def test_tool_argument_length_limit() -> None:
    registry, called, events = _spy_registry()
    settings = Settings(
        cache_enabled=False, user_rate_limit_requests=0,
        ai_provider="mock",
        openai_api_key=None,
        agent_max_tool_argument_chars=50,
    )
    raw_arguments = json.dumps({"text": "а" * 100}, ensure_ascii=False)
    provider = ScriptedProvider(
        [
            tool_turn("call-1", "translate_text", raw_arguments),
            final_turn("Аргументы слишком большие."),
        ]
    )
    response = chat(provider, "Переведи", settings=settings, registry=registry)
    assert response.status_code == 200
    payload = json.loads(provider.calls[1]["messages"][-1].content or "")
    assert payload["ok"] is False
    assert payload["error"]["code"] == "arguments_too_large"
    assert called == []
    assert events == []
    assert response.json()["tool_calls"][0]["status"] == "error"


def test_tool_result_size_limit() -> None:
    settings = Settings(
        cache_enabled=False, user_rate_limit_requests=0,
        ai_provider="mock",
        openai_api_key=None,
        agent_max_tool_result_chars=120,
    )
    provider = ScriptedProvider(
        [
            tool_turn("call-1", "translate_text", {"text": "а" * 100}),
            final_turn("Результат инструмента слишком большой."),
        ]
    )
    response = chat(provider, "Переведи", settings=settings)
    assert response.status_code == 200
    payload = json.loads(provider.calls[1]["messages"][-1].content or "")
    assert payload["ok"] is False
    assert payload["error"]["code"] == "result_too_large"
    body = response.json()
    assert body["tool_calls"][0]["status"] == "error"
    assert body["tool_calls"][0]["result"] is None
    assert "translated" not in json.dumps(body["tool_calls"][0], ensure_ascii=False)


def test_non_read_only_tool_is_refused_in_m2() -> None:
    called: list[int] = []

    def handler(arguments: SpyArgs) -> dict[str, Any]:
        called.append(1)
        return {"saved": True}

    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            name="write_tool",
            description="write tool not allowed in M2",
            args_model=SpyArgs,
            handler=handler,
            read_only=False,
        )
    )
    provider = ScriptedProvider(
        [
            tool_turn("call-1", "write_tool", {"text": "мама"}),
            final_turn("Изменяющие инструменты недоступны."),
        ]
    )
    response = chat(provider, "Сохрани", registry=registry)
    assert response.status_code == 200
    payload = json.loads(provider.calls[1]["messages"][-1].content or "")
    assert payload["ok"] is False
    assert payload["error"]["code"] == "tool_not_allowed"
    assert called == []
    assert response.json()["tool_calls"][0]["status"] == "error"


def test_agent_openai_without_key_returns_503_not_mock() -> None:
    settings = Settings(ai_provider="openai", openai_api_key=None, cache_enabled=False, user_rate_limit_requests=0)
    with AuthAutoTestClient(create_app(settings=settings)) as client:
        response = client.post(
            "/api/agent/chat",
            json={"message": "Переведи «мама» на солёный язык"},
        )
    assert response.status_code == 503
    detail = response.json()["detail"]
    assert "OPENAI_API_KEY" in detail
    assert "mock" in detail.lower()
    assert response.json().get("provider") is None


def test_mock_agent_clarifies_when_text_missing(mock_client: TestClient) -> None:
    response = mock_client.post(
        "/api/agent/chat",
        json={"message": "Переведи на солёный язык"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"
    assert body["tool_calls"] == []
    assert "Уточните" in body["message"]
    assert body["is_mock"] is True


def test_tool_registry_schema_and_extra_forbid() -> None:
    registry = build_default_tool_registry()
    assert registry.names == (
        "translate_text",
        "decode_text",
        "search_knowledge",
        "get_translation_history",
        "count_translations",
        "save_translation",
    )
    definitions = {definition.name: definition for definition in registry.definitions()}
    assert definitions["translate_text"].parameters["additionalProperties"] is False
    assert definitions["translate_text"].parameters["properties"]["text"]["maxLength"] == 10_000
    assert definitions["decode_text"].parameters["required"] == ["text"]
    assert definitions["search_knowledge"].parameters["additionalProperties"] is False
    assert definitions["get_translation_history"].parameters["additionalProperties"] is False
    assert definitions["count_translations"].parameters["additionalProperties"] is False
    assert definitions["save_translation"].parameters["additionalProperties"] is False
    with pytest.raises(ValidationError):
        registry.get("translate_text").args_model.model_validate(  # type: ignore[union-attr]
            {"text": "мама", "extra": "no"}
        )


def test_agent_config_defaults_validation_and_env() -> None:
    defaults = load_settings({})
    assert defaults.agent_max_tool_calls == 5
    assert defaults.agent_max_model_turns == 6
    assert defaults.agent_deadline_seconds == 30.0
    assert defaults.agent_deadline_seconds < 45.0
    assert defaults.agent_max_history_messages == 20
    assert defaults.agent_max_history_chars == 8_000
    assert defaults.agent_max_tool_argument_chars == 20_000
    assert defaults.agent_max_tool_result_chars == 8_000

    configured = load_settings(
        {
            "AGENT_MAX_TOOL_CALLS": "3",
            "AGENT_MAX_MODEL_TURNS": "4",
            "AGENT_DEADLINE_SECONDS": "12.5",
            "AGENT_MAX_HISTORY_MESSAGES": "7",
            "AGENT_MAX_HISTORY_CHARS": "900",
            "AGENT_MAX_TOOL_ARGUMENT_CHARS": "1234",
            "AGENT_MAX_TOOL_RESULT_CHARS": "567",
        }
    )
    assert configured.agent_max_tool_calls == 3
    assert configured.agent_max_model_turns == 4
    assert configured.agent_deadline_seconds == 12.5
    assert configured.agent_max_history_messages == 7
    assert configured.agent_max_history_chars == 900
    assert configured.agent_max_tool_argument_chars == 1234
    assert configured.agent_max_tool_result_chars == 567

    invalid_envs = [
        {"AGENT_MAX_TOOL_CALLS": "0"},
        {"AGENT_MAX_TOOL_CALLS": "11"},
        {"AGENT_MAX_MODEL_TURNS": "13"},
        {"AGENT_DEADLINE_SECONDS": "0"},
        {"AGENT_DEADLINE_SECONDS": str(AGENT_DEADLINE_SECONDS_LIMIT + 0.1)},
        {"AGENT_DEADLINE_SECONDS": "nan"},
        {"AGENT_MAX_HISTORY_MESSAGES": "51"},
        {"AGENT_MAX_HISTORY_CHARS": "40001"},
        {"AGENT_MAX_TOOL_ARGUMENT_CHARS": "50001"},
        {"AGENT_MAX_TOOL_RESULT_CHARS": "50001"},
        {"AGENT_MAX_TOOL_CALLS": "abc"},
    ]
    for env in invalid_envs:
        with pytest.raises(ValueError):
            load_settings(env)

    with pytest.raises(ValueError):
        Settings(agent_deadline_seconds=45.0)
    with pytest.raises(ValueError):
        Settings(agent_max_tool_calls=0)
