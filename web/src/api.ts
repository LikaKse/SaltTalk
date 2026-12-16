import { createSaltTalkClient } from '@salttalk/api-client';

const configuredApiUrl = import.meta.env.VITE_API_URL?.trim();
export const API_URL =
  configuredApiUrl || (import.meta.env.PROD ? window.location.origin : 'http://localhost:8000');

export const api = createSaltTalkClient({ baseUrl: API_URL });
