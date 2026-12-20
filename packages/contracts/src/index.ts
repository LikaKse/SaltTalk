/**
 * Общие контракты SaltTalk для web, mobile и API-клиента.
 * Имена полей совпадают с Pydantic-схемами backend (snake_case).
 */

export const API_ROUTES = {
  health: '/health',
  translate: '/api/translate',
  decode: '/api/translate/decode',
  aiGenerate: '/api/ai/generate',
  agentChat: '/api/agent/chat',
  agentConfirm: '/api/agent/confirm',
  academyContent: '/api/academy/content',
  academyProfile: '/api/academy/profile',
  academyRegister: '/api/academy/agents',
  academyPvpTicket: '/api/academy/pvp/ticket',
  arenaMatches: '/api/academy/arena/matches',
} as const;

export const SALT_LETTER = 'с' as const;

export const RUSSIAN_VOWELS = [
  'а',
  'е',
  'ё',
  'и',
  'о',
  'у',
  'ы',
  'э',
  'ю',
  'я',
] as const;

export type AiProviderName = 'mock' | 'openai';

export type TranslationDirection = 'to_salty' | 'from_salty';

export type HealthStatus = 'ok' | 'degraded';

/** POST /api/translate и POST /api/translate/decode */
export interface TranslateRequest {
  text: string;
}

export interface TranslateResponse {
  /** Исходный текст запроса. */
  text: string;
  /** Результат перевода. */
  translated: string;
  direction: TranslationDirection;
}

/** GET /health */
export interface AiStatus {
  provider: AiProviderName;
  model: string;
  /** true, если используется локальный mock без вызова AI-модели. */
  is_mock: boolean;
  /** true, если провайдер готов обслуживать запросы. */
  available: boolean;
  /** Честное предупреждение для mock или не настроенного провайдера. */
  notice: string | null;
}

export interface HealthResponse {
  status: HealthStatus;
  service: 'salttalk-api';
  version: string;
  ai: AiStatus;
}

/** POST /api/ai/generate */
export interface AiGenerateRequest {
  prompt: string;
}

export interface AiGenerateResponse {
  /** Очищенный от крайних пробелов запрос пользователя. */
  prompt: string;
  /** Обычная русская фраза, придуманная провайдером. */
  plain_phrase: string;
  /** Фраза на солёном языке, полученная детерминированным алгоритмом backend. */
  salty_phrase: string;
  explanation: string;
  provider: AiProviderName;
  model: string;
  is_mock: boolean;
  notice: string | null;
}

/** Тело ошибки FastAPI (detail может быть строкой или списком ошибок валидации). */
export interface ApiErrorBody {
  detail?: unknown;
}

// --- Day 32 / M4: AI-агент (точное отражение backend/app/schemas.py) ---

/** Предыдущая реплика диалога агента (только user/assistant). */
export interface AgentHistoryMessage {
  role: 'user' | 'assistant';
  /** 1..2000 символов. */
  content: string;
}

export type AgentConversationHistory = AgentHistoryMessage[];

/** Идентификаторы анонимного клиента и диалога, используемые backend. */
export interface AgentConversationContext {
  client_id: string | null;
  conversation_id: string | null;
}

/** POST /api/agent/chat. Все поля, кроме message, необязательны. */
export interface AgentChatRequest {
  /** 1..1000 символов после удаления крайних пробелов. */
  message: string;
  history?: AgentHistoryMessage[];
  /**
   * client_id профиля Academy (до 128 символов). Для приватных запросов с
   * client_id/conversation_id требуется credential Academy в заголовке
   * X-Academy-Credential (или Authorization: Bearer); сам client_id не секрет.
   */
  client_id?: string | null;
  /** id диалога, выданный backend; требует client_id. */
  conversation_id?: string | null;
}

export type AgentStatus =
  | 'completed'
  | 'requires_confirmation'
  | 'tool_call_limit'
  | 'model_turn_limit'
  | 'deadline_exceeded';

export type AgentProviderName = AiProviderName;

export type AgentToolStatus = 'ok' | 'error' | 'pending_confirmation';

/** Запись о фактическом вызове инструмента в agent loop. */
export interface AgentToolTrace {
  id: string;
  tool: string;
  status: AgentToolStatus;
  arguments: Record<string, unknown>;
  result: Record<string, unknown> | null;
  error: string | null;
}

/** Синоним имени Pydantic-схемы backend AgentToolCallTrace. */
export type AgentToolCallTrace = AgentToolTrace;

/** Фрагмент локальной базы знаний, реально найденный search_knowledge. */
export interface AgentSource {
  id: string;
  title: string;
  text: string;
  score: number | null;
}

/** Pending action, ожидающее явного подтверждения через /api/agent/confirm. */
export interface PendingConfirmation {
  confirmation_id: string;
  tool: string;
  arguments: Record<string, unknown>;
  summary: string;
  /** ISO 8601 datetime (UTC). */
  expires_at: string;
}

export type AgentPendingConfirmation = PendingConfirmation;

/** POST /api/agent/confirm. Аргументы действия не передаются — только токен и решение. */
export interface AgentConfirmRequest {
  confirmation_id: string;
  /** client_id Academy; требуется действующий credential этого профиля. */
  client_id: string;
  approved: boolean;
  conversation_id?: string | null;
}

/** Ответ POST /api/agent/chat и POST /api/agent/confirm. */
export interface AgentChatResponse {
  message: string;
  status: AgentStatus;
  tool_calls: AgentToolTrace[];
  client_id: string | null;
  conversation_id: string | null;
  pending_confirmation: PendingConfirmation | null;
  sources: AgentSource[];
  provider: AgentProviderName;
  model: string;
  is_mock: boolean;
  notice: string | null;
}

/** POST /api/agent/confirm возвращает тот же формат, что и /api/agent/chat. */
export type AgentConfirmResponse = AgentChatResponse;

/** Ошибка инструмента/валидации внутри tool trace. */
export interface AgentToolError {
  code: string;
  message: string;
}

/** Ожидаемая структура tool result с ошибкой (используется backend и тестами). */
export interface AgentToolErrorPayload {
  ok: false;
  error: AgentToolError;
}


// --- SaltTalk: Secret Network Academy ---

export type AcademyDifficulty = 'beginner' | 'intermediate' | 'advanced';
export type AcademyCardStatus = 'learning' | 'mastered';

export interface AcademyOption {
  id: string;
  text: string;
}

export interface AcademyTerm {
  id: string;
  term: string;
  translation: string;
  abbreviation: string | null;
  explanation: string;
  example: string;
  category: string;
  difficulty: AcademyDifficulty;
  learning_level: number;
  level_title: string;
  question: string;
  options: AcademyOption[];
}

export interface AcademyLesson {
  id: string;
  title: string;
  summary: string;
  explanation: string;
  examples: string[];
  related_terms: string[];
  question: string;
  options: AcademyOption[];
  card_rewards: string[];
  xp_reward: number;
}

export interface AcademyModule {
  id: string;
  title: string;
  subtitle: string;
  icon: string;
  lessons: AcademyLesson[];
}

export interface AcademyRank {
  id: string;
  title: string;
  description: string;
  index: number;
}

export interface AcademyRankRequirement {
  key: string;
  current: number;
  target: number;
  met: boolean;
}

export interface AcademyNextRank {
  id: string;
  title: string;
  description: string;
  requirements: AcademyRankRequirement[];
}

export interface AcademyAchievement {
  id: string;
  title: string;
  description: string;
  xp_reward: number;
  unlocked: boolean;
  unlocked_at: string | null;
}

export interface AcademyStats {
  cards_unlocked: number;
  cards_learning: number;
  cards_mastered: number;
  lessons_completed: number;
  missions_completed: number;
  categories_unlocked: number;
  achievements: number;
  reviews: number;
  arena_matches: number;
  arena_wins: number;
  arena_losses: number;
  arena_best_score: number;
  arena_best_streak: number;
  pvp_matches: number;
  pvp_wins: number;
  pvp_losses: number;
  pvp_draws: number;
}

export interface AcademyCardState {
  term_id: string;
  status: AcademyCardStatus;
  unlocked_at: string | null;
  updated_at: string | null;
  review_count: number;
  mastered_at: string | null;
  category: string;
}

export interface AcademyLessonProgress {
  lesson_id: string;
  score: number | null;
  completed_at: string | null;
}

export interface AcademyHistoryItem {
  id: string;
  kind: string;
  title: string;
  xp_delta: number;
  details: Record<string, unknown> | null;
  created_at: string | null;
}

export interface AcademyMissionProgress {
  mission_id: string;
  score: number | null;
  completed_at: string | null;
}

export interface AcademyArenaMatch {
  id: string;
  match_id: string;
  mode: 'word' | 'code' | 'sentence' | 'mixed';
  difficulty: 'easy' | 'normal' | 'hard';
  score: number;
  bot_score: number;
  correct: number;
  wrong: number;
  max_streak: number;
  won: boolean;
  xp_awarded: number;
  cards_unlocked: string[];
  duplicate_cards: string[];
  played_at: string | null;
}

export interface AcademyArenaSummary {
  matches: number;
  recent: AcademyArenaMatch[];
}

export interface AcademyPvpMatchSummary {
  match_id: string;
  room_code: string;
  opponent_nickname: string;
  difficulty: 'easy' | 'normal' | 'hard';
  score: number;
  opponent_score: number;
  won: boolean;
  draw: boolean;
  xp_awarded: number;
  rating_before: number;
  rating_after: number;
  played_at: string | null;
}

export interface AcademyPvpSummary {
  rating: number;
  matches: number;
  wins: number;
  losses: number;
  draws: number;
  recent: AcademyPvpMatchSummary[];
}

export interface AcademyLeaderboardEntry {
  position: number;
  nickname: string;
  rank_id: string;
  rank_title: string;
  xp: number;
  pvp_rating: number;
  pvp_matches: number;
  pvp_wins: number;
  pvp_losses: number;
  pvp_draws: number;
  is_current: boolean;
}

export interface AcademyLeaderboard {
  client_id: string;
  total_players: number;
  your_position: number | null;
  entries: AcademyLeaderboardEntry[];
}

export interface AcademyProfile {
  client_id: string;
  nickname: string;
  xp: number;
  unlocked_level: number;
  onboarding: {
    status: 'not_started' | 'in_progress' | 'skipped' | 'completed';
    completed: boolean;
    skipped: boolean;
    step: number;
    training_passed: boolean;
    trial_completed: boolean;
  };
  daily_bonus: {
    repeat_xp_limit: number;
    repeat_xp_earned_today: number;
    repeat_xp_remaining: number;
  };
  rank: AcademyRank;
  next_rank: AcademyNextRank | null;
  stats: AcademyStats;
  cards: AcademyCardState[];
  lessons: AcademyLessonProgress[];
  missions: AcademyMissionProgress[];
  arena: AcademyArenaSummary;
  pvp: AcademyPvpSummary;
  achievements: AcademyAchievement[];
  history: AcademyHistoryItem[];
}

export type AcademyMissionTaskKind = 'single_choice' | 'multi_select' | 'text_input';

export interface AcademyMissionTask {
  kind: AcademyMissionTaskKind;
  scenario: string;
  prompt: string;
  options?: AcademyOption[];
  placeholder?: string;
}

export interface AcademyMission {
  id: string;
  title: string;
  subtitle: string;
  story: string;
  goal: string;
  theory: string;
  related_terms: string[];
  card_rewards: string[];
  xp_reward: number;
  difficulty: AcademyDifficulty;
  task: AcademyMissionTask;
  explanation: string;
}

export interface AcademyLevelInfo {
  level: number;
  title: string;
  subtitle: string;
}

export interface AcademyLevelCheck {
  level: number;
  title: string;
  question: string;
  options: AcademyOption[];
  xp_reward: number;
  explanation: string;
}

export interface AcademyOnboardingTraining {
  question: string;
  options: AcademyOption[];
}

export interface AcademyContent {
  terms: AcademyTerm[];
  modules: AcademyModule[];
  missions: AcademyMission[];
  learning_levels: AcademyLevelInfo[];
  onboarding_training: AcademyOnboardingTraining;
  level_checks: AcademyLevelCheck[];
  categories: string[];
  difficulties: Array<{ id: AcademyDifficulty; label: string }>;
  ranks: Array<Omit<AcademyRank, 'index'>>;
  achievements: Array<Pick<AcademyAchievement, 'id' | 'title' | 'description' | 'xp_reward'>>;
}

export interface AcademyProfileRequest {
  client_id: string;
  nickname: string;
}

export interface AcademyAnswerRequest {
  client_id: string;
  option_id: string;
}

export interface AcademyCardStatusRequest {
  client_id: string;
  status: AcademyCardStatus;
}

export interface AcademyActionBase {
  profile: AcademyProfile;
  new_achievements: Array<{ id: string; title: string; description: string; xp_reward: number }>;
  achievement_xp: number;
  rank_up: boolean;
}

export interface AcademyTermResult extends AcademyActionBase {
  correct: boolean;
  correct_index: number;
  correct_option_id: string;
  correct_display: string;
  explanation: string;
  term_id: string;
  already_unlocked: boolean;
  xp_awarded: number;
  daily_bonus_awarded?: number;
  daily_bonus_reached?: boolean;
  daily_bonus_remaining?: number;
  daily_bonus_limit?: number;
  message: string;
}

export interface AcademyLessonResult extends AcademyActionBase {
  correct: boolean;
  correct_index: number;
  correct_option_id: string;
  correct_display: string;
  explanation: string;
  lesson_id: string;
  first_completion: boolean;
  unlocked_cards: string[];
  duplicate_cards: string[];
  xp_awarded: number;
  message: string;
}

export interface AcademyCardStatusResult extends AcademyActionBase {
  term_id: string;
  status: AcademyCardStatus;
}

export interface AcademyProfileUpdateResult {
  profile: AcademyProfile;
}


export interface AcademyMissionRequest {
  client_id: string;
  option_id?: string | null;
  option_ids?: string[] | null;
  text?: string | null;
}

export interface AcademyMissionResult extends AcademyActionBase {
  correct: boolean;
  mission_id: string;
  explanation: string;
  correct_display: string | string[];
  correct_option_ids?: string[];
  first_completion: boolean;
  unlocked_cards: string[];
  duplicate_cards: string[];
  xp_awarded: number;
  message: string;
}

export interface AcademyBotMatchCreateRequest {
  client_id: string;
  mode: 'word' | 'code' | 'sentence' | 'mixed';
  difficulty: 'easy' | 'normal' | 'hard';
  trial?: boolean;
}

export interface AcademyBotAnswerRequest {
  client_id: string;
  round_index: number;
  answer: string;
}

export interface AcademyBotNextRequest {
  client_id: string;
}

export interface AcademyBotOption {
  id: string;
  text: string;
}

export interface AcademyBotQuestion {
  id: string;
  type: 'word' | 'code' | 'sentence';
  typeLabel: string;
  promptTitle: string;
  prompt: string;
  instruction: string;
  hint: string;
  answerKind: 'choice' | 'input';
  options?: AcademyBotOption[];
}

export interface AcademyBotLastRound {
  round_index: number;
  correct: boolean;
  points: number;
  penalty: number;
  correct_display: string;
  explanation: string;
  bot_correct: boolean;
  bot_points: number;
  timed_out: boolean;
}

export interface AcademyBotMatchResult extends AcademyActionBase {
  duplicate: boolean;
  match_id: string;
  mode: 'word' | 'code' | 'sentence' | 'mixed';
  difficulty: 'easy' | 'normal' | 'hard';
  won: boolean;
  score: number;
  bot_score: number;
  correct: number;
  wrong: number;
  max_streak: number;
  xp_awarded: number;
  original_xp_awarded: number;
  cards_unlocked: string[];
  duplicate_cards: string[];
  message: string;
  rank_title: string;
}

export interface AcademyBotMatchState {
  match_id: string;
  mode: 'word' | 'code' | 'sentence' | 'mixed';
  difficulty: 'easy' | 'normal' | 'hard';
  status: 'active' | 'finished';
  phase: 'answering' | 'feedback' | 'finished';
  trial?: boolean;
  round_index: number;
  total_rounds: number;
  score: number;
  bot_score: number;
  correct_count: number;
  wrong_count: number;
  streak: number;
  max_streak: number;
  round_correct: boolean[];
  round_seconds: number;
  deadline_ts: number | null;
  question: AcademyBotQuestion | null;
  last_round: AcademyBotLastRound | null;
  result: AcademyBotMatchResult | null;
}

export interface AcademyReview {
  client_id: string;
  due_cards: string[];
  error_terms: string[];
  mastered_cards: string[];
  recommended_terms: string[];
  next_lesson: { id: string; title: string; module_title: string } | null;
  next_mission: { id: string; title: string; subtitle: string } | null;
}


export interface AcademyRegisterRequest {
  client_id?: string;
}

export interface AcademyRegisterResponse {
  client_id: string;
  credential: string;
  profile: AcademyProfile;
}

export type AcademyOnboardingAction = 'progress' | 'training' | 'skip' | 'complete';

export interface AcademyOnboardingRequest {
  client_id: string;
  action: AcademyOnboardingAction;
  step?: number;
  answer?: string | null;
  option_id?: string | null;
}

export interface AcademyOnboardingResult extends AcademyActionBase {
  action: string;
  step: number;
  completed?: boolean;
  correct?: boolean;
  explanation?: string;
  correct_option_id?: string;
  correct_display?: string;
}

export interface AcademyLevelCheckRequest {
  client_id: string;
  option_id: string;
}

export interface AcademyLevelCheckResult extends AcademyActionBase {
  correct: boolean;
  level: number;
  correct_index: number;
  correct_option_id: string;
  correct_display: string;
  explanation: string;
  unlocked_level: number;
  xp_awarded: number;
  message: string;
}


export interface AcademyPvpTicketRequest {
  client_id: string;
}

export interface AcademyPvpTicketResponse {
  client_id: string;
  ticket: string;
  expires_in: number;
}

// --- WebSocket-события PvP-арены ---

export interface PvpOpponentInfo {
  nickname: string;
  rating: number;
  level?: number;
  connected?: boolean;
  score?: number;
}

export interface PvpRoundPlayerResult {
  correct: boolean;
  points: number;
  answer: string | null;
  timed_out: boolean;
}

export interface PvpLastRound {
  round_index: number;
  correct_answer: string;
  explanation?: string;
  you: PvpRoundPlayerResult | null;
  opponent: PvpRoundPlayerResult | null;
}

export interface PvpMatchState {
  type: 'match_state';
  room_code: string;
  status: 'playing' | 'finished';
  round_index: number;
  total_rounds: number;
  prompt: string | null;
  /** Unix-время окончания раунда в секундах (не миллисекундах). */
  deadline_ts: number | null;
  /** Unix-время сервера в секундах на момент формирования состояния. */
  server_now?: number;
  duration_ms: number;
  scores: { you: number; opponent: number };
  correct: { you: number; opponent: number };
  answered: { you: boolean; opponent: boolean };
  your_answer: string | null;
  opponent: PvpOpponentInfo;
  last_round: PvpLastRound | null;
}

export interface PvpRewards {
  xp_awarded: number;
  cards_unlocked: string[];
  duplicate_cards: string[];
  rating_before: number | null;
  rating_after: number | null;
  new_achievements: Array<{ id: string; title: string; description: string; xp_reward: number }>;
  achievement_xp: number;
  duplicate: boolean;
}

export interface PvpMatchFinished {
  type: 'match_finished';
  room_code: string;
  match_id: string;
  winner: 'you' | 'opponent' | 'draw';
  tiebreak: 'score' | 'correct' | 'time' | 'forfeit' | 'draw';
  forfeit: boolean;
  your_score: number;
  opponent_score: number;
  correct: number;
  wrong: number;
  max_streak: number;
  opponent: { nickname: string; score: number; correct?: number };
  rewards: PvpRewards;
}

export type PvpServerEvent =
  | { type: 'hello'; client_id: string; nickname: string; rating: number; unlocked_level: number }
  | { type: 'queue_waiting'; difficulty: string; your_rating: number }
  | { type: 'queue_cancelled' }
  | { type: 'room_created'; room_code: string; difficulty: string }
  | {
      type: 'match_found';
      room_code: string;
      difficulty: string;
      rounds: number;
      opponent: PvpOpponentInfo;
    }
  | PvpMatchState
  | { type: 'answer_accepted'; round_index: number; received: boolean }
  | { type: 'opponent_disconnected'; grace_seconds: number }
  | { type: 'opponent_reconnected' }
  | PvpMatchFinished
  | { type: 'error'; detail: string }
  | { type: 'pong' };
