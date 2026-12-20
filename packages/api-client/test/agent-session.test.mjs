import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  AGENT_STORAGE_KEYS,
  agentStatusLabel,
  agentToolLabel,
  createAgentSession,
  createSaltTalkClient,
  summarizePendingArguments,
  summarizeToolResult,
} from '../dist/index.js';

function jsonResponse(body, { status = 200, statusText = 'OK' } = {}) {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText,
    async json() {
      return body;
    },
  };
}

class MemoryStorage {
  constructor(initial = {}) {
    this.values = new Map(Object.entries(initial));
  }
  getItem(key) {
    return this.values.has(key) ? this.values.get(key) : null;
  }
  setItem(key, value) {
    this.values.set(key, value);
  }
  removeItem(key) {
    this.values.delete(key);
  }
}

function makeResponse(overrides = {}) {
  return {
    message: 'Готово',
    status: 'completed',
    tool_calls: [],
    client_id: 'client-test',
    conversation_id: 'conv-test',
    pending_confirmation: null,
    sources: [],
    provider: 'mock',
    model: 'mock-salt-v1',
    is_mock: true,
    notice: 'Mock-режим агента: AI-модель не вызывалась.',
    ...overrides,
  };
}

function pendingConfirmation(overrides = {}) {
  return {
    confirmation_id: 'confirm-token-1',
    tool: 'save_translation',
    arguments: { text: 'мама', direction: 'to_salty' },
    summary: 'Сохранить перевод: «мама» → «масамаса»',
    expires_at: new Date(1_000_000_000 + 300_000).toISOString(),
    ...overrides,
  };
}

function setup({ handler, storage = new MemoryStorage(), now = () => 1_000_000_000, ids } = {}) {
  const calls = [];
  const fetchImpl = async (url, init) => {
    const body = init?.body ? JSON.parse(init.body) : undefined;
    calls.push({ url, method: init?.method, body, init });
    return handler({ url, body, calls, init });
  };
  const client = createSaltTalkClient({
    baseUrl: 'http://api.test:8000',
    fetch: fetchImpl,
  });
  let counter = 0;
  const session = createAgentSession({
    client,
    storage,
    now,
    createId: ids ?? (() => `id-${++counter}`),
  });
  return { session, storage, calls, client };
}

const SAVE_CHAT_RESPONSE = makeResponse({
  message: 'Действие требует подтверждения пользователя.',
  status: 'requires_confirmation',
  tool_calls: [
    {
      id: 'call-1',
      tool: 'save_translation',
      status: 'pending_confirmation',
      arguments: { text: 'мама', direction: 'to_salty' },
      result: null,
      error: null,
    },
  ],
  client_id: 'client-1',
  conversation_id: 'conv-1',
  pending_confirmation: pendingConfirmation(),
});

test('session sends normal request, stores conversation_id and transcript', async () => {
  const { session, storage, calls } = setup({
    handler: () => jsonResponse(makeResponse({
      message: 'В базе знаний: правило [rules#russkie-glasnye]',
      tool_calls: [
        {
          id: 'call-1',
          tool: 'search_knowledge',
          status: 'ok',
          arguments: { query: 'правила', top_k: 3 },
          result: {
            query: 'правила',
            found: true,
            results: [
              {
                id: 'rules#russkie-glasnye',
                title: 'Русские гласные',
                text: 'Русские гласные...',
                score: 3.2,
              },
            ],
          },
          error: null,
        },
        {
          id: 'call-2',
          tool: 'translate_text',
          status: 'ok',
          arguments: { text: 'мама' },
          result: { text: 'мама', translated: 'масамаса', direction: 'to_salty' },
          error: null,
        },
      ],
      sources: [
        {
          id: 'rules#russkie-glasnye',
          title: 'Русские гласные',
          text: 'Русские гласные...',
          score: 3.2,
        },
      ],
    })),
  });
  await session.hydrate();
  assert.equal(session.getState().hydrated, true);
  assert.ok(session.getState().clientId);
  const firstClientId = session.getState().clientId;

  const response = await session.sendMessage('  Какие правила?  ');
  assert.equal(response.status, 'completed');
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, 'http://api.test:8000/api/agent/chat');
  assert.deepEqual(calls[0].body, {
    message: 'Какие правила?',
    client_id: firstClientId,
  });

  const state = session.getState();
  assert.equal(state.conversationId, 'conv-test');
  assert.equal(state.messages.length, 2);
  assert.equal(state.messages[0].kind, 'user');
  assert.equal(state.messages[0].text, 'Какие правила?');
  assert.equal(state.messages[1].kind, 'assistant');
  assert.equal(state.messages[1].response.tool_calls.length, 2);
  assert.equal(state.messages[1].response.sources[0].id, 'rules#russkie-glasnye');
  assert.equal(state.messages[1].response.is_mock, true);
  assert.ok(state.messages[1].response.notice.includes('AI-модель не вызывалась'));
  assert.equal(
    summarizeToolResult(state.messages[1].response.tool_calls[1]),
    'масамаса',
  );

  assert.equal(storage.getItem(AGENT_STORAGE_KEYS.clientId), firstClientId);
  assert.equal(storage.getItem(AGENT_STORAGE_KEYS.conversationId), 'conv-test');
  assert.equal(JSON.parse(storage.getItem(AGENT_STORAGE_KEYS.transcript)).length, 2);

  // Второй запрос продолжает тот же диалог с тем же client_id.
  await session.sendMessage('Ещё вопрос');
  assert.equal(calls.length, 2);
  assert.deepEqual(calls[1].body, {
    message: 'Ещё вопрос',
    client_id: firstClientId,
    conversation_id: 'conv-test',
  });
});

test('session handles clarification response without tools or fake success', async () => {
  const { session } = setup({
    handler: () => jsonResponse(makeResponse({
      message: 'Уточните, пожалуйста, текст для перевода.',
      tool_calls: [],
      client_id: 'client-1',
      conversation_id: 'conv-1',
    })),
  });
  await session.sendMessage('Переведи на солёный язык');
  const state = session.getState();
  assert.equal(state.messages.length, 2);
  assert.equal(state.messages[1].kind, 'assistant');
  assert.equal(state.messages[1].response.tool_calls.length, 0);
  assert.equal(state.messages[1].response.message, 'Уточните, пожалуйста, текст для перевода.');
  assert.equal(state.pendingConfirmation, null);
});

test('session approve saves via separate confirm request with stored token and no arguments', async () => {
  const { session, storage, calls } = setup({
    handler: ({ url, body }) => {
      if (url.endsWith('/api/agent/chat')) {
        return jsonResponse(SAVE_CHAT_RESPONSE);
      }
      if (url.endsWith('/api/agent/confirm')) {
        assert.equal(body.confirmation_id, 'confirm-token-1');
        assert.equal(body.client_id, calls[0].body.client_id);
        assert.equal(body.approved, true);
        assert.equal(body.conversation_id, 'conv-1');
        assert.deepEqual(Object.keys(body).sort(), [
          'approved',
          'client_id',
          'confirmation_id',
          'conversation_id',
        ]);
        return jsonResponse(makeResponse({
          message: 'Перевод сохранён: мама → масамаса',
          client_id: 'client-1',
          conversation_id: 'conv-1',
          tool_calls: [
            {
              id: 'call-1',
              tool: 'save_translation',
              status: 'ok',
              arguments: { text: 'мама', direction: 'to_salty' },
              result: {
                id: 'record-1',
                source_text: 'мама',
                translated_text: 'масамаса',
                direction: 'to_salty',
                created_at: '2026-01-01T00:00:00+00:00',
              },
              error: null,
            },
          ],
        }));
      }
      throw new Error(`Unexpected URL ${url}`);
    },
  });

  await session.sendMessage('Сохрани мама');
  assert.equal(calls.length, 1);
  assert.equal(session.getState().pendingConfirmation.confirmation_id, 'confirm-token-1');
  assert.equal(session.getState().pendingConfirmation.tool, 'save_translation');
  assert.ok(session.getState().messages.length === 2);
  assert.ok(storage.getItem(AGENT_STORAGE_KEYS.pendingConfirmation).includes('confirm-token-1'));

  // Обычное сообщение не отправляется, пока есть pending confirmation.
  const blocked = await session.sendMessage('да, подтверждаю');
  assert.equal(blocked, null);
  assert.equal(calls.length, 1);
  assert.match(session.getState().error.message, /Сначала подтвердите/);

  const confirmed = await session.confirmPending(true);
  assert.equal(confirmed.status, 'completed');
  assert.equal(calls.length, 2);
  assert.equal(calls[1].url, 'http://api.test:8000/api/agent/confirm');
  const state = session.getState();
  assert.equal(state.pendingConfirmation, null);
  assert.equal(state.error, null);
  assert.equal(state.messages.length, 3);
  const last = state.messages[2].response;
  assert.equal(last.tool_calls[0].status, 'ok');
  assert.equal(last.tool_calls[0].result.translated_text, 'масамаса');
  assert.equal(
    summarizeToolResult(last.tool_calls[0]),
    'Сохранено: «мама» → «масамаса»',
  );
  assert.equal(storage.getItem(AGENT_STORAGE_KEYS.pendingConfirmation), null);
  assert.ok(summarizePendingArguments(SAVE_CHAT_RESPONSE.pending_confirmation).includes('мама'));
  assert.equal(agentToolLabel('save_translation'), 'Сохранение перевода');
  assert.equal(agentStatusLabel('requires_confirmation'), 'Требуется подтверждение');
});

test('session reject does not show successful save', async () => {
  const { session, calls } = setup({
    handler: ({ url, body }) => {
      if (url.endsWith('/api/agent/chat')) {
        return jsonResponse(SAVE_CHAT_RESPONSE);
      }
      if (url.endsWith('/api/agent/confirm')) {
        assert.equal(body.approved, false);
        return jsonResponse(makeResponse({
          message: 'Действие отменено пользователем.',
          client_id: 'client-1',
          conversation_id: 'conv-1',
          tool_calls: [
            {
              id: 'call-1',
              tool: 'save_translation',
              status: 'error',
              arguments: { text: 'мама', direction: 'to_salty' },
              result: null,
              error: 'Действие отклонено пользователем.',
            },
          ],
        }));
      }
      throw new Error(`Unexpected URL ${url}`);
    },
  });
  await session.sendMessage('Сохрани мама');
  await session.confirmPending(false);
  assert.equal(calls.length, 2);
  const state = session.getState();
  assert.equal(state.pendingConfirmation, null);
  assert.equal(state.messages[2].response.message, 'Действие отменено пользователем.');
  assert.equal(state.messages[2].response.tool_calls[0].status, 'error');
  assert.equal(state.messages[2].response.tool_calls[0].result, null);
  assert.equal(state.error, null);
});

test('session detects expired confirmation locally and does not call confirm', async () => {
  let now = 1_000_000_000;
  const { session, calls } = setup({
    now: () => now,
    handler: () =>
      jsonResponse(makeResponse({
        message: 'Требуется подтверждение',
        status: 'requires_confirmation',
        client_id: 'client-1',
        conversation_id: 'conv-1',
        pending_confirmation: pendingConfirmation({
          expires_at: new Date(now + 1_000).toISOString(),
        }),
      })),
  });
  await session.sendMessage('Сохрани мама');
  assert.equal(session.getState().pendingExpired, false);
  now += 2_000;
  assert.equal(session.refreshPendingExpiry(), true);
  assert.equal(session.getState().pendingExpired, true);
  const result = await session.confirmPending(true);
  assert.equal(result, null);
  assert.equal(calls.length, 1);
  assert.equal(session.getState().pendingExpired, true);
  assert.match(session.getState().error.message, /истёк/);
});

test('session marks 410 expired and handles 409/422/502/503 preserving status and body', async () => {
  const cases = [
    {
      status: 410,
      detail: 'Срок действия подтверждения истёк.',
      expectPending: true,
      expectExpired: true,
    },
    {
      status: 409,
      detail: 'Подтверждение уже использовано.',
      expectPending: false,
      expectExpired: false,
    },
    {
      status: 422,
      detail: [{ msg: 'Некорректные данные' }],
      expectPending: true,
      expectExpired: false,
    },
    {
      status: 502,
      detail: 'AI-провайдер вернул ошибку HTTP 500.',
      expectPending: true,
      expectExpired: false,
    },
    {
      status: 503,
      detail: 'Ошибка хранилища.',
      expectPending: true,
      expectExpired: false,
    },
  ];

  for (const item of cases) {
    const { session } = setup({
      handler: ({ url }) => {
        if (url.endsWith('/api/agent/chat')) {
          return jsonResponse(SAVE_CHAT_RESPONSE);
        }
        return jsonResponse({ detail: item.detail }, { status: item.status, statusText: 'Error' });
      },
    });
    await session.sendMessage('Сохрани мама');
    const result = await session.confirmPending(true);
    assert.equal(result, null);
    const state = session.getState();
    assert.equal(state.confirming, false);
    assert.equal(state.error.status, item.status);
    assert.deepEqual(state.error.body, { detail: item.detail });
    assert.deepEqual(state.error.detail, item.detail);
    assert.equal(state.pendingConfirmation !== null, item.expectPending);
    assert.equal(state.pendingExpired, item.expectExpired);
    // Ошибка подтверждения не добавляет фиктивный успешный ответ ассистента.
    assert.equal(state.messages.length, 2);
  }
});

test('session shows tool error trace without inventing successful result', async () => {
  const toolErrorTrace = {
    id: 'call-1',
    tool: 'save_translation',
    status: 'error',
    arguments: { text: 'мама', direction: 'to_salty' },
    result: null,
    error: 'Ошибка хранилища.',
  };
  const { session } = setup({
    handler: () =>
      jsonResponse(makeResponse({
        message: 'Не удалось сохранить перевод: ошибка хранилища.',
        client_id: 'client-1',
        conversation_id: 'conv-1',
        tool_calls: [toolErrorTrace],
      })),
  });
  await session.sendMessage('Сохрани мама');
  const state = session.getState();
  assert.equal(state.error, null);
  assert.equal(state.messages.length, 2);
  const response = state.messages[1].response;
  assert.equal(response.tool_calls[0].status, 'error');
  assert.equal(response.tool_calls[0].result, null);
  assert.equal(response.message, 'Не удалось сохранить перевод: ошибка хранилища.');
  assert.equal(summarizeToolResult(response.tool_calls[0]), 'Ошибка хранилища.');
});

test('session provider error on send stores structured error and no fake assistant answer', async () => {
  const { session } = setup({
    handler: () =>
      jsonResponse(
        { detail: 'AI-провайдер вернул ошибку HTTP 500.' },
        { status: 502, statusText: 'Bad Gateway' },
      ),
  });
  const result = await session.sendMessage('Переведи мама');
  assert.equal(result, null);
  const state = session.getState();
  assert.equal(state.sending, false);
  assert.equal(state.messages.length, 1);
  assert.equal(state.messages[0].kind, 'user');
  assert.equal(state.error.status, 502);
  assert.equal(state.error.message, 'AI-провайдер вернул ошибку HTTP 500.');
  assert.deepEqual(state.error.body, { detail: 'AI-провайдер вернул ошибку HTTP 500.' });
  session.clearError();
  assert.equal(session.getState().error, null);
});

test('session restores client_id, conversation_id, transcript and pending after reload', async () => {
  const storage = new MemoryStorage();
  const handler = ({ url }) => {
    if (url.endsWith('/api/agent/chat')) {
      return jsonResponse(makeResponse({
        message: 'Требуется подтверждение',
        status: 'requires_confirmation',
        client_id: 'client-restored',
        conversation_id: 'conv-restored',
        pending_confirmation: pendingConfirmation({ expires_at: new Date(2_000_000_000).toISOString() }),
      }));
    }
    return jsonResponse(makeResponse({
      message: 'Перевод сохранён',
      client_id: 'client-restored',
      conversation_id: 'conv-restored',
    }));
  };
  const first = setup({ storage, now: () => 1_000_000_000, handler });
  await first.session.hydrate();
  await first.session.sendMessage('Сохрани мама');
  const originalClientId = first.session.getState().clientId;
  assert.ok(originalClientId);
  assert.equal(storage.getItem(AGENT_STORAGE_KEYS.clientId), originalClientId);
  // client_id из ответа backend не подменяет локальный анонимный id.
  assert.notEqual(originalClientId, 'client-restored');
  assert.equal(first.session.getState().conversationId, 'conv-restored');
  assert.equal(first.session.getState().pendingConfirmation.confirmation_id, 'confirm-token-1');
  first.session.dispose();

  const calls = [];
  const second = setup({
    storage,
    now: () => 1_000_000_000,
    handler: (ctx) => {
      calls.push(ctx);
      if (ctx.url.endsWith('/api/agent/confirm')) {
        return jsonResponse(makeResponse({
          message: 'Перевод сохранён',
          client_id: originalClientId,
          conversation_id: 'conv-restored',
        }));
      }
      return handler(ctx);
    },
  });
  await second.session.hydrate();
  const restored = second.session.getState();
  assert.equal(restored.clientId, originalClientId);
  assert.equal(restored.conversationId, 'conv-restored');
  assert.equal(restored.messages.length, 2);
  assert.equal(restored.messages[0].text, 'Сохрани мама');
  assert.equal(restored.pendingConfirmation.confirmation_id, 'confirm-token-1');
  assert.equal(restored.pendingExpired, false);

  await second.session.confirmPending(true);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, 'http://api.test:8000/api/agent/confirm');
  assert.equal(calls[0].body.client_id, originalClientId);
  assert.equal(calls[0].body.conversation_id, 'conv-restored');
  assert.equal(calls[0].body.confirmation_id, 'confirm-token-1');
  assert.equal(calls[0].body.approved, true);
  assert.equal(second.session.getState().pendingConfirmation, null);
  assert.equal(storage.getItem(AGENT_STORAGE_KEYS.pendingConfirmation), null);
});

test('session blocks duplicate confirmation clicks while first request is in flight', async () => {
  let resolveConfirm;
  let confirmCalls = 0;
  const { session } = setup({
    handler: ({ url }) => {
      if (url.endsWith('/api/agent/chat')) {
        return jsonResponse(SAVE_CHAT_RESPONSE);
      }
      confirmCalls += 1;
      return new Promise((resolve) => {
        resolveConfirm = () =>
          resolve(
            jsonResponse(makeResponse({
              message: 'Перевод сохранён',
              client_id: 'client-1',
              conversation_id: 'conv-1',
            })),
          );
      });
    },
  });
  await session.sendMessage('Сохрани мама');
  const first = session.confirmPending(true);
  // Даём первому обработчику дойти до in-flight состояния.
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.equal(session.getState().confirming, true);
  assert.equal(session.getState().confirmingDecision, 'approve');
  const second = await session.confirmPending(false);
  assert.equal(second, null);
  assert.equal(confirmCalls, 1);
  resolveConfirm();
  const result = await first;
  assert.equal(result.status, 'completed');
  assert.equal(session.getState().confirming, false);
  assert.equal(session.getState().confirmingDecision, null);
  session.dispose();
});

test('session startNewConversation keeps client_id and clears conversation/pending/transcript', async () => {
  const { session, storage } = setup({
    handler: () => jsonResponse(SAVE_CHAT_RESPONSE),
  });
  await session.sendMessage('Сохрани мама');
  const clientId = session.getState().clientId;
  assert.ok(session.getState().conversationId);
  assert.ok(session.getState().pendingConfirmation);

  await session.startNewConversation();
  const state = session.getState();
  assert.equal(state.clientId, clientId);
  assert.equal(state.conversationId, null);
  assert.equal(state.pendingConfirmation, null);
  assert.equal(state.pendingExpired, false);
  assert.deepEqual(state.messages, []);
  assert.equal(storage.getItem(AGENT_STORAGE_KEYS.clientId), clientId);
  assert.equal(storage.getItem(AGENT_STORAGE_KEYS.conversationId), null);
  assert.equal(storage.getItem(AGENT_STORAGE_KEYS.pendingConfirmation), null);
  assert.equal(storage.getItem(AGENT_STORAGE_KEYS.transcript), '[]');
});

test('session survives storage failures and invalid stored values', async () => {
  const brokenStorage = {
    getItem() {
      throw new Error('storage unavailable');
    },
    setItem() {
      throw new Error('storage unavailable');
    },
    removeItem() {
      throw new Error('storage unavailable');
    },
  };
  const { session } = setup({
    storage: brokenStorage,
    handler: () => jsonResponse(makeResponse({ message: 'Ответ', client_id: 'c', conversation_id: 'conv' })),
  });
  await session.hydrate();
  assert.equal(session.getState().hydrated, true);
  assert.ok(session.getState().clientId);
  await session.sendMessage('Привет');
  assert.equal(session.getState().messages.length, 2);
});


test('cancelRequest aborts active request, preserves message and ignores late response', async () => {
  let resolveLate;
  const { session, storage, calls } = setup({
    handler: ({ init }) => {
      if (calls.length === 1) {
        return new Promise((resolve) => {
          resolveLate = resolve;
          init.signal.addEventListener('abort', () => {
            // Намеренно не завершаем fetch по abort: проверяем, что поздний ответ
            // всё равно не попадёт в чат.
          }, { once: true });
        });
      }
      return jsonResponse(makeResponse({ message: 'Второй ответ', conversation_id: 'conv-1' }));
    },
  });
  await session.hydrate();
  const first = session.sendMessage('Первый запрос');
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.equal(session.getState().sending, true);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].init.signal.aborted, false);

  assert.equal(session.cancelRequest(), true);
  assert.equal(session.cancelRequest(), false);
  const cancelled = session.getState();
  assert.equal(cancelled.sending, false);
  assert.equal(cancelled.error, null);
  assert.equal(cancelled.notice, 'Генерация остановлена');
  assert.equal(cancelled.messages.length, 1);
  assert.equal(cancelled.messages[0].kind, 'user');
  assert.equal(cancelled.messages[0].text, 'Первый запрос');
  assert.equal(calls[0].init.signal.aborted, true);
  assert.equal(JSON.parse(storage.getItem(AGENT_STORAGE_KEYS.transcript)).length, 1);

  // Можно сразу отправить новый запрос, не дожидаясь завершения старого fetch.
  const second = await session.sendMessage('Второй запрос');
  assert.equal(second.message, 'Второй ответ');
  assert.equal(session.getState().notice, null);
  assert.equal(session.getState().messages.length, 3);

  // Поздний результат отменённого запроса игнорируется.
  resolveLate(jsonResponse(makeResponse({ message: 'Поздний ответ', conversation_id: 'conv-late' })));
  assert.equal(await first, null);
  const finalState = session.getState();
  assert.equal(finalState.sending, false);
  assert.equal(finalState.notice, null);
  assert.equal(finalState.messages.length, 3);
  assert.equal(finalState.messages.filter((item) => item.kind === 'assistant').length, 1);
  assert.equal(finalState.messages[2].response.message, 'Второй ответ');
});

test('cancelRequest before HTTP start prevents request and keeps user message', async () => {
  const { session, calls } = setup({
    handler: () => jsonResponse(makeResponse({ message: 'Не должно выполниться' })),
  });
  const pending = session.sendMessage('Ранний запрос');
  // sendMessage уже создал активную попытку, но hydrate ещё не завершился.
  assert.equal(session.cancelRequest(), true);
  assert.equal(session.cancelRequest(), false);
  assert.equal(await pending, null);
  assert.equal(calls.length, 0);
  const state = session.getState();
  assert.equal(state.sending, false);
  assert.equal(state.error, null);
  assert.equal(state.notice, 'Генерация остановлена');
  assert.equal(state.messages.length, 1);
  assert.equal(state.messages[0].text, 'Ранний запрос');
});

test('completion wins race with late cancelRequest without error or notice', async () => {
  const { session } = setup({
    handler: () => jsonResponse(makeResponse({ message: 'Успел завершиться', conversation_id: 'conv-1' })),
  });
  const response = await session.sendMessage('Гонка');
  assert.equal(response.message, 'Успел завершиться');
  assert.equal(session.cancelRequest(), false);
  const state = session.getState();
  assert.equal(state.sending, false);
  assert.equal(state.error, null);
  assert.equal(state.notice, null);
  assert.equal(state.messages.length, 2);
  assert.equal(state.messages[1].response.message, 'Успел завершиться');
});

test('cancelRequest in one session does not cancel another session', async () => {
  let resolveSlow;
  const first = setup({
    handler: ({ init }) =>
      new Promise((resolve) => {
        resolveSlow = resolve;
        init.signal.addEventListener('abort', () => {}, { once: true });
      }),
  });
  const second = setup({
    handler: () => jsonResponse(makeResponse({ message: 'Второй пользователь', conversation_id: 'conv-2' })),
  });
  const slow = first.session.sendMessage('Медленный');
  await new Promise((resolve) => setTimeout(resolve, 0));
  const fast = await second.session.sendMessage('Быстрый');
  assert.equal(fast.message, 'Второй пользователь');
  assert.equal(first.session.cancelRequest(), true);
  resolveSlow(jsonResponse(makeResponse({ message: 'Поздно', conversation_id: 'conv-1' })));
  assert.equal(await slow, null);
  assert.equal(second.session.getState().messages.length, 2);
  assert.equal(second.session.getState().notice, null);
});
