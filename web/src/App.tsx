import { useEffect, useRef, useState } from 'react';
import type { FormEvent, KeyboardEvent } from 'react';

import type {
  AiGenerateResponse,
  HealthResponse,
  TranslationDirection,
} from '@salttalk/contracts';

import { api } from './api';
import { AgentPanel } from './AgentPanel';
import { copyToClipboard } from './clipboard';
import { HackerArena } from './HackerArena';
import { Mascot } from './Mascot';
import { SecretAcademy } from './SecretAcademy';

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

function isSubmitShortcut(event: KeyboardEvent<HTMLTextAreaElement>): boolean {
  return (event.metaKey || event.ctrlKey) && event.key === 'Enter';
}

function translationExplanation(direction: TranslationDirection): string {
  return direction === 'to_salty'
    ? 'Смысл фразы сохранился: после каждой гласной появилась вставка «с» и та же гласная.'
    : 'Смысл фразы сохранился: вставки «с» и повтор гласной убраны, текст снова звучит обычно.';
}

type AppView = 'academy' | 'arena' | 'translator';
type PlaygroundTarget = 'translator' | 'agent';

function initialView(): AppView {
  if (typeof window !== 'undefined') {
    const hash = window.location.hash.replace('#', '');
    if (hash === 'translator' || hash === 'agent') {
      return 'translator';
    }
    if (hash === 'arena' || hash === 'battle') {
      return 'arena';
    }
  }
  return 'academy';
}

export function App() {
  const [view, setView] = useState<AppView>(() => initialView());
  const [playgroundTarget, setPlaygroundTarget] = useState<PlaygroundTarget | null>(() => {
    if (typeof window === 'undefined') {
      return null;
    }
    const hash = window.location.hash.replace('#', '');
    return hash === 'translator' || hash === 'agent' ? hash : null;
  });

  const [health, setHealth] = useState<HealthState>({ kind: 'loading' });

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

  useEffect(() => {
    if (view !== 'translator' || !playgroundTarget) {
      return;
    }
    const target = playgroundTarget;
    const frame = window.requestAnimationFrame(() => {
      document.getElementById(target)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
    setPlaygroundTarget(null);
    return () => window.cancelAnimationFrame(frame);
  }, [view, playgroundTarget]);

  useEffect(() => {
    function handleHashChange(): void {
      const hash = window.location.hash.replace('#', '');
      if (hash === 'arena' || hash === 'battle') {
        setView('arena');
        return;
      }
      if (hash === 'academy') {
        setView('academy');
        return;
      }
      if (hash === 'translator' || hash === 'agent') {
        setView('translator');
        setPlaygroundTarget(hash);
      }
    }
    window.addEventListener('hashchange', handleHashChange);
    return () => window.removeEventListener('hashchange', handleHashChange);
  }, []);

  function openArena(): void {
    setView('arena');
    window.history.replaceState(null, '', '#arena');
    window.scrollTo({ top: 0, behavior: 'auto' });
  }

  function openAcademy(): void {
    setView('academy');
    window.history.replaceState(null, '', '#academy');
    window.scrollTo({ top: 0, behavior: 'auto' });
  }

  function openPlayground(section: PlaygroundTarget): void {
    setView('translator');
    setPlaygroundTarget(section);
    window.history.replaceState(null, '', section === 'agent' ? '#agent' : '#translator');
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

  async function handleTranslate(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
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
    } catch (error) {
      resetTranslationResult();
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
  const hasTranslation = translated !== null;
  const resultPhraseLabel =
    translatedDirection === 'to_salty' ? 'Солёная фраза' : 'Обычная фраза';
  const serviceStatus =
    health.kind === 'loading'
      ? { label: 'Подключаемся...', tone: 'loading' as const }
      : health.kind === 'error'
        ? { label: 'Помощник временно недоступен', tone: 'error' as const }
        : health.data.status === 'ok'
          ? { label: 'Всё работает', tone: 'ok' as const }
          : { label: 'Помощник временно недоступен', tone: 'warn' as const };
  const showDevDiagnostics =
    import.meta.env.DEV &&
    typeof window !== 'undefined' &&
    new URLSearchParams(window.location.search).get('debug') === '1';

  if (view === 'academy') {
    return <SecretAcademy onOpenArena={openArena} onOpenPlayground={openPlayground} />;
  }

  if (view === 'arena') {
    return <HackerArena onOpenAcademy={openAcademy} onOpenPlayground={openPlayground} />;
  }

  return (
    <div className="app">
      <div className="playground-backdrop" aria-hidden="true">
        <span className="pixel pixel-teal" />
        <span className="pixel pixel-yellow" />
        <span className="pixel pixel-coral" />
        <span className="pixel pixel-lavender" />
        <span className="pixel pixel-sky" />
      </div>

      <header className="topbar">
        <div className="topbar-main">
          <a className="brand" href="#translator" aria-label="SaltTalk — к переводчику">
            <span className="brand-mascot">
              <Mascot size="sm" />
            </span>
            <span className="brand-copy">
              <span className="brand-name">SaltTalk</span>
              <span className="brand-subtitle">Секретная сеть</span>
            </span>
          </a>

          <div
            className={cx('status-pill', `status-${serviceStatus.tone}`)}
            role="status"
            aria-live="polite"
          >
            <span className="status-dot" aria-hidden="true" />
            {serviceStatus.label}
          </div>
        </div>

        <div className="topbar-console">
          <nav className="topnav" aria-label="Разделы SaltTalk">
            <a className="nav-chip nav-chip-teal" href="#translator">
              <span className="nav-cmd" aria-hidden="true">
                01
              </span>
              Переводчик
            </a>
            <a className="nav-chip nav-chip-lavender" href="#agent">
              <span className="nav-cmd" aria-hidden="true">
                02
              </span>
              AI-помощник
            </a>
            <button
              type="button"
              className="nav-chip nav-chip-arena"
              onClick={openArena}
            >
              <span className="nav-cmd" aria-hidden="true">
                03
              </span>
              Хакерская арена
            </button>
            <button
              type="button"
              className="nav-chip nav-chip-arena"
              onClick={openAcademy}
            >
              <span className="nav-cmd" aria-hidden="true">
                04
              </span>
              Академия
            </button>
          </nav>
          <span className="console-decor" aria-hidden="true">
            salt@lab:~$ <span className="console-cursor">▌</span>
          </span>
        </div>

        <section className="hero hacker-hero" aria-label="Приветствие">
          <div className="hero-copy">
            <p className="hero-kicker">
              <span aria-hidden="true">🛰</span> Секретная сеть
            </p>
            <h2>Привет, юный хакер! 👾</h2>
            <p className="hero-lead">Готов взломать скучные слова?</p>
            <p className="hero-text">
              После каждой гласной добавляется «с» и та же гласная. Согласные, пробелы,
              знаки, цифры и эмодзи остаются на месте.
            </p>
            <div className="hero-hint">
              <code>мама → масамаса</code>
              <span className="hero-hint-note">попробуй примеры ниже</span>
            </div>
          </div>
          <div className="hero-console" aria-hidden="true">
            <div className="console-dots">
              <span />
              <span />
              <span />
            </div>
            <p>
              <span className="console-prompt">salt@lab:~$</span> запустить взлом слов
              <span className="console-cursor">▌</span>
            </p>
            <p className="console-output">&gt; Кот Анонимус на связи</p>
          </div>
        </section>
      </header>

      <main>
        <div className="grid">
          <section
            id="translator"
            className="card card-translator"
            aria-labelledby="translator-title"
          >
            <div className="card-head">
              <div className="card-title-group">
                <span className="step-badge step-badge-teal" aria-hidden="true">
                  01
                </span>
                <div>
                  <h3 id="translator-title">Переводчик</h3>
                  <p className="card-subtitle">Посолить текст</p>
                </div>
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
                  {direction === 'to_salty' ? 'Обычная фраза' : 'Солёная фраза'}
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
                rows={5}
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
                      resetTranslationResult();
                      setTranslateError(null);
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
                    ? 'Солим…'
                    : direction === 'to_salty'
                      ? 'Посолить текст'
                      : 'Вернуть обычный вид'}
                </span>
                <span className="primary-button-icon" aria-hidden="true">
                  {translating ? '' : '→'}
                </span>
              </button>
              <p className="shortcut-hint">
                <kbd>Ctrl</kbd> / <kbd>⌘</kbd> + <kbd>Enter</kbd> — посолить
              </p>
            </form>

            {translateError && (
              <p className="error-box" role="alert">
                {translateError}
              </p>
            )}

            <div
              className={cx('result-panel', hasTranslation && 'has-result')}
              aria-live="polite"
            >
              <div className="result-head">
                <span className="result-title">Карточка результата</span>
                <div className="result-actions">
                  <button
                    type="button"
                    className={cx('ai-toggle-button', aiComposerOpen && 'is-open')}
                    aria-expanded={aiComposerOpen}
                    aria-controls="ai-composer"
                    onClick={toggleAiComposer}
                  >
                    ✨ Улучшить с AI
                  </button>
                  <button
                    type="button"
                    className={cx(
                      'copy-button',
                      translationCopied && 'copied',
                      translationCopied && 'copy-pop',
                    )}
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

              {!hasTranslation ? (
                <div key={`empty-${direction}`} className="result-empty">
                  <span className="result-empty-icon" aria-hidden="true">
                    {translating ? '⚡' : '🧂'}
                  </span>
                  {translating ? (
                    <p>
                      Кот Анонимус шифрует буквы<span className="salting-dots">...</span>
                    </p>
                  ) : (
                    <p>
                      Пока пусто. Напиши фразу в поле выше и нажми «Посолить текст» — здесь
                      появится солёная версия, оригинал и объяснение.
                    </p>
                  )}
                </div>
              ) : (
                <div key={`result-${resultVersion}`} className="result-content">
                  <div className="result-main">
                    <span className="result-label">{resultPhraseLabel}</span>
                    <p className="result-value">{translated}</p>
                  </div>
                  <div className="result-details">
                    <div className="detail-block">
                      <span className="detail-label">Оригинал</span>
                      <p>{translatedSource}</p>
                    </div>
                    <div className="detail-block detail-block-explained">
                      <span className="detail-label">Объяснение смысла</span>
                      <p>{translationExplanation(translatedDirection)}</p>
                    </div>
                  </div>
                </div>
              )}

              {aiComposerOpen && (
                <form id="ai-composer" className="ai-inline-form" onSubmit={handleGenerateAi}>
                  <div className="ai-inline-head">
                    <div>
                      <span className="ai-inline-title">Улучшить с AI</span>
                      <p className="ai-inline-hint">
                        AI-напарник предложит новый вариант фразы и объяснит смысл.
                      </p>
                    </div>
                    <span className="char-count">
                      {prompt.length} / {MAX_PROMPT_LENGTH.toLocaleString('ru-RU')}
                    </span>
                  </div>
                  <div className="ai-inline-row">
                    <label className="sr-only" htmlFor="ai-prompt">
                      Тема или фраза для улучшения с AI
                    </label>
                    <textarea
                      ref={aiPromptRef}
                      id="ai-prompt"
                      className="textarea textarea-compact"
                      value={prompt}
                      onChange={(event) => handlePromptChange(event.target.value)}
                      onKeyDown={handleAiKeyDown}
                      rows={2}
                      maxLength={MAX_PROMPT_LENGTH}
                      placeholder="Например: фраза про кота и море"
                      autoFocus
                    />
                    <button type="submit" className="ai-inline-submit" disabled={aiLoading}>
                      {aiLoading && <span className="spinner spinner-dark" aria-hidden="true" />}
                      {aiLoading ? 'Улучшаем…' : 'Улучшить с AI'}
                    </button>
                  </div>
                  {aiError && (
                    <p className="error-box" role="alert">
                      {aiError}
                    </p>
                  )}
                </form>
              )}

              {aiResult && (
                <div
                  key={`ai-result-${aiResultVersion}`}
                  className="ai-generated"
                  aria-live="polite"
                >
                  <div className="ai-generated-head">
                    <div>
                      <span className="ai-generated-kicker">AI-вариант</span>
                      <span className="ai-variant-chip">от напарника</span>
                    </div>
                    <button
                      type="button"
                      className={cx(
                        'copy-button',
                        'copy-button-ai',
                        aiCopied && 'copied',
                        aiCopied && 'copy-pop',
                      )}
                      onClick={() => {
                        void handleCopy('ai', aiResult.salty_phrase);
                      }}
                    >
                      {aiCopied ? '✓ Скопировано' : 'Копировать фразу'}
                    </button>
                  </div>

                  <div className="result-main result-main-ai">
                    <span className="result-label">На солёном языке</span>
                    <p className="result-value">{aiResult.salty_phrase}</p>
                  </div>

                  <div className="result-details">
                    <div className="detail-block">
                      <span className="detail-label">Оригинал</span>
                      <p>{aiResult.plain_phrase}</p>
                    </div>
                    <div className="detail-block detail-block-explained">
                      <span className="detail-label">Объяснение смысла</span>
                      <p>{aiResult.explanation}</p>
                    </div>
                  </div>
                </div>
              )}
            </div>
          </section>

          <AgentPanel />
        </div>

        {copyFailed && (
          <p className="copy-error" role="alert">
            Не удалось скопировать текст. Выдели его и скопируй вручную.
          </p>
        )}
      </main>

      <footer className="footer">
        <span className="footer-brand">🧂 SaltTalk · Секретная сеть</span>
        <span>Кот Анонимус на связи · экспериментируй со словами</span>
      </footer>

      {showDevDiagnostics && (
        <details className="dev-diagnostics">
          <summary>dev diagnostics</summary>
          <pre>{JSON.stringify({ health, ai: health.kind === 'ready' ? health.data.ai : null }, null, 2)}</pre>
        </details>
      )}
    </div>
  );
}
