/**
 * Игровая логика «Хакерской арены» SaltTalk.
 *
 * Алгоритм солёного языка повторяет backend/app/salt.py (пробелы, регистр,
 * знаки препинания и эмодзи сохраняются), поэтому задания полностью совпадают
 * с переводчиком SaltTalk. Backend и API не изменяются.
 */

export const ROUNDS_PER_MATCH = 6;
export const POINTS_PER_CORRECT = 100;
export const XP_PER_CORRECT = 10;
export const XP_WIN_BONUS = 20;
export const XP_LOSS_BONUS = 5;
export const LEVEL_XP_STEP = 100;
export const WRONG_PENALTY = 25;
export const ROUND_SECONDS = 30;

export type GameMode = 'word' | 'code' | 'sentence' | 'mixed';
export type ArenaDifficulty = 'easy' | 'normal' | 'hard';
export type ChallengeType = 'word' | 'code' | 'sentence';

export interface GameModeInfo {
  label: string;
  description: string;
  challenge: string;
  icon: string;
  index: string;
}

export const MODE_INFO: Record<GameMode, GameModeInfo> = {
  word: {
    label: 'Взлом слов',
    description: 'Переводи слова на секретный язык',
    challenge: 'Взлом слов',
    icon: 'Aa',
    index: '01',
  },
  code: {
    label: 'Взлом шифра',
    description: 'Расшифровывай секретные послания',
    challenge: 'Взлом шифра',
    icon: '</>',
    index: '02',
  },
  sentence: {
    label: 'Взлом предложений',
    description: 'Найди правильный перевод',
    challenge: 'Взлом предложений',
    icon: '>_',
    index: '03',
  },
  mixed: {
    label: 'Битва с ботом',
    description: 'Все испытания подряд против БОТ-СОЛЬ',
    challenge: 'Битва с ботом',
    icon: '⚔',
    index: 'БОТ',
  },
};

export const CHALLENGE_LABEL: Record<ChallengeType, string> = {
  word: 'Взлом слов',
  code: 'Взлом шифра',
  sentence: 'Взлом предложений',
};

const RUSSIAN_VOWELS = new Set('аеёиоуыэюяАЕЁИОУЫЭЮЯ'.split(''));
const SALT_LETTER = 'с';

/** Детерминированный перевод на солёный язык (совпадает с backend). */
export function encodeSalty(text: string): string {
  let result = '';
  for (const char of text) {
    result += char;
    if (RUSSIAN_VOWELS.has(char)) {
      result += SALT_LETTER;
      result += char;
    }
  }
  return result;
}

/** Обратное преобразование солёного текста (совпадает с backend). */
export function decodeSalty(text: string): string {
  let result = '';
  let index = 0;
  while (index < text.length) {
    const char = text[index];
    if (!char) {
      break;
    }
    if (
      RUSSIAN_VOWELS.has(char) &&
      index + 2 < text.length &&
      text[index + 1] === SALT_LETTER &&
      text[index + 2] === char
    ) {
      result += char;
      index += 3;
    } else {
      result += char;
      index += 1;
    }
  }
  return result;
}

export type AnswerKind = 'choice' | 'input';

export interface QuestionOption {
  id: string;
  text: string;
}

export interface Question {
  id: string;
  type: ChallengeType;
  typeLabel: string;
  promptTitle: string;
  prompt: string;
  instruction: string;
  hint: string;
  explanation: string;
  answerKind: AnswerKind;
  options?: QuestionOption[];
  correctOptionId?: string;
  correctAnswer?: string;
  /** Правильный ответ в человекочитаемом виде для экрана результата. */
  correctDisplay: string;
}

export interface MatchResultSummary {
  mode: GameMode;
  difficulty: ArenaDifficulty;
  won: boolean;
  score: number;
  botScore: number;
  correct: number;
  wrong: number;
  xpGained: number;
  previousLevel: number;
  newLevel: number;
  levelUp: boolean;
  cardsUnlocked?: string[];
  duplicateCards?: string[];
  newAchievements?: string[];
  rankUp?: boolean;
  rankTitle?: string;
}

/** Детерминированный ГПСЧ для перемешивания вопросов и вариантов. */
function mulberry32(seed: number): () => number {
  let value = seed >>> 0;
  return () => {
    value = (value + 0x6d2b79f5) >>> 0;
    let t = value;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function shuffle<T>(items: readonly T[], random: () => number): T[] {
  const copy = [...items];
  for (let i = copy.length - 1; i > 0; i -= 1) {
    const j = Math.floor(random() * (i + 1));
    const left = copy[i];
    const right = copy[j];
    if (left !== undefined && right !== undefined) {
      copy[i] = right;
      copy[j] = left;
    }
  }
  return copy;
}

function uniqueStrings(values: string[]): string[] {
  const seen = new Set<string>();
  const result: string[] = [];
  for (const value of values) {
    const key = value.toLocaleLowerCase('ru-RU');
    if (!seen.has(key)) {
      seen.add(key);
      result.push(value);
    }
  }
  return result;
}

/** Ломаем перевод: добавляем только «с» без повтора гласной. */
function encodeMissingRepeat(text: string): string {
  let result = '';
  for (const char of text) {
    result += char;
    if (RUSSIAN_VOWELS.has(char)) {
      result += SALT_LETTER;
    }
  }
  return result;
}

/** Ломаем перевод: повторяем гласную без «с». */
function encodeNoSalt(text: string): string {
  let result = '';
  for (const char of text) {
    result += char;
    if (RUSSIAN_VOWELS.has(char)) {
      result += char;
    }
  }
  return result;
}

/** Ломаем перевод: после «с» ставим другую гласную. */
function encodeWrongVowel(text: string): string {
  let result = '';
  for (const char of text) {
    result += char;
    if (RUSSIAN_VOWELS.has(char)) {
      const lower = char.toLocaleLowerCase('ru-RU');
      const replacement = lower === 'а' ? 'о' : 'а';
      result += SALT_LETTER;
      result += char === lower ? replacement : replacement.toLocaleUpperCase('ru-RU');
    }
  }
  return result;
}

function encodeExtraSalt(text: string): string {
  return encodeSalty(text).replace(/с([аеёиоуыэюя])/giu, 'с$1с$1');
}

function makeChoiceQuestion(
  id: string,
  type: 'word' | 'sentence',
  prompt: string,
  correct: string,
  distractors: string[],
  random: () => number,
): Question {
  const isWord = type === 'word';
  const candidates = uniqueStrings([correct, ...distractors]).filter((value) => value !== correct);
  const pickedDistractors = candidates.slice(0, 3);
  const rawOptions = shuffle([correct, ...pickedDistractors], random);
  const options = rawOptions.map((text, index) => ({
    id: `opt-${index}`,
    text,
  }));
  const correctOption = options.find((option) => option.text === correct);

  return {
    id,
    type,
    typeLabel: CHALLENGE_LABEL[type],
    promptTitle: isWord
      ? 'Переведи слово на секретный язык'
      : 'Найди правильный перевод',
    prompt,
    instruction: isWord
      ? 'Выбери правильный вариант на солёном языке.'
      : 'Выбери, как это предложение звучит на секретном языке.',
    hint: isWord
      ? 'После каждой гласной добавь «с» и ту же гласную: мама → масамаса.'
      : 'Каждая гласная превращается в тройку «гласная + с + та же гласная».',
    explanation:
      'Правило: после каждой гласной добавляется «с» и та же гласная. Согласные и знаки не меняются.',
    answerKind: 'choice',
    options,
    correctOptionId: correctOption?.id ?? options[0]?.id ?? '',
    correctDisplay: correct,
  };
}

function makeCodeQuestion(id: string, plain: string): Question {
  const salty = encodeSalty(plain);
  // Для режима «Взлом шифра» правильный ответ вводится вручную.
  return {
    id,
    type: 'code',
    typeLabel: CHALLENGE_LABEL.code,
    promptTitle: 'Расшифруй секретное послание',
    prompt: salty,
    instruction: 'Введи послание обычными словами.',
    hint: 'Ищи тройки «гласная + с + та же гласная» и заменяй их одной гласной: масамаса → мама.',
    explanation:
      'Правило: тройка «гласная + с + та же гласная» сворачивается в одну гласную.',
    answerKind: 'input',
    correctAnswer: plain,
    correctDisplay: plain,
  };
}

export interface ArenaEntry {
  text: string;
  level: 1 | 2 | 3 | 4 | 5;
  termId?: string;
  kind: 'basic' | 'professional' | 'phrase' | 'funny';
}

export interface ArenaContext {
  unlockedLevel: number;
  studiedTerms: string[];
}

const e = (
  text: string,
  level: ArenaEntry['level'],
  kind: ArenaEntry['kind'],
  termId?: string,
): ArenaEntry => ({ text, level, kind, termId });

const WORD_BANK: readonly ArenaEntry[] = [
  e('кот', 1, 'funny'), e('соль', 1, 'funny'), e('код', 1, 'funny'),
  e('хакер', 1, 'funny'), e('маска', 1, 'funny'), e('сеть', 1, 'funny'),
  e('агент', 1, 'funny'), e('друг', 1, 'funny'), e('луна', 1, 'funny'),
  e('игра', 1, 'funny'), e('победа', 1, 'funny'), e('тайна', 1, 'funny'),
  e('компьютер', 1, 'basic', 'computer'), e('клавиатура', 1, 'basic', 'keyboard'),
  e('мышь', 1, 'basic', 'mouse'), e('экран', 1, 'basic', 'screen'),
  e('файл', 1, 'basic', 'file'), e('папка', 1, 'basic', 'folder'),
  e('программа', 1, 'basic', 'program'), e('браузер', 1, 'basic', 'browser'),
  e('интернет', 1, 'basic', 'internet'), e('терминал', 1, 'basic', 'terminal'),
  e('сервер', 2, 'professional', 'server'), e('клиент', 2, 'professional', 'client'),
  e('команда', 2, 'professional', 'command'), e('база', 2, 'professional', 'database'),
  e('оболочка', 2, 'professional', 'shell'),
  e('протокол', 3, 'professional', 'protocol'), e('пакет', 3, 'professional', 'packet'),
  e('порт', 3, 'professional', 'port'), e('домен', 3, 'professional', 'dns'),
  e('прокси', 3, 'professional', 'proxy'), e('докер', 3, 'professional', 'docker'),
  e('пароль', 4, 'professional', 'password'),
  e('шифрование', 4, 'professional', 'encryption'),
  e('фишинг', 4, 'professional', 'phishing'), e('токен', 4, 'professional', 'token'),
  e('вирус', 4, 'professional', 'malware'),
  e('уязвимость', 4, 'professional', 'vulnerability'),
  e('хеш', 4, 'professional', 'hash'),
  e('эксплойт', 5, 'professional', 'exploit'),
  e('нагрузка', 5, 'professional', 'payload'),
  e('бэкдор', 5, 'professional', 'backdoor'),
  e('перебор', 5, 'professional', 'brute-force'),
];

const CODE_BANK: readonly ArenaEntry[] = [
  e('мама', 1, 'funny'), e('кот спит', 1, 'funny'), e('привет', 1, 'funny'),
  e('секрет', 1, 'funny'), e('соль', 1, 'funny'), e('игра', 1, 'funny'),
  e('победа', 1, 'funny'), e('агент', 1, 'funny'), e('маска', 1, 'funny'),
  e('код', 1, 'funny'), e('луна', 1, 'funny'), e('друг', 1, 'funny'),
  e('файл', 1, 'basic', 'file'), e('папка', 1, 'basic', 'folder'),
  e('экран', 1, 'basic', 'screen'), e('мышь', 1, 'basic', 'mouse'),
  e('терминал', 1, 'professional', 'terminal'),
  e('браузер', 1, 'professional', 'browser'),
  e('интернет', 1, 'professional', 'internet'),
  e('сервер', 2, 'professional', 'server'), e('клиент', 2, 'professional', 'client'),
  e('команда', 2, 'professional', 'command'), e('база', 2, 'professional', 'database'),
  e('протокол', 3, 'professional', 'protocol'), e('пакет', 3, 'professional', 'packet'),
  e('порт', 3, 'professional', 'port'), e('домен', 3, 'professional', 'dns'),
  e('пароль', 4, 'professional', 'password'), e('фишинг', 4, 'professional', 'phishing'),
  e('шифрование', 4, 'professional', 'encryption'), e('токен', 4, 'professional', 'token'),
  e('вирус', 4, 'professional', 'malware'),
  e('уязвимость', 4, 'professional', 'vulnerability'),
  e('эксплойт', 5, 'professional', 'exploit'), e('бэкдор', 5, 'professional', 'backdoor'),
  e('перебор', 5, 'professional', 'brute-force'),
];

const SENTENCE_BANK: readonly ArenaEntry[] = [
  e('Мама мыла раму!', 1, 'funny'),
  e('Кот любит соль.', 1, 'funny'),
  e('Космический пельмень', 1, 'funny'),
  e('Сегодня отличный день!', 1, 'funny'),
  e('Удачи в битве!', 1, 'funny'),
  e('Кот Анонимус охраняет сеть.', 1, 'funny'),
  e('Секретная сеть ждёт тебя.', 1, 'funny'),
  e('Открой файл.', 1, 'phrase', 'file'),
  e('Открой браузер.', 1, 'phrase', 'browser'),
  e('Включи интернет.', 1, 'phrase', 'internet'),
  e('Открой терминал.', 1, 'phrase', 'terminal'),
  e('Создай папку.', 1, 'phrase', 'folder'),
  e('Запусти программу.', 1, 'phrase', 'program'),
  e('Проверь экран.', 1, 'phrase', 'screen'),
  e('Проверь сервер.', 2, 'phrase', 'server'),
  e('Отправь команду.', 2, 'phrase', 'command'),
  e('Открой базу данных.', 2, 'phrase', 'database'),
  e('Вызови API.', 2, 'phrase', 'api'),
  e('Проверь интерфейс.', 2, 'phrase', 'frontend'),
  e('Запусти Docker.', 3, 'phrase', 'docker'),
  e('Проверь IP-адрес.', 3, 'phrase', 'ip-address'),
  e('Настрой DNS.', 3, 'phrase', 'dns'),
  e('Проверь порт.', 3, 'phrase', 'port'),
  e('Отправь пакет.', 3, 'phrase', 'packet'),
  e('Включи VPN.', 3, 'phrase', 'vpn'),
  e('Проверь протокол.', 3, 'phrase', 'protocol'),
  e('Запусти Kubernetes.', 3, 'phrase', 'kubernetes'),
  e('Защити свой пароль.', 4, 'phrase', 'password'),
  e('Включи шифрование.', 4, 'phrase', 'encryption'),
  e('Распознай фишинг.', 4, 'phrase', 'phishing'),
  e('Создай токен.', 4, 'phrase', 'token'),
  e('Найди вирус.', 4, 'phrase', 'malware'),
  e('Закрой уязвимость.', 4, 'phrase', 'vulnerability'),
  e('Настрой firewall.', 4, 'phrase', 'firewall'),
  e('Найди эксплойт.', 5, 'phrase', 'exploit'),
  e('Проверь payload.', 5, 'phrase', 'payload'),
  e('Закрой zero-day.', 5, 'phrase', 'zero-day'),
  e('Избегай SQL Injection.', 5, 'phrase', 'sql-injection'),
  e('Защитись от XSS.', 5, 'phrase', 'xss'),
  e('Ограничь brute force.', 5, 'phrase', 'brute-force'),
  e('Не повышай привилегии.', 5, 'phrase', 'privilege-escalation'),
];

export const ARENA_CONTENT_BANKS: Readonly<Record<ChallengeType, readonly ArenaEntry[]>> = {
  word: WORD_BANK,
  code: CODE_BANK,
  sentence: SENTENCE_BANK,
};

export function filterArenaEntries(
  entries: readonly ArenaEntry[],
  difficulty: ArenaDifficulty,
  context: ArenaContext,
): ArenaEntry[] {
  const cap = difficulty === 'easy' ? 2 : difficulty === 'normal' ? 3 : 5;
  const studied = new Set(context.studiedTerms);
  const allowed = entries.filter((entry) => {
    if (entry.level > cap || entry.level > context.unlockedLevel) {
      return false;
    }
    if (entry.termId && entry.level > 1 && !studied.has(entry.termId)) {
      return false;
    }
    return true;
  });
  if (allowed.length > 0) {
    return allowed;
  }
  return entries.filter((entry) => entry.level === 1 && !entry.termId);
}

function pickBank(bank: readonly ArenaEntry[], count: number, random: () => number): ArenaEntry[] {
  const shuffled = shuffle(bank, random);
  const result: ArenaEntry[] = [];
  while (result.length < count) {
    result.push(...shuffled);
  }
  return result.slice(0, count);
}

function buildQuestion(
  type: ChallengeType,
  index: number,
  value: string,
  random: () => number,
): Question {
  if (type === 'word') {
    const correct = encodeSalty(value);
    return makeChoiceQuestion(
      `word-${index}-${value}`,
      'word',
      value,
      correct,
      [encodeMissingRepeat(value), encodeNoSalt(value), encodeWrongVowel(value), encodeExtraSalt(value)],
      random,
    );
  }
  if (type === 'sentence') {
    const correct = encodeSalty(value);
    return makeChoiceQuestion(
      `sentence-${index}-${value}`,
      'sentence',
      value,
      correct,
      [encodeMissingRepeat(value), encodeNoSalt(value), encodeWrongVowel(value), encodeExtraSalt(value)],
      random,
    );
  }
  return makeCodeQuestion(`code-${index}-${value}`, value);
}

export interface GeneratedMatch {
  seed: number;
  questions: Question[];
  /** План тренировочного бота: число верных ответов зависит от сложности. */
  botPlan: boolean[];
}

const BOT_CORRECT_BY_DIFFICULTY: Record<ArenaDifficulty, number> = {
  easy: 2,
  normal: 3,
  hard: 4,
};

export function generateMatch(
  mode: GameMode,
  seed = Date.now(),
  difficulty: ArenaDifficulty = 'normal',
  context: ArenaContext = { unlockedLevel: 5, studiedTerms: [] },
): GeneratedMatch {
  const random = mulberry32(seed);
  const types: ChallengeType[] =
    mode === 'mixed'
      ? shuffle(['word', 'code', 'sentence', 'word', 'code', 'sentence'] as ChallengeType[], random)
      : Array.from({ length: ROUNDS_PER_MATCH }, () => mode);

  const counters: Record<ChallengeType, number> = { word: 0, code: 0, sentence: 0 };
  const counts: Record<ChallengeType, number> = { word: 0, code: 0, sentence: 0 };
  for (const type of types) {
    counts[type] += 1;
  }
  const banks: Record<ChallengeType, ArenaEntry[]> = {
    word: pickBank(filterArenaEntries(WORD_BANK, difficulty, context), counts.word, random),
    code: pickBank(filterArenaEntries(CODE_BANK, difficulty, context), counts.code, random),
    sentence: pickBank(filterArenaEntries(SENTENCE_BANK, difficulty, context), counts.sentence, random),
  };

  const questions = types.map((type, index) => {
    const bank = banks[type];
    const value = bank[counters[type] % bank.length]?.text ?? 'кот';
    counters[type] += 1;
    return buildQuestion(type, index, value, random);
  });

  // Бот честно обозначен как тренировочный соперник; число его верных ответов
  // зависит от выбранной сложности.
  const botCorrect = BOT_CORRECT_BY_DIFFICULTY[difficulty] ?? 3;
  const botPlan = shuffle(
    Array.from({ length: ROUNDS_PER_MATCH }, (_, index) => index < botCorrect),
    random,
  );

  return { seed, questions, botPlan };
}

export function normalizeAnswer(value: string): string {
  return value
    .toLocaleLowerCase('ru-RU')
    .replace(/ё/g, 'е')
    .replace(/[^\p{L}\p{N}\s]+/gu, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

export function isAnswerCorrect(question: Question, answer: string | null | undefined): boolean {
  if (!answer) {
    return false;
  }
  if (question.answerKind === 'choice') {
    return answer === question.correctOptionId;
  }
  if (!question.correctAnswer) {
    return false;
  }
  return normalizeAnswer(answer) === normalizeAnswer(question.correctAnswer);
}

export function levelFromXp(totalXp: number): number {
  return Math.floor(Math.max(0, totalXp) / LEVEL_XP_STEP) + 1;
}

export function xpIntoLevel(totalXp: number): number {
  return Math.max(0, totalXp) % LEVEL_XP_STEP;
}

export function xpProgressPercent(totalXp: number): number {
  return Math.min(100, Math.round((xpIntoLevel(totalXp) / LEVEL_XP_STEP) * 100));
}

export function xpForMatch(correct: number, won: boolean): number {
  return correct * XP_PER_CORRECT + (won ? XP_WIN_BONUS : XP_LOSS_BONUS);
}
