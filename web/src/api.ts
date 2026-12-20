import { createSaltTalkClient } from '@salttalk/api-client';

const configuredApiUrl = import.meta.env.VITE_API_URL?.trim();
const demoAccessCode = import.meta.env.VITE_DEMO_ACCESS_CODE?.trim();
export const API_URL =
  configuredApiUrl || (import.meta.env.PROD ? window.location.origin : 'http://localhost:8000');

export const api = createSaltTalkClient({
  baseUrl: API_URL,
  ...(demoAccessCode ? { demoAccessCode } : {}),
});
