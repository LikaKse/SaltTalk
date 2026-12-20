/**
 * Расчёт оставшегося времени PvP-раунда.
 *
 * Контракт backend: `deadline_ts` и `server_now` — Unix-время в СЕКУНДАХ.
 * `receivedAtMs` и `nowMs` — миллисекунды клиента (`Date.now()`).
 * Если доступна серверная метка `server_now`, используем её как опорную точку,
 * чтобы расхождение часов клиента и сервера не ломало таймер.
 */
export interface PvpTimerOptions {
  nowMs?: number;
  /** Unix-секунды из того же match_state, что и deadline_ts. */
  serverNowTs?: number | null;
  /** Момент получения match_state на клиенте в миллисекундах. */
  receivedAtMs?: number | null;
}

export function pvpRemainingSeconds(
  deadlineTs: number | null | undefined,
  options: PvpTimerOptions = {},
): number {
  if (typeof deadlineTs !== 'number' || !Number.isFinite(deadlineTs) || deadlineTs <= 0) {
    return 0;
  }
  const nowMs = options.nowMs ?? Date.now();
  if (!Number.isFinite(nowMs)) {
    return 0;
  }
  const serverNowTs = options.serverNowTs;
  const receivedAtMs = options.receivedAtMs;
  let remainingMs: number;
  if (
    typeof serverNowTs === 'number' &&
    Number.isFinite(serverNowTs) &&
    serverNowTs > 0 &&
    typeof receivedAtMs === 'number' &&
    Number.isFinite(receivedAtMs) &&
    receivedAtMs >= 0
  ) {
    const totalMs = (deadlineTs - serverNowTs) * 1000;
    const elapsedMs = Math.max(0, nowMs - receivedAtMs);
    remainingMs = totalMs - elapsedMs;
  } else {
    // Fallback без серверной метки: deadline_ts всё равно в секундах.
    remainingMs = deadlineTs * 1000 - nowMs;
  }
  if (!Number.isFinite(remainingMs) || remainingMs <= 0) {
    return 0;
  }
  return Math.ceil(remainingMs / 1000);
}
