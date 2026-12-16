import {
  API_ROUTES,
  type AiGenerateRequest,
  type AiGenerateResponse,
  type HealthResponse,
  type TranslateResponse,
} from '@salttalk/contracts';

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
}

export interface SaltTalkClient {
  health(): Promise<HealthResponse>;
  translate(text: string): Promise<TranslateResponse>;
  decode(text: string): Promise<TranslateResponse>;
  generateAi(request: AiGenerateRequest | string): Promise<AiGenerateResponse>;
}

export class SaltTalkApiError extends Error {
  readonly status: number;
  readonly body: unknown;

  constructor(message: string, status: number, body: unknown) {
    super(message);
    this.name = 'SaltTalkApiError';
    this.status = status;
    this.body = body;
    Object.setPrototypeOf(this, new.target.prototype);
  }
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
  const defaultHeaders = options.headers ?? {};

  async function request<T>(
    path: string,
    init: { method: 'GET' | 'POST'; body?: unknown },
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

    if (timeoutMs > 0) {
      const controller = new AbortController();
      requestInit.signal = controller.signal;
      timer = setTimeout(() => {
        timedOut = true;
        controller.abort();
      }, timeoutMs);
    }

    let response: FetchResponse;
    try {
      response = await fetchImpl(`${baseUrl}${path}`, requestInit);
    } catch (error) {
      if (timedOut) {
        throw new Error(`Запрос к SaltTalk API превысил таймаут ${timeoutMs} мс.`);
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
  };
}
