/**
 * Платформенно-независимая сессия AI-агента для Web и Mobile.
 * Хранит только анонимные идентификаторы, транскрипт и pending confirmation;
 * не содержит API-ключей и не доверяет тексту модели как подтверждению.
 */

import type {
  AgentChatRequest,
  AgentChatResponse,
  AgentConfirmResponse,
  AgentStatus,
  AgentToolTrace,
  PendingConfirmation,
} from '@salttalk/contracts';

import type { SaltTalkClient } from './index.js';
import { SaltTalkAbortError, SaltTalkApiError } from './errors.js';

export const AGENT_STORAGE_KEYS = {
  clientId: 'salttalk.agent.client_id',
  conversationId: 'salttalk.agent.conversation_id',
  pendingConfirmation: 'salttalk.agent.pending_confirmation',
  transcript: 'salttalk.agent.transcript',
} as const;

export interface AgentStorage {
  getItem(key: string): Promise<string | null> | string | null;
  setItem(key: string, value: string): Promise<void> | void;
  removeItem(key: string): Promise<void> | void;
}

export type AgentSessionErrorKind = 'client' | 'http' | 'network' | 'timeout' | 'unexpected';

export interface AgentSessionError {
  kind: AgentSessionErrorKind;
  message: string;
  status: number | null;
  body: unknown;
  detail: unknown;
}

export interface AgentUiUserMessage {
  id: string;
  kind: 'user';
  text: string;
  createdAt: string;
}

export interface AgentUiAssistantMessage {
  id: string;
  kind: 'assistant';
  response: AgentChatResponse;
  createdAt: string;
}

export type AgentUiMessage = AgentUiUserMessage | AgentUiAssistantMessage;

export interface AgentSessionState {
  hydrated: boolean;
  clientId: string;
  conversationId: string | null;
  pendingConfirmation: PendingConfirmation | null;
  pendingExpired: boolean;
  messages: AgentUiMessage[];
  sending: boolean;
  confirming: boolean;
  confirmingDecision: 'approve' | 'reject' | null;
  error: AgentSessionError | null;
  /** Неошибочное информационное уведомление, например «Генерация остановлена». */
  notice: string | null;
}

export interface AgentSession {
  getState(): AgentSessionState;
  subscribe(listener: () => void): () => void;
  hydrate(): Promise<void>;
  sendMessage(message: string): Promise<AgentChatResponse | null>;
  cancelRequest(): boolean;
  confirmPending(approved: boolean): Promise<AgentConfirmResponse | null>;
  startNewConversation(): Promise<void>;
  refreshPendingExpiry(): boolean;
  clearError(): void;
  dispose(): void;
}

export interface AgentIdentity {
  clientId: string;
  credential?: string | null;
}

export interface AgentSessionOptions {
  client: Pick<SaltTalkClient, 'agentChat' | 'agentConfirm'> &
    Partial<Pick<SaltTalkClient, 'setAcademyCredential'>>;
  storage: AgentStorage;
  /**
   * AUD-07: единая анонимная идентификация Academy. Если задана, сессия
   * использует подтверждённый client_id и credential вместо отдельного UUID.
   */
  identityProvider?: () => Promise<AgentIdentity>;
  now?: () => number;
  createId?: () => string;
  maxTranscriptEntries?: number;
}

const VALID_STATUSES: ReadonlySet<string> = new Set<AgentStatus>([
  'completed',
  'requires_confirmation',
  'tool_call_limit',
  'model_turn_limit',
  'deadline_exceeded',
]);
const ID_PATTERN = /^[A-Za-z0-9_.:-]{1,128}$/;
const TOOL_STATUSES: ReadonlySet<string> = new Set([
  'ok',
  'error',
  'pending_confirmation',
]);
const MAX_STORED_TRANSCRIPT = 100;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function generateUuid(): string {
  if (typeof globalThis !== 'undefined' && globalThis.crypto) {
    if (typeof globalThis.crypto.randomUUID === 'function') {
      return globalThis.crypto.randomUUID();
    }
  }
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (char) => {
    const random = Math.floor(Math.random() * 16);
    const value = char === 'x' ? random : (random & 0x3) | 0x8;
    return value.toString(16);
  });
}

function isValidId(value: string | null | undefined): value is string {
  return typeof value === 'string' && ID_PATTERN.test(value);
}

function parseDateMs(value: unknown): number | null {
  if (typeof value !== 'string') {
    return null;
  }
  const parsed = Date.parse(value);
  return Number.isFinite(parsed) ? parsed : null;
}

function isPendingExpired(pending: PendingConfirmation, nowMs: number): boolean {
  const expiresMs = parseDateMs(pending.expires_at);
  if (expiresMs === null) {
    return true;
  }
  return nowMs >= expiresMs;
}

function sanitizePendingConfirmation(value: unknown): PendingConfirmation | null {
  if (!isRecord(value)) {
    return null;
  }
  const confirmationId = value.confirmation_id;
  const tool = value.tool;
  const args = value.arguments;
  const summary = value.summary;
  const expiresAt = value.expires_at;
  if (
    typeof confirmationId !== 'string' ||
    !confirmationId.trim() ||
    typeof tool !== 'string' ||
    !tool.trim() ||
    !isRecord(args) ||
    typeof summary !== 'string' ||
    typeof expiresAt !== 'string' ||
    parseDateMs(expiresAt) === null
  ) {
    return null;
  }
  return {
    confirmation_id: confirmationId,
    tool,
    arguments: args,
    summary,
    expires_at: expiresAt,
  };
}

function sanitizeTrace(value: unknown): AgentToolTrace | null {
  if (!isRecord(value)) {
    return null;
  }
  if (
    typeof value.id !== 'string' ||
    typeof value.tool !== 'string' ||
    typeof value.status !== 'string' ||
    !TOOL_STATUSES.has(value.status) ||
    !isRecord(value.arguments)
  ) {
    return null;
  }
  const result = value.result ?? null;
  const error = value.error ?? null;
  if (result !== null && !isRecord(result)) {
    return null;
  }
  if (error !== null && typeof error !== 'string') {
    return null;
  }
  return {
    id: value.id,
    tool: value.tool,
    status: value.status as AgentToolTrace['status'],
    arguments: value.arguments,
    result: result as Record<string, unknown> | null,
    error: error as string | null,
  };
}

function sanitizeAgentResponse(value: unknown): AgentChatResponse | null {
  if (!isRecord(value)) {
    return null;
  }
  const notice = value.notice ?? null;
  const clientId = value.client_id ?? null;
  const conversationId = value.conversation_id ?? null;
  if (
    typeof value.message !== 'string' ||
    typeof value.status !== 'string' ||
    !VALID_STATUSES.has(value.status) ||
    !Array.isArray(value.tool_calls) ||
    !Array.isArray(value.sources) ||
    typeof value.provider !== 'string' ||
    (value.provider !== 'mock' && value.provider !== 'openai') ||
    typeof value.model !== 'string' ||
    typeof value.is_mock !== 'boolean' ||
    (notice !== null && typeof notice !== 'string') ||
    (clientId !== null && typeof clientId !== 'string') ||
    (conversationId !== null && typeof conversationId !== 'string')
  ) {
    return null;
  }
  const toolCalls: AgentToolTrace[] = [];
  for (const item of value.tool_calls) {
    const trace = sanitizeTrace(item);
    if (!trace) {
      return null;
    }
    toolCalls.push(trace);
  }
  const sources: AgentChatResponse['sources'] = [];
  for (const item of value.sources) {
    if (!isRecord(item)) {
      return null;
    }
    const score = item.score ?? null;
    if (
      typeof item.id !== 'string' ||
      typeof item.title !== 'string' ||
      typeof item.text !== 'string' ||
      (score !== null && typeof score !== 'number')
    ) {
      return null;
    }
    sources.push({
      id: item.id,
      title: item.title,
      text: item.text,
      score: score as number | null,
    });
  }
  let pending: PendingConfirmation | null = null;
  const rawPending = value.pending_confirmation ?? null;
  if (rawPending !== null) {
    pending = sanitizePendingConfirmation(rawPending);
    if (!pending) {
      return null;
    }
  }
  return {
    message: value.message,
    status: value.status as AgentStatus,
    tool_calls: toolCalls,
    client_id: clientId as string | null,
    conversation_id: conversationId as string | null,
    pending_confirmation: pending,
    sources,
    provider: value.provider,
    model: value.model,
    is_mock: value.is_mock,
    notice: notice as string | null,
  };
}

function parseTranscript(raw: string | null, maxEntries: number): AgentUiMessage[] {
  if (!raw) {
    return [];
  }
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) {
      return [];
    }
    const messages: AgentUiMessage[] = [];
    for (const item of parsed) {
      if (!isRecord(item) || typeof item.id !== 'string' || typeof item.createdAt !== 'string') {
        continue;
      }
      if (item.kind === 'user' && typeof item.text === 'string') {
        messages.push({
          id: item.id,
          kind: 'user',
          text: item.text,
          createdAt: item.createdAt,
        });
      } else if (item.kind === 'assistant') {
        const response = sanitizeAgentResponse(item.response);
        if (response) {
          messages.push({
            id: item.id,
            kind: 'assistant',
            response,
            createdAt: item.createdAt,
          });
        }
      }
    }
    return messages.slice(-maxEntries);
  } catch {
    return [];
  }
}

async function readStorage(storage: AgentStorage, key: string): Promise<string | null> {
  try {
    return await storage.getItem(key);
  } catch {
    return null;
  }
}

async function writeStorage(
  storage: AgentStorage,
  key: string,
  value: string | null,
): Promise<void> {
  try {
    if (value === null) {
      await storage.removeItem(key);
    } else {
      await storage.setItem(key, value);
    }
  } catch {
    // Ошибка локального хранилища не должна ломать работу агента в памяти.
  }
}

function normalizeAgentError(error: unknown): AgentSessionError {
  if (error instanceof SaltTalkApiError) {
    const detail = error.detail;
    const detailText = typeof detail === 'string' && detail.trim() ? detail.trim() : null;
    let message = detailText ?? error.message;
    if (!message.trim()) {
      message = 'Не удалось выполнить запрос к агенту.';
    }
    if (error.status === 409 && !detailText) {
      message = 'Подтверждение уже использовано.';
    } else if (error.status === 410 && !detailText) {
      message = 'Срок действия подтверждения истёк.';
    } else if (error.status === 422 && !detailText) {
      message = 'Некорректные данные запроса.';
    }
    return {
      kind: 'http',
      message,
      status: error.status,
      body: error.body,
      detail,
    };
  }
  if (error instanceof Error) {
    const message = error.message.trim() || 'Не удалось выполнить запрос. Попробуйте ещё раз.';
    const kind: AgentSessionErrorKind = /таймаут|timeout/i.test(message)
      ? 'timeout'
      : 'network';
    return {
      kind,
      message,
      status: null,
      body: null,
      detail: null,
    };
  }
  return {
    kind: 'unexpected',
    message: 'Не удалось выполнить запрос. Попробуйте ещё раз.',
    status: null,
    body: null,
    detail: null,
  };
}

interface ActiveSend {
  id: number;
  controller: AbortController | null;
  cancelled: boolean;
}

class SaltTalkAgentSession implements AgentSession {
  private readonly _client: Pick<SaltTalkClient, 'agentChat' | 'agentConfirm'> &
    Partial<Pick<SaltTalkClient, 'setAcademyCredential'>>;
  private readonly _storage: AgentStorage;
  private readonly _identityProvider?: () => Promise<AgentIdentity>;
  private readonly _now: () => number;
  private readonly _createId: () => string;
  private readonly _maxTranscriptEntries: number;
  private readonly _listeners = new Set<() => void>();
  private _state: AgentSessionState;
  private _hydratePromise: Promise<void> | null = null;
  private _expiryTimer: ReturnType<typeof setTimeout> | null = null;
  private _activeSend: ActiveSend | null = null;
  private _sendCounter = 0;

  constructor(options: AgentSessionOptions) {
    this._client = options.client;
    this._storage = options.storage;
    this._identityProvider = options.identityProvider;
    this._now = options.now ?? Date.now;
    this._createId = options.createId ?? generateUuid;
    this._maxTranscriptEntries = Math.max(
      1,
      options.maxTranscriptEntries ?? MAX_STORED_TRANSCRIPT,
    );
    this._state = {
      hydrated: false,
      clientId: '',
      conversationId: null,
      pendingConfirmation: null,
      pendingExpired: false,
      messages: [],
      sending: false,
      confirming: false,
      confirmingDecision: null,
      error: null,
      notice: null,
    };
  }

  getState = (): AgentSessionState => this._state;

  subscribe = (listener: () => void): (() => void) => {
    this._listeners.add(listener);
    return () => {
      this._listeners.delete(listener);
    };
  };

  hydrate(): Promise<void> {
    if (this._hydratePromise === null) {
      this._hydratePromise = this._hydrate();
    }
    return this._hydratePromise;
  }

  private async _hydrate(): Promise<void> {
    const storedClientId = await readStorage(this._storage, AGENT_STORAGE_KEYS.clientId);
    let clientId = isValidId(storedClientId) ? storedClientId : this._createId();
    let resetPrivateState = false;
    if (this._identityProvider) {
      const identity = await this._identityProvider();
      if (!identity || !isValidId(identity.clientId)) {
        throw new Error('Не удалось подтвердить анонимную идентификацию Academy.');
      }
      clientId = identity.clientId;
      if (identity.credential) {
        this._client.setAcademyCredential?.(identity.credential);
      }
      // Не присваиваем старую локальную историю/подтверждения новому client_id.
      if (storedClientId !== null && storedClientId !== clientId) {
        resetPrivateState = true;
      }
    }
    if (clientId !== storedClientId || resetPrivateState) {
      await writeStorage(this._storage, AGENT_STORAGE_KEYS.clientId, clientId);
    }

    const storedConversationId = await readStorage(
      this._storage,
      AGENT_STORAGE_KEYS.conversationId,
    );
    let conversationId = isValidId(storedConversationId) ? storedConversationId : null;
    if (storedConversationId !== null && conversationId === null) {
      await writeStorage(this._storage, AGENT_STORAGE_KEYS.conversationId, null);
    }

    const rawPending = await readStorage(
      this._storage,
      AGENT_STORAGE_KEYS.pendingConfirmation,
    );
    let pending: PendingConfirmation | null = null;
    if (rawPending) {
      try {
        pending = sanitizePendingConfirmation(JSON.parse(rawPending));
      } catch {
        pending = null;
      }
      if (!pending) {
        await writeStorage(this._storage, AGENT_STORAGE_KEYS.pendingConfirmation, null);
      }
    }

    const rawTranscript = await readStorage(this._storage, AGENT_STORAGE_KEYS.transcript);
    let messages = parseTranscript(rawTranscript, this._maxTranscriptEntries);
    if (resetPrivateState) {
      conversationId = null;
      pending = null;
      messages = [];
      await Promise.all([
        writeStorage(this._storage, AGENT_STORAGE_KEYS.conversationId, null),
        writeStorage(this._storage, AGENT_STORAGE_KEYS.pendingConfirmation, null),
        writeStorage(this._storage, AGENT_STORAGE_KEYS.transcript, null),
      ]);
    }
    const pendingExpired = pending ? isPendingExpired(pending, this._now()) : false;

    this._update({
      hydrated: true,
      clientId,
      conversationId,
      pendingConfirmation: pending,
      pendingExpired,
      messages,
    });
    this._scheduleExpiry();
  }

  async sendMessage(message: string): Promise<AgentChatResponse | null> {
    if (this._state.sending || this._state.confirming) {
      return null;
    }
    if (this._activeSend && !this._activeSend.cancelled) {
      return null;
    }
    const send: ActiveSend = {
      id: ++this._sendCounter,
      controller: null,
      cancelled: false,
    };
    this._activeSend = send;
    try {
      await this.hydrate();
      const cleaned = message.trim();
      if (!cleaned) {
        this._update({
          error: {
            kind: 'client',
            message: 'Введите сообщение агенту.',
            status: null,
            body: null,
            detail: null,
          },
        });
        return null;
      }
      if (this._state.sending || this._state.confirming) {
        return null;
      }
      if (this._state.pendingConfirmation) {
        const expired = isPendingExpired(this._state.pendingConfirmation, this._now());
        this._update({
          pendingExpired: expired || this._state.pendingExpired,
          error: {
            kind: 'client',
            message: expired || this._state.pendingExpired
              ? 'Срок действия подтверждения истёк. Начните новый диалог.'
              : 'Сначала подтвердите или отклоните действие.',
            status: null,
            body: null,
            detail: null,
          },
        });
        return null;
      }

      const userEntry: AgentUiUserMessage = {
        id: this._createId(),
        kind: 'user',
        text: cleaned,
        createdAt: this._isoNow(),
      };
      if (send.cancelled) {
        if (this._activeSend === send) {
          this._update({
            sending: false,
            error: null,
            notice: 'Генерация остановлена',
            messages: this._appendMessage(userEntry),
          });
          await this._persistAll();
        }
        return null;
      }

      const controller = new AbortController();
      send.controller = controller;
      this._update({
        sending: true,
        error: null,
        notice: null,
        messages: this._appendMessage(userEntry),
      });
      await this._persistAll();
      if (send.cancelled || controller.signal.aborted) {
        return null;
      }

      try {
        const request: AgentChatRequest = {
          message: cleaned,
          client_id: this._state.clientId,
        };
        if (this._state.conversationId) {
          request.conversation_id = this._state.conversationId;
        }
        const response = await this._client.agentChat(request, {
          signal: controller.signal,
        });
        if (
          send.cancelled ||
          controller.signal.aborted ||
          this._activeSend !== send
        ) {
          // Поздний ответ отменённого/заменённого запроса не попадает в чат.
          return null;
        }
        const assistantEntry: AgentUiAssistantMessage = {
          id: this._createId(),
          kind: 'assistant',
          response,
          createdAt: this._isoNow(),
        };
        const conversationId = response.conversation_id ?? this._state.conversationId;
        const pending = response.pending_confirmation;
        const pendingExpired = pending ? isPendingExpired(pending, this._now()) : false;
        this._activeSend = null;
        this._update({
          sending: false,
          conversationId,
          pendingConfirmation: pending,
          pendingExpired,
          messages: this._appendMessage(assistantEntry),
          error: null,
          notice: null,
        });
        await this._persistAll();
        this._scheduleExpiry();
        return response;
      } catch (error) {
        if (
          send.cancelled ||
          controller.signal.aborted ||
          (error instanceof SaltTalkAbortError) ||
          this._activeSend !== send
        ) {
          return null;
        }
        this._activeSend = null;
        const sessionError = normalizeAgentError(error);
        this._update({
          sending: false,
          error: sessionError,
          notice: null,
        });
        return null;
      }
    } finally {
      if (this._activeSend === send) {
        this._activeSend = null;
      }
    }
  }

  cancelRequest(): boolean {
    const send = this._activeSend;
    if (this._state.sending && send) {
      send.cancelled = true;
      send.controller?.abort();
      this._activeSend = null;
      this._update({
        sending: false,
        error: null,
        notice: 'Генерация остановлена',
      });
      return true;
    }
    if (send && !send.cancelled && !this._state.sending && !this._state.confirming) {
      // Отмена до старта HTTP-запроса (например, пока hydrate ещё выполнялся).
      send.cancelled = true;
      return true;
    }
    return false;
  }

  async confirmPending(approved: boolean): Promise<AgentConfirmResponse | null> {
    await this.hydrate();
    if (this._state.sending || this._state.confirming) {
      return null;
    }
    const pending = this._state.pendingConfirmation;
    if (!pending) {
      return null;
    }
    const expired = this._state.pendingExpired || isPendingExpired(pending, this._now());
    if (expired) {
      this._update({
        pendingExpired: true,
        error: {
          kind: 'http',
          message: 'Срок действия подтверждения истёк.',
          status: 410,
          body: null,
          detail: null,
        },
      });
      return null;
    }

    this._update({
      confirming: true,
      confirmingDecision: approved ? 'approve' : 'reject',
      error: null,
    });
    try {
      const response = await this._client.agentConfirm({
        confirmation_id: pending.confirmation_id,
        client_id: this._state.clientId,
        approved,
        conversation_id: this._state.conversationId,
      });
      const assistantEntry: AgentUiAssistantMessage = {
        id: this._createId(),
        kind: 'assistant',
        response,
        createdAt: this._isoNow(),
      };
      const conversationId = response.conversation_id ?? this._state.conversationId;
      const nextPending = response.pending_confirmation;
      const nextExpired = nextPending ? isPendingExpired(nextPending, this._now()) : false;
      this._update({
        confirming: false,
        confirmingDecision: null,
        conversationId,
        pendingConfirmation: nextPending,
        pendingExpired: nextExpired,
        messages: this._appendMessage(assistantEntry),
        error: null,
      });
      await this._persistAll();
      this._scheduleExpiry();
      return response;
    } catch (error) {
      const sessionError = normalizeAgentError(error);
      let pendingAfter: PendingConfirmation | null = pending;
      let pendingExpiredAfter = this._state.pendingExpired;
      let clearTimer = false;
      if (sessionError.status === 410) {
        pendingExpiredAfter = true;
        clearTimer = true;
      } else if (sessionError.status === 409 || sessionError.status === 404) {
        pendingAfter = null;
        pendingExpiredAfter = false;
        clearTimer = true;
      }
      this._update({
        confirming: false,
        confirmingDecision: null,
        pendingConfirmation: pendingAfter,
        pendingExpired: pendingExpiredAfter,
        error: sessionError,
      });
      await this._persistAll();
      if (clearTimer) {
        this._clearExpiryTimer();
      } else if (pendingAfter) {
        this._scheduleExpiry();
      }
      return null;
    }
  }

  async startNewConversation(): Promise<void> {
    await this.hydrate();
    if (this._state.sending || this._state.confirming) {
      return;
    }
    if (this._activeSend?.cancelled) {
      this._activeSend = null;
    }
    this._clearExpiryTimer();
    this._update({
      conversationId: null,
      pendingConfirmation: null,
      pendingExpired: false,
      messages: [],
      error: null,
      notice: null,
    });
    await this._persistAll();
  }

  refreshPendingExpiry(): boolean {
    const pending = this._state.pendingConfirmation;
    const expired = pending ? isPendingExpired(pending, this._now()) : false;
    if (expired !== this._state.pendingExpired) {
      this._update({ pendingExpired: expired });
    }
    return expired;
  }

  clearError(): void {
    if (this._state.error !== null || this._state.notice !== null) {
      this._update({ error: null, notice: null });
    }
  }

  dispose(): void {
    const send = this._activeSend;
    if (send) {
      send.cancelled = true;
      send.controller?.abort();
      this._activeSend = null;
    }
    this._clearExpiryTimer();
    this._listeners.clear();
  }

  private _appendMessage(message: AgentUiMessage): AgentUiMessage[] {
    return [...this._state.messages, message].slice(-this._maxTranscriptEntries);
  }

  private _isoNow(): string {
    return new Date(this._now()).toISOString();
  }

  private _update(patch: Partial<AgentSessionState>): void {
    this._state = { ...this._state, ...patch };
    for (const listener of Array.from(this._listeners)) {
      listener();
    }
  }

  private async _persistAll(): Promise<void> {
    const { clientId, conversationId, pendingConfirmation, messages } = this._state;
    await Promise.all([
      writeStorage(this._storage, AGENT_STORAGE_KEYS.clientId, clientId || null),
      writeStorage(
        this._storage,
        AGENT_STORAGE_KEYS.conversationId,
        conversationId,
      ),
      writeStorage(
        this._storage,
        AGENT_STORAGE_KEYS.pendingConfirmation,
        pendingConfirmation ? JSON.stringify(pendingConfirmation) : null,
      ),
      writeStorage(
        this._storage,
        AGENT_STORAGE_KEYS.transcript,
        JSON.stringify(messages.slice(-this._maxTranscriptEntries)),
      ),
    ]);
  }

  private _clearExpiryTimer(): void {
    if (this._expiryTimer !== null) {
      clearTimeout(this._expiryTimer);
      this._expiryTimer = null;
    }
  }

  private _scheduleExpiry(): void {
    this._clearExpiryTimer();
    const pending = this._state.pendingConfirmation;
    if (!pending || this._state.pendingExpired) {
      return;
    }
    const expiresMs = parseDateMs(pending.expires_at);
    if (expiresMs === null) {
      this._update({ pendingExpired: true });
      return;
    }
    const delay = expiresMs - this._now();
    if (delay <= 0) {
      this._update({ pendingExpired: true });
      return;
    }
    const handle = setTimeout(() => {
      this._expiryTimer = null;
      const current = this._state.pendingConfirmation;
      if (
        current &&
        current.confirmation_id === pending.confirmation_id &&
        isPendingExpired(current, this._now())
      ) {
        this._update({ pendingExpired: true });
      }
    }, Math.min(delay + 1, 2_147_483_647));
    const maybeUnref = handle as unknown as { unref?: () => void };
    if (maybeUnref && typeof maybeUnref.unref === 'function') {
      maybeUnref.unref();
    }
    this._expiryTimer = handle;
  }
}

export function createAgentSession(options: AgentSessionOptions): AgentSession {
  return new SaltTalkAgentSession(options);
}
