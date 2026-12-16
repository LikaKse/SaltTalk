import { useEffect, useState, useSyncExternalStore } from 'react';
import {
  ActivityIndicator,
  Pressable,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';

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

function ToolCallRow({ trace }: { trace: AgentToolTrace }) {
  const summary = summarizeToolResult(trace);
  const statusStyle =
    trace.status === 'ok'
      ? styles.toolStatus_ok
      : trace.status === 'error'
        ? styles.toolStatus_error
        : styles.toolStatus_pending_confirmation;
  return (
    <View style={[styles.toolItem, trace.status === 'error' && styles.toolItemError]}>
      <View style={styles.toolHead}>
        <Text style={styles.toolCode}>{trace.tool}</Text>
        <Text style={styles.toolLabel}>{agentToolLabel(trace.tool)}</Text>
        <View style={[styles.toolStatus, statusStyle]}>
          <Text style={styles.toolStatusText}>{agentToolStatusLabel(trace.status)}</Text>
        </View>
      </View>
      {summary ? (
        <Text selectable style={styles.toolSummary}>
          {summary}
        </Text>
      ) : null}
      <Text selectable style={styles.toolArgs}>
        {JSON.stringify(trace.arguments)}
      </Text>
    </View>
  );
}

function AssistantResponseView({ response }: { response: AgentChatResponse }) {
  return (
    <View style={styles.response}>
      <View style={styles.responseHead}>
        <View
          style={[
            styles.providerBadge,
            response.is_mock ? styles.providerMock : styles.providerReal,
          ]}
        >
          <Text
            style={[
              styles.providerText,
              response.is_mock ? styles.providerMockText : styles.providerRealText,
            ]}
          >
            {response.is_mock
              ? 'MOCK · без вызова AI-модели'
              : `AI · ${response.provider} / ${response.model}`}
          </Text>
        </View>
        <View
          style={[
            styles.statusBadge,
            response.status === 'requires_confirmation' && styles.statusPending,
            (response.status === 'tool_call_limit' ||
              response.status === 'model_turn_limit' ||
              response.status === 'deadline_exceeded') &&
              styles.statusLimit,
          ]}
        >
          <Text style={styles.statusBadgeText}>{agentStatusLabel(response.status)}</Text>
        </View>
      </View>

      <Text selectable style={styles.responseText}>
        {response.message}
      </Text>

      {response.tool_calls.length > 0 ? (
        <View style={styles.section}>
          <Text style={styles.sectionLabel}>ВЫЗОВЫ ИНСТРУМЕНТОВ</Text>
          {response.tool_calls.map((trace, index) => (
            <ToolCallRow key={`${trace.id}-${trace.tool}-${index}`} trace={trace} />
          ))}
        </View>
      ) : null}

      {response.sources.length > 0 ? (
        <View style={styles.section}>
          <Text style={styles.sectionLabel}>ИСТОЧНИКИ RAG</Text>
          {response.sources.map((source) => (
            <View key={source.id} style={styles.source}>
              <View style={styles.sourceHead}>
                <Text style={styles.sourceCode}>[{source.id}]</Text>
                <Text style={styles.sourceTitle}>{source.title}</Text>
              </View>
              <Text selectable style={styles.sourceText}>
                {source.text}
              </Text>
            </View>
          ))}
        </View>
      ) : null}

      {response.notice ? <Text style={styles.notice}>{response.notice}</Text> : null}
    </View>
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
    const timer = setInterval(() => {
      agentSession.refreshPendingExpiry();
    }, 1_000);
    return () => clearInterval(timer);
  }, []);

  const latestResponse = [...state.messages]
    .reverse()
    .find((item) => item.kind === 'assistant')?.response;
  const pending = state.pendingConfirmation;
  const actionsBlocked =
    !state.hydrated || state.sending || state.confirming || pending !== null;
  const resetDisabled =
    !state.hydrated ||
    state.sending ||
    state.confirming ||
    (state.messages.length === 0 &&
      state.conversationId === null &&
      state.pendingConfirmation === null);

  async function handleSend(): Promise<void> {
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

  return (
    <View style={styles.card}>
      <View style={styles.cardAccent} />
      <View style={styles.cardHeader}>
        <View>
          <Text style={styles.cardIndex}>03</Text>
          <Text style={styles.cardTitle}>AI-агент</Text>
        </View>
        <View style={styles.headerActions}>
          <View style={styles.badge}>
            <Text style={styles.badgeText}>ИНСТРУМЕНТЫ · RAG</Text>
          </View>
          <Pressable
            accessibilityRole="button"
            accessibilityState={{ disabled: resetDisabled }}
            disabled={resetDisabled}
            onPress={() => {
              void handleNewConversation();
            }}
            style={({ pressed }) => [
              styles.resetButton,
              resetDisabled && styles.disabled,
              pressed && !resetDisabled && styles.pressed,
            ]}
          >
            <Text style={styles.resetButtonText}>Новый диалог</Text>
          </Pressable>
        </View>
      </View>

      <Text style={styles.cardNote}>
        Агент переводит текст, ищет ответ в базе знаний SaltTalk и может сохранить перевод.
        Сохранение выполняется только после отдельного подтверждения. Ключи AI-провайдера
        остаются на backend.
      </Text>

      <View style={styles.sessionBar}>
        <Text style={styles.sessionText}>
          {!state.hydrated && 'Загружаем состояние агента…'}
          {state.hydrated && latestResponse?.is_mock && 'MOCK · без вызова AI-модели'}
          {state.hydrated &&
            latestResponse &&
            !latestResponse.is_mock &&
            `AI · ${latestResponse.provider} / ${latestResponse.model}`}
          {state.hydrated && !latestResponse && 'Готов к запросу'}
        </Text>
        <Text style={styles.conversationText}>
          {state.conversationId ? `Диалог: ${state.conversationId}` : 'Новый диалог'}
        </Text>
      </View>

      <View style={styles.transcript}>
        {state.messages.length === 0 ? (
          <Text style={styles.emptyText}>
            Напишите запрос агенту: попросите перевести фразу, найти правило или сохранить
            перевод.
          </Text>
        ) : null}
        {state.messages.map((entry) =>
          entry.kind === 'user' ? (
            <View key={entry.id} style={[styles.message, styles.userMessage]}>
              <Text style={styles.messageLabel}>ВЫ</Text>
              <Text selectable style={styles.messageText}>
                {entry.text}
              </Text>
            </View>
          ) : (
            <View key={entry.id} style={styles.message}>
              <Text style={styles.messageLabel}>АГЕНТ</Text>
              <AssistantResponseView response={entry.response} />
            </View>
          ),
        )}
      </View>

      {state.error ? (
        <Text style={styles.errorBox}>
          {state.error.message}
          {state.error.status !== null ? ` (HTTP ${state.error.status})` : ''}
        </Text>
      ) : null}

      {pending ? (
        <View
          style={[styles.confirmation, state.pendingExpired && styles.confirmationExpired]}
        >
          <View style={styles.confirmationHead}>
            <Text style={styles.confirmationLabel}>ТРЕБУЕТСЯ ПОДТВЕРЖДЕНИЕ</Text>
            <Text style={styles.toolCode}>{pending.tool}</Text>
          </View>
          <Text selectable style={styles.confirmationSummary}>
            {pending.summary}
          </Text>
          <Text selectable style={styles.confirmationArgs}>
            {summarizePendingArguments(pending)}
          </Text>
          <Text style={styles.confirmationMeta}>
            Действует до: {formatPendingExpiry(pending.expires_at)}
          </Text>
          {state.pendingExpired ? (
            <Text style={styles.confirmationExpiredNote}>
              Срок действия подтверждения истёк. Подтвердить или отклонить это действие уже
              нельзя — начните новый диалог.
            </Text>
          ) : (
            <Text style={styles.confirmationNote}>
              Подтверждение отправляется отдельной кнопкой, а не сообщением в чат.
            </Text>
          )}
          <View style={styles.confirmationActions}>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="Подтвердить сохранение"
              accessibilityState={{
                disabled:
                  !state.hydrated ||
                  state.confirming ||
                  state.pendingExpired ||
                  state.sending,
                busy: state.confirming && state.confirmingDecision === 'approve',
              }}
              disabled={
                !state.hydrated || state.confirming || state.pendingExpired || state.sending
              }
              onPress={() => {
                void handleConfirm(true);
              }}
              style={({ pressed }) => [
                styles.confirmButton,
                styles.confirmApprove,
                (!state.hydrated ||
                  state.confirming ||
                  state.pendingExpired ||
                  state.sending) &&
                  styles.disabled,
                pressed && styles.pressed,
              ]}
            >
              {state.confirming && state.confirmingDecision === 'approve' ? (
                <ActivityIndicator size="small" color="#ffffff" />
              ) : null}
              <Text style={styles.confirmApproveText}>
                {state.confirming && state.confirmingDecision === 'approve'
                  ? 'Подтверждаем…'
                  : 'Подтвердить'}
              </Text>
            </Pressable>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="Отклонить сохранение"
              accessibilityState={{
                disabled:
                  !state.hydrated ||
                  state.confirming ||
                  state.pendingExpired ||
                  state.sending,
                busy: state.confirming && state.confirmingDecision === 'reject',
              }}
              disabled={
                !state.hydrated || state.confirming || state.pendingExpired || state.sending
              }
              onPress={() => {
                void handleConfirm(false);
              }}
              style={({ pressed }) => [
                styles.confirmButton,
                styles.confirmReject,
                (!state.hydrated ||
                  state.confirming ||
                  state.pendingExpired ||
                  state.sending) &&
                  styles.disabled,
                pressed && styles.pressed,
              ]}
            >
              {state.confirming && state.confirmingDecision === 'reject' ? (
                <ActivityIndicator size="small" color="#93301b" />
              ) : null}
              <Text style={styles.confirmRejectText}>
                {state.confirming && state.confirmingDecision === 'reject'
                  ? 'Отклоняем…'
                  : 'Отклонить'}
              </Text>
            </Pressable>
          </View>
        </View>
      ) : null}

      <View style={styles.fieldHead}>
        <Text style={styles.fieldLabel}>СООБЩЕНИЕ АГЕНТУ</Text>
        <Text style={styles.charCount}>
          {message.length} / {MAX_AGENT_MESSAGE_LENGTH.toLocaleString('ru-RU')}
        </Text>
      </View>
      <TextInput
        style={[styles.textarea, actionsBlocked && styles.disabled]}
        value={message}
        onChangeText={(value) => {
          setMessage(value);
          if (state.error) {
            agentSession.clearError();
          }
        }}
        multiline
        maxLength={MAX_AGENT_MESSAGE_LENGTH}
        placeholder="Например: Какие правила солёного языка?"
        placeholderTextColor="#8fa0a3"
        autoCapitalize="none"
        autoCorrect={false}
        textAlignVertical="top"
        editable={!actionsBlocked}
      />

      <View style={styles.samples}>
        {AGENT_SAMPLES.map((sample) => (
          <Pressable
            key={sample}
            accessibilityRole="button"
            accessibilityState={{ disabled: actionsBlocked }}
            disabled={actionsBlocked}
            onPress={() => setMessage(sample)}
            style={({ pressed }) => [
              styles.chip,
              actionsBlocked && styles.disabled,
              pressed && !actionsBlocked && styles.chipPressed,
            ]}
          >
            <Text style={styles.chipText}>{sample}</Text>
          </Pressable>
        ))}
      </View>

      {pending ? (
        <Text style={styles.blockedHint}>
          {state.pendingExpired
            ? 'Срок подтверждения истёк — начните новый диалог, чтобы продолжить.'
            : 'Сначала подтвердите или отклоните действие.'}
        </Text>
      ) : null}

      <Pressable
        accessibilityRole="button"
        accessibilityLabel="Отправить сообщение агенту"
        accessibilityState={{
          disabled: actionsBlocked || !message.trim(),
          busy: state.sending,
        }}
        disabled={actionsBlocked || !message.trim()}
        onPress={() => {
          void handleSend();
        }}
        style={({ pressed }) => [
          styles.sendButton,
          (actionsBlocked || !message.trim()) && styles.disabled,
          pressed && !actionsBlocked && styles.pressed,
        ]}
      >
        <View style={styles.sendLabelRow}>
          {state.sending ? <ActivityIndicator size="small" color="#ffffff" /> : null}
          <Text style={styles.sendButtonText}>
            {state.sending ? 'Агент думает…' : 'Отправить агенту'}
          </Text>
        </View>
        {!state.sending ? <Text style={styles.sendIcon}>🤖</Text> : null}
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    backgroundColor: '#fffdf8',
    borderRadius: 26,
    padding: 20,
    marginBottom: 18,
    borderWidth: 1,
    borderColor: '#ffffff',
    overflow: 'hidden',
    shadowColor: '#12313b',
    shadowOpacity: 0.1,
    shadowRadius: 22,
    shadowOffset: { width: 0, height: 12 },
    elevation: 4,
  },
  cardAccent: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    height: 5,
    backgroundColor: '#6a5acd',
  },
  cardHeader: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'flex-start',
    gap: 10,
    marginBottom: 16,
  },
  cardIndex: {
    fontSize: 10,
    fontWeight: '800',
    letterSpacing: 1.5,
    color: '#4a3f9a',
    marginBottom: 4,
  },
  cardTitle: {
    fontSize: 23,
    fontWeight: '800',
    letterSpacing: -0.6,
    color: '#12313b',
  },
  headerActions: {
    alignItems: 'flex-end',
    gap: 7,
    flexShrink: 1,
  },
  badge: {
    paddingHorizontal: 10,
    paddingVertical: 6,
    borderRadius: 999,
    backgroundColor: '#eef0ff',
    borderWidth: 1,
    borderColor: '#d7d9f7',
  },
  badgeText: {
    fontSize: 9.5,
    fontWeight: '800',
    letterSpacing: 0.4,
    color: '#4a3f9a',
  },
  resetButton: {
    paddingHorizontal: 8,
    paddingVertical: 4,
    borderRadius: 8,
  },
  resetButtonText: {
    fontSize: 12,
    fontWeight: '700',
    color: '#4a3f9a',
  },
  cardNote: {
    marginBottom: 14,
    fontSize: 14,
    lineHeight: 21,
    color: '#5d7379',
  },
  sessionBar: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    justifyContent: 'space-between',
    gap: 6,
    paddingHorizontal: 11,
    paddingVertical: 9,
    borderRadius: 12,
    backgroundColor: 'rgba(18,49,59,0.045)',
    marginBottom: 13,
  },
  sessionText: {
    fontSize: 11.5,
    fontWeight: '700',
    color: '#53696f',
  },
  conversationText: {
    fontSize: 10.5,
    color: '#5d7379',
  },
  transcript: {
    gap: 10,
    marginBottom: 12,
  },
  emptyText: {
    padding: 13,
    borderRadius: 13,
    borderWidth: 1,
    borderStyle: 'dashed',
    borderColor: 'rgba(18,49,59,0.15)',
    color: '#5d7379',
    fontSize: 13,
    lineHeight: 19,
    backgroundColor: 'rgba(255,255,255,0.55)',
  },
  message: {
    paddingHorizontal: 13,
    paddingVertical: 11,
    borderRadius: 14,
    borderWidth: 1,
    borderColor: 'rgba(18,49,59,0.12)',
    backgroundColor: '#fffefb',
  },
  userMessage: {
    backgroundColor: '#edf6f3',
    borderColor: 'rgba(14,124,123,0.2)',
  },
  messageLabel: {
    fontSize: 9.5,
    fontWeight: '800',
    letterSpacing: 0.9,
    color: '#5d7379',
    marginBottom: 5,
  },
  messageText: {
    fontSize: 14.5,
    lineHeight: 21,
    color: '#12313b',
  },
  response: {
    gap: 9,
  },
  responseHead: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    gap: 6,
  },
  providerBadge: {
    paddingHorizontal: 8,
    paddingVertical: 5,
    borderRadius: 999,
    borderWidth: 1,
  },
  providerMock: {
    backgroundColor: '#fff2cc',
    borderColor: '#efd383',
  },
  providerReal: {
    backgroundColor: '#e3f5ee',
    borderColor: '#b4dfd0',
  },
  providerText: {
    fontSize: 9,
    fontWeight: '800',
    letterSpacing: 0.4,
  },
  providerMockText: {
    color: '#754900',
  },
  providerRealText: {
    color: '#0a5d50',
  },
  statusBadge: {
    paddingHorizontal: 8,
    paddingVertical: 5,
    borderRadius: 999,
    backgroundColor: '#e8f5f1',
  },
  statusPending: {
    backgroundColor: '#fff1e9',
  },
  statusLimit: {
    backgroundColor: '#fff0ec',
  },
  statusBadgeText: {
    fontSize: 9.5,
    fontWeight: '800',
    color: '#12313b',
  },
  responseText: {
    fontSize: 14.5,
    lineHeight: 22,
    color: '#12313b',
  },
  section: {
    gap: 7,
  },
  sectionLabel: {
    fontSize: 9.5,
    fontWeight: '800',
    letterSpacing: 0.9,
    color: '#5d7379',
  },
  toolItem: {
    paddingHorizontal: 10,
    paddingVertical: 8,
    borderRadius: 11,
    borderWidth: 1,
    borderColor: 'rgba(18,49,59,0.12)',
    backgroundColor: 'rgba(18,49,59,0.03)',
    gap: 4,
  },
  toolItemError: {
    borderColor: 'rgba(147,48,27,0.25)',
    backgroundColor: '#fff6f3',
  },
  toolHead: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    gap: 5,
  },
  toolCode: {
    paddingHorizontal: 5,
    paddingVertical: 2,
    borderRadius: 5,
    backgroundColor: 'rgba(18,49,59,0.07)',
    color: '#12313b',
    fontSize: 10.5,
    fontWeight: '700',
  },
  toolLabel: {
    fontSize: 11.5,
    color: '#5d7379',
    flexShrink: 1,
  },
  toolStatus: {
    paddingHorizontal: 6,
    paddingVertical: 2,
    borderRadius: 999,
    backgroundColor: '#e3f5ee',
  },
  toolStatus_ok: {
    backgroundColor: '#e3f5ee',
  },
  toolStatus_error: {
    backgroundColor: '#fff0ec',
  },
  toolStatus_pending_confirmation: {
    backgroundColor: '#fff2cc',
  },
  toolStatusText: {
    fontSize: 9.5,
    fontWeight: '800',
    color: '#12313b',
  },
  toolSummary: {
    fontSize: 12,
    lineHeight: 17,
    color: '#12313b',
  },
  toolArgs: {
    fontSize: 10.5,
    lineHeight: 15,
    color: '#5d7379',
  },
  source: {
    paddingHorizontal: 10,
    paddingVertical: 8,
    borderRadius: 11,
    borderWidth: 1,
    borderColor: 'rgba(14,124,123,0.18)',
    backgroundColor: '#f1faf7',
    gap: 4,
  },
  sourceHead: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    gap: 5,
  },
  sourceCode: {
    paddingHorizontal: 5,
    paddingVertical: 2,
    borderRadius: 5,
    backgroundColor: 'rgba(18,49,59,0.07)',
    color: '#12313b',
    fontSize: 10.5,
    fontWeight: '700',
  },
  sourceTitle: {
    fontSize: 12.5,
    fontWeight: '700',
    color: '#12313b',
    flexShrink: 1,
  },
  sourceText: {
    fontSize: 12,
    lineHeight: 17.5,
    color: '#39545c',
  },
  notice: {
    paddingHorizontal: 11,
    paddingVertical: 9,
    borderRadius: 11,
    backgroundColor: '#fff8e1',
    borderWidth: 1,
    borderStyle: 'dashed',
    borderColor: '#e5c77a',
    color: '#754900',
    fontSize: 11.5,
    lineHeight: 17,
  },
  errorBox: {
    marginTop: 4,
    marginBottom: 10,
    paddingHorizontal: 13,
    paddingVertical: 10,
    borderRadius: 13,
    backgroundColor: '#fff0ec',
    borderWidth: 1,
    borderColor: 'rgba(201,72,45,0.25)',
    color: '#93301b',
    fontSize: 13,
    lineHeight: 18,
  },
  confirmation: {
    padding: 14,
    borderRadius: 15,
    borderWidth: 1,
    borderColor: 'rgba(255,123,90,0.35)',
    backgroundColor: '#fff7ef',
    marginBottom: 14,
    gap: 6,
  },
  confirmationExpired: {
    borderColor: 'rgba(201,72,45,0.3)',
    backgroundColor: '#fff0ec',
  },
  confirmationHead: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    justifyContent: 'space-between',
    alignItems: 'center',
    gap: 6,
  },
  confirmationLabel: {
    fontSize: 9.5,
    fontWeight: '800',
    letterSpacing: 0.9,
    color: '#91402a',
  },
  confirmationSummary: {
    fontSize: 13.5,
    fontWeight: '700',
    lineHeight: 19,
    color: '#12313b',
  },
  confirmationArgs: {
    paddingHorizontal: 9,
    paddingVertical: 7,
    borderRadius: 9,
    backgroundColor: 'rgba(18,49,59,0.05)',
    color: '#12313b',
    fontSize: 11,
    lineHeight: 16,
  },
  confirmationMeta: {
    fontSize: 11,
    color: '#5d7379',
  },
  confirmationNote: {
    fontSize: 11,
    lineHeight: 16,
    color: '#5d7379',
  },
  confirmationExpiredNote: {
    fontSize: 11.5,
    lineHeight: 17,
    color: '#93301b',
    fontWeight: '700',
  },
  confirmationActions: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 7,
    marginTop: 4,
  },
  confirmButton: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
    paddingHorizontal: 12,
    paddingVertical: 9,
    borderRadius: 10,
    borderWidth: 1,
  },
  confirmApprove: {
    backgroundColor: '#0a5d61',
    borderColor: '#0a5d61',
  },
  confirmApproveText: {
    fontSize: 12.5,
    fontWeight: '800',
    color: '#ffffff',
  },
  confirmReject: {
    backgroundColor: '#ffffff',
    borderColor: 'rgba(147,48,27,0.3)',
  },
  confirmRejectText: {
    fontSize: 12.5,
    fontWeight: '800',
    color: '#93301b',
  },
  fieldHead: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 6,
    marginBottom: 6,
  },
  fieldLabel: {
    fontSize: 10.5,
    fontWeight: '800',
    letterSpacing: 0.9,
    color: '#5d7379',
  },
  charCount: {
    fontSize: 10.5,
    fontWeight: '600',
    color: '#849699',
  },
  textarea: {
    minHeight: 88,
    borderWidth: 1.5,
    borderColor: 'rgba(18,49,59,0.12)',
    borderRadius: 15,
    paddingHorizontal: 13,
    paddingVertical: 11,
    fontSize: 15,
    lineHeight: 22,
    color: '#12313b',
    backgroundColor: '#fffefb',
    textAlignVertical: 'top',
  },
  samples: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 6,
    marginTop: 10,
    marginBottom: 12,
  },
  chip: {
    paddingHorizontal: 10,
    paddingVertical: 6,
    borderRadius: 999,
    borderWidth: 1,
    borderColor: 'rgba(18,49,59,0.12)',
    backgroundColor: '#ffffff',
    maxWidth: '100%',
  },
  chipPressed: {
    backgroundColor: '#eef6f3',
  },
  chipText: {
    fontSize: 11.5,
    fontWeight: '700',
    color: '#4a3f9a',
  },
  blockedHint: {
    marginBottom: 9,
    fontSize: 11.5,
    lineHeight: 17,
    fontWeight: '700',
    color: '#93301b',
  },
  sendButton: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 10,
    paddingHorizontal: 16,
    paddingVertical: 13,
    borderRadius: 15,
    backgroundColor: '#4a3f9a',
  },
  sendLabelRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    flexShrink: 1,
  },
  sendButtonText: {
    fontSize: 14.5,
    fontWeight: '800',
    color: '#ffffff',
  },
  sendIcon: {
    fontSize: 18,
  },
  pressed: {
    opacity: 0.86,
  },
  disabled: {
    opacity: 0.55,
  },
});
