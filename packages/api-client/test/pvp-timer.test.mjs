import assert from 'node:assert/strict';
import { test } from 'node:test';

import { pvpRemainingSeconds } from '../dist/index.js';

test('AUD-01: timer starts near 25 seconds using server_now and fixed client receive time', () => {
  const deadlineTs = 1_700_000_025; // Unix seconds
  const serverNowTs = 1_700_000_000; // Unix seconds
  const receivedAtMs = 50_000;
  assert.equal(
    pvpRemainingSeconds(deadlineTs, {
      nowMs: 50_000,
      serverNowTs,
      receivedAtMs,
    }),
    25,
  );
});

test('AUD-01: timer counts down in the middle of a round', () => {
  const options = {
    serverNowTs: 1_700_000_000,
    receivedAtMs: 10_000,
  };
  assert.equal(
    pvpRemainingSeconds(1_700_000_025, { ...options, nowMs: 10_000 + 10_000 }),
    15,
  );
  assert.equal(
    pvpRemainingSeconds(1_700_000_025, { ...options, nowMs: 10_000 + 12_400 }),
    13,
  );
});

test('AUD-01: timer reaches zero at and after deadline', () => {
  const options = {
    serverNowTs: 1_700_000_000,
    receivedAtMs: 10_000,
  };
  assert.equal(
    pvpRemainingSeconds(1_700_000_025, { ...options, nowMs: 10_000 + 25_000 }),
    0,
  );
  assert.equal(
    pvpRemainingSeconds(1_700_000_025, { ...options, nowMs: 10_000 + 60_000 }),
    0,
  );
});

test('AUD-01: new round deadline restarts timer', () => {
  const receivedAtMs = 20_000;
  const oldDeadline = 1_700_000_025;
  const newDeadline = 1_700_000_060;
  assert.equal(
    pvpRemainingSeconds(newDeadline, {
      nowMs: receivedAtMs,
      serverNowTs: 1_700_000_035,
      receivedAtMs,
    }),
    25,
  );
  assert.notEqual(oldDeadline, newDeadline);
});

test('AUD-01: reconnect restores remaining time from server state', () => {
  // Игрок переподключился через 5 секунд после получения состояния сервера.
  assert.equal(
    pvpRemainingSeconds(1_700_000_045, {
      nowMs: 85_000,
      serverNowTs: 1_700_000_020,
      receivedAtMs: 80_000,
    }),
    20,
  );
});

test('AUD-01: invalid deadline and invalid clocks return zero safely', () => {
  const nowMs = Date.now();
  for (const deadline of [null, undefined, Number.NaN, 0, -1, Number.POSITIVE_INFINITY, '123']) {
    assert.equal(pvpRemainingSeconds(deadline, { nowMs }), 0);
  }
  assert.equal(
    pvpRemainingSeconds(1_700_000_025, {
      nowMs: Number.NaN,
      serverNowTs: 1_700_000_000,
      receivedAtMs: 10_000,
    }),
    0,
  );
  // Некорректный server_now не ломает fallback по секундам.
  assert.equal(
    pvpRemainingSeconds(1_700_000_025, {
      nowMs: 1_700_000_015_000,
      serverNowTs: Number.NaN,
      receivedAtMs: 0,
    }),
    10,
  );
});

test('AUD-01: deadline_ts contract is Unix seconds, not milliseconds', () => {
  const deadlineSeconds = 1_700_000_025;
  // Если ошибочно сравнивать секунды с Date.now() в миллисекундах, получится 0.
  assert.equal(
    pvpRemainingSeconds(deadlineSeconds, { nowMs: 1_700_000_015_000 }),
    10,
  );
  // Передача миллисекунд вместо секунд дала бы абсурдно большое значение,
  // то есть helper действительно ожидает секунды.
  assert.ok(
    pvpRemainingSeconds(deadlineSeconds * 1000, { nowMs: 1_700_000_015_000 }) > 1_000_000,
  );
});

test('AUD-01: server clock skew does not break timer', () => {
  // Часы клиента сильно впереди серверных, но отсчёт идёт от server_now + локальной задержки.
  assert.equal(
    pvpRemainingSeconds(1_700_000_025, {
      nowMs: 9_000_000_000,
      serverNowTs: 1_700_000_000,
      receivedAtMs: 9_000_000_000,
    }),
    25,
  );
  assert.equal(
    pvpRemainingSeconds(1_700_000_025, {
      nowMs: 9_000_000_000 + 9_000,
      serverNowTs: 1_700_000_000,
      receivedAtMs: 9_000_000_000,
    }),
    16,
  );
});
