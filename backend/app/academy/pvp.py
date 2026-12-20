"""Настоящая онлайн PvP-арена SaltTalk: WebSocket-комнаты, matchmaking и серверный матч."""

from __future__ import annotations

import asyncio
import json
import random
import re
import secrets
import string
import time
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect

from ..config import Settings
from ..salt import decode_salty, encode_salty
from .content import TERMS, TERMS_BY_ID
from .service import AcademyService

ROUNDS = 5
ROUND_SECONDS = 25.0
REVEAL_SECONDS = 1.2
DISCONNECT_GRACE_SECONDS = 15.0
AUTH_TIMEOUT_SECONDS = 5.0
RATE_LIMIT_MESSAGES = 25
RATE_LIMIT_WINDOW = 4.0
MAX_WS_MESSAGE_BYTES = 16384
MAX_AUTH_TICKET_BYTES = 512
MAX_ROOM_CODE_CHARS = 16
MAX_ANSWER_CHARS = 300
MAX_ANSWER_BYTES = 600
MAX_ROUND_INDEX = 100
ALLOWED_DIFFICULTIES = frozenset({"easy", "normal", "hard"})
POINTS_CORRECT = 100
POINTS_WRONG = 25
CODE_ALPHABET = string.ascii_uppercase + string.digits


def _entry(text: str, level: int, term_id: str | None = None) -> dict[str, Any]:
    return {"text": text, "level": level, "term_id": term_id}


PVP_POOL: list[dict[str, Any]] = [
    # Уровень 1 — базовые слова и смешные фразы, знакомые с онбординга
    _entry("компьютер", 1, "computer"), _entry("клавиатура", 1, "keyboard"),
    _entry("мышь", 1, "mouse"), _entry("экран", 1, "screen"),
    _entry("файл", 1, "file"), _entry("папка", 1, "folder"),
    _entry("программа", 1, "program"), _entry("браузер", 1, "browser"),
    _entry("интернет", 1, "internet"), _entry("терминал", 1, "terminal"),
    _entry("кот", 1), _entry("соль", 1), _entry("маска", 1),
    _entry("космический пельмень", 1), _entry("открой файл", 1),
    _entry("проверь экран", 1), _entry("мама мыла раму", 1),
    # Уровень 2 — Basic IT
    _entry("сервер", 2, "server"), _entry("клиент", 2, "client"),
    _entry("команда", 2, "command"), _entry("база данных", 2, "database"),
    _entry("операционная система", 2, "operating-system"),
    _entry("программный интерфейс", 2, "api"),
    _entry("серверная часть", 2, "backend"),
    _entry("клиентская часть", 2, "frontend"),
    _entry("оболочка", 2, "shell"),
    # Уровень 3 — Networking
    _entry("порт", 3, "port"), _entry("домен", 3, "dns"),
    _entry("пакет данных", 3, "packet"), _entry("протокол", 3, "protocol"),
    _entry("протокол управления передачей", 3, "tcp"),
    _entry("протокол передачи гипертекста", 3, "http"),
    _entry("виртуальная частная сеть", 3, "vpn"),
    _entry("контейнеризация", 3, "docker"),
    _entry("минимальная единица запуска приложений", 3, "pod"),
    _entry("прокси-сервер", 3, "proxy"),
    # Уровень 4 — Cybersecurity
    _entry("пароль", 4, "password"), _entry("аутентификация", 4, "authentication"),
    _entry("шифрование", 4, "encryption"), _entry("межсетевой экран", 4, "firewall"),
    _entry("фишинг", 4, "phishing"), _entry("токен", 4, "token"),
    _entry("вредоносное по", 4, "malware"), _entry("уязвимость", 4, "vulnerability"),
    _entry("хеш", 4, "hash"), _entry("авторизация", 4, "authorization"),
    _entry("программа-вымогатель", 4, "ransomware"),
    # Уровень 5 — Advanced Security
    _entry("эксплойт", 5, "exploit"), _entry("полезная нагрузка", 5, "payload"),
    _entry("уязвимость нулевого дня", 5, "zero-day"),
    _entry("перебор", 5, "brute-force"), _entry("бэкдор", 5, "backdoor"),
    _entry("межсайтовый скриптинг", 5, "xss"),
    _entry("повышение привилегий", 5, "privilege-escalation"),
]


def normalize_answer(value: str) -> str:
    text = value.strip().lower().replace("ё", "е")
    text = re.sub(r"[^\w\s]", " ", text, flags=re.UNICODE)
    return " ".join(text.split())


def build_tasks(profile_a: dict[str, Any], profile_b: dict[str, Any], difficulty: str) -> list[dict[str, str]]:
    difficulty_cap = {"easy": 2, "normal": 3, "hard": 5}.get(difficulty, 3)
    unlocked = min(int(profile_a["unlocked_level"]), int(profile_b["unlocked_level"]))
    cap = min(unlocked, difficulty_cap)
    shared_studied = set(profile_a["studied_terms"]) & set(profile_b["studied_terms"])
    allowed = [
        item
        for item in PVP_POOL
        if item["level"] <= cap
        and (item["level"] == 1 or (item["term_id"] is not None and item["term_id"] in shared_studied))
    ]
    if len(allowed) < ROUNDS:
        allowed = [item for item in PVP_POOL if item["level"] == 1]
    chosen = random.SystemRandom().sample(allowed, ROUNDS)
    return [
        {
            "plain": item["text"],
            "prompt": encode_salty(item["text"]),
            "answer": item["text"],
            "term_id": item["term_id"],
            "level": str(item["level"]),
        }
        for item in chosen
    ]


class _PayloadTooLarge(Exception):
    """Входящее WebSocket-сообщение превышает лимит в байтах."""


class _BinaryPayload(Exception):
    """Бинарные WebSocket-сообщения не поддерживаются."""


class _InvalidPayload(Exception):
    """Некорректный JSON или структура сообщения."""


class PvpManager:
    def __init__(
        self,
        service: AcademyService,
        *,
        max_message_bytes: int = MAX_WS_MESSAGE_BYTES,
        settings: Settings | None = None,
        limits: Any = None,
        clock: Any = time.time,
    ) -> None:
        self.service = service
        self._settings = settings or getattr(service, "_settings", None) or Settings()
        self._limits = limits
        self._clock = clock
        self._max_message_bytes = max(1, int(max_message_bytes))
        self._max_active_rooms = max(1, int(self._settings.pvp_max_active_rooms))
        self._max_total_connections = max(1, int(self._settings.pvp_max_total_connections))
        self._max_pending_connections = max(1, int(self._settings.pvp_max_pending_connections))
        self._waiting_room_ttl = max(0.001, float(self._settings.pvp_waiting_room_ttl_seconds))
        self._queue_ttl = max(0.001, float(self._settings.pvp_queue_ttl_seconds))
        self.waiting: dict[str, dict[str, Any]] = {}
        self.rooms: dict[str, dict[str, Any]] = {}
        self.client_room: dict[str, str] = {}
        self.connections: dict[str, WebSocket] = {}
        self._client_ips: dict[str, str] = {}
        self._open_ws: set[WebSocket] = set()
        self._pending_ws: set[WebSocket] = set()
        self.message_windows: dict[WebSocket, list[float]] = {}
        self.tasks: set[asyncio.Task[Any]] = set()
        self._cleanup_task: asyncio.Task[Any] | None = None

    async def _receive_json(self, ws: WebSocket) -> Any:
        message = await ws.receive()
        kind = message.get("type")
        if kind == "websocket.disconnect":
            raise WebSocketDisconnect(int(message.get("code", 1000)))
        if kind != "websocket.receive":
            raise WebSocketDisconnect(1000)
        raw_bytes = message.get("bytes")
        if raw_bytes is not None:
            if len(raw_bytes) > self._max_message_bytes:
                raise _PayloadTooLarge()
            raise _BinaryPayload()
        raw_text = message.get("text")
        if not isinstance(raw_text, str):
            raise _InvalidPayload()
        if len(raw_text.encode("utf-8")) > self._max_message_bytes:
            raise _PayloadTooLarge()
        try:
            return json.loads(raw_text)
        except (ValueError, json.JSONDecodeError) as exc:
            raise _InvalidPayload() from exc

    @staticmethod
    def _valid_auth_message(message: Any) -> bool:
        if not isinstance(message, dict):
            return False
        if set(message.keys()) != {"type", "ticket"}:
            return False
        if message.get("type") != "authenticate":
            return False
        ticket = message.get("ticket")
        if not isinstance(ticket, str) or not ticket:
            return False
        if len(ticket.encode("utf-8")) > MAX_AUTH_TICKET_BYTES:
            return False
        return True

    @staticmethod
    def _valid_game_message(message: Any) -> bool:
        if not isinstance(message, dict):
            return False
        kind = message.get("type")
        if not isinstance(kind, str) or not kind or len(kind) > 32:
            return False
        keys = set(message.keys())
        if kind in {"queue", "create_room"}:
            if not keys <= {"type", "difficulty"}:
                return False
            if "difficulty" in message:
                difficulty = message["difficulty"]
                if not isinstance(difficulty, str) or difficulty not in ALLOWED_DIFFICULTIES:
                    return False
            return True
        if kind in {"cancel_queue", "ping", "leave"}:
            return keys == {"type"}
        if kind == "join_room":
            if keys != {"type", "room_code"}:
                return False
            code = message.get("room_code")
            if not isinstance(code, str):
                return False
            stripped = code.strip()
            return (
                bool(stripped)
                and len(stripped) <= MAX_ROOM_CODE_CHARS
                and len(code.encode("utf-8")) <= MAX_ROOM_CODE_CHARS * 4
            )
        if kind == "submit_answer":
            if keys != {"type", "round_index", "answer"}:
                return False
            round_index = message.get("round_index")
            if (
                isinstance(round_index, bool)
                or not isinstance(round_index, int)
                or not 0 <= round_index <= MAX_ROUND_INDEX
            ):
                return False
            answer = message.get("answer")
            if not isinstance(answer, str) or not answer.strip():
                return False
            if len(answer) > MAX_ANSWER_CHARS:
                return False
            if len(answer.encode("utf-8")) > MAX_ANSWER_BYTES:
                return False
            return True
        # Неизвестный строковый тип безопасно обрабатывается в _handle_message.
        return True

    def _allow_message(self, ws: WebSocket) -> bool:
        now = time.time()
        window = [t for t in self.message_windows.get(ws, []) if now - t < RATE_LIMIT_WINDOW]
        if len(window) >= RATE_LIMIT_MESSAGES:
            self.message_windows[ws] = window
            return False
        window.append(now)
        self.message_windows[ws] = window
        return True

    async def _send(self, ws: WebSocket | None, payload: dict[str, Any]) -> None:
        if ws is None:
            return
        try:
            await ws.send_json(payload)
        except Exception:  # noqa: BLE001 - соединение могло закрыться
            pass

    async def _reject(self, ws: WebSocket, detail: str, code: int) -> None:
        await self._send(ws, {"type": "error", "detail": detail})
        try:
            await ws.close(code=code)
        except Exception:  # noqa: BLE001 - соединение уже закрыто клиентом
            pass

    async def handle_websocket(
        self,
        ws: WebSocket,
        client_id: str,
        client_ip: str | None = None,
    ) -> None:
        await ws.accept()
        ip_key = (client_ip or "unknown").strip()[:64] or "unknown"
        if self._limits is not None:
            try:
                decision = self._limits.consume_pvp_ws_connect(ip_key, now=self._clock())
            except Exception:  # noqa: BLE001
                decision = None
            if decision is not None and not decision.allowed:
                await self._reject(
                    ws,
                    "Слишком много попыток подключения к PvP. Попробуй позже.",
                    4429,
                )
                return
        if len(self._open_ws) >= self._max_total_connections:
            await self._reject(ws, "Сервер PvP временно перегружен. Попробуй позже.", 1013)
            return
        if len(self._pending_ws) >= self._max_pending_connections:
            await self._reject(
                ws,
                "Слишком много незавершённых подключений. Попробуй позже.",
                1013,
            )
            return
        self._open_ws.add(ws)
        self._pending_ws.add(ws)
        try:
            # До аутентификации недоступны ни данные комнаты, ни игровые действия.
            try:
                first = await asyncio.wait_for(
                    self._receive_json(ws), timeout=AUTH_TIMEOUT_SECONDS
                )
            except WebSocketDisconnect:
                return
            except _PayloadTooLarge:
                await self._reject(ws, "Слишком большое сообщение.", 1009)
                return
            except _BinaryPayload:
                await self._reject(ws, "Требуется текстовое JSON-сообщение.", 4401)
                return
            except _InvalidPayload:
                await self._reject(ws, "Некорректное сообщение.", 4401)
                return
            except Exception:  # noqa: BLE001
                await self._reject(ws, "Требуется аутентификация PvP.", 4401)
                return
            if not self._valid_auth_message(first):
                await self._reject(ws, "Требуется одноразовый ticket PvP.", 4401)
                return
            try:
                valid = self.service.consume_pvp_ticket(client_id, first["ticket"])
            except Exception:  # noqa: BLE001
                valid = False
            if not valid:
                await self._reject(ws, "Недействительный или просроченный ticket PvP.", 4401)
                return
            try:
                profile = self.service.get_pvp_profile(client_id)
            except Exception:  # noqa: BLE001
                await self._reject(ws, "Профиль недоступен.", 1011)
                return
            self._pending_ws.discard(ws)

            old_ws = self.connections.get(client_id)
            if old_ws is not None and old_ws is not ws:
                await self._send(old_ws, {"type": "error", "detail": "Открыто новое подключение."})
                try:
                    await old_ws.close(code=4001)
                except Exception:  # noqa: BLE001
                    pass
            self.connections[client_id] = ws
            self._client_ips[client_id] = ip_key
            await self._send(
                ws,
                {
                    "type": "hello",
                    "client_id": client_id,
                    "nickname": profile["nickname"],
                    "rating": profile["rating"],
                    "unlocked_level": profile["unlocked_level"],
                },
            )

            # Повторное подключение к активной комнате.
            room_code = self.client_room.get(client_id)
            room = self.rooms.get(room_code) if room_code else None
            if room is not None and room["status"] in {"waiting", "playing"}:
                player = room["players"].get(client_id)
                if player is not None:
                    player["ws"] = ws
                    player["connected"] = True
                    room["disconnect_deadlines"].pop(client_id, None)
                    if room["status"] == "playing":
                        other = self._other(room, client_id)
                        await self._send(room["players"][other]["ws"], {"type": "opponent_reconnected"})
                        await self._send(ws, self._state(room, client_id))
                    else:
                        await self._send(ws, {"type": "room_created", "room_code": room_code, "difficulty": room["difficulty"]})

            try:
                while True:
                    try:
                        message = await self._receive_json(ws)
                    except WebSocketDisconnect:
                        raise
                    except _PayloadTooLarge:
                        await self._reject(ws, "Слишком большое сообщение.", 1009)
                        break
                    except _BinaryPayload:
                        await self._send(
                            ws,
                            {
                                "type": "error",
                                "detail": "Поддерживаются только текстовые JSON-сообщения.",
                            },
                        )
                        continue
                    except _InvalidPayload:
                        await self._send(ws, {"type": "error", "detail": "Некорректное сообщение."})
                        continue
                    if not self._valid_game_message(message):
                        await self._send(ws, {"type": "error", "detail": "Некорректное сообщение."})
                        continue
                    if not self._allow_message(ws):
                        await self._send(ws, {"type": "error", "detail": "Слишком много сообщений. Подожди немного."})
                        continue
                    await self._handle_message(ws, client_id, message)
            except WebSocketDisconnect:
                pass
            except Exception:  # noqa: BLE001
                pass
        finally:
            self._pending_ws.discard(ws)
            self._open_ws.discard(ws)
            self.message_windows.pop(ws, None)
            if self.connections.get(client_id) is ws:
                self.connections.pop(client_id, None)
                self._client_ips.pop(client_id, None)
                await self._disconnect(client_id, ws)

    async def _handle_message(self, ws: WebSocket, client_id: str, message: dict[str, Any]) -> None:
        kind = message.get("type")
        if kind == "queue":
            difficulty = message.get("difficulty", "normal")
            if difficulty not in {"easy", "normal", "hard"}:
                difficulty = "normal"
            await self._queue_player(ws, client_id, difficulty)
        elif kind == "cancel_queue":
            self.waiting.pop(client_id, None)
            await self._send(ws, {"type": "queue_cancelled"})
        elif kind == "create_room":
            difficulty = message.get("difficulty", "normal")
            if difficulty not in {"easy", "normal", "hard"}:
                difficulty = "normal"
            await self._create_room(ws, client_id, difficulty)
        elif kind == "join_room":
            code = str(message.get("room_code", "")).strip().upper()
            await self._join_room(ws, client_id, code)
        elif kind == "submit_answer":
            await self._submit_answer(ws, client_id, message)
        elif kind == "ping":
            await self._send(ws, {"type": "pong"})
        elif kind == "leave":
            await self._handle_leave(client_id)
        else:
            await self._send(ws, {"type": "error", "detail": "Неизвестное событие."})

    async def _queue_player(self, ws: WebSocket, client_id: str, difficulty: str) -> None:
        existing_room_code = self.client_room.get(client_id)
        existing_room = self.rooms.get(existing_room_code) if existing_room_code else None
        if existing_room is not None and existing_room["status"] == "playing":
            await self._send(ws, {"type": "error", "detail": "Ты уже в активном матче."})
            return
        if existing_room is not None and existing_room["status"] == "waiting":
            await self._send(ws, {"type": "error", "detail": "Сначала отмени созданную комнату."})
            return
        self.waiting.pop(client_id, None)
        try:
            profile = self.service.get_pvp_profile(client_id)
        except Exception:  # noqa: BLE001
            await self._send(ws, {"type": "error", "detail": "Профиль недоступен."})
            return
        now = float(self._clock())
        candidate_id = None
        for other_id, item in list(self.waiting.items()):
            if other_id == client_id or item["difficulty"] != difficulty:
                continue
            waited = now - item["since"]
            rating_gap = abs(int(item["rating"]) - int(profile["rating"]))
            level_gap = abs(int(item["unlocked_level"]) - int(profile["unlocked_level"]))
            if rating_gap <= 250 + int(waited * 15) and level_gap <= 1:
                candidate_id = other_id
                break
        if candidate_id is None:
            self.waiting[client_id] = {
                "ws": ws,
                "difficulty": difficulty,
                "rating": profile["rating"],
                "unlocked_level": profile["unlocked_level"],
                "profile": profile,
                "since": now,
                "client_id": client_id,
            }
            await self._send(
                ws,
                {"type": "queue_waiting", "difficulty": difficulty, "your_rating": profile["rating"]},
            )
            return
        opponent = self.waiting.pop(candidate_id)
        await self._start_match(opponent, {
            "ws": ws, "difficulty": difficulty, "rating": profile["rating"],
            "unlocked_level": profile["unlocked_level"], "profile": profile,
            "since": now, "client_id": client_id,
        })

    def _generate_code(self) -> str:
        while True:
            code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(6))
            if code not in self.rooms:
                return code

    async def _create_room(self, ws: WebSocket, client_id: str, difficulty: str) -> None:
        active_code = self.client_room.get(client_id)
        active = self.rooms.get(active_code) if active_code else None
        if active is not None and active["status"] == "playing":
            await self._send(ws, {"type": "error", "detail": "Ты уже в активном матче."})
            return
        if self._limits is not None:
            ip_key = self._client_ips.get(client_id)
            try:
                decision = self._limits.consume_pvp_room_create(
                    client_id, ip_key, now=self._clock()
                )
            except Exception:  # noqa: BLE001
                decision = None
            if decision is not None and not decision.allowed:
                await self._send(
                    ws,
                    {
                        "type": "error",
                        "detail": "Слишком часто создаёшь комнаты. Попробуй позже.",
                    },
                )
                return
        self.waiting.pop(client_id, None)
        if active is not None and active["status"] == "waiting":
            self.rooms.pop(active["code"], None)
            self.client_room.pop(client_id, None)
        if len(self.rooms) >= self._max_active_rooms:
            await self._send(
                ws,
                {
                    "type": "error",
                    "detail": "Достигнут лимит активных PvP-комнат. Попробуй позже.",
                },
            )
            return
        try:
            profile = self.service.get_pvp_profile(client_id)
        except Exception:  # noqa: BLE001
            await self._send(ws, {"type": "error", "detail": "Профиль недоступен."})
            return
        code = self._generate_code()
        room = {
            "code": code,
            "difficulty": difficulty,
            "status": "waiting",
            "players": {
                client_id: {
                    "ws": ws,
                    "profile": profile,
                    "connected": True,
                    "score": 0,
                    "correct": 0,
                    "wrong": 0,
                    "streak": 0,
                    "max_streak": 0,
                    "total_time": 0.0,
                }
            },
            "order": [client_id],
            "tasks": [],
            "round_index": 0,
            "answers": {},
            "deadline": 0.0,
            "round_started": 0.0,
            "last_round": None,
            "disconnect_deadlines": {},
            "created": float(self._clock()),
            "ticker": None,
        }
        self.rooms[code] = room
        self.client_room[client_id] = code
        await self._send(ws, {"type": "room_created", "room_code": code, "difficulty": difficulty})

    async def _join_room(self, ws: WebSocket, client_id: str, code: str) -> None:
        room = self.rooms.get(code)
        if room is None:
            await self._send(ws, {"type": "error", "detail": "Комната не найдена."})
            return
        if room["status"] != "waiting":
            await self._send(ws, {"type": "error", "detail": "Матч в этой комнате уже начался."})
            return
        if client_id in room["players"]:
            await self._send(ws, {"type": "error", "detail": "Ты уже в этой комнате."})
            return
        if len(room["players"]) >= 2:
            await self._send(ws, {"type": "error", "detail": "Комната уже заполнена."})
            return
        try:
            profile = self.service.get_pvp_profile(client_id)
        except Exception:  # noqa: BLE001
            await self._send(ws, {"type": "error", "detail": "Профиль недоступен."})
            return
        self.waiting.pop(client_id, None)
        room["players"][client_id] = {
            "ws": ws,
            "profile": profile,
            "connected": True,
            "score": 0,
            "correct": 0,
            "wrong": 0,
            "streak": 0,
            "max_streak": 0,
            "total_time": 0.0,
        }
        room["order"].append(client_id)
        self.client_room[client_id] = code
        await self._start_room_match(room)

    async def _start_match(self, entry_a: dict[str, Any], entry_b: dict[str, Any]) -> None:
        code = self._generate_code()
        room = {
            "code": code,
            "difficulty": entry_a["difficulty"],
            "status": "waiting",
            "players": {},
            "order": [entry_a["client_id"], entry_b["client_id"]],
            "tasks": [],
            "round_index": 0,
            "answers": {},
            "deadline": 0.0,
            "round_started": 0.0,
            "last_round": None,
            "disconnect_deadlines": {},
            "created": float(self._clock()),
            "ticker": None,
        }
        for entry in (entry_a, entry_b):
            cid = entry["client_id"]
            room["players"][cid] = {
                "ws": entry["ws"],
                "profile": entry["profile"],
                "connected": True,
                "score": 0,
                "correct": 0,
                "wrong": 0,
                "streak": 0,
                "max_streak": 0,
                "total_time": 0.0,
            }
            self.client_room[cid] = code
        self.rooms[code] = room
        await self._start_room_match(room)

    async def _start_room_match(self, room: dict[str, Any]) -> None:
        a_id, b_id = room["order"]
        profile_a = room["players"][a_id]["profile"]
        profile_b = room["players"][b_id]["profile"]
        room["tasks"] = build_tasks(profile_a, profile_b, room["difficulty"])
        room["status"] = "playing"
        room["round_index"] = 0
        room["answers"] = {}
        room["deadline"] = time.time() + ROUND_SECONDS
        room["round_started"] = time.time()
        room["last_round"] = None
        for pid in room["order"]:
            other = self._other(room, pid)
            await self._send(
                room["players"][pid]["ws"],
                {
                    "type": "match_found",
                    "room_code": room["code"],
                    "difficulty": room["difficulty"],
                    "rounds": len(room["tasks"]),
                    "opponent": {
                        "nickname": room["players"][other]["profile"]["nickname"],
                        "rating": room["players"][other]["profile"]["rating"],
                        "level": room["players"][other]["profile"]["unlocked_level"],
                    },
                },
            )
        await self._broadcast_state(room)
        task = asyncio.create_task(self._room_loop(room))
        room["ticker"] = task
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    def _other(self, room: dict[str, Any], client_id: str) -> str:
        return room["order"][1] if room["order"][0] == client_id else room["order"][0]

    def _state(self, room: dict[str, Any], client_id: str) -> dict[str, Any]:
        other = self._other(room, client_id)
        me = room["players"][client_id]
        opp = room["players"][other]
        task = room["tasks"][room["round_index"]] if room["tasks"] and room["round_index"] < len(room["tasks"]) else None
        my_answer = room["answers"].get(client_id)
        last_round = None
        if isinstance(room.get("last_round"), dict):
            raw = room["last_round"]
            last_round = {
                "round_index": raw.get("round_index"),
                "correct_answer": raw.get("correct_answer"),
                "explanation": raw.get("explanation"),
                "you": raw.get(client_id),
                "opponent": raw.get(other),
            }
        return {
            "type": "match_state",
            "room_code": room["code"],
            "status": room["status"],
            "round_index": room["round_index"],
            "total_rounds": len(room["tasks"]),
            "prompt": task["prompt"] if task is not None and room["status"] == "playing" else None,
            # Unix-секунды; клиент обязан переводить в миллисекунды через общий helper.
            "deadline_ts": room["deadline"] if room["status"] == "playing" else None,
            "server_now": time.time(),
            "duration_ms": int(ROUND_SECONDS * 1000),
            "scores": {"you": me["score"], "opponent": opp["score"]},
            "correct": {"you": me["correct"], "opponent": opp["correct"]},
            "answered": {
                "you": my_answer is not None,
                "opponent": other in room["answers"],
            },
            "your_answer": my_answer.get("answer") if isinstance(my_answer, dict) else None,
            "opponent": {
                "nickname": opp["profile"]["nickname"],
                "rating": opp["profile"]["rating"],
                "connected": bool(opp["connected"]),
            },
            "last_round": last_round,
        }

    async def _broadcast_state(self, room: dict[str, Any]) -> None:
        for pid in room["order"]:
            player = room["players"][pid]
            if player["connected"]:
                await self._send(player["ws"], self._state(room, pid))

    async def _submit_answer(self, ws: WebSocket, client_id: str, message: dict[str, Any]) -> None:
        code = self.client_room.get(client_id)
        room = self.rooms.get(code) if code else None
        if room is None or room["status"] != "playing" or client_id not in room["players"]:
            await self._send(ws, {"type": "error", "detail": "Ты не в активном матче."})
            return
        if room["players"][client_id]["ws"] is not ws:
            await self._send(ws, {"type": "error", "detail": "Подключение не принадлежит игроку."})
            return
        if client_id in room["answers"]:
            await self._send(ws, {"type": "error", "detail": "Ответ на этот раунд уже отправлен."})
            return
        try:
            round_index = int(message.get("round_index"))
        except (TypeError, ValueError):
            round_index = -1
        if round_index != room["round_index"]:
            await self._send(ws, {"type": "error", "detail": "Ответ относится к другому раунду."})
            return
        answer_raw = message.get("answer")
        if (
            not isinstance(answer_raw, str)
            or not answer_raw.strip()
            or len(answer_raw) > MAX_ANSWER_CHARS
            or len(answer_raw.encode("utf-8")) > MAX_ANSWER_BYTES
        ):
            await self._send(ws, {"type": "error", "detail": "Некорректный ответ."})
            return
        now = time.time()
        if now > room["deadline"]:
            await self._send(ws, {"type": "error", "detail": "Время раунда истекло."})
            return
        task = room["tasks"][room["round_index"]]
        correct = normalize_answer(answer_raw) == normalize_answer(task["answer"])
        player = room["players"][client_id]
        if correct:
            points = POINTS_CORRECT
            player["score"] += points
            player["correct"] += 1
            player["streak"] += 1
            player["max_streak"] = max(player["max_streak"], player["streak"])
        else:
            points = -min(POINTS_WRONG, player["score"])
            player["score"] = max(0, player["score"] - POINTS_WRONG)
            player["wrong"] += 1
            player["streak"] = 0
        elapsed = max(0.0, now - room["round_started"])
        player["total_time"] += elapsed
        room["answers"][client_id] = {
            "answer": answer_raw[:200],
            "correct": correct,
            "points": points,
            "elapsed": elapsed,
            "timed_out": False,
        }
        await self._send(
            ws,
            {"type": "answer_accepted", "round_index": room["round_index"], "received": True},
        )
        await self._broadcast_state(room)

    async def _room_loop(self, room: dict[str, Any]) -> None:
        try:
            while room["status"] == "playing":
                now = time.time()
                if now >= room["deadline"]:
                    for pid in room["order"]:
                        if pid not in room["answers"]:
                            player = room["players"][pid]
                            player["score"] = max(0, player["score"] - POINTS_WRONG)
                            player["wrong"] += 1
                            player["streak"] = 0
                            player["total_time"] += ROUND_SECONDS
                            room["answers"][pid] = {
                                "answer": None,
                                "correct": False,
                                "points": -POINTS_WRONG,
                                "elapsed": ROUND_SECONDS,
                                "timed_out": True,
                            }
                if len(room["answers"]) >= 2:
                    task = room["tasks"][room["round_index"]]
                    details: dict[str, Any] = {
                        "round_index": room["round_index"],
                        "correct_answer": task["answer"],
                        "explanation": (
                            "В солёном языке после каждой гласной добавляется буква «с», "
                            "а затем повторяется эта же гласная."
                        ),
                    }
                    for pid in room["order"]:
                        entry = room["answers"].get(pid, {})
                        details[pid] = {
                            "correct": bool(entry.get("correct")),
                            "points": int(entry.get("points", 0)),
                            "answer": entry.get("answer"),
                            "timed_out": bool(entry.get("timed_out")),
                        }
                    room["last_round"] = details
                    await self._broadcast_state(room)
                    await asyncio.sleep(REVEAL_SECONDS)
                    if room["status"] != "playing":
                        break
                    if room["round_index"] + 1 >= len(room["tasks"]):
                        await self._finish(room)
                        break
                    room["round_index"] += 1
                    room["answers"] = {}
                    room["last_round"] = None
                    room["round_started"] = time.time()
                    room["deadline"] = time.time() + ROUND_SECONDS
                    await self._broadcast_state(room)
                    continue
                forfeit_id = None
                for pid, disconnect_deadline in list(room["disconnect_deadlines"].items()):
                    if time.time() >= disconnect_deadline:
                        forfeit_id = pid
                        break
                if forfeit_id is not None:
                    await self._finish(room, forfeit_id=forfeit_id)
                    break
                await asyncio.sleep(0.1)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            await self._finish(room)

    async def _finish(self, room: dict[str, Any], forfeit_id: str | None = None) -> None:
        if room["status"] == "finished":
            return
        room["status"] = "finished"
        a_id, b_id = room["order"]
        pa = room["players"][a_id]
        pb = room["players"][b_id]
        if forfeit_id is not None:
            winner = b_id if forfeit_id == a_id else a_id
            tiebreak = "forfeit"
        elif pa["score"] != pb["score"]:
            winner = a_id if pa["score"] > pb["score"] else b_id
            tiebreak = "score"
        elif pa["correct"] != pb["correct"]:
            winner = a_id if pa["correct"] > pb["correct"] else b_id
            tiebreak = "correct"
        elif pa["total_time"] != pb["total_time"]:
            winner = a_id if pa["total_time"] < pb["total_time"] else b_id
            tiebreak = "time"
        else:
            winner = "draw"
            tiebreak = "draw"
        match_id = f"pvp-{room['code']}-{int(room['created'] * 1000)}"
        for pid in (a_id, b_id):
            other = self._other(room, pid)
            player = room["players"][pid]
            opponent = room["players"][other]
            won = winner == pid
            draw = winner == "draw"
            try:
                reward = self.service.record_pvp_result(
                    pid,
                    match_id=match_id,
                    room_code=room["code"],
                    opponent_id=other,
                    opponent_nickname=opponent["profile"]["nickname"],
                    difficulty=room["difficulty"],
                    score=player["score"],
                    opponent_score=opponent["score"],
                    correct=player["correct"],
                    wrong=player["wrong"],
                    max_streak=player["max_streak"],
                    won=won,
                    draw=draw,
                )
            except Exception:  # noqa: BLE001
                reward = {"xp_awarded": 0, "cards_unlocked": [], "duplicate_cards": [], "new_achievements": []}
            await self._send(
                player["ws"] if player["connected"] else None,
                {
                    "type": "match_finished",
                    "room_code": room["code"],
                    "match_id": match_id,
                    "winner": "you" if won else "draw" if draw else "opponent",
                    "tiebreak": tiebreak,
                    "forfeit": forfeit_id == pid,
                    "your_score": player["score"],
                    "opponent_score": opponent["score"],
                    "correct": player["correct"],
                    "wrong": player["wrong"],
                    "max_streak": player["max_streak"],
                    "opponent": {
                        "nickname": opponent["profile"]["nickname"],
                        "score": opponent["score"],
                        "correct": opponent["correct"],
                    },
                    "rewards": {
                        "xp_awarded": int(reward.get("xp_awarded", 0)),
                        "cards_unlocked": reward.get("cards_unlocked", []),
                        "duplicate_cards": reward.get("duplicate_cards", []),
                        "rating_before": reward.get("rating_before"),
                        "rating_after": reward.get("rating_after"),
                        "new_achievements": reward.get("new_achievements", []),
                        "achievement_xp": reward.get("achievement_xp", 0),
                        "duplicate": reward.get("duplicate", False),
                    },
                },
            )
            if self.client_room.get(pid) == room["code"]:
                self.client_room.pop(pid, None)
        self.rooms.pop(room["code"], None)

    async def _handle_leave(self, client_id: str) -> None:
        self.waiting.pop(client_id, None)
        code = self.client_room.get(client_id)
        room = self.rooms.get(code) if code else None
        if room is None:
            return
        if room["status"] == "waiting":
            self.rooms.pop(room["code"], None)
            self.client_room.pop(client_id, None)
            return
        if room["status"] == "playing":
            await self._finish(room, forfeit_id=client_id)

    async def _disconnect(self, client_id: str, ws: WebSocket) -> None:
        if client_id in self.waiting and self.waiting[client_id]["ws"] is ws:
            self.waiting.pop(client_id, None)
        code = self.client_room.get(client_id)
        room = self.rooms.get(code) if code else None
        if room is None:
            return
        player = room["players"].get(client_id)
        if player is None or player["ws"] is not ws:
            return
        if room["status"] == "waiting":
            self.rooms.pop(room["code"], None)
            self.client_room.pop(client_id, None)
            return
        if room["status"] == "playing":
            player["connected"] = False
            player["ws"] = None
            room["disconnect_deadlines"][client_id] = time.time() + DISCONNECT_GRACE_SECONDS
            other = self._other(room, client_id)
            await self._send(
                room["players"][other]["ws"],
                {
                    "type": "opponent_disconnected",
                    "grace_seconds": int(DISCONNECT_GRACE_SECONDS),
                },
            )

    async def cleanup_stale_rooms(self, now: float | None = None) -> dict[str, int]:
        """Удаляет заброшенные комнаты/очередь и просроченные PvP tickets."""
        current = float(self._clock() if now is None else now)
        rooms_removed = 0
        queue_removed = 0
        for code, room in list(self.rooms.items()):
            if room.get("status") != "waiting":
                continue
            if current - float(room.get("created", current)) < self._waiting_room_ttl:
                continue
            self.rooms.pop(code, None)
            rooms_removed += 1
            for pid in list(room.get("players", {})):
                if self.client_room.get(pid) == code:
                    self.client_room.pop(pid, None)
                player = room["players"].get(pid)
                if player is not None:
                    await self._send(
                        player.get("ws"),
                        {"type": "error", "detail": "Комната закрыта по таймауту ожидания."},
                    )
                    await self._send(player.get("ws"), {"type": "queue_cancelled"})
        for pid, item in list(self.waiting.items()):
            if current - float(item.get("since", current)) < self._queue_ttl:
                continue
            self.waiting.pop(pid, None)
            queue_removed += 1
            await self._send(
                item.get("ws"),
                {"type": "error", "detail": "Поиск соперника остановлен по таймауту."},
            )
            await self._send(item.get("ws"), {"type": "queue_cancelled"})
        tickets_removed = 0
        cleanup_tickets = getattr(self.service, "cleanup_expired_pvp_tickets", None)
        if callable(cleanup_tickets):
            try:
                tickets_removed = int(cleanup_tickets(now=current))
            except Exception:  # noqa: BLE001
                tickets_removed = 0
        return {
            "rooms": rooms_removed,
            "queue": queue_removed,
            "tickets": tickets_removed,
        }

    async def _cleanup_loop(self) -> None:
        interval = max(
            1.0,
            min(30.0, self._waiting_room_ttl / 2.0, self._queue_ttl / 2.0),
        )
        try:
            while True:
                # asyncio.Event.wait с таймаутом не зависит от monkeypatch asyncio.sleep в тестах.
                try:
                    await asyncio.wait_for(asyncio.Event().wait(), timeout=interval)
                except asyncio.TimeoutError:
                    pass
                try:
                    await self.cleanup_stale_rooms()
                except asyncio.CancelledError:
                    raise
                except Exception:  # noqa: BLE001
                    pass
        except asyncio.CancelledError:
            return

    def start(self) -> None:
        if self._cleanup_task is None or self._cleanup_task.done():
            self._cleanup_task = asyncio.create_task(self._cleanup_loop())
            self.tasks.add(self._cleanup_task)
            self._cleanup_task.add_done_callback(self.tasks.discard)

    async def shutdown(self) -> None:
        cleanup_task = self._cleanup_task
        self._cleanup_task = None
        if isinstance(cleanup_task, asyncio.Task):
            cleanup_task.cancel()
            await asyncio.gather(cleanup_task, return_exceptions=True)
        for room in list(self.rooms.values()):
            ticker = room.get("ticker")
            if isinstance(ticker, asyncio.Task):
                ticker.cancel()
        self.rooms.clear()
        self.waiting.clear()
        self.client_room.clear()
        self.connections.clear()
        self._client_ips.clear()
        self._open_ws.clear()
        self._pending_ws.clear()
