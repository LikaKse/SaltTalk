import assert from 'node:assert/strict';
import { test } from 'node:test';

import { createSaltTalkClient, SaltTalkApiError } from '../dist/index.js';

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

test('builds URLs from baseUrl and calls shared API routes', async () => {
  const calls = [];
  const fakeFetch = async (url, init) => {
    calls.push({ url, init });
    if (url.endsWith('/health')) {
      return jsonResponse({
        status: 'ok',
        service: 'salttalk-api',
        version: '0.1.0',
        ai: {
          provider: 'mock',
          model: 'mock-salt-v1',
          is_mock: true,
          available: true,
          notice: 'Mock-режим',
        },
      });
    }
    if (url.endsWith('/api/translate')) {
      return jsonResponse({ text: 'мама', translated: 'масамаса', direction: 'to_salty' });
    }
    if (url.endsWith('/api/translate/decode')) {
      return jsonResponse({ text: 'масамаса', translated: 'мама', direction: 'from_salty' });
    }
    if (url.endsWith('/api/ai/generate')) {
      return jsonResponse({
        prompt: 'Про кота',
        plain_phrase: 'Кот',
        salty_phrase: 'Косот',
        explanation: 'Шутка',
        provider: 'mock',
        model: 'mock-salt-v1',
        is_mock: true,
        notice: 'Mock-режим',
      });
    }
    throw new Error(`Unexpected URL: ${url}`);
  };

  const client = createSaltTalkClient({ baseUrl: 'http://api.test:8000/', fetch: fakeFetch });

  const health = await client.health();
  assert.equal(health.ai.is_mock, true);

  const encoded = await client.translate('мама');
  assert.equal(encoded.translated, 'масамаса');
  assert.equal(encoded.direction, 'to_salty');

  const decoded = await client.decode('масамаса');
  assert.equal(decoded.translated, 'мама');
  assert.equal(decoded.direction, 'from_salty');

  const generated = await client.generateAi({ prompt: 'Про кота' });
  assert.equal(generated.is_mock, true);
  assert.equal(generated.salty_phrase, 'Косот');

  assert.deepEqual(
    calls.map((call) => call.url),
    [
      'http://api.test:8000/health',
      'http://api.test:8000/api/translate',
      'http://api.test:8000/api/translate/decode',
      'http://api.test:8000/api/ai/generate',
    ],
  );
  assert.equal(calls[0].init.method, 'GET');
  assert.equal(calls[0].init.body, undefined);
  assert.equal(calls[1].init.method, 'POST');
  assert.equal(calls[1].init.headers['Content-Type'], 'application/json');
  assert.equal(calls[1].init.headers.Accept, 'application/json');
  assert.deepEqual(JSON.parse(calls[1].init.body), { text: 'мама' });
  assert.deepEqual(JSON.parse(calls[3].init.body), { prompt: 'Про кота' });
});

test('accepts a plain string prompt for generateAi and custom headers', async () => {
  let captured;
  const fakeFetch = async (url, init) => {
    captured = { url, init };
    return jsonResponse({});
  };
  const client = createSaltTalkClient({
    baseUrl: 'http://api.test:8000',
    fetch: fakeFetch,
    headers: { 'X-Client': 'test' },
  });

  await client.generateAi('Про море');

  assert.equal(captured.init.headers['X-Client'], 'test');
  assert.deepEqual(JSON.parse(captured.init.body), { prompt: 'Про море' });
});

test('throws SaltTalkApiError with FastAPI detail on HTTP errors', async () => {
  const fakeFetch = async () =>
    jsonResponse({ detail: 'AI-провайдер openai не настроен' }, { status: 503, statusText: 'Service Unavailable' });
  const client = createSaltTalkClient({ baseUrl: 'http://api.test:8000', fetch: fakeFetch });

  await assert.rejects(
    () => client.generateAi('Про кота'),
    (error) => {
      assert.ok(error instanceof SaltTalkApiError);
      assert.equal(error.status, 503);
      assert.match(error.message, /AI-провайдер openai не настроен/);
      assert.equal(error.body.detail, 'AI-провайдер openai не настроен');
      return true;
    },
  );
});

test('formats validation error lists from FastAPI', async () => {
  const fakeFetch = async () =>
    jsonResponse(
      { detail: [{ msg: 'Field required' }, { msg: 'prompt не должен быть пустым' }] },
      { status: 422, statusText: 'Unprocessable Content' },
    );
  const client = createSaltTalkClient({ baseUrl: 'http://api.test:8000', fetch: fakeFetch });

  await assert.rejects(
    () => client.generateAi({ prompt: '' }),
    (error) => error instanceof SaltTalkApiError && /Field required; prompt/.test(error.message),
  );
});

test('wraps network failures and timeouts with readable messages', async () => {
  const networkClient = createSaltTalkClient({
    baseUrl: 'http://api.test:8000',
    fetch: async () => {
      throw new TypeError('Failed to fetch');
    },
  });
  await assert.rejects(() => networkClient.health(), /Не удалось подключиться к SaltTalk API/);

  const hangingFetch = (_url, init) =>
    new Promise((_resolve, reject) => {
      init.signal.addEventListener('abort', () => reject(new Error('aborted')));
    });
  const timeoutClient = createSaltTalkClient({
    baseUrl: 'http://api.test:8000',
    fetch: hangingFetch,
    timeoutMs: 10,
  });
  await assert.rejects(() => timeoutClient.health(), /превысил таймаут 10 мс/);
});

test('requires a non-empty baseUrl', () => {
  assert.throws(() => createSaltTalkClient({ baseUrl: '   ', fetch: async () => jsonResponse({}) }));
});

test('adds academy credential header only for academy requests and supports clearing it', async () => {
  const calls = [];
  const fakeFetch = async (url, init) => {
    calls.push({ url, init });
    return jsonResponse({});
  };
  const client = createSaltTalkClient({ baseUrl: 'http://api.test:8000', fetch: fakeFetch });

  await client.academyProfile('agent-1');
  assert.equal(calls[0].init.headers['X-Academy-Credential'], undefined);

  const marker = 'TEST_CREDENTIAL_MARKER_9f2a';
  client.setAcademyCredential(marker);
  await client.academyProfile('agent-1');
  await client.academyUpdateOnboarding({
    client_id: 'agent-1',
    action: 'training',
    step: 7,
    answer: 'косот',
  });
  await client.academyPvpTicket({ client_id: 'agent-1' });
  await client.academyLeaderboard('agent-1');
  assert.equal(calls[1].init.headers['X-Academy-Credential'], marker);
  assert.equal(calls[2].init.headers['X-Academy-Credential'], marker);
  assert.equal(calls[3].init.headers['X-Academy-Credential'], marker);
  assert.equal(calls[4].init.headers['X-Academy-Credential'], marker);
  assert.equal(calls[3].url, 'http://api.test:8000/api/academy/pvp/ticket');
  assert.equal(calls[3].init.method, 'POST');
  assert.deepEqual(JSON.parse(calls[3].init.body), { client_id: 'agent-1' });
  assert.deepEqual(JSON.parse(calls[2].init.body), {
    client_id: 'agent-1',
    action: 'training',
    step: 7,
    answer: 'косот',
  });

  await client.health();
  assert.equal(calls[5].init.headers['X-Academy-Credential'], undefined);

  client.setAcademyCredential(null);
  await client.academyProfile('agent-1');
  assert.equal(calls[6].init.headers['X-Academy-Credential'], undefined);
});

test('registers anonymous agent and uses shared bot match lifecycle routes', async () => {
  const calls = [];
  const fakeFetch = async (url, init) => {
    calls.push({ url, init });
    return jsonResponse({});
  };
  const client = createSaltTalkClient({ baseUrl: 'http://api.test:8000', fetch: fakeFetch });

  await client.academyRegister();
  await client.academyRegister('custom-agent');
  assert.equal(calls[0].url, 'http://api.test:8000/api/academy/agents');
  assert.deepEqual(JSON.parse(calls[0].init.body), {});
  assert.deepEqual(JSON.parse(calls[1].init.body), { client_id: 'custom-agent' });

  await client.academyCreateBotMatch({
    client_id: 'agent-1',
    mode: 'mixed',
    difficulty: 'normal',
  });
  await client.academyGetBotMatch('bot-1', 'agent-1');
  await client.academyAnswerBotMatch('bot-1', {
    client_id: 'agent-1',
    round_index: 0,
    answer: 'opt-0',
  });
  await client.academyNextBotRound('bot-1', { client_id: 'agent-1' });
  assert.deepEqual(
    calls.slice(2).map((call) => [call.url, call.init.method]),
    [
      ['http://api.test:8000/api/academy/arena/matches', 'POST'],
      ['http://api.test:8000/api/academy/arena/matches/bot-1?client_id=agent-1', 'GET'],
      ['http://api.test:8000/api/academy/arena/matches/bot-1/answer', 'POST'],
      ['http://api.test:8000/api/academy/arena/matches/bot-1/next', 'POST'],
    ],
  );
});
