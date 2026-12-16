# Документация API SaltTalk

## GET /health
Возвращает статус сервиса и AI-провайдера: поля status, service, version и объект ai с
полями provider, model, is_mock, available, notice. Если провайдер недоступен, status равен
degraded. endpoint не требует авторизации и не возвращает секреты.

## POST /api/translate и /api/translate/decode
POST /api/translate переводит обычный текст в солёный, POST /api/translate/decode переводит
солёный текст обратно в обычный. Тело запроса: {"text": "..."}, где text — строка до 10 000
символов. Ответ содержит text, translated и direction (to_salty или from_salty). Лишние поля
запрещены валидацией extra="forbid", ошибки валидации возвращают HTTP 422.

## POST /api/ai/generate
Тело запроса: {"prompt": "..."}, prompt от 1 до 1 000 символов. Ответ содержит prompt,
plain_phrase, salty_phrase, explanation, provider, model, is_mock и notice. Без API-ключа
используется mock с is_mock: true. При ненастроенном реальном провайдере возвращается HTTP 503,
при ошибке вызова провайдера — HTTP 502.

## POST /api/agent/chat
Тело запроса содержит message, необязательные history, client_id и conversation_id. Агент может
вызывать инструменты translate_text, decode_text, search_knowledge, get_translation_history,
count_translations и save_translation. Ответ содержит message, status, tool_calls, provider,
model, is_mock, notice, а также client_id, conversation_id, sources и при необходимости
pending_confirmation. Статус requires_confirmation означает, что изменяющее действие ждёт
подтверждения пользователя.

## POST /api/agent/confirm
Подтверждение или отклонение pending action. Тело запроса: confirmation_id, client_id,
approved (true или false) и необязательный conversation_id. Аргументы операции повторно от
модели или клиента не принимаются: сервер выполняет только сохранённые аргументы. Повторное
использование confirmation_id отклоняется, чужие client_id и истёкшие подтверждения не
исполняются. Ответ имеет тот же формат, что и POST /api/agent/chat.
