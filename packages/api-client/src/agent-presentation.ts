/** Общие подписи и сводки агента, чтобы Web и Mobile показывали одинаковую семантику. */

import type {
  AgentStatus,
  AgentToolStatus,
  AgentToolTrace,
  PendingConfirmation,
} from '@salttalk/contracts';

export const AGENT_TOOL_LABELS: Readonly<Record<string, string>> = {
  translate_text: 'Перевод на солёный',
  decode_text: 'Обратный перевод',
  search_knowledge: 'Поиск по базе знаний',
  get_translation_history: 'История переводов',
  count_translations: 'Подсчёт переводов',
  save_translation: 'Сохранение перевода',
};

export const AGENT_TOOL_STATUS_LABELS: Readonly<Record<AgentToolStatus, string>> = {
  ok: 'выполнен',
  error: 'ошибка',
  pending_confirmation: 'ждёт подтверждения',
};

export const AGENT_STATUS_LABELS: Readonly<Record<AgentStatus, string>> = {
  completed: 'Готово',
  requires_confirmation: 'Требуется подтверждение',
  tool_call_limit: 'Достигнут лимит вызовов инструментов',
  model_turn_limit: 'Достигнут лимит обращений к модели',
  deadline_exceeded: 'Превышен срок выполнения',
};

export function agentToolLabel(tool: string): string {
  return AGENT_TOOL_LABELS[tool] ?? tool;
}

export function agentToolStatusLabel(status: AgentToolStatus): string {
  return AGENT_TOOL_STATUS_LABELS[status] ?? status;
}

export function agentStatusLabel(status: AgentStatus): string {
  return AGENT_STATUS_LABELS[status] ?? status;
}

/** Короткая человекочитаемая сводка фактического результата инструмента. */
export function summarizeToolResult(trace: AgentToolTrace): string | null {
  if (trace.status === 'error') {
    return trace.error;
  }
  if (trace.status === 'pending_confirmation') {
    return 'Ожидает подтверждения пользователя';
  }
  const result = trace.result;
  if (!result) {
    return null;
  }
  if (trace.tool === 'save_translation') {
    const source = result.source_text;
    const translated = result.translated_text;
    if (typeof source === 'string' && typeof translated === 'string') {
      return `Сохранено: «${source}» → «${translated}»`;
    }
  }
  if (trace.tool === 'translate_text' || trace.tool === 'decode_text') {
    const translated = result.translated;
    if (typeof translated === 'string') {
      return translated;
    }
  }
  if (trace.tool === 'search_knowledge') {
    const results = result.results;
    if (Array.isArray(results)) {
      return `Найдено фрагментов: ${results.length}`;
    }
  }
  if (trace.tool === 'get_translation_history') {
    const count = result.count;
    if (typeof count === 'number') {
      return `Записей в истории: ${count}`;
    }
  }
  if (trace.tool === 'count_translations') {
    const count = result.count;
    if (typeof count === 'number') {
      return `Сохранённых переводов: ${count}`;
    }
  }
  return null;
}

export function summarizePendingArguments(pending: PendingConfirmation): string {
  return JSON.stringify(pending.arguments, null, 2);
}

export function formatPendingExpiry(expiresAt: string): string {
  const timestamp = Date.parse(expiresAt);
  if (!Number.isFinite(timestamp)) {
    return expiresAt;
  }
  try {
    return new Date(timestamp).toLocaleString('ru-RU');
  } catch {
    return new Date(timestamp).toISOString();
  }
}
