/**
 * Общие контракты SaltTalk для web, mobile и API-клиента.
 * Имена полей совпадают с Pydantic-схемами backend (snake_case).
 */

export const API_ROUTES = {
  health: '/health',
  translate: '/api/translate',
  decode: '/api/translate/decode',
  aiGenerate: '/api/ai/generate',
  agentChat: '/api/agent/chat',
  agentConfirm: '/api/agent/confirm',
} as const;

export const SALT_LETTER = 'с' as const;

export const RUSSIAN_VOWELS = [
  'а',
  'е',
  'ё',
  'и',
  'о',
  'у',
  'ы',
  'э',
  'ю',
  'я',
] as const;

export type AiProviderName = 'mock' | 'openai';

export type TranslationDirection = 'to_salty' | 'from_salty';

export type HealthStatus = 'ok' | 'degraded';

/** POST /api/translate и POST /api/translate/decode */
export interface TranslateRequest {
  text: string;
}

export interface TranslateResponse {
  /** Исходный текст запроса. */
  text: string;
  /** Результат перевода. */
  translated: string;
  direction: TranslationDirection;
}

/** GET /health */
export interface AiStatus {
  provider: AiProviderName;
  model: string;
  /** true, если используется локальный mock без вызова AI-модели. */
  is_mock: boolean;
  /** true, если провайдер готов обслуживать запросы. */
  available: boolean;
  /** Честное предупреждение для mock или не настроенного провайдера. */
  notice: string | null;
}

export interface HealthResponse {
  status: HealthStatus;
  service: 'salttalk-api';
  version: string;
  ai: AiStatus;
}

/** POST /api/ai/generate */
export interface AiGenerateRequest {
  prompt: string;
}

export interface AiGenerateResponse {
  /** Очищенный от крайних пробелов запрос пользователя. */
  prompt: string;
  /** Обычная русская фраза, придуманная провайдером. */
  plain_phrase: string;
  /** Фраза на солёном языке, полученная детерминированным алгоритмом backend. */
  salty_phrase: string;
  explanation: string;
  provider: AiProviderName;
  model: string;
  is_mock: boolean;
  notice: string | null;
}

/** Тело ошибки FastAPI (detail может быть строкой или списком ошибок валидации). */
export interface ApiErrorBody {
  detail?: unknown;
}

// --- Day 32 / M4: AI-агент (точное отражение backend/app/schemas.py) ---

/** Предыдущая реплика диалога агента (только user/assistant). */
export interface AgentHistoryMessage {
  role: 'user' | 'assistant';
  /** 1..2000 символов. */
  content: string;
}

export type AgentConversationHistory = AgentHistoryMessage[];

/** Идентификаторы анонимного клиента и диалога, используемые backend. */
export interface AgentConversationContext {
  client_id: string | null;
  conversation_id: string | null;
}

/** POST /api/agent/chat. Все поля, кроме message, необязательны. */
export interface AgentChatRequest {
  /** 1..1000 символов после удаления крайних пробелов. */
  message: string;
  history?: AgentHistoryMessage[];
  /** Анонимный id (до 128 символов); не является аутентификацией. */
  client_id?: string | null;
  /** id диалога, выданный backend; требует client_id. */
  conversation_id?: string | null;
}

export type AgentStatus =
  | 'completed'
  | 'requires_confirmation'
  | 'tool_call_limit'
  | 'model_turn_limit'
  | 'deadline_exceeded';

export type AgentProviderName = AiProviderName;

export type AgentToolStatus = 'ok' | 'error' | 'pending_confirmation';

/** Запись о фактическом вызове инструмента в agent loop. */
export interface AgentToolTrace {
  id: string;
  tool: string;
  status: AgentToolStatus;
  arguments: Record<string, unknown>;
  result: Record<string, unknown> | null;
  error: string | null;
}

/** Синоним имени Pydantic-схемы backend AgentToolCallTrace. */
export type AgentToolCallTrace = AgentToolTrace;

/** Фрагмент локальной базы знаний, реально найденный search_knowledge. */
export interface AgentSource {
  id: string;
  title: string;
  text: string;
  score: number | null;
}

/** Pending action, ожидающее явного подтверждения через /api/agent/confirm. */
export interface PendingConfirmation {
  confirmation_id: string;
  tool: string;
  arguments: Record<string, unknown>;
  summary: string;
  /** ISO 8601 datetime (UTC). */
  expires_at: string;
}

export type AgentPendingConfirmation = PendingConfirmation;

/** POST /api/agent/confirm. Аргументы действия не передаются — только токен и решение. */
export interface AgentConfirmRequest {
  confirmation_id: string;
  client_id: string;
  approved: boolean;
  conversation_id?: string | null;
}

/** Ответ POST /api/agent/chat и POST /api/agent/confirm. */
export interface AgentChatResponse {
  message: string;
  status: AgentStatus;
  tool_calls: AgentToolTrace[];
  client_id: string | null;
  conversation_id: string | null;
  pending_confirmation: PendingConfirmation | null;
  sources: AgentSource[];
  provider: AgentProviderName;
  model: string;
  is_mock: boolean;
  notice: string | null;
}

/** POST /api/agent/confirm возвращает тот же формат, что и /api/agent/chat. */
export type AgentConfirmResponse = AgentChatResponse;

/** Ошибка инструмента/валидации внутри tool trace. */
export interface AgentToolError {
  code: string;
  message: string;
}

/** Ожидаемая структура tool result с ошибкой (используется backend и тестами). */
export interface AgentToolErrorPayload {
  ok: false;
  error: AgentToolError;
}
