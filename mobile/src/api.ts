import { createSaltTalkClient } from '@salttalk/api-client';

const DEFAULT_API_URL = 'http://localhost:8000';

const configuredUrl = process.env.EXPO_PUBLIC_API_URL?.trim();
export const API_URL = (configuredUrl || DEFAULT_API_URL).replace(/\/+$/, '');

export const api = createSaltTalkClient({ baseUrl: API_URL });
