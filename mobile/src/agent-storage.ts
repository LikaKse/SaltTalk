import AsyncStorage from '@react-native-async-storage/async-storage';
import type { AgentStorage } from '@salttalk/api-client';

/**
 * Mobile-адаптер AsyncStorage для состояния агента.
 * Храним только анонимные id, транскрипт и pending confirmation; без секретов.
 */
export const mobileAgentStorage: AgentStorage = {
  getItem(key: string): Promise<string | null> {
    return AsyncStorage.getItem(key);
  },
  setItem(key: string, value: string): Promise<void> {
    return AsyncStorage.setItem(key, value).then(() => undefined);
  },
  removeItem(key: string): Promise<void> {
    return AsyncStorage.removeItem(key).then(() => undefined);
  },
};
