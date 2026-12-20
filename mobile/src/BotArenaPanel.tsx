import { useEffect, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import AsyncStorage from '@react-native-async-storage/async-storage';

import type {
  AcademyBotMatchResult,
  AcademyBotMatchState,
} from '@salttalk/contracts';

import { api } from './api';
import { Mascot } from './Mascot';

type ArenaDifficulty = 'easy' | 'normal' | 'hard';
type ArenaMode = 'word' | 'code' | 'sentence' | 'mixed';
type Screen = 'setup' | 'match' | 'result';

interface ModeInfo {
  id: ArenaMode;
  title: string;
  subtitle: string;
  description: string;
  icon: string;
}

const MODES: readonly ModeInfo[] = [
  {
    id: 'word',
    title: 'Word Hack',
    subtitle: 'Взлом слов',
    description: 'Переведи слово на солёный язык и выбери верный вариант.',
    icon: '⌨',
  },
  {
    id: 'code',
    title: 'Code Breaker',
    subtitle: 'Взлом шифра',
    description: 'Расшифруй солёное послание обычными русскими словами.',
    icon: '⌘',
  },
  {
    id: 'sentence',
    title: 'Sentence Hack',
    subtitle: 'Взлом предложений',
    description: 'Найди правильный солёный перевод целого предложения.',
    icon: '▤',
  },
  {
    id: 'mixed',
    title: 'Mixed',
    subtitle: 'Смешанный режим',
    description: 'Слова, шифры и предложения в одном испытании.',
    icon: '⚡',
  },
] as const;

const DIFFICULTIES: ReadonlyArray<{ id: ArenaDifficulty; label: string; hint: string }> = [
  { id: 'easy', label: 'Лёгкий · Easy', hint: 'Бот отвечает реже, базовый опыт' },
  { id: 'normal', label: 'Обычный · Normal', hint: 'Стандартный тренировочный бот' },
  { id: 'hard', label: 'Сложный · Hard', hint: 'Бот сильнее, выше XP и шансы на карточки' },
];

const MODE_LABEL: Record<ArenaMode, string> = {
  word: 'Word Hack',
  code: 'Code Breaker',
  sentence: 'Sentence Hack',
  mixed: 'Mixed',
};

const DIFF_LABEL: Record<ArenaDifficulty, string> = {
  easy: 'Easy',
  normal: 'Normal',
  hard: 'Hard',
};

const OPTION_LETTERS = ['A', 'B', 'C', 'D'] as const;

function errorText(error: unknown): string {
  if (error instanceof Error) {
    const status = (error as unknown as { status?: unknown }).status;
    if (status === 401) {
      return 'Доступ к профилю не подтверждён. Credentials отсутствуют или отозваны.';
    }
    if (typeof status === 'number' && status === 404) {
      return 'Матч не найден. Возможно, он уже завершён или принадлежит другому профилю.';
    }
    if (error.message.trim()) {
      return error.message
        .replace(/^SaltTalk API:\s*/, '')
        .replace(/\s*\(HTTP \d+[^)]*\)\.?$/, '');
    }
  }
  return 'Не удалось связаться с ареной. Проверь соединение и попробуй ещё раз.';
}

function isNotFound(error: unknown): boolean {
  return (
    typeof error === 'object' &&
    error !== null &&
    (error as { status?: unknown }).status === 404
  );
}

export function BotArenaPanel({
  clientId,
  trial = false,
  onExit,
  onProfileRefresh,
}: {
  clientId: string;
  trial?: boolean;
  onExit?: () => void;
  onProfileRefresh?: () => void | Promise<void>;
}) {
  const [screen, setScreen] = useState<Screen>('setup');
  const [loading, setLoading] = useState(true);
  const [difficulty, setDifficulty] = useState<ArenaDifficulty>('normal');
  const [mode, setMode] = useState<ArenaMode>('mixed');
  const [match, setMatch] = useState<AcademyBotMatchState | null>(null);
  const [result, setResult] = useState<AcademyBotMatchResult | null>(null);
  const [selectedOptionId, setSelectedOptionId] = useState<string | null>(null);
  const [typedAnswer, setTypedAnswer] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [connectionError, setConnectionError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [timeLeft, setTimeLeft] = useState(0);
  const [termNames, setTermNames] = useState<Record<string, string>>({});
  const [resumeMatchId, setResumeMatchId] = useState<string | null>(null);

  const activeMatchKey = `salttalk.arena.active_bot_match.v1:${clientId}`;
  const timeoutKeyRef = useRef<string | null>(null);
  const trialAutoStartedRef = useRef(false);

  function clearInputs(): void {
    setSelectedOptionId(null);
    setTypedAnswer('');
  }

  function applyState(next: AcademyBotMatchState, previous: AcademyBotMatchState | null): void {
    setMatch(next);
    setMode(next.mode);
    setDifficulty(next.difficulty);
    const sameRound =
      previous !== null &&
      previous.match_id === next.match_id &&
      previous.round_index === next.round_index &&
      previous.phase === 'answering';
    if (next.phase === 'answering' && !sameRound) {
      clearInputs();
      setTimeLeft(next.round_seconds);
      timeoutKeyRef.current = null;
    }
    if (next.status === 'finished' && next.result) {
      setResult(next.result);
      setScreen('result');
      timeoutKeyRef.current = null;
      setConnectionError(null);
      void AsyncStorage.removeItem(activeMatchKey).catch(() => undefined);
      void Promise.resolve(onProfileRefresh?.()).catch(() => undefined);
    }
  }

  useEffect(() => {
    let cancelled = false;
    api
      .academyContent()
      .then((content) => {
        if (cancelled) return;
        const names: Record<string, string> = {};
        content.terms.forEach((term) => {
          names[term.id] = term.term;
        });
        setTermNames(names);
      })
      .catch(() => undefined);

    async function restoreActiveMatch(): Promise<void> {
      try {
        const stored = await AsyncStorage.getItem(activeMatchKey);
        if (!stored || cancelled) {
          return;
        }
        try {
          const state = await api.academyGetBotMatch(stored, clientId);
          if (cancelled) return;
          setResumeMatchId(null);
          if (state.status === 'finished' && state.result) {
            setMatch(state);
            setResult(state.result);
            setScreen('result');
            await AsyncStorage.removeItem(activeMatchKey);
            void Promise.resolve(onProfileRefresh?.()).catch(() => undefined);
          } else {
            applyState(state, null);
            setScreen('match');
          }
        } catch (restoreError) {
          if (cancelled) return;
          if (isNotFound(restoreError)) {
            await AsyncStorage.removeItem(activeMatchKey);
          } else {
            setResumeMatchId(stored);
            setError(errorText(restoreError));
          }
        }
      } catch {
        // ignore storage errors
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }

    void restoreActiveMatch();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [clientId]);

  useEffect(() => {
    if (
      !loading &&
      trial &&
      screen === 'setup' &&
      !resumeMatchId &&
      !error &&
      !trialAutoStartedRef.current
    ) {
      trialAutoStartedRef.current = true;
      // Пробный матч из онбординга сразу запускает лёгкую смешанную тренировку.
      void startMatch('mixed', 'easy', true);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loading, trial, screen, resumeMatchId, error]);

  useEffect(() => {
    if (screen !== 'match' || !match || match.phase !== 'answering' || !match.deadline_ts) {
      setTimeLeft(0);
      return;
    }
    const deadlineMs = match.deadline_ts * 1000;
    const matchId = match.match_id;
    const roundIndex = match.round_index;
    const tick = () => {
      const left = Math.max(0, Math.ceil((deadlineMs - Date.now()) / 1000));
      setTimeLeft(left);
      if (left <= 0) {
        void handleServerTimeout(matchId, roundIndex);
      }
    };
    tick();
    const timer = setInterval(tick, 250);
    return () => clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [screen, match?.match_id, match?.round_index, match?.phase, match?.deadline_ts]);

  async function handleServerTimeout(matchId: string, roundIndex: number): Promise<void> {
    const key = `${matchId}-${roundIndex}`;
    if (timeoutKeyRef.current === key) {
      return;
    }
    timeoutKeyRef.current = key;
    // Сервер сам фиксирует таймаут и не принимает опоздавший ответ.
    try {
      const state = await api.academyGetBotMatch(matchId, clientId);
      setConnectionError(null);
      if (state.status === 'active' && state.phase === 'answering') {
        // Небольшой рассинхрон часов клиента и сервера: не сбрасываем ввод,
        // повторим запрос на следующем тике таймера.
        setMatch(state);
        timeoutKeyRef.current = null;
        setTimeLeft(
          Math.max(0, Math.ceil((Number(state.deadline_ts ?? 0) - Date.now()) / 1000)),
        );
        return;
      }
      applyState(state, null);
    } catch (timeoutError) {
      setConnectionError(errorText(timeoutError));
      timeoutKeyRef.current = null;
    }
  }

  async function startMatch(
    nextMode: ArenaMode = mode,
    nextDifficulty: ArenaDifficulty = difficulty,
    trialMatch = false,
  ): Promise<void> {
    if (busy) return;
    setBusy(true);
    setError(null);
    setConnectionError(null);
    setNotice(null);
    try {
      const state = await api.academyCreateBotMatch({
        client_id: clientId,
        mode: nextMode,
        difficulty: nextDifficulty,
        ...(trialMatch ? { trial: true } : {}),
      });
      setResult(null);
      setResumeMatchId(null);
      setMode(nextMode);
      setDifficulty(nextDifficulty);
      timeoutKeyRef.current = null;
      applyState(state, null);
      setScreen('match');
      await AsyncStorage.setItem(activeMatchKey, state.match_id);
    } catch (startError) {
      setError(errorText(startError));
    } finally {
      setBusy(false);
    }
  }

  async function retryResume(): Promise<void> {
    if (!resumeMatchId || busy) return;
    setBusy(true);
    setError(null);
    try {
      const state = await api.academyGetBotMatch(resumeMatchId, clientId);
      if (state.status === 'finished' && state.result) {
        setMatch(state);
        setResult(state.result);
        setScreen('result');
        await AsyncStorage.removeItem(activeMatchKey);
        void Promise.resolve(onProfileRefresh?.()).catch(() => undefined);
      } else {
        applyState(state, null);
        setScreen('match');
      }
      setResumeMatchId(null);
    } catch (resumeError) {
      if (isNotFound(resumeError)) {
        await AsyncStorage.removeItem(activeMatchKey);
        setResumeMatchId(null);
      }
      setError(errorText(resumeError));
    } finally {
      setBusy(false);
    }
  }

  async function syncMatch(): Promise<void> {
    if (!match || busy) return;
    setBusy(true);
    try {
      const state = await api.academyGetBotMatch(match.match_id, clientId);
      setConnectionError(null);
      applyState(state, match);
      if (state.status === 'active') {
        setScreen('match');
      }
    } catch (syncError) {
      setConnectionError(errorText(syncError));
    } finally {
      setBusy(false);
    }
  }

  async function submitAnswer(): Promise<void> {
    if (!match || match.phase !== 'answering' || busy) return;
    const question = match.question;
    if (!question) return;
    const answer = question.answerKind === 'choice' ? selectedOptionId : typedAnswer.trim();
    if (!answer) return;
    setBusy(true);
    setConnectionError(null);
    try {
      const state = await api.academyAnswerBotMatch(match.match_id, {
        client_id: clientId,
        round_index: match.round_index,
        answer,
      });
      applyState(state, match);
    } catch (answerError) {
      setConnectionError(errorText(answerError));
      try {
        const synced = await api.academyGetBotMatch(match.match_id, clientId);
        applyState(synced, match);
      } catch {
        // остаёмся на экране с кнопкой синхронизации
      }
    } finally {
      setBusy(false);
    }
  }

  async function nextRound(): Promise<void> {
    if (!match || match.phase !== 'feedback' || busy) return;
    setBusy(true);
    setConnectionError(null);
    try {
      const state = await api.academyNextBotRound(match.match_id, { client_id: clientId });
      applyState(state, match);
      if (state.status === 'active') {
        setNotice(null);
      }
    } catch (nextError) {
      setConnectionError(errorText(nextError));
      try {
        const synced = await api.academyGetBotMatch(match.match_id, clientId);
        applyState(synced, match);
      } catch {
        // кнопка синхронизации остаётся доступной
      }
    } finally {
      setBusy(false);
    }
  }

  function resetToSetup(): void {
    setMatch(null);
    setResult(null);
    setError(null);
    setConnectionError(null);
    setNotice(null);
    clearInputs();
    setScreen('setup');
  }

  function leaveScreen(): void {
    setConnectionError(null);
    onExit?.();
  }

  if (loading) {
    return (
      <View style={styles.wrap}>
        <ActivityIndicator color="#22d3ee" />
        <Text style={styles.muted}>Проверяем активный матч с ботом…</Text>
      </View>
    );
  }

  if (screen === 'result' && result) {
    const unlockedCards = result.cards_unlocked.map((id) => termNames[id] ?? id);
    const duplicateCards = result.duplicate_cards.map((id) => termNames[id] ?? id);
    return (
      <ScrollView style={styles.wrap} contentContainerStyle={styles.resultContainer}>
        <View style={styles.mascotRow}>
          <Mascot size={82} state={result.won ? 'success' : 'failure'} />
          <Text style={styles.mascotText}>
            {result.won
              ? 'Победа! Сеть твоя, легенда!'
              : 'Не сдавайся! Каждая ошибка — новый ключ к успеху.'}
          </Text>
        </View>
        <Text style={styles.kicker}>
          // МАТЧ ЗАВЕРШЁН · {MODE_LABEL[result.mode]} · {DIFF_LABEL[result.difficulty]}
        </Text>
        <Text style={[styles.resultTitle, result.won ? styles.ok : styles.bad]}>
          {result.won ? 'ПОБЕДА' : 'ПОРАЖЕНИЕ'}
        </Text>
        <Text style={styles.muted}>
          {result.won
            ? 'Тренировочный бот побеждён. Результат и награды подтверждены сервером.'
            : 'Тренировочный бот оказался быстрее. Попробуй ещё раз — награды за старания уже в профиле.'}
        </Text>

        <View style={styles.scoreRow}>
          <View style={styles.scoreCard}>
            <Text style={styles.label}>Твой счёт</Text>
            <Text style={styles.score}>{result.score}</Text>
          </View>
          <Text style={styles.vs}>против</Text>
          <View style={styles.scoreCard}>
            <Text style={styles.label}>Бот-Соль</Text>
            <Text style={styles.score}>{result.bot_score}</Text>
          </View>
        </View>

        <View style={styles.statsRow}>
          <View style={styles.statCard}>
            <Text style={styles.label}>Верно</Text>
            <Text style={styles.statValue}>{result.correct}</Text>
          </View>
          <View style={styles.statCard}>
            <Text style={styles.label}>Ошибки</Text>
            <Text style={styles.statValue}>{result.wrong}</Text>
          </View>
          <View style={styles.statCard}>
            <Text style={styles.label}>Серия</Text>
            <Text style={styles.statValue}>{result.max_streak}</Text>
          </View>
          <View style={styles.statCard}>
            <Text style={styles.label}>XP</Text>
            <Text style={styles.statValue}>+{result.xp_awarded}</Text>
          </View>
        </View>

        <View style={styles.resultBox}>
          <Text style={styles.rowTitle}>Профиль агента {result.profile.nickname}</Text>
          <Text style={styles.muted}>
            Ранг: {result.profile.rank.title} · Всего XP: {result.profile.xp}
          </Text>
          {result.rank_up ? (
            <Text style={styles.notice}>Новый ранг: {result.rank_title}!</Text>
          ) : null}
        </View>

        {unlockedCards.length > 0 ? (
          <View style={styles.resultBox}>
            <Text style={styles.rowTitle}>Новые карточки в Knowledge Vault</Text>
            <Text style={styles.muted}>{unlockedCards.join(', ')}</Text>
          </View>
        ) : null}
        {duplicateCards.length > 0 ? (
          <View style={styles.resultBox}>
            <Text style={styles.rowTitle}>Повторные карточки</Text>
            <Text style={styles.muted}>{duplicateCards.join(', ')} — начислен бонус XP</Text>
          </View>
        ) : null}
        {result.new_achievements.length > 0 ? (
          <View style={styles.resultBox}>
            <Text style={styles.rowTitle}>Достижения</Text>
            {result.new_achievements.map((achievement) => (
              <Text key={achievement.id} style={styles.notice}>
                ★ {achievement.title} · +{achievement.xp_reward} XP
              </Text>
            ))}
          </View>
        ) : null}

        <Pressable style={styles.primary} disabled={busy} onPress={() => void startMatch(result.mode, result.difficulty)}>
          <Text style={styles.primaryText}>Сыграть ещё раз</Text>
        </Pressable>
        <Pressable style={styles.secondary} onPress={resetToSetup}>
          <Text style={styles.secondaryText}>Выбрать другой режим</Text>
        </Pressable>
        {onExit ? (
          <Pressable style={styles.linkButton} onPress={leaveScreen}>
            <Text style={styles.link}>
              {trial ? 'Вернуться к обучению' : 'Вернуться в Академию'}
            </Text>
          </Pressable>
        ) : null}
      </ScrollView>
    );
  }

  if (screen === 'match' && match) {
    const question = match.question;
    const isFeedback = match.phase === 'feedback';
    const isLastRound = match.round_index + 1 >= match.total_rounds;
    const answerReady =
      question?.answerKind === 'choice' ? Boolean(selectedOptionId) : Boolean(typedAnswer.trim());
    const last = match.last_round;
    return (
      <ScrollView style={styles.wrap} contentContainerStyle={styles.matchContainer}>
        <View style={styles.topRow}>
          {onExit ? (
            <View style={styles.row}>
              <Pressable style={styles.smallButton} onPress={leaveScreen}>
                <Text style={styles.smallButtonText}>← Выйти</Text>
              </Pressable>
              <Pressable
                style={styles.smallButton}
                disabled={busy}
                onPress={() => void startMatch(match.mode, match.difficulty, Boolean(match.trial))}
              >
                <Text style={styles.smallButtonText}>Начать заново</Text>
              </Pressable>
            </View>
          ) : <View />}
          <Text style={styles.kicker}>
            // VS BOT · {MODE_LABEL[match.mode]} · {DIFF_LABEL[match.difficulty]}
          </Text>
        </View>

        {connectionError ? (
          <View style={styles.errorBox}>
            <Text style={styles.bad}>{connectionError}</Text>
            <Pressable style={styles.smallButton} disabled={busy} onPress={() => void syncMatch()}>
              <Text style={styles.smallButtonText}>Синхронизировать матч</Text>
            </Pressable>
          </View>
        ) : null}

        <View style={styles.hud}>
          <View style={styles.hudSide}>
            <Text style={styles.label}>Ты</Text>
            <Text style={styles.score}>{match.score}</Text>
            <Text style={styles.muted}>✓ {match.correct_count}</Text>
          </View>
          <View style={styles.hudCenter}>
            <Text style={styles.label}>
              Раунд {match.round_index + 1} / {match.total_rounds}
            </Text>
            <Text style={[styles.timer, timeLeft <= 7 && styles.timerLow]}>
              ⏱ 00:{String(Math.max(0, timeLeft)).padStart(2, '0')}
            </Text>
            <View style={styles.progressTrack}>
              <View
                style={[
                  styles.progressFill,
                  { width: `${((match.round_index + 1) / match.total_rounds) * 100}%` },
                ]}
              />
            </View>
          </View>
          <View style={styles.hudSide}>
            <Text style={styles.label}>Бот-Соль</Text>
            <Text style={styles.score}>{match.bot_score}</Text>
            <Text style={styles.muted}>серия {match.streak}</Text>
          </View>
        </View>

        <View style={styles.terminal}>
          <Text style={styles.terminalBar}>// {question?.typeLabel ?? 'ЗАДАНИЕ СЕРВЕРА'}</Text>
          {question ? (
            <>
              <Text style={styles.blockTitle}>{question.promptTitle}</Text>
              <View style={styles.promptBox}>
                <Text style={styles.prompt}>{question.prompt}</Text>
              </View>
              <Text style={styles.muted}>{question.instruction}</Text>
              {question.answerKind === 'choice' ? (
                <View style={styles.options}>
                  {(question.options ?? []).map((option, index) => {
                    const selected = selectedOptionId === option.id;
                    return (
                      <Pressable
                        key={option.id}
                        style={[styles.option, selected && styles.optionSelected]}
                        disabled={isFeedback || busy}
                        onPress={() => setSelectedOptionId(option.id)}
                      >
                        <Text style={styles.optionLetter}>
                          {OPTION_LETTERS[index] ?? String(index + 1)}
                        </Text>
                        <Text style={styles.optionText}>{option.text}</Text>
                      </Pressable>
                    );
                  })}
                </View>
              ) : (
                <TextInput
                  style={styles.input}
                  value={typedAnswer}
                  onChangeText={setTypedAnswer}
                  placeholder="Введи ответ обычными словами…"
                  placeholderTextColor="#5f6b8e"
                  autoCapitalize="none"
                  autoCorrect={false}
                  editable={!isFeedback && !busy}
                  maxLength={300}
                  onSubmitEditing={() => void submitAnswer()}
                />
              )}
              {question.hint && !isFeedback ? (
                <Text style={styles.hint}>Подсказка кота: {question.hint}</Text>
              ) : null}
            </>
          ) : null}
        </View>

        {isFeedback && last ? (
          <View style={[styles.resultBox, last.correct ? styles.okBox : styles.badBox]}>
            <Text style={styles.rowTitle}>
              {last.timed_out
                ? 'Время раунда истекло'
                : last.correct
                  ? `Верно! +${last.points} очков`
                  : `Ошибка · штраф ${last.penalty} очков`}
            </Text>
            <Text style={styles.muted}>Правильный ответ: {last.correct_display}</Text>
            <Text style={styles.muted}>{last.explanation}</Text>
            <Text style={styles.muted}>
              Бот-Соль: {last.bot_correct ? `ответил верно (+${last.bot_points})` : 'ошибся'}.
            </Text>
          </View>
        ) : null}

        {isFeedback ? (
          <Pressable style={styles.primary} disabled={busy} onPress={() => void nextRound()}>
            <Text style={styles.primaryText}>
              {isLastRound ? 'К результатам →' : 'Следующий раунд →'}
            </Text>
          </Pressable>
        ) : (
          <Pressable
            style={[styles.primary, (!answerReady || busy || timeLeft <= 0) && styles.disabled]}
            disabled={!answerReady || busy || timeLeft <= 0}
            onPress={() => void submitAnswer()}
          >
            <Text style={styles.primaryText}>
              {timeLeft <= 0 ? 'Время вышло…' : busy ? 'Проверяем…' : 'Отправить ответ'}
            </Text>
          </Pressable>
        )}
        {notice ? <Text style={styles.notice}>{notice}</Text> : null}
      </ScrollView>
    );
  }

  const selectedMode = MODES.find((item) => item.id === mode) ?? MODES[0];
  const selectedDifficulty = DIFFICULTIES.find((item) => item.id === difficulty) ?? DIFFICULTIES[1];
  return (
    <ScrollView style={styles.wrap} contentContainerStyle={styles.setupContainer}>
      <View style={styles.mascotRow}>
        <Mascot size={72} state="battle" />
        <Text style={styles.mascotText}>
          Готов к тренировочной битве с ботом? Выбери режим и сложность!
        </Text>
      </View>
      <Text style={styles.kicker}>// HACKER ARENA · VS BOT</Text>
      <Text style={styles.title}>Hacker Arena VS BOT</Text>
      <Text style={styles.muted}>
        Сервер выдаёт задания, хранит таймер и считает очки. 6 раундов, 30 секунд на раунд,
        +100 за верный ответ и −25 за ошибку или таймаут.
      </Text>

      {error ? <Text style={styles.bad}>{error}</Text> : null}
      {resumeMatchId ? (
        <Pressable style={styles.primary} disabled={busy} onPress={() => void retryResume()}>
          <Text style={styles.primaryText}>Восстановить активный матч</Text>
        </Pressable>
      ) : null}

      <Text style={styles.blockTitle}>Сложность</Text>
      <View style={styles.row}>
        {DIFFICULTIES.map((item) => (
          <Pressable
            key={item.id}
            style={[styles.chip, difficulty === item.id && styles.chipActive]}
            onPress={() => setDifficulty(item.id)}
          >
            <Text style={styles.chipText}>{item.label}</Text>
          </Pressable>
        ))}
      </View>
      <Text style={styles.muted}>{selectedDifficulty?.hint}</Text>

      <Text style={styles.blockTitle}>Режим взлома</Text>
      {MODES.map((item) => {
        const active = item.id === mode;
        return (
          <Pressable
            key={item.id}
            style={[styles.modeCard, active && styles.modeCardActive]}
            onPress={() => setMode(item.id)}
          >
            <Text style={styles.modeIcon}>{item.icon}</Text>
            <View style={styles.flex}>
              <Text style={styles.rowTitle}>
                {item.title} · {item.subtitle}
              </Text>
              <Text style={styles.muted}>{item.description}</Text>
            </View>
            {active ? <Text style={styles.check}>●</Text> : null}
          </Pressable>
        );
      })}

      <Pressable
        style={[styles.primary, busy && styles.disabled]}
        disabled={busy}
        onPress={() => void startMatch(mode, difficulty)}
      >
        <Text style={styles.primaryText}>
          {busy ? 'Создаём матч…' : `⚡ Начать матч · ${selectedMode?.title ?? 'Mixed'}`}
        </Text>
      </Pressable>
      <Text style={styles.muted}>
        Бот — учебный соперник. Результаты, XP, карточки и достижения начисляет backend.
      </Text>
      {onExit ? (
        <Pressable style={styles.linkButton} onPress={leaveScreen}>
          <Text style={styles.link}>{trial ? '← Вернуться к обучению' : '← Вернуться в Академию'}</Text>
        </Pressable>
      ) : null}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  wrap: { flex: 1 },
  flex: { flex: 1, minWidth: 0 },
  setupContainer: { gap: 10, padding: 14, paddingBottom: 28 },
  matchContainer: { gap: 10, padding: 14, paddingBottom: 28 },
  resultContainer: { gap: 10, padding: 14, paddingBottom: 28 },
  kicker: { fontSize: 9.5, fontWeight: '900', letterSpacing: 0.8, color: '#a3e635' },
  mascotRow: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  mascotText: { flex: 1, fontSize: 12, lineHeight: 17, color: '#cbd5e1', fontWeight: '600' },
  title: { fontSize: 20, fontWeight: '900', color: '#ffffff' },
  blockTitle: { marginTop: 4, fontSize: 14, fontWeight: '900', color: '#ffffff' },
  rowTitle: { fontSize: 12.5, fontWeight: '800', color: '#ffffff' },
  muted: { fontSize: 12, lineHeight: 17, color: '#9aa4c7' },
  label: { fontSize: 10, fontWeight: '700', color: '#67e8f9' },
  row: { flexDirection: 'row', flexWrap: 'wrap', gap: 6 },
  chip: {
    paddingHorizontal: 10,
    paddingVertical: 7,
    borderRadius: 999,
    borderWidth: 1,
    borderColor: 'rgba(139,92,246,0.3)',
    backgroundColor: '#0b1122',
  },
  chipActive: { borderColor: '#22d3ee', backgroundColor: 'rgba(34,211,238,0.14)' },
  chipText: { fontSize: 11, fontWeight: '800', color: '#e2e8f0' },
  modeCard: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
    padding: 11,
    borderRadius: 14,
    borderWidth: 1,
    borderColor: 'rgba(139,92,246,0.26)',
    backgroundColor: '#0b1122',
  },
  modeCardActive: { borderColor: '#22d3ee', backgroundColor: 'rgba(34,211,238,0.1)' },
  modeIcon: { fontSize: 18, color: '#67e8f9' },
  check: { color: '#67e8f9', fontSize: 12 },
  primary: {
    padding: 13,
    borderRadius: 12,
    backgroundColor: '#0e7490',
    alignItems: 'center',
  },
  primaryText: { fontSize: 13, fontWeight: '900', color: '#ffffff', textAlign: 'center' },
  secondary: {
    padding: 11,
    borderRadius: 12,
    backgroundColor: '#111a33',
    borderWidth: 1,
    borderColor: 'rgba(139,92,246,0.35)',
    alignItems: 'center',
  },
  secondaryText: { fontSize: 12.5, fontWeight: '800', color: '#ddd6fe' },
  disabled: { opacity: 0.45 },
  linkButton: { paddingVertical: 6, alignItems: 'center' },
  link: { fontSize: 12, fontWeight: '800', color: '#67e8f9' },
  smallButton: {
    paddingHorizontal: 10,
    paddingVertical: 7,
    borderRadius: 10,
    borderWidth: 1,
    borderColor: 'rgba(34,211,238,0.35)',
  },
  smallButtonText: { fontSize: 10.5, fontWeight: '800', color: '#67e8f9' },
  topRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 8 },
  hud: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    padding: 11,
    borderRadius: 14,
    backgroundColor: '#0b1122',
    borderWidth: 1,
    borderColor: 'rgba(34,211,238,0.25)',
  },
  hudSide: { flex: 1, alignItems: 'center' },
  hudCenter: { flex: 1.4, alignItems: 'center', gap: 4 },
  score: { fontSize: 22, fontWeight: '900', color: '#ffffff' },
  vs: { fontSize: 10, fontWeight: '800', color: '#9aa4c7' },
  timer: { fontSize: 16, fontWeight: '900', color: '#67e8f9' },
  timerLow: { color: '#f9a8d4' },
  progressTrack: {
    width: '100%',
    height: 6,
    borderRadius: 999,
    backgroundColor: '#111a33',
    overflow: 'hidden',
  },
  progressFill: { height: 6, borderRadius: 999, backgroundColor: '#22d3ee' },
  terminal: {
    gap: 8,
    padding: 12,
    borderRadius: 16,
    backgroundColor: '#070a14',
    borderWidth: 1,
    borderColor: 'rgba(34,211,238,0.3)',
  },
  terminalBar: { fontSize: 9, fontWeight: '900', letterSpacing: 0.7, color: '#a3e635' },
  promptBox: {
    padding: 12,
    borderRadius: 12,
    backgroundColor: '#050711',
    borderWidth: 1,
    borderColor: 'rgba(139,92,246,0.3)',
  },
  prompt: { fontSize: 18, fontWeight: '800', color: '#f8fafc' },
  options: { gap: 7 },
  option: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    padding: 10,
    borderRadius: 11,
    backgroundColor: '#111a33',
    borderWidth: 1,
    borderColor: 'rgba(139,92,246,0.26)',
  },
  optionSelected: { borderColor: '#22d3ee', backgroundColor: 'rgba(34,211,238,0.12)' },
  optionLetter: { fontSize: 11, fontWeight: '900', color: '#67e8f9', width: 16 },
  optionText: { flex: 1, fontSize: 12, lineHeight: 16, color: '#e2e8f0' },
  input: {
    paddingHorizontal: 12,
    paddingVertical: 10,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: 'rgba(139,92,246,0.35)',
    backgroundColor: '#050711',
    color: '#f8fafc',
    fontSize: 13,
  },
  hint: { fontSize: 11, lineHeight: 16, color: '#9aa4c7' },
  resultBox: {
    gap: 5,
    padding: 11,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: 'rgba(139,92,246,0.26)',
    backgroundColor: '#0b1122',
  },
  okBox: { backgroundColor: 'rgba(163,230,53,0.1)', borderColor: 'rgba(163,230,53,0.35)' },
  badBox: { backgroundColor: 'rgba(244,114,182,0.1)', borderColor: 'rgba(244,114,182,0.35)' },
  errorBox: {
    gap: 7,
    padding: 10,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: 'rgba(244,114,182,0.4)',
    backgroundColor: 'rgba(244,114,182,0.1)',
  },
  notice: { fontSize: 11.5, fontWeight: '700', color: '#bef264' },
  ok: { color: '#bef264' },
  bad: { color: '#f9a8d4', fontSize: 12, lineHeight: 17 },
  scoreRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 10 },
  scoreCard: {
    flex: 1,
    alignItems: 'center',
    padding: 12,
    borderRadius: 14,
    backgroundColor: '#0b1122',
    borderWidth: 1,
    borderColor: 'rgba(34,211,238,0.26)',
  },
  statsRow: { flexDirection: 'row', flexWrap: 'wrap', gap: 7 },
  statCard: {
    width: '48%',
    padding: 10,
    borderRadius: 12,
    backgroundColor: '#0b1122',
    borderWidth: 1,
    borderColor: 'rgba(139,92,246,0.22)',
  },
  statValue: { marginTop: 2, fontSize: 16, fontWeight: '900', color: '#ffffff' },
  resultTitle: { fontSize: 26, fontWeight: '900' },
});
