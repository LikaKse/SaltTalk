import { useEffect, useState, useSyncExternalStore } from 'react';
import type { FormEvent, KeyboardEvent } from 'react';

import type { AgentChatResponse, AgentToolTrace } from '@salttalk/contracts';
import {
  agentStatusLabel,
  agentToolLabel,
  agentToolStatusLabel,
  formatPendingExpiry,
  summarizePendingArguments,
  summarizeToolResult,
} from '@salttalk/api-client';

import { agentSession } from './agent-session';

const MAX_AGENT_MESSAGE_LENGTH = 1_000;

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

function isSubmitShortcut(event: KeyboardEvent<HTMLTextAreaElement>): boolean {
  return (event.metaKey || event.ctrlKey) && event.key === 'Enter';
}

function ToolCallRow({ trace }: { trace: AgentToolTrace }) {
  const summary = summarizeToolResult(trace);
  return (
    <li className={cx('agent-tool-item', `agent-tool-${trace.status}`)}>
      <div className="agent-tool-head">
        <code>{trace.tool}</code>
        <span>{agentToolLabel(trace.tool)}</span>
        <span className={cx('agent-tool-status', `agent-tool-status-${trace.status}`)}>
          {agentToolStatusLabel(trace.status)}
        </span>
      </div>
      {summary && <p className="agent-tool-summary">{summary}</p>}
      <details className="agent-tool-details">
        <summary>Аргументы вызова</summary>
        <pre>{JSON.stringify(trace.arguments, null, 2)}</pre>
      </details>
    </li>
  );
}

function AssistantResponseView({ response }: { response: AgentChatResponse }) {
  return (
    <div className="agent-response">
      <div className="agent-response-head">
        <span
          className={cx(
            'provider-badge',
            response.is_mock ? 'provider-mock' : 'provider-real',
          )}
        >
          {response.is_mock
            ? 'MOCK · без вызова AI-модели'
            : `AI · ${response.provider} / ${response.model}`}
        </span>
        <span className={cx('agent-status-tag', `agent-status-${response.status}`)}>
          {agentStatusLabel(response.status)}
        </span>
      </div>

      <p className="agent-response-text">{response.message}</p>

      {response.tool_calls.length > 0 && (
        <div className="agent-tool-calls">
          <span className="agent-section-label">Вызовы инструментов</span>
          <ol>
            {response.tool_calls.map((trace, index) => (
              <ToolCallRow key={`${trace.id}-${trace.tool}-${index}`} trace={trace} />
            ))}
          </ol>
        </div>
      )}

      {response.sources.length > 0 && (
        <div className="agent-sources">
          <span className="agent-section-label">Источники RAG</span>
          {response.sources.map((source) => (
            <div className="agent-source" key={source.id}>
              <div className="agent-source-head">
                <code>[{source.id}]</code>
                <strong>{source.title}</strong>
              </div>
              <p>{source.text}</p>
            </div>
          ))}
        </div>
      )}

      {response.notice && <p className="mock-notice">{response.notice}</p>}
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

  useEffect(() => {
    void agentSession.hydrate();
  }, []);

  useEffect(() => {
    const timer = window.setInterval(() => {
      agentSession.refreshPendingExpiry();
    }, 1_000);
    return () => window.clearInterval(timer);
  }, []);

  const latestResponse = [...state.messages]
    .reverse()
    .find((item) => item.kind === 'assistant')?.response;
  const pending = state.pendingConfirmation;
  const actionsBlocked =
    !state.hydrated || state.sending || state.confirming || pending !== null;

  async function handleSubmit(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    if (actionsBlocked) {
      return;
    }
    const cleaned = message.trim();
    if (!cleaned) {
      return;
    }
    setMessage('');
    await agentSession.sendMessage(cleaned);
  }

  async function handleConfirm(approved: boolean): Promise<void> {
    await agentSession.confirmPending(approved);
  }

  async function handleNewConversation(): Promise<void> {
    setMessage('');
    await agentSession.startNewConversation();
  }

  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>): void {
    if (isSubmitShortcut(event)) {
      event.preventDefault();
      event.currentTarget.form?.requestSubmit();
    }
  }

  return (
    <section className="card agent-card" aria-labelledby="agent-title">
      <div className="card-head">
        <div>
          <p className="card-index">03</p>
          <h3 id="agent-title">AI-агент</h3>
        </div>
        <div className="agent-head-actions">
          <span className="card-badge card-badge-agent">инструменты · RAG</span>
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
        Агент переводит текст, ищет ответ в базе знаний SaltTalk и может сохранить перевод.
        Сохранение выполняется только после отдельного подтверждения. Ключи AI-провайдера
        остаются на backend.
      </p>

      <div className="agent-session-bar">
        <span>
          {!state.hydrated && 'Загружаем состояние агента…'}
          {state.hydrated && latestResponse?.is_mock && 'MOCK · без вызова AI-модели'}
          {state.hydrated &&
            latestResponse &&
            !latestResponse.is_mock &&
            `AI · ${latestResponse.provider} / ${latestResponse.model}`}
          {state.hydrated && !latestResponse && 'Готов к запросу'}
        </span>
        <span className="agent-conversation-id">
          {state.conversationId ? `Диалог: ${state.conversationId}` : 'Новый диалог'}
        </span>
      </div>

      <div className="agent-transcript" aria-live="polite">
        {state.messages.length === 0 && (
          <p className="agent-empty">
            Напишите запрос агенту: например, попросите перевести фразу, найти правило или
            сохранить перевод.
          </p>
        )}
        {state.messages.map((entry) =>
          entry.kind === 'user' ? (
            <div className="agent-message agent-message-user" key={entry.id}>
              <span className="agent-message-label">Вы</span>
              <p>{entry.text}</p>
            </div>
          ) : (
            <div className="agent-message agent-message-assistant" key={entry.id}>
              <span className="agent-message-label">Агент</span>
              <AssistantResponseView response={entry.response} />
            </div>
          ),
        )}
      </div>

      {state.error && (
        <p className="error-box" role="alert">
          {state.error.message}
          {state.error.status !== null ? ` (HTTP ${state.error.status})` : ''}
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
            <span className="agent-section-label">Требуется подтверждение</span>
            <code>{pending.tool}</code>
          </div>
          <p className="agent-confirmation-summary">{pending.summary}</p>
          <pre className="agent-confirmation-args">{summarizePendingArguments(pending)}</pre>
          <p className="agent-confirmation-meta">
            Действует до: {formatPendingExpiry(pending.expires_at)}
          </p>
          {state.pendingExpired ? (
            <p className="agent-confirmation-expired-note" role="status">
              Срок действия подтверждения истёк. Подтвердить или отклонить это действие уже
              нельзя — начните новый диалог.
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
                <span className="spinner spinner-dark" aria-hidden="true" />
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
                <span className="spinner" aria-hidden="true" />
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
          rows={3}
          maxLength={MAX_AGENT_MESSAGE_LENGTH}
          placeholder="Например: Какие правила солёного языка?"
          disabled={actionsBlocked}
        />

        <div className="samples">
          <span className="samples-label">Сценарии:</span>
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
              ? 'Срок подтверждения истёк — начните новый диалог, чтобы продолжить.'
              : 'Сначала подтвердите или отклоните действие.'}
          </p>
        )}

        <button
          type="submit"
          className="primary-button primary-button-agent"
          disabled={actionsBlocked || !message.trim()}
        >
          <span className="primary-button-label">
            {state.sending && <span className="spinner" aria-hidden="true" />}
            {state.sending ? 'Агент думает…' : 'Отправить агенту'}
          </span>
          <span className="primary-button-icon" aria-hidden="true">
            {state.sending ? '' : '🤖'}
          </span>
        </button>
        <p className="shortcut-hint">
          <kbd>Ctrl</kbd> / <kbd>⌘</kbd> + <kbd>Enter</kbd> — отправить сообщение
        </p>
      </form>
    </section>
  );
}
