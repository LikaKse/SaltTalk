import { api } from './api';

const CREDENTIALS_KEY = 'salttalk.academy.credentials.v1';
// Старый ключ намеренно не используется для присвоения существующего профиля:
// client_id — идентификатор, а не секрет. Старые профили восстанавливает
// только доверенный администратор окружения.
const LEGACY_CLIENT_KEY = 'salttalk.academy.client_id';

export interface AcademySession {
  clientId: string;
  credential: string;
}

let cachedSession: AcademySession | null = null;
let pendingSession: Promise<AcademySession> | null = null;

function readStoredSession(): AcademySession | null {
  if (typeof window === 'undefined') {
    return null;
  }
  try {
    const raw = window.localStorage.getItem(CREDENTIALS_KEY);
    if (!raw) {
      return null;
    }
    const parsed = JSON.parse(raw) as Partial<AcademySession> | null;
    if (
      parsed &&
      typeof parsed.clientId === 'string' &&
      parsed.clientId.trim() &&
      typeof parsed.credential === 'string' &&
      parsed.credential.trim()
    ) {
      return { clientId: parsed.clientId, credential: parsed.credential };
    }
  } catch {
    // повреждённое хранилище игнорируем — создадим новый анонимный профиль
  }
  return null;
}

function saveStoredSession(session: AcademySession): void {
  if (typeof window === 'undefined') {
    return;
  }
  try {
    window.localStorage.setItem(CREDENTIALS_KEY, JSON.stringify(session));
  } catch {
    // если localStorage недоступен, сессия остаётся в памяти до перезагрузки
  }
}

export function hasLegacyAcademyClientId(): boolean {
  if (typeof window === 'undefined') {
    return false;
  }
  try {
    return Boolean(window.localStorage.getItem(LEGACY_CLIENT_KEY));
  } catch {
    return false;
  }
}

/**
 * Загружает сохранённые credentials или регистрирует новый анонимный профиль.
 * Никогда не использует старый client_id как доказательство владения.
 */
export async function ensureAcademySession(): Promise<AcademySession> {
  if (cachedSession) {
    api.setAcademyCredential(cachedSession.credential);
    return cachedSession;
  }
  if (pendingSession) {
    return pendingSession;
  }
  pendingSession = (async () => {
    const stored = readStoredSession();
    if (stored) {
      cachedSession = stored;
      api.setAcademyCredential(stored.credential);
      return stored;
    }
    const registered = await api.academyRegister();
    const session: AcademySession = {
      clientId: registered.client_id,
      credential: registered.credential,
    };
    cachedSession = session;
    api.setAcademyCredential(session.credential);
    saveStoredSession(session);
    return session;
  })();
  try {
    return await pendingSession;
  } finally {
    pendingSession = null;
  }
}

export function academyErrorMessage(error: unknown): string {
  if (error instanceof Error) {
    const status = (error as unknown as { status?: unknown }).status;
    if (status === 401) {
      return 'Не удалось подтвердить доступ к профилю. Credentials отсутствуют или отозваны.';
    }
    if (error.message.trim()) {
      return error.message
        .replace(/^SaltTalk API:\s*/, '')
        .replace(/\s*\(HTTP \d+[^)]*\)\.?$/, '');
    }
  }
  return 'Не удалось связаться с академией. Проверь соединение и попробуй ещё раз.';
}
