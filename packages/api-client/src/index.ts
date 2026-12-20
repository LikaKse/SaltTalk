import {
  API_ROUTES,
  type AgentChatRequest,
  type AgentChatResponse,
  type AgentConfirmRequest,
  type AgentConfirmResponse,
  type AiGenerateRequest,
  type AiGenerateResponse,
  type AcademyAnswerRequest,
  type AcademyBotAnswerRequest,
  type AcademyBotMatchCreateRequest,
  type AcademyBotMatchState,
  type AcademyBotNextRequest,
  type AcademyCardStatusRequest,
  type AcademyCardStatusResult,
  type AcademyContent,
  type AcademyLessonResult,
  type AcademyLeaderboard,
  type AcademyLevelCheckRequest,
  type AcademyLevelCheckResult,
  type AcademyMissionRequest,
  type AcademyMissionResult,
  type AcademyOnboardingRequest,
  type AcademyOnboardingResult,
  type AcademyProfile,
  type AcademyProfileRequest,
  type AcademyProfileUpdateResult,
  type AcademyPvpTicketRequest,
  type AcademyPvpTicketResponse,
  type AcademyRegisterResponse,
  type AcademyReview,
  type AcademyTermResult,
  type HealthResponse,
  type TranslateResponse,
} from '@salttalk/contracts';
import { SaltTalkAbortError, SaltTalkApiError } from './errors.js';

export { SaltTalkAbortError, SaltTalkApiError } from './errors.js';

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
  /** Необязательный код доступа закрытой ONLINE_DEMO (передаётся заголовком). */
  demoAccessCode?: string;
  /** Таймаут запроса в миллисекундах, по умолчанию 15 000. */
  timeoutMs?: number;
  /** Отдельный таймаут agentChat/agentConfirm; по умолчанию 50 000 (>= 45 000). */
  agentTimeoutMs?: number;
}

export interface AgentRequestOptions {
  /** Внешний AbortSignal для отмены активного запроса AI Partner. */
  signal?: AbortSignal;
}

export interface SaltTalkClient {
  health(): Promise<HealthResponse>;
  translate(text: string): Promise<TranslateResponse>;
  decode(text: string): Promise<TranslateResponse>;
  generateAi(request: AiGenerateRequest | string): Promise<AiGenerateResponse>;
  agentChat(request: AgentChatRequest | string, options?: AgentRequestOptions): Promise<AgentChatResponse>;
  agentConfirm(request: AgentConfirmRequest, options?: AgentRequestOptions): Promise<AgentConfirmResponse>;
  setAcademyCredential(credential: string | null): void;
  academyRegister(clientId?: string): Promise<AcademyRegisterResponse>;
  academyContent(): Promise<AcademyContent>;
  academyProfile(clientId: string): Promise<AcademyProfile>;
  academyUpdateNickname(request: AcademyProfileRequest): Promise<AcademyProfileUpdateResult>;
  academyStudyTerm(termId: string, request: AcademyAnswerRequest): Promise<AcademyTermResult>;
  academySetCardStatus(
    termId: string,
    request: AcademyCardStatusRequest,
  ): Promise<AcademyCardStatusResult>;
  academyCompleteLesson(
    lessonId: string,
    request: AcademyAnswerRequest,
  ): Promise<AcademyLessonResult>;
  academyCompleteMission(
    missionId: string,
    request: AcademyMissionRequest,
  ): Promise<AcademyMissionResult>;
  academyCreateBotMatch(request: AcademyBotMatchCreateRequest): Promise<AcademyBotMatchState>;
  academyGetBotMatch(matchId: string, clientId: string): Promise<AcademyBotMatchState>;
  academyAnswerBotMatch(
    matchId: string,
    request: AcademyBotAnswerRequest,
  ): Promise<AcademyBotMatchState>;
  academyNextBotRound(
    matchId: string,
    request: AcademyBotNextRequest,
  ): Promise<AcademyBotMatchState>;
  academyReview(clientId: string): Promise<AcademyReview>;
  academyReset(clientId: string): Promise<AcademyProfileUpdateResult>;
  academyUpdateOnboarding(request: AcademyOnboardingRequest): Promise<AcademyOnboardingResult>;
  academySubmitLevelCheck(
    level: number,
    request: AcademyLevelCheckRequest,
  ): Promise<AcademyLevelCheckResult>;
  academyPvpTicket(request: AcademyPvpTicketRequest): Promise<AcademyPvpTicketResponse>;
  academyLeaderboard(clientId: string): Promise<AcademyLeaderboard>;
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
  const defaultHeaders: Record<string, string> = { ...(options.headers ?? {}) };
  if (options.demoAccessCode?.trim()) {
    defaultHeaders['X-Demo-Access-Code'] = options.demoAccessCode.trim();
  }
  let academyCredential: string | null = null;

  async function request<T>(
    path: string,
    init: { method: 'GET' | 'POST'; body?: unknown; signal?: AbortSignal },
    requestTimeoutMs: number = timeoutMs,
  ): Promise<T> {
    const externalSignal = init.signal;
    if (externalSignal?.aborted) {
      throw new SaltTalkAbortError();
    }
    const headers: Record<string, string> = {
      Accept: 'application/json',
      ...defaultHeaders,
    };
    if (
      academyCredential &&
      (path.startsWith('/api/academy/') || path.startsWith('/api/agent/'))
    ) {
      headers['X-Academy-Credential'] = academyCredential;
    }
    const requestInit: FetchRequestInit = { method: init.method, headers };

    if (init.body !== undefined) {
      headers['Content-Type'] = 'application/json';
      requestInit.body = JSON.stringify(init.body);
    }

    let timedOut = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let controller: AbortController | undefined;
    const onExternalAbort = () => {
      controller?.abort();
    };

    if (requestTimeoutMs > 0 || externalSignal) {
      controller = new AbortController();
      requestInit.signal = controller.signal;
      if (externalSignal) {
        externalSignal.addEventListener('abort', onExternalAbort, { once: true });
      }
      if (requestTimeoutMs > 0) {
        timer = setTimeout(() => {
          timedOut = true;
          controller?.abort();
        }, requestTimeoutMs);
      }
    }

    let response: FetchResponse;
    try {
      response = await fetchImpl(`${baseUrl}${path}`, requestInit);
    } catch (error) {
      if (externalSignal?.aborted) {
        throw new SaltTalkAbortError();
      }
      if (timedOut) {
        throw new Error(`Запрос к SaltTalk API превысил таймаут ${requestTimeoutMs} мс.`);
      }
      const reason = error instanceof Error ? error.message : String(error);
      throw new Error(`Не удалось подключиться к SaltTalk API (${baseUrl}): ${reason}`);
    } finally {
      if (timer !== undefined) {
        clearTimeout(timer);
      }
      if (externalSignal) {
        externalSignal.removeEventListener('abort', onExternalAbort);
      }
    }

    if (externalSignal?.aborted) {
      throw new SaltTalkAbortError();
    }
    let responseBody: unknown = null;
    try {
      responseBody = await response.json();
    } catch {
      responseBody = null;
    }
    if (externalSignal?.aborted) {
      throw new SaltTalkAbortError();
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
    setAcademyCredential(credential: string | null) {
      academyCredential = credential;
    },
    academyRegister(clientId?: string) {
      const body = clientId ? { client_id: clientId } : {};
      return request<AcademyRegisterResponse>(API_ROUTES.academyRegister, {
        method: 'POST',
        body,
      });
    },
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
    agentChat(requestOrMessage: AgentChatRequest | string, requestOptions?: AgentRequestOptions) {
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
        { method: 'POST', body: payload, signal: requestOptions?.signal },
        agentTimeoutMs,
      );
    },
    agentConfirm(requestPayload: AgentConfirmRequest, requestOptions?: AgentRequestOptions) {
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
        { method: 'POST', body: payload, signal: requestOptions?.signal },
        agentTimeoutMs,
      );
    },
    academyContent() {
      return request<AcademyContent>(API_ROUTES.academyContent, { method: 'GET' });
    },
    academyProfile(clientId: string) {
      return request<AcademyProfile>(
        `${API_ROUTES.academyProfile}/${encodeURIComponent(clientId)}`,
        { method: 'GET' },
      );
    },
    academyUpdateNickname(requestPayload: AcademyProfileRequest) {
      return request<AcademyProfileUpdateResult>(API_ROUTES.academyProfile, {
        method: 'POST',
        body: requestPayload,
      });
    },
    academyStudyTerm(termId: string, requestPayload: AcademyAnswerRequest) {
      return request<AcademyTermResult>(
        `/api/academy/terms/${encodeURIComponent(termId)}/study`,
        { method: 'POST', body: requestPayload },
      );
    },
    academySetCardStatus(termId: string, requestPayload: AcademyCardStatusRequest) {
      return request<AcademyCardStatusResult>(
        `/api/academy/terms/${encodeURIComponent(termId)}/status`,
        { method: 'POST', body: requestPayload },
      );
    },
    academyCompleteLesson(lessonId: string, requestPayload: AcademyAnswerRequest) {
      return request<AcademyLessonResult>(
        `/api/academy/lessons/${encodeURIComponent(lessonId)}/complete`,
        { method: 'POST', body: requestPayload },
      );
    },
    academyCompleteMission(missionId: string, requestPayload: AcademyMissionRequest) {
      return request<AcademyMissionResult>(
        `/api/academy/missions/${encodeURIComponent(missionId)}/complete`,
        { method: 'POST', body: requestPayload },
      );
    },
    academyCreateBotMatch(requestPayload: AcademyBotMatchCreateRequest) {
      return request<AcademyBotMatchState>(API_ROUTES.arenaMatches, {
        method: 'POST',
        body: requestPayload,
      });
    },
    academyGetBotMatch(matchId: string, clientId: string) {
      return request<AcademyBotMatchState>(
        `${API_ROUTES.arenaMatches}/${encodeURIComponent(matchId)}?client_id=${encodeURIComponent(clientId)}`,
        { method: 'GET' },
      );
    },
    academyAnswerBotMatch(matchId: string, requestPayload: AcademyBotAnswerRequest) {
      return request<AcademyBotMatchState>(
        `${API_ROUTES.arenaMatches}/${encodeURIComponent(matchId)}/answer`,
        { method: 'POST', body: requestPayload },
      );
    },
    academyNextBotRound(matchId: string, requestPayload: AcademyBotNextRequest) {
      return request<AcademyBotMatchState>(
        `${API_ROUTES.arenaMatches}/${encodeURIComponent(matchId)}/next`,
        { method: 'POST', body: requestPayload },
      );
    },
    academyReview(clientId: string) {
      return request<AcademyReview>(
        `/api/academy/review/${encodeURIComponent(clientId)}`,
        { method: 'GET' },
      );
    },
    academyReset(clientId: string) {
      return request<AcademyProfileUpdateResult>('/api/academy/reset', {
        method: 'POST',
        body: { client_id: clientId },
      });
    },
    academyUpdateOnboarding(requestPayload: AcademyOnboardingRequest) {
      return request<AcademyOnboardingResult>('/api/academy/onboarding', {
        method: 'POST',
        body: requestPayload,
      });
    },
    academySubmitLevelCheck(level: number, requestPayload: AcademyLevelCheckRequest) {
      return request<AcademyLevelCheckResult>(
        `/api/academy/levels/${level}/test`,
        { method: 'POST', body: requestPayload },
      );
    },
    academyPvpTicket(requestPayload: AcademyPvpTicketRequest) {
      return request<AcademyPvpTicketResponse>(API_ROUTES.academyPvpTicket, {
        method: 'POST',
        body: requestPayload,
      });
    },
    academyLeaderboard(clientId: string) {
      return request<AcademyLeaderboard>(
        `/api/academy/leaderboard/${encodeURIComponent(clientId)}`,
        { method: 'GET' },
      );
    },
  };
}

export * from './agent-session.js';
export * from './agent-presentation.js';
export * from './pvp-timer.js';
