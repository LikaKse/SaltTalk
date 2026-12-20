import AsyncStorage from '@react-native-async-storage/async-storage';

import { api } from './api';

const CREDENTIALS_KEY = 'salttalk.academy.credentials.v1';
// Старый ключ не используется для присвоения существующего профиля:
// client_id — идентификатор, а не секрет; старые профили восстанавливает
// только доверенный администратор окружения.
const LEGACY_CLIENT_KEY = 'salttalk.academy.client_id';

export interface AcademySession {
  clientId: string;
  credential: string;
}

let cachedSession: AcademySession | null = null;
let pendingSession: Promise<AcademySession> | null = null;

async function readStoredSession(): Promise<AcademySession | null> {
  try {
    const raw = await AsyncStorage.getItem(CREDENTIALS_KEY);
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

async function saveStoredSession(session: AcademySession): Promise<void> {
  try {
    await AsyncStorage.setItem(CREDENTIALS_KEY, JSON.stringify(session));
  } catch {
    // сессия останется в памяти до перезапуска
  }
}

export async function hasLegacyAcademyClientId(): Promise<boolean> {
  try {
    return Boolean(await AsyncStorage.getItem(LEGACY_CLIENT_KEY));
  } catch {
    return false;
  }
}

/** Загружает credentials или регистрирует новый анонимный профиль. */
export async function ensureAcademySession(): Promise<AcademySession> {
  if (cachedSession) {
    api.setAcademyCredential(cachedSession.credential);
    return cachedSession;
  }
  if (pendingSession) {
    return pendingSession;
  }
  pendingSession = (async () => {
    const stored = await readStoredSession();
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
    await saveStoredSession(session);
    return session;
  })();
  try {
    return await pendingSession;
  } finally {
    pendingSession = null;
  }
}
