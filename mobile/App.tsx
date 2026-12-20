import { useEffect, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Animated,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
  type ScrollViewInstance,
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
import { AcademyPanel } from './src/AcademyPanel';
import { AgentPanel } from './src/AgentPanel';
import { Mascot } from './src/Mascot';
import { colors, radii } from './src/theme';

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
  if (error instanceof Error) {
    const rawStatus = (error as unknown as { status?: unknown }).status;
    const status = typeof rawStatus === 'number' ? rawStatus : null;
    if (status === 503) {
      return 'Помощник временно недоступен. Попробуй чуть позже.';
    }
    if (status === 502) {
      return 'Не удалось получить ответ. Попробуй ещё раз.';
    }
    if (
      status === null &&
      /Не удалось подключиться|превысил таймаут|Failed to fetch|NetworkError/i.test(
        error.message,
      )
    ) {
      return 'Не удалось связаться с сервисом. Проверь соединение и попробуй ещё раз.';
    }
    if (error.message.trim()) {
      return error.message
        .replace(/^SaltTalk API:\s*/, '')
        .replace(/\s*\(HTTP \d+[^)]*\)\.?$/, '');
    }
  }
  return 'Не удалось выполнить запрос. Попробуй ещё раз.';
}

function translationExplanation(direction: TranslationDirection): string {
  return direction === 'to_salty'
    ? 'Смысл фразы сохранился: после каждой гласной появилась вставка «с» и та же гласная.'
    : 'Смысл фразы сохранился: вставки «с» и повтор гласной убраны, текст снова звучит обычно.';
}

export default function App() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthFailed, setHealthFailed] = useState(false);

  const [direction, setDirection] = useState<TranslationDirection>('to_salty');
  const [text, setText] = useState<string>('Мама мыла раму!');
  const [translated, setTranslated] = useState<string | null>(null);
  const [translatedSource, setTranslatedSource] = useState<string | null>(null);
  const [translatedDirection, setTranslatedDirection] =
    useState<TranslationDirection>('to_salty');
  const [resultVersion, setResultVersion] = useState(0);
  const [translateError, setTranslateError] = useState<string | null>(null);
  const [translating, setTranslating] = useState(false);

  const [prompt, setPrompt] = useState<string>('');
  const [aiResult, setAiResult] = useState<AiGenerateResponse | null>(null);
  const [aiResultVersion, setAiResultVersion] = useState(0);
  const [aiError, setAiError] = useState<string | null>(null);
  const [aiLoading, setAiLoading] = useState(false);
  const [aiComposerOpen, setAiComposerOpen] = useState(false);

  const [copyFeedback, setCopyFeedback] = useState<CopyFeedback | null>(null);
  const [agentY, setAgentY] = useState(0);
  const [academyY, setAcademyY] = useState(0);

  const copyTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const translateInputRef = useRef<TextInputInstance>(null);
  const aiPromptRef = useRef<TextInputInstance>(null);
  const scrollRef = useRef<ScrollViewInstance>(null);
  const resultScale = useRef(new Animated.Value(1)).current;
  const aiScale = useRef(new Animated.Value(1)).current;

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

  function animateScale(value: Animated.Value): void {
    value.setValue(0.96);
    Animated.spring(value, {
      toValue: 1,
      useNativeDriver: false,
      speed: 20,
      bounciness: 8,
    }).start();
  }

  function resetTranslationResult(): void {
    setTranslated(null);
    setTranslatedSource(null);
    setCopyFeedback((current) => (current?.target === 'translation' ? null : current));
  }

  function chooseDirection(next: TranslationDirection): void {
    if (next === direction) {
      return;
    }
    setDirection(next);
    resetTranslationResult();
    setTranslateError(null);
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
    resetTranslationResult();
    setTranslateError(null);
    translateInputRef.current?.focus();
  }

  function handlePromptChange(value: string): void {
    setPrompt(value);
    if (aiError) {
      setAiError(null);
    }
  }

  function toggleAiComposer(): void {
    if (!aiComposerOpen && !prompt.trim() && text.trim()) {
      setPrompt(text.trim());
    }
    setAiComposerOpen((open) => !open);
  }

  async function handleTranslate(): Promise<void> {
    if (translating) {
      return;
    }
    if (!text.trim()) {
      setTranslateError('Напиши фразу, которую нужно посолить.');
      resetTranslationResult();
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
      setTranslatedSource(text);
      setTranslatedDirection(direction);
      setResultVersion((value) => value + 1);
      animateScale(resultScale);
    } catch (error) {
      resetTranslationResult();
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
      setAiError('Напиши тему или фразу, которую стоит улучшить с AI.');
      aiPromptRef.current?.focus();
      return;
    }

    setAiLoading(true);
    setAiError(null);
    setCopyFeedback((current) => (current?.target === 'ai' ? null : current));
    try {
      const response = await api.generateAi({ prompt: cleanedPrompt });
      setAiResult(response);
      setAiResultVersion((value) => value + 1);
      animateScale(aiScale);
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

  let statusLabel = 'Подключаемся...';
  let statusOk = true;
  if (healthFailed) {
    statusLabel = 'Помощник временно недоступен';
    statusOk = false;
  } else if (health) {
    statusLabel = health.status === 'ok' ? 'Всё работает' : 'Помощник временно недоступен';
    statusOk = health.status === 'ok';
  }
  const showDevDiagnostics =
    process.env.NODE_ENV === 'development' &&
    process.env.EXPO_PUBLIC_DEV_DIAGNOSTICS === '1';

  const translatorClearDisabled = !text && translated === null && !translateError;
  const hasTranslation = translated !== null;
  const resultPhraseLabel =
    translatedDirection === 'to_salty' ? 'СОЛЁНАЯ ФРАЗА' : 'ОБЫЧНАЯ ФРАЗА';

  return (
    <SafeAreaProvider>
      <SafeAreaView style={styles.safe} edges={['top', 'left', 'right']}>
        <StatusBar style="dark" />
        <KeyboardAvoidingView
          style={styles.flex}
          behavior={Platform.OS === 'ios' ? 'padding' : undefined}
        >
          <ScrollView
            ref={scrollRef}
            contentContainerStyle={styles.content}
            keyboardShouldPersistTaps="handled"
            showsVerticalScrollIndicator={false}
          >
            <View style={styles.header}>
              <View style={styles.brandRow}>
                <View style={styles.brandMascot}>
                  <Mascot size={38} />
                </View>
                <View style={styles.brandCopy}>
                  <Text style={styles.title}>SaltTalk</Text>
                  <Text style={styles.brandSubtitle}>Секретная сеть</Text>
                </View>
              </View>

              <View style={styles.topNavConsole}>
                <View style={styles.consoleDotsRow}>
                  <View style={[styles.consoleDot, styles.consoleDotCoral]} />
                  <View style={[styles.consoleDot, styles.consoleDotYellow]} />
                  <View style={[styles.consoleDot, styles.consoleDotCyan]} />
                </View>
                <View style={styles.topNav}>
                  <Pressable
                    accessibilityRole="button"
                    accessibilityLabel="Перейти к переводчику"
                    onPress={() => scrollRef.current?.scrollTo({ y: 0, animated: true })}
                    style={({ pressed }) => [
                      styles.navChip,
                      styles.navChipTeal,
                      pressed && styles.pressed,
                    ]}
                  >
                    <Text style={styles.navIndex}>01</Text>
                    <Text style={styles.navChipTealText}>Переводчик</Text>
                  </Pressable>
                  <Pressable
                    accessibilityRole="button"
                    accessibilityLabel="Перейти к AI-помощнику"
                    onPress={() =>
                      scrollRef.current?.scrollTo({
                        y: Math.max(0, agentY - 12),
                        animated: true,
                      })
                    }
                    style={({ pressed }) => [
                      styles.navChip,
                      styles.navChipLavender,
                      pressed && styles.pressed,
                    ]}
                  >
                    <Text style={styles.navIndex}>02</Text>
                    <Text style={styles.navChipLavenderText}>AI-помощник</Text>
                  </Pressable>
                  <Pressable
                    accessibilityRole="button"
                    accessibilityLabel="Перейти к Академии"
                    onPress={() =>
                      scrollRef.current?.scrollTo({
                        y: Math.max(0, academyY - 12),
                        animated: true,
                      })
                    }
                    style={({ pressed }) => [
                      styles.navChip,
                      styles.navChipAcademy,
                      pressed && styles.pressed,
                    ]}
                  >
                    <Text style={styles.navIndex}>03</Text>
                    <Text style={styles.navChipAcademyText}>Академия</Text>
                  </Pressable>
                </View>
              </View>

              <View style={styles.statusRow}>
                <View style={[styles.statusDot, !statusOk && styles.statusDotWarn]} />
                <Text style={styles.statusText}>{statusLabel}</Text>
              </View>

              <View style={styles.hero}>
                <Text style={styles.kicker}>🛰 СЕКРЕТНАЯ СЕТЬ</Text>
                <Text style={styles.headline}>Привет, юный хакер! 👾</Text>
                <Text style={styles.heroLead}>Готов взломать скучные слова?</Text>
                <Text style={styles.heroText}>
                  После каждой гласной — «с» и та же гласная. Согласные, пробелы, знаки, цифры
                  и эмодзи остаются на месте.
                </Text>
                <View style={styles.heroHintRow}>
                  <Text style={styles.heroCode}>мама → масамаса</Text>
                  <Text style={styles.heroHintNote}>попробуй примеры ниже</Text>
                </View>
                <View style={styles.heroConsole}>
                  <Text style={styles.heroConsolePrompt}>
                    salt@lab:~$ <Text style={styles.heroConsoleCyan}>запустить взлом слов</Text>
                  </Text>
                  <Text style={styles.heroConsoleOutput}>&gt; Кот Анонимус на связи</Text>
                </View>
              </View>
            </View>

            <View onLayout={(event) => setAcademyY(event.nativeEvent.layout.y)}>
              <AcademyPanel />
            </View>

            <View style={styles.card}>
              <View style={[styles.cardAccent, styles.cardAccentTeal]} />
              <View style={styles.cardHeader}>
                <View style={styles.cardTitleGroup}>
                  <View style={[styles.stepBadge, styles.stepBadgeTeal]}>
                    <Text style={styles.stepBadgeTealText}>01</Text>
                  </View>
                  <View style={styles.cardTitleCopy}>
                    <Text style={styles.cardTitle}>Переводчик</Text>
                    <Text style={styles.cardSubtitle}>Посолить текст</Text>
                  </View>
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
                  {direction === 'to_salty' ? 'ОБЫЧНАЯ ФРАЗА' : 'СОЛЁНАЯ ФРАЗА'}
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
                placeholderTextColor="#8FA0AD"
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
                      resetTranslationResult();
                      setTranslateError(null);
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
                      ? 'Солим…'
                      : direction === 'to_salty'
                        ? 'Посолить текст'
                        : 'Вернуть обычный вид'}
                  </Text>
                </View>
                {!translating ? <Text style={styles.primaryButtonIcon}>→</Text> : null}
              </Pressable>

              {translateError ? <Text style={styles.errorBox}>{translateError}</Text> : null}

              <View
                style={[styles.resultPanel, hasTranslation && styles.resultPanelActive]}
              >
                <View style={styles.resultHead}>
                  <Text style={styles.resultTitle}>КАРТОЧКА РЕЗУЛЬТАТА</Text>
                  <View style={styles.resultActions}>
                    <Pressable
                      accessibilityRole="button"
                      accessibilityState={{ expanded: aiComposerOpen }}
                      onPress={toggleAiComposer}
                      style={({ pressed }) => [
                        styles.aiToggleButton,
                        aiComposerOpen && styles.aiToggleButtonOpen,
                        pressed && styles.aiToggleButtonPressed,
                      ]}
                    >
                      <Text style={styles.aiToggleText}>✨ Улучшить с AI</Text>
                    </Pressable>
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

                {!hasTranslation ? (
                  <View key={`empty-${direction}`} style={styles.resultEmpty}>
                    <Text style={styles.resultEmptyIcon}>{translating ? '⚡' : '🧂'}</Text>
                    <Text style={styles.resultEmptyText}>
                      {translating
                        ? 'Кот Анонимус шифрует буквы...'
                        : 'Пока пусто. Напиши фразу в поле выше и нажми «Посолить текст» — здесь появится солёная версия, оригинал и объяснение.'}
                    </Text>
                  </View>
                ) : (
                  <Animated.View
                    key={`result-${resultVersion}`}
                    style={[styles.resultContent, { transform: [{ scale: resultScale }] }]}
                  >
                    <View style={styles.resultMain}>
                      <Text style={styles.resultLabel}>{resultPhraseLabel}</Text>
                      <Text selectable style={styles.resultValue}>
                        {translated}
                      </Text>
                    </View>
                    <View style={styles.detailBox}>
                      <Text style={styles.detailLabel}>ОРИГИНАЛ</Text>
                      <Text selectable style={styles.detailText}>
                        {translatedSource}
                      </Text>
                    </View>
                    <View style={[styles.detailBox, styles.detailBoxExplained]}>
                      <Text style={[styles.detailLabel, styles.detailLabelExplained]}>
                        ОБЪЯСНЕНИЕ СМЫСЛА
                      </Text>
                      <Text style={styles.detailText}>
                        {translationExplanation(translatedDirection)}
                      </Text>
                    </View>
                  </Animated.View>
                )}

                {translationCopyFailed ? (
                  <Text style={styles.copyError}>
                    Не удалось скопировать текст. Выдели его и скопируй вручную.
                  </Text>
                ) : null}

                {aiComposerOpen ? (
                  <View style={styles.aiInlineForm}>
                    <View style={styles.aiInlineHead}>
                      <View style={styles.aiInlineHeadCopy}>
                        <Text style={styles.aiInlineTitle}>Улучшить с AI</Text>
                        <Text style={styles.aiInlineHint}>
                          AI-напарник предложит новый вариант фразы и объяснит смысл.
                        </Text>
                      </View>
                      <Text style={styles.charCount}>
                        {prompt.length} / {MAX_PROMPT_LENGTH.toLocaleString('ru-RU')}
                      </Text>
                    </View>
                    <TextInput
                      ref={aiPromptRef}
                      style={[styles.textarea, styles.aiTextarea]}
                      value={prompt}
                      onChangeText={handlePromptChange}
                      multiline
                      maxLength={MAX_PROMPT_LENGTH}
                      placeholder="Например: фраза про кота и море"
                      placeholderTextColor="#8FA0AD"
                      autoCapitalize="none"
                      autoCorrect={false}
                      textAlignVertical="top"
                    />
                    <Pressable
                      accessibilityRole="button"
                      accessibilityLabel="Улучшить с AI"
                      accessibilityState={{ disabled: aiLoading, busy: aiLoading }}
                      onPress={() => {
                        void handleGenerateAi();
                      }}
                      disabled={aiLoading}
                      style={({ pressed }) => [
                        styles.aiInlineSubmit,
                        pressed && styles.pressed,
                        aiLoading && styles.disabled,
                      ]}
                    >
                      <View style={styles.buttonLabelRow}>
                        {aiLoading ? (
                          <ActivityIndicator size="small" color={colors.ink} />
                        ) : null}
                        <Text style={styles.aiInlineSubmitText}>
                          {aiLoading ? 'Улучшаем…' : 'Улучшить с AI'}
                        </Text>
                      </View>
                    </Pressable>
                    {aiError ? (
                      <Text style={[styles.errorBox, styles.aiErrorBox]}>{aiError}</Text>
                    ) : null}
                  </View>
                ) : null}

                {aiResult ? (
                  <Animated.View
                    key={`ai-result-${aiResultVersion}`}
                    style={[styles.aiGenerated, { transform: [{ scale: aiScale }] }]}
                  >
                    <View style={styles.aiGeneratedHead}>
                      <View style={styles.aiGeneratedHeadCopy}>
                        <Text style={styles.aiGeneratedKicker}>AI-ВАРИАНТ</Text>
                        <Text style={styles.aiVariantChip}>от напарника</Text>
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

                    <View style={styles.resultMain}>
                      <Text style={styles.resultLabel}>НА СОЛЁНОМ ЯЗЫКЕ</Text>
                      <Text selectable style={styles.resultValue}>
                        {aiResult.salty_phrase}
                      </Text>
                    </View>

                    <View style={styles.detailBox}>
                      <Text style={styles.detailLabel}>ОРИГИНАЛ</Text>
                      <Text selectable style={styles.detailText}>
                        {aiResult.plain_phrase}
                      </Text>
                    </View>

                    <View style={[styles.detailBox, styles.detailBoxExplained]}>
                      <Text style={[styles.detailLabel, styles.detailLabelExplained]}>
                        ОБЪЯСНЕНИЕ СМЫСЛА
                      </Text>
                      <Text style={styles.detailText}>{aiResult.explanation}</Text>
                    </View>

                    {aiCopyFailed ? (
                      <Text style={styles.copyError}>
                        Не удалось скопировать фразу. Выдели её и скопируй вручную.
                      </Text>
                    ) : null}
                  </Animated.View>
                ) : null}
              </View>
            </View>

            <View onLayout={(event) => setAgentY(event.nativeEvent.layout.y)}>
              <AgentPanel />
            </View>

            <Text style={styles.footer}>
              🧂 SaltTalk · Секретная сеть{'\n'}Кот Анонимус на связи · экспериментируй
              со словами
            </Text>

            {showDevDiagnostics ? (
              <View style={styles.devDiagnostics}>
                <Text style={styles.devDiagnosticsTitle}>DEV DIAGNOSTICS</Text>
                <Text selectable style={styles.devDiagnosticsText}>
                  {JSON.stringify(health, null, 2)}
                </Text>
              </View>
            ) : null}
          </ScrollView>
        </KeyboardAvoidingView>
      </SafeAreaView>
    </SafeAreaProvider>
  );
}

const styles = StyleSheet.create({
  safe: {
    flex: 1,
    backgroundColor: colors.cream,
  },
  flex: {
    flex: 1,
  },
  content: {
    width: '100%',
    maxWidth: 720,
    alignSelf: 'center',
    paddingHorizontal: 16,
    paddingTop: 14,
    paddingBottom: 36,
  },
  pressed: {
    opacity: 0.88,
  },
  disabled: {
    opacity: 0.62,
  },

  header: {
    gap: 11,
    marginBottom: 20,
  },
  brandRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 11,
  },
  brandMascot: {
    width: 52,
    height: 56,
    borderRadius: 16,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: '#FFE6A3',
    borderWidth: 2,
    borderColor: colors.white,
  },
  brandCopy: {
    flexShrink: 1,
  },
  brandSubtitle: {
    fontSize: 10.5,
    fontWeight: '800',
    letterSpacing: 0.4,
    color: colors.tealDark,
    marginTop: 1,
  },
  title: {
    fontSize: 26,
    fontWeight: '900',
    letterSpacing: -0.6,
    color: colors.ink,
  },
  topNavConsole: {
    backgroundColor: colors.navy,
    borderRadius: 16,
    borderWidth: 1.5,
    borderColor: 'rgba(50,199,230,0.24)',
    padding: 8,
    gap: 7,
  },
  consoleDotsRow: {
    flexDirection: 'row',
    gap: 4,
    paddingHorizontal: 3,
  },
  consoleDot: {
    width: 6,
    height: 6,
    borderRadius: 2,
  },
  consoleDotCoral: {
    backgroundColor: colors.coral,
  },
  consoleDotYellow: {
    backgroundColor: colors.yellow,
  },
  consoleDotCyan: {
    backgroundColor: colors.cyan,
  },
  topNav: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 8,
  },
  navChip: {
    flex: 1,
    minWidth: 130,
    minHeight: 44,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 7,
    paddingHorizontal: 11,
    paddingVertical: 10,
    borderRadius: radii.pill,
    borderWidth: 1.5,
  },
  navChipTeal: {
    backgroundColor: 'rgba(50,199,230,0.14)',
    borderColor: 'rgba(50,199,230,0.55)',
  },
  navChipLavender: {
    backgroundColor: 'rgba(155,140,255,0.16)',
    borderColor: 'rgba(155,140,255,0.55)',
  },
  navChipAcademy: {
    backgroundColor: 'rgba(163,230,53,0.14)',
    borderColor: 'rgba(163,230,53,0.55)',
  },
  navIndex: {
    fontSize: 10,
    fontWeight: '900',
    color: colors.ink,
    backgroundColor: colors.paper,
    borderRadius: 6,
    paddingHorizontal: 5,
    paddingVertical: 2,
    overflow: 'hidden',
  },
  navChipTealText: {
    fontSize: 12.5,
    fontWeight: '800',
    color: '#D6FAFF',
  },
  navChipLavenderText: {
    fontSize: 12.5,
    fontWeight: '800',
    color: '#E2DEFF',
  },
  navChipAcademyText: {
    fontSize: 12.5,
    fontWeight: '800',
    color: '#EAFFB0',
  },
  statusRow: {
    alignSelf: 'flex-start',
    flexDirection: 'row',
    alignItems: 'center',
    gap: 7,
    paddingHorizontal: 11,
    paddingVertical: 7,
    borderRadius: radii.pill,
    backgroundColor: 'rgba(255,253,247,0.88)',
    borderWidth: 1.5,
    borderColor: 'rgba(23,50,77,0.1)',
  },
  statusDot: {
    width: 8,
    height: 8,
    borderRadius: 3,
    backgroundColor: '#23A07C',
  },
  statusDotWarn: {
    backgroundColor: '#D99A1F',
  },
  statusText: {
    fontSize: 11.5,
    fontWeight: '800',
    color: colors.ink,
  },

  hero: {
    marginTop: 4,
    marginBottom: 18,
  },
  kicker: {
    alignSelf: 'flex-start',
    fontSize: 10,
    fontWeight: '900',
    letterSpacing: 0.9,
    color: '#7A5A00',
    backgroundColor: colors.yellowSoft,
    borderWidth: 1.5,
    borderColor: 'rgba(255,212,59,0.62)',
    borderRadius: radii.pill,
    paddingHorizontal: 10,
    paddingVertical: 5,
    marginBottom: 10,
    overflow: 'hidden',
  },
  headline: {
    fontSize: 29,
    lineHeight: 32,
    fontWeight: '900',
    letterSpacing: -1,
    color: colors.ink,
    marginBottom: 5,
  },
  headlineAccent: {
    color: colors.tealDark,
  },
  heroLead: {
    fontSize: 16,
    lineHeight: 21,
    fontWeight: '800',
    color: colors.tealDark,
    marginBottom: 8,
  },
  heroText: {
    fontSize: 14.5,
    lineHeight: 21.5,
    color: colors.inkSoft,
  },
  heroHintRow: {
    marginTop: 11,
    flexDirection: 'row',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: 8,
  },
  heroCode: {
    fontSize: 12,
    fontWeight: '800',
    color: colors.tealDark,
    backgroundColor: colors.paper,
    borderWidth: 1.5,
    borderColor: 'rgba(15,155,142,0.24)',
    borderRadius: 10,
    paddingHorizontal: 10,
    paddingVertical: 5,
    overflow: 'hidden',
  },
  heroHintNote: {
    fontSize: 11.5,
    fontWeight: '700',
    color: colors.muted,
  },
  heroConsole: {
    marginTop: 10,
    paddingHorizontal: 12,
    paddingVertical: 9,
    borderRadius: 14,
    backgroundColor: colors.navy,
    borderWidth: 1.5,
    borderColor: 'rgba(50,199,230,0.24)',
    gap: 3,
  },
  heroConsolePrompt: {
    fontSize: 11,
    fontWeight: '800',
    color: colors.cyan,
  },
  heroConsoleCyan: {
    color: colors.yellow,
  },
  heroConsoleOutput: {
    fontSize: 10.5,
    fontWeight: '700',
    color: '#BFE9F2',
  },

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
  },
  cardAccentTeal: {
    backgroundColor: colors.teal,
  },
  cardHeader: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'flex-start',
    flexWrap: 'wrap',
    gap: 8,
    marginBottom: 14,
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
    borderWidth: 2,
  },
  stepBadgeTeal: {
    backgroundColor: colors.navy,
    borderColor: colors.navy,
  },
  stepBadgeTealText: {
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
  badge: {
    paddingHorizontal: 9,
    paddingVertical: 5,
    borderRadius: radii.pill,
    backgroundColor: colors.tealSoft,
    borderWidth: 1.5,
    borderColor: 'rgba(15,155,142,0.26)',
  },
  badgeText: {
    fontSize: 9,
    fontWeight: '900',
    letterSpacing: 0.4,
    color: colors.tealDark,
    textTransform: 'uppercase',
  },

  segmented: {
    flexDirection: 'row',
    gap: 4,
    padding: 4,
    borderRadius: 15,
    backgroundColor: '#EEF3F2',
    borderWidth: 1.5,
    borderColor: 'rgba(23,50,77,0.08)',
    marginBottom: 14,
  },
  toggleButton: {
    flex: 1,
    minHeight: 44,
    alignItems: 'center',
    justifyContent: 'center',
    paddingVertical: 12,
    paddingHorizontal: 6,
    borderRadius: 11,
  },
  toggleButtonActive: {
    backgroundColor: colors.tealDark,
  },
  toggleButtonPressed: {
    backgroundColor: 'rgba(23,50,77,0.07)',
  },
  toggleText: {
    fontSize: 12,
    lineHeight: 15,
    fontWeight: '800',
    textAlign: 'center',
    color: colors.muted,
  },
  toggleTextActive: {
    color: colors.white,
  },

  fieldHead: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    flexWrap: 'wrap',
    gap: 6,
    marginBottom: 6,
  },
  fieldTools: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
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
  clearButton: {
    minHeight: 44,
    minWidth: 44,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 10,
    paddingVertical: 8,
    borderRadius: 10,
  },
  clearButtonPressed: {
    backgroundColor: 'rgba(15,155,142,0.1)',
  },
  clearButtonDisabled: {
    opacity: 0.38,
  },
  clearButtonText: {
    fontSize: 11.5,
    fontWeight: '800',
    color: colors.tealDark,
  },

  textarea: {
    minHeight: 140,
    borderWidth: 1.5,
    borderColor: colors.line,
    borderRadius: 16,
    paddingHorizontal: 13,
    paddingVertical: 11,
    fontSize: 16,
    lineHeight: 22,
    color: colors.ink,
    backgroundColor: '#FFFEFB',
    textAlignVertical: 'top',
  },
  samples: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    gap: 7,
    marginTop: 10,
    marginBottom: 14,
  },
  samplesLabel: {
    fontSize: 11.5,
    fontWeight: '700',
    color: colors.muted,
  },
  chip: {
    minHeight: 44,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 14,
    paddingVertical: 10,
    borderRadius: radii.pill,
    borderWidth: 1.5,
    borderColor: colors.line,
    backgroundColor: colors.white,
  },
  chipPressed: {
    backgroundColor: colors.tealSoft,
  },
  chipText: {
    fontSize: 12,
    fontWeight: '800',
    color: colors.tealDark,
  },

  primaryButton: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 10,
    paddingHorizontal: 16,
    paddingVertical: 14,
    borderRadius: radii.control,
    backgroundColor: colors.tealDark,
  },
  buttonLabelRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    flexShrink: 1,
  },
  primaryButtonText: {
    flexShrink: 1,
    fontSize: 15,
    fontWeight: '900',
    color: colors.white,
  },
  primaryButtonIcon: {
    fontSize: 18,
    lineHeight: 20,
    fontWeight: '900',
    color: colors.white,
  },

  errorBox: {
    marginTop: 11,
    paddingHorizontal: 12,
    paddingVertical: 9,
    borderRadius: 12,
    backgroundColor: colors.coralSoft,
    borderWidth: 1.5,
    borderColor: 'rgba(201,72,45,0.24)',
    color: colors.danger,
    fontSize: 12.5,
    lineHeight: 18,
    overflow: 'hidden',
  },

  resultPanel: {
    marginTop: 15,
    padding: 12,
    borderRadius: radii.panel,
    backgroundColor: '#F0FBF6',
    borderWidth: 1.5,
    borderColor: 'rgba(15,155,142,0.22)',
  },
  resultPanelActive: {
    borderColor: 'rgba(15,155,142,0.36)',
  },
  resultHead: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    flexWrap: 'wrap',
    gap: 8,
  },
  resultTitle: {
    fontSize: 9.5,
    fontWeight: '900',
    letterSpacing: 0.9,
    color: colors.tealDark,
  },
  resultActions: {
    flexDirection: 'row',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: 6,
  },
  aiToggleButton: {
    minHeight: 44,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 12,
    paddingVertical: 10,
    borderRadius: radii.pill,
    borderWidth: 1.5,
    borderColor: 'rgba(255,122,89,0.35)',
    backgroundColor: colors.yellowSoft,
  },
  aiToggleButtonOpen: {
    backgroundColor: colors.white,
    borderColor: 'rgba(255,122,89,0.62)',
  },
  aiToggleButtonPressed: {
    opacity: 0.8,
  },
  aiToggleText: {
    fontSize: 11,
    fontWeight: '900',
    color: '#8A481F',
  },
  copyButton: {
    minHeight: 44,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 12,
    paddingVertical: 10,
    borderRadius: radii.pill,
    borderWidth: 1.5,
    borderColor: 'rgba(15,155,142,0.26)',
    backgroundColor: colors.white,
  },
  copyButtonDisabled: {
    opacity: 0.42,
  },
  copyButtonPressed: {
    backgroundColor: colors.tealSoft,
  },
  copyButtonCopied: {
    backgroundColor: '#D9F7E8',
    borderColor: '#7BD4AD',
  },
  copyButtonText: {
    fontSize: 11,
    lineHeight: 14,
    fontWeight: '900',
    color: colors.tealDark,
  },
  copyButtonTextCopied: {
    color: colors.success,
  },
  copyButtonAi: {
    borderColor: 'rgba(255,122,89,0.32)',
  },
  copyButtonAiText: {
    color: '#91402A',
  },
  copyError: {
    marginTop: 9,
    paddingHorizontal: 10,
    paddingVertical: 8,
    borderRadius: 11,
    backgroundColor: colors.coralSoft,
    borderWidth: 1.5,
    borderColor: 'rgba(201,72,45,0.24)',
    color: colors.danger,
    fontSize: 12,
    lineHeight: 17,
    overflow: 'hidden',
  },
  resultEmpty: {
    marginTop: 11,
    padding: 11,
    borderRadius: 13,
    borderWidth: 1.5,
    borderStyle: 'dashed',
    borderColor: 'rgba(15,155,142,0.28)',
    backgroundColor: 'rgba(255,255,255,0.6)',
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: 8,
  },
  resultEmptyIcon: {
    fontSize: 17,
    lineHeight: 21,
  },
  resultEmptyText: {
    flex: 1,
    fontSize: 12.5,
    lineHeight: 18,
    color: colors.muted,
  },
  resultContent: {
    gap: 9,
    marginTop: 11,
  },
  resultMain: {
    paddingHorizontal: 12,
    paddingVertical: 11,
    borderRadius: 14,
    backgroundColor: colors.yellowSoft,
    borderWidth: 1.5,
    borderColor: 'rgba(255,212,59,0.58)',
  },
  resultLabel: {
    fontSize: 9.5,
    fontWeight: '900',
    letterSpacing: 0.8,
    color: '#806016',
    marginBottom: 4,
  },
  resultValue: {
    fontSize: 17,
    lineHeight: 24,
    fontWeight: '800',
    color: colors.ink,
  },
  detailBox: {
    paddingHorizontal: 12,
    paddingVertical: 10,
    borderRadius: 13,
    backgroundColor: 'rgba(23,50,77,0.04)',
    borderWidth: 1,
    borderColor: 'rgba(23,50,77,0.06)',
  },
  detailBoxExplained: {
    backgroundColor: colors.skySoft,
    borderColor: 'rgba(86,184,230,0.3)',
  },
  detailLabel: {
    fontSize: 9.5,
    fontWeight: '900',
    letterSpacing: 0.8,
    color: colors.inkSoft,
    marginBottom: 3,
  },
  detailLabelExplained: {
    color: '#216F96',
  },
  detailText: {
    fontSize: 13.5,
    lineHeight: 20,
    color: colors.inkSoft,
  },

  aiInlineForm: {
    marginTop: 11,
    padding: 11,
    borderRadius: 15,
    backgroundColor: '#FFF8E9',
    borderWidth: 1.5,
    borderColor: 'rgba(255,122,89,0.24)',
  },
  aiInlineHead: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    justifyContent: 'space-between',
    gap: 8,
    marginBottom: 9,
  },
  aiInlineHeadCopy: {
    flex: 1,
  },
  aiInlineTitle: {
    fontSize: 13,
    fontWeight: '900',
    color: '#8A481F',
    marginBottom: 2,
  },
  aiInlineHint: {
    fontSize: 11.5,
    lineHeight: 17,
    color: colors.muted,
  },
  aiTextarea: {
    minHeight: 80,
    borderRadius: 13,
    fontSize: 14.5,
  },
  aiInlineSubmit: {
    alignSelf: 'flex-start',
    flexDirection: 'row',
    alignItems: 'center',
    marginTop: 9,
    paddingHorizontal: 14,
    paddingVertical: 10,
    borderRadius: 13,
    backgroundColor: colors.yellow,
  },
  aiInlineSubmitText: {
    fontSize: 13,
    fontWeight: '900',
    color: colors.ink,
  },
  aiErrorBox: {
    marginTop: 8,
  },
  aiGenerated: {
    gap: 9,
    marginTop: 11,
    paddingTop: 11,
    borderTopWidth: 1.5,
    borderTopColor: 'rgba(23,50,77,0.16)',
    borderStyle: 'dashed',
  },
  aiGeneratedHead: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    flexWrap: 'wrap',
    gap: 8,
  },
  aiGeneratedHeadCopy: {
    flexDirection: 'row',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: 6,
    flexShrink: 1,
  },
  aiGeneratedKicker: {
    fontSize: 9.5,
    fontWeight: '900',
    letterSpacing: 0.8,
    color: '#91402A',
  },
  aiVariantChip: {
    fontSize: 8.5,
    fontWeight: '900',
    color: '#91402A',
    backgroundColor: colors.yellowSoft,
    borderWidth: 1.5,
    borderColor: 'rgba(255,122,89,0.25)',
    borderRadius: radii.pill,
    paddingHorizontal: 7,
    paddingVertical: 4,
    overflow: 'hidden',
  },

  footer: {
    textAlign: 'center',
    fontSize: 11,
    lineHeight: 17,
    color: colors.muted,
    marginTop: 4,
  },
  devDiagnostics: {
    marginTop: 12,
    padding: 10,
    borderRadius: 12,
    backgroundColor: colors.navy,
    borderWidth: 1.5,
    borderColor: 'rgba(50,199,230,0.24)',
  },
  devDiagnosticsTitle: {
    fontSize: 9,
    fontWeight: '900',
    letterSpacing: 1,
    color: colors.cyan,
    marginBottom: 4,
  },
  devDiagnosticsText: {
    fontSize: 9,
    lineHeight: 13,
    color: '#D7F6FF',
    fontFamily: Platform.select({ ios: 'Menlo', android: 'monospace', default: 'monospace' }),
  },
});
