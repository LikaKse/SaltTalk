import { createAgentSession } from '@salttalk/api-client';

import { api } from './api';
import { mobileAgentStorage } from './agent-storage';

export const agentSession = createAgentSession({
  client: api,
  storage: mobileAgentStorage,
});
