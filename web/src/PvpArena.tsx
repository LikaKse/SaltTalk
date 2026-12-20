import { useEffect, useRef, useState } from 'react';

import type {
  AcademyContent,
  AcademyPvpSummary,
  PvpLastRound,
  PvpMatchFinished,
  PvpMatchState,
  PvpServerEvent,
} from '@salttalk/contracts';

import { pvpRemainingSeconds } from '@salttalk/api-client';

import { academyErrorMessage } from './academy-client';
import { API_URL, api } from './api';
import { Mascot } from './Mascot';

type PvpPhase = 'connecting' | 'lobby' | 'searching' | 'room_waiting' | 'playing' | 'finished' | 'error';
type PvpDifficulty = 'easy' | 'normal' | 'hard';

const DIFF_LABEL: Record<PvpDifficulty, string> = {
  easy: 'Лёгкий',
  normal: 'Обычный',
  hard: 'Сложный',
};

const WS_BASE = API_URL.replace(/^http/i, 'ws').replace(/\/+$/, '');

export function PvpArena({
  clientId,
  onBack,
  onStartBot,
  onProfileChanged,
}: {
  clientId: string;
  onBack: () => void;
  onStartBot: () => void;
  onProfileChanged: () => void;
}) {
  const [phase, setPhase] = useState<PvpPhase>('connecting');
  const [difficulty, setDifficulty] = useState<PvpDifficulty>('normal');
  const [roomInput, setRoomInput] = useState('');
  const [roomCode, setRoomCode] = useState<string | null>(null);
  const [matchState, setMatchState] = useState<PvpMatchState | null>(null);
  const [lastRound, setLastRound] = useState<PvpLastRound | null>(null);
  const [finished, setFinished] = useState<PvpMatchFinished | null>(null);
  const [answer, setAnswer] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [timeLeft, setTimeLeft] = useState(0);
  const [connected, setConnected] = useState(false);
  const [reconnecting, setReconnecting] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [myRating, setMyRating] = useState<number | null>(null);
  const [opponentOnline, setOpponentOnline] = useState(true);
  const [termNames, setTermNames] = useState<Record<string, string>>({});
  const [pvpSummary, setPvpSummary] = useState<AcademyPvpSummary | null>(null);

  async function refreshPvpSummary(): Promise<void> {
    try {
      const fullProfile = await api.academyProfile(clientId);
      setPvpSummary(fullProfile.pvp);
    } catch {
      // история обновится при следующем открытии
    }
  }

  const wsRef = useRef<WebSocket | null>(null);
  const closedByUser = useRef(false);
  const reconnectAttempts = useRef(0);
  const roundRef = useRef(-1);
  const serverClockRef = useRef<{ serverNowTs: number; receivedAtMs: number } | null>(null);

  useEffect(() => {
    void refreshPvpSummary();
    api
      .academyContent()
      .then((content: AcademyContent) => {
        const names: Record<string, string> = {};
        content.terms.forEach((term) => {
          names[term.id] = term.term;
        });
        setTermNames(names);
      })
      .catch(() => undefined);
  }, []);

  function handleEvent(event: PvpServerEvent): void {
    switch (event.type) {
      case 'hello':
        setMyRating(event.rating);
        setReconnecting(false);
        reconnectAttempts.current = 0;
        setPhase((current) => (current === 'connecting' ? 'lobby' : current));
        break;
      case 'queue_waiting':
        setPhase('searching');
        setMyRating(event.your_rating);
        setNotice('Ищем живого соперника по рейтингу и уровню знаний…');
        break;
      case 'queue_cancelled':
        setPhase('lobby');
        setNotice('Поиск соперника отменён.');
        break;
      case 'room_created':
        setRoomCode(event.room_code);
        setPhase('room_waiting');
        setNotice('Комната создана. Передай код другу — матч начнётся, когда он подключится.');
        break;
      case 'match_found':
        setRoomCode(event.room_code);
        setOpponentOnline(true);
        setNotice(`Соперник найден: ${event.opponent.nickname}. Матч начинается!`);
        roundRef.current = -1;
        break;
      case 'match_state': {
        if (typeof event.server_now === 'number' && Number.isFinite(event.server_now)) {
          serverClockRef.current = {
            serverNowTs: event.server_now,
            receivedAtMs: Date.now(),
          };
        }
        if (event.status === 'playing' && event.round_index !== roundRef.current) {
          roundRef.current = event.round_index;
          setAnswer('');
          setSubmitting(false);
        }
        setMatchState(event);
        setLastRound(event.last_round);
        if (event.status === 'playing') setPhase('playing');
        break;
      }
      case 'answer_accepted':
        setSubmitting(false);
        break;
      case 'opponent_disconnected':
        setOpponentOnline(false);
        setNotice(`Соперник отключился. Ждём повторного подключения ${event.grace_seconds} сек.`);
        break;
      case 'opponent_reconnected':
        setOpponentOnline(true);
        setNotice('Соперник снова в игре!');
        break;
      case 'match_finished':
        setFinished(event);
        setPhase('finished');
        setSubmitting(false);
        onProfileChanged();
        void refreshPvpSummary();
        break;
      case 'error':
        setNotice(event.detail);
        setSubmitting(false);
        break;
      default:
        break;
    }
  }

  async function openConnection(): Promise<void> {
    if (closedByUser.current) {
      return;
    }
    const ticketResponse = await api.academyPvpTicket({ client_id: clientId });
    if (closedByUser.current) {
      return;
    }
    // Долгоживущие секреты не попадают в URL: только одноразовый ticket первым сообщением.
    const ws = new WebSocket(
      `${WS_BASE}/api/academy/pvp/ws/${encodeURIComponent(clientId)}`,
    );
    wsRef.current = ws;
    ws.onopen = () => {
      if (wsRef.current !== ws) {
        ws.close();
        return;
      }
      setConnected(true);
      ws.send(JSON.stringify({ type: 'authenticate', ticket: ticketResponse.ticket }));
    };
    ws.onmessage = (messageEvent) => {
      if (wsRef.current !== ws) return;
      try {
        const parsed = JSON.parse(String(messageEvent.data)) as PvpServerEvent;
        handleEvent(parsed);
      } catch {
        // ignore malformed event
      }
    };
    ws.onclose = (closeEvent) => {
      if (wsRef.current !== ws) return;
      setConnected(false);
      if (closedByUser.current) return;
      if (closeEvent.code === 4401) {
        setReconnecting(false);
        setError('Сервер отклонил PvP-сессию или одноразовый ticket. Попробуй переподключиться.');
        setPhase('error');
        return;
      }
      scheduleReconnect();
    };
    ws.onerror = () => {
      if (wsRef.current === ws) {
        setConnected(false);
      }
    };
  }

  function scheduleReconnect(): void {
    if (closedByUser.current) return;
    if (reconnectAttempts.current >= 5) {
      setReconnecting(false);
      setError('Соединение с PvP потеряно.');
      setPhase('error');
      return;
    }
    reconnectAttempts.current += 1;
    const attempt = reconnectAttempts.current;
    setReconnecting(true);
    window.setTimeout(async () => {
      if (closedByUser.current) return;
      try {
        // Новое соединение всегда получает новый одноразовый ticket.
        await openConnection();
      } catch {
        scheduleReconnect();
      }
    }, 800 * attempt);
  }

  useEffect(() => {
    closedByUser.current = false;
    let cancelled = false;
    async function init() {
      try {
        await openConnection();
      } catch (connectError) {
        if (!cancelled) {
          setError(academyErrorMessage(connectError));
          setPhase('error');
        }
      }
    }
    void init();
    return () => {
      cancelled = true;
      closedByUser.current = true;
      wsRef.current?.close();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [clientId]);

  function retryConnection(): void {
    setError(null);
    setPhase('connecting');
    reconnectAttempts.current = 0;
    closedByUser.current = false;
    void openConnection().catch((connectError) => {
      setError(academyErrorMessage(connectError));
      setPhase('error');
    });
  }

  useEffect(() => {
    if (!matchState?.deadline_ts || phase !== 'playing') {
      setTimeLeft(0);
      return;
    }
    const update = () => {
      setTimeLeft(
        pvpRemainingSeconds(matchState.deadline_ts, {
          nowMs: Date.now(),
          serverNowTs: serverClockRef.current?.serverNowTs,
          receivedAtMs: serverClockRef.current?.receivedAtMs,
        }),
      );
    };
    update();
    const timer = window.setInterval(update, 250);
    return () => window.clearInterval(timer);
  }, [matchState?.deadline_ts, phase]);

  function send(payload: Record<string, unknown>): void {
    if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) {
      setNotice('Соединение ещё не готово. Подожди секунду или переподключись.');
      return;
    }
    wsRef.current.send(JSON.stringify(payload));
  }

  function submitAnswer(): void {
    if (!matchState || matchState.answered.you || submitting || !answer.trim() || timeLeft <= 0) {
      return;
    }
    setSubmitting(true);
    send({ type: 'submit_answer', round_index: matchState.round_index, answer });
  }

  function leaveRoom(): void {
    send({ type: 'leave' });
    setPhase('lobby');
    setMatchState(null);
    setLastRound(null);
    setFinished(null);
    setRoomCode(null);
    setNotice(null);
  }

  const myNickname = 'ты';
  void myNickname;

  return (
    <main className="arena-main arena-pvp-main">
      <div className="arena-match-top">
        <button type="button" className="arena-back-btn" onClick={onBack}>
          ← Вернуться на арену
        </button>
        <div className="arena-match-mode-tag">
          <span className={`arena-live-dot ${connected ? '' : 'is-offline'}`} aria-hidden="true" />
          PvP онлайн · живой соперник {myRating !== null ? `· рейтинг ${myRating}` : ''}
        </div>
      </div>

      {reconnecting && (
        <div className="academy-notice" role="status">
          <span>Соединение потеряно. Переподключаемся к матчу…</span>
        </div>
      )}
      {notice && (
        <div className="academy-notice" role="status">
          <span>{notice}</span>
          <button type="button" onClick={() => setNotice(null)} aria-label="Скрыть">✕</button>
        </div>
      )}

      {phase === 'connecting' && (
        <section className="arena-panel pvp-center">
          <Mascot size="lg" state="thinking" message="Подключаемся к PvP-серверу…" />
          <p>Проверяем сессию и защищённое WebSocket-соединение.</p>
        </section>
      )}

      {phase === 'error' && (
        <section className="arena-panel pvp-center">
          <Mascot size="lg" state="failure" message="PvP-соединение недоступно." />
          <p className="arena-error-text">{error}</p>
          <button type="button" className="arena-btn arena-btn-primary" onClick={retryConnection}>
            Переподключиться
          </button>
        </section>
      )}

      {phase === 'lobby' && (
        <div className="pvp-layout">
          <section className="arena-panel pvp-lobby-card">
            <span className="arena-kicker">// REAL-TIME PVP ARENA</span>
            <h1>Онлайн-дуэль с живым игроком</h1>
            <p className="pvp-lead">
              Найди соперника через matchmaking или пригласи друга по коду комнаты. Оба игрока
              получат одинаковые зашифрованные послания, а сервер проверит ответы, посчитает очки,
              штрафы и определит победителя.
            </p>
            <div className="arena-difficulty-options" role="group" aria-label="Сложность PvP-матча">
              {(['easy', 'normal', 'hard'] as const).map((item) => (
                <button
                  key={item}
                  type="button"
                  className={`arena-difficulty-btn ${difficulty === item ? 'is-active' : ''}`}
                  aria-pressed={difficulty === item}
                  onClick={() => setDifficulty(item)}
                >
                  {DIFF_LABEL[item]}
                </button>
              ))}
            </div>
            <div className="pvp-actions">
              <button
                type="button"
                className="arena-btn arena-btn-primary arena-btn-big"
                onClick={() => send({ type: 'queue', difficulty })}
              >
                ⚔ Найти соперника
              </button>
              <button
                type="button"
                className="arena-btn arena-btn-secondary arena-btn-big"
                onClick={() => send({ type: 'create_room', difficulty })}
              >
                ＋ Создать комнату
              </button>
            </div>
            <div className="pvp-join-row">
              <label className="arena-input-label" htmlFor="pvp-room-code">
                Код комнаты друга
              </label>
              <div>
                <input
                  id="pvp-room-code"
                  className="arena-input"
                  value={roomInput}
                  onChange={(event) => setRoomInput(event.target.value.toUpperCase().slice(0, 6))}
                  placeholder="Например: K7X2QA"
                  maxLength={6}
                  autoComplete="off"
                />
                <button
                  type="button"
                  className="arena-btn arena-btn-primary"
                  disabled={roomInput.trim().length < 4}
                  onClick={() => send({ type: 'join_room', room_code: roomInput.trim() })}
                >
                  Войти по коду
                </button>
              </div>
            </div>
            <div className="pvp-bot-hint">
              <p>Не хочешь ждать соперника? Это отдельный тренировочный режим с ботом.</p>
              <button type="button" className="arena-btn arena-btn-ghost" onClick={onStartBot}>
                Тренировка с ботом
              </button>
            </div>
          </section>
          <aside className="arena-coach pvp-mascot">
            <Mascot
              size="lg"
              state="battle"
              message="Готов к настоящей дуэли? Соперник будет живым игроком, а не ботом."
            />
            <div className="arena-panel pvp-rules-card">
              <h3>Как считаются очки</h3>
              <ul>
                <li>Верный ответ: <strong>+100</strong></li>
                <li>Ошибка или таймаут: <strong>−25</strong></li>
                <li>5 раундов, 25 секунд на раунд</li>
                <li>При равенстве очков: больше верных ответов, затем меньше времени</li>
                <li>Если и это равно — честная ничья</li>
              </ul>
            </div>
            <div className="arena-panel pvp-history-card">
              <div className="arena-panel-head">
                <h2>История PvP</h2>
                <span className="arena-panel-tag">
                  {pvpSummary ? `рейтинг ${pvpSummary.rating}` : '…'}
                </span>
              </div>
              {!pvpSummary || pvpSummary.recent.length === 0 ? (
                <p className="arena-empty">Здесь появится история твоих онлайн-дуэлей.</p>
              ) : (
                <ul className="pvp-history-list">
                  {pvpSummary.recent.slice(0, 5).map((item) => (
                    <li key={item.match_id}>
                      <span className={`pvp-history-mark ${item.won ? 'is-win' : item.draw ? 'is-draw' : 'is-loss'}`}>
                        {item.won ? '✓' : item.draw ? '=' : '✕'}
                      </span>
                      <div>
                        <strong>{item.opponent_nickname}</strong>
                        <span>{item.score} : {item.opponent_score} · рейтинг {item.rating_before} → {item.rating_after}</span>
                      </div>
                      <span className="academy-history-xp">+{item.xp_awarded} XP</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </aside>
        </div>
      )}

      {phase === 'searching' && (
        <section className="arena-panel pvp-center">
          <Mascot size="lg" state="thinking" message="Сканируем сеть в поисках живого соперника…" />
          <h2>Поиск соперника</h2>
          <p>
            Подбираем игрока по рейтингу и открытому уровню знаний. Сложность: {DIFF_LABEL[difficulty]}.
          </p>
          <div className="pvp-actions">
            <button type="button" className="arena-btn arena-btn-secondary" onClick={() => send({ type: 'cancel_queue' })}>
              Отменить поиск
            </button>
            <button type="button" className="arena-btn arena-btn-ghost" onClick={onStartBot}>
              Нет соперника? Тренировка с ботом
            </button>
          </div>
        </section>
      )}

      {phase === 'room_waiting' && (
        <section className="arena-panel pvp-center">
          <span className="arena-kicker">// ПРИГЛАШЕНИЕ ПО КОДУ</span>
          <h2>Комната создана</h2>
          <div className="pvp-room-code">{roomCode}</div>
          <p>Передай этот код другу. Как только он войдёт, матч начнётся автоматически.</p>
          <div className="pvp-actions">
            <button
              type="button"
              className="arena-btn arena-btn-primary"
              onClick={() => {
                if (roomCode) void navigator.clipboard?.writeText(roomCode).catch(() => undefined);
                setNotice(`Код комнаты: ${roomCode}`);
              }}
            >
              Скопировать код
            </button>
            <button type="button" className="arena-btn arena-btn-secondary" onClick={leaveRoom}>
              Отменить комнату
            </button>
          </div>
        </section>
      )}

      {phase === 'playing' && matchState && (
        <div className="pvp-match">
          <section className="arena-match-hud">
            <div className="arena-hud-player">
              <span className="arena-hud-caption">Ты</span>
              <strong>{matchState.scores.you}</strong>
              <span className="arena-hud-sub">✓ {matchState.correct.you}</span>
            </div>
            <div className="arena-hud-progress">
              <div className="arena-round-row">
                <span className="arena-round-label">
                  Раунд {matchState.round_index + 1} / {matchState.total_rounds}
                </span>
                <span className={`arena-round-timer ${timeLeft <= 7 ? 'is-low' : ''}`}>
                  ⏱ 00:{String(timeLeft).padStart(2, '0')}
                </span>
              </div>
              <div className="arena-progress-bar">
                <span style={{ width: `${((matchState.round_index + 1) / matchState.total_rounds) * 100}%` }} />
              </div>
            </div>
            <div className="arena-hud-bot">
              <span className="arena-hud-caption">
                {matchState.opponent.nickname}
                {matchState.opponent.rating ? ` · ${matchState.opponent.rating}` : ''}
              </span>
              <strong>{matchState.scores.opponent}</strong>
              <span className="arena-hud-sub">
                {opponentOnline && matchState.opponent.connected ? 'в сети' : 'отключился'} · ✓ {matchState.correct.opponent}
              </span>
            </div>
          </section>

          <section className="arena-terminal">
            <div className="arena-terminal-bar">
              <span className="arena-terminal-dots" aria-hidden="true"><i /><i /><i /></span>
              <span className="arena-terminal-title">// PVP · РАСШИФРУЙ ПОСЛАНИЕ</span>
              <span className="arena-terminal-code">Комната {matchState.room_code}</span>
            </div>
            <div className="arena-question-body">
              <span className="arena-task-label">Задание от сервера · одинаковое для обоих игроков</span>
              <h1 className="arena-question-title">Расшифруй солёное послание</h1>
              <div className="arena-prompt-box">
                <span className="arena-prompt-mark" aria-hidden="true">&gt;</span>
                <p>{matchState.prompt}</p>
              </div>
              <p className="arena-instruction">
                Введи обычный русский текст. Сервер сам проверит ответ: +100 очков за верный ответ,
                −25 за ошибку или таймаут. Правильный ответ откроется только после завершения раунда.
              </p>
              <form
                className="arena-answer-form"
                onSubmit={(event) => {
                  event.preventDefault();
                  submitAnswer();
                }}
              >
                <label className="arena-input-label" htmlFor="pvp-answer">
                  Твой ответ
                </label>
                <input
                  id="pvp-answer"
                  className="arena-input"
                  value={answer}
                  onChange={(event) => setAnswer(event.target.value)}
                  placeholder="Введи расшифровку…"
                  autoComplete="off"
                  spellCheck={false}
                  maxLength={300}
                  disabled={matchState.answered.you || timeLeft <= 0 || submitting}
                />
              </form>
              {matchState.answered.you ? (
                <p className="pvp-waiting-answer">
                  Ответ отправлен. {matchState.answered.opponent ? 'Оба игрока ответили — ждём результат раунда.' : 'Ждём ответ соперника или окончание таймера.'}
                </p>
              ) : (
                <button
                  type="button"
                  className="arena-btn arena-btn-primary"
                  disabled={!answer.trim() || timeLeft <= 0 || submitting}
                  onClick={submitAnswer}
                >
                  {timeLeft <= 0 ? 'Время вышло' : 'Отправить ответ'}
                </button>
              )}

              {lastRound && (
                <div className={`arena-feedback ${lastRound.you?.correct ? 'is-correct' : 'is-wrong'}`} role="status">
                  <div className="arena-feedback-mark" aria-hidden="true">
                    {lastRound.you?.correct ? '✓' : '✕'}
                  </div>
                  <div className="arena-feedback-copy">
                    <strong>
                      {lastRound.you?.timed_out
                        ? 'Время раунда истекло'
                        : lastRound.you?.correct
                          ? `Верно! +${lastRound.you.points} очков`
                          : `Ошибка · штраф ${lastRound.you?.points ?? 0} очков`}
                    </strong>
                    <p className="arena-feedback-answer">
                      Правильный ответ: <code>{lastRound.correct_answer}</code>
                    </p>
                    {lastRound.explanation && (
                      <p className="arena-feedback-explain">{lastRound.explanation}</p>
                    )}
                    <p className="arena-feedback-explain">
                      Соперник: {lastRound.opponent?.correct ? 'ответил верно' : 'ошибся'}.
                      Следующий раунд начнётся автоматически.
                    </p>
                  </div>
                </div>
              )}
            </div>
          </section>

          <div className="pvp-actions">
            <button type="button" className="arena-btn arena-btn-ghost" onClick={leaveRoom}>
              Покинуть матч
            </button>
          </div>
        </div>
      )}

      {phase === 'finished' && finished && (
        <section className={`arena-result-hero ${finished.winner === 'you' ? 'is-win' : 'is-loss'}`}>
          <div className="arena-result-mascot">
            <Mascot
              size="xl"
              state={finished.winner === 'you' ? 'success' : finished.winner === 'draw' ? 'default' : 'failure'}
              message={
                finished.winner === 'you'
                  ? 'Победа в настоящей онлайн-дуэли!'
                  : finished.winner === 'draw'
                    ? 'Ничья! Достойная игра.'
                    : 'Соперник оказался быстрее. Попробуй ещё раз!'
              }
            />
          </div>
          <div className="arena-result-copy">
            <span className="arena-kicker">// PVP-МАТЧ ЗАВЕРШЁН · КОМНАТА {finished.room_code}</span>
            <h1 className="arena-result-title">
              {finished.winner === 'you' ? 'ПОБЕДА' : finished.winner === 'draw' ? 'НИЧЬЯ' : 'ПОРАЖЕНИЕ'}
            </h1>
            <p className="arena-result-lead">
              {finished.forfeit
                ? 'Соперник не вернулся в матч, поэтому победа присуждена тебе.'
                : `Соперник: ${finished.opponent.nickname}. Результат определён сервером.`}
            </p>
            {!finished.forfeit && finished.your_score === finished.opponent_score && (
              <div className="arena-reward-cards" role="status">
                <span>
                  Счёт равный!{' '}
                  {finished.tiebreak === 'correct'
                    ? 'Победитель определён по большему числу верных ответов.'
                    : finished.tiebreak === 'time'
                      ? 'Победитель определён по меньшему суммарному времени ответов.'
                      : 'Все критерии равны — зафиксирована ничья.'}
                </span>
              </div>
            )}
            <div className="arena-result-score">
              <div><span>Ты</span><strong>{finished.your_score}</strong></div>
              <span className="arena-vs">против</span>
              <div><span>{finished.opponent.nickname}</span><strong>{finished.opponent_score}</strong></div>
            </div>
            <div className="arena-reward-cards">
              <span>Опыт (XP): <strong>+{finished.rewards.xp_awarded}</strong></span>
              <span>
                PvP-рейтинг:{' '}
                <strong>{finished.rewards.rating_before} → {finished.rewards.rating_after}</strong>
              </span>
              {finished.rewards.cards_unlocked.length > 0 && (
                <span>
                  Новые карточки:{' '}
                  <strong>{finished.rewards.cards_unlocked.map((id) => termNames[id] ?? id).join(', ')}</strong>
                </span>
              )}
              {finished.rewards.new_achievements.length > 0 && (
                <span>
                  Достижения:{' '}
                  <strong>{finished.rewards.new_achievements.map((item) => item.title).join(', ')}</strong>
                </span>
              )}
            </div>
          </div>
          <div className="arena-result-actions pvp-finish-actions">
            <button
              type="button"
              className="arena-btn arena-btn-primary"
              onClick={() => {
                setFinished(null);
                setMatchState(null);
                setLastRound(null);
                setRoomCode(null);
                setPhase('lobby');
              }}
            >
              Играть снова
            </button>
            <button type="button" className="arena-btn arena-btn-secondary" onClick={onBack}>
              Вернуться на арену
            </button>
          </div>
        </section>
      )}
    </main>
  );
}
