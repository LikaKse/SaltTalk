import type { AgentStorage } from '@salttalk/api-client';

/**
 * Web-адаптер локального хранилища агента.
 * Храним только анонимные id, транскрипт и pending confirmation; без секретов.
 */
export const webAgentStorage: AgentStorage = {
  getItem(key: string): string | null {
    try {
      return window.localStorage.getItem(key);
    } catch {
      return null;
    }
  },
  setItem(key: string, value: string): void {
    try {
      window.localStorage.setItem(key, value);
    } catch {
      // Приватный режим/переполнение не должны ломать агента в памяти.
    }
  },
  removeItem(key: string): void {
    try {
      window.localStorage.removeItem(key);
    } catch {
      // ignore
    }
  },
};
