import type { GameMode, MatchResultSummary } from './game';
import { levelFromXp, xpForMatch } from './game';

export const ARENA_STORAGE_KEY = 'salttalk.hacker-arena.v1';
export const AGENT_PROFILE_ID = 1337;
export const DEFAULT_CALLSIGN = 'Агент 07';
export const MAX_HISTORY_ITEMS = 50;

export interface MatchRecord {
  id: string;
  mode: GameMode;
  won: boolean;
  score: number;
  botScore: number;
  correct: number;
  wrong: number;
  xpGained: number;
  playedAt: string;
}

export interface ArenaProfile {
  agentId: number;
  onboarded: boolean;
  unlockedLevel: number;
  studiedTermIds: string[];
  callsign: string;
  xp: number;
  matches: number;
  wins: number;
  totalCorrect: number;
  totalWrong: number;
  history: MatchRecord[];
}

export function createDefaultProfile(): ArenaProfile {
  return {
    agentId: AGENT_PROFILE_ID,
    onboarded: false,
    unlockedLevel: 1,
    studiedTermIds: [],
    callsign: DEFAULT_CALLSIGN,
    xp: 0,
    matches: 0,
    wins: 0,
    totalCorrect: 0,
    totalWrong: 0,
    history: [],
  };
}

function isGameMode(value: unknown): value is GameMode {
  return value === 'word' || value === 'code' || value === 'sentence' || value === 'mixed';
}

function sanitizeRecord(value: unknown): MatchRecord | null {
  if (!value || typeof value !== 'object') {
    return null;
  }
  const raw = value as Record<string, unknown>;
  if (
    typeof raw.id !== 'string' ||
    !isGameMode(raw.mode) ||
    typeof raw.won !== 'boolean' ||
    typeof raw.score !== 'number' ||
    typeof raw.botScore !== 'number' ||
    typeof raw.correct !== 'number' ||
    typeof raw.wrong !== 'number' ||
    typeof raw.xpGained !== 'number' ||
    typeof raw.playedAt !== 'string'
  ) {
    return null;
  }
  return {
    id: raw.id,
    mode: raw.mode,
    won: raw.won,
    score: raw.score,
    botScore: raw.botScore,
    correct: raw.correct,
    wrong: raw.wrong,
    xpGained: raw.xpGained,
    playedAt: raw.playedAt,
  };
}

function sanitizeProfile(value: unknown): ArenaProfile {
  const base = createDefaultProfile();
  if (!value || typeof value !== 'object') {
    return base;
  }
  const raw = value as Record<string, unknown>;
  const history = Array.isArray(raw.history)
    ? raw.history
        .map(sanitizeRecord)
        .filter((item): item is MatchRecord => item !== null)
        .slice(0, MAX_HISTORY_ITEMS)
    : [];
  const numberOrDefault = (input: unknown, fallback: number) =>
    typeof input === 'number' && Number.isFinite(input) && input >= 0 ? Math.floor(input) : fallback;

  const callsign =
    typeof raw.callsign === 'string' && raw.callsign.trim()
      ? raw.callsign.trim().slice(0, 20)
      : base.callsign;

  return {
    agentId: AGENT_PROFILE_ID,
    onboarded: raw.onboarded === true,
    unlockedLevel: numberOrDefault(raw.unlockedLevel, 1),
    studiedTermIds: Array.isArray(raw.studiedTermIds)
      ? raw.studiedTermIds.filter((item): item is string => typeof item === 'string')
      : [],
    callsign,
    xp: numberOrDefault(raw.xp, 0),
    matches: numberOrDefault(raw.matches, 0),
    wins: numberOrDefault(raw.wins, 0),
    totalCorrect: numberOrDefault(raw.totalCorrect, 0),
    totalWrong: numberOrDefault(raw.totalWrong, 0),
    history,
  };
}

export function loadProfile(): ArenaProfile {
  if (typeof window === 'undefined') {
    return createDefaultProfile();
  }
  try {
    const stored = window.localStorage.getItem(ARENA_STORAGE_KEY);
    if (!stored) {
      return createDefaultProfile();
    }
    return sanitizeProfile(JSON.parse(stored));
  } catch {
    return createDefaultProfile();
  }
}

export function saveProfile(profile: ArenaProfile): void {
  if (typeof window === 'undefined') {
    return;
  }
  try {
    window.localStorage.setItem(ARENA_STORAGE_KEY, JSON.stringify(profile));
  } catch {
    // Игра продолжает работать, даже если localStorage недоступен.
  }
}

export function applyMatchToProfile(
  profile: ArenaProfile,
  summary: MatchResultSummary,
  questionsTotal: number,
): { profile: ArenaProfile; record: MatchRecord } {
  const record: MatchRecord = {
    id: `match-${Date.now()}-${Math.floor(Math.random() * 1_000_000)}`,
    mode: summary.mode,
    won: summary.won,
    score: summary.score,
    botScore: summary.botScore,
    correct: summary.correct,
    wrong: Math.max(0, questionsTotal - summary.correct),
    xpGained: summary.xpGained,
    playedAt: new Date().toISOString(),
  };
  const nextProfile: ArenaProfile = {
    ...profile,
    xp: profile.xp + summary.xpGained,
    matches: profile.matches + 1,
    wins: profile.wins + (summary.won ? 1 : 0),
    totalCorrect: profile.totalCorrect + summary.correct,
    totalWrong: profile.totalWrong + Math.max(0, questionsTotal - summary.correct),
    history: [record, ...profile.history].slice(0, MAX_HISTORY_ITEMS),
  };
  return { profile: nextProfile, record };
}

export function buildMatchSummary(
  previousXp: number,
  mode: GameMode,
  score: number,
  botScore: number,
  correct: number,
  totalRounds: number,
): MatchResultSummary {
  const won = score >= botScore;
  const xpGained = xpForMatch(correct, won);
  const previousLevel = levelFromXp(previousXp);
  const newLevel = levelFromXp(previousXp + xpGained);
  return {
    mode,
    difficulty: 'normal',
    won,
    score,
    botScore,
    correct,
    wrong: Math.max(0, totalRounds - correct),
    xpGained,
    previousLevel,
    newLevel,
    levelUp: newLevel > previousLevel,
  };
}

const BOT_HACKERS = [
  { name: 'Ночной Кот', xp: 780, wins: 12 },
  { name: 'Глитч_777', xp: 520, wins: 8 },
  { name: 'Соль_И_Код', xp: 340, wins: 5 },
  { name: 'Маска_Ноль', xp: 180, wins: 3 },
  { name: 'Пиксель', xp: 90, wins: 1 },
] as const;

export interface LeaderboardRow {
  rank: number;
  name: string;
  xp: number;
  wins: number;
  level: number;
  isPlayer: boolean;
}

export function buildLeaderboard(profile: ArenaProfile): LeaderboardRow[] {
  const rows = [
    ...BOT_HACKERS.map((bot) => ({ ...bot, isPlayer: false })),
    { name: profile.callsign, xp: profile.xp, wins: profile.wins, isPlayer: true },
  ];
  return rows
    .sort((a, b) => b.xp - a.xp || b.wins - a.wins || a.name.localeCompare(b.name, 'ru'))
    .map((row, index) => ({
      ...row,
      rank: index + 1,
      level: levelFromXp(row.xp),
    }));
}

export function formatMatchDate(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return '—';
  }
  try {
    return new Intl.DateTimeFormat('ru-RU', {
      day: 'numeric',
      month: 'short',
      hour: '2-digit',
      minute: '2-digit',
    }).format(date);
  } catch {
    return date.toLocaleString('ru-RU');
  }
}
