/**
 * Общие контракты SaltTalk для web, mobile и API-клиента.
 * Имена полей совпадают с Pydantic-схемами backend (snake_case).
 */

export const API_ROUTES = {
  health: '/health',
  translate: '/api/translate',
  decode: '/api/translate/decode',
  aiGenerate: '/api/ai/generate',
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
