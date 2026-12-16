import { useEffect, useRef, useState } from 'react';
import type { FormEvent, KeyboardEvent } from 'react';

import { createSaltTalkClient } from '@salttalk/api-client';
import type {
  AiGenerateResponse,
  HealthResponse,
  TranslationDirection,
} from '@salttalk/contracts';

import { copyToClipboard } from './clipboard';

const configuredApiUrl = import.meta.env.VITE_API_URL?.trim();
const API_URL =
  configuredApiUrl || (import.meta.env.PROD ? window.location.origin : 'http://localhost:8000');
const api = createSaltTalkClient({ baseUrl: API_URL });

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

type HealthState =
  | { kind: 'loading' }
  | { kind: 'ready'; data: HealthResponse }
  | { kind: 'error' };

type CopyTarget = 'translation' | 'ai';

interface CopyFeedback {
  target: CopyTarget;
  ok: boolean;
}

function cx(...values: Array<string | false | null | undefined>): string {
  return values.filter(Boolean).join(' ');
}

function errorMessage(error: unknown): string {
  if (error instanceof Error && error.message.trim()) {
    return error.message;
  }
  return 'Не удалось выполнить запрос. Попробуйте ещё раз.';
}

function isSubmitShortcut(event: KeyboardEvent<HTMLTextAreaElement>): boolean {
  return (event.metaKey || event.ctrlKey) && event.key === 'Enter';
}

export function App() {
  const [health, setHealth] = useState<HealthState>({ kind: 'loading' });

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
  const translateInputRef = useRef<HTMLTextAreaElement>(null);
  const aiPromptRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    let cancelled = false;
    api
      .health()
      .then((data) => {
        if (!cancelled) {
          setHealth({ kind: 'ready', data });
        }
      })
      .catch(() => {
        if (!cancelled) {
          setHealth({ kind: 'error' });
        }
      });
    return () => {
      cancelled = true;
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
    setCopyFeedback(null);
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

  async function handleTranslate(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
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

  async function handleGenerateAi(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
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
    const ok = await copyToClipboard(value);
    if (copyTimer.current !== null) {
      clearTimeout(copyTimer.current);
    }
    setCopyFeedback({ target, ok });
    copyTimer.current = setTimeout(() => {
      setCopyFeedback(null);
      copyTimer.current = null;
    }, 2200);
  }

  function handleTranslateKeyDown(event: KeyboardEvent<HTMLTextAreaElement>): void {
    if (isSubmitShortcut(event)) {
      event.preventDefault();
      event.currentTarget.form?.requestSubmit();
    }
  }

  function handleAiKeyDown(event: KeyboardEvent<HTMLTextAreaElement>): void {
    if (isSubmitShortcut(event)) {
      event.preventDefault();
      event.currentTarget.form?.requestSubmit();
    }
  }

  const samples = SAMPLES_BY_DIRECTION[direction];
  const translationCopied = copyFeedback?.target === 'translation' && copyFeedback.ok;
  const aiCopied = copyFeedback?.target === 'ai' && copyFeedback.ok;
  const copyFailed = copyFeedback !== null && !copyFeedback.ok;

  return (
    <div className="app">
      <div className="backdrop" aria-hidden="true">
        <span className="bubble bubble-one" />
        <span className="bubble bubble-two" />
        <span className="bubble bubble-three" />
      </div>

      <header className="topbar">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true">
            🧂
          </span>
          <div>
            <p className="eyebrow">Day31 · M2</p>
            <h1>SaltTalk</h1>
          </div>
        </div>

        <div
          className={cx(
            'status-pill',
            health.kind === 'error' && 'status-error',
            health.kind === 'ready' && health.data.status === 'degraded' && 'status-warn',
          )}
          title={
            health.kind === 'ready'
              ? health.data.ai.notice ?? `AI-провайдер: ${health.data.ai.provider}`
              : undefined
          }
        >
          <span className="status-dot" aria-hidden="true" />
          {health.kind === 'loading' && 'Проверяем API…'}
          {health.kind === 'error' && 'API недоступен'}
          {health.kind === 'ready' &&
            `API онлайн · AI: ${health.data.ai.provider}${health.data.ai.is_mock ? ' (mock)' : ''}`}
        </div>
      </header>

      <main>
        <section className="hero">
          <p className="hero-kicker">Переводчик с обычного на солёный</p>
          <h2>
            Добавь щепотку соли
            <br />в каждую гласную.
          </h2>
          <p className="hero-text">
            После каждой гласной — буква «с» и та же гласная. Согласные, пробелы, знаки
            препинания, цифры и эмодзи остаются на месте.
            <code>мама → масамаса</code>
          </p>
        </section>

        <div className="grid">
          <section className="card" aria-labelledby="translator-title">
            <div className="card-head">
              <div>
                <p className="card-index">01</p>
                <h3 id="translator-title">Переводчик</h3>
              </div>
              <span className="card-badge">без AI · точно</span>
            </div>

            <div className="segmented" role="group" aria-label="Направление перевода">
              <button
                type="button"
                className={cx(direction === 'to_salty' && 'active')}
                aria-pressed={direction === 'to_salty'}
                onClick={() => chooseDirection('to_salty')}
              >
                Обычный → Солёный
              </button>
              <button
                type="button"
                className={cx(direction === 'from_salty' && 'active')}
                aria-pressed={direction === 'from_salty'}
                onClick={() => chooseDirection('from_salty')}
              >
                Солёный → Обычный
              </button>
            </div>

            <form onSubmit={handleTranslate}>
              <div className="field-head">
                <label className="field-label" htmlFor="translate-input">
                  {direction === 'to_salty' ? 'Обычный текст' : 'Солёный текст'}
                </label>
                <div className="field-tools">
                  <span className="char-count">
                    {text.length} / {MAX_TEXT_LENGTH.toLocaleString('ru-RU')}
                  </span>
                  <button
                    type="button"
                    className="clear-button"
                    onClick={clearTranslator}
                    disabled={!text && translated === null && !translateError}
                  >
                    Очистить
                  </button>
                </div>
              </div>
              <textarea
                ref={translateInputRef}
                id="translate-input"
                className="textarea"
                value={text}
                onChange={(event) => handleTextChange(event.target.value)}
                onKeyDown={handleTranslateKeyDown}
                rows={6}
                maxLength={MAX_TEXT_LENGTH}
                placeholder={
                  direction === 'to_salty'
                    ? 'Например: Мама мыла раму!'
                    : 'Например: Масамаса мысыласа расамусу!'
                }
                spellCheck={false}
              />

              <div className="samples">
                <span className="samples-label">Примеры:</span>
                {samples.map((sample) => (
                  <button
                    key={sample.label}
                    type="button"
                    className="chip"
                    onClick={() => {
                      setText(sample.text);
                      setTranslated(null);
                      setTranslateError(null);
                      setCopyFeedback((current) =>
                        current?.target === 'translation' ? null : current,
                      );
                    }}
                  >
                    {sample.label}
                  </button>
                ))}
              </div>

              <button type="submit" className="primary-button" disabled={translating}>
                <span className="primary-button-label">
                  {translating && <span className="spinner" aria-hidden="true" />}
                  {translating
                    ? 'Переводим…'
                    : direction === 'to_salty'
                      ? 'Посолить текст'
                      : 'Вернуть обычный вид'}
                </span>
                <span className="primary-button-icon" aria-hidden="true">
                  {translating ? '' : '→'}
                </span>
              </button>
              <p className="shortcut-hint">
                <kbd>Ctrl</kbd> / <kbd>⌘</kbd> + <kbd>Enter</kbd> — перевести
              </p>
            </form>

            {translateError && (
              <p className="error-box" role="alert">
                {translateError}
              </p>
            )}

            <div className="result-panel" aria-live="polite">
              <div className="result-head">
                <span>Результат</span>
                <div className="result-actions">
                  <span className="result-tag">
                    {direction === 'to_salty' ? 'обычный → солёный' : 'солёный → обычный'}
                  </span>
                  <button
                    type="button"
                    className={cx('copy-button', translationCopied && 'copied')}
                    onClick={() => {
                      if (translated !== null) {
                        void handleCopy('translation', translated);
                      }
                    }}
                    disabled={translated === null}
                  >
                    {translationCopied ? '✓ Скопировано' : 'Копировать'}
                  </button>
                </div>
              </div>
              <p className={cx('result-value', translated === null && 'placeholder')}>
                {translated ?? 'Здесь появится перевод…'}
              </p>
            </div>
          </section>

          <section className="card ai-card" aria-labelledby="ai-title">
            <div className="card-head">
              <div>
                <p className="card-index">02</p>
                <h3 id="ai-title">AI-помощник</h3>
              </div>
              <span className="card-badge card-badge-ai">через backend</span>
            </div>

            <p className="card-note">
              Придумает забавную фразу по теме, объяснит смысл и покажет перевод на солёный
              язык. В AI уходит только текст этого запроса — через backend SaltTalk.
            </p>

            <form onSubmit={handleGenerateAi}>
              <div className="field-head">
                <label className="field-label" htmlFor="ai-prompt">
                  О чём придумать фразу?
                </label>
                <div className="field-tools">
                  <span className="char-count">
                    {prompt.length} / {MAX_PROMPT_LENGTH.toLocaleString('ru-RU')}
                  </span>
                  <button
                    type="button"
                    className="clear-button"
                    onClick={clearAi}
                    disabled={!prompt && aiResult === null && !aiError}
                  >
                    Очистить
                  </button>
                </div>
              </div>
              <textarea
                ref={aiPromptRef}
                id="ai-prompt"
                className="textarea textarea-ai"
                value={prompt}
                onChange={(event) => handlePromptChange(event.target.value)}
                onKeyDown={handleAiKeyDown}
                rows={3}
                maxLength={MAX_PROMPT_LENGTH}
                placeholder="Например: придумай фразу про кота и море"
              />

              <div className="samples">
                <span className="samples-label">Идеи:</span>
                {AI_SAMPLES.map((sample) => (
                  <button
                    key={sample}
                    type="button"
                    className="chip chip-ai"
                    onClick={() => {
                      setPrompt(sample);
                      setAiError(null);
                    }}
                  >
                    {sample}
                  </button>
                ))}
              </div>

              <button
                type="submit"
                className="primary-button primary-button-ai"
                disabled={aiLoading}
              >
                <span className="primary-button-label">
                  {aiLoading && <span className="spinner spinner-dark" aria-hidden="true" />}
                  {aiLoading ? 'Придумываем…' : 'Позвать AI-помощника'}
                </span>
                <span className="primary-button-icon" aria-hidden="true">
                  {aiLoading ? '' : '✨'}
                </span>
              </button>
            </form>

            {aiError && (
              <p className="error-box" role="alert">
                {aiError}
              </p>
            )}

            {aiResult && (
              <div className="ai-result" aria-live="polite">
                <div className="ai-result-top">
                  <span
                    className={cx(
                      'provider-badge',
                      aiResult.is_mock ? 'provider-mock' : 'provider-real',
                    )}
                  >
                    {aiResult.is_mock
                      ? 'MOCK · без вызова AI-модели'
                      : `AI · ${aiResult.provider} / ${aiResult.model}`}
                  </span>
                  <button
                    type="button"
                    className={cx('copy-button', 'copy-button-ai', aiCopied && 'copied')}
                    onClick={() => {
                      void handleCopy('ai', aiResult.salty_phrase);
                    }}
                  >
                    {aiCopied ? '✓ Скопировано' : 'Копировать фразу'}
                  </button>
                </div>

                <div className="provider-meta" aria-label="Параметры ответа AI">
                  <span>
                    provider: <strong>{aiResult.provider}</strong>
                  </span>
                  <span>
                    is_mock: <strong>{aiResult.is_mock ? 'true' : 'false'}</strong>
                  </span>
                  <span>
                    model: <strong>{aiResult.model}</strong>
                  </span>
                </div>

                <div>
                  <span className="ai-phrase-label">На солёном языке</span>
                  <p className="ai-phrase">{aiResult.salty_phrase}</p>
                </div>

                <div className="ai-detail">
                  <span className="ai-detail-label">Обычная фраза</span>
                  <p>{aiResult.plain_phrase}</p>
                </div>
                <div className="ai-detail">
                  <span className="ai-detail-label">Смысл</span>
                  <p>{aiResult.explanation}</p>
                </div>

                {aiResult.notice && <p className="mock-notice">{aiResult.notice}</p>}
              </div>
            )}
          </section>
        </div>

        {copyFailed && (
          <p className="copy-error" role="alert">
            Не удалось скопировать текст. Выделите его и скопируйте вручную.
          </p>
        )}
      </main>

      <footer className="footer">
        <span>SaltTalk · M2</span>
        <span>Детерминированный перевод работает без AI · ключи моделей — только на backend</span>
      </footer>
    </div>
  );
}
