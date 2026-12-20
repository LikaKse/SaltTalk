import { createAgentSession } from '@salttalk/api-client';

import { ensureAcademySession } from './academy-client';
import { api } from './api';
import { webAgentStorage } from './agent-storage';

export const agentSession = createAgentSession({
  client: api,
  storage: webAgentStorage,
  identityProvider: ensureAcademySession,
});
