import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';

import type {
  AcademyBotMatchState,
  AcademyBotQuestion,
  AcademyContent,
  AcademyProfile,
} from '@salttalk/contracts';

import { academyErrorMessage, ensureAcademySession } from './academy-client';
import { api } from './api';
import { Mascot } from './Mascot';
import { PvpArena } from './PvpArena';
import type { MascotState } from './Mascot';
import {
  CHALLENGE_LABEL,
  LEVEL_XP_STEP,
  MODE_INFO,
  POINTS_PER_CORRECT,
  ROUNDS_PER_MATCH,
  ROUND_SECONDS,
  levelFromXp,
  xpIntoLevel,
  xpProgressPercent,
} from './hacker-arena/game';
import type { ArenaDifficulty, GameMode, MatchResultSummary, Question } from './hacker-arena/game';
import {
  AGENT_PROFILE_ID,
  buildLeaderboard,
  createDefaultProfile,
  formatMatchDate,
} from './hacker-arena/storage';
import type { ArenaProfile, MatchRecord } from './hacker-arena/storage';
import './hacker-arena.css';

interface HackerArenaProps {
  onOpenAcademy: () => void;
  onOpenPlayground: (section: 'translator' | 'agent') => void;
}

type ArenaScreen = 'arena' | 'match' | 'result' | 'results' | 'pvp';

interface ActiveMatch {
  matchId: string;
  mode: GameMode;
  difficulty: ArenaDifficulty;
  trial: boolean;
  totalRounds: number;
  question: Question;
  index: number;
  phase: 'answering' | 'feedback';
  selectedOptionId: string | null;
  typedAnswer: string;
  lastCorrect: boolean;
  lastPoints: number;
  lastPenalty: number;
  lastTimedOut: boolean;
  lastBotCorrect: boolean;
  lastCorrectDisplay: string;
  lastExplanation: string;
  correctCount: number;
  wrongCount: number;
  roundCorrect: boolean[];
  score: number;
  botScore: number;
  streak: number;
  maxStreak: number;
  deadlineTs: number | null;
  roundSeconds: number;
}

function mapBotQuestion(question: AcademyBotQuestion): Question {
  return {
    id: question.id,
    type: question.type,
    typeLabel: question.typeLabel,
    promptTitle: question.promptTitle,
    prompt: question.prompt,
    instruction: question.instruction,
    hint: question.hint,
    explanation: '',
    answerKind: question.answerKind,
    options: question.options,
    correctOptionId: undefined,
    correctAnswer: undefined,
    correctDisplay: '',
  };
}

function mapBotState(state: AcademyBotMatchState, previous?: ActiveMatch | null): ActiveMatch {
  const sameRound =
    previous &&
    previous.matchId === state.match_id &&
    previous.index === state.round_index &&
    previous.phase === 'answering';
  const question = state.question ? mapBotQuestion(state.question) : previous?.question;
  if (!question) {
    throw new Error('Сервер не вернул задание раунда.');
  }
  const last = state.last_round;
  return {
    matchId: state.match_id,
    mode: state.mode,
    difficulty: state.difficulty,
    trial: Boolean(state.trial),
    totalRounds: state.total_rounds,
    question,
    index: state.round_index,
    phase: state.phase === 'feedback' ? 'feedback' : 'answering',
    selectedOptionId: state.phase === 'answering' ? (sameRound ? previous.selectedOptionId : null) : previous?.selectedOptionId ?? null,
    typedAnswer: state.phase === 'answering' ? (sameRound ? previous.typedAnswer : '') : previous?.typedAnswer ?? '',
    lastCorrect: Boolean(last?.correct),
    lastPoints: last?.correct ? intOrZero(last.points) : 0,
    lastPenalty: last?.penalty ?? 0,
    lastTimedOut: Boolean(last?.timed_out),
    lastBotCorrect: Boolean(last?.bot_correct),
    lastCorrectDisplay: last?.correct_display ?? '',
    lastExplanation: last?.explanation ?? '',
    correctCount: state.correct_count,
    wrongCount: state.wrong_count,
    roundCorrect: state.round_correct,
    score: state.score,
    botScore: state.bot_score,
    streak: state.streak,
    maxStreak: state.max_streak,
    deadlineTs: state.deadline_ts,
    roundSeconds: state.round_seconds,
  };
}

function intOrZero(value: unknown): number {
  return typeof value === 'number' && Number.isFinite(value) ? value : 0;
}

const OPTION_LETTERS = ['A', 'B', 'C', 'D'] as const;
const PLAY_MODES: readonly GameMode[] = ['word', 'code', 'sentence'];
const DIFFICULTY_LABEL: Record<ArenaDifficulty, string> = {
  easy: 'Лёгкий',
  normal: 'Обычный',
  hard: 'Сложный',
};
const ONBOARD_KEY = 'salttalk.arena.onboarded';

function readOnboarded(): boolean {
  try {
    return window.localStorage.getItem(ONBOARD_KEY) === '1';
  } catch {
    return true;
  }
}

function writeOnboarded(): void {
  try {
    window.localStorage.setItem(ONBOARD_KEY, '1');
  } catch {
    // ignore
  }
}

function mapAcademyProfile(academy: AcademyProfile, onboarded: boolean): ArenaProfile {
  const recent = academy.arena?.recent ?? [];
  return {
    agentId: AGENT_PROFILE_ID,
    onboarded,
    unlockedLevel: academy.unlocked_level ?? 1,
    studiedTermIds: academy.cards.map((card) => card.term_id),
    callsign: academy.nickname,
    xp: academy.xp,
    matches: academy.arena?.matches ?? 0,
    wins: academy.stats.arena_wins ?? 0,
    totalCorrect: recent.reduce((sum, item) => sum + item.correct, 0),
    totalWrong: recent.reduce((sum, item) => sum + item.wrong, 0),
    history: recent.map((item) => ({
      id: item.id,
      mode: item.mode,
      won: item.won,
      score: item.score,
      botScore: item.bot_score,
      correct: item.correct,
      wrong: item.wrong,
      xpGained: item.xp_awarded,
      playedAt: item.played_at ?? new Date().toISOString(),
    })),
  };
}

const CORRECT_MESSAGES = [
  'Отличный взлом! Так держать!',
  'Точно в цель! Сеть впечатлена.',
  'Красиво! Ещё один код пал.',
  'Именно так, агент! Продолжай.',
];

const WRONG_MESSAGES = [
  'Ой! Кот запутался в проводах… Но мы ещё взломаем!',
  'Почти! Ошибка — тоже ключ к разгадке.',
  'Мяу! Кажется, одна гласная сбежала. Попробуем дальше!',
  'Не страшно! Настоящие хакеры учатся на ошибках.',
];

function markFirstStep(): void {
  if (typeof document === 'undefined') {
    return;
  }
  document.body.classList.add('arena-mode');
}

function markLastStep(): void {
  if (typeof document === 'undefined') {
    return;
  }
  document.body.classList.remove('arena-mode');
}

function MascotMessage({
  state,
  message,
}: {
  state: MascotState;
  message: string;
}) {
  return <Mascot size="lg" state={state} message={message} />;
}

function ModeCard({
  mode,
  onPlay,
}: {
  mode: GameMode;
  onPlay: (mode: GameMode) => void;
}) {
  const info = MODE_INFO[mode];
  return (
    <article className={`arena-mode-card arena-mode-${mode}`}>
      <div className="arena-mode-top">
        <span className="arena-mode-icon" aria-hidden="true">
          {info.icon}
        </span>
        <span className="arena-mode-index">// {info.index}</span>
      </div>
      <h3 className="arena-mode-title">{info.label}</h3>
      <p className="arena-mode-desc">{info.description}</p>
      <div className="arena-mode-meta">
        <span>{ROUNDS_PER_MATCH} раундов</span>
        <span>+{POINTS_PER_CORRECT} очков за ответ</span>
      </div>
      <button
        type="button"
        className="arena-btn arena-btn-play"
        onClick={() => onPlay(mode)}
        aria-label={`${info.label} — играть`}
      >
        <span>Играть</span>
        <span aria-hidden="true">▸</span>
      </button>
    </article>
  );
}

function HistoryRow({ record }: { record: MatchRecord }) {
  return (
    <li className={`arena-history-row ${record.won ? 'is-win' : 'is-loss'}`}>
      <span className="arena-history-status" aria-hidden="true">
        {record.won ? '✓' : '✕'}
      </span>
      <div className="arena-history-main">
        <strong>{MODE_INFO[record.mode].label}</strong>
        <span>{formatMatchDate(record.playedAt)}</span>
      </div>
      <div className="arena-history-score">
        <span className="arena-history-result">{record.won ? 'Победа' : 'Поражение'}</span>
        <strong>
          {record.score} : {record.botScore}
        </strong>
      </div>
      <span className="arena-history-xp">+{record.xpGained} опыта</span>
    </li>
  );
}

function ResultScreen({
  result,
  profile,
  onPlayAgain,
  onBackToArena,
}: {
  result: MatchResultSummary;
  profile: ArenaProfile;
  onPlayAgain: () => void;
  onBackToArena: () => void;
}) {
  const level = levelFromXp(profile.xp);
  const xpIn = xpIntoLevel(profile.xp);
  const xpPercent = xpProgressPercent(profile.xp);
  const accuracy =
    result.correct + result.wrong > 0
      ? Math.round((result.correct / (result.correct + result.wrong)) * 100)
      : 0;

  return (
    <main className="arena-main arena-result-main">
      <section
        className={`arena-result-hero ${result.won ? 'is-win' : 'is-loss'}`}
        aria-labelledby="arena-result-title"
      >
        {result.won && (
          <div className="arena-confetti" aria-hidden="true">
            {Array.from({ length: 10 }, (_, index) => (
              <span key={index} />
            ))}
          </div>
        )}
        <div className="arena-result-mascot">
          <Mascot
            size="xl"
            state={result.won ? 'success' : 'failure'}
            message={
              result.won
                ? 'Победа! Сеть твоя, легенда!'
                : 'Не сдавайся! Каждая ошибка — новый ключ к успеху.'
            }
          />
        </div>
        <div className="arena-result-copy">
          <span className="arena-kicker">// МАТЧ ЗАВЕРШЁН · {MODE_INFO[result.mode].label}</span>
          <h1 id="arena-result-title" className="arena-result-title">
            {result.won ? 'ПОБЕДА' : 'ПОРАЖЕНИЕ'}
          </h1>
          <p className="arena-result-lead">
            {result.won
              ? 'Бот-Соль побеждён! Ты доказал, что секретный язык тебе по силам.'
              : 'Бот-Соль оказался чуть быстрее. Прокачай навык и вызови его снова!'}
          </p>

          <div className="arena-result-score">
            <div>
              <span>Твой счёт</span>
              <strong>{result.score}</strong>
            </div>
            <span className="arena-vs">против</span>
            <div>
              <span>Бот-Соль</span>
              <strong>{result.botScore}</strong>
            </div>
          </div>

          {result.levelUp && (
            <div className="arena-levelup" role="status">
              <span className="arena-levelup-icon" aria-hidden="true">
                ★
              </span>
              <div>
                <strong>Новый уровень: {result.newLevel}!</strong>
                <span>Ты получил доступ к новым возможностям секретной сети.</span>
              </div>
            </div>
          )}
          {result.rankUp && (
            <div className="arena-levelup" role="status">
              <span className="arena-levelup-icon" aria-hidden="true">
                ★
              </span>
              <div>
                <strong>Новый ранг: {result.rankTitle}!</strong>
                <span>Прогресс засчитан в профиле Secret Network Academy.</span>
              </div>
            </div>
          )}
          {((result.cardsUnlocked?.length ?? 0) > 0 ||
            (result.duplicateCards?.length ?? 0) > 0) && (
            <div className="arena-reward-cards" role="status">
              {(result.cardsUnlocked?.length ?? 0) > 0 && (
                <span>
                  Новые карточки в Knowledge Vault:{' '}
                  <strong>{result.cardsUnlocked?.join(', ')}</strong>
                </span>
              )}
              {(result.duplicateCards?.length ?? 0) > 0 && (
                <span>
                  Повторные карточки: {result.duplicateCards?.join(', ')} — начислен бонус XP
                </span>
              )}
            </div>
          )}
          {(result.newAchievements?.length ?? 0) > 0 && (
            <div className="arena-reward-cards" role="status">
              <span>
                Достижения: <strong>{result.newAchievements?.join(', ')}</strong>
              </span>
            </div>
          )}
        </div>
      </section>

      <section className="arena-result-stats" aria-label="Итоги матча">
        <div className="arena-stat-card">
          <span className="arena-stat-label">Очки</span>
          <strong className="arena-stat-value">{result.score}</strong>
          <span className="arena-stat-note">итоговый счёт</span>
        </div>
        <div className="arena-stat-card is-correct">
          <span className="arena-stat-label">Правильные ответы</span>
          <strong className="arena-stat-value">{result.correct}</strong>
          <span className="arena-stat-note">из {ROUNDS_PER_MATCH} раундов</span>
        </div>
        <div className="arena-stat-card is-wrong">
          <span className="arena-stat-label">Ошибки</span>
          <strong className="arena-stat-value">{result.wrong}</strong>
          <span className="arena-stat-note">точность {accuracy}%</span>
        </div>
        <div className="arena-stat-card is-xp">
          <span className="arena-stat-label">Полученный опыт</span>
          <strong className="arena-stat-value">+{result.xpGained}</strong>
          <span className="arena-stat-note">Опыт (XP)</span>
        </div>
      </section>

      <section className="arena-result-level" aria-label="Прогресс уровня">
        <div className="arena-level-row">
          <span>Уровень {level}</span>
          <span>
            Опыт (XP): {xpIn} / {LEVEL_XP_STEP}
          </span>
        </div>
        <div
          className="arena-xp-bar"
          role="progressbar"
          aria-valuemin={0}
          aria-valuemax={LEVEL_XP_STEP}
          aria-valuenow={xpIn}
          aria-label="Прогресс опыта"
        >
          <span style={{ width: `${xpPercent}%` }} />
        </div>
      </section>

      <div className="arena-result-actions">
        <button type="button" className="arena-btn arena-btn-primary" onClick={onPlayAgain}>
          Играть снова
        </button>
        <button type="button" className="arena-btn arena-btn-secondary" onClick={onBackToArena}>
          Вернуться на арену
        </button>
      </div>
    </main>
  );
}

function ResultsScreen({
  profile,
  onBack,
  onStartBattle,
  onPlayMode,
}: {
  profile: ArenaProfile;
  onBack: () => void;
  onStartBattle: () => void;
  onPlayMode: (mode: GameMode) => void;
}) {
  const level = levelFromXp(profile.xp);
  const xpIn = xpIntoLevel(profile.xp);
  const xpPercent = xpProgressPercent(profile.xp);
  const totalAnswers = profile.totalCorrect + profile.totalWrong;
  const accuracy = totalAnswers > 0 ? Math.round((profile.totalCorrect / totalAnswers) * 100) : 0;
  const leaderboard = buildLeaderboard(profile);
  const winRate = profile.matches > 0 ? Math.round((profile.wins / profile.matches) * 100) : 0;

  return (
    <main className="arena-main arena-results-main">
      <div className="arena-screen-head">
        <button type="button" className="arena-back-btn" onClick={onBack}>
          ← Вернуться на арену
        </button>
        <span className="arena-kicker">// АРХИВ АГЕНТА</span>
      </div>

      <div className="arena-page-title-row">
        <div>
          <h1 className="arena-page-title">Мои результаты</h1>
          <p className="arena-page-subtitle">
            Профиль #{profile.agentId} · «{profile.callsign}» · история матчей и рейтинг хакеров
          </p>
        </div>
        <button type="button" className="arena-btn arena-btn-primary" onClick={onStartBattle}>
          Начать битву
        </button>
      </div>

      <section className="arena-results-grid" aria-label="Статистика игрока">
        <div className="arena-stat-card">
          <span className="arena-stat-label">Уровень</span>
          <strong className="arena-stat-value">{level}</strong>
          <span className="arena-stat-note">текущий ранг</span>
        </div>
        <div className="arena-stat-card is-xp">
          <span className="arena-stat-label">Опыт (XP)</span>
          <strong className="arena-stat-value">{profile.xp}</strong>
          <span className="arena-stat-note">
            до следующего уровня: {LEVEL_XP_STEP - xpIn}
          </span>
        </div>
        <div className="arena-stat-card is-correct">
          <span className="arena-stat-label">Победы</span>
          <strong className="arena-stat-value">{profile.wins}</strong>
          <span className="arena-stat-note">{winRate}% от всех матчей</span>
        </div>
        <div className="arena-stat-card">
          <span className="arena-stat-label">Матчи</span>
          <strong className="arena-stat-value">{profile.matches}</strong>
          <span className="arena-stat-note">сыграно битв</span>
        </div>
        <div className="arena-stat-card">
          <span className="arena-stat-label">Точность</span>
          <strong className="arena-stat-value">{accuracy}%</strong>
          <span className="arena-stat-note">
            {profile.totalCorrect} верных · {profile.totalWrong} ошибок
          </span>
        </div>
      </section>

      <section className="arena-result-level" aria-label="Прогресс уровня">
        <div className="arena-level-row">
          <span>Уровень {level}</span>
          <span>
            Опыт (XP): {xpIn} / {LEVEL_XP_STEP}
          </span>
        </div>
        <div
          className="arena-xp-bar"
          role="progressbar"
          aria-valuemin={0}
          aria-valuemax={LEVEL_XP_STEP}
          aria-valuenow={xpIn}
          aria-label="Прогресс опыта"
        >
          <span style={{ width: `${xpPercent}%` }} />
        </div>
      </section>

      <div className="arena-results-columns">
        <section className="arena-panel" aria-labelledby="arena-history-title">
          <div className="arena-panel-head">
            <h2 id="arena-history-title">История матчей</h2>
            <span className="arena-panel-count">{profile.history.length}</span>
          </div>
          {profile.history.length === 0 ? (
            <p className="arena-empty">
              Здесь появится история твоих битв. Нажми «Начать битву» и проверь силы!
            </p>
          ) : (
            <ul className="arena-history-list">
              {profile.history.slice(0, 15).map((record) => (
                <HistoryRow key={record.id} record={record} />
              ))}
            </ul>
          )}
        </section>

        <section className="arena-panel" aria-labelledby="arena-leaderboard-title">
          <div className="arena-panel-head">
            <h2 id="arena-leaderboard-title">Рейтинг хакеров</h2>
            <span className="arena-panel-tag">локальная сеть</span>
          </div>
          <div className="arena-leaderboard-wrap">
            <table className="arena-leaderboard">
              <thead>
                <tr>
                  <th scope="col">#</th>
                  <th scope="col">Хакер</th>
                  <th scope="col">Уровень</th>
                  <th scope="col">Опыт</th>
                  <th scope="col">Победы</th>
                </tr>
              </thead>
              <tbody>
                {leaderboard.map((row) => (
                  <tr key={`${row.name}-${row.isPlayer ? 'player' : 'bot'}`} className={row.isPlayer ? 'is-player' : undefined}>
                    <td>{row.rank}</td>
                    <td>
                      {row.name}
                      {row.isPlayer && <span className="arena-you">ты</span>}
                    </td>
                    <td>{row.level}</td>
                    <td>{row.xp}</td>
                    <td>{row.wins}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      </div>

      <section className="arena-panel arena-quick-play" aria-label="Быстрый старт">
        <div>
          <h2>Выбери испытание</h2>
          <p>Тренируй нужный навык или сразу вызови бота на смешанную битву.</p>
        </div>
        <div className="arena-quick-actions">
          {PLAY_MODES.map((mode) => (
            <button
              key={mode}
              type="button"
              className={`arena-btn arena-btn-ghost arena-btn-${mode}`}
              onClick={() => onPlayMode(mode)}
            >
              {MODE_INFO[mode].label}
            </button>
          ))}
        </div>
      </section>
    </main>
  );
}

function MatchScreen({
  match,
  timeLeft,
  busy,
  showHint,
  onToggleHint,
  onSelectOption,
  onTypeAnswer,
  onConfirm,
  onNext,
  onLeave,
  onRestart,
}: {
  match: ActiveMatch;
  timeLeft: number;
  busy: boolean;
  showHint: boolean;
  onToggleHint: () => void;
  onSelectOption: (optionId: string) => void;
  onTypeAnswer: (value: string) => void;
  onConfirm: () => void;
  onNext: () => void;
  onLeave: () => void;
  onRestart: () => void;
}) {
  const question = match.question;
  const isFeedback = match.phase === 'feedback';
  const isLastRound = match.index + 1 >= match.totalRounds;
  const modeInfo = MODE_INFO[match.mode];
  const answer =
    question.answerKind === 'choice' ? match.selectedOptionId : match.typedAnswer;
  const canConfirm = Boolean(answer && answer.trim()) && !isFeedback;
  const progressPercent = Math.round(
    ((match.index + (isFeedback ? 1 : 0)) / match.totalRounds) * 100,
  );

  let mascotState: MascotState = match.mode === 'mixed' ? 'battle' : 'thinking';
  let mascotMessage =
    match.mode === 'mixed'
      ? 'Боевой настрой! Бот-Соль уже ждёт дуэли.'
      : 'Думаю над расшифровкой… Я рядом, агент!';
  if (isFeedback) {
    if (match.lastCorrect) {
      mascotState = 'success';
      mascotMessage =
        CORRECT_MESSAGES[match.index % CORRECT_MESSAGES.length] ?? 'Отличный взлом!';
    } else {
      mascotState = 'failure';
      mascotMessage =
        WRONG_MESSAGES[match.index % WRONG_MESSAGES.length] ?? 'Почти! Попробуем ещё раз.';
    }
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>): void {
    event.preventDefault();
    onConfirm();
  }

  return (
    <main className="arena-main arena-match-main">
      <div className="arena-match-top">
        <div className="arena-match-top-actions">
          <button type="button" className="arena-back-btn" onClick={onLeave}>
            ← Вернуться на арену
          </button>
          <button type="button" className="arena-back-btn" onClick={onRestart} disabled={busy}>
            Начать заново
          </button>
        </div>
        <div className="arena-match-mode-tag">
          <span className="arena-live-dot" aria-hidden="true" />
          {modeInfo.label} · {DIFFICULTY_LABEL[match.difficulty]} · тренировочный бот
          {match.mode === 'mixed' && <span className="arena-match-vs">против БОТ-СОЛЬ</span>}
        </div>
      </div>

      <section className="arena-match-hud" aria-label="Ход матча">
        <div className="arena-hud-player">
          <span className="arena-hud-caption">Ты</span>
          <strong>{match.score}</strong>
          <span className="arena-hud-sub">
            ✓ {match.correctCount} · ✕ {match.wrongCount}
          </span>
        </div>
        <div className="arena-hud-progress">
          <div className="arena-round-row">
            <span className="arena-round-label">
              Раунд {match.index + 1} / {match.totalRounds}
            </span>
            <span className="arena-round-type">{CHALLENGE_LABEL[question.type]}</span>
            <span className={`arena-round-timer ${timeLeft <= 10 ? 'is-low' : ''}`}>
              ⏱ 00:{String(timeLeft).padStart(2, '0')}
            </span>
          </div>
          <div
            className="arena-progress-bar"
            role="progressbar"
            aria-valuemin={0}
            aria-valuemax={match.totalRounds}
            aria-valuenow={match.index + (isFeedback ? 1 : 0)}
            aria-label="Прогресс матча"
          >
            <span style={{ width: `${progressPercent}%` }} />
          </div>
          <div className="arena-round-dots" aria-hidden="true">
            {Array.from({ length: match.totalRounds }, (_, index) => {
              const answered = index < match.roundCorrect.length;
              const roundResult = match.roundCorrect[index];
              return (
                <span
                  key={`round-${index}`}
                  className={[
                    'arena-round-dot',
                    index === match.index ? 'is-current' : '',
                    answered ? (roundResult ? 'is-correct' : 'is-wrong') : '',
                  ]
                    .filter(Boolean)
                    .join(' ')}
                />
              );
            })}
          </div>
        </div>
        <div className="arena-hud-bot">
          <span className="arena-hud-caption">Бот-Соль</span>
          <strong>{match.botScore}</strong>
          <span className="arena-hud-sub">соперник</span>
        </div>
      </section>

      <div className="arena-match-layout">
        <section className="arena-terminal" aria-labelledby="arena-question-title">
          <div className="arena-terminal-bar">
            <span className="arena-terminal-dots" aria-hidden="true">
              <i />
              <i />
              <i />
            </span>
            <span className="arena-terminal-title">// {question.typeLabel}</span>
            <span className="arena-terminal-code">
              КОД: {String(match.index + 1).padStart(2, '0')}
            </span>
          </div>

          <div className="arena-question-body">
            <span className="arena-task-label">Задание · {question.typeLabel}</span>
            <h1 id="arena-question-title" className="arena-question-title">
              {question.promptTitle}
            </h1>
            <div className="arena-prompt-box" aria-label="Текст задания">
              <span className="arena-prompt-mark" aria-hidden="true">
                &gt;
              </span>
              <p>{question.prompt}</p>
            </div>
            <p className="arena-instruction">{question.instruction}</p>

            {question.answerKind === 'choice' && question.options ? (
              <div className="arena-options" role="group" aria-label="Варианты ответа">
                {question.options.map((option, index) => {
                  const selected = match.selectedOptionId === option.id;
                  return (
                    <button
                      key={option.id}
                      type="button"
                      className={`arena-option ${selected ? 'is-selected' : ''}`}
                      aria-pressed={selected}
                      disabled={isFeedback || busy}
                      onClick={() => onSelectOption(option.id)}
                    >
                      <span className="arena-option-letter" aria-hidden="true">
                        {OPTION_LETTERS[index] ?? index + 1}
                      </span>
                      <span className="arena-option-text">{option.text}</span>
                    </button>
                  );
                })}
              </div>
            ) : (
              <form className="arena-answer-form" onSubmit={handleSubmit}>
                <label className="arena-input-label" htmlFor="arena-answer-input">
                  Твой расшифрованный ответ
                </label>
                <input
                  id="arena-answer-input"
                  className="arena-input"
                  type="text"
                  value={match.typedAnswer}
                  onChange={(event) => onTypeAnswer(event.target.value)}
                  placeholder="Например: мама"
                  autoComplete="off"
                  autoCapitalize="off"
                  spellCheck={false}
                  maxLength={120}
                  disabled={isFeedback || busy}
                />
              </form>
            )}

            {!isFeedback ? (
              <div className="arena-confirm-row">
                <button
                  type="button"
                  className="arena-btn arena-btn-primary arena-btn-confirm"
                  onClick={onConfirm}
                  disabled={!canConfirm || busy}
                >
                  {busy ? 'Проверяем…' : 'Подтвердить ответ'}
                </button>
                <span className="arena-confirm-hint">
                  {question.answerKind === 'choice'
                    ? 'Выбери вариант и нажми кнопку'
                    : 'Введи ответ и нажми кнопку или Enter'}
                </span>
              </div>
            ) : (
              <div
                className={`arena-feedback ${match.lastCorrect ? 'is-correct' : 'is-wrong'}`}
                role="status"
                aria-live="polite"
              >
                <div className="arena-feedback-mark" aria-hidden="true">
                  {match.lastCorrect ? '✓' : '✕'}
                </div>
                <div className="arena-feedback-copy">
                  <strong>
                    {match.lastCorrect
                      ? `Верно! +${match.lastPoints} очков`
                      : `${match.lastTimedOut ? 'Время вышло!' : 'Почти! Ответ не совпал'} · штраф −${match.lastPenalty} очков`}
                  </strong>
                  {!match.lastCorrect && (
                    <p className="arena-feedback-answer">
                      Правильный ответ: <code>{match.lastCorrectDisplay}</code>
                    </p>
                  )}
                  <p className="arena-feedback-explain">{match.lastExplanation}</p>
                  <span className="arena-feedback-bot">
                    Бот-Соль:{' '}
                    {match.lastBotCorrect
                      ? `ответил верно, +${POINTS_PER_CORRECT} очков`
                      : 'ошибся и не получил очки'}
                  </span>
                </div>
                <button
                  type="button"
                  className="arena-btn arena-btn-primary arena-btn-next"
                  onClick={onNext}
                  disabled={busy}
                >
                  {isLastRound ? 'К результатам →' : 'Следующий раунд →'}
                </button>
              </div>
            )}
          </div>
        </section>

        <aside className="arena-coach" aria-label="Кот Анонимус помогает">
          <MascotMessage state={mascotState} message={mascotMessage} />
          <div className="arena-coach-card">
            <div className="arena-coach-head">
              <span className="arena-coach-label">Помощник</span>
              <span className="arena-coach-name">Кот Анонимус</span>
            </div>
            <p className="arena-coach-tip">
              {showHint
                ? question.hint
                : 'Секретный язык простой: каждая гласная прячет в себе подсказку.'}
            </p>
            <button
              type="button"
              className="arena-btn arena-btn-ghost arena-btn-hint"
              onClick={onToggleHint}
              aria-expanded={showHint}
            >
              {showHint ? 'Скрыть подсказку' : 'Подсказка кота'}
            </button>
          </div>
          <div className="arena-coach-stats">
            <div>
              <span>Серия</span>
              <strong>{match.streak} 🔥</strong>
            </div>
            <div>
              <span>Лучшая серия</span>
              <strong>{match.maxStreak}</strong>
            </div>
          </div>
        </aside>
      </div>
    </main>
  );
}

export function HackerArena({ onOpenAcademy, onOpenPlayground }: HackerArenaProps) {
  const [clientId, setClientId] = useState('');
  const [profile, setProfile] = useState<ArenaProfile>(() => ({
    ...createDefaultProfile(),
    onboarded: true,
  }));
  const [termNames, setTermNames] = useState<Record<string, string>>({});
  const [loaded, setLoaded] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [screen, setScreen] = useState<ArenaScreen>('arena');
  const [match, setMatch] = useState<ActiveMatch | null>(null);
  const [result, setResult] = useState<MatchResultSummary | null>(null);
  const [showHint, setShowHint] = useState(false);
  const [difficulty, setDifficulty] = useState<ArenaDifficulty>('normal');
  const [timeLeft, setTimeLeft] = useState(ROUND_SECONDS);
  const [trialPending, setTrialPending] = useState(false);
  const restoredActiveRef = useRef(false);
  const [pvpPending, setPvpPending] = useState(false);
  const [actionBusy, setActionBusy] = useState(false);
  const [rewardError, setRewardError] = useState<string | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [callsignDraft, setCallsignDraft] = useState(profile.callsign);
  const [resetArmed, setResetArmed] = useState(false);
  const [settingsBusy, setSettingsBusy] = useState(false);
  const [settingsError, setSettingsError] = useState<string | null>(null);
  const timeoutKeyRef = useRef<string | null>(null);

  const level = levelFromXp(profile.xp);
  const xpIn = xpIntoLevel(profile.xp);
  const xpPercent = xpProgressPercent(profile.xp);

  async function loadArenaProfile(): Promise<void> {
    setLoadError(null);
    try {
      const session = await ensureAcademySession();
      setClientId(session.clientId);
      const [academy, content]: [AcademyProfile, AcademyContent] = await Promise.all([
        api.academyProfile(session.clientId),
        api.academyContent(),
      ]);
      const names: Record<string, string> = {};
      content.terms.forEach((term) => {
        names[term.id] = term.term;
      });
      setTermNames(names);
      setProfile(mapAcademyProfile(academy, true));
      let trialRequested = false;
      try {
        if (window.sessionStorage.getItem('salttalk.arena.trial') === '1') {
          window.sessionStorage.removeItem('salttalk.arena.trial');
          trialRequested = true;
          setTrialPending(true);
        }
        if (window.sessionStorage.getItem('salttalk.arena.openPvp') === '1') {
          window.sessionStorage.removeItem('salttalk.arena.openPvp');
          setPvpPending(true);
        }
      } catch {
        // ignore
      }
      let restoredActive = false;
      try {
        const activeKey = `salttalk.arena.active_bot_match.v1:${session.clientId}`;
        const storedMatchId = window.localStorage.getItem(activeKey);
        if (storedMatchId) {
          try {
            const storedState = await api.academyGetBotMatch(
              storedMatchId,
              session.clientId,
            );
            if (
              storedState.status === 'active' &&
              (!trialRequested || Boolean(storedState.trial))
            ) {
              setMatch(mapBotState(storedState));
              setScreen('match');
              restoredActive = true;
            } else if (storedState.status !== 'active') {
              window.localStorage.removeItem(activeKey);
            }
          } catch {
            window.localStorage.removeItem(activeKey);
          }
        }
      } catch {
        // ignore storage errors
      }
      restoredActiveRef.current = restoredActive;
      setLoaded(true);
    } catch (error) {
      setLoadError(academyErrorMessage(error));
      setLoaded(true);
    }
  }

  useEffect(() => {
    void loadArenaProfile();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    markFirstStep();
    return markLastStep;
  }, []);

  useEffect(() => {
    if (loaded && trialPending && profile.unlockedLevel >= 1) {
      setTrialPending(false);
      if (restoredActiveRef.current) {
        restoredActiveRef.current = false;
        return;
      }
      startMatch('mixed', 'easy', true);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loaded, trialPending]);

  useEffect(() => {
    if (loaded && pvpPending) {
      setPvpPending(false);
      setScreen('pvp');
    }
  }, [loaded, pvpPending]);

  useEffect(() => {
    if (screen !== 'match' || !match || match.phase !== 'answering' || !match.deadlineTs) {
      setTimeLeft(0);
      return;
    }
    const deadlineMs = match.deadlineTs * 1000;
    const update = () => {
      const left = Math.max(0, Math.ceil((deadlineMs - Date.now()) / 1000));
      setTimeLeft(left);
      if (left <= 0) {
        void requestTimeout();
      }
    };
    update();
    const heart = window.setInterval(update, 250);
    return () => window.clearInterval(heart);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [screen, match?.matchId, match?.index, match?.phase, match?.deadlineTs]);

  useEffect(() => {
    if (!settingsOpen) {
      return;
    }
    function handleKeyDown(event: KeyboardEvent): void {
      if (event.key === 'Escape') {
        setSettingsOpen(false);
      }
    }
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [settingsOpen]);

  function scrollTop(): void {
    if (typeof window !== 'undefined') {
      window.scrollTo({ top: 0, behavior: 'auto' });
    }
  }

  function completeOnboarding(): void {
    writeOnboarded();
    setProfile((current) => ({ ...current, onboarded: true }));
    scrollTop();
  }

  function openSettings(): void {
    setCallsignDraft(profile.callsign);
    setResetArmed(false);
    setSettingsError(null);
    setSettingsOpen(true);
  }

  async function startMatch(
    mode: GameMode,
    nextDifficulty: ArenaDifficulty = difficulty,
    trial = false,
  ): Promise<void> {
    if (actionBusy) {
      return;
    }
    setActionBusy(true);
    setRewardError(null);
    try {
      const state = await api.academyCreateBotMatch({
        client_id: clientId,
        mode,
        difficulty: nextDifficulty,
        ...(trial ? { trial: true } : {}),
      });
      setDifficulty(nextDifficulty);
      try {
        window.localStorage.setItem(
          `salttalk.arena.active_bot_match.v1:${clientId}`,
          state.match_id,
        );
      } catch {
        // ignore storage errors
      }
      setMatch(mapBotState(state));
      setResult(null);
      setShowHint(false);
      setTimeLeft(state.round_seconds);
      timeoutKeyRef.current = null;
      setScreen('match');
      scrollTop();
    } catch (error) {
      setRewardError(academyErrorMessage(error));
    } finally {
      setActionBusy(false);
    }
  }

  function goArena(): void {
    setScreen('arena');
    setMatch(null);
    scrollTop();
  }

  function goResults(): void {
    setScreen('results');
    setMatch(null);
    scrollTop();
  }

  function handleSelectOption(optionId: string): void {
    if (!match || match.phase !== 'answering' || actionBusy) {
      return;
    }
    setMatch({ ...match, selectedOptionId: optionId });
  }

  function handleTypeAnswer(value: string): void {
    if (!match || match.phase !== 'answering' || actionBusy) {
      return;
    }
    setMatch({ ...match, typedAnswer: value });
  }

  async function requestTimeout(): Promise<void> {
    if (!match || match.phase !== 'answering') {
      return;
    }
    const key = `${match.matchId}-${match.index}`;
    if (timeoutKeyRef.current === key) {
      return;
    }
    timeoutKeyRef.current = key;
    setActionBusy(true);
    try {
      const state = await api.academyGetBotMatch(match.matchId, clientId);
      setMatch(mapBotState(state, match));
    } catch (error) {
      setRewardError(academyErrorMessage(error));
    } finally {
      setActionBusy(false);
    }
  }

  async function handleConfirm(): Promise<void> {
    if (!match || match.phase !== 'answering' || actionBusy) {
      return;
    }
    const question = match.question;
    const answer =
      question.answerKind === 'choice' ? match.selectedOptionId : match.typedAnswer;
    if (!answer || !answer.trim()) {
      return;
    }
    setActionBusy(true);
    setRewardError(null);
    try {
      const state = await api.academyAnswerBotMatch(match.matchId, {
        client_id: clientId,
        round_index: match.index,
        answer,
      });
      setMatch(mapBotState(state, match));
    } catch (error) {
      setRewardError(academyErrorMessage(error));
      try {
        const refreshed = await api.academyGetBotMatch(match.matchId, clientId);
        if (refreshed.status === 'active') {
          setMatch(mapBotState(refreshed, match));
        }
      } catch {
        // ignore secondary refresh error
      }
    } finally {
      setActionBusy(false);
    }
  }

  async function handleNext(): Promise<void> {
    if (!match || match.phase !== 'feedback' || actionBusy) {
      return;
    }
    setActionBusy(true);
    setRewardError(null);
    const previousXp = profile.xp;
    try {
      const state = await api.academyNextBotRound(match.matchId, { client_id: clientId });
      if (state.status === 'finished' && state.result) {
        const response = state.result;
        const nextProfile = mapAcademyProfile(response.profile, true);
        setProfile(nextProfile);
        const previousLevel = levelFromXp(previousXp);
        const newLevel = levelFromXp(nextProfile.xp);
        const summary: MatchResultSummary = {
          mode: match.mode,
          difficulty: match.difficulty,
          won: response.won,
          score: response.score,
          botScore: response.bot_score,
          correct: response.correct,
          wrong: response.wrong,
          xpGained: response.xp_awarded,
          previousLevel,
          newLevel,
          levelUp: newLevel > previousLevel,
          cardsUnlocked: response.cards_unlocked.map((id) => termNames[id] ?? id),
          duplicateCards: response.duplicate_cards.map((id) => termNames[id] ?? id),
          newAchievements: response.new_achievements.map((item) => item.title),
          rankUp: response.rank_up,
          rankTitle: response.rank_title ?? response.profile.rank.title,
        };
        setResult(summary);
        setMatch(null);
        try {
          window.localStorage.removeItem(
            `salttalk.arena.active_bot_match.v1:${clientId}`,
          );
        } catch {
          // ignore storage errors
        }
        setScreen('result');
        scrollTop();
      } else {
        setMatch(mapBotState(state, match));
        setShowHint(false);
        setTimeLeft(state.round_seconds);
        timeoutKeyRef.current = null;
        scrollTop();
      }
    } catch (error) {
      setRewardError(academyErrorMessage(error));
    } finally {
      setActionBusy(false);
    }
  }

  async function handleSaveCallsign(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    if (settingsBusy) {
      return;
    }
    const cleaned = callsignDraft.trim().slice(0, 20);
    setSettingsBusy(true);
    setSettingsError(null);
    try {
      const response = await api.academyUpdateNickname({
        client_id: clientId,
        nickname: cleaned || profile.callsign,
      });
      const next = mapAcademyProfile(response.profile, profile.onboarded);
      setProfile(next);
      setCallsignDraft(next.callsign);
      setSettingsOpen(false);
    } catch (error) {
      setSettingsError(academyErrorMessage(error));
    } finally {
      setSettingsBusy(false);
    }
  }

  async function handleResetProgress(): Promise<void> {
    if (!resetArmed) {
      setResetArmed(true);
      return;
    }
    if (settingsBusy) {
      return;
    }
    setSettingsBusy(true);
    setSettingsError(null);
    try {
      const response = await api.academyReset(clientId);
      const fresh = mapAcademyProfile(response.profile, profile.onboarded);
      setProfile(fresh);
      setCallsignDraft(fresh.callsign);
      setResetArmed(false);
      setSettingsOpen(false);
      setMatch(null);
      setResult(null);
      setScreen('arena');
      try {
        window.localStorage.removeItem(
          `salttalk.arena.active_bot_match.v1:${clientId}`,
        );
      } catch {
        // ignore storage errors
      }
      scrollTop();
    } catch (error) {
      setSettingsError(academyErrorMessage(error));
    } finally {
      setSettingsBusy(false);
    }
  }

  const recentHistory = profile.history.slice(0, 4);

  if (!loaded) {
    return (
      <div className="arena-shell">
        <div className="arena-backdrop" aria-hidden="true">
          <div className="arena-grid-lines" />
          <div className="arena-scanlines" />
        </div>
        <main className="arena-main academy-loading">
          <Mascot size="lg" state="thinking" message="Подключаемся к профилю агента…" />
          <p>Загружаем прогресс Secret Network Academy…</p>
        </main>
      </div>
    );
  }

  if (loadError) {
    return (
      <div className="arena-shell">
        <div className="arena-backdrop" aria-hidden="true">
          <div className="arena-grid-lines" />
          <div className="arena-scanlines" />
        </div>
        <main className="arena-main academy-loading">
          <Mascot size="lg" state="failure" message="Не удалось загрузить профиль арены." />
          <p className="arena-error-text">{loadError}</p>
          <button
            type="button"
            className="arena-btn arena-btn-primary"
            onClick={() => void loadArenaProfile()}
          >
            Повторить подключение
          </button>
          <button type="button" className="arena-btn arena-btn-secondary" onClick={onOpenAcademy}>
            Открыть профиль в Академии
          </button>
        </main>
      </div>
    );
  }

  return (
    <div className="arena-shell">
      <div className="arena-backdrop" aria-hidden="true">
        <div className="arena-grid-lines" />
        <div className="arena-scanlines" />
        <span className="arena-orb arena-orb-violet" />
        <span className="arena-orb arena-orb-cyan" />
        <span className="arena-orb arena-orb-lime" />
      </div>

      <header className="arena-header">
        <div className="arena-topline">
          <button
            type="button"
            className="arena-brand"
            onClick={goArena}
            aria-label="SALTTALK — Хакерская арена"
          >
            <span className="arena-brand-mascot">
              <Mascot size="sm" state="default" />
            </span>
            <span className="arena-brand-copy">
              <span className="arena-brand-name">SALTTALK</span>
              <span className="arena-brand-sub">СЕКРЕТНАЯ СЕТЬ</span>
            </span>
          </button>

          <nav className="arena-nav" aria-label="Разделы SaltTalk">
            <button
              type="button"
              className="arena-nav-btn"
              onClick={onOpenAcademy}
            >
              <span className="arena-nav-code">04</span>
              Академия
            </button>
            <button
              type="button"
              className="arena-nav-btn is-active"
              aria-current="page"
              onClick={goArena}
            >
              <span className="arena-nav-code">03</span>
              Хакерская арена
            </button>
            <button
              type="button"
              className="arena-nav-btn"
              onClick={() => onOpenPlayground('translator')}
            >
              <span className="arena-nav-code">01</span>
              Переводчик
            </button>
            <button
              type="button"
              className="arena-nav-btn"
              onClick={() => onOpenPlayground('agent')}
            >
              <span className="arena-nav-code">02</span>
              AI-помощник
            </button>
          </nav>

          <div className="arena-topline-actions">
            <button
              type="button"
              className="arena-settings-btn"
              onClick={() => {
                try {
                  window.sessionStorage.setItem('salttalk.academy.openHowto', '1');
                } catch {
                  // ignore
                }
                onOpenAcademy();
              }}
            >
              <span aria-hidden="true">?</span>
              Как играть?
            </button>
            <button
              type="button"
              className="arena-settings-btn"
              onClick={openSettings}
              aria-label="Профиль и настройки"
            >
              <span aria-hidden="true">⚙</span>
              Настройки
            </button>
          </div>
        </div>

        <section className="arena-hud" aria-label="Профиль игрока">
          <button
            type="button"
            className="arena-profile"
            onClick={openSettings}
            aria-label={`Профиль игрока: ${profile.callsign}. Открыть настройки`}
          >
            <span className="arena-avatar" aria-hidden="true">
              <span className="arena-avatar-ears" />
              <span className="arena-avatar-mask">?</span>
            </span>
            <span className="arena-profile-copy">
              <span className="arena-profile-label">Профиль #{profile.agentId}</span>
              <strong>{profile.callsign}</strong>
            </span>
          </button>

          <div className="arena-hud-level">
            <div className="arena-hud-level-row">
              <span className="arena-hud-level-badge">Уровень {level}</span>
              <span className="arena-hud-xp">
                Опыт (XP): {xpIn} / {LEVEL_XP_STEP}
              </span>
            </div>
            <div
              className="arena-xp-bar"
              role="progressbar"
              aria-valuemin={0}
              aria-valuemax={LEVEL_XP_STEP}
              aria-valuenow={xpIn}
              aria-label="Полоса прогресса опыта"
            >
              <span style={{ width: `${xpPercent}%` }} />
            </div>
          </div>

          <div className="arena-hud-stat">
            <span>Победы</span>
            <strong>{profile.wins}</strong>
          </div>
          <div className="arena-hud-stat">
            <span>Матчи</span>
            <strong>{profile.matches}</strong>
          </div>
        </section>
      </header>

      {rewardError && (
        <div className="arena-reward-error-bar" role="alert">
          <div className="academy-notice">
            <span>{rewardError}</span>
            <button type="button" onClick={() => setRewardError(null)} aria-label="Скрыть ошибку">
              ✕
            </button>
          </div>
        </div>
      )}

      {screen === 'arena' && (
        <main className="arena-main arena-home">
          <section className="arena-hero" aria-labelledby="arena-title">
            <div className="arena-hero-copy">
              <span className="arena-kicker">// СЕКРЕТНАЯ СЕТЬ · ТЕРМИНАЛ 35</span>
              <h1 id="arena-title" className="arena-title" data-text="ХАКЕРСКАЯ АРЕНА">
                ХАКЕРСКАЯ АРЕНА
              </h1>
              <p className="arena-slogan">
                Изучи секретный язык. Расшифруй послание. Стань легендой сети.
              </p>
              <div className="arena-terminal-line" aria-hidden="true">
                <span className="arena-terminal-user">salt@arena:~$</span>
                <span>доступ к арене открыт</span>
                <span className="arena-cursor">▌</span>
              </div>
              <div className="arena-hero-chips">
                <span>6 раундов за матч</span>
                <span>+{POINTS_PER_CORRECT} очков за верный ответ</span>
                <span>Награды зависят от сложности</span>
              </div>
            </div>
            <div className="arena-hero-mascot">
              <Mascot
                size="xl"
                state="default"
                message="Привет, агент! Готов взломать Секретную сеть?"
              />
            </div>
          </section>

          <section className="arena-modes" aria-labelledby="arena-modes-title">
            <div className="arena-section-head">
              <h2 id="arena-modes-title">Выбери испытание</h2>
              <span className="arena-section-note">// три способа взломать секретный язык</span>
            </div>
            <div className="arena-modes-grid">
              {PLAY_MODES.map((mode) => (
                <ModeCard key={mode} mode={mode} onPlay={startMatch} />
              ))}
            </div>
          </section>

          <section className="arena-difficulty-row" aria-label="Сложность матча">
            <span className="arena-difficulty-label">Сложность:</span>
            <div className="arena-difficulty-options">
              {(['easy', 'normal', 'hard'] as const).map((item) => (
                <button
                  key={item}
                  type="button"
                  className={`arena-difficulty-btn ${difficulty === item ? 'is-active' : ''}`}
                  aria-pressed={difficulty === item}
                  onClick={() => setDifficulty(item)}
                >
                  {DIFFICULTY_LABEL[item]}
                </button>
              ))}
            </div>
            <span className="arena-difficulty-note">
              {difficulty === 'easy'
                ? 'Бот отвечает реже, базовый опыт ниже'
                : difficulty === 'hard'
                  ? 'Бот сильнее, выше XP и шанс получить 2 карточки'
                  : 'Стандартный тренировочный бот и награды'}
            </span>
          </section>

          <section className="arena-primary-actions" aria-label="Главные действия">
            <button
              type="button"
              className="arena-btn arena-btn-primary arena-btn-big"
              onClick={() => startMatch('mixed')}
            >
              <span className="arena-btn-icon" aria-hidden="true">
                ⚡
              </span>
              БИТВА С БОТОМ
            </button>
            <button
              type="button"
              className="arena-btn arena-btn-secondary arena-btn-big"
              onClick={() => {
                setScreen('pvp');
                scrollTop();
              }}
            >
              <span className="arena-btn-icon" aria-hidden="true">
                ⚔
              </span>
              НАЙТИ СОПЕРНИКА · PVP
            </button>
            <button
              type="button"
              className="arena-btn arena-btn-secondary arena-btn-big"
              onClick={goResults}
            >
              <span className="arena-btn-icon" aria-hidden="true">
                ▤
              </span>
              МОИ РЕЗУЛЬТАТЫ
            </button>
          </section>

          <section className="arena-panel arena-recent" aria-labelledby="arena-recent-title">
            <div className="arena-panel-head">
              <h2 id="arena-recent-title">Последние матчи</h2>
              {profile.history.length > 0 && (
                <button type="button" className="arena-link-btn" onClick={goResults}>
                  Вся история →
                </button>
              )}
            </div>
            {recentHistory.length === 0 ? (
              <p className="arena-empty">
                Матчей пока нет. Начни первую битву — и твой позывной появится в рейтинге
                хакеров!
              </p>
            ) : (
              <ul className="arena-history-list">
                {recentHistory.map((record) => (
                  <HistoryRow key={record.id} record={record} />
                ))}
              </ul>
            )}
          </section>
        </main>
      )}

      {screen === 'pvp' && (
        <PvpArena
          clientId={clientId}
          onBack={goArena}
          onProfileChanged={() => void loadArenaProfile()}
          onStartBot={() => startMatch('mixed', 'easy')}
        />
      )}

      {screen === 'match' && match && (
        <MatchScreen
          match={match}
          timeLeft={timeLeft}
          busy={actionBusy}
          showHint={showHint}
          onToggleHint={() => setShowHint((value) => !value)}
          onSelectOption={handleSelectOption}
          onTypeAnswer={handleTypeAnswer}
          onConfirm={() => void handleConfirm()}
          onNext={() => void handleNext()}
          onLeave={goArena}
          onRestart={() => {
            if (match) {
              void startMatch(match.mode, match.difficulty, match.trial);
            }
          }}
        />
      )}

      {screen === 'result' && result && (
        <ResultScreen
          result={result}
          profile={profile}
          onPlayAgain={() => startMatch(result.mode, result.difficulty)}
          onBackToArena={goArena}
        />
      )}

      {screen === 'results' && (
        <ResultsScreen
          profile={profile}
          onBack={goArena}
          onStartBattle={() => startMatch('mixed')}
          onPlayMode={startMatch}
        />
      )}

      <footer className="arena-footer">
        <span>SALTTALK · СЕКРЕТНАЯ СЕТЬ</span>
        <span>Кот Анонимус на связи · играй и взламывай слова</span>
      </footer>

      {screen === 'arena' && !profile.onboarded && (
        <div className="arena-modal-backdrop arena-onboarding-backdrop">
          <div
            className="arena-modal arena-onboarding"
            role="dialog"
            aria-modal="true"
            aria-labelledby="arena-onboarding-title"
          >
            <div className="arena-onboarding-mascot">
              <Mascot
                size="xl"
                state="default"
                message={`Привет, новый агент #${AGENT_PROFILE_ID}! Добро пожаловать в Секретную сеть.`}
              />
            </div>
            <div className="arena-onboarding-copy">
              <span className="arena-kicker">
                // ПРОФИЛЬ #{AGENT_PROFILE_ID} · ДОСТУП ПОДТВЕРЖДЁН
              </span>
              <h2 id="arena-onboarding-title">Добро пожаловать в Секретную сеть!</h2>
              <p>
                Я — кот Анонимус, твой проводник в хакерской арене SaltTalk. Изучай
                секретный язык, взламывай шифры и побеждай БОТ-СОЛЬ.
              </p>
              <ul className="arena-onboarding-steps">
                <li>
                  <span>01</span>
                  <div>
                    <strong>Знакомься с котом</strong>
                    <span>Он подскажет, похвалит и поддержит в каждом раунде.</span>
                  </div>
                </li>
                <li>
                  <span>02</span>
                  <div>
                    <strong>Выбери испытание</strong>
                    <span>Взлом слов, взлом шифра или взлом предложений.</span>
                  </div>
                </li>
                <li>
                  <span>03</span>
                  <div>
                    <strong>Собери опыт</strong>
                    <span>Побеждай бота, повышай уровень и веди свой рейтинг.</span>
                  </div>
                </li>
              </ul>
              <div className="arena-onboarding-actions">
                <button
                  type="button"
                  className="arena-btn arena-btn-primary"
                  onClick={completeOnboarding}
                >
                  Начать обучение
                </button>
                <button
                  type="button"
                  className="arena-btn arena-btn-secondary"
                  onClick={completeOnboarding}
                >
                  Пропустить
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {settingsOpen && (
        <div
          className="arena-modal-backdrop"
          role="presentation"
          onClick={() => setSettingsOpen(false)}
        >
          <div
            className="arena-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="arena-settings-title"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="arena-modal-head">
              <div>
                <span className="arena-kicker">// ПРОФИЛЬ #{profile.agentId} · НАСТРОЙКИ</span>
                <h2 id="arena-settings-title">Настройки агента</h2>
              </div>
              <button
                type="button"
                className="arena-modal-close"
                onClick={() => setSettingsOpen(false)}
                aria-label="Закрыть настройки"
              >
                ✕
              </button>
            </div>

            <form className="arena-settings-form" onSubmit={(event) => void handleSaveCallsign(event)}>
              <label className="arena-settings-label" htmlFor="arena-callsign">
                Профиль · позывной хакера
              </label>
              <div className="arena-settings-row">
                <input
                  id="arena-callsign"
                  className="arena-input"
                  type="text"
                  value={callsignDraft}
                  onChange={(event) => setCallsignDraft(event.target.value)}
                  maxLength={20}
                  placeholder="Например: Агент 07"
                  autoComplete="off"
                />
                <button type="submit" className="arena-btn arena-btn-primary" disabled={settingsBusy}>
                  Сохранить
                </button>
              </div>
              <p className="arena-settings-hint">
                Позывной синхронизируется с профилем Secret Network Academy. До 20 символов.
              </p>
              {settingsError && (
                <p className="arena-error-text" role="alert">
                  {settingsError}
                </p>
              )}
            </form>

            <div className="arena-settings-profile">
              <div>
                <span>Уровень</span>
                <strong>{level}</strong>
              </div>
              <div>
                <span>Опыт (XP)</span>
                <strong>{profile.xp}</strong>
              </div>
              <div>
                <span>Победы</span>
                <strong>{profile.wins}</strong>
              </div>
              <div>
                <span>Матчи</span>
                <strong>{profile.matches}</strong>
              </div>
            </div>

            <div className="arena-settings-danger">
              <div>
                <strong>Сброс прогресса</strong>
                <p>Удалит прогресс академии, опыт, карточки, победы и историю матчей из профиля.</p>
              </div>
              <button
                type="button"
                className="arena-btn arena-btn-danger"
                disabled={settingsBusy}
                onClick={() => void handleResetProgress()}
              >
                {resetArmed ? 'Точно сбросить?' : 'Сбросить прогресс'}
              </button>
            </div>
            {resetArmed && (
              <button
                type="button"
                className="arena-link-btn"
                onClick={() => setResetArmed(false)}
              >
                Отмена
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
