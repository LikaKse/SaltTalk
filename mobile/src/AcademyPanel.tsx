import { useEffect, useMemo, useState } from 'react';
import {
  ActivityIndicator,
  Modal,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import type {
  AcademyContent,
  AcademyDifficulty,
  AcademyLeaderboard,
  AcademyLevelCheckResult,
  AcademyLesson,
  AcademyLessonResult,
  AcademyMission,
  AcademyMissionResult,
  AcademyOnboardingAction,
  AcademyOnboardingResult,
  AcademyProfile,
  AcademyReview,
  AcademyTerm,
  AcademyTermResult,
} from '@salttalk/contracts';

import { ensureAcademySession } from './academy-client';
import { api } from './api';
import { BotArenaPanel } from './BotArenaPanel';
import { Mascot } from './Mascot';
import { PvpPanel } from './PvpPanel';
const DIFFICULTY: Record<AcademyDifficulty, string> = {
  beginner: 'Новичок',
  intermediate: 'Продвинутый',
  advanced: 'Эксперт',
};
const STATUS_LABEL = {
  new: 'Не изучено',
  learning: 'Изучаю',
  mastered: 'Выучено',
} as const;

type Tab = 'overview' | 'dictionary' | 'vault' | 'academy' | 'missions' | 'review' | 'arena' | 'pvp' | 'leaderboard';

const TABS: Array<{ id: Tab; label: string }> = [
  { id: 'overview', label: 'Обзор' },
  { id: 'dictionary', label: 'Словарь' },
  { id: 'vault', label: 'Vault' },
  { id: 'academy', label: 'Уроки' },
  { id: 'missions', label: 'Миссии' },
  { id: 'review', label: 'Повторение' },
  { id: 'arena', label: 'Арена' },
  { id: 'pvp', label: 'PvP' },
  { id: 'leaderboard', label: 'Рейтинг' },
];

function errorText(error: unknown): string {
  if (error instanceof Error && error.message.trim()) {
    return error.message.replace(/^SaltTalk API:\s*/, '').replace(/\s*\(HTTP \d+[^)]*\)\.?$/, '');
  }
  return 'Не удалось связаться с академией.';
}

export function AcademyPanel() {
  const [clientId, setClientId] = useState('');
  const [content, setContent] = useState<AcademyContent | null>(null);
  const [profile, setProfile] = useState<AcademyProfile | null>(null);
  const [review, setReview] = useState<AcademyReview | null>(null);
  const [leaderboard, setLeaderboard] = useState<AcademyLeaderboard | null>(null);
  const [tab, setTab] = useState<Tab>('overview');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [nickname, setNickname] = useState('');
  const [search, setSearch] = useState('');
  const [selectedTermId, setSelectedTermId] = useState<string | null>(null);
  const [termChoice, setTermChoice] = useState<string | null>(null);
  const [termResult, setTermResult] = useState<AcademyTermResult | null>(null);
  const [selectedLessonId, setSelectedLessonId] = useState<string | null>(null);
  const [lessonChoice, setLessonChoice] = useState<string | null>(null);
  const [lessonResult, setLessonResult] = useState<AcademyLessonResult | null>(null);
  const [selectedMissionId, setSelectedMissionId] = useState<string | null>(null);
  const [missionChoice, setMissionChoice] = useState<string | null>(null);
  const [missionMulti, setMissionMulti] = useState<string[]>([]);
  const [missionText, setMissionText] = useState('');
  const [missionResult, setMissionResult] = useState<AcademyMissionResult | null>(null);
  const [experienceMode, setExperienceMode] = useState<'onboarding' | 'howto' | null>(null);
  const [expStep, setExpStep] = useState(1);
  const [expPlain, setExpPlain] = useState<string | null>(null);
  const [expSalty, setExpSalty] = useState<string | null>(null);
  const [expDecoded, setExpDecoded] = useState<string | null>(null);
  const [trainingChoice, setTrainingChoice] = useState<string | null>(null);
  const [trainingResult, setTrainingResult] = useState<{ correct: boolean; explanation: string; correctDisplay?: string } | null>(null);
  const [trainingVerified, setTrainingVerified] = useState(false);
  const [levelCheckLevel, setLevelCheckLevel] = useState<number | null>(null);
  const [levelCheckChoice, setLevelCheckChoice] = useState<string | null>(null);
  const [levelCheckResult, setLevelCheckResult] = useState<AcademyLevelCheckResult | null>(null);
  const [arenaOpen, setArenaOpen] = useState(false);
  const [arenaTrial, setArenaTrial] = useState(false);

  async function refreshReview(id = clientId): Promise<void> {
    if (!id) {
      return;
    }
    try {
      setReview(await api.academyReview(id));
    } catch {
      // вспомогательный блок
    }
  }

  async function refreshProfile(): Promise<void> {
    if (!clientId) return;
    try {
      const refreshed = await api.academyProfile(clientId);
      setProfile(refreshed);
      setNickname(refreshed.nickname);
    } catch {
      // профиль обновится при следующем действии
    }
  }

  async function load(): Promise<void> {
    setLoading(true);
    setError(null);
    try {
      const session = await ensureAcademySession();
      setClientId(session.clientId);
      const [loadedContent, loadedProfile, loadedReview] = await Promise.all([
        api.academyContent(),
        api.academyProfile(session.clientId),
        api.academyReview(session.clientId).catch(() => null),
      ]);
      setContent(loadedContent);
      setProfile(loadedProfile);
      setReview(loadedReview);
      setNickname(loadedProfile.nickname);
      if (
        loadedProfile.onboarding.status === 'not_started' ||
        loadedProfile.onboarding.status === 'in_progress'
      ) {
        setExperienceMode('onboarding');
        setExpStep(
          loadedProfile.onboarding.status === 'in_progress'
            ? Math.min(9, Math.max(1, loadedProfile.onboarding.step || 1))
            : 1,
        );
        setTrainingVerified(loadedProfile.onboarding.training_passed);
      } else {
        setExperienceMode(null);
      }
    } catch (loadError) {
      setError(errorText(loadError));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (experienceMode !== 'onboarding') return;
    if (expStep !== 5 && expStep !== 6) return;
    let cancelled = false;
    async function loadExample() {
      try {
        const plain = 'Мама мыла раму!';
        const translated = await api.translate(plain);
        const decoded = await api.decode(translated.translated);
        if (!cancelled) {
          setExpPlain(plain);
          setExpSalty(translated.translated);
          setExpDecoded(decoded.translated);
        }
      } catch (error) {
        if (!cancelled) setNotice(errorText(error));
      }
    }
    void loadExample();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [experienceMode, expStep]);

  const termMap = useMemo(() => {
    const map = new Map<string, AcademyTerm>();
    content?.terms.forEach((term) => map.set(term.id, term));
    return map;
  }, [content]);

  const cardMap = useMemo(() => {
    const map = new Map<string, AcademyProfile['cards'][number]>();
    profile?.cards.forEach((card) => map.set(card.term_id, card));
    return map;
  }, [profile]);

  const filteredTerms = useMemo(() => {
    const query = search.trim().toLocaleLowerCase('ru-RU');
    return (content?.terms ?? []).filter(
      (term) =>
        !query ||
        term.term.toLocaleLowerCase('ru-RU').includes(query) ||
        term.translation.toLocaleLowerCase('ru-RU').includes(query),
    );
  }, [content, search]);

  if (loading) {
    return (
      <View style={styles.panel}>
        <ActivityIndicator color="#22d3ee" />
        <Text style={styles.muted}>Загружаем Secret Network Academy…</Text>
      </View>
    );
  }

  if (error || !content || !profile) {
    return (
      <View style={styles.panel}>
        <Text style={styles.title}>Secret Network Academy</Text>
        <Text style={styles.error}>{error ?? 'Ошибка загрузки'}</Text>
        <Pressable style={styles.primaryButton} onPress={() => void load()}>
          <Text style={styles.primaryButtonText}>Повторить подключение</Text>
        </Pressable>
      </View>
    );
  }

  const selectedTerm = selectedTermId ? termMap.get(selectedTermId) ?? null : null;
  const selectedLesson = selectedLessonId
    ? content.modules.flatMap((m) => m.lessons).find((l) => l.id === selectedLessonId) ?? null
    : null;
  const selectedMission = selectedMissionId
    ? content.missions.find((m) => m.id === selectedMissionId) ?? null
    : null;
  const completedLessons = new Set(profile.lessons.map((l) => l.lesson_id));
  const completedMissions = new Set(profile.missions.map((m) => m.mission_id));
  const selectedLevelCheck =
    levelCheckLevel === null
      ? null
      : content.level_checks.find((check) => check.level === levelCheckLevel) ?? null;
  const availableLevelChecks = content.level_checks.filter(
    (check) => check.level > profile.unlocked_level,
  );

  function openTerm(termId: string): void {
    setSelectedTermId(termId);
    setTermChoice(null);
    setTermResult(null);
    setNotice(null);
  }

  async function saveNickname(): Promise<void> {
    if (!nickname.trim() || busy) {
      return;
    }
    setBusy(true);
    try {
      const response = await api.academyUpdateNickname({ client_id: clientId, nickname: nickname.trim() });
      setProfile(response.profile);
      setNickname(response.profile.nickname);
      setNotice('Никнейм сохранён.');
    } catch (saveError) {
      setNotice(errorText(saveError));
    } finally {
      setBusy(false);
    }
  }

  async function checkTerm(): Promise<void> {
    if (!selectedTerm || termChoice === null || busy) {
      return;
    }
    setBusy(true);
    try {
      const result = await api.academyStudyTerm(selectedTerm.id, {
        client_id: clientId,
        option_id: termChoice,
      });
      setProfile(result.profile);
      setTermResult(result);
      void refreshReview();
    } catch (quizError) {
      setNotice(errorText(quizError));
    } finally {
      setBusy(false);
    }
  }

  async function setCardStatus(termId: string, status: 'learning' | 'mastered'): Promise<void> {
    if (busy) {
      return;
    }
    setBusy(true);
    try {
      const result = await api.academySetCardStatus(termId, { client_id: clientId, status });
      setProfile(result.profile);
      void refreshReview();
    } catch (statusError) {
      setNotice(errorText(statusError));
    } finally {
      setBusy(false);
    }
  }

  async function completeLesson(): Promise<void> {
    if (!selectedLesson || lessonChoice === null || busy) {
      return;
    }
    setBusy(true);
    try {
      const result = await api.academyCompleteLesson(selectedLesson.id, {
        client_id: clientId,
        option_id: lessonChoice,
      });
      setProfile(result.profile);
      setLessonResult(result);
      void refreshReview();
    } catch (lessonError) {
      setNotice(errorText(lessonError));
    } finally {
      setBusy(false);
    }
  }

  async function completeMission(): Promise<void> {
    if (!selectedMission || busy) {
      return;
    }
    const kind = selectedMission.task.kind;
    if (kind === 'single_choice' && missionChoice === null) return;
    if (kind === 'multi_select' && missionMulti.length === 0) return;
    if (kind === 'text_input' && !missionText.trim()) return;
    setBusy(true);
    try {
      const result = await api.academyCompleteMission(selectedMission.id, {
        client_id: clientId,
        option_id: kind === 'single_choice' ? missionChoice : null,
        option_ids: kind === 'multi_select' ? [...missionMulti] : null,
        text: kind === 'text_input' ? missionText : null,
      });
      setProfile(result.profile);
      setMissionResult(result);
      void refreshReview();
    } catch (missionError) {
      setNotice(errorText(missionError));
    } finally {
      setBusy(false);
    }
  }

  async function saveOnboarding(
    action: AcademyOnboardingAction,
    step = 0,
    answer: string | null = null,
    optionId: string | null = null,
  ): Promise<AcademyOnboardingResult | null> {
    try {
      const result = await api.academyUpdateOnboarding({
        client_id: clientId,
        action,
        step,
        answer,
        ...(optionId ? { option_id: optionId } : {}),
      });
      setProfile(result.profile);
      return result;
    } catch (saveError) {
      setNotice(errorText(saveError));
      return null;
    }
  }

  async function checkTrainingAnswer(): Promise<void> {
    if (!trainingChoice || busy) return;
    setBusy(true);
    setNotice(null);
    try {
      const result = await saveOnboarding('training', 7, null, trainingChoice);
      if (!result) return;
      const correct = Boolean(result.correct);
      setTrainingResult({
        correct,
        explanation: result.explanation ?? '',
        correctDisplay: result.correct_display,
      });
      setTrainingVerified(correct);
    } finally {
      setBusy(false);
    }
  }

  async function nextExperience(): Promise<void> {
    if (busy) return;
    if (expStep >= 10) {
      setBusy(true);
      try {
        const result = await saveOnboarding('complete');
        if (result?.profile.onboarding.completed) {
          setExperienceMode(null);
          if (result.new_achievements.length > 0) {
            setNotice('Первое достижение: «Первые шаги агента» получено!');
          } else {
            setNotice('Обучение завершено.');
          }
        }
      } finally {
        setBusy(false);
      }
      return;
    }
    if (expStep === 7 && !trainingVerified) {
      setNotice('Сначала верно реши тренировочную задачу.');
      return;
    }
    setBusy(true);
    try {
      const result = await saveOnboarding('progress', expStep);
      if (!result) return;
      setExpStep(expStep + 1);
      setTrainingResult(null);
      setTrainingChoice(null);
      setTrainingVerified(false);
      setNotice(null);
    } finally {
      setBusy(false);
    }
  }

  async function skipOnboarding(): Promise<void> {
    if (busy) return;
    setBusy(true);
    try {
      const result = await saveOnboarding('skip');
      if (result) {
        setExperienceMode(null);
        setTrainingResult(null);
        setTrainingChoice(null);
        setTrainingVerified(false);
        setNotice(null);
      }
    } finally {
      setBusy(false);
    }
  }

  async function startTrialFromOnboarding(): Promise<void> {
    if (busy) return;
    setBusy(true);
    try {
      const result = await saveOnboarding('progress', 9);
      if (!result) return;
      setExpStep(9);
      setExperienceMode(null);
      setArenaTrial(true);
      setArenaOpen(true);
    } finally {
      setBusy(false);
    }
  }

  function closeArena(): void {
    const wasTrial = arenaTrial;
    setArenaOpen(false);
    setArenaTrial(false);
    if (wasTrial) {
      setExperienceMode('onboarding');
      setExpStep(9);
      setTrainingResult(null);
      setTrainingChoice(null);
    }
    void refreshProfile();
  }

  async function checkLevel(): Promise<void> {
    if (levelCheckLevel === null || levelCheckChoice === null || busy) return;
    setBusy(true);
    setNotice(null);
    try {
      const result = await api.academySubmitLevelCheck(levelCheckLevel, {
        client_id: clientId,
        option_id: levelCheckChoice,
      });
      setProfile(result.profile);
      setLevelCheckResult(result);
      if (result.correct) {
        setNotice(result.message);
      }
    } catch (checkError) {
      setNotice(errorText(checkError));
    } finally {
      setBusy(false);
    }
  }

  return (
    <View style={styles.panel}>
      <View style={styles.headerRow}>
        <Mascot size={46} state="default" />
        <View style={styles.flex}>
          <Text style={styles.kicker}>// SECRET NETWORK ACADEMY</Text>
          <Text style={styles.title}>Академия агента {profile.nickname}</Text>
          <Text style={styles.muted}>
            {profile.rank.title} · Опыт (XP): {profile.xp} · Карточки: {profile.stats.cards_unlocked}/
            {content.terms.length} · Уроки: {profile.stats.lessons_completed}/{content.modules.length}
          </Text>
        </View>
        <Pressable style={styles.smallButton} onPress={() => setExperienceMode('howto')}>
          <Text style={styles.smallButtonText}>?</Text>
        </Pressable>
      </View>

      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.tabs}>
        {TABS.map((item) => (
          <Pressable
            key={item.id}
            onPress={() => {
              setTab(item.id);
              setNotice(null);
              if (item.id === 'review') void refreshReview();
              if (item.id === 'leaderboard') {
                void api.academyLeaderboard(clientId).then(setLeaderboard).catch(() => undefined);
              }
            }}
            style={[styles.tab, tab === item.id && styles.tabActive]}
          >
            <Text style={[styles.tabText, tab === item.id && styles.tabTextActive]}>{item.label}</Text>
          </Pressable>
        ))}
      </ScrollView>

      {notice ? <Text style={styles.notice}>{notice}</Text> : null}

      {tab === 'overview' && (
        <View style={styles.section}>
          <Text style={styles.blockTitle}>Профиль агента</Text>
          <Text style={styles.label}>Никнейм</Text>
          <View style={styles.row}>
            <TextInput
              style={[styles.input, styles.flex]}
              value={nickname}
              onChangeText={setNickname}
              maxLength={30}
              placeholder="1337"
              placeholderTextColor="#5f6b8e"
            />
            <Pressable style={styles.primaryButton} disabled={busy} onPress={() => void saveNickname()}>
              <Text style={styles.primaryButtonText}>Сохранить</Text>
            </Pressable>
          </View>
          <View style={styles.statGrid}>
            {[
              ['Опыт (XP)', profile.xp],
              ['Карточки', profile.stats.cards_unlocked],
              ['Выучено', profile.stats.cards_mastered],
              ['Миссии', profile.stats.missions_completed],
              ['Уроки', profile.stats.lessons_completed],
              ['Миссии', profile.stats.missions_completed],
              ['PvP-рейтинг', profile.pvp.rating],
              ['PvP победы', profile.pvp.wins],
              ['PvP поражения', profile.pvp.losses],
              ['PvP ничьи', profile.pvp.draws],
              ['Арена: побед', profile.stats.arena_wins],
            ].map(([label, value]) => (
              <View key={String(label)} style={styles.statCard}>
                <Text style={styles.statLabel}>{label}</Text>
                <Text style={styles.statValue}>{value}</Text>
              </View>
            ))}
          </View>
          <View style={styles.dailyBonus}>
            <Text style={styles.label}>Дневной бонус за повторение</Text>
            <Text style={styles.rowTitle}>
              {profile.daily_bonus.repeat_xp_earned_today} / {profile.daily_bonus.repeat_xp_limit} XP
            </Text>
            <Text style={styles.muted}>
              {profile.daily_bonus.repeat_xp_remaining > 0
                ? `Осталось сегодня: ${profile.daily_bonus.repeat_xp_remaining} XP за повторение изученных терминов.`
                : 'Дневной бонус за повторение получен. Продолжай тренироваться — новые знания всегда доступны.'}
            </Text>
          </View>
          <Text style={styles.blockTitle}>Достижения</Text>
          {profile.achievements.map((achievement) => (
            <View key={achievement.id} style={[styles.listRow, achievement.unlocked && styles.listRowDone]}>
              <Text style={styles.rowIcon}>{achievement.unlocked ? '★' : '☆'}</Text>
              <View style={styles.flex}>
                <Text style={styles.rowTitle}>{achievement.title}</Text>
                <Text style={styles.rowText}>{achievement.description}</Text>
              </View>
            </View>
          ))}
          <Text style={styles.blockTitle}>Онлайн PvP</Text>
          {profile.pvp.recent.length === 0 ? (
            <Text style={styles.muted}>Сыграй первую онлайн-дуэль во вкладке PvP.</Text>
          ) : (
            profile.pvp.recent.slice(0, 5).map((item) => (
              <View key={item.match_id} style={styles.listRow}>
                <View style={styles.flex}>
                  <Text style={styles.rowTitle}>
                    {item.opponent_nickname} · {item.score} : {item.opponent_score}
                  </Text>
                  <Text style={styles.rowText}>
                    {item.draw ? 'Ничья' : item.won ? 'Победа' : 'Поражение'} · рейтинг {item.rating_before} → {item.rating_after}
                  </Text>
                </View>
                <Text style={styles.xp}>+{item.xp_awarded} XP</Text>
              </View>
            ))
          )}
          <Text style={styles.blockTitle}>История обучения</Text>
          {profile.history.slice(0, 8).map((item) => (
            <View key={item.id} style={styles.listRow}>
              <View style={styles.flex}>
                <Text style={styles.rowTitle}>{item.title}</Text>
              </View>
              {item.xp_delta > 0 ? <Text style={styles.xp}>+{item.xp_delta} XP</Text> : null}
            </View>
          ))}
        </View>
      )}

      {tab === 'dictionary' && (
        <View style={styles.section}>
          <Text style={styles.blockTitle}>Hacker Dictionary · {filteredTerms.length} терминов</Text>
          <Text style={styles.label}>
            Открыт уровень {profile.unlocked_level}:{' '}
            {content.learning_levels.find((lvl) => lvl.level === profile.unlocked_level)?.title}
          </Text>
          <Text style={styles.muted}>
            Повышай уровень карточками «Выучено» или пройди проверку знаний ниже.
          </Text>
          <View style={styles.detailCard}>
            <Text style={styles.label}>Проверка уровня знаний</Text>
            {content.learning_levels.map((level) => (
              <Text
                key={level.level}
                style={[styles.rowText, level.level <= profile.unlocked_level ? styles.ok : undefined]}
              >
                {level.level <= profile.unlocked_level ? '✓' : '○'} Уровень {level.level} · {level.title}
              </Text>
            ))}
            {availableLevelChecks.length === 0 ? (
              <Text style={styles.muted}>Все доступные проверки уровня уже пройдены.</Text>
            ) : (
              availableLevelChecks.map((check) => (
                <Pressable
                  key={check.level}
                  style={styles.listRow}
                  onPress={() => {
                    setLevelCheckLevel(check.level);
                    setLevelCheckChoice(null);
                    setLevelCheckResult(null);
                  }}
                >
                  <View style={styles.flex}>
                    <Text style={styles.rowTitle}>{check.title}</Text>
                    <Text style={styles.rowText}>
                      Откроет уровень {check.level} · +{check.xp_reward} XP
                    </Text>
                  </View>
                  <Text style={styles.status}>Пройти</Text>
                </Pressable>
              ))
            )}
          </View>
          {selectedLevelCheck ? (
            <View style={styles.detailCard}>
              <Text style={styles.kicker}>
                // ПРОВЕРКА ЗНАНИЙ · УРОВЕНЬ {selectedLevelCheck.level}
              </Text>
              <Text style={styles.blockTitle}>{selectedLevelCheck.title}</Text>
              <Text style={styles.label}>{selectedLevelCheck.question}</Text>
              {selectedLevelCheck.options.map((option, index) => {
                const chosen = levelCheckChoice === option.id;
                const isCorrect =
                  Boolean(levelCheckResult?.correct) &&
                  levelCheckResult?.correct_option_id === option.id;
                const isWrong = Boolean(levelCheckResult && !levelCheckResult.correct) && chosen;
                return (
                  <Pressable
                    key={option.id}
                    style={[
                      styles.option,
                      chosen && styles.optionSelected,
                      isCorrect && styles.optionCorrect,
                      isWrong && styles.optionWrong,
                    ]}
                    disabled={busy || Boolean(levelCheckResult?.correct)}
                    onPress={() => {
                      setLevelCheckChoice(option.id);
                      setLevelCheckResult(null);
                    }}
                  >
                    <Text style={styles.optionText}>
                      {String.fromCharCode(65 + index)}. {option.text}
                    </Text>
                  </Pressable>
                );
              })}
              {levelCheckResult ? (
                <Text style={[styles.result, levelCheckResult.correct ? styles.ok : styles.bad]}>
                  {levelCheckResult.message}
                  {levelCheckResult.correct
                    ? `
Открыт уровень: ${levelCheckResult.unlocked_level}`
                    : `
Правильный ответ: ${levelCheckResult.correct_display ?? ''}`}
                  {levelCheckResult.explanation ? `
${levelCheckResult.explanation}` : ''}
                </Text>
              ) : null}
              <Pressable
                style={[
                  styles.primaryButton,
                  (levelCheckChoice === null || busy || Boolean(levelCheckResult?.correct)) &&
                    styles.disabled,
                ]}
                disabled={
                  levelCheckChoice === null || busy || Boolean(levelCheckResult?.correct)
                }
                onPress={() => void checkLevel()}
              >
                <Text style={styles.primaryButtonText}>Проверить знания</Text>
              </Pressable>
              <Pressable
                style={styles.linkButton}
                onPress={() => {
                  setLevelCheckLevel(null);
                  setLevelCheckChoice(null);
                  setLevelCheckResult(null);
                }}
              >
                <Text style={styles.linkText}>
                  {levelCheckResult?.correct ? 'Отлично! К словарю' : 'Закрыть проверку'}
                </Text>
              </Pressable>
            </View>
          ) : null}
          <TextInput
            style={styles.input}
            value={search}
            onChangeText={setSearch}
            placeholder="Поиск термина…"
            placeholderTextColor="#5f6b8e"
          />
          {[...filteredTerms]
            .sort((a, b) => a.learning_level - b.learning_level)
            .map((term) => {
              const status = cardMap.get(term.id)?.status ?? 'new';
              const locked = term.learning_level > profile.unlocked_level;
              return (
                <Pressable
                  key={term.id}
                  style={[styles.listRow, locked && styles.lockedRow]}
                  disabled={locked}
                  onPress={() => openTerm(term.id)}
                >
                  <View style={styles.flex}>
                    <Text style={styles.rowTitle}>{term.term}</Text>
                    <Text style={styles.rowText}>
                      {term.translation} · {term.learning_level} · {term.level_title}
                    </Text>
                  </View>
                  <Text style={styles.status}>
                    {locked ? `Закрыто до ур. ${term.learning_level}` : STATUS_LABEL[status]}
                  </Text>
                </Pressable>
              );
            })}
        </View>
      )}

      {tab === 'vault' && (
        <View style={styles.section}>
          <Text style={styles.blockTitle}>
            Knowledge Vault · изучено {profile.stats.cards_mastered} из {profile.stats.cards_unlocked}
          </Text>
          {profile.cards.length === 0 ? (
            <Text style={styles.muted}>Карточек пока нет — открой первую в словаре.</Text>
          ) : (
            profile.cards.map((card) => {
              const term = termMap.get(card.term_id);
              if (!term) return null;
              return (
                <View key={card.term_id} style={styles.listRow}>
                  <View style={styles.flex}>
                    <Text style={styles.rowTitle}>
                      {term.term} · {term.translation}
                    </Text>
                    <Text style={styles.rowText}>{STATUS_LABEL[card.status]}</Text>
                  </View>
                  <Pressable style={styles.smallButton} onPress={() => openTerm(term.id)}>
                    <Text style={styles.smallButtonText}>Повторить</Text>
                  </Pressable>
                  <Pressable
                    style={styles.smallButton}
                    onPress={() => void setCardStatus(card.term_id, card.status === 'mastered' ? 'learning' : 'mastered')}
                  >
                    <Text style={styles.smallButtonText}>
                      {card.status === 'mastered' ? 'Изучаю' : 'Выучено'}
                    </Text>
                  </Pressable>
                </View>
              );
            })
          )}
        </View>
      )}

      {tab === 'academy' && (
        <View style={styles.section}>
          {selectedLesson ? (
            <View style={styles.detailCard}>
              <Text style={styles.blockTitle}>{selectedLesson.title}</Text>
              <Text style={styles.muted}>{selectedLesson.explanation}</Text>
              {selectedLesson.examples.map((example) => (
                <Text key={example} style={styles.example}>• {example}</Text>
              ))}
              <Text style={styles.label}>Мини-тест: {selectedLesson.question}</Text>
              {selectedLesson.options.map((option, index) => (
                <Pressable
                  key={option.id}
                  style={[
                    styles.option,
                    lessonChoice === option.id && styles.optionSelected,
                    Boolean(lessonResult?.correct) &&
                      lessonResult?.correct_option_id === option.id &&
                      styles.optionCorrect,
                    Boolean(lessonResult && !lessonResult.correct) &&
                      lessonChoice === option.id &&
                      styles.optionWrong,
                  ]}
                  disabled={Boolean(lessonResult?.correct) || busy}
                  onPress={() => {
                    setLessonChoice(option.id);
                    setLessonResult(null);
                  }}
                >
                  <Text style={styles.optionText}>
                    {String.fromCharCode(65 + index)}. {option.text}
                  </Text>
                </Pressable>
              ))}
              {lessonResult ? (
                <Text style={[styles.result, lessonResult.correct ? styles.ok : styles.bad]}>
                  {lessonResult.message}
                  {!lessonResult.correct
                    ? ` Правильный ответ: ${lessonResult.correct_display ?? ''}`
                    : ''}
                </Text>
              ) : null}
              <Pressable
                style={styles.primaryButton}
                disabled={lessonChoice === null || busy || Boolean(lessonResult?.correct)}
                onPress={() => void completeLesson()}
              >
                <Text style={styles.primaryButtonText}>Проверить и завершить урок</Text>
              </Pressable>
              <Pressable style={styles.linkButton} onPress={() => setSelectedLessonId(null)}>
                <Text style={styles.linkText}>← К списку уроков</Text>
              </Pressable>
            </View>
          ) : (
            content.modules.map((module) => (
              <View key={module.id} style={styles.detailCard}>
                <Text style={styles.blockTitle}>
                  {module.icon} · {module.title}
                </Text>
                <Text style={styles.muted}>{module.subtitle}</Text>
                {module.lessons.map((lesson: AcademyLesson) => (
                  <Pressable
                    key={lesson.id}
                    style={styles.listRow}
                    onPress={() => {
                      setSelectedLessonId(lesson.id);
                      setLessonChoice(null);
                      setLessonResult(null);
                    }}
                  >
                    <View style={styles.flex}>
                      <Text style={styles.rowTitle}>{lesson.title}</Text>
                      <Text style={styles.rowText}>{lesson.summary}</Text>
                    </View>
                    <Text style={styles.status}>{completedLessons.has(lesson.id) ? 'Пройдено' : '+0 XP'}</Text>
                  </Pressable>
                ))}
              </View>
            ))
          )}
        </View>
      )}

      {tab === 'missions' && (
        <View style={styles.section}>
          {selectedMission ? (
            <View style={styles.detailCard}>
              <Text style={styles.kicker}>// CYBER MISSION · +{selectedMission.xp_reward} XP</Text>
              <Text style={styles.blockTitle}>{selectedMission.title}</Text>
              <Text style={styles.muted}>{selectedMission.story}</Text>
              <Text style={styles.label}>Цель: {selectedMission.goal}</Text>
              <Text style={styles.muted}>{selectedMission.theory}</Text>
              <Text style={styles.scenario}>{selectedMission.task.scenario}</Text>
              <Text style={styles.label}>{selectedMission.task.prompt}</Text>
              {selectedMission.task.kind === 'text_input' ? (
                <TextInput
                  style={styles.input}
                  value={missionText}
                  onChangeText={(value) => {
                    setMissionText(value);
                    setMissionResult(null);
                  }}
                  placeholder={selectedMission.task.placeholder ?? 'Ответ'}
                  placeholderTextColor="#5f6b8e"
                  editable={!missionResult?.correct && !busy}
                />
              ) : (
                (selectedMission.task.options ?? []).map((option, index) => {
                  const selected =
                    selectedMission.task.kind === 'multi_select'
                      ? missionMulti.includes(option.id)
                      : missionChoice === option.id;
                  const isWrong = Boolean(missionResult && !missionResult.correct) && selected;
                  return (
                    <Pressable
                      key={option.id}
                      style={[
                        styles.option,
                        selected && styles.optionSelected,
                        isWrong && styles.optionWrong,
                      ]}
                      disabled={Boolean(missionResult?.correct) || busy}
                      onPress={() => {
                        setMissionResult(null);
                        if (selectedMission.task.kind === 'multi_select') {
                          setMissionMulti((current) =>
                            current.includes(option.id)
                              ? current.filter((item) => item !== option.id)
                              : [...current, option.id],
                          );
                        } else {
                          setMissionChoice(option.id);
                        }
                      }}
                    >
                      <Text style={styles.optionText}>
                        {selectedMission.task.kind === 'multi_select'
                          ? `${selected ? '✓ ' : '+ '}${option.text}`
                          : `${String.fromCharCode(65 + index)}. ${option.text}`}
                      </Text>
                    </Pressable>
                  );
                })
              )}
              {missionResult ? (
                <Text style={[styles.result, missionResult.correct ? styles.ok : styles.bad]}>
                  {missionResult.message} {missionResult.explanation}
                </Text>
              ) : null}
              <Pressable
                style={styles.primaryButton}
                disabled={busy || Boolean(missionResult?.correct)}
                onPress={() => void completeMission()}
              >
                <Text style={styles.primaryButtonText}>Проверить решение</Text>
              </Pressable>
              <Pressable style={styles.linkButton} onPress={() => setSelectedMissionId(null)}>
                <Text style={styles.linkText}>← К списку миссий</Text>
              </Pressable>
            </View>
          ) : (
            content.missions.map((mission: AcademyMission) => (
              <Pressable
                key={mission.id}
                style={styles.listRow}
                onPress={() => {
                  setSelectedMissionId(mission.id);
                  setMissionChoice(null);
                  setMissionMulti([]);
                  setMissionText('');
                  setMissionResult(null);
                }}
              >
                <View style={styles.flex}>
                  <Text style={styles.rowTitle}>{mission.title}</Text>
                  <Text style={styles.rowText}>
                    {mission.subtitle} · +{mission.xp_reward} XP
                  </Text>
                </View>
                <Text style={styles.status}>
                  {completedMissions.has(mission.id) ? 'Пройдено' : 'Открыть'}
                </Text>
              </Pressable>
            ))
          )}
        </View>
      )}

      {tab === 'review' && (
        <View style={styles.section}>
          {!review ? (
            <Text style={styles.muted}>Загружаем план повторения…</Text>
          ) : (
            <>
              <Text style={styles.blockTitle}>Карточки к повторению ({review.due_cards.length})</Text>
              {review.due_cards.map((termId) => {
                const term = termMap.get(termId);
                return term ? (
                  <Pressable key={termId} style={styles.listRow} onPress={() => openTerm(termId)}>
                    <Text style={styles.rowTitle}>{term.term} · {term.translation}</Text>
                    <Text style={styles.status}>Повторить</Text>
                  </Pressable>
                ) : null;
              })}
              <Text style={styles.blockTitle}>Работа над ошибками ({review.error_terms.length})</Text>
              {review.error_terms.map((termId) => {
                const term = termMap.get(termId);
                return term ? (
                  <Pressable key={termId} style={styles.listRow} onPress={() => openTerm(termId)}>
                    <Text style={styles.rowTitle}>{term.term}</Text>
                    <Text style={styles.status}>Ошибка</Text>
                  </Pressable>
                ) : null;
              })}
              <Text style={styles.blockTitle}>Рекомендации</Text>
              {review.recommended_terms.map((termId) => {
                const term = termMap.get(termId);
                return term ? (
                  <Pressable key={termId} style={styles.listRow} onPress={() => openTerm(termId)}>
                    <View style={styles.flex}>
                      <Text style={styles.rowTitle}>{term.term}</Text>
                      <Text style={styles.rowText}>{term.category}</Text>
                    </View>
                    <Text style={styles.status}>Изучить</Text>
                  </Pressable>
                ) : null;
              })}
            </>
          )}
        </View>
      )}

      {tab === 'leaderboard' && (
        <View style={styles.section}>
          <Text style={styles.blockTitle}>Таблица лидеров</Text>
          <Text style={styles.muted}>
            Реальные профили этого SaltTalk-сервера. Сортировка по опыту, затем по PvP-рейтингу.
          </Text>
          {!leaderboard ? (
            <Text style={styles.muted}>Загружаем рейтинг…</Text>
          ) : (
            leaderboard.entries.map((entry) => (
              <View
                key={`${entry.position}-${entry.nickname}`}
                style={[styles.listRow, entry.is_current && styles.currentRow]}
              >
                <Text style={styles.rank}>#{entry.position}</Text>
                <View style={styles.flex}>
                  <Text style={styles.rowTitle}>
                    {entry.nickname} {entry.is_current ? '· ты' : ''}
                  </Text>
                  <Text style={styles.rowText}>
                    {entry.rank_title} · XP {entry.xp} · PvP {entry.pvp_rating}
                  </Text>
                  <Text style={styles.rowText}>
                    Победы {entry.pvp_wins} · Поражения {entry.pvp_losses} · Ничьи {entry.pvp_draws}
                  </Text>
                </View>
              </View>
            ))
          )}
        </View>
      )}

      {tab === 'arena' && (
        <View style={styles.section}>
          <Text style={styles.kicker}>// HACKER ARENA · VS BOT</Text>
          <Text style={styles.blockTitle}>Hacker Arena VS BOT</Text>
          <Text style={styles.muted}>
            Полноценная тренировочная арена на серверном lifecycle: Easy, Normal и Hard;
            Word Hack, Code Breaker, Sentence Hack и Mixed. Сервер выдаёт задания, следит за
            таймером 30 секунд, считает очки и начисляет XP, карточки и достижения.
          </Text>
          <Pressable
            style={styles.primaryButton}
            onPress={() => {
              setArenaTrial(false);
              setArenaOpen(true);
            }}
          >
            <Text style={styles.primaryButtonText}>Открыть Hacker Arena VS BOT</Text>
          </Pressable>
          <Text style={styles.muted}>
            Активный матч сохраняется на сервере и восстанавливается при возвращении или потере соединения.
          </Text>
        </View>
      )}

      {tab === 'pvp' && (
        <PvpPanel
          clientId={clientId}
          onProfileRefresh={refreshProfile}
          onStartBot={() => {
            setArenaTrial(false);
            setArenaOpen(true);
          }}
        />
      )}

      <Modal visible={experienceMode !== null} animationType="slide" transparent onRequestClose={() => setExperienceMode(null)}>
        <View style={styles.modalBackdrop}>
          <View style={styles.modalCard}>
            <ScrollView showsVerticalScrollIndicator={false}>
              {experienceMode === 'howto' ? (
                <View style={styles.section}>
                  <Text style={styles.kicker}>// КАК ИГРАТЬ?</Text>
                  <Text style={styles.blockTitle}>Правила Secret Network Academy</Text>
                  <Text style={styles.muted}>
                    Солёный язык: после каждой русской гласной добавляется «с» и та же гласная.
                    Согласные, пробелы, знаки, цифры и эмодзи не меняются.
                  </Text>
                  <Text style={styles.example}>мама → масамаса · кот → косот</Text>
                  <Text style={styles.example}>
                    Обратно: масамаса → мама. Тройка «гласная + с + та же гласная» сворачивается в одну гласную.
                  </Text>
                  <Text style={styles.muted}>
                    Hacker Arena: 6 раундов, +100 очков за верный ответ, штраф −25 за ошибку или
                    истёкшее время, 30 секунд на раунд, серия верных ответов даёт бонус XP. Победа —
                    если итоговый счёт не меньше счёта тренировочного бота. Бот — учебный соперник.
                  </Text>
                  <Pressable
                    style={styles.primaryButton}
                    onPress={() => {
                      setExperienceMode('onboarding');
                      setExpStep(1);
                      setTrainingChoice(null);
                      setTrainingResult(null);
                      setTrainingVerified(false);
                    }}
                  >
                    <Text style={styles.primaryButtonText}>Пройти обучение заново</Text>
                  </Pressable>
                  <Pressable style={styles.linkButton} onPress={() => setExperienceMode(null)}>
                    <Text style={styles.linkText}>Закрыть</Text>
                  </Pressable>
                </View>
              ) : (
                <View style={styles.section}>
                  <Text style={styles.kicker}>// FIRST AGENT EXPERIENCE · ШАГ {expStep} / 10</Text>
                  <Text style={styles.blockTitle}>
                    {expStep === 1 && 'Приветствие кота-наставника'}
                    {expStep === 2 && 'Что такое SaltTalk'}
                    {expStep === 3 && 'Что такое солёный язык'}
                    {expStep === 4 && 'Как работают правила'}
                    {expStep === 5 && 'Пример из переводчика'}
                    {expStep === 6 && 'Обратная расшифровка'}
                    {expStep === 7 && 'Первая тренировочная задача'}
                    {expStep === 8 && 'Правила Hacker Arena'}
                    {expStep === 9 && 'Пробный матч с ботом'}
                    {expStep === 10 && 'Первое достижение'}
                  </Text>
                  {expStep === 1 && <Text style={styles.muted}>Привет, агент! Я кот Анонимус. Здесь ты изучишь солёный язык, IT-термины и потренируешься на арене. Всё безопасно и создано для обучения.</Text>}
                  {expStep === 2 && <Text style={styles.muted}>SaltTalk — переводчик и игровая академия. Обычный русский текст превращается в солёный по простому правилу и расшифровывается обратно.</Text>}
                  {expStep === 3 && <Text style={styles.muted}>Солёный язык звучит как «масамаса». Это строгое правило для русских гласных, а не случайный набор букв.</Text>}
                  {expStep === 4 && <Text style={styles.muted}>После каждой русской гласной (а, е, ё, и, о, у, ы, э, ю, я) добавляется «с» и та же гласная. Согласные, пробелы, знаки, цифры и эмодзи не меняются. Например: Привет! → Присивесет!</Text>}
                  {expStep === 5 && <Text style={styles.example}>{expSalty ? `Мама мыла раму! → ${expSalty}` : 'Запрашиваем пример через API переводчика…'}</Text>}
                  {expStep === 6 && <Text style={styles.example}>{expDecoded ? `${expSalty} → ${expDecoded}` : 'Расшифровываем через API…'}</Text>}
                  {expStep === 7 && (
                    <View style={styles.section}>
                      <Text style={styles.muted}>
                        Как звучит слово «кот» на солёном языке? Выбери вариант — сервер проверит ответ.
                      </Text>
                      {content.onboarding_training.options.map((option, index) => {
                        const chosen = trainingChoice === option.id;
                        const isCorrect = Boolean(trainingResult?.correct) && chosen;
                        const isWrong = Boolean(trainingResult && !trainingResult.correct) && chosen;
                        return (
                          <Pressable
                            key={option.id}
                            style={[
                              styles.option,
                              chosen && styles.optionSelected,
                              isCorrect && styles.optionCorrect,
                              isWrong && styles.optionWrong,
                            ]}
                            disabled={busy}
                            onPress={() => {
                              setTrainingChoice(option.id);
                              setTrainingResult(null);
                              setTrainingVerified(false);
                            }}
                          >
                            <Text style={styles.optionText}>
                              {String.fromCharCode(65 + index)}. {option.text}
                            </Text>
                          </Pressable>
                        );
                      })}
                      {trainingResult ? (
                        <Text style={[styles.result, trainingResult.correct ? styles.ok : styles.bad]}>
                          {trainingResult.correct
                            ? `Верно! «кот» → «${trainingResult.correctDisplay ?? 'косот'}».`
                            : 'Пока неверно. Прочитай правило и попробуй ещё раз.'}
                          {trainingResult.explanation ? `
${trainingResult.explanation}` : ''}
                        </Text>
                      ) : null}
                      <Pressable
                        style={[
                          styles.primaryButton,
                          (!trainingChoice || busy || Boolean(trainingResult?.correct)) && styles.disabled,
                        ]}
                        disabled={!trainingChoice || busy || Boolean(trainingResult?.correct)}
                        onPress={() => void checkTrainingAnswer()}
                      >
                        <Text style={styles.primaryButtonText}>Проверить задачу</Text>
                      </Pressable>
                    </View>
                  )}
                  {expStep === 8 && <Text style={styles.muted}>Hacker Arena: 6 раундов. +100 очков за верный ответ, штраф −25 за ошибку или истёкшее время, 30 секунд на раунд. Серия верных ответов даёт бонус XP. Победа — если счёт не меньше счёта тренировочного бота.</Text>}
                  {expStep === 9 && (
                    <View style={styles.section}>
                      <Text style={styles.muted}>
                        Пробный матч с ботом на лёгкой сложности — настоящий серверный матч Hacker Arena
                        VS BOT. Это безопасная тренировка: ошибки ничего не ломают, награды идут в профиль.
                        Побеждать необязательно — важно завершить матч.
                      </Text>
                      {profile.onboarding.trial_completed ? (
                        <Text style={styles.okResult}>Пробный матч завершён — можно продолжить обучение.</Text>
                      ) : (
                        <Text style={styles.muted}>
                          Пробный матч обязателен для завершения обучения: его можно продолжить после выхода или начать заново.
                        </Text>
                      )}
                      <Pressable
                        style={[styles.primaryButton, busy && styles.disabled]}
                        disabled={busy}
                        onPress={() => void startTrialFromOnboarding()}
                      >
                        <Text style={styles.primaryButtonText}>
                          {profile.onboarding.trial_completed ? 'Сыграть пробный матч ещё раз' : 'Сыграть пробный матч'}
                        </Text>
                      </Pressable>
                    </View>
                  )}
                  {expStep === 10 && (
                    <Text style={styles.muted}>
                      Ты прошёл знакомство! Получи первое достижение «Первые шаги агента» и бонусный опыт.
                      Награда начисляется сервером один раз.
                    </Text>
                  )}
                  <View style={styles.row}>
                    {expStep > 1 && (
                      <Pressable
                        style={styles.smallButton}
                        disabled={busy}
                        onPress={() => {
                          setExpStep(expStep - 1);
                          setTrainingResult(null);
                          setTrainingChoice(null);
                          setTrainingVerified(false);
                        }}
                      >
                        <Text style={styles.smallButtonText}>← Назад</Text>
                      </Pressable>
                    )}
                    {expStep < 10 ? (
                      <Pressable
                        style={[
                          styles.primaryButton,
                          (busy ||
                            (expStep === 7 && !trainingVerified) ||
                            (expStep === 9 && !profile.onboarding.trial_completed)) &&
                            styles.disabled,
                        ]}
                        disabled={
                          busy ||
                          (expStep === 7 && !trainingVerified) ||
                          (expStep === 9 && !profile.onboarding.trial_completed)
                        }
                        onPress={() => void nextExperience()}
                      >
                        <Text style={styles.primaryButtonText}>
                          {expStep === 9 ? 'Продолжить обучение →' : 'Далее →'}
                        </Text>
                      </Pressable>
                    ) : profile.onboarding.completed ? (
                      <Pressable style={styles.primaryButton} onPress={() => setExperienceMode(null)}>
                        <Text style={styles.primaryButtonText}>Войти в Академию</Text>
                      </Pressable>
                    ) : (
                      <Pressable
                        style={[styles.primaryButton, busy && styles.disabled]}
                        disabled={busy}
                        onPress={() => void nextExperience()}
                      >
                        <Text style={styles.primaryButtonText}>Получить достижение</Text>
                      </Pressable>
                    )}
                  </View>
                  <Pressable style={styles.linkButton} disabled={busy} onPress={() => void skipOnboarding()}>
                    <Text style={styles.linkText}>Пропустить обучение</Text>
                  </Pressable>
                </View>
              )}
            </ScrollView>
          </View>
        </View>
      </Modal>

      <Modal visible={arenaOpen} animationType="slide" onRequestClose={closeArena}>
        <SafeAreaView style={styles.arenaModalSafe} edges={['top', 'left', 'right']}>
          <BotArenaPanel
            clientId={clientId}
            trial={arenaTrial}
            onExit={closeArena}
            onProfileRefresh={refreshProfile}
          />
        </SafeAreaView>
      </Modal>

      {selectedTerm && (
        <View style={styles.detailCard}>
          <Text style={styles.kicker}>
            // {selectedTerm.category} · {DIFFICULTY[selectedTerm.difficulty]}
          </Text>
          <Text style={styles.blockTitle}>
            {selectedTerm.term} · {selectedTerm.translation}
          </Text>
          {selectedTerm.abbreviation ? (
            <Text style={styles.muted}>Расшифровка: {selectedTerm.abbreviation}</Text>
          ) : null}
          <Text style={styles.muted}>{selectedTerm.explanation}</Text>
          <Text style={styles.example}>Пример: {selectedTerm.example}</Text>
          <Text style={styles.label}>Контрольный вопрос: {selectedTerm.question}</Text>
          {selectedTerm.options.map((option, index) => (
            <Pressable
              key={option.id}
              style={[
                styles.option,
                termChoice === option.id && styles.optionSelected,
                Boolean(termResult?.correct) &&
                  termResult?.correct_option_id === option.id &&
                  styles.optionCorrect,
                Boolean(termResult && !termResult.correct) &&
                  termChoice === option.id &&
                  styles.optionWrong,
              ]}
              disabled={busy || Boolean(termResult?.correct)}
              onPress={() => {
                setTermChoice(option.id);
                setTermResult(null);
              }}
            >
              <Text style={styles.optionText}>
                {String.fromCharCode(65 + index)}. {option.text}
              </Text>
            </Pressable>
          ))}
          {termResult ? (
            <Text style={[styles.result, termResult.correct ? styles.ok : styles.bad]}>
              {termResult.message}
              {!termResult.correct
                ? ` Правильный ответ: ${termResult.correct_display ?? ''}`
                : ''}
            </Text>
          ) : null}
          <Pressable
            style={styles.primaryButton}
            disabled={termChoice === null || busy || Boolean(termResult?.correct)}
            onPress={() => void checkTerm()}
          >
            <Text style={styles.primaryButtonText}>Проверить ответ</Text>
          </Pressable>
          <Pressable style={styles.linkButton} onPress={() => setSelectedTermId(null)}>
            <Text style={styles.linkText}>Закрыть карточку</Text>
          </Pressable>
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  panel: {
    marginHorizontal: 14,
    marginBottom: 16,
    padding: 16,
    borderRadius: 22,
    backgroundColor: '#070a14',
    borderWidth: 1.5,
    borderColor: 'rgba(34,211,238,0.32)',
    gap: 10,
  },
  flex: { flex: 1, minWidth: 0 },
  headerRow: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  row: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  kicker: { fontSize: 10, lineHeight: 14, fontWeight: '900', letterSpacing: 0.8, color: '#a3e635' },
  title: { fontSize: 18, fontWeight: '900', color: '#ffffff' },
  muted: { fontSize: 12.5, lineHeight: 18.5, color: '#b3bddc' },
  notice: {
    padding: 9,
    borderRadius: 11,
    backgroundColor: 'rgba(163,230,53,0.12)',
    borderWidth: 1,
    borderColor: 'rgba(163,230,53,0.35)',
    color: '#ecfccb',
    fontSize: 12,
    fontWeight: '700',
  },
  error: { color: '#f9a8d4', fontSize: 13 },
  okResult: { color: '#bef264', fontSize: 12, lineHeight: 18, fontWeight: '700' },
  tabs: { gap: 6, paddingVertical: 2 },
  tab: {
    paddingHorizontal: 12,
    paddingVertical: 8,
    borderRadius: 999,
    borderWidth: 1,
    borderColor: 'rgba(139,92,246,0.3)',
    backgroundColor: '#0b1122',
  },
  tabActive: { backgroundColor: 'rgba(34,211,238,0.16)', borderColor: '#22d3ee' },
  tabText: { fontSize: 12, fontWeight: '800', color: '#aab4d6' },
  tabTextActive: { color: '#ffffff' },
  section: { gap: 8 },
  blockTitle: { marginTop: 6, fontSize: 14, fontWeight: '900', color: '#ffffff' },
  label: { fontSize: 12, fontWeight: '800', color: '#67e8f9' },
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
  primaryButton: {
    paddingHorizontal: 14,
    paddingVertical: 11,
    borderRadius: 12,
    backgroundColor: '#0e7490',
    alignItems: 'center',
  },
  primaryButtonText: { color: '#ffffff', fontSize: 12.5, fontWeight: '900' },
  smallButton: {
    minHeight: 44,
    minWidth: 44,
    paddingHorizontal: 11,
    paddingVertical: 8,
    borderRadius: 11,
    borderWidth: 1,
    borderColor: 'rgba(34,211,238,0.35)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  smallButtonText: { fontSize: 10.5, fontWeight: '800', color: '#67e8f9' },
  linkButton: { minHeight: 44, paddingVertical: 8, justifyContent: 'center' },
  linkText: { fontSize: 12, fontWeight: '800', color: '#67e8f9' },
  statGrid: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  dailyBonus: {
    marginTop: 6,
    padding: 10,
    borderRadius: 12,
    gap: 3,
    backgroundColor: 'rgba(139,92,246,0.1)',
    borderWidth: 1,
    borderColor: 'rgba(139,92,246,0.32)',
  },
  statCard: {
    width: '31%',
    padding: 9,
    borderRadius: 11,
    backgroundColor: '#0b1122',
    borderWidth: 1,
    borderColor: 'rgba(139,92,246,0.22)',
  },
  statLabel: { fontSize: 9.5, color: '#9aa4c7' },
  statValue: { marginTop: 2, fontSize: 16, fontWeight: '900', color: '#ffffff' },
  listRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    padding: 10,
    borderRadius: 12,
    backgroundColor: '#0b1122',
    borderWidth: 1,
    borderColor: 'rgba(255,255,255,0.06)',
  },
  listRowDone: { borderColor: 'rgba(163,230,53,0.32)' },
  rowIcon: { fontSize: 14, color: '#bef264' },
  rowTitle: { fontSize: 12.5, fontWeight: '800', color: '#ffffff' },
  rowText: { marginTop: 2, fontSize: 10.5, lineHeight: 15, color: '#9aa4c7' },
  status: { fontSize: 10, fontWeight: '800', color: '#bef264' },
  xp: { fontSize: 10.5, fontWeight: '800', color: '#67e8f9' },
  detailCard: {
    gap: 8,
    padding: 12,
    borderRadius: 14,
    backgroundColor: '#0b1122',
    borderWidth: 1,
    borderColor: 'rgba(34,211,238,0.26)',
  },
  example: { fontSize: 11.5, lineHeight: 16, color: '#cbd5e1' },
  scenario: {
    padding: 10,
    borderRadius: 10,
    backgroundColor: '#050711',
    borderWidth: 1,
    borderColor: 'rgba(34,211,238,0.2)',
    fontSize: 11,
    lineHeight: 16,
    color: '#cbd5e1',
  },
  option: {
    minHeight: 44,
    padding: 12,
    borderRadius: 11,
    backgroundColor: '#111a33',
    borderWidth: 1,
    borderColor: 'rgba(139,92,246,0.26)',
  },
  optionSelected: { borderColor: '#22d3ee', backgroundColor: 'rgba(34,211,238,0.12)' },
  optionCorrect: { borderColor: '#a3e635', backgroundColor: 'rgba(163,230,53,0.12)' },
  optionWrong: { borderColor: '#f472b6', backgroundColor: 'rgba(244,114,182,0.12)' },
  disabled: { opacity: 0.45 },
  optionText: { fontSize: 12.5, lineHeight: 18, color: '#e2e8f0' },
  result: { fontSize: 11.5, lineHeight: 16, fontWeight: '700' },
  ok: { color: '#bef264' },
  bad: { color: '#f9a8d4' },
  lockedRow: { opacity: 0.55 },
  currentRow: { borderColor: 'rgba(34,211,238,0.45)', backgroundColor: 'rgba(34,211,238,0.08)' },
  rank: { fontSize: 13, fontWeight: '900', color: '#bef264', width: 32 },
  modalBackdrop: {
    flex: 1,
    backgroundColor: 'rgba(2,3,8,0.82)',
    justifyContent: 'center',
    padding: 16,
  },
  modalCard: {
    maxHeight: '88%',
    padding: 16,
    borderRadius: 20,
    backgroundColor: '#0b1122',
    borderWidth: 1.5,
    borderColor: 'rgba(34,211,238,0.35)',
  },
  arenaModalSafe: { flex: 1, backgroundColor: '#070a14' },
});
