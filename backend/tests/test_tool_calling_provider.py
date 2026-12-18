"""Тесты OpenAI-compatible tool calling протокола с httpx.MockTransport."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest

from app.agent import build_default_tool_registry
from app.ai import (
    AINotConfiguredError,
    AIProviderError,
    ChatMessage,
    OpenAIProvider,
)
from app.config import Settings
from app.main import create_app
from app.salt import decode_salty, encode_salty


def _tool_call_response(
    call_id: str,
    name: str,
    arguments: dict[str, Any] | str,
) -> dict[str, Any]:
    arguments_json = (
        arguments
        if isinstance(arguments, str)
        else json.dumps(arguments, ensure_ascii=False)
    )
    return {
        "choices": [
            {
                "message": {
                    "content": None,
                    "tool_calls": [
                        {
                            "id": call_id,
                            "type": "function",
                            "function": {"name": name, "arguments": arguments_json},
                        }
                    ],
                }
            }
        ]
    }


def _final_response(content: str) -> dict[str, Any]:
    return {"choices": [{"message": {"content": content, "tool_calls": []}}]}


def test_openai_provider_sends_tools_and_parses_tool_calls() -> None:
    captured: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(
            {
                "url": str(request.url),
                "auth": request.headers.get("authorization"),
                "payload": json.loads(request.content.decode("utf-8")),
            }
        )
        return httpx.Response(
            200,
            json=_tool_call_response("call-1", "translate_text", {"text": "мама"}),
        )

    registry = build_default_tool_registry()

    async def run() -> Any:
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as http_client:
            provider = OpenAIProvider(
                api_key="test-key",
                model="test-model",
                base_url="https://ai.example.test/v1/",
                timeout_seconds=10,
                http_client=http_client,
            )
            return await provider.complete_with_tools(
                [
                    ChatMessage(role="system", content="system"),
                    ChatMessage(role="user", content="переведи мама"),
                ],
                registry.definitions(),
                timeout_seconds=5.0,
            )

    completion = asyncio.run(run())

    assert completion.content is None
    assert len(completion.tool_calls) == 1
    call = completion.tool_calls[0]
    assert call.id == "call-1"
    assert call.name == "translate_text"
    assert json.loads(call.arguments_json) == {"text": "мама"}

    assert len(captured) == 1
    request_data = captured[0]
    assert request_data["url"] == "https://ai.example.test/v1/chat/completions"
    assert request_data["auth"] == "Bearer test-key"
    payload = request_data["payload"]
    assert payload["model"] == "test-model"
    assert payload["tool_choice"] == "auto"
    assert [message["role"] for message in payload["messages"]] == ["system", "user"]
    assert payload["messages"][1] == {"role": "user", "content": "переведи мама"}

    tools = payload["tools"]
    assert [tool["function"]["name"] for tool in tools] == [
        "translate_text",
        "decode_text",
        "search_knowledge",
        "get_translation_history",
        "count_translations",
        "save_translation",
    ]
    assert all(tool["type"] == "function" for tool in tools)
    translate_schema = tools[0]["function"]["parameters"]
    assert translate_schema["additionalProperties"] is False
    assert translate_schema["required"] == ["text"]
    assert translate_schema["properties"]["text"]["maxLength"] == 10_000
    assert tools[0]["function"]["description"]


def test_openai_provider_sequential_tool_calling_through_agent_endpoint() -> None:
    requests: list[dict[str, Any]] = []
    salty = encode_salty("Мама мыла раму!")
    scripted_responses = [
        _tool_call_response("call-1", "translate_text", {"text": "Мама мыла раму!"}),
        _tool_call_response("call-2", "decode_text", {"text": salty}),
        _final_response("Готово: Мама мыла раму!"),
    ]

    def llm_handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json=scripted_responses[len(requests) - 1])

    async def run() -> httpx.Response:
        llm_transport = httpx.MockTransport(llm_handler)
        async with httpx.AsyncClient(transport=llm_transport) as llm_client:
            provider = OpenAIProvider(
                api_key="test-key",
                model="test-model",
                base_url="https://ai.example.test/v1",
                timeout_seconds=10,
                http_client=llm_client,
            )
            app = create_app(
                settings=Settings(ai_provider="mock", openai_api_key=None, cache_enabled=False, user_rate_limit_requests=0),
                provider=provider,
            )
            api_transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=api_transport,
                base_url="http://test",
            ) as api_client:
                return await api_client.post(
                    "/api/agent/chat",
                    json={"message": "Переведи «Мама мыла раму!» и верни обратно"},
                )

    response = asyncio.run(run())

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"
    assert body["message"] == "Готово: Мама мыла раму!"
    assert body["provider"] == "openai"
    assert body["model"] == "test-model"
    assert body["is_mock"] is False
    assert body["notice"] is None
    assert [trace["tool"] for trace in body["tool_calls"]] == [
        "translate_text",
        "decode_text",
    ]
    assert all(trace["status"] == "ok" for trace in body["tool_calls"])

    # Три обращения к модели: первый инструмент -> второй инструмент -> финал.
    assert len(requests) == 3

    first_payload = requests[0]
    assert first_payload["tool_choice"] == "auto"
    assert [message["role"] for message in first_payload["messages"]] == ["system", "user"]
    assert [tool["function"]["name"] for tool in first_payload["tools"]] == [
        "translate_text",
        "decode_text",
        "search_knowledge",
        "get_translation_history",
        "count_translations",
        "save_translation",
        "monitoring_observer",
    ]

    second_payload = requests[1]
    assert [message["role"] for message in second_payload["messages"]] == [
        "system",
        "user",
        "assistant",
        "tool",
    ]
    assistant_message = second_payload["messages"][2]
    assert assistant_message["tool_calls"][0]["id"] == "call-1"
    assert assistant_message["tool_calls"][0]["function"]["name"] == "translate_text"
    assert json.loads(
        assistant_message["tool_calls"][0]["function"]["arguments"]
    ) == {"text": "Мама мыла раму!"}
    tool_message = second_payload["messages"][3]
    assert tool_message["role"] == "tool"
    assert tool_message["tool_call_id"] == "call-1"
    tool_result = json.loads(tool_message["content"])
    assert tool_result == {
        "ok": True,
        "data": {
            "text": "Мама мыла раму!",
            "translated": salty,
            "direction": "to_salty",
        },
    }

    third_payload = requests[2]
    assert [message["role"] for message in third_payload["messages"]] == [
        "system",
        "user",
        "assistant",
        "tool",
        "assistant",
        "tool",
    ]
    assert third_payload["messages"][4]["tool_calls"][0]["id"] == "call-2"
    second_tool_result = json.loads(third_payload["messages"][5]["content"])
    assert second_tool_result == {
        "ok": True,
        "data": {
            "text": salty,
            "translated": decode_salty(salty),
            "direction": "from_salty",
        },
    }


def test_openai_provider_accepts_object_arguments_and_final_content() -> None:
    responses = iter(
        [
            _tool_call_response("call-1", "translate_text", {"text": "мама"}),
            _final_response("Финальный ответ"),
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=next(responses))

    async def run() -> list[Any]:
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as http_client:
            provider = OpenAIProvider(
                api_key="test-key",
                model="test-model",
                base_url="https://ai.example.test/v1",
                http_client=http_client,
            )
            registry = build_default_tool_registry()
            tool_completion = await provider.complete_with_tools(
                [ChatMessage(role="user", content="мама")],
                registry.definitions(),
            )
            final_completion = await provider.complete_with_tools(
                [ChatMessage(role="user", content="мама")],
                registry.definitions(),
            )
            return [tool_completion, final_completion]

    tool_completion, final_completion = asyncio.run(run())
    assert json.loads(tool_completion.tool_calls[0].arguments_json) == {"text": "мама"}
    assert final_completion.content == "Финальный ответ"
    assert final_completion.tool_calls == ()


@pytest.mark.parametrize(
    ("raw_message", "expected_message"),
    [
        (
            {
                "content": None,
                "tool_calls": [
                    {"id": "call-1", "type": "function", "function": {"name": "translate_text"}}
                ],
            },
            "некорректный вызов инструмента",
        ),
        (
            {
                "content": None,
                "tool_calls": [
                    {
                        "type": "function",
                        "function": {"name": "translate_text", "arguments": "{}"},
                    }
                ],
            },
            "некорректный вызов инструмента",
        ),
        (
            {"content": "ответ", "tool_calls": "not-a-list"},
            "неожиданного формата",
        ),
        ({"content": None, "tool_calls": []}, "пустой ответ"),
        ({"content": "   ", "tool_calls": []}, "пустой ответ"),
    ],
)
def test_openai_provider_rejects_malformed_tool_calling_response(
    raw_message: dict[str, Any],
    expected_message: str,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": raw_message}]})

    async def run() -> None:
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as http_client:
            provider = OpenAIProvider(
                api_key="test-key",
                model="test-model",
                base_url="https://ai.example.test/v1",
                http_client=http_client,
            )
            await provider.complete_with_tools(
                [ChatMessage(role="user", content="мама")],
                build_default_tool_registry().definitions(),
            )

    with pytest.raises(AIProviderError, match=expected_message):
        asyncio.run(run())


def test_openai_provider_without_key_raises_not_configured_for_tools() -> None:
    provider = OpenAIProvider(
        api_key=None,
        model="test-model",
        base_url="https://ai.example.test/v1",
    )
    with pytest.raises(AINotConfiguredError, match="OPENAI_API_KEY"):
        asyncio.run(
            provider.complete_with_tools(
                [ChatMessage(role="user", content="мама")],
                build_default_tool_registry().definitions(),
            )
        )


def test_openai_provider_maps_http_error_without_leaking_key_in_agent_endpoint() -> None:
    secret = "test-agent-secret-key"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": f"bad key {secret}"}})

    async def run() -> tuple[str, bool]:
        llm_transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=llm_transport) as llm_client:
            provider = OpenAIProvider(
                api_key=secret,
                model="test-model",
                base_url="https://ai.example.test/v1",
                http_client=llm_client,
            )
            app = create_app(
                settings=Settings(ai_provider="mock", openai_api_key=None, cache_enabled=False, user_rate_limit_requests=0),
                provider=provider,
            )
            api_transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=api_transport,
                base_url="http://test",
            ) as api_client:
                response = await api_client.post(
                    "/api/agent/chat",
                    json={"message": "Переведи мама"},
                )
                return response.text, secret in response.text

    response_text, leaked = asyncio.run(run())
    assert leaked is False
    assert secret not in response_text
    assert "AI-провайдер вернул ошибку HTTP 401." in response_text


def test_openai_provider_tool_calling_maps_timeout() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timeout", request=request)

    async def run() -> None:
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as http_client:
            provider = OpenAIProvider(
                api_key="test-key",
                model="test-model",
                base_url="https://ai.example.test/v1",
                http_client=http_client,
            )
            await provider.complete_with_tools(
                [ChatMessage(role="user", content="мама")],
                build_default_tool_registry().definitions(),
            )

    with pytest.raises(AIProviderError, match="не ответил вовремя"):
        asyncio.run(run())
