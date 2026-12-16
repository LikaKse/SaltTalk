import { useEffect, useRef, useState } from 'react';
import {
  ActivityIndicator,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
  type TextInputInstance,
} from 'react-native';
import * as Clipboard from 'expo-clipboard';
import { StatusBar } from 'expo-status-bar';
import { SafeAreaProvider, SafeAreaView } from 'react-native-safe-area-context';

import type {
  AiGenerateResponse,
  HealthResponse,
  TranslationDirection,
} from '@salttalk/contracts';

import { api } from './src/api';
import { AgentPanel } from './src/AgentPanel';

const MAX_TEXT_LENGTH = 10_000;
const MAX_PROMPT_LENGTH = 1_000;

const PLAIN_SAMPLES = [
  { label: 'Мама', text: 'Мама мыла раму!' },
  { label: 'Ёжик', text: 'Ёжик идёт гулять!' },
  { label: 'Эмодзи', text: 'Привет, мир! 123 🧂🌊' },
] as const;

const SALTY_SAMPLES = [
  { label: 'Мама', text: 'Масамаса мысыласа расамусу!' },
  { label: 'Эмодзи', text: 'Присивесет, мисир! 123 🧂🌊' },
  { label: 'Чай', text: 'Сосоль иси часай.' },
] as const;

const SAMPLES_BY_DIRECTION = {
  to_salty: PLAIN_SAMPLES,
  from_salty: SALTY_SAMPLES,
} as const;

const ALL_SAMPLE_TEXTS: readonly string[] = [...PLAIN_SAMPLES, ...SALTY_SAMPLES].map(
  (sample) => sample.text,
);

const AI_SAMPLES = [
  'Придумай фразу про кота',
  'Фраза про море и чайку',
  'Что-нибудь про солёный суп',
] as const;

const DIRECTIONS: ReadonlyArray<{ value: TranslationDirection; label: string }> = [
  { value: 'to_salty', label: 'Обычный → Солёный' },
  { value: 'from_salty', label: 'Солёный → Обычный' },
];

type CopyTarget = 'translation' | 'ai';

interface CopyFeedback {
  target: CopyTarget;
  ok: boolean;
}

function errorMessage(error: unknown): string {
  if (error instanceof Error && error.message.trim()) {
    return error.message;
  }
  return 'Не удалось выполнить запрос. Попробуйте ещё раз.';
}

export default function App() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthFailed, setHealthFailed] = useState(false);

  const [direction, setDirection] = useState<TranslationDirection>('to_salty');
  const [text, setText] = useState<string>('Мама мыла раму!');
  const [translated, setTranslated] = useState<string | null>(null);
  const [translateError, setTranslateError] = useState<string | null>(null);
  const [translating, setTranslating] = useState(false);

  const [prompt, setPrompt] = useState<string>('Придумай фразу про кота');
  const [aiResult, setAiResult] = useState<AiGenerateResponse | null>(null);
  const [aiError, setAiError] = useState<string | null>(null);
  const [aiLoading, setAiLoading] = useState(false);

  const [copyFeedback, setCopyFeedback] = useState<CopyFeedback | null>(null);

  const copyTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const translateInputRef = useRef<TextInputInstance>(null);
  const aiPromptRef = useRef<TextInputInstance>(null);

  useEffect(() => {
    let active = true;
    api
      .health()
      .then((data) => {
        if (active) {
          setHealth(data);
          setHealthFailed(false);
        }
      })
      .catch(() => {
        if (active) {
          setHealthFailed(true);
        }
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(
    () => () => {
      if (copyTimer.current !== null) {
        clearTimeout(copyTimer.current);
      }
    },
    [],
  );

  function chooseDirection(next: TranslationDirection): void {
    if (next === direction) {
      return;
    }
    setDirection(next);
    setTranslated(null);
    setTranslateError(null);
    setCopyFeedback((current) => (current?.target === 'translation' ? null : current));
    if (text === '' || ALL_SAMPLE_TEXTS.includes(text)) {
      setText(SAMPLES_BY_DIRECTION[next][0].text);
    }
  }

  function handleTextChange(value: string): void {
    setText(value);
    if (translateError) {
      setTranslateError(null);
    }
  }

  function clearTranslator(): void {
    setText('');
    setTranslated(null);
    setTranslateError(null);
    setCopyFeedback((current) => (current?.target === 'translation' ? null : current));
    translateInputRef.current?.focus();
  }

  function handlePromptChange(value: string): void {
    setPrompt(value);
    if (aiError) {
      setAiError(null);
    }
  }

  function clearAi(): void {
    setPrompt('');
    setAiResult(null);
    setAiError(null);
    setCopyFeedback((current) => (current?.target === 'ai' ? null : current));
    aiPromptRef.current?.focus();
  }

  async function handleTranslate(): Promise<void> {
    if (translating) {
      return;
    }
    if (!text.trim()) {
      setTranslateError('Введите текст для перевода.');
      setTranslated(null);
      translateInputRef.current?.focus();
      return;
    }

    setTranslating(true);
    setTranslateError(null);
    setCopyFeedback((current) => (current?.target === 'translation' ? null : current));
    try {
      const response =
        direction === 'to_salty' ? await api.translate(text) : await api.decode(text);
      setTranslated(response.translated);
    } catch (error) {
      setTranslated(null);
      setTranslateError(errorMessage(error));
    } finally {
      setTranslating(false);
    }
  }

  async function handleGenerateAi(): Promise<void> {
    const cleanedPrompt = prompt.trim();
    if (aiLoading) {
      return;
    }
    if (!cleanedPrompt) {
      setAiError('Напишите, о чём придумать солёную фразу.');
      aiPromptRef.current?.focus();
      return;
    }

    setAiLoading(true);
    setAiError(null);
    setCopyFeedback((current) => (current?.target === 'ai' ? null : current));
    try {
      const response = await api.generateAi({ prompt: cleanedPrompt });
      setAiResult(response);
    } catch (error) {
      setAiResult(null);
      setAiError(errorMessage(error));
    } finally {
      setAiLoading(false);
    }
  }

  async function handleCopy(target: CopyTarget, value: string): Promise<void> {
    let ok = false;
    try {
      ok = (await Clipboard.setStringAsync(value)) !== false;
    } catch {
      ok = false;
    }
    if (copyTimer.current !== null) {
      clearTimeout(copyTimer.current);
    }
    setCopyFeedback({ target, ok });
    copyTimer.current = setTimeout(() => {
      setCopyFeedback(null);
      copyTimer.current = null;
    }, 2200);
  }

  const samples = SAMPLES_BY_DIRECTION[direction];
  const translationCopied = copyFeedback?.target === 'translation' && copyFeedback.ok;
  const aiCopied = copyFeedback?.target === 'ai' && copyFeedback.ok;
  const translationCopyFailed =
    copyFeedback?.target === 'translation' && copyFeedback.ok === false;
  const aiCopyFailed = copyFeedback?.target === 'ai' && copyFeedback.ok === false;

  let statusLabel = 'Проверяем API…';
  let statusOk = true;
  if (healthFailed) {
    statusLabel = 'API недоступен';
    statusOk = false;
  } else if (health) {
    statusLabel = `API онлайн · AI: ${health.ai.provider}${health.ai.is_mock ? ' (mock)' : ''}`;
    statusOk = health.status === 'ok';
  }

  const translatorClearDisabled = !text && translated === null && !translateError;
  const aiClearDisabled = !prompt && aiResult === null && !aiError;

  return (
    <SafeAreaProvider>
      <SafeAreaView style={styles.safe} edges={['top', 'left', 'right']}>
        <StatusBar style="dark" />
        <KeyboardAvoidingView
          style={styles.flex}
          behavior={Platform.OS === 'ios' ? 'padding' : undefined}
        >
          <ScrollView
            contentContainerStyle={styles.content}
            keyboardShouldPersistTaps="handled"
            showsVerticalScrollIndicator={false}
          >
            <View style={styles.header}>
              <View style={styles.brandRow}>
                <View style={styles.brandMark}>
                  <Text style={styles.brandEmoji}>🧂</Text>
                </View>
                <View>
                  <Text style={styles.eyebrow}>DAY32 · M4</Text>
                  <Text style={styles.title}>SaltTalk</Text>
                </View>
              </View>
              <View style={styles.statusRow}>
                <View style={[styles.statusDot, !statusOk && styles.statusDotWarn]} />
                <Text style={styles.statusText}>{statusLabel}</Text>
              </View>
            </View>

            <View style={styles.hero}>
              <Text style={styles.kicker}>ПЕРЕВОДЧИК С ОБЫЧНОГО НА СОЛЁНЫЙ</Text>
              <Text style={styles.headline}>Добавь щепотку соли в каждую гласную.</Text>
              <Text style={styles.heroText}>
                После каждой гласной — «с» и та же гласная. Согласные, пробелы, знаки, цифры и
                эмодзи остаются на месте.{' '}
                <Text style={styles.heroCode}>мама → масамаса</Text>
              </Text>
            </View>

            <View style={styles.card}>
              <View style={styles.cardAccent} />
              <View style={styles.cardHeader}>
                <View>
                  <Text style={styles.cardIndex}>01</Text>
                  <Text style={styles.cardTitle}>Переводчик</Text>
                </View>
                <View style={styles.badge}>
                  <Text style={styles.badgeText}>без AI · точно</Text>
                </View>
              </View>

              <View style={styles.segmented}>
                {DIRECTIONS.map((item) => {
                  const active = direction === item.value;
                  return (
                    <Pressable
                      key={item.value}
                      accessibilityRole="button"
                      accessibilityState={{ selected: active }}
                      onPress={() => chooseDirection(item.value)}
                      style={({ pressed }) => [
                        styles.toggleButton,
                        active && styles.toggleButtonActive,
                        pressed && !active && styles.toggleButtonPressed,
                      ]}
                    >
                      <Text style={[styles.toggleText, active && styles.toggleTextActive]}>
                        {item.label}
                      </Text>
                    </Pressable>
                  );
                })}
              </View>

              <View style={styles.fieldHead}>
                <Text style={styles.fieldLabel}>
                  {direction === 'to_salty' ? 'ОБЫЧНЫЙ ТЕКСТ' : 'СОЛЁНЫЙ ТЕКСТ'}
                </Text>
                <View style={styles.fieldTools}>
                  <Text style={styles.charCount}>
                    {text.length} / {MAX_TEXT_LENGTH.toLocaleString('ru-RU')}
                  </Text>
                  <Pressable
                    accessibilityRole="button"
                    accessibilityState={{ disabled: translatorClearDisabled }}
                    disabled={translatorClearDisabled}
                    hitSlop={8}
                    onPress={clearTranslator}
                    style={({ pressed }) => [
                      styles.clearButton,
                      translatorClearDisabled && styles.clearButtonDisabled,
                      pressed && styles.clearButtonPressed,
                    ]}
                  >
                    <Text style={styles.clearButtonText}>Очистить</Text>
                  </Pressable>
                </View>
              </View>

              <TextInput
                ref={translateInputRef}
                style={styles.textarea}
                value={text}
                onChangeText={handleTextChange}
                multiline
                maxLength={MAX_TEXT_LENGTH}
                placeholder={
                  direction === 'to_salty'
                    ? 'Например: Мама мыла раму!'
                    : 'Например: Масамаса мысыласа расамусу!'
                }
                placeholderTextColor="#8fa0a3"
                autoCapitalize="none"
                autoCorrect={false}
                textAlignVertical="top"
              />

              <View style={styles.samples}>
                <Text style={styles.samplesLabel}>Примеры:</Text>
                {samples.map((sample) => (
                  <Pressable
                    key={sample.label}
                    accessibilityRole="button"
                    onPress={() => {
                      setText(sample.text);
                      setTranslated(null);
                      setTranslateError(null);
                      setCopyFeedback((current) =>
                        current?.target === 'translation' ? null : current,
                      );
                    }}
                    style={({ pressed }) => [styles.chip, pressed && styles.chipPressed]}
                  >
                    <Text style={styles.chipText}>{sample.label}</Text>
                  </Pressable>
                ))}
              </View>

              <Pressable
                accessibilityRole="button"
                accessibilityState={{ disabled: translating, busy: translating }}
                onPress={handleTranslate}
                disabled={translating}
                style={({ pressed }) => [
                  styles.primaryButton,
                  pressed && styles.pressed,
                  translating && styles.disabled,
                ]}
              >
                <View style={styles.buttonLabelRow}>
                  {translating ? <ActivityIndicator size="small" color="#ffffff" /> : null}
                  <Text style={styles.primaryButtonText}>
                    {translating
                      ? 'Переводим…'
                      : direction === 'to_salty'
                        ? 'Посолить текст'
                        : 'Вернуть обычный вид'}
                  </Text>
                </View>
                {!translating ? <Text style={styles.primaryButtonIcon}>→</Text> : null}
              </Pressable>

              {translateError ? <Text style={styles.errorBox}>{translateError}</Text> : null}

              <View style={styles.resultPanel}>
                <View style={styles.resultHead}>
                  <Text style={styles.resultLabel}>РЕЗУЛЬТАТ</Text>
                  <View style={styles.resultHeadRight}>
                    <Text style={styles.resultTag}>
                      {direction === 'to_salty' ? 'обычный → солёный' : 'солёный → обычный'}
                    </Text>
                    <Pressable
                      accessibilityRole="button"
                      accessibilityLabel="Копировать результат"
                      accessibilityState={{ disabled: translated === null }}
                      disabled={translated === null}
                      onPress={() => {
                        if (translated !== null) {
                          void handleCopy('translation', translated);
                        }
                      }}
                      style={({ pressed }) => [
                        styles.copyButton,
                        translated === null && styles.copyButtonDisabled,
                        translationCopied && styles.copyButtonCopied,
                        pressed && translated !== null && styles.copyButtonPressed,
                      ]}
                    >
                      <Text
                        style={[
                          styles.copyButtonText,
                          translationCopied && styles.copyButtonTextCopied,
                        ]}
                      >
                        {translationCopied ? '✓ Скопировано' : 'Копировать'}
                      </Text>
                    </Pressable>
                  </View>
                </View>
                <Text
                  selectable
                  style={[styles.resultValue, translated === null && styles.resultPlaceholder]}
                >
                  {translated ?? 'Здесь появится перевод…'}
                </Text>
                {translationCopyFailed ? (
                  <Text style={styles.copyError}>
                    Не удалось скопировать текст. Выделите его и скопируйте вручную.
                  </Text>
                ) : null}
              </View>
            </View>

            <View style={[styles.card, styles.aiCard]}>
              <View style={[styles.cardAccent, styles.aiAccent]} />
              <View style={styles.cardHeader}>
                <View>
                  <Text style={[styles.cardIndex, styles.aiCardIndex]}>02</Text>
                  <Text style={styles.cardTitle}>AI-помощник</Text>
                </View>
                <View style={[styles.badge, styles.aiBadge]}>
                  <Text style={[styles.badgeText, styles.aiBadgeText]}>через backend</Text>
                </View>
              </View>

              <Text style={styles.cardNote}>
                Придумает забавную фразу по теме, объяснит смысл и покажет перевод на солёный
                язык. В AI уходит только текст этого запроса — через backend SaltTalk.
              </Text>

              <View style={styles.fieldHead}>
                <Text style={styles.fieldLabel}>О ЧЁМ ПРИДУМАТЬ ФРАЗУ?</Text>
                <View style={styles.fieldTools}>
                  <Text style={styles.charCount}>
                    {prompt.length} / {MAX_PROMPT_LENGTH.toLocaleString('ru-RU')}
                  </Text>
                  <Pressable
                    accessibilityRole="button"
                    accessibilityState={{ disabled: aiClearDisabled }}
                    disabled={aiClearDisabled}
                    hitSlop={8}
                    onPress={clearAi}
                    style={({ pressed }) => [
                      styles.clearButton,
                      aiClearDisabled && styles.clearButtonDisabled,
                      pressed && styles.clearButtonPressed,
                    ]}
                  >
                    <Text style={[styles.clearButtonText, styles.aiClearButtonText]}>
                      Очистить
                    </Text>
                  </Pressable>
                </View>
              </View>

              <TextInput
                ref={aiPromptRef}
                style={[styles.textarea, styles.aiTextarea]}
                value={prompt}
                onChangeText={handlePromptChange}
                multiline
                maxLength={MAX_PROMPT_LENGTH}
                placeholder="Например: придумай фразу про кота и море"
                placeholderTextColor="#8fa0a3"
                textAlignVertical="top"
              />

              <View style={styles.samples}>
                {AI_SAMPLES.map((sample) => (
                  <Pressable
                    key={sample}
                    accessibilityRole="button"
                    onPress={() => {
                      setPrompt(sample);
                      setAiError(null);
                    }}
                    style={({ pressed }) => [
                      styles.chip,
                      styles.aiChip,
                      pressed && styles.chipPressed,
                    ]}
                  >
                    <Text style={[styles.chipText, styles.aiChipText]}>{sample}</Text>
                  </Pressable>
                ))}
              </View>

              <Pressable
                accessibilityRole="button"
                accessibilityState={{ disabled: aiLoading, busy: aiLoading }}
                onPress={handleGenerateAi}
                disabled={aiLoading}
                style={({ pressed }) => [
                  styles.primaryButton,
                  styles.aiButton,
                  pressed && styles.pressed,
                  aiLoading && styles.disabled,
                ]}
              >
                <View style={styles.buttonLabelRow}>
                  {aiLoading ? <ActivityIndicator size="small" color="#12313b" /> : null}
                  <Text style={[styles.primaryButtonText, styles.aiButtonText]}>
                    {aiLoading ? 'Придумываем…' : 'Позвать AI-помощника'}
                  </Text>
                </View>
                {!aiLoading ? <Text style={styles.primaryButtonIcon}>✨</Text> : null}
              </Pressable>

              {aiError ? <Text style={styles.errorBox}>{aiError}</Text> : null}

              {aiResult ? (
                <View style={styles.aiResult}>
                  <View style={styles.aiResultTop}>
                    <View
                      style={[
                        styles.providerBadge,
                        aiResult.is_mock ? styles.providerMock : styles.providerReal,
                      ]}
                    >
                      <Text
                        style={[
                          styles.providerText,
                          aiResult.is_mock ? styles.providerMockText : styles.providerRealText,
                        ]}
                      >
                        {aiResult.is_mock
                          ? 'MOCK · без вызова AI-модели'
                          : `AI · ${aiResult.provider} / ${aiResult.model}`}
                      </Text>
                    </View>
                    <Pressable
                      accessibilityRole="button"
                      accessibilityLabel="Копировать солёную фразу"
                      onPress={() => {
                        void handleCopy('ai', aiResult.salty_phrase);
                      }}
                      style={({ pressed }) => [
                        styles.copyButton,
                        styles.copyButtonAi,
                        aiCopied && styles.copyButtonCopied,
                        pressed && styles.copyButtonPressed,
                      ]}
                    >
                      <Text
                        style={[
                          styles.copyButtonText,
                          styles.copyButtonAiText,
                          aiCopied && styles.copyButtonTextCopied,
                        ]}
                      >
                        {aiCopied ? '✓ Скопировано' : 'Копировать фразу'}
                      </Text>
                    </Pressable>
                  </View>

                  <View style={styles.providerMeta}>
                    <Text style={styles.providerMetaItem}>provider: {aiResult.provider}</Text>
                    <Text style={styles.providerMetaItem}>
                      is_mock: {aiResult.is_mock ? 'true' : 'false'}
                    </Text>
                    <Text style={styles.providerMetaItem}>model: {aiResult.model}</Text>
                  </View>

                  <View>
                    <Text style={styles.aiPhraseLabel}>НА СОЛЁНОМ ЯЗЫКЕ</Text>
                    <Text selectable style={styles.aiPhrase}>
                      {aiResult.salty_phrase}
                    </Text>
                  </View>

                  <View style={styles.detailBox}>
                    <Text style={styles.detailLabel}>ОБЫЧНАЯ ФРАЗА</Text>
                    <Text selectable style={styles.detailText}>
                      {aiResult.plain_phrase}
                    </Text>
                  </View>

                  <View style={styles.detailBox}>
                    <Text style={styles.detailLabel}>СМЫСЛ</Text>
                    <Text selectable style={styles.detailText}>
                      {aiResult.explanation}
                    </Text>
                  </View>

                  {aiResult.notice ? (
                    <Text style={styles.mockNotice}>{aiResult.notice}</Text>
                  ) : null}

                  {aiCopyFailed ? (
                    <Text style={styles.copyError}>
                      Не удалось скопировать фразу. Выделите её и скопируйте вручную.
                    </Text>
                  ) : null}
                </View>
              ) : null}
            </View>

            <AgentPanel />

            <Text style={styles.footer}>
              SaltTalk · Day32 · M4 · Детерминированный перевод работает без AI · ключи
              моделей — только на backend
            </Text>
          </ScrollView>
        </KeyboardAvoidingView>
      </SafeAreaView>
    </SafeAreaProvider>
  );
}

const styles = StyleSheet.create({
  safe: {
    flex: 1,
    backgroundColor: '#f4eedf',
  },
  flex: {
    flex: 1,
  },
  content: {
    width: '100%',
    maxWidth: 720,
    alignSelf: 'center',
    paddingHorizontal: 18,
    paddingTop: 14,
    paddingBottom: 40,
  },
  header: {
    gap: 12,
    marginBottom: 24,
  },
  brandRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
  },
  brandMark: {
    width: 48,
    height: 48,
    borderRadius: 16,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: '#ffe9bd',
    borderWidth: 1,
    borderColor: '#ffffff',
  },
  brandEmoji: {
    fontSize: 25,
  },
  eyebrow: {
    fontSize: 10,
    fontWeight: '800',
    letterSpacing: 1.4,
    color: '#b5482d',
    marginBottom: 2,
  },
  title: {
    fontSize: 24,
    fontWeight: '800',
    letterSpacing: -0.6,
    color: '#12313b',
  },
  statusRow: {
    alignSelf: 'flex-start',
    flexDirection: 'row',
    alignItems: 'center',
    gap: 7,
    paddingHorizontal: 12,
    paddingVertical: 7,
    borderRadius: 999,
    backgroundColor: 'rgba(255,253,248,0.82)',
    borderWidth: 1,
    borderColor: '#ffffff',
  },
  statusDot: {
    width: 8,
    height: 8,
    borderRadius: 4,
    backgroundColor: '#23a07c',
  },
  statusDotWarn: {
    backgroundColor: '#d99a1f',
  },
  statusText: {
    fontSize: 12,
    fontWeight: '700',
    color: '#12313b',
  },
  hero: {
    marginBottom: 22,
  },
  kicker: {
    fontSize: 11,
    fontWeight: '800',
    letterSpacing: 1.1,
    color: '#0a5d61',
    marginBottom: 9,
  },
  headline: {
    fontSize: 34,
    lineHeight: 37,
    fontWeight: '800',
    letterSpacing: -1.3,
    color: '#12313b',
    marginBottom: 12,
  },
  heroText: {
    fontSize: 15,
    lineHeight: 23,
    color: '#39545c',
  },
  heroCode: {
    fontWeight: '800',
    color: '#0a5d61',
  },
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
  aiCard: {
    marginBottom: 22,
  },
  cardAccent: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    height: 5,
    backgroundColor: '#0e7c7b',
  },
  aiAccent: {
    backgroundColor: '#ff8b62',
  },
  cardHeader: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'flex-start',
    gap: 10,
    marginBottom: 18,
  },
  cardIndex: {
    fontSize: 10,
    fontWeight: '800',
    letterSpacing: 1.5,
    color: '#0e7c7b',
    marginBottom: 4,
  },
  aiCardIndex: {
    color: '#b5482d',
  },
  cardTitle: {
    fontSize: 23,
    fontWeight: '800',
    letterSpacing: -0.6,
    color: '#12313b',
  },
  badge: {
    paddingHorizontal: 10,
    paddingVertical: 6,
    borderRadius: 999,
    backgroundColor: '#e8f5f1',
    borderWidth: 1,
    borderColor: '#c5e7dd',
  },
  aiBadge: {
    backgroundColor: '#fff1e9',
    borderColor: '#f6d1c1',
  },
  badgeText: {
    fontSize: 9.5,
    fontWeight: '800',
    letterSpacing: 0.4,
    color: '#0b6659',
    textTransform: 'uppercase',
  },
  aiBadgeText: {
    color: '#a64026',
  },
  segmented: {
    flexDirection: 'row',
    gap: 4,
    padding: 5,
    borderRadius: 16,
    backgroundColor: '#edf1ea',
    marginBottom: 18,
  },
  toggleButton: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    paddingVertical: 10,
    paddingHorizontal: 6,
    borderRadius: 12,
  },
  toggleButtonActive: {
    backgroundColor: '#12313b',
  },
  toggleButtonPressed: {
    backgroundColor: 'rgba(18,49,59,0.07)',
  },
  toggleText: {
    fontSize: 12.5,
    lineHeight: 16,
    fontWeight: '700',
    textAlign: 'center',
    color: '#5d7379',
  },
  toggleTextActive: {
    color: '#fffdf8',
  },
  fieldHead: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    flexWrap: 'wrap',
    gap: 6,
    marginBottom: 7,
  },
  fieldTools: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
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
    fontVariant: ['tabular-nums'],
  },
  clearButton: {
    paddingHorizontal: 7,
    paddingVertical: 4,
    borderRadius: 8,
  },
  clearButtonPressed: {
    backgroundColor: 'rgba(14,124,123,0.09)',
  },
  clearButtonDisabled: {
    opacity: 0.38,
  },
  clearButtonText: {
    fontSize: 12,
    fontWeight: '700',
    color: '#0a5d61',
  },
  aiClearButtonText: {
    color: '#a64026',
  },
  textarea: {
    minHeight: 148,
    borderWidth: 1.5,
    borderColor: 'rgba(18,49,59,0.12)',
    borderRadius: 16,
    paddingHorizontal: 14,
    paddingVertical: 12,
    fontSize: 16,
    lineHeight: 23,
    color: '#12313b',
    backgroundColor: '#fffefb',
    textAlignVertical: 'top',
  },
  aiTextarea: {
    minHeight: 96,
  },
  samples: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    gap: 7,
    marginTop: 11,
    marginBottom: 16,
  },
  samplesLabel: {
    fontSize: 12,
    color: '#5d7379',
  },
  chip: {
    paddingHorizontal: 11,
    paddingVertical: 6,
    borderRadius: 999,
    borderWidth: 1,
    borderColor: 'rgba(18,49,59,0.12)',
    backgroundColor: '#ffffff',
  },
  chipPressed: {
    backgroundColor: '#eef6f3',
  },
  chipText: {
    fontSize: 12.5,
    fontWeight: '700',
    color: '#0a5d61',
  },
  aiChip: {
    maxWidth: '100%',
  },
  aiChipText: {
    color: '#91402a',
  },
  primaryButton: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 10,
    paddingHorizontal: 17,
    paddingVertical: 14,
    borderRadius: 16,
    backgroundColor: '#0a5d61',
  },
  aiButton: {
    backgroundColor: '#ffd166',
  },
  buttonLabelRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 9,
    flexShrink: 1,
  },
  primaryButtonText: {
    flexShrink: 1,
    fontSize: 15.5,
    fontWeight: '800',
    color: '#ffffff',
  },
  aiButtonText: {
    color: '#12313b',
  },
  primaryButtonIcon: {
    fontSize: 18,
    lineHeight: 20,
    color: '#ffffff',
  },
  pressed: {
    opacity: 0.86,
  },
  disabled: {
    opacity: 0.65,
  },
  errorBox: {
    marginTop: 13,
    paddingHorizontal: 13,
    paddingVertical: 10,
    borderRadius: 13,
    backgroundColor: '#fff0ec',
    borderWidth: 1,
    borderColor: 'rgba(201,72,45,0.25)',
    color: '#93301b',
    fontSize: 13.5,
    lineHeight: 19,
    overflow: 'hidden',
  },
  resultPanel: {
    marginTop: 18,
    paddingHorizontal: 16,
    paddingVertical: 14,
    minHeight: 126,
    borderRadius: 19,
    backgroundColor: '#ecf8f5',
    borderWidth: 1,
    borderColor: 'rgba(14,124,123,0.18)',
  },
  resultHead: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    flexWrap: 'wrap',
    gap: 8,
  },
  resultHeadRight: {
    flexDirection: 'row',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: 6,
  },
  resultLabel: {
    fontSize: 10.5,
    fontWeight: '800',
    letterSpacing: 1.1,
    color: '#0a5d61',
  },
  resultTag: {
    fontSize: 10,
    fontWeight: '700',
    color: '#5d7379',
    paddingHorizontal: 8,
    paddingVertical: 4,
    borderRadius: 999,
    backgroundColor: 'rgba(255,255,255,0.75)',
    overflow: 'hidden',
  },
  copyButton: {
    paddingHorizontal: 9,
    paddingVertical: 5,
    borderRadius: 9,
    borderWidth: 1,
    borderColor: 'rgba(14,124,123,0.25)',
    backgroundColor: 'rgba(255,255,255,0.86)',
  },
  copyButtonDisabled: {
    opacity: 0.4,
  },
  copyButtonPressed: {
    backgroundColor: '#ffffff',
  },
  copyButtonCopied: {
    backgroundColor: '#dff5ea',
    borderColor: '#9ad8bd',
  },
  copyButtonText: {
    fontSize: 11,
    lineHeight: 15,
    fontWeight: '800',
    color: '#0a5d61',
  },
  copyButtonTextCopied: {
    color: '#0a6650',
  },
  copyButtonAi: {
    borderColor: 'rgba(255,123,90,0.3)',
  },
  copyButtonAiText: {
    color: '#91402a',
  },
  copyError: {
    marginTop: 10,
    paddingHorizontal: 11,
    paddingVertical: 8,
    borderRadius: 11,
    backgroundColor: '#fff0ec',
    borderWidth: 1,
    borderColor: 'rgba(201,72,45,0.25)',
    color: '#93301b',
    fontSize: 12.5,
    lineHeight: 18,
    overflow: 'hidden',
  },
  resultValue: {
    marginTop: 11,
    fontSize: 18,
    lineHeight: 26,
    fontWeight: '700',
    color: '#12313b',
  },
  resultPlaceholder: {
    fontWeight: '400',
    color: '#85999d',
  },
  cardNote: {
    marginBottom: 16,
    fontSize: 14,
    lineHeight: 21,
    color: '#5d7379',
  },
  aiResult: {
    gap: 11,
    marginTop: 18,
    paddingTop: 17,
    borderTopWidth: 1,
    borderTopColor: 'rgba(18,49,59,0.16)',
    borderStyle: 'dashed',
  },
  aiResultTop: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    flexWrap: 'wrap',
    gap: 8,
  },
  providerBadge: {
    alignSelf: 'flex-start',
    paddingHorizontal: 10,
    paddingVertical: 6,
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
    fontSize: 9.5,
    fontWeight: '800',
    letterSpacing: 0.5,
    textTransform: 'uppercase',
  },
  providerMockText: {
    color: '#754900',
  },
  providerRealText: {
    color: '#0a5d50',
  },
  providerMeta: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 6,
  },
  providerMetaItem: {
    paddingHorizontal: 8,
    paddingVertical: 4,
    borderRadius: 8,
    backgroundColor: 'rgba(18,49,59,0.045)',
    borderWidth: 1,
    borderColor: 'rgba(18,49,59,0.07)',
    color: '#53696f',
    fontSize: 10.5,
    lineHeight: 14,
    overflow: 'hidden',
  },
  aiPhraseLabel: {
    fontSize: 9.5,
    fontWeight: '800',
    letterSpacing: 0.9,
    color: '#8a5a12',
    marginBottom: 5,
    marginLeft: 2,
  },
  aiPhrase: {
    paddingHorizontal: 16,
    paddingVertical: 14,
    borderRadius: 17,
    backgroundColor: '#fff8e5',
    borderWidth: 1,
    borderColor: '#f1dca4',
    color: '#12313b',
    fontSize: 19,
    lineHeight: 27,
    fontWeight: '800',
  },
  detailBox: {
    paddingHorizontal: 13,
    paddingVertical: 10,
    borderRadius: 13,
    backgroundColor: 'rgba(18,49,59,0.04)',
  },
  detailLabel: {
    fontSize: 9.5,
    fontWeight: '800',
    letterSpacing: 0.9,
    color: '#5d7379',
    marginBottom: 4,
  },
  detailText: {
    fontSize: 14,
    lineHeight: 21,
    color: '#12313b',
  },
  mockNotice: {
    paddingHorizontal: 12,
    paddingVertical: 10,
    borderRadius: 12,
    backgroundColor: '#fff8e1',
    borderWidth: 1,
    borderColor: '#e5c77a',
    borderStyle: 'dashed',
    color: '#754900',
    fontSize: 12.5,
    lineHeight: 18,
    overflow: 'hidden',
  },
  footer: {
    textAlign: 'center',
    fontSize: 11.5,
    lineHeight: 17,
    color: '#5d7379',
  },
});
