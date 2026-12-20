import { useEffect, useRef, useState, useSyncExternalStore } from 'react';
import type { FormEvent, KeyboardEvent } from 'react';

import type { AgentChatResponse, AgentToolTrace } from '@salttalk/contracts';
import {
  agentStatusLabel,
  agentToolStatusLabel,
  formatPendingExpiry,
  summarizeToolResult,
} from '@salttalk/api-client';

import { agentSession } from './agent-session';
import { Mascot } from './Mascot';

const MAX_AGENT_MESSAGE_LENGTH = 1_000;
const NEAR_BOTTOM_THRESHOLD_PX = 72;

const TOOL_ACTION_LABELS: Readonly<Record<string, string>> = {
  translate_text: 'Перевести',
  decode_text: 'Расшифровать',
  search_knowledge: 'Найти объяснение',
  save_translation: 'Сохранить результат',
  get_translation_history: 'История переводов',
  count_translations: 'Посчитать переводы',
  monitoring_observer: 'Проверить состояние',
};

function toolActionLabel(tool: string): string {
  return TOOL_ACTION_LABELS[tool] ?? 'Действие напарника';
}

function friendlyAgentError(error: { message: string; status: number | null }): string {
  if (error.status === 503) {
    const cleaned = error.message
      .replace(/^SaltTalk API:\s*/, '')
      .replace(/\s*\(HTTP \d+[^)]*\)\.?$/, '');
    if (/очеред|перегруж/i.test(cleaned)) {
      return cleaned;
    }
    return 'Помощник временно недоступен. Попробуй чуть позже.';
  }
  if (error.status === 502) {
    return 'Напарник не смог ответить. Попробуй ещё раз.';
  }
  if (error.status === null) {
    return 'Не удалось связаться с напарником. Проверь соединение и попробуй ещё раз.';
  }
  return error.message
    .replace(/^SaltTalk API:\s*/, '')
    .replace(/\s*\(HTTP \d+[^)]*\)\.?$/, '');
}

const AGENT_SAMPLES = [
  'Какие правила солёного языка?',
  'Переведи «Мама мыла раму!» на солёный язык',
  'Переведи и сохрани «Мама мыла раму!» на солёный язык',
  'Покажи историю переводов',
  'Сколько сохранённых переводов?',
] as const;

function cx(...values: Array<string | false | null | undefined>): string {
  return values.filter(Boolean).join(' ');
}

function ToolCallRow({ trace }: { trace: AgentToolTrace }) {
  const summary = summarizeToolResult(trace);
  return (
    <li className={cx('agent-tool-item', `agent-tool-${trace.status}`)}>
      <div className="agent-tool-head">
        <span className="agent-tool-icon" aria-hidden="true">
          ▸
        </span>
        <strong className="agent-tool-action">{toolActionLabel(trace.tool)}</strong>
        <span className={cx('agent-tool-status', `agent-tool-status-${trace.status}`)}>
          {agentToolStatusLabel(trace.status)}
        </span>
      </div>
      {summary && <p className="agent-tool-summary">{summary}</p>}
    </li>
  );
}

function AssistantResponseView({ response }: { response: AgentChatResponse }) {
  return (
    <div className="agent-response">
      <div className="agent-response-head">
        <span className={cx('agent-status-tag', `agent-status-${response.status}`)}>
          {agentStatusLabel(response.status)}
        </span>
      </div>

      <p className="agent-response-text">{response.message}</p>

      {response.tool_calls.length > 0 && (
        <div className="agent-tool-calls">
          <span className="agent-section-label">Действия напарника</span>
          <ol>
            {response.tool_calls.map((trace, index) => (
              <ToolCallRow key={`${trace.id}-${trace.tool}-${index}`} trace={trace} />
            ))}
          </ol>
        </div>
      )}

      {response.sources.length > 0 && (
        <div className="agent-sources">
          <span className="agent-section-label">Найдено в базе знаний</span>
          {response.sources.map((source) => (
            <div className="agent-source" key={source.id}>
              <div className="agent-source-head">
                <span className="agent-source-mark" aria-hidden="true">
                  ✦
                </span>
                <strong>{source.title}</strong>
              </div>
              <p>{source.text}</p>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export function AgentPanel() {
  const state = useSyncExternalStore(
    agentSession.subscribe,
    agentSession.getState,
    agentSession.getState,
  );
  const [message, setMessage] = useState('');
  const transcriptRef = useRef<HTMLDivElement>(null);
  const isNearBottomRef = useRef(true);
  const initialScrollDoneRef = useRef(false);
  const previousMessageCountRef = useRef(0);
  const forceScrollToBottomRef = useRef(false);
  const sendInFlightRef = useRef(false);
  const lastSubmittedRef = useRef('');
  const isComposingRef = useRef(false);

  useEffect(() => {
    void agentSession.hydrate();
  }, []);

  useEffect(() => {
    const timer = window.setInterval(() => {
      agentSession.refreshPendingExpiry();
    }, 1_000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    const container = transcriptRef.current;
    if (!container || !state.hydrated) {
      return;
    }
    const messageCount = state.messages.length;
    if (!initialScrollDoneRef.current) {
      initialScrollDoneRef.current = true;
      previousMessageCountRef.current = messageCount;
      container.scrollTop = container.scrollHeight;
      isNearBottomRef.current = true;
      return;
    }
    if (messageCount === 0) {
      previousMessageCountRef.current = 0;
      container.scrollTop = 0;
      isNearBottomRef.current = true;
      return;
    }
    const grew = messageCount > previousMessageCountRef.current;
    previousMessageCountRef.current = messageCount;
    if (!grew) {
      return;
    }
    if (forceScrollToBottomRef.current) {
      forceScrollToBottomRef.current = false;
      container.scrollTop = container.scrollHeight;
      isNearBottomRef.current = true;
      return;
    }
    const lastMessage = state.messages[messageCount - 1];
    if (lastMessage?.kind === 'user' || isNearBottomRef.current) {
      container.scrollTop = container.scrollHeight;
      isNearBottomRef.current = true;
    }
  }, [state.hydrated, state.messages]);

  const pending = state.pendingConfirmation;
  const actionsBlocked =
    !state.hydrated || state.sending || state.confirming || pending !== null;
  const companionStatus = !state.hydrated
    ? 'Подключаемся...'
    : state.sending
      ? 'Напарник думает...'
      : state.confirming
        ? 'Сохраняем...'
        : pending
          ? state.pendingExpired
            ? 'Подтверждение истекло'
            : 'Ждём твоего решения'
          : 'Напарник на связи';

  async function handleSubmit(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    if (actionsBlocked || sendInFlightRef.current) {
      return;
    }
    const cleaned = message.trim();
    if (!cleaned) {
      return;
    }
    sendInFlightRef.current = true;
    lastSubmittedRef.current = cleaned;
    forceScrollToBottomRef.current = true;
    setMessage('');
    try {
      await agentSession.sendMessage(cleaned);
    } finally {
      sendInFlightRef.current = false;
    }
  }

  function handleStop(): void {
    const cancelled = agentSession.cancelRequest();
    if (cancelled && !message.trim() && lastSubmittedRef.current) {
      setMessage(lastSubmittedRef.current);
    }
  }

  async function handleConfirm(approved: boolean): Promise<void> {
    await agentSession.confirmPending(approved);
  }

  async function handleNewConversation(): Promise<void> {
    sendInFlightRef.current = false;
    forceScrollToBottomRef.current = false;
    isNearBottomRef.current = true;
    setMessage('');
    await agentSession.startNewConversation();
  }

  function handleTranscriptScroll(): void {
    const container = transcriptRef.current;
    if (!container) {
      return;
    }
    const distanceToBottom =
      container.scrollHeight - container.scrollTop - container.clientHeight;
    isNearBottomRef.current = distanceToBottom <= NEAR_BOTTOM_THRESHOLD_PX;
  }

  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>): void {
    if (event.key !== 'Enter') {
      return;
    }
    if (
      event.nativeEvent.isComposing ||
      isComposingRef.current ||
      event.nativeEvent.keyCode === 229
    ) {
      return;
    }
    if (event.shiftKey || event.altKey) {
      return;
    }
    event.preventDefault();
    event.currentTarget.form?.requestSubmit();
  }

  return (
    <section id="agent" className="card card-agent" aria-labelledby="agent-title">
      <div className="card-head">
        <div className="card-title-group">
          <span className="step-badge step-badge-lavender" aria-hidden="true">
            02
          </span>
          <div>
            <h3 id="agent-title">Мой AI-напарник</h3>
            <p className="card-subtitle">Чат · подсказки · сохранение</p>
          </div>
        </div>
        <div className="agent-head-actions">
          <span className="card-badge card-badge-lavender">перевести · найти · сохранить</span>
          <button
            type="button"
            className="clear-button agent-reset-button"
            onClick={() => {
              void handleNewConversation();
            }}
            disabled={
              !state.hydrated ||
              state.sending ||
              state.confirming ||
              (state.messages.length === 0 &&
                state.conversationId === null &&
                state.pendingConfirmation === null)
            }
          >
            Новый диалог
          </button>
        </div>
      </div>

      <p className="card-note">
        Переводит фразы, ищет ответы в базе знаний SaltTalk, показывает историю и сохраняет
        результаты только после отдельного подтверждения.
      </p>

      <div className="agent-session-bar">
        <span className="agent-session-status">
          <span className="agent-session-dot" aria-hidden="true" />
          {companionStatus}
        </span>
      </div>

      <div
        ref={transcriptRef}
        className="agent-transcript"
        role="log"
        aria-label="История сообщений напарника"
        aria-live="polite"
        onScroll={handleTranscriptScroll}
      >
        <div className="agent-messages">
          {state.messages.length === 0 && (
            <div className="agent-empty">
              <span className="agent-empty-mascot" aria-hidden="true">
                <Mascot size="sm" />
              </span>
              <div>
                <strong>Йо! Я твой цифровой напарник.</strong>
                <p>
                  Давай разберёмся со словами! Попроси перевести фразу, найти объяснение,
                  показать историю или сохранить результат — сохранение подтвердим отдельной
                  кнопкой.
                </p>
              </div>
            </div>
          )}
          {state.messages.map((entry) =>
            entry.kind === 'user' ? (
              <div className="agent-message agent-message-user" key={entry.id}>
                <span className="agent-message-label">Ты</span>
                <p>{entry.text}</p>
              </div>
            ) : (
              <div className="agent-message agent-message-assistant" key={entry.id}>
                <span className="agent-message-label">Напарник</span>
                <AssistantResponseView response={entry.response} />
              </div>
            ),
          )}
        </div>
      </div>

      <div className="agent-composer">
        {state.error && (
          <p className="error-box" role="alert">
            {friendlyAgentError(state.error)}
          </p>
        )}
        {state.notice && (
          <p className="agent-cancel-notice" role="status">
            {state.notice}
          </p>
        )}

        {pending && (
          <div
            className={cx(
              'agent-confirmation',
              state.pendingExpired && 'agent-confirmation-expired',
            )}
            aria-label="Подтверждение действия агента"
          >
          <div className="agent-confirmation-head">
            <span className="agent-section-label">Подтверди действие</span>
          </div>
          <p className="agent-confirmation-summary">{pending.summary}</p>
          <p className="agent-confirmation-meta">
            Действует до: {formatPendingExpiry(pending.expires_at)}
          </p>
          {state.pendingExpired ? (
            <p className="agent-confirmation-expired-note" role="status">
              Срок действия подтверждения истёк. Подтвердить или отклонить это действие уже
              нельзя — начни новый диалог.
            </p>
          ) : (
            <p className="agent-confirmation-note">
              Подтверждение отправляется отдельной кнопкой, а не сообщением в чат.
            </p>
          )}
          <div className="agent-confirmation-actions">
            <button
              type="button"
              className="agent-confirm-button agent-confirm-approve"
              onClick={() => {
                void handleConfirm(true);
              }}
              disabled={
                !state.hydrated || state.confirming || state.pendingExpired || state.sending
              }
            >
              {state.confirming && state.confirmingDecision === 'approve' && (
                <span className="spinner" aria-hidden="true" />
              )}
              {state.confirming && state.confirmingDecision === 'approve'
                ? 'Подтверждаем…'
                : 'Подтвердить'}
            </button>
            <button
              type="button"
              className="agent-confirm-button agent-confirm-reject"
              onClick={() => {
                void handleConfirm(false);
              }}
              disabled={
                !state.hydrated || state.confirming || state.pendingExpired || state.sending
              }
            >
              {state.confirming && state.confirmingDecision === 'reject' && (
                <span className="spinner spinner-dark" aria-hidden="true" />
              )}
              {state.confirming && state.confirmingDecision === 'reject'
                ? 'Отклоняем…'
                : 'Отклонить'}
            </button>
          </div>
        </div>
        )}

        <form onSubmit={handleSubmit} className="agent-form">
          <div className="field-head">
            <label className="field-label" htmlFor="agent-message">
              Сообщение агенту
            </label>
            <div className="field-tools">
              <span className="char-count">
                {message.length} / {MAX_AGENT_MESSAGE_LENGTH.toLocaleString('ru-RU')}
              </span>
            </div>
          </div>
          <textarea
            id="agent-message"
            className="textarea textarea-agent"
            value={message}
            onChange={(event) => {
              setMessage(event.target.value);
              if (state.error) {
                agentSession.clearError();
              }
            }}
            onKeyDown={handleKeyDown}
            onCompositionStart={() => {
              isComposingRef.current = true;
            }}
            onCompositionEnd={() => {
              isComposingRef.current = false;
            }}
            rows={2}
            maxLength={MAX_AGENT_MESSAGE_LENGTH}
            placeholder="Например: Какие правила солёного языка?"
            disabled={actionsBlocked}
          />

          <div className="samples agent-samples">
            <span className="samples-label">Подсказки:</span>
            {AGENT_SAMPLES.map((sample) => (
              <button
                key={sample}
                type="button"
                className="chip chip-agent"
                onClick={() => setMessage(sample)}
                disabled={actionsBlocked}
              >
                {sample}
              </button>
            ))}
          </div>

          {pending && (
            <p className="agent-blocked-hint">
              {state.pendingExpired
                ? 'Срок подтверждения истёк — начни новый диалог, чтобы продолжить.'
                : 'Сначала подтверди или отклони действие.'}
            </p>
          )}

          <div className="agent-form-actions">
            <button
              type="submit"
              className="primary-button primary-button-agent"
              disabled={actionsBlocked || !message.trim()}
            >
              <span className="primary-button-label">
                {state.sending && <span className="spinner" aria-hidden="true" />}
                {state.sending ? 'Напарник думает...' : 'Отправить напарнику'}
              </span>
              <span className="primary-button-icon" aria-hidden="true">
                {state.sending ? '' : '→'}
              </span>
            </button>
            {state.sending && (
              <button
                type="button"
                className="agent-stop-button"
                onClick={handleStop}
              >
                Остановить
              </button>
            )}
          </div>
          <p className="shortcut-hint">
            <kbd>Enter</kbd> — отправить · <kbd>Shift</kbd> + <kbd>Enter</kbd> — новая строка
          </p>
        </form>
      </div>
    </section>
  );
}
