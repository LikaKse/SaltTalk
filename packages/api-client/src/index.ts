import {
  API_ROUTES,
  type AgentChatRequest,
  type AgentChatResponse,
  type AgentConfirmRequest,
  type AgentConfirmResponse,
  type AiGenerateRequest,
  type AiGenerateResponse,
  type HealthResponse,
  type TranslateResponse,
} from '@salttalk/contracts';
import { SaltTalkApiError } from './errors.js';

export { SaltTalkApiError } from './errors.js';

/**
 * Отдельный таймаут агентских запросов.
 * Backend deadline по умолчанию 30 с (максимум 40 с), Nginx proxy_read_timeout 45 с;
 * поэтому клиент ждёт 50 с и не увеличивает таймаут остальных endpoint'ов (15 с).
 */
export const MIN_AGENT_TIMEOUT_MS = 45_000;
export const DEFAULT_AGENT_TIMEOUT_MS = 50_000;

/**
 * Минимальный структурный тип fetch, совместимый и с браузером, и с React Native.
 * Позволяет также подменять транспорт в тестах.
 */
export interface FetchRequestInit {
  method?: string;
  headers?: Record<string, string>;
  body?: string;
  signal?: AbortSignal;
}

export interface FetchResponse {
  ok: boolean;
  status: number;
  statusText: string;
  json(): Promise<unknown>;
}

export type FetchLike = (input: string, init?: FetchRequestInit) => Promise<FetchResponse>;

export interface SaltTalkClientOptions {
  /** Базовый URL backend, например http://localhost:8000 (без /api). */
  baseUrl: string;
  /** Транспорт; по умолчанию globalThis.fetch. */
  fetch?: FetchLike;
  /** Дополнительные HTTP-заголовки (без секретов: клиент не должен хранить API-ключи). */
  headers?: Record<string, string>;
  /** Таймаут запроса в миллисекундах, по умолчанию 15 000. */
  timeoutMs?: number;
  /** Отдельный таймаут agentChat/agentConfirm; по умолчанию 50 000 (>= 45 000). */
  agentTimeoutMs?: number;
}

export interface SaltTalkClient {
  health(): Promise<HealthResponse>;
  translate(text: string): Promise<TranslateResponse>;
  decode(text: string): Promise<TranslateResponse>;
  generateAi(request: AiGenerateRequest | string): Promise<AiGenerateResponse>;
  agentChat(request: AgentChatRequest | string): Promise<AgentChatResponse>;
  agentConfirm(request: AgentConfirmRequest): Promise<AgentConfirmResponse>;
}

function extractDetail(body: unknown): string | null {
  if (typeof body === 'object' && body !== null && 'detail' in body) {
    const detail = (body as { detail: unknown }).detail;
    if (typeof detail === 'string' && detail.trim()) {
      return detail.trim();
    }
    if (Array.isArray(detail)) {
      const messages = detail
        .map((item) => {
          if (
            typeof item === 'object' &&
            item !== null &&
            'msg' in item &&
            typeof (item as { msg: unknown }).msg === 'string'
          ) {
            return (item as { msg: string }).msg;
          }
          return null;
        })
        .filter((message): message is string => Boolean(message));
      if (messages.length > 0) {
        return messages.join('; ');
      }
    }
  }
  return null;
}

function normalizeBaseUrl(baseUrl: string): string {
  const trimmed = baseUrl.trim().replace(/\/+$/, '');
  if (!trimmed) {
    throw new Error('Не задан baseUrl для SaltTalk API.');
  }
  return trimmed;
}

function getDefaultFetch(): FetchLike {
  if (typeof globalThis === 'undefined' || typeof globalThis.fetch !== 'function') {
    throw new Error('fetch недоступен в этой среде. Передайте fetch в опциях клиента.');
  }
  return globalThis.fetch.bind(globalThis) as unknown as FetchLike;
}

export function createSaltTalkClient(options: SaltTalkClientOptions): SaltTalkClient {
  const baseUrl = normalizeBaseUrl(options.baseUrl);
  const fetchImpl = options.fetch ?? getDefaultFetch();
  const timeoutMs = options.timeoutMs ?? 15_000;
  const agentTimeoutMs = options.agentTimeoutMs ?? DEFAULT_AGENT_TIMEOUT_MS;
  const defaultHeaders = options.headers ?? {};

  async function request<T>(
    path: string,
    init: { method: 'GET' | 'POST'; body?: unknown },
    requestTimeoutMs: number = timeoutMs,
  ): Promise<T> {
    const headers: Record<string, string> = {
      Accept: 'application/json',
      ...defaultHeaders,
    };
    const requestInit: FetchRequestInit = { method: init.method, headers };

    if (init.body !== undefined) {
      headers['Content-Type'] = 'application/json';
      requestInit.body = JSON.stringify(init.body);
    }

    let timedOut = false;
    let timer: ReturnType<typeof setTimeout> | undefined;

    if (requestTimeoutMs > 0) {
      const controller = new AbortController();
      requestInit.signal = controller.signal;
      timer = setTimeout(() => {
        timedOut = true;
        controller.abort();
      }, requestTimeoutMs);
    }

    let response: FetchResponse;
    try {
      response = await fetchImpl(`${baseUrl}${path}`, requestInit);
    } catch (error) {
      if (timedOut) {
        throw new Error(`Запрос к SaltTalk API превысил таймаут ${requestTimeoutMs} мс.`);
      }
      const reason = error instanceof Error ? error.message : String(error);
      throw new Error(`Не удалось подключиться к SaltTalk API (${baseUrl}): ${reason}`);
    } finally {
      if (timer !== undefined) {
        clearTimeout(timer);
      }
    }

    let responseBody: unknown = null;
    try {
      responseBody = await response.json();
    } catch {
      responseBody = null;
    }

    if (!response.ok) {
      const detail = extractDetail(responseBody);
      const statusLabel = `HTTP ${response.status}${response.statusText ? ` ${response.statusText}` : ''}`;
      throw new SaltTalkApiError(
        detail ? `SaltTalk API: ${detail} (${statusLabel})` : `SaltTalk API вернул ошибку (${statusLabel}).`,
        response.status,
        responseBody,
      );
    }

    return responseBody as T;
  }

  return {
    health() {
      return request<HealthResponse>(API_ROUTES.health, { method: 'GET' });
    },
    translate(text: string) {
      return request<TranslateResponse>(API_ROUTES.translate, {
        method: 'POST',
        body: { text },
      });
    },
    decode(text: string) {
      return request<TranslateResponse>(API_ROUTES.decode, {
        method: 'POST',
        body: { text },
      });
    },
    generateAi(requestOrPrompt: AiGenerateRequest | string) {
      const payload: AiGenerateRequest =
        typeof requestOrPrompt === 'string' ? { prompt: requestOrPrompt } : requestOrPrompt;
      return request<AiGenerateResponse>(API_ROUTES.aiGenerate, {
        method: 'POST',
        body: payload,
      });
    },
    agentChat(requestOrMessage: AgentChatRequest | string) {
      const input: AgentChatRequest =
        typeof requestOrMessage === 'string'
          ? { message: requestOrMessage }
          : requestOrMessage;
      const payload: AgentChatRequest = { message: input.message };
      if (input.history !== undefined) {
        payload.history = input.history;
      }
      if (input.client_id !== undefined) {
        payload.client_id = input.client_id;
      }
      if (input.conversation_id !== undefined) {
        payload.conversation_id = input.conversation_id;
      }
      return request<AgentChatResponse>(
        API_ROUTES.agentChat,
        { method: 'POST', body: payload },
        agentTimeoutMs,
      );
    },
    agentConfirm(requestPayload: AgentConfirmRequest) {
      // Явно передаём только разрешённые поля: аргументы pending action
      // нельзя подменить или добавить через тело подтверждения.
      const payload: AgentConfirmRequest = {
        confirmation_id: requestPayload.confirmation_id,
        client_id: requestPayload.client_id,
        approved: requestPayload.approved,
      };
      if (requestPayload.conversation_id !== undefined) {
        payload.conversation_id = requestPayload.conversation_id;
      }
      return request<AgentConfirmResponse>(
        API_ROUTES.agentConfirm,
        { method: 'POST', body: payload },
        agentTimeoutMs,
      );
    },
  };
}

export * from './agent-session.js';
export * from './agent-presentation.js';
