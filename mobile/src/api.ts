import { createSaltTalkClient } from '@salttalk/api-client';

const DEFAULT_API_URL = 'http://localhost:8000';

const configuredUrl = process.env.EXPO_PUBLIC_API_URL?.trim();
const demoAccessCode = process.env.EXPO_PUBLIC_DEMO_ACCESS_CODE?.trim();
export const API_URL = (configuredUrl || DEFAULT_API_URL).replace(/\/+$/, '');

export const api = createSaltTalkClient({
  baseUrl: API_URL,
  ...(demoAccessCode ? { demoAccessCode } : {}),
});
