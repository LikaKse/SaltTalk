import { useEffect, useMemo, useState } from 'react';
import type { FormEvent } from 'react';

import type {
  AcademyContent,
  AcademyDifficulty,
  AcademyLeaderboard,
  AcademyLevelCheckResult,
  AcademyLesson,
  AcademyLessonResult,
  AcademyMission,
  AcademyMissionResult,
  AcademyProfile,
  AcademyReview,
  AcademyTerm,
  AcademyTermResult,
} from '@salttalk/contracts';

import { academyErrorMessage, ensureAcademySession } from './academy-client';
import { api } from './api';
import { Mascot } from './Mascot';
import './hacker-arena.css';
import './academy.css';

interface SecretAcademyProps {
  onOpenArena: () => void;
  onOpenPlayground: (section: 'translator' | 'agent') => void;
}

type AcademyTab = 'overview' | 'dictionary' | 'vault' | 'academy' | 'missions' | 'review' | 'leaderboard';
type CardFilter = 'all' | 'new' | 'learning' | 'mastered';

const DIFFICULTY_LABEL: Record<AcademyDifficulty, string> = {
  beginner: 'Новичок',
  intermediate: 'Продвинутый',
  advanced: 'Эксперт',
};

const STATUS_LABEL = {
  new: 'Не изучено',
  learning: 'Изучаю',
  mastered: 'Выучено',
} as const;

const REQUIREMENT_LABEL: Record<string, string> = {
  cards_unlocked: 'Открыто карточек',
  cards_mastered: 'Выучено карточек',
  lessons_completed: 'Пройдено уроков',
  categories_unlocked: 'Категорий изучено',
  achievements: 'Достижений',
};

const HISTORY_KIND_ICON: Record<string, string> = {
  card: '▣',
  card_repeat: '↻',
  lesson: '▸',
  lesson_repeat: '↻',
  achievement: '★',
  status: '✓',
  quiz_error: '✕',
};

function formatDate(value: string | null): string {
  if (!value) {
    return '';
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return '';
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

interface ExperienceProps {
  clientId: string;
  profile: AcademyProfile;
  training: AcademyContent['onboarding_training'];
  mode: 'onboarding' | 'howto';
  onProfile: (profile: AcademyProfile) => void;
  onClose: () => void;
  onStartTrial: () => void;
  onReplay: () => void;
}

const STEPS = [
  { title: 'Приветствие кота-наставника', kicker: 'ШАГ 1 / 10' },
  { title: 'Что такое SaltTalk', kicker: 'ШАГ 2 / 10' },
  { title: 'Солёный язык', kicker: 'ШАГ 3 / 10' },
  { title: 'Правила преобразования', kicker: 'ШАГ 4 / 10' },
  { title: 'Пример из переводчика', kicker: 'ШАГ 5 / 10' },
  { title: 'Обратная расшифровка', kicker: 'ШАГ 6 / 10' },
  { title: 'Первая тренировочная задача', kicker: 'ШАГ 7 / 10' },
  { title: 'Правила Hacker Arena', kicker: 'ШАГ 8 / 10' },
  { title: 'Пробный матч с ботом', kicker: 'ШАГ 9 / 10' },
  { title: 'Первое достижение', kicker: 'ШАГ 10 / 10' },
] as const;

function HowToContent({ onClose, onReplay }: { onClose: () => void; onReplay: () => void }) {
  const [example, setExample] = useState<{ plain: string; salty: string; decoded: string } | null>(null);
  const [exampleError, setExampleError] = useState<string | null>(null);
  useEffect(() => {
    let cancelled = false;
    async function loadExample() {
      try {
        const plain = 'Мама мыла раму!';
        const translated = await api.translate(plain);
        const decoded = await api.decode(translated.translated);
        if (!cancelled) {
          setExample({ plain, salty: translated.translated, decoded: decoded.translated });
        }
      } catch (error) {
        if (!cancelled) setExampleError(academyErrorMessage(error));
      }
    }
    void loadExample();
    return () => { cancelled = true; };
  }, []);
  return (
    <div className="arena-modal-backdrop" role="presentation" onClick={onClose}>
      <div className="arena-modal academy-howto" role="dialog" aria-modal="true" aria-labelledby="howto-title" onClick={(e) => e.stopPropagation()}>
        <div className="arena-modal-head">
          <div>
            <span className="arena-kicker">// КАК ИГРАТЬ?</span>
            <h2 id="howto-title">Правила Secret Network</h2>
          </div>
          <button type="button" className="arena-modal-close" onClick={onClose} aria-label="Закрыть">✕</button>
        </div>
        <div className="academy-howto-block">
          <h3>Солёный язык SaltTalk</h3>
          <p>После каждой русской гласной добавляется буква «с» и та же гласная. Согласные, пробелы, знаки, цифры и эмодзи не меняются.</p>
          <div className="academy-howto-example">
            <code>мама → масамаса</code><code>кот → косот</code><code>Мама мыла раму! → Масамаса мысыласа расамусу!</code>
          </div>
          <p>Обратная расшифровка убирает тройки «гласная + с + та же гласная»: <code>масамаса → мама</code>.</p>
          {example ? (
            <div className="academy-howto-live">
              <span>Пример через API переводчика:</span>
              <strong>{example.plain} → {example.salty}</strong>
              <span>Обратно: {example.decoded}</span>
            </div>
          ) : exampleError ? (
            <p className="arena-error-text">{exampleError}</p>
          ) : (
            <p className="arena-muted-text">Запрашиваем пример у переводчика SaltTalk…</p>
          )}
        </div>
        <div className="academy-howto-block">
          <h3>Hacker Arena — тренировочный режим</h3>
          <ul className="academy-howto-list">
            <li>6 раундов: взлом слов, взлом шифра, взлом предложений.</li>
            <li>+100 очков за правильный ответ, штраф −25 очков за ошибку или истёкшее время.</li>
            <li>На каждый раунд даётся 30 секунд. Серия верных ответов даёт бонус XP.</li>
            <li>Победа — если твой итоговый счёт не меньше счёта тренировочного бота.</li>
            <li>Сложность влияет на скорость бота, опыт и количество карточек за победу.</li>
            <li>Бот — учебный соперник, а не реальный игрок. Играй честно и этично.</li>
          </ul>
        </div>
        <div className="academy-howto-block">
          <h3>Прогресс и безопасность</h3>
          <p>XP, карточки, достижения и ранги сохраняются в профиле. Мы не просим лишние персональные данные. Все практические задания выполняются только на учебных примерах; реальные атаки на чужие системы запрещены.</p>
        </div>
        <div className="academy-onboarding-actions">
          <button type="button" className="arena-btn arena-btn-primary" onClick={onReplay}>Пройти обучение заново</button>
          <button type="button" className="arena-btn arena-btn-secondary" onClick={onClose}>Понятно, играем</button>
        </div>
      </div>
    </div>
  );
}

function FirstAgentExperience({ clientId, profile, training, mode, onProfile, onClose, onStartTrial, onReplay }: ExperienceProps) {
  const [step, setStep] = useState(() =>
    mode === 'onboarding' && profile.onboarding.status === 'in_progress'
      ? Math.min(9, Math.max(1, profile.onboarding.step || 1))
      : 1,
  );
  const [plainExample, setPlainExample] = useState<string | null>(null);
  const [saltyExample, setSaltyExample] = useState<string | null>(null);
  const [decodedExample, setDecodedExample] = useState<string | null>(null);
  const [exampleLoading, setExampleLoading] = useState(false);
  const [exampleError, setExampleError] = useState<string | null>(null);
  const [trainingChoice, setTrainingChoice] = useState<string | null>(null);
  const [trainingResult, setTrainingResult] = useState<{ correct: boolean; explanation: string; correctDisplay?: string } | null>(null);
  const [trainingVerified, setTrainingVerified] = useState(
    mode === 'onboarding' &&
      profile.onboarding.training_passed &&
      profile.onboarding.status !== 'skipped',
  );
  const [busy, setBusy] = useState(false);
  const [completed, setCompleted] = useState(profile.onboarding.completed);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    if (step !== 5 && step !== 6) return;
    let cancelled = false;
    async function load() {
      setExampleLoading(true);
      setExampleError(null);
      try {
        const plain = 'Мама мыла раму!';
        const translated = await api.translate(plain);
        const decoded = await api.decode(translated.translated);
        if (!cancelled) {
          setPlainExample(plain);
          setSaltyExample(translated.translated);
          setDecodedExample(decoded.translated);
        }
      } catch (error) {
        if (!cancelled) setExampleError(academyErrorMessage(error));
      } finally {
        if (!cancelled) setExampleLoading(false);
      }
    }
    void load();
    return () => { cancelled = true; };
  }, [step]);

  async function persistProgress(stepNumber: number): Promise<AcademyProfile | null> {
    try {
      const result = await api.academyUpdateOnboarding({
        client_id: clientId,
        action: 'progress',
        step: stepNumber,
      });
      onProfile(result.profile);
      return result.profile;
    } catch (error) {
      setNotice(academyErrorMessage(error));
      return null;
    }
  }

  async function checkTraining(): Promise<void> {
    if (!trainingChoice || busy) {
      return;
    }
    setBusy(true);
    setNotice(null);
    try {
      const result = await api.academyUpdateOnboarding({
        client_id: clientId,
        action: 'training',
        option_id: trainingChoice,
      });
      onProfile(result.profile);
      const correct = Boolean(result.correct);
      setTrainingResult({
        correct,
        explanation: result.explanation ?? '',
        correctDisplay: result.correct_display,
      });
      setTrainingVerified(correct);
    } catch (error) {
      setTrainingResult(null);
      setTrainingVerified(false);
      setNotice(academyErrorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  async function goNext(): Promise<void> {
    if (step >= 10) {
      if (!completed) {
        setBusy(true);
        setNotice(null);
        try {
          const result = await api.academyUpdateOnboarding({
            client_id: clientId,
            action: 'complete',
          });
          onProfile(result.profile);
          if (result.profile.onboarding.completed) {
            setCompleted(true);
            if (result.new_achievements.length > 0) {
              setNotice('Первое достижение получено: «Первые шаги агента»!');
            } else {
              setNotice('Обучение завершено.');
            }
          }
        } catch (error) {
          setNotice(academyErrorMessage(error));
        } finally {
          setBusy(false);
        }
      } else {
        onClose();
      }
      return;
    }
    if (step === 7 && !trainingVerified) {
      return;
    }
    const next = step + 1;
    setBusy(true);
    const updated = await persistProgress(step);
    setBusy(false);
    if (!updated) {
      return;
    }
    setStep(next);
    setTrainingResult(null);
    setTrainingChoice(null);
    setTrainingVerified(false);
    setNotice(null);
  }

  async function skip(): Promise<void> {
    if (busy) {
      return;
    }
    setBusy(true);
    try {
      const result = await api.academyUpdateOnboarding({
        client_id: clientId,
        action: 'skip',
      });
      onProfile(result.profile);
      onClose();
    } catch (error) {
      setNotice(academyErrorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  async function startTrial(): Promise<void> {
    if (busy) {
      return;
    }
    setBusy(true);
    const updated = await persistProgress(9);
    setBusy(false);
    if (updated) {
      onStartTrial();
    }
  }

  if (mode === 'howto') {
    return <HowToContent onClose={onClose} onReplay={onReplay} />;
  }

  const info = STEPS[step - 1] ?? STEPS[0];
  const trainingOptions = training.options;

  return (
    <div className="arena-modal-backdrop arena-onboarding-backdrop">
      <div className="arena-modal arena-onboarding academy-experience" role="dialog" aria-modal="true" aria-labelledby="experience-title">
        <div className="arena-onboarding-mascot">
          <Mascot
            size="xl"
            state={step === 10 && completed ? 'success' : step === 7 && trainingResult ? (trainingResult.correct ? 'success' : 'failure') : step === 8 || step === 9 ? 'battle' : 'default'}
            message={step === 1 ? 'Привет, агент! Я кот Анонимус. Давай разберёмся с SaltTalk.' : step === 10 ? 'Ты готов к приключению в Секретной сети!' : 'Я рядом и подскажу, если что.'}
          />
        </div>
        <div className="arena-onboarding-copy">
          <div className="academy-onboarding-topline">
            <span className="arena-kicker">// ПРОФИЛЬ #1337 · FIRST AGENT EXPERIENCE</span>
            <button type="button" className="arena-link-btn" onClick={() => void skip()} disabled={busy}>Пропустить обучение</button>
          </div>
          <div className="academy-progress-dots" aria-hidden="true">
            {STEPS.map((_, index) => (
              <span key={index} className={index + 1 === step ? 'is-current' : index + 1 < step ? 'is-done' : ''} />
            ))}
          </div>
          <span className="arena-kicker">{info.kicker}</span>
          <h2 id="experience-title">{info.title}</h2>
          {notice && <p className="academy-notice-text" role="status">{notice}</p>}

          {step === 1 && (
            <div className="arena-onboarding-block">
              <p>Добро пожаловать в <strong>SaltTalk: Secret Network Academy</strong>! Здесь ты научишься читать и создавать сообщения на солёном языке, разберёшься в IT-терминах и сможешь тренироваться на Хакерской арене.</p>
              <p>Я — кот Анонимус, твой наставник. Всё это безопасно и создано для обучения.</p>
            </div>
          )}
          {step === 2 && (
            <div className="arena-onboarding-block">
              <p><strong>SaltTalk</strong> — это переводчик и игровая академия. Обычный русский текст превращается в «солёный» по простому правилу, а затем его можно расшифровать обратно.</p>
              <p>На безопасных примерах ты узнаешь, как устроены языки и данные, и познакомишься с основами кибербезопасности. Реальные пароли и взломы здесь не нужны.</p>
            </div>
          )}
          {step === 3 && (
            <div className="arena-onboarding-block">
              <p>Солёный язык звучит как «масамаса». Это не случайный набор букв: в нём есть строгое правило для русских гласных.</p>
              <div className="academy-howto-example"><code>мама → масамаса</code><code>кот → косот</code></div>
            </div>
          )}
          {step === 4 && (
            <div className="arena-onboarding-block">
              <p><strong>Правило вставки:</strong> после каждой русской гласной (<em>а, е, ё, и, о, у, ы, э, ю, я</em>) добавляется буква «с» и та же самая гласная.</p>
              <p>Согласные, пробелы, знаки препинания, цифры и эмодзи остаются без изменений. Регистр гласной сохраняется.</p>
              <div className="academy-howto-example"><code>Привет! → Присивесет!</code><code>123 🧂 → 123 🧂</code></div>
            </div>
          )}
          {step === 5 && (
            <div className="arena-onboarding-block">
              <p>Проверим на настоящем переводчике SaltTalk. Отправляем фразу <strong>«Мама мыла раму!»</strong> через API перевода:</p>
              {exampleLoading && <p className="arena-muted-text">Переводчик обрабатывает фразу…</p>}
              {exampleError && <p className="arena-error-text">{exampleError}</p>}
              {saltyExample && (
                <div className="academy-howto-live">
                  <span>Обычная фраза: <strong>{plainExample}</strong></span>
                  <span>Солёная фраза: <strong>{saltyExample}</strong></span>
                </div>
              )}
            </div>
          )}
          {step === 6 && (
            <div className="arena-onboarding-block">
              <p>Теперь обратная расшифровка: переводчик убирает тройки «гласная + с + та же гласная» и возвращает обычный текст.</p>
              {exampleLoading && <p className="arena-muted-text">Расшифровываем…</p>}
              {exampleError && <p className="arena-error-text">{exampleError}</p>}
              {decodedExample && (
                <div className="academy-howto-live">
                  <span>Солёная фраза: <strong>{saltyExample}</strong></span>
                  <span>После расшифровки: <strong>{decodedExample}</strong></span>
                </div>
              )}
            </div>
          )}
          {step === 7 && (
            <div className="arena-onboarding-block">
              <p>Первая тренировочная задача: как звучит слово <strong>«кот»</strong> на солёном языке? Выбери вариант — сервер проверит ответ.</p>
              <div className="academy-quiz-options">
                {trainingOptions.map((option, index) => {
                  const chosen = trainingChoice === option.id;
                  const isCorrect = Boolean(trainingResult?.correct) && chosen;
                  const isWrong = Boolean(trainingResult && !trainingResult.correct) && chosen;
                  return (
                    <button
                      key={option.id}
                      type="button"
                      className={[
                        'academy-quiz-option',
                        chosen ? 'is-selected' : '',
                        isCorrect ? 'is-correct' : '',
                        isWrong ? 'is-wrong' : '',
                      ]
                        .filter(Boolean)
                        .join(' ')}
                      disabled={busy}
                      onClick={() => {
                        setTrainingChoice(option.id);
                        setTrainingResult(null);
                        setTrainingVerified(false);
                      }}
                    >
                      <span>{String.fromCharCode(65 + index)}</span>
                      {option.text}
                    </button>
                  );
                })}
              </div>
              {trainingResult && (
                <div
                  className={`academy-quiz-result ${trainingResult.correct ? 'is-correct' : 'is-wrong'}`}
                  role="status"
                >
                  <strong>
                    {trainingResult.correct
                      ? `Верно! «кот» → «${trainingResult.correctDisplay ?? 'косот'}».`
                      : 'Пока неверно. Прочитай правило и попробуй ещё раз.'}
                  </strong>
                  <span>{trainingResult.explanation}</span>
                </div>
              )}
              <button
                type="button"
                className="arena-btn arena-btn-primary"
                disabled={!trainingChoice || busy || Boolean(trainingResult?.correct)}
                onClick={() => void checkTraining()}
              >
                Проверить задачу
              </button>
            </div>
          )}
          {step === 8 && (
            <div className="arena-onboarding-block">
              <p><strong>Hacker Arena</strong> — это тренировочные дуэли с ботом. В матче 6 раундов: нужно быстрее и точнее переводить слова, расшифровывать послания и выбирать правильный перевод предложений.</p>
              <ul className="arena-onboarding-steps">
                <li><span>+</span><div><strong>Очки:</strong><span>+100 за верный ответ, штраф −25 за ошибку или истёкшее время.</span></div></li>
                <li><span>⏱</span><div><strong>Таймер:</strong><span>30 секунд на раунд. Серия верных ответов даёт бонус XP.</span></div></li>
                <li><span>★</span><div><strong>Победа:</strong><span>итоговый счёт не меньше счёта тренировочного бота. Сложность меняет награды.</span></div></li>
              </ul>
            </div>
          )}
          {step === 9 && (
            <div className="arena-onboarding-block">
              <p>Попробуй свои силы в пробном матче с ботом на лёгкой сложности. Это безопасная тренировка: ошибки ничего не ломают, а награды идут в твой профиль. Побеждать в пробном матче необязательно — важно завершить его.</p>
              {profile.onboarding.trial_completed ? (
                <div className="academy-quiz-result is-correct" role="status">
                  <strong>Пробный матч завершён</strong>
                  <span>Можно продолжить обучение и получить первое достижение.</span>
                </div>
              ) : (
                <p className="arena-muted-text">Пробный матч обязателен для завершения обучения: его можно продолжить после выхода или начать заново.</p>
              )}
              <div className="academy-onboarding-actions">
                <button type="button" className="arena-btn arena-btn-primary" disabled={busy} onClick={() => void startTrial()}>
                  {profile.onboarding.trial_completed ? 'Сыграть пробный матч ещё раз' : 'Сыграть пробный матч'}
                </button>
                {profile.onboarding.trial_completed && (
                  <button type="button" className="arena-btn arena-btn-secondary" onClick={() => void goNext()}>Продолжить обучение</button>
                )}
              </div>
            </div>
          )}
          {step === 10 && (
            <div className="arena-onboarding-block">
              <p>Ты прошёл все шаги знакомства! За завершение обучения начисляется первое достижение <strong>«Первые шаги агента»</strong> и бонусный опыт.</p>
              {!completed ? (
                <button type="button" className="arena-btn arena-btn-primary" disabled={busy} onClick={() => void goNext()}>Получить первое достижение</button>
              ) : (
                <div className="academy-quiz-result is-correct">
                  <strong>Достижение получено: «Первые шаги агента»</strong>
                  <span>Теперь тебе открыты Hacker Dictionary, Knowledge Vault, IT Academy и Cyber Missions.</span>
                </div>
              )}
            </div>
          )}

          {step !== 9 && (
            <div className="academy-onboarding-actions">
              {step > 1 && (
                <button
                  type="button"
                  className="arena-btn arena-btn-secondary"
                  disabled={busy}
                  onClick={() => {
                    setStep(step - 1);
                    setTrainingResult(null);
                    setTrainingChoice(null);
                    setTrainingVerified(false);
                  }}
                >
                  ← Назад
                </button>
              )}
              {step < 10 && (
                <button type="button" className="arena-btn arena-btn-primary" disabled={busy || (step === 7 && !trainingVerified)} onClick={() => void goNext()}>
                  Далее →
                </button>
              )}
              {step === 10 && completed && (
                <button type="button" className="arena-btn arena-btn-primary" onClick={onClose}>Войти в Академию</button>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

export function SecretAcademy({ onOpenArena, onOpenPlayground }: SecretAcademyProps) {
  const [clientId, setClientId] = useState('');
  const [content, setContent] = useState<AcademyContent | null>(null);
  const [profile, setProfile] = useState<AcademyProfile | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<AcademyTab>('overview');
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [nicknameDraft, setNicknameDraft] = useState('');
  const [search, setSearch] = useState('');
  const [categoryFilter, setCategoryFilter] = useState('all');
  const [difficultyFilter, setDifficultyFilter] = useState<'all' | AcademyDifficulty>('all');
  const [statusFilter, setStatusFilter] = useState<CardFilter>('all');
  const [vaultCategory, setVaultCategory] = useState('all');
  const [vaultStatus, setVaultStatus] = useState<CardFilter>('all');

  const [selectedTermId, setSelectedTermId] = useState<string | null>(null);
  const [quizSelection, setQuizSelection] = useState<string | null>(null);
  const [quizResult, setQuizResult] = useState<AcademyTermResult | null>(null);

  const [selectedLessonId, setSelectedLessonId] = useState<string | null>(null);
  const [lessonAnswer, setLessonAnswer] = useState<string | null>(null);
  const [lessonResult, setLessonResult] = useState<AcademyLessonResult | null>(null);

  const [review, setReview] = useState<AcademyReview | null>(null);
  const [experienceMode, setExperienceMode] = useState<'onboarding' | 'howto' | null>(null);
  const [levelCheckLevel, setLevelCheckLevel] = useState<number | null>(null);
  const [levelCheckChoice, setLevelCheckChoice] = useState<string | null>(null);
  const [levelCheckResult, setLevelCheckResult] = useState<AcademyLevelCheckResult | null>(null);
  const [leaderboard, setLeaderboard] = useState<AcademyLeaderboard | null>(null);
  const [selectedMissionId, setSelectedMissionId] = useState<string | null>(null);
  const [missionChoice, setMissionChoice] = useState<string | null>(null);
  const [missionMulti, setMissionMulti] = useState<string[]>([]);
  const [missionText, setMissionText] = useState('');
  const [missionResult, setMissionResult] = useState<AcademyMissionResult | null>(null);

  async function refreshReview(): Promise<void> {
    try {
      setReview(await api.academyReview(clientId));
    } catch {
      // Повторение — вспомогательный блок, ошибку покажем только в нём.
    }
  }

  async function refreshLeaderboard(): Promise<void> {
    try {
      setLeaderboard(await api.academyLeaderboard(clientId));
    } catch {
      // таблица лидеров обновится при следующем открытии
    }
  }

  async function loadAcademy(): Promise<void> {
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
      setNicknameDraft(loadedProfile.nickname);
      let openHowto = false;
      try {
        openHowto = window.sessionStorage.getItem('salttalk.academy.openHowto') === '1';
        if (openHowto) window.sessionStorage.removeItem('salttalk.academy.openHowto');
      } catch {
        // ignore
      }
      if (openHowto) {
        setExperienceMode('howto');
      } else if (
        loadedProfile.onboarding.status === 'not_started' ||
        loadedProfile.onboarding.status === 'in_progress'
      ) {
        setExperienceMode('onboarding');
      }
    } catch (loadError) {
      setError(academyErrorMessage(loadError));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void loadAcademy();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (tab === 'leaderboard') {
      void refreshLeaderboard();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab]);

  const termById = useMemo(() => {
    const map = new Map<string, AcademyTerm>();
    content?.terms.forEach((term) => map.set(term.id, term));
    return map;
  }, [content]);

  const cardByTerm = useMemo(() => {
    const map = new Map(profile?.cards.map((card) => [card.term_id, card]) ?? []);
    return map;
  }, [profile]);

  const lessons = useMemo(
    () => content?.modules.flatMap((module) => module.lessons) ?? [],
    [content],
  );
  const selectedTerm = selectedTermId ? termById.get(selectedTermId) ?? null : null;
  const selectedLesson = selectedLessonId
    ? lessons.find((lesson) => lesson.id === selectedLessonId) ?? null
    : null;
  const selectedLessonModuleTitle = selectedLesson
    ? content?.modules.find((module) =>
        module.lessons.some((lesson) => lesson.id === selectedLesson.id),
      )?.title ?? 'IT Academy'
    : '';
  const missions = content?.missions ?? [];
  const selectedMission = selectedMissionId
    ? missions.find((mission) => mission.id === selectedMissionId) ?? null
    : null;
  const completedMissionIds = new Set(profile?.missions.map((item) => item.mission_id) ?? []);

  const filteredTerms = useMemo(() => {
    if (!content) {
      return [];
    }
    const query = search.trim().toLocaleLowerCase('ru-RU');
    return content.terms.filter((term) => {
      const status = cardByTerm.get(term.id)?.status ?? 'new';
      if (categoryFilter !== 'all' && term.category !== categoryFilter) {
        return false;
      }
      if (difficultyFilter !== 'all' && term.difficulty !== difficultyFilter) {
        return false;
      }
      if (statusFilter !== 'all' && status !== statusFilter) {
        return false;
      }
      if (!query) {
        return true;
      }
      return (
        term.term.toLocaleLowerCase('ru-RU').includes(query) ||
        term.translation.toLocaleLowerCase('ru-RU').includes(query) ||
        term.explanation.toLocaleLowerCase('ru-RU').includes(query)
      );
    }).sort((a, b) => a.learning_level - b.learning_level);
  }, [content, search, categoryFilter, difficultyFilter, statusFilter, cardByTerm]);

  const vaultCards = useMemo(() => {
    if (!profile) {
      return [];
    }
    return profile.cards
      .map((card) => ({ card, term: termById.get(card.term_id) }))
      .filter((item): item is { card: (typeof profile.cards)[number]; term: AcademyTerm } =>
        Boolean(item.term),
      )
      .filter(({ card, term }) => {
        if (vaultCategory !== 'all' && term.category !== vaultCategory) {
          return false;
        }
        if (vaultStatus !== 'all' && card.status !== vaultStatus) {
          return false;
        }
        const query = search.trim().toLocaleLowerCase('ru-RU');
        if (!query) {
          return true;
        }
        return (
          term.term.toLocaleLowerCase('ru-RU').includes(query) ||
          term.translation.toLocaleLowerCase('ru-RU').includes(query)
        );
      })
      .sort((a, b) => (b.card.unlocked_at ?? '').localeCompare(a.card.unlocked_at ?? ''));
  }, [profile, termById, vaultCategory, vaultStatus, search]);

  function openTerm(termId: string): void {
    setSelectedTermId(termId);
    setQuizSelection(null);
    setQuizResult(null);
  }

  function closeTerm(): void {
    setSelectedTermId(null);
    setQuizSelection(null);
    setQuizResult(null);
  }

  async function handleSaveNickname(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    if (!nicknameDraft.trim() || busy) {
      return;
    }
    setBusy(true);
    try {
      const result = await api.academyUpdateNickname({
        client_id: clientId,
        nickname: nicknameDraft.trim(),
      });
      setProfile(result.profile);
      setNicknameDraft(result.profile.nickname);
      void refreshReview();
      setNotice('Никнейм сохранён в профиле агента.');
    } catch (saveError) {
      setNotice(academyErrorMessage(saveError));
    } finally {
      setBusy(false);
    }
  }

  function applyTermResult(result: AcademyTermResult): void {
    setProfile(result.profile);
    void refreshReview();
    setQuizResult(result);
    if (result.profile.rank.id !== profile?.rank.id && result.rank_up) {
      setNotice(`Новый ранг: ${result.profile.rank.title}!`);
    } else if (result.new_achievements.length > 0) {
      setNotice(
        `Достижение: ${result.new_achievements.map((item) => item.title).join(', ')} (+${result.achievement_xp} XP)`,
      );
    }
  }

  async function handleCheckTerm(): Promise<void> {
    if (!selectedTerm || quizSelection === null || busy) {
      return;
    }
    setBusy(true);
    try {
      const result = await api.academyStudyTerm(selectedTerm.id, {
        client_id: clientId,
        option_id: quizSelection,
      });
      applyTermResult(result);
    } catch (quizError) {
      setNotice(academyErrorMessage(quizError));
    } finally {
      setBusy(false);
    }
  }

  async function handleCardStatus(termId: string, status: 'learning' | 'mastered'): Promise<void> {
    if (busy) {
      return;
    }
    setBusy(true);
    try {
      const result = await api.academySetCardStatus(termId, {
        client_id: clientId,
        status,
      });
      setProfile(result.profile);
      void refreshReview();
      if (result.new_achievements.length > 0) {
        setNotice(
          `Достижение: ${result.new_achievements.map((item) => item.title).join(', ')} (+${result.achievement_xp} XP)`,
        );
      } else if (result.rank_up) {
        setNotice(`Новый ранг: ${result.profile.rank.title}!`);
      }
    } catch (statusError) {
      setNotice(academyErrorMessage(statusError));
    } finally {
      setBusy(false);
    }
  }

  function selectLesson(lesson: AcademyLesson | null): void {
    setSelectedLessonId(lesson?.id ?? null);
    setLessonAnswer(null);
    setLessonResult(null);
  }

  async function handleCompleteLesson(): Promise<void> {
    if (!selectedLesson || lessonAnswer === null || busy) {
      return;
    }
    setBusy(true);
    try {
      const result = await api.academyCompleteLesson(selectedLesson.id, {
        client_id: clientId,
        option_id: lessonAnswer,
      });
      setProfile(result.profile);
      void refreshReview();
      setLessonResult(result);
      if (result.correct && result.new_achievements.length > 0) {
        setNotice(`Достижение: ${result.new_achievements.map((item) => item.title).join(', ')}`);
      } else if (result.correct && result.rank_up) {
        setNotice(`Новый ранг: ${result.profile.rank.title}!`);
      }
    } catch (lessonError) {
      setNotice(academyErrorMessage(lessonError));
    } finally {
      setBusy(false);
    }
  }

  function selectMission(mission: AcademyMission | null): void {
    setSelectedMissionId(mission?.id ?? null);
    setMissionChoice(null);
    setMissionMulti([]);
    setMissionText('');
    setMissionResult(null);
  }

  async function handleCompleteMission(): Promise<void> {
    if (!selectedMission || busy) {
      return;
    }
    const kind = selectedMission.task.kind;
    if (kind === 'single_choice' && missionChoice === null) {
      return;
    }
    if (kind === 'multi_select' && missionMulti.length === 0) {
      return;
    }
    if (kind === 'text_input' && !missionText.trim()) {
      return;
    }
    setBusy(true);
    try {
      const result = await api.academyCompleteMission(selectedMission.id, {
        client_id: clientId,
        option_id: kind === 'single_choice' ? missionChoice : null,
        option_ids: kind === 'multi_select' ? [...missionMulti] : null,
        text: kind === 'text_input' ? missionText : null,
      });
      setProfile(result.profile);
      void refreshReview();
      setMissionResult(result);
      if (result.correct && result.new_achievements.length > 0) {
        setNotice(`Достижение: ${result.new_achievements.map((item) => item.title).join(', ')}`);
      } else if (result.correct && result.rank_up) {
        setNotice(`Новый ранг: ${result.profile.rank.title}!`);
      }
    } catch (missionError) {
      setNotice(academyErrorMessage(missionError));
    } finally {
      setBusy(false);
    }
  }

  async function handleLevelCheck(): Promise<void> {
    if (levelCheckLevel === null || levelCheckChoice === null || busy) {
      return;
    }
    setBusy(true);
    try {
      const result = await api.academySubmitLevelCheck(levelCheckLevel, {
        client_id: clientId,
        option_id: levelCheckChoice,
      });
      setProfile(result.profile);
      setLevelCheckResult(result);
      void refreshReview();
      if (result.correct) {
        setNotice(result.message);
      }
    } catch (checkError) {
      setNotice(academyErrorMessage(checkError));
    } finally {
      setBusy(false);
    }
  }

  if (loading) {
    return (
      <div className="arena-shell academy-shell">
        <div className="arena-backdrop" aria-hidden="true">
          <div className="arena-grid-lines" />
          <div className="arena-scanlines" />
        </div>
        <main className="arena-main academy-loading">
          <Mascot size="lg" state="thinking" message="Подключаемся к Secret Network Academy…" />
          <p>Загружаем архив знаний и профиль агента…</p>
        </main>
      </div>
    );
  }

  if (error || !content || !profile) {
    return (
      <div className="arena-shell academy-shell">
        <div className="arena-backdrop" aria-hidden="true">
          <div className="arena-grid-lines" />
          <div className="arena-scanlines" />
        </div>
        <main className="arena-main academy-loading">
          <Mascot size="lg" state="failure" message="Не удалось открыть архив знаний." />
          <p className="arena-error-text">{error ?? 'Неизвестная ошибка'}</p>
          <button type="button" className="arena-btn arena-btn-primary" onClick={() => void loadAcademy()}>
            Повторить подключение
          </button>
        </main>
      </div>
    );
  }

  const lessonIdsDone = new Set(profile.lessons.map((item) => item.lesson_id));
  const currentCard = selectedTerm ? cardByTerm.get(selectedTerm.id) : undefined;
  const currentStatus = (currentCard?.status ?? 'new') as 'new' | 'learning' | 'mastered';

  return (
    <div className="arena-shell academy-shell">
      <div className="arena-backdrop" aria-hidden="true">
        <div className="arena-grid-lines" />
        <div className="arena-scanlines" />
        <span className="arena-orb arena-orb-violet" />
        <span className="arena-orb arena-orb-cyan" />
        <span className="arena-orb arena-orb-lime" />
      </div>

      <header className="arena-header">
        <div className="arena-topline">
          <div className="arena-brand">
            <span className="arena-brand-mascot">
              <Mascot size="sm" state="default" />
            </span>
            <span className="arena-brand-copy">
              <span className="arena-brand-name">SALTTALK</span>
              <span className="arena-brand-sub">СЕКРЕТНАЯ СЕТЬ · ACADEMY</span>
            </span>
          </div>
          <nav className="arena-nav" aria-label="Разделы SaltTalk">
            <button type="button" className="arena-nav-btn is-active" aria-current="page">
              <span className="arena-nav-code">04</span>
              Академия
            </button>
            <button type="button" className="arena-nav-btn" onClick={onOpenArena}>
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
              onClick={() => setExperienceMode('howto')}
            >
              <span aria-hidden="true">?</span>
              Как играть?
            </button>
            <button
              type="button"
              className="arena-settings-btn"
              onClick={() => setTab('overview')}
            >
              <span aria-hidden="true">⚙</span>
              Профиль
            </button>
          </div>
        </div>

        <section className="arena-hud academy-hud" aria-label="Профиль агента">
          <div className="arena-profile academy-profile-static">
            <span className="arena-avatar" aria-hidden="true">
              <span className="arena-avatar-ears" />
              <span className="arena-avatar-mask">?</span>
            </span>
            <span className="arena-profile-copy">
              <span className="arena-profile-label">Профиль агента</span>
              <strong>{profile.nickname}</strong>
            </span>
          </div>
          <div className="arena-hud-level">
            <div className="arena-hud-level-row">
              <span className="arena-hud-level-badge">{profile.rank.title}</span>
              <span className="arena-hud-xp">Опыт (XP): {profile.xp}</span>
            </div>
            <div className="academy-rank-dots" aria-hidden="true">
              {['Новичок', 'Explorer', 'Defender', 'Analyst', 'Guardian'].map((label, index) => (
                <span
                  key={label}
                  className={index <= profile.rank.index ? 'is-done' : undefined}
                  title={label}
                />
              ))}
            </div>
          </div>
          <div className="arena-hud-stat">
            <span>Карточки</span>
            <strong>
              {profile.stats.cards_unlocked}/{content.terms.length}
            </strong>
          </div>
          <div className="arena-hud-stat">
            <span>Уроки</span>
            <strong>
              {profile.stats.lessons_completed}/{lessons.length}
            </strong>
          </div>
        </section>

        <div className="academy-tabs" role="tablist" aria-label="Разделы академии">
          {(
            [
              ['overview', 'Обзор'],
              ['dictionary', 'Hacker Dictionary'],
              ['vault', 'Knowledge Vault'],
              ['academy', 'IT Academy'],
              ['missions', 'Cyber Missions'],
              ['review', 'Повторение'],
              ['leaderboard', 'Лидеры'],
            ] as const
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={tab === id}
              className={`academy-tab ${tab === id ? 'is-active' : ''}`}
              onClick={() => {
                setTab(id);
                setNotice(null);
              }}
            >
              {label}
            </button>
          ))}
        </div>
      </header>

      <main className="arena-main academy-main">
        {notice && (
          <div className="academy-notice" role="status">
            <span>{notice}</span>
            <button type="button" onClick={() => setNotice(null)} aria-label="Скрыть уведомление">
              ✕
            </button>
          </div>
        )}

        {tab === 'overview' && (
          <div className="academy-overview">
            <section className="academy-hero">
              <div className="academy-hero-copy">
                <span className="arena-kicker">// SECRET NETWORK ACADEMY</span>
                <h1>Стань хранителем Секретной сети</h1>
                <p>
                  Изучай настоящие IT-термины, собирай карточки в Knowledge Vault, проходи
                  уроки и применяй знания в безопасных миссиях и на арене.
                </p>
                <div className="academy-hero-actions">
                  <button
                    type="button"
                    className="arena-btn arena-btn-primary"
                    onClick={() => setTab('dictionary')}
                  >
                    Открыть Hacker Dictionary
                  </button>
                  <button
                    type="button"
                    className="arena-btn arena-btn-secondary"
                    onClick={() => setTab('academy')}
                  >
                    Продолжить обучение
                  </button>
                  <button
                    type="button"
                    className="arena-btn arena-btn-ghost"
                    onClick={() => {
                      try {
                        window.sessionStorage.setItem('salttalk.arena.openPvp', '1');
                      } catch {
                        // ignore
                      }
                      onOpenArena();
                    }}
                  >
                    ⚔ PvP-арена
                  </button>
                </div>
              </div>
              <div className="academy-hero-mascot">
                <Mascot
                  size="xl"
                  state="default"
                  message={
                    profile.rank.index === 0
                      ? 'Привет, агент! Начни с первой карточки словаря.'
                      : `Отличный прогресс! Ты уже ${profile.rank.title}.`
                  }
                />
              </div>
            </section>

            <section className="academy-overview-grid">
              <article className="arena-panel academy-profile-panel">
                <div className="arena-panel-head">
                  <h2>Профиль агента</h2>
                  <span className="arena-panel-tag">ранг {profile.rank.index + 1}/5</span>
                </div>
                <form className="academy-nickname-form" onSubmit={(event) => void handleSaveNickname(event)}>
                  <label htmlFor="academy-nickname">Никнейм</label>
                  <div>
                    <input
                      id="academy-nickname"
                      className="arena-input"
                      value={nicknameDraft}
                      maxLength={30}
                      onChange={(event) => setNicknameDraft(event.target.value)}
                      placeholder="1337"
                    />
                    <button type="submit" className="arena-btn arena-btn-primary" disabled={busy}>
                      Сохранить
                    </button>
                  </div>
                </form>
                <div className="academy-rank-card">
                  <span className="arena-kicker">// ТЕКУЩИЙ РАНГ</span>
                  <h3>{profile.rank.title}</h3>
                  <p>{profile.rank.description}</p>
                  {profile.next_rank ? (
                    <div className="academy-next-rank">
                      <strong>Следующий ранг: {profile.next_rank.title}</strong>
                      <ul>
                        {profile.next_rank.requirements.map((req) => (
                          <li key={req.key} className={req.met ? 'is-met' : undefined}>
                            <span>{REQUIREMENT_LABEL[req.key] ?? req.key}</span>
                            <span>
                              {req.current} / {req.target}
                            </span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  ) : (
                    <p className="academy-max-rank">★ Максимальный ранг достигнут!</p>
                  )}
                </div>
                <div className="academy-mini-stats">
                  <div>
                    <span>Опыт (XP)</span>
                    <strong>{profile.xp}</strong>
                  </div>
                  <div>
                    <span>Карточки</span>
                    <strong>{profile.stats.cards_unlocked}</strong>
                  </div>
                  <div>
                    <span>Выучено</span>
                    <strong>{profile.stats.cards_mastered}</strong>
                  </div>
                  <div>
                    <span>Уроки</span>
                    <strong>{profile.stats.lessons_completed}</strong>
                  </div>
                  <div>
                    <span>Миссии</span>
                    <strong>{profile.stats.missions_completed}</strong>
                  </div>
                  <div>
                    <span>PvP-рейтинг</span>
                    <strong>{profile.pvp.rating}</strong>
                  </div>
                  <div>
                    <span>PvP победы</span>
                    <strong>{profile.pvp.wins}</strong>
                  </div>
                  <div>
                    <span>PvP ничьи</span>
                    <strong>{profile.pvp.draws}</strong>
                  </div>
                </div>
                <div className="academy-daily-bonus" role="status">
                  <span className="arena-task-label">Дневной бонус за повторение</span>
                  <strong>
                    {profile.daily_bonus.repeat_xp_earned_today} / {profile.daily_bonus.repeat_xp_limit} XP
                  </strong>
                  <span>
                    {profile.daily_bonus.repeat_xp_remaining > 0
                      ? `Осталось сегодня: ${profile.daily_bonus.repeat_xp_remaining} XP за повторение изученных терминов.`
                      : 'Дневной бонус за повторение получен. Продолжай тренироваться — новые знания всегда доступны.'}
                  </span>
                </div>
              </article>

              <article className="arena-panel academy-achievements-panel">
                <div className="arena-panel-head">
                  <h2>Достижения</h2>
                  <span className="arena-panel-count">
                    {profile.stats.achievements}/{profile.achievements.length}
                  </span>
                </div>
                <div className="academy-achievements-list">
                  {profile.achievements.map((achievement) => (
                    <div
                      key={achievement.id}
                      className={`academy-achievement ${achievement.unlocked ? 'is-unlocked' : ''}`}
                    >
                      <span className="academy-achievement-icon" aria-hidden="true">
                        {achievement.unlocked ? '★' : '☆'}
                      </span>
                      <div>
                        <strong>{achievement.title}</strong>
                        <span>{achievement.description}</span>
                      </div>
                      <span className="academy-achievement-xp">+{achievement.xp_reward} XP</span>
                    </div>
                  ))}
                </div>
              </article>
            </section>

            <section className="academy-overview-grid">
              <article className="arena-panel">
                <div className="arena-panel-head">
                  <h2>История обучения</h2>
                  <span className="arena-panel-count">{profile.history.length}</span>
                </div>
                {profile.history.length === 0 ? (
                  <p className="arena-empty">
                    Здесь появится история: открытые карточки, пройденные уроки и достижения.
                  </p>
                ) : (
                  <ul className="academy-history-list">
                    {profile.history.slice(0, 10).map((item) => (
                      <li key={item.id}>
                        <span className="academy-history-icon" aria-hidden="true">
                          {HISTORY_KIND_ICON[item.kind] ?? '•'}
                        </span>
                        <div>
                          <strong>{item.title}</strong>
                          <span>{formatDate(item.created_at)}</span>
                        </div>
                        {item.xp_delta > 0 && <span className="academy-history-xp">+{item.xp_delta} XP</span>}
                      </li>
                    ))}
                  </ul>
                )}
              </article>

              <article className="arena-panel">
                <div className="arena-panel-head">
                  <h2>Онлайн PvP</h2>
                  <span className="arena-panel-tag">рейтинг {profile.pvp.rating}</span>
                </div>
                <div className="academy-pvp-summary">
                  <span>Победы: <strong>{profile.pvp.wins}</strong></span>
                  <span>Поражения: <strong>{profile.pvp.losses}</strong></span>
                  <span>Ничьи: <strong>{profile.pvp.draws}</strong></span>
                </div>
                {profile.pvp.recent.length === 0 ? (
                  <p className="arena-empty">
                    Онлайн-матчей пока нет. Сыграй настоящую дуэль с живым игроком на PvP-арене!
                  </p>
                ) : (
                  <ul className="academy-history-list">
                    {profile.pvp.recent.slice(0, 6).map((match) => (
                      <li key={match.match_id}>
                        <span className="academy-history-icon" aria-hidden="true">
                          {match.draw ? '=' : match.won ? '✓' : '✕'}
                        </span>
                        <div>
                          <strong>{match.opponent_nickname} · {match.score} : {match.opponent_score}</strong>
                          <span>{match.difficulty} · рейтинг {match.rating_before} → {match.rating_after}</span>
                        </div>
                        <span className="academy-history-xp">+{match.xp_awarded} XP</span>
                      </li>
                    ))}
                  </ul>
                )}
              </article>

              <article className="arena-panel">
                <div className="arena-panel-head">
                  <h2>Карта платформы</h2>
                  <span className="arena-panel-tag">Secret Network</span>
                </div>
                <div className="academy-roadmap">
                  <button type="button" className="academy-roadmap-item is-ready" onClick={() => setTab('dictionary')}>
                    <span className="academy-roadmap-code">01</span>
                    <span>
                      <strong>Hacker Dictionary</strong>
                      <span>30 терминов с объяснениями и контрольными вопросами.</span>
                    </span>
                  </button>
                  <button type="button" className="academy-roadmap-item is-ready" onClick={() => setTab('vault')}>
                    <span className="academy-roadmap-code">02</span>
                    <span>
                      <strong>Knowledge Vault</strong>
                      <span>Личная коллекция карточек и статусы изучения.</span>
                    </span>
                  </button>
                  <button type="button" className="academy-roadmap-item is-ready" onClick={() => setTab('academy')}>
                    <span className="academy-roadmap-code">03</span>
                    <span>
                      <strong>IT Academy</strong>
                      <span>8 модулей теории с примерами и мини-тестами.</span>
                    </span>
                  </button>
                  <button type="button" className="academy-roadmap-item is-ready" onClick={onOpenArena}>
                    <span className="academy-roadmap-code">04</span>
                    <span>
                      <strong>Cyber Arena</strong>
                      <span>Скоростные дуэли по расшифровке SaltTalk уже доступны.</span>
                    </span>
                  </button>
                  <button type="button" className="academy-roadmap-item is-ready" onClick={() => setTab('missions')}>
                    <span className="academy-roadmap-code">05</span>
                    <span>
                      <strong>Cyber Missions</strong>
                      <span>6 практических миссий: фишинг, пароли, шифрование, сети, логи и Web Security.</span>
                    </span>
                  </button>
                  <button type="button" className="academy-roadmap-item is-ready" onClick={() => setTab('review')}>
                    <span className="academy-roadmap-code">06</span>
                    <span>
                      <strong>Повторение знаний</strong>
                      <span>Карточки к повторению, работа над ошибками и рекомендации.</span>
                    </span>
                  </button>
                  <button type="button" className="academy-roadmap-item is-ready" onClick={() => setTab('leaderboard')}>
                    <span className="academy-roadmap-code">07</span>
                    <span>
                      <strong>Таблица лидеров</strong>
                      <span>Реальные профили агентов: XP, ранги, PvP-рейтинг и результаты дуэлей.</span>
                    </span>
                  </button>
                </div>
              </article>
            </section>
          </div>
        )}

        {tab === 'dictionary' && (
          <section className="academy-section">
            <div className="academy-section-head">
              <div>
                <span className="arena-kicker">// HACKER DICTIONARY</span>
                <h1>База IT-терминов</h1>
                <p>Английский термин, перевод, объяснение, пример и контрольный вопрос.</p>
              </div>
              <span className="academy-counter">
                {filteredTerms.length} / {content.terms.length} терминов
              </span>
            </div>
            <div className="academy-level-banner">
              <div>
                <strong>
                  Открыт уровень {profile.unlocked_level}:{' '}
                  {content.learning_levels.find((lvl) => lvl.level === profile.unlocked_level)?.title}
                </strong>
                <span>
                  Изучай базовые термины и закрепляй карточки как «Выучено» — следующие уровни
                  откроются после теста знаний или трёх выученных карточек уровня.
                </span>
              </div>
              <div className="academy-level-pills">
                {content.learning_levels.map((lvl) => (
                  <span
                    key={lvl.level}
                    className={`academy-level-pill ${lvl.level <= profile.unlocked_level ? 'is-unlocked' : ''}`}
                  >
                    {lvl.level} · {lvl.title}
                  </span>
                ))}
              </div>
            </div>
            {content.level_checks.some((check) => check.level > profile.unlocked_level) && (
              <div className="academy-level-checks">
                {content.level_checks
                  .filter((check) => check.level > profile.unlocked_level)
                  .map((check) => (
                    <button
                      key={check.level}
                      type="button"
                      className="academy-level-check-btn"
                      onClick={() => {
                        setLevelCheckLevel(check.level);
                        setLevelCheckChoice(null);
                        setLevelCheckResult(null);
                      }}
                    >
                      <strong>{check.title}</strong>
                      <span>Успешный тест сразу откроет уровень {check.level} · +{check.xp_reward} XP</span>
                    </button>
                  ))}
              </div>
            )}
            <div className="academy-filters">
              <input
                className="arena-input academy-search"
                type="search"
                placeholder="Поиск: Phishing, шифрование, DNS…"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
              />
              <select
                className="arena-input academy-select"
                aria-label="Категория"
                value={categoryFilter}
                onChange={(event) => setCategoryFilter(event.target.value)}
              >
                <option value="all">Все категории</option>
                {content.categories.map((category) => (
                  <option key={category} value={category}>
                    {category}
                  </option>
                ))}
              </select>
              <select
                className="arena-input academy-select"
                aria-label="Сложность"
                value={difficultyFilter}
                onChange={(event) => setDifficultyFilter(event.target.value as 'all' | AcademyDifficulty)}
              >
                <option value="all">Любая сложность</option>
                {content.difficulties.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.label}
                  </option>
                ))}
              </select>
              <select
                className="arena-input academy-select"
                aria-label="Статус изучения"
                value={statusFilter}
                onChange={(event) => setStatusFilter(event.target.value as CardFilter)}
              >
                <option value="all">Все статусы</option>
                <option value="new">Не изучено</option>
                <option value="learning">Изучаю</option>
                <option value="mastered">Выучено</option>
              </select>
            </div>
            <div className="academy-terms-grid">
              {filteredTerms.map((term) => {
                const status = (cardByTerm.get(term.id)?.status ?? 'new') as
                  | 'new'
                  | 'learning'
                  | 'mastered';
                const locked = term.learning_level > profile.unlocked_level;
                return (
                  <button
                    key={term.id}
                    type="button"
                    className={`academy-term-card status-${status} ${locked ? 'is-locked' : ''}`}
                    disabled={locked}
                    onClick={() => openTerm(term.id)}
                    title={locked ? 'Сначала открой уровень или пройди тест знаний' : undefined}
                  >
                    <span className="academy-term-card-top">
                      <span className="academy-term-category">
                        {term.learning_level} · {term.level_title}
                      </span>
                      <span className={`academy-status status-${status}`}>
                        {locked ? `Закрыто до ур. ${term.learning_level}` : STATUS_LABEL[status]}
                      </span>
                    </span>
                    <strong>{term.term}</strong>
                    <span className="academy-term-translation">{term.translation}</span>
                    {term.abbreviation && (
                      <span className="academy-term-abbr">{term.abbreviation}</span>
                    )}
                    <span className="academy-term-card-foot">
                      <span className={`academy-difficulty difficulty-${term.difficulty}`}>
                        {DIFFICULTY_LABEL[term.difficulty]}
                      </span>
                      <span aria-hidden="true">{locked ? '🔒 Закрыто' : 'Открыть →'}</span>
                    </span>
                  </button>
                );
              })}
            </div>
            {filteredTerms.length === 0 && (
              <p className="arena-empty">По этим фильтрам терминов не найдено. Попробуй изменить запрос.</p>
            )}
          </section>
        )}

        {tab === 'vault' && (
          <section className="academy-section">
            <div className="academy-section-head">
              <div>
                <span className="arena-kicker">// KNOWLEDGE VAULT</span>
                <h1>Хранилище знаний</h1>
                <p>Карточки сохраняются в профиле и остаются с тобой после любого матча.</p>
              </div>
              <div className="academy-vault-stats">
                <span>Всего: {profile.stats.cards_unlocked}</span>
                <span>Изучаю: {profile.stats.cards_learning}</span>
                <span>Выучено: {profile.stats.cards_mastered}</span>
              </div>
            </div>
            <div className="academy-filters">
              <input
                className="arena-input academy-search"
                type="search"
                placeholder="Поиск в архивe карточек…"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
              />
              <select
                className="arena-input academy-select"
                aria-label="Категория карточек"
                value={vaultCategory}
                onChange={(event) => setVaultCategory(event.target.value)}
              >
                <option value="all">Все категории</option>
                {content.categories.map((category) => (
                  <option key={category} value={category}>
                    {category}
                  </option>
                ))}
              </select>
              <select
                className="arena-input academy-select"
                aria-label="Статус карточек"
                value={vaultStatus}
                onChange={(event) => setVaultStatus(event.target.value as CardFilter)}
              >
                <option value="all">Все статусы</option>
                <option value="learning">Изучаю</option>
                <option value="mastered">Выучено</option>
              </select>
            </div>
            {vaultCards.length === 0 ? (
              <p className="arena-empty">
                Хранилище пока пусто. Открой Hacker Dictionary, ответь на контрольный вопрос — и
                карточка появится здесь.
              </p>
            ) : (
              <div className="academy-vault-grid">
                {vaultCards.map(({ card, term }) => (
                  <article key={term.id} className={`academy-vault-card status-${card.status}`}>
                    <div className="academy-term-card-top">
                      <span className="academy-term-category">{term.category}</span>
                      <span className={`academy-status status-${card.status}`}>
                        {STATUS_LABEL[card.status]}
                      </span>
                    </div>
                    <strong>{term.term}</strong>
                    <span className="academy-term-translation">{term.translation}</span>
                    <p>{term.explanation}</p>
                    <div className="academy-vault-actions">
                      <button
                        type="button"
                        className="arena-btn arena-btn-ghost"
                        onClick={() => openTerm(term.id)}
                      >
                        Повторить
                      </button>
                      {card.status === 'mastered' ? (
                        <button
                          type="button"
                          className="arena-btn arena-btn-ghost"
                          disabled={busy}
                          onClick={() => void handleCardStatus(term.id, 'learning')}
                        >
                          Изучаю
                        </button>
                      ) : (
                        <button
                          type="button"
                          className="arena-btn arena-btn-primary"
                          disabled={busy}
                          onClick={() => void handleCardStatus(term.id, 'mastered')}
                        >
                          Выучено
                        </button>
                      )}
                    </div>
                  </article>
                ))}
              </div>
            )}
          </section>
        )}

        {tab === 'academy' && (
          <section className="academy-section">
            <div className="academy-section-head">
              <div>
                <span className="arena-kicker">// IT ACADEMY</span>
                <h1>Образовательные модули</h1>
                <p>Короткая теория, реальные примеры, связанные карточки и мини-тест с наградой.</p>
              </div>
              <span className="academy-counter">
                Пройдено уроков: {profile.stats.lessons_completed} / {lessons.length}
              </span>
            </div>
            <div className="academy-lessons-layout">
              <div className="academy-modules-list">
                {content.modules.map((module, moduleIndex) => (
                  <article key={module.id} className="academy-module-card">
                    <div className="academy-module-head">
                      <span className="arena-mode-icon">{module.icon}</span>
                      <div>
                        <h2>{module.title}</h2>
                        <p>{module.subtitle}</p>
                      </div>
                      <span className="academy-module-index">// 0{moduleIndex + 1}</span>
                    </div>
                    {module.lessons.map((lesson) => {
                      const done = lessonIdsDone.has(lesson.id);
                      return (
                        <button
                          key={lesson.id}
                          type="button"
                          className={`academy-lesson-row ${selectedLessonId === lesson.id ? 'is-selected' : ''}`}
                          onClick={() => selectLesson(lesson)}
                        >
                          <span className="academy-lesson-mark" aria-hidden="true">
                            {done ? '✓' : module.icon}
                          </span>
                          <span>
                            <strong>{lesson.title}</strong>
                            <span>{lesson.summary}</span>
                          </span>
                          <span className={`academy-status ${done ? 'status-mastered' : 'status-new'}`}>
                            {done ? 'Пройдено' : 'Не пройдено'}
                          </span>
                        </button>
                      );
                    })}
                  </article>
                ))}
              </div>

              <aside className="arena-panel academy-lesson-panel">
                {!selectedLesson ? (
                  <div className="academy-lesson-empty">
                    <Mascot
                      size="md"
                      state="thinking"
                      message="Выбери урок слева — я помогу разобраться."
                    />
                  </div>
                ) : (
                  <>
                    <span className="arena-kicker">// {selectedLessonModuleTitle}</span>
                    <h2>{selectedLesson.title}</h2>
                    <p className="academy-lesson-summary">{selectedLesson.summary}</p>
                    <div className="academy-lesson-block">
                      <h3>Коротко о главном</h3>
                      <p>{selectedLesson.explanation}</p>
                    </div>
                    <div className="academy-lesson-block">
                      <h3>Примеры</h3>
                      <ul className="academy-examples">
                        {selectedLesson.examples.map((example) => (
                          <li key={example}>{example}</li>
                        ))}
                      </ul>
                    </div>
                    <div className="academy-lesson-block">
                      <h3>Связанные карточки</h3>
                      <div className="academy-related-terms">
                        {selectedLesson.related_terms.map((termId) => {
                          const term = termById.get(termId);
                          if (!term) {
                            return null;
                          }
                          return (
                            <button
                              key={termId}
                              type="button"
                              className="academy-related-chip"
                              onClick={() => openTerm(termId)}
                            >
                              {term.term}
                            </button>
                          );
                        })}
                      </div>
                    </div>
                    <div className="academy-lesson-quiz">
                      <span className="arena-task-label">Мини-тест</span>
                      <h3>{selectedLesson.question}</h3>
                      <div className="academy-quiz-options">
                        {selectedLesson.options.map((option, index) => {
                          const chosen = lessonAnswer === option.id;
                          const isCorrect = Boolean(lessonResult?.correct) && lessonResult?.correct_option_id === option.id;
                          const isWrong = Boolean(lessonResult && !lessonResult.correct) && chosen;
                          return (
                            <button
                              key={option.id}
                              type="button"
                              className={[
                                'academy-quiz-option',
                                chosen ? 'is-selected' : '',
                                isCorrect ? 'is-correct' : '',
                                isWrong ? 'is-wrong' : '',
                              ]
                                .filter(Boolean)
                                .join(' ')}
                              disabled={Boolean(lessonResult?.correct) || busy}
                              onClick={() => {
                                setLessonAnswer(option.id);
                                setLessonResult(null);
                              }}
                            >
                              <span>{String.fromCharCode(65 + index)}</span>
                              {option.text}
                            </button>
                          );
                        })}
                      </div>
                      {lessonResult && (
                        <div
                          className={`academy-quiz-result ${lessonResult.correct ? 'is-correct' : 'is-wrong'}`}
                          role="status"
                        >
                          <strong>{lessonResult.message}</strong>
                          {lessonResult.unlocked_cards.length > 0 && (
                            <span>
                              Новые карточки:{' '}
                              {lessonResult.unlocked_cards
                                .map((id) => termById.get(id)?.term ?? id)
                                .join(', ')}
                            </span>
                          )}
                          {!lessonResult.correct && (
                            <span>
                              Правильный ответ: {lessonResult.correct_display ?? ''}
                            </span>
                          )}
                        </div>
                      )}
                      <button
                        type="button"
                        className="arena-btn arena-btn-primary"
                        disabled={lessonAnswer === null || busy || Boolean(lessonResult?.correct)}
                        onClick={() => void handleCompleteLesson()}
                      >
                        Проверить и завершить урок
                      </button>
                      {lessonResult?.correct && (
                        <button
                          type="button"
                          className="arena-btn arena-btn-secondary"
                          onClick={() => selectLesson(selectedLesson)}
                        >
                          Пройти ещё раз (+5 XP за повторение)
                        </button>
                      )}
                    </div>
                    <div className="academy-lesson-reward">
                      <span>Награда за урок</span>
                      <strong>+{selectedLesson.xp_reward} XP</strong>
                      <span>
                        Карточки:{' '}
                        {selectedLesson.card_rewards
                          .map((id) => termById.get(id)?.term ?? id)
                          .join(', ')}
                      </span>
                    </div>
                  </>
                )}
              </aside>
            </div>
          </section>
        )}
        {tab === 'missions' && (
          <section className="academy-section">
            <div className="academy-section-head">
              <div>
                <span className="arena-kicker">// CYBER MISSIONS</span>
                <h1>Практические миссии</h1>
                <p>Безопасные учебные задания: только синтетические письма, логи, код и примеры.</p>
              </div>
              <span className="academy-counter">
                Пройдено миссий: {profile.stats.missions_completed} / {missions.length}
              </span>
            </div>
            <div className="academy-lessons-layout">
              <div className="academy-modules-list">
                {missions.map((mission, index) => {
                  const done = completedMissionIds.has(mission.id);
                  return (
                    <button
                      key={mission.id}
                      type="button"
                      className={`academy-mission-card ${selectedMissionId === mission.id ? 'is-selected' : ''}`}
                      onClick={() => selectMission(mission)}
                    >
                      <span className="academy-mission-index">0{index + 1}</span>
                      <span className="academy-mission-copy">
                        <strong>{mission.title}</strong>
                        <span>{mission.subtitle}</span>
                        <span className="academy-mission-meta">
                          {DIFFICULTY_LABEL[mission.difficulty]} · +{mission.xp_reward} XP
                        </span>
                      </span>
                      <span className={`academy-status ${done ? 'status-mastered' : 'status-new'}`}>
                        {done ? 'Пройдено' : 'Не пройдено'}
                      </span>
                    </button>
                  );
                })}
              </div>
              <aside className="arena-panel academy-lesson-panel">
                {!selectedMission ? (
                  <div className="academy-lesson-empty">
                    <Mascot
                      size="md"
                      state="thinking"
                      message="Выбери миссию слева — разберём её на учебном примере."
                    />
                  </div>
                ) : (
                  <>
                    <span className="arena-kicker">
                      // МИССИЯ · {DIFFICULTY_LABEL[selectedMission.difficulty]} · +{selectedMission.xp_reward} XP
                    </span>
                    <h2>{selectedMission.title}</h2>
                    <p className="academy-mission-subtitle">{selectedMission.subtitle}</p>
                    <div className="academy-lesson-block">
                      <h3>Сюжет</h3>
                      <p>{selectedMission.story}</p>
                    </div>
                    <div className="academy-lesson-block">
                      <h3>Цель</h3>
                      <p>{selectedMission.goal}</p>
                    </div>
                    <div className="academy-lesson-block">
                      <h3>Короткая справка</h3>
                      <p>{selectedMission.theory}</p>
                    </div>
                    <div className="academy-lesson-block">
                      <h3>Связанные карточки</h3>
                      <div className="academy-related-terms">
                        {selectedMission.related_terms.map((termId) => {
                          const term = termById.get(termId);
                          return term ? (
                            <button key={termId} type="button" className="academy-related-chip" onClick={() => openTerm(termId)}>
                              {term.term}
                            </button>
                          ) : null;
                        })}
                      </div>
                    </div>
                    <div className="academy-lesson-quiz">
                      <span className="arena-task-label">Интерактивное задание</span>
                      <div className="academy-mission-scenario">{selectedMission.task.scenario}</div>
                      <h3>{selectedMission.task.prompt}</h3>
                      {selectedMission.task.kind === 'text_input' ? (
                        <input
                          className="arena-input academy-mission-input"
                          value={missionText}
                          onChange={(event) => {
                            setMissionText(event.target.value);
                            setMissionResult(null);
                          }}
                          placeholder={selectedMission.task.placeholder ?? 'Введи ответ'}
                          disabled={Boolean(missionResult?.correct) || busy}
                        />
                      ) : (
                        <div className="academy-quiz-options">
                          {(selectedMission.task.options ?? []).map((option, index) => {
                            const selected =
                              selectedMission.task.kind === 'multi_select'
                                ? missionMulti.includes(option.id)
                                : missionChoice === option.id;
                            const isWrong =
                              Boolean(missionResult && !missionResult.correct) && selected;
                            return (
                              <button
                                key={option.id}
                                type="button"
                                className={[
                                  'academy-quiz-option',
                                  selected ? 'is-selected' : '',
                                  isWrong ? 'is-wrong' : '',
                                ]
                                  .filter(Boolean)
                                  .join(' ')}
                                disabled={Boolean(missionResult?.correct) || busy}
                                aria-pressed={selected}
                                onClick={() => {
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
                                <span>{selectedMission.task.kind === 'multi_select' ? (selected ? '✓' : '+') : String.fromCharCode(65 + index)}</span>
                                {option.text}
                              </button>
                            );
                          })}
                        </div>
                      )}
                      {missionResult && (
                        <div
                          className={`academy-quiz-result ${missionResult.correct ? 'is-correct' : 'is-wrong'}`}
                          role="status"
                        >
                          <strong>{missionResult.message}</strong>
                          <span>{missionResult.explanation}</span>
                          <span>
                            Правильное решение:{' '}
                            {Array.isArray(missionResult.correct_display)
                              ? missionResult.correct_display.join(' · ')
                              : missionResult.correct_display}
                          </span>
                          {missionResult.unlocked_cards.length > 0 && (
                            <span>
                              Новые карточки:{' '}
                              {missionResult.unlocked_cards
                                .map((id) => termById.get(id)?.term ?? id)
                                .join(', ')}
                            </span>
                          )}
                        </div>
                      )}
                      <button
                        type="button"
                        className="arena-btn arena-btn-primary"
                        disabled={
                          busy ||
                          Boolean(missionResult?.correct) ||
                          (selectedMission.task.kind === 'single_choice' && missionChoice === null) ||
                          (selectedMission.task.kind === 'multi_select' && missionMulti.length === 0) ||
                          (selectedMission.task.kind === 'text_input' && !missionText.trim())
                        }
                        onClick={() => void handleCompleteMission()}
                      >
                        Проверить решение
                      </button>
                      {missionResult?.correct && (
                        <button
                          type="button"
                          className="arena-btn arena-btn-secondary"
                          onClick={() => selectMission(selectedMission)}
                        >
                          Пройти ещё раз (+5 XP за повторение)
                        </button>
                      )}
                    </div>
                    <div className="academy-lesson-reward">
                      <span>Награда за миссию</span>
                      <strong>+{selectedMission.xp_reward} XP</strong>
                      <span>
                        Карточки:{' '}
                        {selectedMission.card_rewards
                          .map((id) => termById.get(id)?.term ?? id)
                          .join(', ')}
                      </span>
                    </div>
                  </>
                )}
              </aside>
            </div>
          </section>
        )}

        {tab === 'review' && (
          <section className="academy-section">
            <div className="academy-section-head">
              <div>
                <span className="arena-kicker">// REVIEW & RECOMMENDATIONS</span>
                <h1>Повторение знаний</h1>
                <p>Простой алгоритм: невыученные карточки, прошлые ошибки и рекомендации, что изучить дальше.</p>
              </div>
              <button type="button" className="arena-btn arena-btn-secondary" onClick={() => void refreshReview()}>
                Обновить план
              </button>
            </div>
            {!review ? (
              <p className="arena-empty">Загружаем план повторения…</p>
            ) : (
              <div className="academy-review-grid">
                <article className="arena-panel">
                  <div className="arena-panel-head">
                    <h2>Карточки к повторению</h2>
                    <span className="arena-panel-count">{review.due_cards.length}</span>
                  </div>
                  {review.due_cards.length === 0 ? (
                    <p className="arena-empty">Невыученных карточек нет — отличная работа!</p>
                  ) : (
                    <div className="academy-review-list">
                      {review.due_cards.map((termId) => {
                        const term = termById.get(termId);
                        return term ? (
                          <button key={termId} type="button" className="academy-review-item" onClick={() => openTerm(termId)}>
                            <strong>{term.term}</strong>
                            <span>{term.translation} · {STATUS_LABEL.learning}</span>
                          </button>
                        ) : null;
                      })}
                    </div>
                  )}
                </article>
                <article className="arena-panel">
                  <div className="arena-panel-head">
                    <h2>Работа над ошибками</h2>
                    <span className="arena-panel-count">{review.error_terms.length}</span>
                  </div>
                  {review.error_terms.length === 0 ? (
                    <p className="arena-empty">Ошибок в контрольных вопросах пока нет.</p>
                  ) : (
                    <div className="academy-review-list">
                      {review.error_terms.map((termId) => {
                        const term = termById.get(termId);
                        return term ? (
                          <button key={termId} type="button" className="academy-review-item is-error" onClick={() => openTerm(termId)}>
                            <strong>{term.term}</strong>
                            <span>Была ошибка · нажми, чтобы повторить</span>
                          </button>
                        ) : null;
                      })}
                    </div>
                  )}
                </article>
                <article className="arena-panel">
                  <div className="arena-panel-head">
                    <h2>Что изучить дальше</h2>
                    <span className="arena-panel-tag">рекомендации</span>
                  </div>
                  <div className="academy-review-list">
                    {review.recommended_terms.map((termId) => {
                      const term = termById.get(termId);
                      return term ? (
                        <button key={termId} type="button" className="academy-review-item" onClick={() => openTerm(termId)}>
                          <strong>{term.term}</strong>
                          <span>{term.category} · {DIFFICULTY_LABEL[term.difficulty]}</span>
                        </button>
                      ) : null;
                    })}
                  </div>
                  <div className="academy-review-next">
                    {review.next_lesson && (
                      <button
                        type="button"
                        className="arena-btn arena-btn-ghost"
                        onClick={() => {
                          const lesson = lessons.find((item) => item.id === review.next_lesson?.id) ?? null;
                          setTab('academy');
                          selectLesson(lesson);
                        }}
                      >
                        Следующий урок: {review.next_lesson.title}
                      </button>
                    )}
                    {review.next_mission && (
                      <button
                        type="button"
                        className="arena-btn arena-btn-ghost"
                        onClick={() => {
                          const mission = missions.find((item) => item.id === review.next_mission?.id) ?? null;
                          setTab('missions');
                          selectMission(mission);
                        }}
                      >
                        Следующая миссия: {review.next_mission.title}
                      </button>
                    )}
                  </div>
                </article>
              </div>
            )}
          </section>
        )}
        {tab === 'leaderboard' && (
          <section className="academy-section">
            <div className="academy-section-head">
              <div>
                <span className="arena-kicker">// LEADERBOARD</span>
                <h1>Таблица лидеров</h1>
                <p>
                  Только реальные профили агентов этого SaltTalk-сервера. Без ботов и фиктивных
                  игроков. Сортировка по опыту, затем по PvP-рейтингу.
                </p>
              </div>
              <div className="academy-vault-stats">
                <span>Игроков: {leaderboard?.total_players ?? '…'}</span>
                <span>Твоё место: {leaderboard?.your_position ?? '…'}</span>
              </div>
            </div>
            <div className="arena-panel">
              {!leaderboard ? (
                <p className="arena-muted-text">Загружаем таблицу лидеров…</p>
              ) : (
                <div className="academy-leaderboard-wrap">
                  <table className="academy-leaderboard-table">
                    <thead>
                      <tr>
                        <th scope="col">#</th>
                        <th scope="col">Агент</th>
                        <th scope="col">Ранг</th>
                        <th scope="col">XP</th>
                        <th scope="col">PvP-рейтинг</th>
                        <th scope="col">Победы</th>
                        <th scope="col">Поражения</th>
                        <th scope="col">Ничьи</th>
                      </tr>
                    </thead>
                    <tbody>
                      {leaderboard.entries.map((entry) => (
                        <tr key={`${entry.position}-${entry.nickname}`} className={entry.is_current ? 'is-current' : undefined}>
                          <td>{entry.position}</td>
                          <td>
                            {entry.nickname}
                            {entry.is_current && <span className="arena-you">ты</span>}
                          </td>
                          <td>{entry.rank_title}</td>
                          <td>{entry.xp}</td>
                          <td>{entry.pvp_rating}</td>
                          <td>{entry.pvp_wins}</td>
                          <td>{entry.pvp_losses}</td>
                          <td>{entry.pvp_draws}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </section>
        )}

      </main>

      <footer className="arena-footer">
        <span>SALTTALK · SECRET NETWORK ACADEMY</span>
        <span>Этичное обучение · прогресс хранится в базе SaltTalk</span>
      </footer>

      {experienceMode && (
        <FirstAgentExperience
          key={experienceMode}
          clientId={clientId}
          profile={profile}
          training={content.onboarding_training}
          mode={experienceMode}
          onProfile={(next) => {
            setProfile(next);
            void refreshReview();
          }}
          onClose={() => setExperienceMode(null)}
          onReplay={() => setExperienceMode('onboarding')}
          onStartTrial={() => {
            setExperienceMode(null);
            try {
              window.sessionStorage.setItem('salttalk.arena.trial', '1');
            } catch {
              // ignore
            }
            onOpenArena();
          }}
        />
      )}

      {levelCheckLevel !== null && (
        <div className="arena-modal-backdrop" role="presentation" onClick={() => setLevelCheckLevel(null)}>
          <div
            className="arena-modal academy-term-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="level-check-title"
            onClick={(event) => event.stopPropagation()}
          >
            {(() => {
              const check = content.level_checks.find((item) => item.level === levelCheckLevel);
              if (!check) return null;
              return (
                <>
                  <div className="arena-modal-head">
                    <div>
                      <span className="arena-kicker">// ПРОВЕРКА ЗНАНИЙ</span>
                      <h2 id="level-check-title">{check.title}</h2>
                    </div>
                    <button type="button" className="arena-modal-close" onClick={() => setLevelCheckLevel(null)} aria-label="Закрыть">✕</button>
                  </div>
                  <div className="arena-task-label">Вопрос</div>
                  <h3>{check.question}</h3>
                  <div className="academy-quiz-options">
                    {check.options.map((option, index) => {
                      const chosen = levelCheckChoice === option.id;
                      const isCorrect = Boolean(levelCheckResult?.correct) && levelCheckResult?.correct_option_id === option.id;
                      const isWrong = Boolean(levelCheckResult && !levelCheckResult.correct) && chosen;
                      return (
                        <button
                          key={option.id}
                          type="button"
                          className={`academy-quiz-option ${chosen ? 'is-selected' : ''} ${isCorrect ? 'is-correct' : ''} ${isWrong ? 'is-wrong' : ''}`}
                          disabled={busy || Boolean(levelCheckResult?.correct)}
                          onClick={() => { setLevelCheckChoice(option.id); setLevelCheckResult(null); }}
                        >
                          <span>{String.fromCharCode(65 + index)}</span>{option.text}
                        </button>
                      );
                    })}
                  </div>
                  {levelCheckResult && (
                    <div className={`academy-quiz-result ${levelCheckResult.correct ? 'is-correct' : 'is-wrong'}`}>
                      <strong>{levelCheckResult.message}</strong>
                      {!levelCheckResult.correct && <span>Правильный ответ: {levelCheckResult.correct_display ?? ''}</span>}
                      {levelCheckResult.explanation && <span>{levelCheckResult.explanation}</span>}
                    </div>
                  )}
                  <div className="academy-term-actions">
                    <button type="button" className="arena-btn arena-btn-primary" disabled={levelCheckChoice === null || busy || Boolean(levelCheckResult?.correct)} onClick={() => void handleLevelCheck()}>
                      Проверить знания
                    </button>
                    {levelCheckResult?.correct && (
                      <button type="button" className="arena-btn arena-btn-secondary" onClick={() => setLevelCheckLevel(null)}>Отлично!</button>
                    )}
                  </div>
                </>
              );
            })()}
          </div>
        </div>
      )}

      {selectedTerm && (
        <div className="arena-modal-backdrop" role="presentation" onClick={closeTerm}>
          <div
            className="arena-modal academy-term-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="academy-term-title"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="arena-modal-head">
              <div>
                <span className="arena-kicker">
                  // {selectedTerm.category} · {DIFFICULTY_LABEL[selectedTerm.difficulty]}
                </span>
                <h2 id="academy-term-title">
                  {selectedTerm.term} <span>· {selectedTerm.translation}</span>
                </h2>
              </div>
              <button
                type="button"
                className="arena-modal-close"
                onClick={closeTerm}
                aria-label="Закрыть карточку"
              >
                ✕
              </button>
            </div>
            {selectedTerm.abbreviation && (
              <p className="academy-term-abbreviation-full">
                Расшифровка: <strong>{selectedTerm.abbreviation}</strong>
              </p>
            )}
            <div className="academy-term-detail">
              <div>
                <span className="arena-task-label">Что это значит</span>
                <p>{selectedTerm.explanation}</p>
              </div>
              <div>
                <span className="arena-task-label">Практический пример</span>
                <p className="academy-term-example">{selectedTerm.example}</p>
              </div>
            </div>
            <div className="academy-term-status-row">
              <span className={`academy-status status-${currentStatus}`}>
                {STATUS_LABEL[currentStatus]}
              </span>
              {currentCard && (
                <>
                  <button
                    type="button"
                    className="arena-btn arena-btn-ghost"
                    disabled={busy || currentCard.status === 'learning'}
                    onClick={() => void handleCardStatus(selectedTerm.id, 'learning')}
                  >
                    Изучаю
                  </button>
                  <button
                    type="button"
                    className="arena-btn arena-btn-ghost"
                    disabled={busy || currentCard.status === 'mastered'}
                    onClick={() => void handleCardStatus(selectedTerm.id, 'mastered')}
                  >
                    Выучено
                  </button>
                  <span className="academy-term-reviews">Повторений: {currentCard.review_count}</span>
                </>
              )}
            </div>
            <div className="academy-term-quiz">
              <span className="arena-task-label">Контрольный вопрос</span>
              <h3>{selectedTerm.question}</h3>
              <div className="academy-quiz-options">
                {selectedTerm.options.map((option, index) => {
                  const chosen = quizSelection === option.id;
                  const isCorrect = Boolean(quizResult?.correct) && quizResult?.correct_option_id === option.id;
                  const isWrong = Boolean(quizResult && !quizResult.correct) && chosen;
                  return (
                    <button
                      key={option.id}
                      type="button"
                      className={[
                        'academy-quiz-option',
                        chosen ? 'is-selected' : '',
                        isCorrect ? 'is-correct' : '',
                        isWrong ? 'is-wrong' : '',
                      ]
                        .filter(Boolean)
                        .join(' ')}
                      disabled={busy || Boolean(quizResult?.correct)}
                      onClick={() => {
                        setQuizSelection(option.id);
                        setQuizResult(null);
                      }}
                    >
                      <span>{String.fromCharCode(65 + index)}</span>
                      {option.text}
                    </button>
                  );
                })}
              </div>
              {quizResult && (
                <div
                  className={`academy-quiz-result ${quizResult.correct ? 'is-correct' : 'is-wrong'}`}
                  role="status"
                >
                  <strong>{quizResult.message}</strong>
                  {quizResult.correct && (
                    <span>
                      {quizResult.already_unlocked
                        ? `Карточка уже в архиве: бонус +${quizResult.xp_awarded} XP`
                        : `Карточка открыта: +${quizResult.xp_awarded} XP`}
                    </span>
                  )}
                  <span>
                    {quizResult.correct
                      ? 'Верно! Материал закреплён.'
                      : `Правильный ответ: ${quizResult.correct_display ?? ''}`}
                  </span>
                  {quizResult.correct && quizResult.already_unlocked && (
                    <span>
                      {quizResult.daily_bonus_reached
                        ? 'Дневной бонус за повторение получен. Продолжай тренироваться — новые знания всегда доступны.'
                        : `Дневной бонус за повторение: +${quizResult.daily_bonus_awarded ?? quizResult.xp_awarded} XP · осталось ${quizResult.daily_bonus_remaining ?? 0} XP`}
                    </span>
                  )}
                </div>
              )}
              <div className="academy-term-actions">
                <button
                  type="button"
                  className="arena-btn arena-btn-primary"
                  disabled={quizSelection === null || busy || Boolean(quizResult?.correct)}
                  onClick={() => void handleCheckTerm()}
                >
                  Проверить ответ
                </button>
                {quizResult && !quizResult.correct && (
                  <button
                    type="button"
                    className="arena-btn arena-btn-secondary"
                    onClick={() => {
                      setQuizResult(null);
                      setQuizSelection(null);
                    }}
                  >
                    Попробовать снова
                  </button>
                )}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
