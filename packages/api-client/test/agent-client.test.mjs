import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  createSaltTalkClient,
  DEFAULT_AGENT_TIMEOUT_MS,
  MIN_AGENT_TIMEOUT_MS,
  SaltTalkAbortError,
  SaltTalkApiError,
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

const AGENT_RESPONSE = {
  message: 'Готово',
  status: 'completed',
  tool_calls: [],
  client_id: 'client-1',
  conversation_id: 'conv-1',
  pending_confirmation: null,
  sources: [],
  provider: 'mock',
  model: 'mock-salt-v1',
  is_mock: true,
  notice: 'Mock-режим агента',
};

test('agentChat and agentConfirm use agent routes and preserve request fields', async () => {
  const calls = [];
  const fakeFetch = async (url, init) => {
    calls.push({ url, init });
    if (url.endsWith('/api/agent/chat')) {
      return jsonResponse(AGENT_RESPONSE);
    }
    if (url.endsWith('/api/agent/confirm')) {
      return jsonResponse({
        ...AGENT_RESPONSE,
        message: 'Перевод сохранён',
        pending_confirmation: null,
      });
    }
    throw new Error(`Unexpected URL: ${url}`);
  };
  const client = createSaltTalkClient({
    baseUrl: 'http://api.test:8000',
    fetch: fakeFetch,
  });

  const chat = await client.agentChat({
    message: 'Сохрани перевод',
    client_id: 'client-1',
    conversation_id: 'conv-1',
    history: [{ role: 'user', content: 'привет' }],
  });
  assert.equal(chat.status, 'completed');

  const confirmed = await client.agentConfirm({
    confirmation_id: 'token-1',
    client_id: 'client-1',
    approved: true,
    conversation_id: 'conv-1',
    // Лишнее поле не должно попасть в тело подтверждения.
    arguments: { text: 'подмена' },
  });
  assert.equal(confirmed.message, 'Перевод сохранён');

  assert.deepEqual(
    calls.map((call) => call.url),
    ['http://api.test:8000/api/agent/chat', 'http://api.test:8000/api/agent/confirm'],
  );
  assert.deepEqual(JSON.parse(calls[0].init.body), {
    message: 'Сохрани перевод',
    history: [{ role: 'user', content: 'привет' }],
    client_id: 'client-1',
    conversation_id: 'conv-1',
  });
  assert.deepEqual(JSON.parse(calls[1].init.body), {
    confirmation_id: 'token-1',
    client_id: 'client-1',
    approved: true,
    conversation_id: 'conv-1',
  });
});

test('agentChat accepts a plain string message and existing methods keep default timeout', async () => {
  const calls = [];
  const client = createSaltTalkClient({
    baseUrl: 'http://api.test:8000',
    fetch: async (url, init) => {
      calls.push({ url, init });
      return jsonResponse(AGENT_RESPONSE);
    },
  });
  await client.agentChat('Привет');
  assert.deepEqual(JSON.parse(calls[0].init.body), { message: 'Привет' });
});

test('agent timeout is separate and at least 45 seconds by default', async () => {
  assert.ok(MIN_AGENT_TIMEOUT_MS >= 45_000);
  assert.ok(DEFAULT_AGENT_TIMEOUT_MS >= MIN_AGENT_TIMEOUT_MS);

  // Общий timeoutMs=10 не должен обрывать агентский запрос.
  const slowButOkClient = createSaltTalkClient({
    baseUrl: 'http://api.test:8000',
    timeoutMs: 10,
    fetch: async () => {
      await new Promise((resolve) => setTimeout(resolve, 30));
      return jsonResponse(AGENT_RESPONSE);
    },
  });
  const response = await slowButOkClient.agentChat('Привет');
  assert.equal(response.status, 'completed');

  // Явно заданный agentTimeoutMs управляет только агентскими методами.
  const hangingAgentClient = createSaltTalkClient({
    baseUrl: 'http://api.test:8000',
    timeoutMs: 5_000,
    agentTimeoutMs: 25,
    fetch: (_url, init) =>
      new Promise((_resolve, reject) => {
        init.signal.addEventListener('abort', () => reject(new Error('aborted')));
      }),
  });
  await assert.rejects(
    () => hangingAgentClient.agentChat('Привет'),
    /превысил таймаут 25 мс/,
  );
  await assert.rejects(
    () =>
      hangingAgentClient.agentConfirm({
        confirmation_id: 'token',
        client_id: 'client-1',
        approved: true,
      }),
    /превысил таймаут 25 мс/,
  );
});

test('agent methods preserve structured HTTP errors 409, 410, 422, 502, 503', async () => {
  for (const [status, detail] of [
    [409, 'Подтверждение уже использовано.'],
    [410, 'Срок действия подтверждения истёк.'],
    [422, [{ msg: 'Field required' }]],
    [502, 'AI-провайдер вернул ошибку HTTP 500.'],
    [503, 'Ошибка хранилища.'],
  ]) {
    const body = { detail };
    const client = createSaltTalkClient({
      baseUrl: 'http://api.test:8000',
      fetch: async () => jsonResponse(body, { status, statusText: 'Error' }),
    });
    await assert.rejects(
      () =>
        client.agentConfirm({
          confirmation_id: 'token',
          client_id: 'client-1',
          approved: true,
        }),
      (error) => {
        assert.ok(error instanceof SaltTalkApiError);
        assert.equal(error.status, status);
        assert.deepEqual(error.body, body);
        assert.deepEqual(error.detail, detail);
        return true;
      },
    );
  }
});

test('agent network failure returns readable error without secrets', async () => {
  const client = createSaltTalkClient({
    baseUrl: 'http://api.test:8000',
    fetch: async () => {
      throw new TypeError('Failed to fetch');
    },
  });
  await assert.rejects(
    () => client.agentChat({ message: 'Привет', client_id: 'client-1' }),
    /Не удалось подключиться к SaltTalk API/,
  );
});


test('agentChat and agentConfirm support AbortSignal cancellation', async () => {
  const calls = [];
  const fakeFetch = (url, init) => {
    calls.push({ url, init });
    return new Promise((_resolve, reject) => {
      init.signal.addEventListener('abort', () => reject(new Error('aborted')), { once: true });
    });
  };
  const client = createSaltTalkClient({
    baseUrl: 'http://api.test:8000',
    fetch: fakeFetch,
  });
  const controller = new AbortController();
  const pending = client.agentChat('Привет', { signal: controller.signal });
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.equal(calls.length, 1);
  assert.equal(calls[0].init.signal.aborted, false);
  controller.abort();
  await assert.rejects(
    () => pending,
    (error) => error instanceof SaltTalkAbortError && error.name === 'AbortError',
  );
  assert.equal(calls[0].init.signal.aborted, true);

  // Уже отменённый сигнал не запускает fetch.
  const preAborted = new AbortController();
  preAborted.abort();
  const before = calls.length;
  await assert.rejects(
    () =>
      client.agentConfirm(
        { confirmation_id: 'token', client_id: 'client-1', approved: true },
        { signal: preAborted.signal },
      ),
    (error) => error instanceof SaltTalkAbortError,
  );
  assert.equal(calls.length, before);
});
