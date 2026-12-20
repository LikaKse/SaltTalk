import { useEffect, useRef, useState } from 'react';
import { Pressable, StyleSheet, Text, TextInput, View } from 'react-native';

import type {
  AcademyPvpSummary,
  PvpMatchFinished,
  PvpMatchState,
  PvpLastRound,
  PvpServerEvent,
} from '@salttalk/contracts';

import { pvpRemainingSeconds } from '@salttalk/api-client';

import { API_URL, api } from './api';

type Phase = 'connecting' | 'lobby' | 'searching' | 'room' | 'playing' | 'finished' | 'error';
type Difficulty = 'easy' | 'normal' | 'hard';
const WS_BASE = API_URL.replace(/^http/i, 'ws').replace(/\/+$/, '');
const DIFF: Record<Difficulty, string> = { easy: 'Лёгкий', normal: 'Обычный', hard: 'Сложный' };

function errorText(error: unknown): string {
  if (error instanceof Error && error.message.trim()) {
    return error.message.replace(/^SaltTalk API:\s*/, '').replace(/\s*\(HTTP \d+[^)]*\)\.?$/, '');
  }
  return 'Не удалось подключиться к PvP.';
}

export function PvpPanel({
  clientId,
  onProfileRefresh,
  onStartBot,
}: {
  clientId: string;
  onProfileRefresh: () => void | Promise<void>;
  onStartBot?: () => void;
}) {
  const [phase, setPhase] = useState<Phase>('connecting');
  const [difficulty, setDifficulty] = useState<Difficulty>('normal');
  const [roomInput, setRoomInput] = useState('');
  const [roomCode, setRoomCode] = useState<string | null>(null);
  const [state, setState] = useState<PvpMatchState | null>(null);
  const [lastRound, setLastRound] = useState<PvpLastRound | null>(null);
  const [finished, setFinished] = useState<PvpMatchFinished | null>(null);
  const [answer, setAnswer] = useState('');
  const [notice, setNotice] = useState<string | null>(null);
  const [timeLeft, setTimeLeft] = useState(0);
  const [connected, setConnected] = useState(false);
  const [pvpSummary, setPvpSummary] = useState<AcademyPvpSummary | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const closedRef = useRef(false);
  const roundRef = useRef(-1);
  const retryRef = useRef(0);
  const serverClockRef = useRef<{ serverNowTs: number; receivedAtMs: number } | null>(null);

  async function refreshSummary(): Promise<void> {
    try {
      const full = await api.academyProfile(clientId);
      setPvpSummary(full.pvp);
    } catch {
      // ignore
    }
  }

  function handleEvent(event: PvpServerEvent): void {
    switch (event.type) {
      case 'hello':
        retryRef.current = 0;
        setPhase((current) => (current === 'connecting' ? 'lobby' : current));
        break;
      case 'queue_waiting':
        setPhase('searching');
        setNotice('Ищем живого соперника по рейтингу и уровню…');
        break;
      case 'queue_cancelled':
        setPhase('lobby');
        setNotice('Поиск отменён.');
        break;
      case 'room_created':
        setRoomCode(event.room_code);
        setPhase('room');
        setNotice('Комната создана. Передай код другу.');
        break;
      case 'match_found':
        setRoomCode(event.room_code);
        setNotice(`Соперник найден: ${event.opponent.nickname}!`);
        roundRef.current = -1;
        break;
      case 'match_state':
        if (typeof event.server_now === 'number' && Number.isFinite(event.server_now)) {
          serverClockRef.current = {
            serverNowTs: event.server_now,
            receivedAtMs: Date.now(),
          };
        }
        if (event.status === 'playing' && event.round_index !== roundRef.current) {
          roundRef.current = event.round_index;
          setAnswer('');
        }
        setState(event);
        setLastRound(event.last_round);
        if (event.status === 'playing') setPhase('playing');
        break;
      case 'opponent_disconnected':
        setNotice(`Соперник отключился. Ждём ${event.grace_seconds} сек.`);
        break;
      case 'opponent_reconnected':
        setNotice('Соперник снова в игре!');
        break;
      case 'match_finished':
        setFinished(event);
        setPhase('finished');
        void onProfileRefresh();
        void refreshSummary();
        break;
      case 'error':
        setNotice(event.detail);
        break;
      default:
        break;
    }
  }

  async function openConnection(): Promise<void> {
    if (closedRef.current) return;
    const ticketResponse = await api.academyPvpTicket({ client_id: clientId });
    if (closedRef.current) return;
    // Токен не попадает в URL: одноразовый ticket отправляется первым сообщением.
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
    ws.onmessage = (event) => {
      if (wsRef.current !== ws) return;
      try {
        handleEvent(JSON.parse(String(event.data)) as PvpServerEvent);
      } catch {
        // ignore
      }
    };
    ws.onclose = (event) => {
      if (wsRef.current !== ws) return;
      setConnected(false);
      if (closedRef.current) return;
      if (event.code === 4401) {
        setPhase('error');
        setNotice('Сервер отклонил PvP-сессию или одноразовый ticket. Попробуй переподключиться.');
        return;
      }
      scheduleReconnect();
    };
  }

  function scheduleReconnect(): void {
    if (closedRef.current) return;
    if (retryRef.current >= 5) {
      setPhase('error');
      setNotice('PvP-соединение потеряно.');
      return;
    }
    retryRef.current += 1;
    const attempt = retryRef.current;
    setTimeout(async () => {
      if (closedRef.current) return;
      try {
        // При переподключении backend выдаёт новый одноразовый ticket.
        await openConnection();
      } catch {
        scheduleReconnect();
      }
    }, 800 * attempt);
  }

  useEffect(() => {
    void refreshSummary();
    closedRef.current = false;
    let cancelled = false;
    async function init() {
      try {
        await openConnection();
      } catch (error) {
        if (!cancelled) {
          setPhase('error');
          setNotice(errorText(error));
        }
      }
    }
    void init();
    return () => {
      cancelled = true;
      closedRef.current = true;
      wsRef.current?.close();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [clientId]);

  function retryConnection(): void {
    setPhase('connecting');
    setNotice(null);
    retryRef.current = 0;
    closedRef.current = false;
    void openConnection().catch((error) => {
      setPhase('error');
      setNotice(errorText(error));
    });
  }

  useEffect(() => {
    if (!state?.deadline_ts || phase !== 'playing') {
      setTimeLeft(0);
      return;
    }
    const update = () =>
      setTimeLeft(
        pvpRemainingSeconds(state.deadline_ts, {
          nowMs: Date.now(),
          serverNowTs: serverClockRef.current?.serverNowTs,
          receivedAtMs: serverClockRef.current?.receivedAtMs,
        }),
      );
    update();
    const timer = setInterval(update, 250);
    return () => clearInterval(timer);
  }, [state?.deadline_ts, phase]);

  function send(payload: Record<string, unknown>): void {
    if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) {
      setNotice('Соединение ещё не готово.');
      return;
    }
    wsRef.current.send(JSON.stringify(payload));
  }

  function submit(): void {
    if (!state || state.answered.you || !answer.trim() || timeLeft <= 0) return;
    send({ type: 'submit_answer', round_index: state.round_index, answer });
  }

  function resetLobby(): void {
    send({ type: 'leave' });
    setPhase('lobby');
    setState(null);
    setLastRound(null);
    setFinished(null);
    setRoomCode(null);
    setNotice(null);
  }

  return (
    <View style={styles.wrap}>
      <Text style={styles.kicker}>// REAL-TIME PVP · ЖИВОЙ СОПЕРНИК</Text>
      <Text style={styles.status}>
        {connected ? 'WebSocket подключён' : phase === 'error' ? 'Нет соединения' : 'Подключаемся…'}
      </Text>
      {notice ? <Text style={styles.notice}>{notice}</Text> : null}

      {phase === 'connecting' && <Text style={styles.muted}>Открываем защищённое PvP-соединение…</Text>}
      {phase === 'error' && (
        <Pressable style={styles.primary} onPress={retryConnection}>
          <Text style={styles.primaryText}>Переподключиться</Text>
        </Pressable>
      )}

      {phase === 'lobby' && (
        <View style={styles.section}>
          <Text style={styles.title}>Онлайн-дуэль с живым игроком</Text>
          <Text style={styles.muted}>
            Найди соперника через matchmaking или создай комнату и пригласи друга по коду. Сервер
            выдаёт одинаковые задания, проверяет ответы, считает очки и определяет победителя.
          </Text>
          <View style={styles.row}>
            {(['easy', 'normal', 'hard'] as const).map((item) => (
              <Pressable
                key={item}
                style={[styles.chip, difficulty === item && styles.chipActive]}
                onPress={() => setDifficulty(item)}
              >
                <Text style={styles.chipText}>{DIFF[item]}</Text>
              </Pressable>
            ))}
          </View>
          <Pressable style={styles.primary} onPress={() => send({ type: 'queue', difficulty })}>
            <Text style={styles.primaryText}>⚔ Найти соперника</Text>
          </Pressable>
          <Pressable style={styles.secondary} onPress={() => send({ type: 'create_room', difficulty })}>
            <Text style={styles.secondaryText}>＋ Создать комнату</Text>
          </Pressable>
          <TextInput
            style={styles.input}
            value={roomInput}
            onChangeText={(value) => setRoomInput(value.toUpperCase().slice(0, 6))}
            placeholder="Код комнаты друга"
            placeholderTextColor="#5f6b8e"
            autoCapitalize="characters"
            maxLength={6}
          />
          <Pressable
            style={[styles.secondary, roomInput.trim().length < 4 && styles.disabled]}
            disabled={roomInput.trim().length < 4}
            onPress={() => send({ type: 'join_room', room_code: roomInput.trim() })}
          >
            <Text style={styles.secondaryText}>Войти по коду</Text>
          </Pressable>
          <View style={styles.resultBox}>
            <Text style={styles.rowTitle}>Как считаются очки</Text>
            <Text style={styles.muted}>Верный ответ: +100 · ошибка или таймаут: −25</Text>
            <Text style={styles.muted}>5 раундов по 25 секунд. При равенстве очков — больше верных ответов, затем меньше времени. Если равно всё — ничья.</Text>
          </View>
          <Text style={styles.rowTitle}>История PvP {pvpSummary ? `· рейтинг ${pvpSummary.rating}` : ''}</Text>
          {!pvpSummary || pvpSummary.recent.length === 0 ? (
            <Text style={styles.muted}>История появится после первой онлайн-дуэли.</Text>
          ) : (
            pvpSummary.recent.slice(0, 5).map((item) => (
              <View key={item.match_id} style={styles.resultBox}>
                <Text style={styles.rowTitle}>{item.opponent_nickname} · {item.score} : {item.opponent_score}</Text>
                <Text style={styles.muted}>
                  {item.draw ? 'Ничья' : item.won ? 'Победа' : 'Поражение'} · рейтинг {item.rating_before} → {item.rating_after} · +{item.xp_awarded} XP
                </Text>
              </View>
            ))
          )}
          {onStartBot ? (
            <Pressable style={styles.linkButton} onPress={onStartBot}>
              <Text style={styles.link}>Тренировка с ботом (отдельный режим)</Text>
            </Pressable>
          ) : (
            <Text style={styles.muted}>Тренировочный матч с ботом доступен в Web-арене — он не выдаётся за живого игрока.</Text>
          )}
        </View>
      )}

      {phase === 'searching' && (
        <View style={styles.section}>
          <Text style={styles.title}>Поиск живого соперника…</Text>
          <Text style={styles.muted}>Сложность: {DIFF[difficulty]}. Подбираем по рейтингу и уровню знаний.</Text>
          <Pressable style={styles.secondary} onPress={() => send({ type: 'cancel_queue' })}>
            <Text style={styles.secondaryText}>Отменить поиск</Text>
          </Pressable>
        </View>
      )}

      {phase === 'room' && (
        <View style={styles.section}>
          <Text style={styles.title}>Комната создана</Text>
          <Text style={styles.roomCode}>{roomCode}</Text>
          <Text style={styles.muted}>Передай код другу — матч начнётся после его подключения.</Text>
          <Pressable style={styles.secondary} onPress={resetLobby}>
            <Text style={styles.secondaryText}>Отменить комнату</Text>
          </Pressable>
        </View>
      )}

      {phase === 'playing' && state && (
        <View style={styles.section}>
          <View style={styles.scoreRow}>
            <View style={styles.flex}>
              <Text style={styles.label}>Ты</Text>
              <Text style={styles.score}>{state.scores.you}</Text>
            </View>
            <View style={styles.flex}>
              <Text style={styles.label}>Раунд {state.round_index + 1} / {state.total_rounds}</Text>
              <Text style={[styles.timer, timeLeft <= 7 && styles.timerLow]}>⏱ 00:{String(timeLeft).padStart(2, '0')}</Text>
            </View>
            <View style={styles.flex}>
              <Text style={styles.label}>{state.opponent.nickname}</Text>
              <Text style={styles.score}>{state.scores.opponent}</Text>
            </View>
          </View>
          <Text style={styles.kicker}>// РАСШИФРУЙ СОЛЁНОЕ ПОСЛАНИЕ · +100 / −25</Text>
          <Text style={styles.prompt}>{state.prompt}</Text>
          <TextInput
            style={styles.input}
            value={answer}
            onChangeText={setAnswer}
            placeholder="Введи расшифровку…"
            placeholderTextColor="#5f6b8e"
            autoCapitalize="none"
            autoCorrect={false}
            editable={!state.answered.you && timeLeft > 0}
            onSubmitEditing={submit}
          />
          {state.answered.you || timeLeft <= 0 ? (
            <Text style={styles.muted}>
              {timeLeft <= 0 && !state.answered.you
                ? 'Время раунда истекло.'
                : 'Ответ отправлен. Ждём соперника или окончания таймера.'}
            </Text>
          ) : (
            <Pressable style={[styles.primary, !answer.trim() && styles.disabled]} disabled={!answer.trim()} onPress={submit}>
              <Text style={styles.primaryText}>Отправить ответ</Text>
            </Pressable>
          )}
          {lastRound ? (
            <View style={[styles.resultBox, lastRound.you?.correct ? styles.okBox : styles.badBox]}>
              <Text style={styles.resultTitle}>
                {lastRound.you?.correct ? `Верно! +${lastRound.you?.points}` : `Ошибка · ${lastRound.you?.points ?? 0}`}
              </Text>
              <Text style={styles.muted}>Правильный ответ: {lastRound.correct_answer}</Text>
              {lastRound.explanation ? (
                <Text style={styles.muted}>{lastRound.explanation}</Text>
              ) : null}
              <Text style={styles.muted}>Соперник: {lastRound.opponent?.correct ? 'верно' : 'ошибка'}. Следующий раунд скоро начнётся.</Text>
            </View>
          ) : null}
          <Pressable style={styles.linkButton} onPress={resetLobby}>
            <Text style={styles.link}>Покинуть матч</Text>
          </Pressable>
        </View>
      )}

      {phase === 'finished' && finished && (
        <View style={styles.section}>
          <Text style={styles.title}>
            {finished.winner === 'you' ? 'ПОБЕДА' : finished.winner === 'draw' ? 'НИЧЬЯ' : 'ПОРАЖЕНИЕ'}
          </Text>
          <Text style={styles.muted}>
            {finished.opponent.nickname}: {finished.your_score} : {finished.opponent_score}
          </Text>
          <Text style={styles.prompt}>+{finished.rewards.xp_awarded} XP · рейтинг {finished.rewards.rating_before} → {finished.rewards.rating_after}</Text>
          {!finished.forfeit && finished.your_score === finished.opponent_score && (
            <Text style={styles.muted}>
              {finished.tiebreak === 'correct'
                ? 'Счёт равный: победитель определён по большему числу верных ответов.'
                : finished.tiebreak === 'time'
                  ? 'Счёт равный: победитель определён по меньшему времени ответов.'
                  : 'Счёт и дополнительные критерии равны — ничья.'}
            </Text>
          )}
          {finished.rewards.new_achievements.map((item) => (
            <Text key={item.id} style={styles.notice}>Достижение: {item.title}</Text>
          ))}
          <Pressable style={styles.primary} onPress={resetLobby}>
            <Text style={styles.primaryText}>Играть снова</Text>
          </Pressable>
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { gap: 10 },
  flex: { flex: 1, minWidth: 0 },
  kicker: { fontSize: 9.5, fontWeight: '900', letterSpacing: 0.8, color: '#a3e635' },
  status: { fontSize: 10.5, color: '#67e8f9' },
  title: { fontSize: 16, fontWeight: '900', color: '#ffffff' },
  muted: { fontSize: 12, lineHeight: 17, color: '#9aa4c7' },
  notice: { fontSize: 11.5, color: '#bef264', fontWeight: '700' },
  section: { gap: 9 },
  row: { flexDirection: 'row', gap: 6, flexWrap: 'wrap' },
  chip: {
    paddingHorizontal: 10,
    paddingVertical: 7,
    borderRadius: 999,
    borderWidth: 1,
    borderColor: 'rgba(139,92,246,0.3)',
    backgroundColor: '#0b1122',
  },
  chipActive: { borderColor: '#22d3ee', backgroundColor: 'rgba(34,211,238,0.14)' },
  chipText: { fontSize: 11.5, fontWeight: '800', color: '#e2e8f0' },
  primary: {
    padding: 12,
    borderRadius: 12,
    backgroundColor: '#0e7490',
    alignItems: 'center',
  },
  primaryText: { fontSize: 13, fontWeight: '900', color: '#ffffff' },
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
  linkButton: { paddingVertical: 6 },
  link: { fontSize: 12, fontWeight: '800', color: '#67e8f9' },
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
  roomCode: {
    fontSize: 30,
    fontWeight: '900',
    letterSpacing: 4,
    color: '#67e8f9',
    textAlign: 'center',
    paddingVertical: 10,
  },
  scoreRow: { flexDirection: 'row', gap: 8, alignItems: 'center' },
  label: { fontSize: 10, color: '#9aa4c7' },
  score: { fontSize: 20, fontWeight: '900', color: '#ffffff' },
  timer: { fontSize: 15, fontWeight: '900', color: '#67e8f9' },
  timerLow: { color: '#f9a8d4' },
  prompt: {
    padding: 12,
    borderRadius: 12,
    backgroundColor: '#050711',
    borderWidth: 1,
    borderColor: 'rgba(34,211,238,0.24)',
    color: '#f8fafc',
    fontSize: 17,
    fontWeight: '800',
  },
  resultBox: { padding: 10, borderRadius: 12, borderWidth: 1, gap: 4 },
  okBox: { backgroundColor: 'rgba(163,230,53,0.1)', borderColor: 'rgba(163,230,53,0.35)' },
  badBox: { backgroundColor: 'rgba(244,114,182,0.1)', borderColor: 'rgba(244,114,182,0.35)' },
  resultTitle: { fontSize: 12.5, fontWeight: '900', color: '#ffffff' },
  rowTitle: { fontSize: 12.5, fontWeight: '800', color: '#ffffff' },
  rowTitleLocal: { fontSize: 12.5, fontWeight: '800', color: '#ffffff' },
});
