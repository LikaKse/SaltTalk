import { useEffect, useRef, useState, useSyncExternalStore } from 'react';
import {
  ActivityIndicator,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
  useWindowDimensions,
  type NativeScrollEvent,
  type NativeSyntheticEvent,
  type ScrollViewInstance,
  type TextInputKeyPressEvent,
} from 'react-native';

import type { AgentChatResponse, AgentToolTrace } from '@salttalk/contracts';
import {
  agentStatusLabel,
  agentToolStatusLabel,
  formatPendingExpiry,
  summarizeToolResult,
} from '@salttalk/api-client';

import { agentSession } from './agent-session';
import { Mascot } from './Mascot';
import { colors, radii } from './theme';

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
        <Text style={styles.toolIcon}>▸</Text>
        <Text style={styles.toolAction}>{toolActionLabel(trace.tool)}</Text>
        <View style={[styles.toolStatus, statusStyle]}>
          <Text style={styles.toolStatusText}>{agentToolStatusLabel(trace.status)}</Text>
        </View>
      </View>
      {summary ? (
        <Text selectable style={styles.toolSummary}>
          {summary}
        </Text>
      ) : null}
    </View>
  );
}

function AssistantResponseView({ response }: { response: AgentChatResponse }) {
  return (
    <View style={styles.response}>
      <View style={styles.responseHead}>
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
          <Text style={styles.sectionLabel}>ДЕЙСТВИЯ НАПАРНИКА</Text>
          {response.tool_calls.map((trace, index) => (
            <ToolCallRow key={`${trace.id}-${trace.tool}-${index}`} trace={trace} />
          ))}
        </View>
      ) : null}

      {response.sources.length > 0 ? (
        <View style={styles.section}>
          <Text style={styles.sectionLabel}>НАЙДЕНО В БАЗЕ ЗНАНИЙ</Text>
          {response.sources.map((source) => (
            <View key={source.id} style={styles.source}>
              <View style={styles.sourceHead}>
                <Text style={styles.sourceMark}>✦</Text>
                <Text style={styles.sourceTitle}>{source.title}</Text>
              </View>
              <Text selectable style={styles.sourceText}>
                {source.text}
              </Text>
            </View>
          ))}
        </View>
      ) : null}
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
  const { height: windowHeight } = useWindowDimensions();
  const transcriptRef = useRef<ScrollViewInstance>(null);
  const isNearBottomRef = useRef(true);
  const initialScrollDoneRef = useRef(false);
  const previousMessageCountRef = useRef(0);
  const forceScrollToBottomRef = useRef(false);
  const sendInFlightRef = useRef(false);
  const lastSubmittedRef = useRef('');
  const scrollAfterLayoutRef = useRef(false);
  const scrollFallbackTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const chatHeight = Math.min(800, Math.max(500, windowHeight - 24));

  useEffect(() => {
    void agentSession.hydrate();
  }, []);

  useEffect(() => {
    const timer = setInterval(() => {
      agentSession.refreshPendingExpiry();
    }, 1_000);
    return () => clearInterval(timer);
  }, []);

  useEffect(
    () => () => {
      if (scrollFallbackTimerRef.current !== null) {
        clearTimeout(scrollFallbackTimerRef.current);
      }
    },
    [],
  );

  function scheduleScrollToEnd(): void {
    scrollAfterLayoutRef.current = true;
    transcriptRef.current?.scrollToEnd({ animated: false });
    if (scrollFallbackTimerRef.current !== null) {
      clearTimeout(scrollFallbackTimerRef.current);
    }
    scrollFallbackTimerRef.current = setTimeout(() => {
      scrollFallbackTimerRef.current = null;
      if (scrollAfterLayoutRef.current) {
        transcriptRef.current?.scrollToEnd({ animated: false });
        scrollAfterLayoutRef.current = false;
        isNearBottomRef.current = true;
      }
    }, 80);
  }

  useEffect(() => {
    if (!state.hydrated) {
      return;
    }
    const messageCount = state.messages.length;
    if (!initialScrollDoneRef.current) {
      initialScrollDoneRef.current = true;
      previousMessageCountRef.current = messageCount;
      isNearBottomRef.current = true;
      scheduleScrollToEnd();
      return;
    }
    if (messageCount === 0) {
      previousMessageCountRef.current = 0;
      scrollAfterLayoutRef.current = false;
      if (scrollFallbackTimerRef.current !== null) {
        clearTimeout(scrollFallbackTimerRef.current);
        scrollFallbackTimerRef.current = null;
      }
      isNearBottomRef.current = true;
      transcriptRef.current?.scrollTo({ y: 0, animated: false });
      return;
    }
    const grew = messageCount > previousMessageCountRef.current;
    previousMessageCountRef.current = messageCount;
    if (!grew) {
      return;
    }
    const lastMessage = state.messages[messageCount - 1];
    if (forceScrollToBottomRef.current) {
      forceScrollToBottomRef.current = false;
      isNearBottomRef.current = true;
      scheduleScrollToEnd();
      return;
    }
    if (lastMessage?.kind === 'user' || isNearBottomRef.current) {
      scheduleScrollToEnd();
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
  const resetDisabled =
    !state.hydrated ||
    state.sending ||
    state.confirming ||
    (state.messages.length === 0 &&
      state.conversationId === null &&
      state.pendingConfirmation === null);

  async function handleSend(): Promise<void> {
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

  function handleTranscriptScroll(
    event: NativeSyntheticEvent<NativeScrollEvent>,
  ): void {
    const { contentOffset, layoutMeasurement, contentSize } = event.nativeEvent;
    const distanceToBottom =
      contentSize.height - contentOffset.y - layoutMeasurement.height;
    isNearBottomRef.current = distanceToBottom <= NEAR_BOTTOM_THRESHOLD_PX;
  }

  function handleTranscriptContentSizeChange(): void {
    if (!scrollAfterLayoutRef.current) {
      return;
    }
    scrollAfterLayoutRef.current = false;
    transcriptRef.current?.scrollToEnd({ animated: false });
    isNearBottomRef.current = true;
  }

  function handleMessageKeyPress(event: TextInputKeyPressEvent): void {
    if (Platform.OS !== 'web') {
      return;
    }
    const native = event as unknown as {
      key?: string;
      keyCode?: number;
      shiftKey?: boolean;
      altKey?: boolean;
      isComposing?: boolean;
      nativeEvent?: {
        key?: string;
        keyCode?: number;
        shiftKey?: boolean;
        altKey?: boolean;
        isComposing?: boolean;
      };
      preventDefault?: () => void;
    };
    const key = native.nativeEvent?.key ?? native.key;
    if (key !== 'Enter') {
      return;
    }
    const shiftKey = native.shiftKey ?? native.nativeEvent?.shiftKey ?? false;
    const altKey = native.altKey ?? native.nativeEvent?.altKey ?? false;
    const isComposing = Boolean(
      native.nativeEvent?.isComposing === true ||
        native.isComposing === true ||
        native.keyCode === 229 ||
        native.nativeEvent?.keyCode === 229,
    );
    if (isComposing || shiftKey || altKey) {
      return;
    }
    if (typeof native.preventDefault === 'function') {
      native.preventDefault();
    }
    void handleSend();
  }

  return (
    <View style={[styles.card, { height: chatHeight }]}>
      <View style={styles.cardAccent} />
      <View style={styles.cardHeader}>
        <View style={styles.cardTitleGroup}>
          <View style={styles.stepBadge}>
            <Text style={styles.stepBadgeText}>02</Text>
          </View>
          <View style={styles.cardTitleCopy}>
            <Text style={styles.cardTitle}>Мой AI-напарник</Text>
            <Text style={styles.cardSubtitle}>Чат · подсказки · сохранение</Text>
          </View>
        </View>
        <View style={styles.headerActions}>
          <View style={styles.badge}>
            <Text style={styles.badgeText}>ПЕРЕВЕСТИ · НАЙТИ · СОХРАНИТЬ</Text>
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
        Переводит фразы, ищет ответы в базе знаний SaltTalk, показывает историю и сохраняет
        результаты только после отдельного подтверждения.
      </Text>

      <View style={styles.sessionBar}>
        <View style={styles.sessionStatus}>
          <View style={styles.sessionDot} />
          <Text style={styles.sessionText}>{companionStatus}</Text>
        </View>
      </View>

      <ScrollView
        ref={transcriptRef}
        style={styles.transcriptScroll}
        contentContainerStyle={styles.transcript}
        onScroll={handleTranscriptScroll}
        onContentSizeChange={handleTranscriptContentSizeChange}
        scrollEventThrottle={16}
        nestedScrollEnabled
        keyboardShouldPersistTaps="handled"
        accessibilityLabel="История сообщений напарника"
      >
        {state.messages.length === 0 ? (
          <View style={styles.empty}>
            <View style={styles.emptyMascot}>
              <Mascot size={34} />
            </View>
            <View style={styles.emptyCopy}>
              <Text style={styles.emptyTitle}>Йо! Я твой цифровой напарник.</Text>
              <Text style={styles.emptyText}>
                Давай разберёмся со словами! Попроси перевести фразу, найти объяснение,
                показать историю или сохранить результат — сохранение подтвердим отдельной
                кнопкой.
              </Text>
            </View>
          </View>
        ) : null}
        {state.messages.map((entry) =>
          entry.kind === 'user' ? (
            <View key={entry.id} style={[styles.message, styles.userMessage]}>
              <Text style={[styles.messageLabel, styles.userMessageLabel]}>ТЫ</Text>
              <Text selectable style={styles.messageText}>
                {entry.text}
              </Text>
            </View>
          ) : (
            <View key={entry.id} style={[styles.message, styles.assistantMessage]}>
              <Text style={styles.messageLabel}>НАПАРНИК</Text>
              <AssistantResponseView response={entry.response} />
            </View>
          ),
        )}
      </ScrollView>

      <View style={styles.composer}>
        {state.error ? (
          <Text style={styles.errorBox}>{friendlyAgentError(state.error)}</Text>
        ) : null}
        {state.notice ? (
          <Text style={styles.cancelNotice}>{state.notice}</Text>
        ) : null}

        {pending ? (
          <View
            style={[styles.confirmation, state.pendingExpired && styles.confirmationExpired]}
          >
          <View style={styles.confirmationHead}>
            <Text style={styles.confirmationLabel}>ПОДТВЕРДИ ДЕЙСТВИЕ</Text>
          </View>
          <Text selectable style={styles.confirmationSummary}>
            {pending.summary}
          </Text>
          <Text style={styles.confirmationMeta}>
            Действует до: {formatPendingExpiry(pending.expires_at)}
          </Text>
          {state.pendingExpired ? (
            <Text style={styles.confirmationExpiredNote}>
              Срок действия подтверждения истёк. Подтвердить или отклонить это действие уже
              нельзя — начни новый диалог.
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
                <ActivityIndicator size="small" color={colors.danger} />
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
          onKeyPress={handleMessageKeyPress}
          multiline
          maxLength={MAX_AGENT_MESSAGE_LENGTH}
          placeholder="Например: Какие правила солёного языка?"
          placeholderTextColor="#8FA0AD"
          autoCapitalize="none"
          autoCorrect={false}
          textAlignVertical="top"
          editable={!actionsBlocked}
        />

        <ScrollView
          horizontal
          showsHorizontalScrollIndicator={false}
          keyboardShouldPersistTaps="handled"
          style={styles.samplesScroll}
          contentContainerStyle={styles.samples}
        >
          <Text style={styles.samplesLabel}>Подсказки:</Text>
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
              <Text numberOfLines={1} style={styles.chipText}>
                {sample}
              </Text>
            </Pressable>
          ))}
        </ScrollView>

        {pending ? (
          <Text style={styles.blockedHint}>
            {state.pendingExpired
              ? 'Срок подтверждения истёк — начни новый диалог, чтобы продолжить.'
              : 'Сначала подтверди или отклони действие.'}
          </Text>
        ) : null}

        <View style={styles.sendActions}>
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
              styles.sendButtonGrow,
              (actionsBlocked || !message.trim()) && styles.disabled,
              pressed && !actionsBlocked && styles.pressed,
            ]}
          >
            <View style={styles.sendLabelRow}>
              {state.sending ? <ActivityIndicator size="small" color="#ffffff" /> : null}
              <Text style={styles.sendButtonText}>
                {state.sending ? 'Напарник думает...' : 'Отправить напарнику'}
              </Text>
            </View>
            {!state.sending ? <Text style={styles.sendIcon}>→</Text> : null}
          </Pressable>
          {state.sending ? (
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="Остановить генерацию ответа"
              onPress={handleStop}
              style={({ pressed }) => [
                styles.stopButton,
                pressed && styles.pressed,
              ]}
            >
              <Text style={styles.stopButtonText}>Остановить</Text>
            </Pressable>
          ) : null}
        </View>
        <Text style={styles.shortcutHint}>
          Enter — отправить · Shift + Enter — новая строка
        </Text>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    backgroundColor: colors.paper,
    borderRadius: radii.card,
    padding: 18,
    marginBottom: 16,
    borderWidth: 1.5,
    borderColor: 'rgba(23,50,77,0.1)',
    overflow: 'hidden',
    shadowColor: colors.ink,
    shadowOpacity: 0.1,
    shadowRadius: 22,
    shadowOffset: { width: 0, height: 10 },
    elevation: 4,
  },
  cardAccent: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    height: 6,
    backgroundColor: colors.lavender,
  },
  cardHeader: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'flex-start',
    flexWrap: 'wrap',
    gap: 8,
    marginBottom: 12,
  },
  cardTitleGroup: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 9,
    flexShrink: 1,
  },
  cardTitleCopy: {
    flexShrink: 1,
  },
  stepBadge: {
    width: 36,
    height: 36,
    borderRadius: 11,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colors.navy,
    borderWidth: 2,
    borderColor: colors.navy,
  },
  stepBadgeText: {
    fontSize: 12,
    fontWeight: '900',
    color: colors.cyan,
  },
  cardTitle: {
    fontSize: 21,
    fontWeight: '900',
    letterSpacing: -0.5,
    color: colors.ink,
  },
  cardSubtitle: {
    fontSize: 11,
    fontWeight: '700',
    color: colors.muted,
    marginTop: 1,
  },
  headerActions: {
    alignItems: 'flex-end',
    gap: 5,
    flexShrink: 1,
  },
  badge: {
    paddingHorizontal: 9,
    paddingVertical: 5,
    borderRadius: radii.pill,
    backgroundColor: colors.lavenderSoft,
    borderWidth: 1.5,
    borderColor: 'rgba(139,124,246,0.3)',
  },
  badgeText: {
    fontSize: 8.5,
    fontWeight: '900',
    letterSpacing: 0.4,
    color: colors.lavenderDark,
  },
  resetButton: {
    paddingHorizontal: 8,
    paddingVertical: 4,
    borderRadius: 8,
  },
  resetButtonText: {
    fontSize: 11.5,
    fontWeight: '800',
    color: colors.lavenderDark,
  },
  cardNote: {
    marginBottom: 10,
    fontSize: 12.5,
    lineHeight: 18,
    color: colors.muted,
  },
  sessionBar: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    justifyContent: 'space-between',
    alignItems: 'center',
    gap: 5,
    paddingHorizontal: 10,
    paddingVertical: 8,
    borderRadius: 12,
    backgroundColor: colors.navy,
    borderWidth: 1,
    borderColor: 'rgba(50,199,230,0.24)',
    marginBottom: 10,
  },
  sessionStatus: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    flexShrink: 1,
  },
  sessionDot: {
    width: 7,
    height: 7,
    borderRadius: 2,
    backgroundColor: colors.cyan,
  },
  sessionText: {
    fontSize: 11,
    fontWeight: '800',
    color: '#D7F6FF',
    flexShrink: 1,
  },
  conversationText: {
    fontSize: 10,
    color: colors.muted,
  },
  transcriptScroll: {
    flex: 1,
    minHeight: 0,
  },
  transcript: {
    gap: 9,
    paddingBottom: 4,
    paddingRight: 4,
  },
  composer: {
    flexShrink: 0,
    marginTop: 8,
    paddingTop: 8,
    borderTopWidth: 1.5,
    borderTopColor: 'rgba(18,38,63,0.16)',
    borderStyle: 'dashed',
  },
  empty: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: 9,
    padding: 11,
    borderRadius: 14,
    borderWidth: 1.5,
    borderStyle: 'dashed',
    borderColor: 'rgba(139,124,246,0.34)',
    backgroundColor: '#F7F4FF',
  },
  emptyMascot: {
    width: 44,
    height: 46,
    borderRadius: 12,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: 'rgba(255,255,255,0.8)',
    borderWidth: 1,
    borderColor: 'rgba(139,124,246,0.2)',
  },
  emptyCopy: {
    flex: 1,
  },
  emptyTitle: {
    fontSize: 13,
    fontWeight: '900',
    color: colors.lavenderDark,
    marginBottom: 2,
  },
  emptyText: {
    fontSize: 12.5,
    lineHeight: 18,
    color: colors.muted,
  },
  message: {
    paddingHorizontal: 11,
    paddingVertical: 10,
    borderRadius: 14,
    borderWidth: 1.5,
    borderColor: colors.line,
    backgroundColor: '#FFFEFB',
  },
  userMessage: {
    backgroundColor: colors.tealSoft,
    borderColor: 'rgba(15,155,142,0.26)',
  },
  assistantMessage: {
    borderColor: 'rgba(139,124,246,0.22)',
  },
  messageLabel: {
    fontSize: 9,
    fontWeight: '900',
    letterSpacing: 0.9,
    color: colors.muted,
    marginBottom: 4,
  },
  userMessageLabel: {
    color: colors.tealDark,
  },
  messageText: {
    fontSize: 14,
    lineHeight: 20,
    color: colors.ink,
  },
  response: {
    gap: 8,
  },
  responseHead: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    gap: 5,
  },
  providerBadge: {
    paddingHorizontal: 8,
    paddingVertical: 4,
    borderRadius: radii.pill,
    borderWidth: 1.5,
  },
  providerMock: {
    backgroundColor: colors.yellowSoft,
    borderColor: 'rgba(255,212,59,0.65)',
  },
  providerReal: {
    backgroundColor: colors.tealSoft,
    borderColor: 'rgba(15,155,142,0.34)',
  },
  providerText: {
    fontSize: 8.5,
    fontWeight: '900',
    letterSpacing: 0.4,
  },
  providerMockText: {
    color: '#754900',
  },
  providerRealText: {
    color: colors.tealDark,
  },
  statusBadge: {
    paddingHorizontal: 8,
    paddingVertical: 4,
    borderRadius: radii.pill,
    backgroundColor: colors.tealSoft,
  },
  statusPending: {
    backgroundColor: colors.yellowSoft,
  },
  statusLimit: {
    backgroundColor: colors.coralSoft,
  },
  statusBadgeText: {
    fontSize: 9,
    fontWeight: '900',
    color: colors.ink,
  },
  responseText: {
    fontSize: 14,
    lineHeight: 21,
    color: colors.ink,
  },
  section: {
    gap: 6,
  },
  sectionLabel: {
    fontSize: 9,
    fontWeight: '900',
    letterSpacing: 0.9,
    color: colors.muted,
  },
  toolItem: {
    paddingHorizontal: 9,
    paddingVertical: 8,
    borderRadius: 11,
    borderWidth: 1.5,
    borderColor: 'rgba(139,124,246,0.22)',
    backgroundColor: colors.lavenderSoft,
    gap: 4,
  },
  toolItemError: {
    borderColor: 'rgba(201,72,45,0.25)',
    backgroundColor: colors.coralSoft,
  },
  toolHead: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    gap: 5,
  },
  toolIcon: {
    fontSize: 11,
    fontWeight: '900',
    color: colors.lavenderDark,
  },
  toolAction: {
    fontSize: 12,
    fontWeight: '900',
    color: colors.ink,
    flexShrink: 1,
  },
  toolStatus: {
    paddingHorizontal: 6,
    paddingVertical: 2,
    borderRadius: radii.pill,
    backgroundColor: colors.tealSoft,
  },
  toolStatus_ok: {
    backgroundColor: '#D9F7E8',
  },
  toolStatus_error: {
    backgroundColor: '#FFE1D8',
  },
  toolStatus_pending_confirmation: {
    backgroundColor: colors.yellowSoft,
  },
  toolStatusText: {
    fontSize: 9,
    fontWeight: '900',
    color: colors.ink,
  },
  toolSummary: {
    fontSize: 11.5,
    lineHeight: 16.5,
    color: colors.ink,
  },
  toolArgs: {
    fontSize: 10,
    lineHeight: 14.5,
    color: colors.muted,
  },
  source: {
    paddingHorizontal: 9,
    paddingVertical: 8,
    borderRadius: 11,
    borderWidth: 1.5,
    borderColor: 'rgba(86,184,230,0.3)',
    backgroundColor: colors.skySoft,
    gap: 4,
  },
  sourceHead: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    gap: 5,
  },
  sourceMark: {
    fontSize: 12,
    fontWeight: '900',
    color: colors.lavenderDark,
  },
  sourceTitle: {
    fontSize: 12,
    fontWeight: '800',
    color: colors.ink,
    flexShrink: 1,
  },
  sourceText: {
    fontSize: 11.5,
    lineHeight: 17,
    color: colors.inkSoft,
  },
  notice: {
    paddingHorizontal: 10,
    paddingVertical: 8,
    borderRadius: 11,
    backgroundColor: '#FFF8E1',
    borderWidth: 1.5,
    borderStyle: 'dashed',
    borderColor: 'rgba(229,199,122,0.9)',
    color: '#754900',
    fontSize: 11,
    lineHeight: 16.5,
  },
  errorBox: {
    marginBottom: 8,
    paddingHorizontal: 11,
    paddingVertical: 8,
    borderRadius: 12,
    backgroundColor: colors.coralSoft,
    borderWidth: 1.5,
    borderColor: 'rgba(201,72,45,0.24)',
    color: colors.danger,
    fontSize: 12,
    lineHeight: 17,
  },
  confirmation: {
    padding: 10,
    borderRadius: 15,
    borderWidth: 1.5,
    borderColor: 'rgba(255,122,89,0.4)',
    backgroundColor: '#FFF7E8',
    marginBottom: 8,
    gap: 4,
  },
  confirmationExpired: {
    borderColor: 'rgba(201,72,45,0.32)',
    backgroundColor: colors.coralSoft,
  },
  confirmationHead: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    justifyContent: 'space-between',
    alignItems: 'center',
    gap: 5,
  },
  confirmationLabel: {
    fontSize: 9,
    fontWeight: '900',
    letterSpacing: 0.9,
    color: '#91402A',
  },
  confirmationSummary: {
    fontSize: 13,
    fontWeight: '800',
    lineHeight: 18.5,
    color: colors.ink,
  },
  confirmationArgs: {
    paddingHorizontal: 9,
    paddingVertical: 7,
    borderRadius: 9,
    backgroundColor: 'rgba(23,50,77,0.05)',
    color: colors.ink,
    fontSize: 10.5,
    lineHeight: 15.5,
  },
  confirmationMeta: {
    fontSize: 10.5,
    color: colors.muted,
  },
  confirmationNote: {
    fontSize: 10.5,
    lineHeight: 15.5,
    color: colors.muted,
  },
  confirmationExpiredNote: {
    fontSize: 11,
    lineHeight: 16.5,
    color: colors.danger,
    fontWeight: '800',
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
    borderRadius: 11,
    borderWidth: 1.5,
  },
  confirmApprove: {
    backgroundColor: colors.tealDark,
    borderColor: colors.tealDark,
  },
  confirmApproveText: {
    fontSize: 12,
    fontWeight: '900',
    color: colors.white,
  },
  confirmReject: {
    backgroundColor: colors.white,
    borderColor: 'rgba(147,48,27,0.3)',
  },
  confirmRejectText: {
    fontSize: 12,
    fontWeight: '900',
    color: colors.danger,
  },
  fieldHead: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 6,
    marginBottom: 6,
  },
  fieldLabel: {
    fontSize: 10,
    fontWeight: '900',
    letterSpacing: 0.9,
    color: colors.inkSoft,
  },
  charCount: {
    fontSize: 10,
    fontWeight: '700',
    color: '#8293A5',
  },
  textarea: {
    minHeight: 76,
    borderWidth: 1.5,
    borderColor: colors.line,
    borderRadius: 15,
    paddingHorizontal: 12,
    paddingVertical: 9,
    fontSize: 15,
    lineHeight: 20,
    color: colors.ink,
    backgroundColor: '#FFFEFB',
    textAlignVertical: 'top',
  },
  samplesScroll: {
    flexGrow: 0,
    marginTop: 8,
    marginBottom: 8,
  },
  samples: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    paddingRight: 8,
  },
  samplesLabel: {
    fontSize: 11,
    fontWeight: '700',
    color: colors.muted,
  },
  chip: {
    paddingHorizontal: 10,
    paddingVertical: 6,
    borderRadius: radii.pill,
    borderWidth: 1.5,
    borderColor: colors.line,
    backgroundColor: colors.white,
    maxWidth: '100%',
  },
  chipPressed: {
    backgroundColor: colors.lavenderSoft,
  },
  chipText: {
    fontSize: 11.5,
    fontWeight: '800',
    color: colors.lavenderDark,
  },
  blockedHint: {
    marginBottom: 6,
    fontSize: 11,
    lineHeight: 16,
    fontWeight: '800',
    color: colors.danger,
  },
  cancelNotice: {
    marginBottom: 8,
    paddingHorizontal: 11,
    paddingVertical: 8,
    borderRadius: 12,
    borderWidth: 1.5,
    borderStyle: 'dashed',
    borderColor: 'rgba(107,91,214,0.45)',
    backgroundColor: '#F3F0FF',
    color: colors.lavenderDark,
    fontSize: 12,
    lineHeight: 17,
    fontWeight: '800',
  },
  sendActions: {
    flexDirection: 'row',
    alignItems: 'stretch',
    gap: 8,
  },
  sendButtonGrow: {
    flex: 1,
  },
  stopButton: {
    paddingHorizontal: 13,
    paddingVertical: 12,
    borderRadius: radii.control,
    borderWidth: 1.5,
    borderColor: 'rgba(201,72,45,0.3)',
    backgroundColor: '#FFF4EF',
    alignItems: 'center',
    justifyContent: 'center',
  },
  stopButtonText: {
    fontSize: 12,
    fontWeight: '900',
    color: colors.danger,
  },
  sendButton: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 10,
    paddingHorizontal: 15,
    paddingVertical: 13,
    borderRadius: radii.control,
    backgroundColor: colors.lavenderDark,
  },
  sendLabelRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    flexShrink: 1,
  },
  sendButtonText: {
    fontSize: 14.5,
    fontWeight: '900',
    color: colors.white,
  },
  sendIcon: {
    fontSize: 18,
    lineHeight: 20,
    fontWeight: '900',
    color: colors.white,
  },
  shortcutHint: {
    marginTop: 5,
    textAlign: 'center',
    fontSize: 9.5,
    color: '#7D8FA1',
  },
  pressed: {
    opacity: 0.86,
  },
  disabled: {
    opacity: 0.55,
  },
});
