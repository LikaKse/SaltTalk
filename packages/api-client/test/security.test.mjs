import assert from 'node:assert/strict';
import { test } from 'node:test';

import { createAgentSession, createSaltTalkClient } from '../dist/index.js';

function jsonResponse(body, { status = 200, statusText = 'OK' } = {}) {
  return { ok: status >= 200 && status < 300, status, statusText, async json() { return body; } };
}

function memoryStorage(initial = {}) {
  const data = new Map(Object.entries(initial));
  return {
    data,
    getItem(key) { return data.has(key) ? data.get(key) : null; },
    setItem(key, value) { data.set(key, String(value)); },
    removeItem(key) { data.delete(key); },
  };
}

test('AUD-07: credential and demo access headers are sent only to intended endpoints', async () => {
  const calls = [];
  const fakeFetch = async (url, init) => {
    calls.push({ url, init });
    if (url.endsWith('/api/translate')) {
      return jsonResponse({ text: 'мама', translated: 'масамаса', direction: 'to_salty' });
    }
    if (url.endsWith('/api/agent/chat')) {
      return jsonResponse({
        message: 'Готово',
        status: 'completed',
        tool_calls: [],
        client_id: 'academy-user',
        conversation_id: 'conv-1',
        pending_confirmation: null,
        sources: [],
        provider: 'mock',
        model: 'mock-salt-v1',
        is_mock: true,
        notice: null,
      });
    }
    if (url.endsWith('/api/agent/confirm')) {
      return jsonResponse({
        message: 'Подтверждено',
        status: 'completed',
        tool_calls: [],
        client_id: 'academy-user',
        conversation_id: 'conv-1',
        pending_confirmation: null,
        sources: [],
        provider: 'mock',
        model: 'mock-salt-v1',
        is_mock: true,
        notice: null,
      });
    }
    throw new Error('Unexpected URL ' + url);
  };
  const client = createSaltTalkClient({
    baseUrl: 'https://demo.example',
    fetch: fakeFetch,
    demoAccessCode: 'InviteCode_2026!',
  });
  client.setAcademyCredential('academy-secret-credential');
  await client.translate('мама');
  await client.agentChat({ message: 'Привет', client_id: 'academy-user' });
  await client.agentConfirm({
    confirmation_id: 'confirmation-1',
    client_id: 'academy-user',
    approved: true,
  });
  assert.equal(calls[0].init.headers['X-Academy-Credential'], undefined);
  assert.equal(calls[1].init.headers['X-Academy-Credential'], 'academy-secret-credential');
  assert.equal(calls[2].init.headers['X-Academy-Credential'], 'academy-secret-credential');
  for (const call of calls) {
    assert.equal(call.init.headers['X-Demo-Access-Code'], 'InviteCode_2026!');
  }
});

test('AUD-07: agent session reuses Academy identity and drops legacy private state', async () => {
  let credentialSet = null;
  const requests = [];
  const fakeClient = {
    setAcademyCredential(credential) { credentialSet = credential; },
    async agentChat(request) {
      requests.push(request);
      return {
        message: 'Ответ',
        status: 'completed',
        tool_calls: [],
        client_id: request.client_id,
        conversation_id: 'conv-new',
        pending_confirmation: null,
        sources: [],
        provider: 'mock',
        model: 'mock-salt-v1',
        is_mock: true,
        notice: null,
      };
    },
    async agentConfirm() { throw new Error('not used'); },
  };
  const storage = memoryStorage({
    'salttalk.agent.client_id': 'legacy-agent-uuid',
    'salttalk.agent.conversation_id': 'legacy-conversation',
    'salttalk.agent.transcript': JSON.stringify([
      { id: '1', kind: 'user', text: 'старое сообщение', createdAt: '2026-01-01T00:00:00.000Z' },
    ]),
    'salttalk.agent.pending_confirmation': JSON.stringify({
      confirmation_id: 'old-confirmation',
      tool: 'save_translation',
      arguments: { text: 'мама', direction: 'to_salty' },
      summary: 'old',
      expires_at: '2027-01-01T00:00:00.000Z',
    }),
  });
  const session = createAgentSession({
    client: fakeClient,
    storage,
    identityProvider: async () => ({
      clientId: 'academy-user',
      credential: 'academy-secret-credential',
    }),
  });
  await session.hydrate();
  assert.equal(credentialSet, 'academy-secret-credential');
  const state = session.getState();
  assert.equal(state.clientId, 'academy-user');
  assert.equal(state.conversationId, null);
  assert.equal(state.pendingConfirmation, null);
  assert.deepEqual(state.messages, []);
  await session.sendMessage('Привет');
  assert.equal(requests[0].client_id, 'academy-user');
  assert.equal(requests[0].conversation_id, undefined);
  assert.equal(storage.data.get('salttalk.agent.client_id'), 'academy-user');
  session.dispose();
});
