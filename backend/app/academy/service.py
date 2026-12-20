"""Сервис SaltTalk: Secret Network Academy с хранением прогресса в SQLite."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Callable

from ..config import Settings
from ..storage import Database, StorageError
from .content import (
    ACHIEVEMENTS,
    ONBOARDING_TRAINING,
    CATEGORIES,
    DIFFICULTIES,
    LESSONS_BY_ID,
    LEVEL_CHECKS_BY_LEVEL,
    LEARNING_LEVELS,
    MISSIONS,
    MISSIONS_BY_ID,
    MODULES,
    RANKS,
    TERMS,
    TERMS_BY_ID,
    XP_REWARDS,
    public_content,
)
from .options import OPTION_SHUFFLE_SEED, correct_option_id_for, resolve_option_id

CARD_STATUSES = {"learning", "mastered"}


class AcademyNotFoundError(LookupError):
    """Запрошенный термин или урок не найден."""


class AcademyValidationError(ValueError):
    """Некорректные входные данные академии."""


class AcademyLockedError(PermissionError):
    """Материал ещё закрыт: сначала открой базовый уровень или пройди тест."""


class AcademyConflictError(ValueError):
    """Конфликт состояния игрового объекта (раунд/матч уже завершён и т.п.)."""


class AcademyQuotaExceededError(RuntimeError):
    """Исчерпан общий лимит количества профилей/ресурсов демонстрации."""


def _iso(timestamp: float | None) -> str | None:
    if timestamp is None:
        return None
    return datetime.fromtimestamp(timestamp, tz=timezone.utc).isoformat()


class AcademyService:
    def __init__(
        self,
        database: Database,
        settings: Settings | None = None,
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._db = database
        self._settings = settings or Settings()
        self._clock = clock

    def get_content(self, *, shuffle_seed: str = OPTION_SHUFFLE_SEED) -> dict[str, Any]:
        return public_content(shuffle_seed)

    @staticmethod
    def _utc_day(now: float) -> str:
        return datetime.fromtimestamp(now, tz=timezone.utc).strftime("%Y-%m-%d")

    def _daily_bonus_limit(self) -> int:
        return max(0, int(self._settings.academy_daily_repeat_xp_limit))

    def _daily_repeat_bonus_state(
        self,
        connection: sqlite3.Connection,
        client_id: str,
        now: float,
    ) -> tuple[int, int, int]:
        limit = self._daily_bonus_limit()
        day = self._utc_day(now)
        row = connection.execute(
            """
            SELECT xp_awarded FROM academy_daily_rewards
            WHERE client_id = ? AND day = ? AND reward_type = 'card_repeat'
            """,
            (client_id, day),
        ).fetchone()
        earned = int(row["xp_awarded"]) if row is not None else 0
        return limit, earned, max(0, limit - earned)

    def _ensure_profile(self, connection: sqlite3.Connection, client_id: str, now: float) -> sqlite3.Row:
        connection.execute(
            """
            INSERT OR IGNORE INTO academy_profiles (client_id, nickname, xp, created_at, updated_at)
            VALUES (?, '1337', 0, ?, ?)
            """,
            (client_id, now, now),
        )
        row = connection.execute(
            "SELECT * FROM academy_profiles WHERE client_id = ?", (client_id,)
        ).fetchone()
        if row is None:
            raise StorageError()
        return row

    def _stats(
        self,
        connection: sqlite3.Connection,
        client_id: str,
    ) -> tuple[dict[str, int], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
        cards_rows = connection.execute(
            """
            SELECT term_id, status, unlocked_at, updated_at, review_count, mastered_at
            FROM academy_cards WHERE client_id = ?
            ORDER BY unlocked_at ASC
            """,
            (client_id,),
        ).fetchall()
        cards: list[dict[str, Any]] = []
        for row in cards_rows:
            term = TERMS_BY_ID.get(row["term_id"])
            if term is None:
                continue
            cards.append(
                {
                    "term_id": row["term_id"],
                    "status": row["status"],
                    "unlocked_at": _iso(row["unlocked_at"]),
                    "updated_at": _iso(row["updated_at"]),
                    "review_count": int(row["review_count"]),
                    "mastered_at": _iso(row["mastered_at"]),
                    "category": term["category"],
                }
            )
        lesson_rows = connection.execute(
            """
            SELECT item_id, score, completed_at FROM academy_progress
            WHERE client_id = ? AND item_type = 'lesson' AND completed = 1
            ORDER BY completed_at ASC
            """,
            (client_id,),
        ).fetchall()
        lessons = [
            {
                "lesson_id": row["item_id"],
                "score": row["score"],
                "completed_at": _iso(row["completed_at"]),
            }
            for row in lesson_rows
        ]
        ach_rows = connection.execute(
            "SELECT achievement_id, unlocked_at FROM academy_achievements WHERE client_id = ?",
            (client_id,),
        ).fetchall()
        unlocked = {row["achievement_id"]: _iso(row["unlocked_at"]) for row in ach_rows}
        achievements = [
            {
                "id": item["id"],
                "title": item["title"],
                "description": item["description"],
                "xp_reward": item["xp_reward"],
                "unlocked": item["id"] in unlocked,
                "unlocked_at": unlocked.get(item["id"]),
            }
            for item in ACHIEVEMENTS
        ]
        categories = {TERMS_BY_ID[card["term_id"]]["category"] for card in cards}
        mission_row = connection.execute(
            """
            SELECT COUNT(*) AS count FROM academy_progress
            WHERE client_id = ? AND item_type = 'mission' AND completed = 1
            """,
            (client_id,),
        ).fetchone()
        arena_row = connection.execute(
            """
            SELECT COUNT(*) AS matches,
                   COALESCE(SUM(won), 0) AS wins,
                   COALESCE(MAX(score), 0) AS best_score,
                   COALESCE(MAX(max_streak), 0) AS best_streak
            FROM academy_arena_matches WHERE client_id = ?
            """,
            (client_id,),
        ).fetchone()
        arena_matches = int(arena_row["matches"]) if arena_row is not None else 0
        arena_wins = int(arena_row["wins"]) if arena_row is not None else 0
        profile_row = connection.execute(
            "SELECT onboarding_completed, pvp_rating FROM academy_profiles WHERE client_id = ?",
            (client_id,),
        ).fetchone()
        pvp_row = connection.execute(
            """
            SELECT COUNT(*) AS matches, COALESCE(SUM(won), 0) AS wins,
                   COALESCE(SUM(draw), 0) AS draws
            FROM academy_pvp_matches WHERE client_id = ?
            """,
            (client_id,),
        ).fetchone()
        pvp_matches = int(pvp_row["matches"]) if pvp_row is not None else 0
        pvp_wins = int(pvp_row["wins"]) if pvp_row is not None else 0
        pvp_draws = int(pvp_row["draws"]) if pvp_row is not None else 0
        stats = {
            "cards_unlocked": len(cards),
            "cards_learning": sum(1 for card in cards if card["status"] == "learning"),
            "cards_mastered": sum(1 for card in cards if card["status"] == "mastered"),
            "lessons_completed": len(lessons),
            "missions_completed": int(mission_row["count"]) if mission_row is not None else 0,
            "categories_unlocked": len(categories),
            "achievements": len(ach_rows),
            "reviews": sum(card["review_count"] for card in cards),
            "arena_matches": arena_matches,
            "arena_wins": arena_wins,
            "arena_losses": max(0, arena_matches - arena_wins),
            "arena_best_score": int(arena_row["best_score"]) if arena_row is not None else 0,
            "arena_best_streak": int(arena_row["best_streak"]) if arena_row is not None else 0,
            "onboarding_completed": int(profile_row["onboarding_completed"]) if profile_row is not None else 0,
            "pvp_matches": pvp_matches,
            "pvp_wins": pvp_wins,
            "pvp_draws": pvp_draws,
            "pvp_losses": max(0, pvp_matches - pvp_wins - pvp_draws),
        }
        return stats, cards, lessons, achievements

    def _rank_for(self, stats: dict[str, int]) -> tuple[dict[str, Any], dict[str, Any] | None]:
        rank_index = 0
        for index, rank in enumerate(RANKS):
            requirements = rank["requirements"]
            if all(stats.get(key, 0) >= target for key, target in requirements.items()):
                rank_index = index
            else:
                break
        current = RANKS[rank_index]
        next_rank = RANKS[rank_index + 1] if rank_index + 1 < len(RANKS) else None
        return (
            {
                "id": current["id"],
                "title": current["title"],
                "description": current["description"],
                "index": rank_index,
            },
            self._next_rank_view(next_rank, stats),
        )

    def _next_rank_view(self, rank: dict[str, Any] | None, stats: dict[str, int]) -> dict[str, Any] | None:
        if rank is None:
            return None
        requirements = [
            {
                "key": key,
                "current": stats.get(key, 0),
                "target": target,
                "met": stats.get(key, 0) >= target,
            }
            for key, target in rank["requirements"].items()
        ]
        return {
            "id": rank["id"],
            "title": rank["title"],
            "description": rank["description"],
            "requirements": requirements,
        }

    def _history(self, connection: sqlite3.Connection, client_id: str) -> list[dict[str, Any]]:
        rows = connection.execute(
            """
            SELECT id, kind, title, xp_delta, details_json, created_at
            FROM academy_history WHERE client_id = ?
            ORDER BY created_at DESC, rowid DESC LIMIT 40
            """,
            (client_id,),
        ).fetchall()
        result = []
        for row in rows:
            details = None
            if row["details_json"]:
                try:
                    details = json.loads(row["details_json"])
                except (TypeError, ValueError):
                    details = None
            result.append(
                {
                    "id": row["id"],
                    "kind": row["kind"],
                    "title": row["title"],
                    "xp_delta": int(row["xp_delta"]),
                    "details": details,
                    "created_at": _iso(row["created_at"]),
                }
            )
        return result

    def _add_history(
        self,
        connection: sqlite3.Connection,
        client_id: str,
        kind: str,
        title: str,
        xp_delta: int,
        now: float,
        details: dict[str, Any] | None = None,
    ) -> None:
        connection.execute(
            """
            INSERT INTO academy_history (id, client_id, kind, title, xp_delta, details_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                uuid.uuid4().hex,
                client_id,
                kind,
                title,
                xp_delta,
                json.dumps(details, ensure_ascii=False) if details else None,
                now,
            ),
        )

    def _snapshot(self, connection: sqlite3.Connection, client_id: str, now: float) -> dict[str, Any]:
        row = self._ensure_profile(connection, client_id, now)
        stats, cards, lessons, achievements = self._stats(connection, client_id)
        rank, next_rank = self._rank_for(stats)
        mission_rows = connection.execute(
            """
            SELECT item_id, score, completed_at FROM academy_progress
            WHERE client_id = ? AND item_type = 'mission' AND completed = 1
            ORDER BY completed_at ASC
            """,
            (client_id,),
        ).fetchall()
        missions = [
            {
                "mission_id": item["item_id"],
                "score": item["score"],
                "completed_at": _iso(item["completed_at"]),
            }
            for item in mission_rows
        ]
        arena = self._arena_summary(connection, client_id)
        pvp_recent_rows = connection.execute(
            """
            SELECT match_id, room_code, opponent_nickname, difficulty, score, opponent_score,
                   won, draw, xp_awarded, rating_before, rating_after, played_at
            FROM academy_pvp_matches WHERE client_id = ?
            ORDER BY played_at DESC, rowid DESC LIMIT 10
            """,
            (client_id,),
        ).fetchall()
        pvp_recent = [
            {
                "match_id": item["match_id"],
                "room_code": item["room_code"],
                "opponent_nickname": item["opponent_nickname"],
                "difficulty": item["difficulty"],
                "score": int(item["score"]),
                "opponent_score": int(item["opponent_score"]),
                "won": bool(item["won"]),
                "draw": bool(item["draw"]),
                "xp_awarded": int(item["xp_awarded"]),
                "rating_before": int(item["rating_before"]),
                "rating_after": int(item["rating_after"]),
                "played_at": _iso(item["played_at"]),
            }
            for item in pvp_recent_rows
        ]
        pvp = {
            "rating": int(row["pvp_rating"]),
            "matches": int(stats["pvp_matches"]),
            "wins": int(stats["pvp_wins"]),
            "losses": int(stats["pvp_losses"]),
            "draws": int(stats["pvp_draws"]),
            "recent": pvp_recent,
        }
        daily_limit_and_earned = self._daily_repeat_bonus_state(
            connection, client_id, now
        )
        return {
            "client_id": client_id,
            "nickname": row["nickname"],
            "xp": int(row["xp"]),
            "unlocked_level": int(row["unlocked_level"]),
            "pvp": pvp,
            "onboarding": {
                "status": str(row["onboarding_status"]),
                "completed": row["onboarding_status"] == "completed",
                "skipped": row["onboarding_status"] == "skipped",
                "step": int(row["onboarding_step"]),
                "training_passed": bool(row["onboarding_training_passed"]),
                "trial_completed": bool(row["onboarding_trial_completed"]),
            },
            "daily_bonus": {
                "repeat_xp_limit": self._daily_bonus_limit(),
                "repeat_xp_earned_today": daily_limit_and_earned[1],
                "repeat_xp_remaining": daily_limit_and_earned[2],
            },
            "rank": rank,
            "next_rank": next_rank,
            "stats": stats,
            "cards": cards,
            "lessons": lessons,
            "missions": missions,
            "arena": arena,
            "achievements": achievements,
            "history": self._history(connection, client_id),
        }

    def _arena_summary(self, connection: sqlite3.Connection, client_id: str) -> dict[str, Any]:
        rows = connection.execute(
            """
            SELECT match_id, mode, difficulty, score, bot_score, correct, wrong,
                   max_streak, won, xp_awarded, cards_unlocked_json, duplicate_cards_json,
                   played_at
            FROM academy_arena_matches WHERE client_id = ?
            ORDER BY played_at DESC, rowid DESC LIMIT 20
            """,
            (client_id,),
        ).fetchall()
        recent = []
        for row in rows:
            try:
                unlocked = json.loads(row["cards_unlocked_json"])
            except (TypeError, ValueError):
                unlocked = []
            try:
                duplicates = json.loads(row["duplicate_cards_json"])
            except (TypeError, ValueError):
                duplicates = []
            recent.append(
                {
                    "id": row["match_id"],
                    "match_id": row["match_id"],
                    "mode": row["mode"],
                    "difficulty": row["difficulty"],
                    "score": int(row["score"]),
                    "bot_score": int(row["bot_score"]),
                    "correct": int(row["correct"]),
                    "wrong": int(row["wrong"]),
                    "max_streak": int(row["max_streak"]),
                    "won": bool(row["won"]),
                    "xp_awarded": int(row["xp_awarded"]),
                    "cards_unlocked": unlocked if isinstance(unlocked, list) else [],
                    "duplicate_cards": duplicates if isinstance(duplicates, list) else [],
                    "played_at": _iso(row["played_at"]),
                }
            )
        return {
            "matches": len(rows) if len(rows) < 20 else int(
                connection.execute(
                    "SELECT COUNT(*) AS count FROM academy_arena_matches WHERE client_id = ?",
                    (client_id,),
                ).fetchone()["count"]
            ),
            "recent": recent,
        }

    def _sync_achievements(
        self,
        connection: sqlite3.Connection,
        client_id: str,
        now: float,
    ) -> tuple[list[dict[str, Any]], int]:
        stats, _, _, _ = self._stats(connection, client_id)
        existing = {
            row["achievement_id"]
            for row in connection.execute(
                "SELECT achievement_id FROM academy_achievements WHERE client_id = ?",
                (client_id,),
            ).fetchall()
        }
        unlocked: list[dict[str, Any]] = []
        xp_bonus = 0
        for achievement in ACHIEVEMENTS:
            if achievement["id"] in existing:
                continue
            if not all(stats.get(key, 0) >= target for key, target in achievement["condition"].items()):
                continue
            connection.execute(
                "INSERT INTO academy_achievements (client_id, achievement_id, unlocked_at) VALUES (?, ?, ?)",
                (client_id, achievement["id"], now),
            )
            xp_bonus += int(achievement["xp_reward"])
            self._add_history(
                connection,
                client_id,
                "achievement",
                f"Достижение: {achievement['title']}",
                int(achievement["xp_reward"]),
                now,
                {"achievement_id": achievement["id"]},
            )
            unlocked.append(
                {
                    "id": achievement["id"],
                    "title": achievement["title"],
                    "description": achievement["description"],
                    "xp_reward": int(achievement["xp_reward"]),
                }
            )
        if xp_bonus:
            connection.execute(
                "UPDATE academy_profiles SET xp = xp + ?, updated_at = ? WHERE client_id = ?",
                (xp_bonus, now, client_id),
            )
        return unlocked, xp_bonus

    def _unlocked_level(self, connection: sqlite3.Connection, client_id: str) -> int:
        row = connection.execute(
            "SELECT unlocked_level FROM academy_profiles WHERE client_id = ?",
            (client_id,),
        ).fetchone()
        return int(row["unlocked_level"]) if row is not None else 1

    def _maybe_auto_unlock(self, connection: sqlite3.Connection, client_id: str, now: float) -> None:
        unlocked = self._unlocked_level(connection, client_id)
        if unlocked >= len(LEARNING_LEVELS):
            return
        mastered_in_level = 0
        rows = connection.execute(
            "SELECT term_id FROM academy_cards WHERE client_id = ? AND status = 'mastered'",
            (client_id,),
        ).fetchall()
        for row in rows:
            term = TERMS_BY_ID.get(row["term_id"])
            if term is not None and int(term["learning_level"]) == unlocked:
                mastered_in_level += 1
        if mastered_in_level >= 3:
            next_level = unlocked + 1
            connection.execute(
                "UPDATE academy_profiles SET unlocked_level = ?, updated_at = ? WHERE client_id = ?",
                (next_level, now, client_id),
            )
            level_info = LEARNING_LEVELS[next_level - 1]
            self._add_history(
                connection,
                client_id,
                "level_unlock",
                f"Открыт уровень {next_level}: {level_info['title']}",
                0,
                now,
                {"level": next_level},
            )

    def _finish_action(
        self,
        connection: sqlite3.Connection,
        client_id: str,
        now: float,
        previous_rank_id: str,
    ) -> dict[str, Any]:
        self._maybe_auto_unlock(connection, client_id, now)
        new_achievements, achievement_xp = self._sync_achievements(connection, client_id, now)
        profile = self._snapshot(connection, client_id, now)
        return {
            "profile": profile,
            "new_achievements": new_achievements,
            "achievement_xp": achievement_xp,
            "rank_up": profile["rank"]["id"] != previous_rank_id,
        }

    def get_profile(self, client_id: str) -> dict[str, Any]:
        now = float(self._clock())
        try:
            with self._db.transaction() as connection:
                return self._snapshot(connection, client_id, now)
        except sqlite3.Error as exc:
            raise StorageError() from exc

    def update_nickname(self, client_id: str, nickname: str) -> dict[str, Any]:
        cleaned = nickname.strip()
        if not cleaned or len(cleaned) > 30:
            raise AcademyValidationError("Никнейм должен быть от 1 до 30 символов.")
        now = float(self._clock())
        try:
            with self._db.transaction() as connection:
                self._ensure_profile(connection, client_id, now)
                connection.execute(
                    "UPDATE academy_profiles SET nickname = ?, updated_at = ? WHERE client_id = ?",
                    (cleaned, now, client_id),
                )
                profile = self._snapshot(connection, client_id, now)
                return {"profile": profile}
        except sqlite3.Error as exc:
            raise StorageError() from exc

    def study_term(
        self,
        client_id: str,
        term_id: str,
        answer_index: int | None = None,
        *,
        option_id: str | None = None,
    ) -> dict[str, Any]:
        term = TERMS_BY_ID.get(term_id)
        if term is None:
            raise AcademyNotFoundError("Термин не найден.")
        item_id = f"term:{term_id}"
        if option_id is not None:
            resolved = resolve_option_id(item_id, term["options"], option_id)
            if resolved is None:
                raise AcademyValidationError("Некорректный вариант ответа.")
            answer_index = resolved
        if answer_index is None or answer_index < 0 or answer_index >= len(term["options"]):
            raise AcademyValidationError("Некорректный индекс ответа.")
        now = float(self._clock())
        correct_index = int(term["correct_index"])
        correct_option_id = correct_option_id_for(
            item_id, term["options"], correct_index
        )
        correct_display = term["options"][correct_index]
        try:
            with self._db.transaction() as connection:
                self._ensure_profile(connection, client_id, now)
                if int(term["learning_level"]) > self._unlocked_level(connection, client_id):
                    raise AcademyLockedError(
                        "Термин откроется после базового уровня или успешного теста знаний."
                    )
                previous = self._snapshot(connection, client_id, now)
                previous_rank_id = previous["rank"]["id"]
                correct = answer_index == correct_index
                existing = connection.execute(
                    "SELECT status FROM academy_cards WHERE client_id = ? AND term_id = ?",
                    (client_id, term_id),
                ).fetchone()
                daily_limit, daily_earned, daily_remaining = self._daily_repeat_bonus_state(
                    connection, client_id, now
                )
                if not correct:
                    self._add_history(
                        connection,
                        client_id,
                        "quiz_error",
                        f"Ошибка в вопросе: {term['term']}",
                        0,
                        now,
                        {"term_id": term_id},
                    )
                    profile = self._snapshot(connection, client_id, now)
                    return {
                        "correct": False,
                        "correct_index": correct_index,
                        "correct_option_id": correct_option_id,
                        "correct_display": correct_display,
                        "explanation": term["explanation"],
                        "term_id": term_id,
                        "already_unlocked": existing is not None,
                        "xp_awarded": 0,
                        "daily_bonus_awarded": 0,
                        "daily_bonus_reached": daily_limit > 0 and daily_remaining == 0,
                        "daily_bonus_remaining": daily_remaining,
                        "daily_bonus_limit": daily_limit,
                        "message": (
                            f"Ответ неверный. {term['explanation']} Попробуй ещё раз."
                        ),
                        "profile": profile,
                        "new_achievements": [],
                        "achievement_xp": 0,
                        "rank_up": False,
                    }
                daily_awarded = 0
                if existing is None:
                    connection.execute(
                        """
                        INSERT INTO academy_cards
                            (client_id, term_id, status, unlocked_at, updated_at, review_count)
                        VALUES (?, ?, 'learning', ?, ?, 0)
                        """,
                        (client_id, term_id, now, now),
                    )
                    xp = XP_REWARDS["card_first"]
                    connection.execute(
                        "UPDATE academy_profiles SET xp = xp + ?, updated_at = ? WHERE client_id = ?",
                        (xp, now, client_id),
                    )
                    self._add_history(
                        connection,
                        client_id,
                        "card",
                        f"Открыта карточка: {term['term']}",
                        xp,
                        now,
                        {"term_id": term_id},
                    )
                    already_unlocked = False
                    message = f"Карточка «{term['term']}» добавлена в Knowledge Vault!"
                else:
                    connection.execute(
                        """
                        UPDATE academy_cards
                        SET updated_at = ?, review_count = review_count + 1
                        WHERE client_id = ? AND term_id = ?
                        """,
                        (now, client_id, term_id),
                    )
                    base_repeat = int(XP_REWARDS["card_repeat"])
                    xp = min(base_repeat, daily_remaining) if daily_limit > 0 else 0
                    daily_awarded = xp
                    if xp > 0:
                        day = self._utc_day(now)
                        connection.execute(
                            """
                            INSERT INTO academy_daily_rewards
                                (client_id, day, reward_type, xp_awarded, updated_at)
                            VALUES (?, ?, 'card_repeat', ?, ?)
                            ON CONFLICT(client_id, day, reward_type) DO UPDATE SET
                                xp_awarded = xp_awarded + excluded.xp_awarded,
                                updated_at = excluded.updated_at
                            """,
                            (client_id, day, xp, now),
                        )
                        connection.execute(
                            "UPDATE academy_profiles SET xp = xp + ?, updated_at = ? WHERE client_id = ?",
                            (xp, now, client_id),
                        )
                    self._add_history(
                        connection,
                        client_id,
                        "card_repeat",
                        f"Повторение карточки: {term['term']}",
                        xp,
                        now,
                        {
                            "term_id": term_id,
                            "daily_bonus_awarded": xp,
                            "daily_bonus_remaining": max(0, daily_remaining - xp),
                        },
                    )
                    daily_limit, daily_earned, daily_remaining = self._daily_repeat_bonus_state(
                        connection, client_id, now
                    )
                    already_unlocked = True
                    if xp > 0:
                        message = f"Карточка уже открыта — начислен бонус +{xp} XP."
                        if daily_limit > 0 and daily_remaining == 0:
                            message += (
                                " Дневной бонус за повторение получен. Продолжай "
                                "тренироваться — новые знания всегда доступны."
                            )
                        elif daily_limit > 0:
                            message += f" Осталось дневного бонуса: {daily_remaining} XP."
                    else:
                        message = (
                            "Дневной бонус за повторение получен. Продолжай "
                            "тренироваться — новые знания всегда доступны."
                        )
                result = self._finish_action(connection, client_id, now, previous_rank_id)
                return {
                    "correct": True,
                    "correct_index": correct_index,
                    "correct_option_id": correct_option_id,
                    "correct_display": correct_display,
                    "explanation": term["explanation"],
                    "term_id": term_id,
                    "already_unlocked": already_unlocked,
                    "xp_awarded": xp,
                    "daily_bonus_awarded": daily_awarded,
                    "daily_bonus_reached": daily_limit > 0 and daily_remaining == 0,
                    "daily_bonus_remaining": daily_remaining,
                    "daily_bonus_limit": daily_limit,
                    "message": message,
                    **result,
                }
        except sqlite3.Error as exc:
            raise StorageError() from exc

    def set_card_status(self, client_id: str, term_id: str, status: str) -> dict[str, Any]:
        if status not in CARD_STATUSES:
            raise AcademyValidationError("Статус карточки должен быть learning или mastered.")
        term = TERMS_BY_ID.get(term_id)
        if term is None:
            raise AcademyNotFoundError("Термин не найден.")
        now = float(self._clock())
        try:
            with self._db.transaction() as connection:
                self._ensure_profile(connection, client_id, now)
                existing = connection.execute(
                    "SELECT status FROM academy_cards WHERE client_id = ? AND term_id = ?",
                    (client_id, term_id),
                ).fetchone()
                if existing is None:
                    raise AcademyNotFoundError("Карточка ещё не открыта.")
                previous = self._snapshot(connection, client_id, now)
                previous_rank_id = previous["rank"]["id"]
                if status == "mastered":
                    connection.execute(
                        """
                        UPDATE academy_cards
                        SET status = ?, updated_at = ?, mastered_at = COALESCE(mastered_at, ?)
                        WHERE client_id = ? AND term_id = ?
                        """,
                        (status, now, now, client_id, term_id),
                    )
                    self._add_history(
                        connection,
                        client_id,
                        "status",
                        f"Карточка выучена: {term['term']}",
                        0,
                        now,
                        {"term_id": term_id, "status": status},
                    )
                else:
                    connection.execute(
                        "UPDATE academy_cards SET status = ?, updated_at = ? WHERE client_id = ? AND term_id = ?",
                        (status, now, client_id, term_id),
                    )
                result = self._finish_action(connection, client_id, now, previous_rank_id)
                return {"term_id": term_id, "status": status, **result}
        except sqlite3.Error as exc:
            raise StorageError() from exc

    def complete_lesson(
        self,
        client_id: str,
        lesson_id: str,
        answer_index: int | None = None,
        *,
        option_id: str | None = None,
    ) -> dict[str, Any]:
        lesson = LESSONS_BY_ID.get(lesson_id)
        if lesson is None:
            raise AcademyNotFoundError("Урок не найден.")
        item_id = f"lesson:{lesson_id}"
        if option_id is not None:
            resolved = resolve_option_id(item_id, lesson["options"], option_id)
            if resolved is None:
                raise AcademyValidationError("Некорректный вариант ответа.")
            answer_index = resolved
        if answer_index is None or answer_index < 0 or answer_index >= len(lesson["options"]):
            raise AcademyValidationError("Некорректный индекс ответа.")
        now = float(self._clock())
        correct_index = int(lesson["correct_index"])
        correct_option_id = correct_option_id_for(
            item_id, lesson["options"], correct_index
        )
        correct_display = lesson["options"][correct_index]
        try:
            with self._db.transaction() as connection:
                self._ensure_profile(connection, client_id, now)
                previous = self._snapshot(connection, client_id, now)
                previous_rank_id = previous["rank"]["id"]
                if answer_index != correct_index:
                    self._add_history(
                        connection,
                        client_id,
                        "quiz_error",
                        f"Ошибка в мини-тесте: {lesson['title']}",
                        0,
                        now,
                        {"lesson_id": lesson_id},
                    )
                    profile = self._snapshot(connection, client_id, now)
                    return {
                        "correct": False,
                        "correct_index": correct_index,
                        "correct_option_id": correct_option_id,
                        "correct_display": correct_display,
                        "explanation": lesson["explanation"],
                        "lesson_id": lesson_id,
                        "first_completion": False,
                        "unlocked_cards": [],
                        "duplicate_cards": [],
                        "xp_awarded": 0,
                        "message": "Мини-тест не пройден. Перечитай объяснение и попробуй снова.",
                        "profile": profile,
                        "new_achievements": [],
                        "achievement_xp": 0,
                        "rank_up": False,
                    }

                progress = connection.execute(
                    """
                    SELECT completed FROM academy_progress
                    WHERE client_id = ? AND item_type = 'lesson' AND item_id = ?
                    """,
                    (client_id, lesson_id),
                ).fetchone()
                first_completion = progress is None or int(progress["completed"]) == 0
                unlocked_cards: list[str] = []
                duplicate_cards: list[str] = []
                if first_completion:
                    connection.execute(
                        """
                        INSERT INTO academy_progress
                            (client_id, item_type, item_id, completed, score, completed_at)
                        VALUES (?, 'lesson', ?, 1, 100, ?)
                        ON CONFLICT(client_id, item_type, item_id)
                        DO UPDATE SET completed = 1, score = 100, completed_at = excluded.completed_at
                        """,
                        (client_id, lesson_id, now),
                    )
                    xp = int(lesson["xp_reward"])
                    unlocked_level = self._unlocked_level(connection, client_id)
                    for card_id in lesson["card_rewards"]:
                        term = TERMS_BY_ID.get(card_id)
                        if term is None:
                            continue
                        if int(term["learning_level"]) > unlocked_level:
                            continue
                        card = connection.execute(
                            "SELECT status FROM academy_cards WHERE client_id = ? AND term_id = ?",
                            (client_id, card_id),
                        ).fetchone()
                        if card is None:
                            connection.execute(
                                """
                                INSERT INTO academy_cards
                                    (client_id, term_id, status, unlocked_at, updated_at, review_count)
                                VALUES (?, ?, 'learning', ?, ?, 0)
                                """,
                                (client_id, card_id, now, now),
                            )
                            unlocked_cards.append(card_id)
                        else:
                            duplicate_cards.append(card_id)
                            xp += XP_REWARDS["lesson_card_repeat"]
                    connection.execute(
                        "UPDATE academy_profiles SET xp = xp + ?, updated_at = ? WHERE client_id = ?",
                        (xp, now, client_id),
                    )
                    self._add_history(
                        connection,
                        client_id,
                        "lesson",
                        f"Пройден урок: {lesson['title']}",
                        xp,
                        now,
                        {
                            "lesson_id": lesson_id,
                            "module_id": lesson["module_id"],
                            "unlocked_cards": unlocked_cards,
                            "duplicate_cards": duplicate_cards,
                        },
                    )
                    message = f"Урок пройден! Получено +{xp} XP."
                    if unlocked_cards:
                        message += f" Новых карточек: {len(unlocked_cards)}."
                else:
                    xp = XP_REWARDS["lesson_repeat"]
                    connection.execute(
                        "UPDATE academy_profiles SET xp = xp + ?, updated_at = ? WHERE client_id = ?",
                        (xp, now, client_id),
                    )
                    self._add_history(
                        connection,
                        client_id,
                        "lesson_repeat",
                        f"Повторение урока: {lesson['title']}",
                        xp,
                        now,
                        {"lesson_id": lesson_id},
                    )
                    message = f"Урок уже пройден — начислен бонус повторения +{xp} XP."

                result = self._finish_action(connection, client_id, now, previous_rank_id)
                return {
                    "correct": True,
                    "correct_index": correct_index,
                    "correct_option_id": correct_option_id,
                    "correct_display": correct_display,
                    "explanation": lesson["explanation"],
                    "lesson_id": lesson_id,
                    "first_completion": first_completion,
                    "unlocked_cards": unlocked_cards,
                    "duplicate_cards": duplicate_cards,
                    "xp_awarded": xp,
                    "message": message,
                    **result,
                }
        except sqlite3.Error as exc:
            raise StorageError() from exc

    def complete_mission(
        self,
        client_id: str,
        mission_id: str,
        *,
        answer_index: int | None = None,
        selected_indices: list[int] | None = None,
        option_id: str | None = None,
        selected_option_ids: list[str] | None = None,
        text: str | None = None,
    ) -> dict[str, Any]:
        mission = MISSIONS_BY_ID.get(mission_id)
        if mission is None:
            raise AcademyNotFoundError("Миссия не найдена.")
        task = mission["task"]
        kind = task["kind"]
        options: list[str] = task.get("options", [])
        item_id = f"mission:{mission_id}"
        correct = False
        correct_display: Any = None
        correct_option_ids: list[str] = []
        if kind == "single_choice":
            if option_id is not None:
                answer_index = resolve_option_id(item_id, options, option_id)
                if answer_index is None:
                    raise AcademyValidationError("Некорректный вариант ответа.")
            if answer_index is None or answer_index < 0 or answer_index >= len(options):
                raise AcademyValidationError("Некорректный вариант ответа.")
            correct_index = int(task["correct_index"])
            correct = answer_index == correct_index
            correct_display = options[correct_index]
            correct_option_ids = [
                correct_option_id_for(item_id, options, correct_index)
            ]
        elif kind == "multi_select":
            if selected_option_ids is not None:
                if len(set(selected_option_ids)) != len(selected_option_ids):
                    raise AcademyValidationError("Варианты ответа не должны повторяться.")
                resolved_indices: list[int] = []
                for selected_id in selected_option_ids:
                    resolved_index = resolve_option_id(item_id, options, selected_id)
                    if resolved_index is None:
                        raise AcademyValidationError("Некорректный вариант ответа.")
                    resolved_indices.append(resolved_index)
                selected_indices = resolved_indices
            if selected_indices is None:
                raise AcademyValidationError("Нужно передать выбранные варианты.")
            unique = sorted(set(selected_indices))
            if any(index < 0 or index >= len(options) for index in unique):
                raise AcademyValidationError("Некорректный вариант ответа.")
            correct_list = sorted(int(i) for i in task["correct_indices"])
            correct = unique == correct_list
            correct_display = [options[i] for i in correct_list]
            correct_option_ids = [
                correct_option_id_for(item_id, options, i) for i in correct_list
            ]
        elif kind == "text_input":
            if text is None or not str(text).strip():
                raise AcademyValidationError("Введи ответ.")
            normalized = str(text).strip().lower().replace("ё", "е")
            accepted = [str(item).strip().lower().replace("ё", "е") for item in task["accepted_answers"]]
            correct = normalized in accepted
            correct_display = task["accepted_answers"][0]
        else:
            raise AcademyValidationError("Неизвестный тип задания.")

        now = float(self._clock())
        try:
            with self._db.transaction() as connection:
                self._ensure_profile(connection, client_id, now)
                previous = self._snapshot(connection, client_id, now)
                previous_rank_id = previous["rank"]["id"]
                if not correct:
                    self._add_history(
                        connection,
                        client_id,
                        "quiz_error",
                        f"Ошибка в миссии: {mission['title']}",
                        0,
                        now,
                        {"mission_id": mission_id},
                    )
                    profile = self._snapshot(connection, client_id, now)
                    return {
                        "correct": False,
                        "mission_id": mission_id,
                        "explanation": mission["explanation"],
                        "correct_display": correct_display,
                        "correct_option_ids": correct_option_ids,
                        "first_completion": False,
                        "unlocked_cards": [],
                        "duplicate_cards": [],
                        "xp_awarded": 0,
                        "message": "Задание пока не решено. Прочитай разбор и попробуй снова.",
                        "profile": profile,
                        "new_achievements": [],
                        "achievement_xp": 0,
                        "rank_up": False,
                    }
                progress = connection.execute(
                    """
                    SELECT completed FROM academy_progress
                    WHERE client_id = ? AND item_type = 'mission' AND item_id = ?
                    """,
                    (client_id, mission_id),
                ).fetchone()
                first_completion = progress is None or int(progress["completed"]) == 0
                unlocked_cards: list[str] = []
                duplicate_cards: list[str] = []
                if first_completion:
                    connection.execute(
                        """
                        INSERT INTO academy_progress
                            (client_id, item_type, item_id, completed, score, completed_at)
                        VALUES (?, 'mission', ?, 1, 100, ?)
                        ON CONFLICT(client_id, item_type, item_id)
                        DO UPDATE SET completed = 1, score = 100, completed_at = excluded.completed_at
                        """,
                        (client_id, mission_id, now),
                    )
                    xp = int(mission["xp_reward"])
                    unlocked_level = self._unlocked_level(connection, client_id)
                    for card_id in mission["card_rewards"]:
                        term = TERMS_BY_ID.get(card_id)
                        if term is None:
                            continue
                        if int(term["learning_level"]) > unlocked_level:
                            continue
                        card = connection.execute(
                            "SELECT status FROM academy_cards WHERE client_id = ? AND term_id = ?",
                            (client_id, card_id),
                        ).fetchone()
                        if card is None:
                            connection.execute(
                                """
                                INSERT INTO academy_cards
                                    (client_id, term_id, status, unlocked_at, updated_at, review_count)
                                VALUES (?, ?, 'learning', ?, ?, 0)
                                """,
                                (client_id, card_id, now, now),
                            )
                            unlocked_cards.append(card_id)
                        else:
                            duplicate_cards.append(card_id)
                            xp += XP_REWARDS["mission_card_repeat"]
                    connection.execute(
                        "UPDATE academy_profiles SET xp = xp + ?, updated_at = ? WHERE client_id = ?",
                        (xp, now, client_id),
                    )
                    self._add_history(
                        connection,
                        client_id,
                        "mission",
                        f"Миссия выполнена: {mission['title']}",
                        xp,
                        now,
                        {
                            "mission_id": mission_id,
                            "unlocked_cards": unlocked_cards,
                            "duplicate_cards": duplicate_cards,
                        },
                    )
                    message = f"Миссия пройдена! Получено +{xp} XP."
                    if unlocked_cards:
                        message += f" Новых карточек: {len(unlocked_cards)}."
                else:
                    xp = XP_REWARDS["mission_repeat"]
                    connection.execute(
                        "UPDATE academy_profiles SET xp = xp + ?, updated_at = ? WHERE client_id = ?",
                        (xp, now, client_id),
                    )
                    self._add_history(
                        connection,
                        client_id,
                        "mission_repeat",
                        f"Повторение миссии: {mission['title']}",
                        xp,
                        now,
                        {"mission_id": mission_id},
                    )
                    message = f"Миссия уже выполнена — бонус повторения +{xp} XP."
                result = self._finish_action(connection, client_id, now, previous_rank_id)
                return {
                    "correct": True,
                    "mission_id": mission_id,
                    "explanation": mission["explanation"],
                    "correct_display": correct_display,
                    "correct_option_ids": correct_option_ids,
                    "first_completion": first_completion,
                    "unlocked_cards": unlocked_cards,
                    "duplicate_cards": duplicate_cards,
                    "xp_awarded": xp,
                    "message": message,
                    **result,
                }
        except sqlite3.Error as exc:
            raise StorageError() from exc

    def apply_arena_result(
        self,
        connection: sqlite3.Connection,
        client_id: str,
        *,
        match_id: str,
        mode: str,
        difficulty: str,
        score: int,
        bot_score: int,
        correct: int,
        wrong: int,
        max_streak: int,
        now: float | None = None,
    ) -> dict[str, Any]:
        if mode not in {"word", "code", "sentence", "mixed"}:
            raise AcademyValidationError("Неизвестный режим арены.")
        if difficulty not in {"easy", "normal", "hard"}:
            raise AcademyValidationError("Неизвестная сложность.")
        if any(value < 0 for value in (score, bot_score, correct, wrong, max_streak)):
            raise AcademyValidationError("Отрицательные значения недопустимы.")
        if not match_id.strip():
            raise AcademyValidationError("Не указан идентификатор матча.")
        now = now if now is not None else float(self._clock())
        self._ensure_profile(connection, client_id, now)
        existing = connection.execute(
            """
            SELECT * FROM academy_arena_matches
            WHERE client_id = ? AND match_id = ?
            """,
            (client_id, match_id),
        ).fetchone()
        if existing is not None:
            try:
                unlocked = json.loads(existing["cards_unlocked_json"])
            except (TypeError, ValueError):
                unlocked = []
            try:
                duplicates = json.loads(existing["duplicate_cards_json"])
            except (TypeError, ValueError):
                duplicates = []
            return {
                "duplicate": True,
                "match_id": match_id,
                "mode": existing["mode"],
                "difficulty": existing["difficulty"],
                "won": bool(existing["won"]),
                "score": int(existing["score"]),
                "bot_score": int(existing["bot_score"]),
                "correct": int(existing["correct"]),
                "wrong": int(existing["wrong"]),
                "max_streak": int(existing["max_streak"]),
                "xp_awarded": 0,
                "original_xp_awarded": int(existing["xp_awarded"]),
                "cards_unlocked": [],
                "duplicate_cards": [],
                "message": "Награда за этот матч уже начислена ранее.",
                "profile": self._snapshot(connection, client_id, now),
                "new_achievements": [],
                "achievement_xp": 0,
                "rank_up": False,
            }
        previous = self._snapshot(connection, client_id, now)
        previous_rank_id = previous["rank"]["id"]
        won = score >= bot_score
        base_xp = {"easy": 8, "normal": 10, "hard": 14}[difficulty]
        win_bonus = {"easy": 15, "normal": 20, "hard": 30}[difficulty]
        xp = correct * base_xp + (win_bonus if won else 5)
        if max_streak >= 4:
            xp += 5
        reward_cards = 0
        if won:
            reward_cards = 1 + (1 if difficulty == "hard" and correct >= 5 else 0)
        card_banks = {
            "word": ["terminal", "shell", "git", "root", "api", "frontend"],
            "code": ["encryption", "hash", "token", "xss", "dns", "packet"],
            "sentence": ["api", "frontend", "backend", "docker", "sql-injection", "proxy"],
            "mixed": ["phishing", "firewall", "port", "authentication", "authorization", "malware", "ransomware", "zero-day", "pod"],
        }
        unlocked_level = self._unlocked_level(connection, client_id)
        bank = [
            term_id
            for term_id in card_banks[mode]
            if term_id in TERMS_BY_ID
            and int(TERMS_BY_ID[term_id]["learning_level"]) <= unlocked_level
        ]
        unlocked_cards: list[str] = []
        duplicate_cards: list[str] = []
        for slot in range(reward_cards):
            if not bank:
                break
            chosen = None
            for candidate in bank:
                exists = connection.execute(
                    "SELECT 1 FROM academy_cards WHERE client_id = ? AND term_id = ?",
                    (client_id, candidate),
                ).fetchone()
                if exists is None:
                    chosen = candidate
                    break
            if chosen is not None:
                connection.execute(
                    """
                    INSERT INTO academy_cards
                        (client_id, term_id, status, unlocked_at, updated_at, review_count)
                    VALUES (?, ?, 'learning', ?, ?, 0)
                    """,
                    (client_id, chosen, now, now),
                )
                unlocked_cards.append(chosen)
            else:
                duplicate_term = bank[slot % len(bank)]
                duplicate_cards.append(duplicate_term)
                xp += XP_REWARDS["arena_card_repeat"]
        connection.execute(
            "UPDATE academy_profiles SET xp = xp + ?, updated_at = ? WHERE client_id = ?",
            (xp, now, client_id),
        )
        connection.execute(
            """
            INSERT INTO academy_arena_matches
                (id, client_id, match_id, mode, difficulty, score, bot_score, correct, wrong,
                 max_streak, won, xp_awarded, cards_unlocked_json, duplicate_cards_json, played_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                uuid.uuid4().hex,
                client_id,
                match_id,
                mode,
                difficulty,
                score,
                bot_score,
                correct,
                wrong,
                max_streak,
                1 if won else 0,
                xp,
                json.dumps(unlocked_cards, ensure_ascii=False),
                json.dumps(duplicate_cards, ensure_ascii=False),
                now,
            ),
        )
        self._add_history(
            connection,
            client_id,
            "arena",
            ("Победа в тренировочной арене" if won else "Матч в тренировочной арене: поражение"),
            xp,
            now,
            {
                "match_id": match_id,
                "mode": mode,
                "difficulty": difficulty,
                "score": score,
                "bot_score": bot_score,
                "max_streak": max_streak,
                "cards_unlocked": unlocked_cards,
                "duplicate_cards": duplicate_cards,
            },
        )
        result = self._finish_action(connection, client_id, now, previous_rank_id)
        return {
            "duplicate": False,
            "match_id": match_id,
            "mode": mode,
            "difficulty": difficulty,
            "won": won,
            "score": score,
            "bot_score": bot_score,
            "correct": correct,
            "wrong": wrong,
            "max_streak": max_streak,
            "xp_awarded": xp,
            "original_xp_awarded": xp,
            "cards_unlocked": unlocked_cards,
            "duplicate_cards": duplicate_cards,
            "message": (
                f"Победа! Начислено +{xp} XP."
                if won
                else f"Матч завершён. Начислено +{xp} XP за старания."
            ),
            **result,
        }

    def get_review(self, client_id: str) -> dict[str, Any]:
        now = float(self._clock())
        try:
            with self._db.transaction() as connection:
                profile = self._snapshot(connection, client_id, now)
                cards = {card["term_id"]: card for card in profile["cards"]}
                due_cards = [
                    card["term_id"]
                    for card in profile["cards"]
                    if card["status"] == "learning"
                ]
                due_cards.sort(key=lambda term_id: cards[term_id].get("updated_at") or "")
                errors: list[str] = []
                for item in profile["history"]:
                    if item["kind"] != "quiz_error" or not isinstance(item["details"], dict):
                        continue
                    term_id = item["details"].get("term_id")
                    if isinstance(term_id, str) and term_id in TERMS_BY_ID and term_id not in errors:
                        errors.append(term_id)
                learned = [
                    card["term_id"]
                    for card in profile["cards"]
                    if card["status"] == "mastered"
                ][:6]
                unlocked_level = profile["unlocked_level"]
                uncollected = [
                    term
                    for term in TERMS
                    if term["id"] not in cards and int(term["learning_level"]) <= unlocked_level
                ]
                category_counts: dict[str, int] = {}
                for term_id in cards:
                    category = TERMS_BY_ID[term_id]["category"]
                    category_counts[category] = category_counts.get(category, 0) + 1
                uncollected.sort(
                    key=lambda term: (
                        category_counts.get(term["category"], 0),
                        0 if term["difficulty"] == "beginner" else 1 if term["difficulty"] == "intermediate" else 2,
                    )
                )
                recommended = [term["id"] for term in uncollected[:6]]
                completed_lessons = {item["lesson_id"] for item in profile["lessons"]}
                next_lesson = None
                for module in MODULES:
                    for lesson in module["lessons"]:
                        if lesson["id"] not in completed_lessons:
                            next_lesson = {
                                "id": lesson["id"],
                                "title": lesson["title"],
                                "module_title": module["title"],
                            }
                            break
                    if next_lesson is not None:
                        break
                completed_missions = {item["mission_id"] for item in profile["missions"]}
                next_mission = None
                for mission in MISSIONS:
                    if mission["id"] not in completed_missions:
                        next_mission = {
                            "id": mission["id"],
                            "title": mission["title"],
                            "subtitle": mission["subtitle"],
                        }
                        break
                return {
                    "client_id": client_id,
                    "due_cards": due_cards,
                    "error_terms": errors,
                    "mastered_cards": learned,
                    "recommended_terms": recommended,
                    "next_lesson": next_lesson,
                    "next_mission": next_mission,
                }
        except sqlite3.Error as exc:
            raise StorageError() from exc

    def reset_progress(self, client_id: str) -> dict[str, Any]:
        now = float(self._clock())
        try:
            with self._db.transaction() as connection:
                for table in (
                    "academy_history",
                    "academy_achievements",
                    "academy_progress",
                    "academy_cards",
                    "academy_arena_matches",
                    "academy_pvp_matches",
                ):
                    connection.execute(f"DELETE FROM {table} WHERE client_id = ?", (client_id,))
                connection.execute(
                    """
                    UPDATE academy_profiles
                    SET nickname = '1337', xp = 0, pvp_rating = 1000, unlocked_level = 1,
                        onboarding_step = 0, onboarding_completed = 0,
                        onboarding_completed_at = NULL, onboarding_status = 'not_started',
                        onboarding_training_passed = 0,
                        onboarding_trial_completed = 0, onboarding_trial_match_id = NULL,
                        updated_at = ?
                    WHERE client_id = ?
                    """,
                    (now, client_id),
                )
                connection.execute(
                    "DELETE FROM academy_bot_matches WHERE client_id = ?", (client_id,)
                )
                connection.execute(
                    "DELETE FROM academy_pvp_tickets WHERE client_id = ?", (client_id,)
                )
                return {"profile": self._snapshot(connection, client_id, now)}
        except sqlite3.Error as exc:
            raise StorageError() from exc

    def _hash_credential(self, credential: str, salt: bytes | None = None) -> str:
        salt = salt or secrets.token_bytes(16)
        digest = hashlib.scrypt(
            credential.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32
        )
        return "scrypt$16384$8$1$" + base64.urlsafe_b64encode(salt).decode() + "$" + base64.urlsafe_b64encode(digest).decode()

    def _verify_credential_hash(self, credential: str, stored: str) -> bool:
        try:
            scheme, n, r, p, salt_b64, digest_b64 = stored.split("$")
            if scheme != "scrypt":
                return False
            salt = base64.urlsafe_b64decode(salt_b64.encode())
            expected = base64.urlsafe_b64decode(digest_b64.encode())
            actual = hashlib.scrypt(
                credential.encode("utf-8"), salt=salt, n=int(n), r=int(r), p=int(p), dklen=len(expected)
            )
            return hmac.compare_digest(actual, expected)
        except (ValueError, TypeError):
            return False

    def create_agent(self, client_id: str | None = None) -> dict[str, Any]:
        """Создаёт новый анонимный профиль и выдаёт credential только для него."""
        now = float(self._clock())
        new_id = client_id or f"academy-{uuid.uuid4().hex}"
        if not new_id.strip() or len(new_id) > 128:
            raise AcademyValidationError("Некорректный идентификатор агента.")
        try:
            with self._db.transaction() as connection:
                existing = connection.execute(
                    "SELECT 1 FROM academy_profiles WHERE client_id = ?", (new_id,)
                ).fetchone()
                if existing is not None:
                    raise AcademyConflictError("Профиль с таким идентификатором уже существует.")
                max_profiles = int(getattr(self._settings, "academy_max_profiles_total", 0))
                if max_profiles > 0:
                    count_row = connection.execute(
                        "SELECT COUNT(*) AS count FROM academy_profiles"
                    ).fetchone()
                    if count_row is not None and int(count_row["count"]) >= max_profiles:
                        raise AcademyQuotaExceededError(
                            "Достигнут лимит количества профилей. Новые регистрации временно недоступны."
                        )
                connection.execute(
                    """
                    INSERT INTO academy_profiles
                        (client_id, nickname, xp, created_at, updated_at)
                    VALUES (?, '1337', 0, ?, ?)
                    """,
                    (new_id, now, now),
                )
                credential = secrets.token_urlsafe(32)
                connection.execute(
                    "INSERT INTO academy_credentials (client_id, secret_hash, created_at) VALUES (?, ?, ?)",
                    (new_id, self._hash_credential(credential), now),
                )
                profile = self._snapshot(connection, new_id, now)
                return {"client_id": new_id, "credential": credential, "profile": profile}
        except sqlite3.Error as exc:
            raise StorageError() from exc

    def verify_credential(self, client_id: str, credential: str) -> bool:
        if not client_id or not credential:
            return False
        try:
            with self._db.connection() as connection:
                row = connection.execute(
                    "SELECT secret_hash FROM academy_credentials WHERE client_id = ?",
                    (client_id,),
                ).fetchone()
        except sqlite3.Error as exc:
            raise StorageError() from exc
        if row is None:
            return False
        return self._verify_credential_hash(credential, row["secret_hash"])

    def admin_issue_credential(self, client_id: str) -> dict[str, Any]:
        """Локальное восстановление доступа администратором окружения (не HTTP endpoint)."""
        now = float(self._clock())
        try:
            with self._db.transaction() as connection:
                profile = connection.execute(
                    "SELECT 1 FROM academy_profiles WHERE client_id = ?", (client_id,)
                ).fetchone()
                if profile is None:
                    raise AcademyNotFoundError("Профиль не найден.")
                credential = secrets.token_urlsafe(32)
                connection.execute(
                    """
                    INSERT INTO academy_credentials (client_id, secret_hash, created_at, rotated_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(client_id) DO UPDATE SET
                        secret_hash = excluded.secret_hash, rotated_at = excluded.rotated_at
                    """,
                    (client_id, self._hash_credential(credential), now, now),
                )
                return {"client_id": client_id, "credential": credential, "profile": self._snapshot(connection, client_id, now)}
        except sqlite3.Error as exc:
            raise StorageError() from exc

    def admin_revoke_credential(self, client_id: str) -> None:
        try:
            with self._db.transaction() as connection:
                connection.execute(
                    "DELETE FROM academy_credentials WHERE client_id = ?", (client_id,)
                )
        except sqlite3.Error as exc:
            raise StorageError() from exc

    def issue_pvp_ticket(self, client_id: str, ttl_seconds: float = 30.0) -> dict[str, Any]:
        now = float(self._clock())
        ticket = secrets.token_urlsafe(32)
        ticket_hash = hashlib.sha256(ticket.encode("utf-8")).hexdigest()
        expires_at = now + ttl_seconds
        try:
            with self._db.transaction() as connection:
                profile_row = connection.execute(
                    "SELECT 1 FROM academy_profiles WHERE client_id = ?", (client_id,)
                ).fetchone()
                if profile_row is None:
                    raise AcademyNotFoundError("Профиль не найден.")
                connection.execute(
                    "DELETE FROM academy_pvp_tickets WHERE expires_at <= ? OR used_at IS NOT NULL",
                    (now,),
                )
                connection.execute(
                    "INSERT INTO academy_pvp_tickets (ticket_hash, client_id, expires_at, used_at, created_at) VALUES (?, ?, ?, NULL, ?)",
                    (ticket_hash, client_id, expires_at, now),
                )
        except sqlite3.Error as exc:
            raise StorageError() from exc
        return {"client_id": client_id, "ticket": ticket, "expires_in": int(ttl_seconds)}

    def consume_pvp_ticket(self, client_id: str, ticket: str) -> bool:
        if not client_id or not ticket:
            return False
        ticket_hash = hashlib.sha256(ticket.encode("utf-8")).hexdigest()
        now = float(self._clock())
        try:
            with self._db.transaction() as connection:
                cursor = connection.execute(
                    """
                    UPDATE academy_pvp_tickets
                    SET used_at = ?
                    WHERE ticket_hash = ? AND client_id = ? AND used_at IS NULL AND expires_at > ?
                    """,
                    (now, ticket_hash, client_id, now),
                )
                return cursor.rowcount == 1
        except sqlite3.Error as exc:
            raise StorageError() from exc

    def cleanup_expired_pvp_tickets(self, now: float | None = None) -> int:
        """Удаляет просроченные и использованные PvP tickets."""
        current = float(self._clock() if now is None else now)
        try:
            with self._db.transaction() as connection:
                cursor = connection.execute(
                    "DELETE FROM academy_pvp_tickets WHERE expires_at <= ? OR used_at IS NOT NULL",
                    (current,),
                )
                return max(0, int(cursor.rowcount or 0))
        except sqlite3.Error as exc:
            raise StorageError() from exc

    def mark_onboarding_trial_completed(
        self,
        connection: sqlite3.Connection,
        client_id: str,
        match_id: str,
        now: float,
    ) -> None:
        """Отмечает завершение пробного матча шага 9 для собственного профиля."""
        connection.execute(
            """
            UPDATE academy_profiles
            SET onboarding_trial_completed = 1,
                onboarding_trial_match_id = ?,
                updated_at = ?
            WHERE client_id = ?
            """,
            (match_id, now, client_id),
        )

    def update_onboarding(
        self,
        client_id: str,
        action: str,
        *,
        step: int = 0,
        answer: str | None = None,
        option_id: str | None = None,
    ) -> dict[str, Any]:
        if action not in {"progress", "training", "skip", "complete"}:
            raise AcademyValidationError("Неизвестное действие онбординга.")
        if step < 0 or step > 20:
            raise AcademyValidationError("Некорректный шаг обучения.")
        now = float(self._clock())
        try:
            with self._db.transaction() as connection:
                row = self._ensure_profile(connection, client_id, now)
                previous = self._snapshot(connection, client_id, now)
                previous_rank_id = previous["rank"]["id"]
                status = str(row["onboarding_status"])
                current_step = int(row["onboarding_step"])
                training_passed = bool(row["onboarding_training_passed"])
                if action == "skip":
                    if status == "completed":
                        return {
                            "action": action,
                            "step": current_step,
                            "profile": previous,
                            "new_achievements": [],
                            "achievement_xp": 0,
                            "rank_up": False,
                        }
                    connection.execute(
                        "UPDATE academy_profiles SET onboarding_status = 'skipped', updated_at = ? WHERE client_id = ?",
                        (now, client_id),
                    )
                    profile = self._snapshot(connection, client_id, now)
                    return {
                        "action": action,
                        "step": current_step,
                        "profile": profile,
                        "new_achievements": [],
                        "achievement_xp": 0,
                        "rank_up": False,
                    }
                if action == "progress":
                    if step < 1 or step > 9:
                        raise AcademyValidationError("Прогресс можно сохранить только для шагов 1–9.")
                    if status == "completed":
                        return {
                            "action": action,
                            "step": current_step,
                            "profile": previous,
                            "new_achievements": [],
                            "achievement_xp": 0,
                            "rank_up": False,
                        }
                    if status == "skipped" and step == 1:
                        # Повторный запуск обучения после пропуска начинается с первого шага.
                        next_step = 1
                    else:
                        # Нельзя перепрыгивать обязательные шаги: допускаем текущий/следующий шаг.
                        if step > current_step + 1:
                            raise AcademyConflictError("Нельзя перепрыгнуть обязательные шаги обучения.")
                        next_step = max(current_step, step)
                    if next_step >= 8 and not training_passed:
                        raise AcademyConflictError(
                            "Сначала реши тренировочную задачу шага 7 и дождись проверки сервером."
                        )
                    connection.execute(
                        """
                        UPDATE academy_profiles
                        SET onboarding_status = 'in_progress', onboarding_step = ?, updated_at = ?
                        WHERE client_id = ?
                        """,
                        (next_step, now, client_id),
                    )
                    profile = self._snapshot(connection, client_id, now)
                    return {
                        "action": action,
                        "step": next_step,
                        "profile": profile,
                        "new_achievements": [],
                        "achievement_xp": 0,
                        "rank_up": False,
                    }
                if action == "training":
                    if status == "completed":
                        return {
                            "action": action,
                            "correct": True,
                            "explanation": "Обучение уже завершено.",
                            "profile": previous,
                            "new_achievements": [],
                            "achievement_xp": 0,
                            "rank_up": False,
                        }
                    expected = ONBOARDING_TRAINING["options"][
                        int(ONBOARDING_TRAINING["correct_index"])
                    ]
                    correct_option_id = correct_option_id_for(
                        "onboarding:training",
                        ONBOARDING_TRAINING["options"],
                        int(ONBOARDING_TRAINING["correct_index"]),
                    )
                    if option_id is not None:
                        resolved_training = resolve_option_id(
                            "onboarding:training",
                            ONBOARDING_TRAINING["options"],
                            option_id,
                        )
                        if resolved_training is None:
                            raise AcademyValidationError("Некорректный вариант ответа.")
                        correct = resolved_training == int(
                            ONBOARDING_TRAINING["correct_index"]
                        )
                    else:
                        normalized = (answer or "").strip().lower().replace("ё", "е")
                        correct = normalized == expected.lower()
                    if correct:
                        connection.execute(
                            """
                            UPDATE academy_profiles
                            SET onboarding_training_passed = 1,
                                onboarding_status = CASE
                                    WHEN onboarding_status = 'completed' THEN 'completed'
                                    ELSE 'in_progress'
                                END,
                                updated_at = ?
                            WHERE client_id = ?
                            """,
                            (now, client_id),
                        )
                    profile = self._snapshot(connection, client_id, now)
                    return {
                        "action": action,
                        "correct": correct,
                        "correct_option_id": correct_option_id,
                        "correct_display": expected,
                        "explanation": (
                            "Верно! В солёном языке после каждой гласной добавляется буква «с», "
                            "а затем повторяется эта же гласная."
                            if correct
                            else "В солёном языке после каждой гласной добавляется буква «с», "
                            "а затем повторяется эта же гласная. Проверь слово «кот» по этому "
                            "правилу и попробуй ещё раз."
                        ),
                        "profile": profile,
                        "new_achievements": [],
                        "achievement_xp": 0,
                        "rank_up": False,
                    }
                # action == complete
                if status == "completed":
                    profile = self._snapshot(connection, client_id, now)
                    return {
                        "action": action,
                        "completed": True,
                        "step": int(row["onboarding_step"]),
                        "profile": profile,
                        "new_achievements": [],
                        "achievement_xp": 0,
                        "rank_up": False,
                    }
                if not training_passed or current_step < 9:
                    raise AcademyConflictError(
                        "Сначала пройди обязательные шаги обучения и тренировочную задачу."
                    )
                trial_match_id = row["onboarding_trial_match_id"]
                trial_completed = bool(row["onboarding_trial_completed"])
                trial_row = None
                if trial_completed and trial_match_id:
                    trial_row = connection.execute(
                        "SELECT status FROM academy_bot_matches WHERE match_id = ? AND client_id = ?",
                        (trial_match_id, client_id),
                    ).fetchone()
                if trial_row is None or trial_row["status"] != "finished":
                    raise AcademyConflictError(
                        "Сначала заверши пробный матч шага 9 — победа не обязательна."
                    )
                connection.execute(
                    """
                    UPDATE academy_profiles
                    SET onboarding_status = 'completed', onboarding_step = 10,
                        onboarding_completed = 1, onboarding_completed_at = ?, updated_at = ?
                    WHERE client_id = ?
                    """,
                    (now, now, client_id),
                )
                self._add_history(
                    connection,
                    client_id,
                    "onboarding",
                    "Пройдено вводное обучение: First Agent Experience",
                    0,
                    now,
                    {"step": 10},
                )
                result = self._finish_action(connection, client_id, now, previous_rank_id)
                return {"action": action, "completed": True, "step": 10, **result}
        except sqlite3.Error as exc:
            raise StorageError() from exc

    def submit_level_check(
        self,
        client_id: str,
        level: int,
        answer_index: int | None = None,
        *,
        option_id: str | None = None,
    ) -> dict[str, Any]:
        check = LEVEL_CHECKS_BY_LEVEL.get(level)
        if check is None:
            raise AcademyNotFoundError("Проверка знаний для этого уровня не найдена.")
        item_id = f"level:{level}"
        if option_id is not None:
            resolved = resolve_option_id(item_id, check["options"], option_id)
            if resolved is None:
                raise AcademyValidationError("Некорректный вариант ответа.")
            answer_index = resolved
        if answer_index is None or answer_index < 0 or answer_index >= len(check["options"]):
            raise AcademyValidationError("Некорректный индекс ответа.")
        now = float(self._clock())
        correct_index = int(check["correct_index"])
        correct_option_id = correct_option_id_for(
            item_id, check["options"], correct_index
        )
        correct_display = check["options"][correct_index]
        try:
            with self._db.transaction() as connection:
                self._ensure_profile(connection, client_id, now)
                previous = self._snapshot(connection, client_id, now)
                previous_rank_id = previous["rank"]["id"]
                correct = answer_index == correct_index
                if not correct:
                    self._add_history(
                        connection,
                        client_id,
                        "quiz_error",
                        f"Ошибка в проверке знаний: {check['title']}",
                        0,
                        now,
                        {"level_check": level},
                    )
                    profile = self._snapshot(connection, client_id, now)
                    return {
                        "correct": False,
                        "level": level,
                        "correct_index": correct_index,
                        "correct_option_id": correct_option_id,
                        "correct_display": correct_display,
                        "explanation": check.get("explanation", ""),
                        "unlocked_level": profile["unlocked_level"],
                        "xp_awarded": 0,
                        "message": "Тест пока не пройден. Повтори основы и попробуй ещё раз.",
                        "profile": profile,
                        "new_achievements": [],
                        "achievement_xp": 0,
                        "rank_up": False,
                    }
                previous_level = int(previous["unlocked_level"])
                unlocked_level = max(previous_level, level)
                xp = int(check["xp_reward"]) if level > previous_level else 0
                connection.execute(
                    "UPDATE academy_profiles SET unlocked_level = ?, updated_at = ? WHERE client_id = ?",
                    (unlocked_level, now, client_id),
                )
                if xp:
                    connection.execute(
                        "UPDATE academy_profiles SET xp = xp + ?, updated_at = ? WHERE client_id = ?",
                        (xp, now, client_id),
                    )
                self._add_history(
                    connection,
                    client_id,
                    "level_check",
                    f"Пройден тест знаний: уровень {level} — {LEARNING_LEVELS[level - 1]['title']}",
                    xp,
                    now,
                    {"level": level},
                )
                result = self._finish_action(connection, client_id, now, previous_rank_id)
                return {
                    "correct": True,
                    "level": level,
                    "correct_index": correct_index,
                    "correct_option_id": correct_option_id,
                    "correct_display": correct_display,
                    "explanation": check.get("explanation", ""),
                    "unlocked_level": unlocked_level,
                    "xp_awarded": xp,
                    "message": (
                        f"Тест пройден! Открыт уровень {unlocked_level}."
                        if unlocked_level > previous_level
                        else "Тест пройден! Уровень уже был открыт."
                    ),
                    **result,
                }
        except sqlite3.Error as exc:
            raise StorageError() from exc

    def get_pvp_profile(self, client_id: str) -> dict[str, Any]:
        now = float(self._clock())
        try:
            with self._db.transaction() as connection:
                row = self._ensure_profile(connection, client_id, now)
                card_rows = connection.execute(
                    "SELECT term_id FROM academy_cards WHERE client_id = ?",
                    (client_id,),
                ).fetchall()
                return {
                    "client_id": client_id,
                    "nickname": row["nickname"],
                    "rating": int(row["pvp_rating"]),
                    "unlocked_level": int(row["unlocked_level"]),
                    "studied_terms": [item["term_id"] for item in card_rows],
                    "xp": int(row["xp"]),
                }
        except sqlite3.Error as exc:
            raise StorageError() from exc

    def record_pvp_result(
        self,
        client_id: str,
        *,
        match_id: str,
        room_code: str,
        opponent_id: str,
        opponent_nickname: str,
        difficulty: str,
        score: int,
        opponent_score: int,
        correct: int,
        wrong: int,
        max_streak: int,
        won: bool,
        draw: bool,
    ) -> dict[str, Any]:
        if difficulty not in {"easy", "normal", "hard"}:
            raise AcademyValidationError("Неизвестная сложность.")
        now = float(self._clock())
        try:
            with self._db.transaction() as connection:
                profile_row = self._ensure_profile(connection, client_id, now)
                existing = connection.execute(
                    "SELECT * FROM academy_pvp_matches WHERE client_id = ? AND match_id = ?",
                    (client_id, match_id),
                ).fetchone()
                if existing is not None:
                    profile = self._snapshot(connection, client_id, now)
                    return {
                        "duplicate": True,
                        "match_id": match_id,
                        "xp_awarded": 0,
                        "rating_before": int(existing["rating_before"]),
                        "rating_after": int(existing["rating_after"]),
                        "cards_unlocked": [],
                        "duplicate_cards": [],
                        "won": bool(existing["won"]),
                        "draw": bool(existing["draw"]),
                        "score": int(existing["score"]),
                        "opponent_score": int(existing["opponent_score"]),
                        "profile": profile,
                        "new_achievements": [],
                        "achievement_xp": 0,
                        "rank_up": False,
                    }
                previous = self._snapshot(connection, client_id, now)
                previous_rank_id = previous["rank"]["id"]
                rating_before = int(profile_row["pvp_rating"])
                if draw:
                    rating_after = rating_before + 4
                elif won:
                    rating_after = rating_before + 24
                else:
                    rating_after = max(0, rating_before - 12)
                base_xp = {"easy": 8, "normal": 10, "hard": 14}[difficulty]
                xp = correct * base_xp + (25 if won else 10 if draw else 5)
                if max_streak >= 3:
                    xp += 5
                unlocked_cards: list[str] = []
                duplicate_cards: list[str] = []
                if won:
                    unlocked_level = self._unlocked_level(connection, client_id)
                    unlocked_ids = {
                        item["term_id"]
                        for item in connection.execute(
                            "SELECT term_id FROM academy_cards WHERE client_id = ?",
                            (client_id,),
                        ).fetchall()
                    }
                    candidates = [
                        term
                        for term in TERMS
                        if int(term["learning_level"]) <= unlocked_level
                        and term["id"] not in unlocked_ids
                    ]
                    if candidates:
                        chosen = candidates[0]["id"]
                        connection.execute(
                            """
                            INSERT INTO academy_cards
                                (client_id, term_id, status, unlocked_at, updated_at, review_count)
                            VALUES (?, ?, 'learning', ?, ?, 0)
                            """,
                            (client_id, chosen, now, now),
                        )
                        unlocked_cards.append(chosen)
                    else:
                        fallback = TERMS[0]["id"]
                        duplicate_cards.append(fallback)
                        xp += XP_REWARDS["arena_card_repeat"]
                connection.execute(
                    "UPDATE academy_profiles SET xp = xp + ?, pvp_rating = ?, updated_at = ? WHERE client_id = ?",
                    (xp, rating_after, now, client_id),
                )
                connection.execute(
                    """
                    INSERT INTO academy_pvp_matches
                        (id, client_id, match_id, room_code, opponent_id, opponent_nickname,
                         difficulty, score, opponent_score, correct, wrong, max_streak, won, draw,
                         xp_awarded, rating_before, rating_after, cards_unlocked_json,
                         duplicate_cards_json, played_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        uuid.uuid4().hex,
                        client_id,
                        match_id,
                        room_code,
                        opponent_id,
                        opponent_nickname,
                        difficulty,
                        score,
                        opponent_score,
                        correct,
                        wrong,
                        max_streak,
                        1 if won else 0,
                        1 if draw else 0,
                        xp,
                        rating_before,
                        rating_after,
                        json.dumps(unlocked_cards, ensure_ascii=False),
                        json.dumps(duplicate_cards, ensure_ascii=False),
                        now,
                    ),
                )
                title = (
                    "Ничья в онлайн PvP-арене"
                    if draw
                    else "Победа в онлайн PvP-арене"
                    if won
                    else "Поражение в онлайн PvP-арене"
                )
                self._add_history(
                    connection,
                    client_id,
                    "pvp",
                    title,
                    xp,
                    now,
                    {
                        "match_id": match_id,
                        "room_code": room_code,
                        "opponent": opponent_nickname,
                        "score": score,
                        "opponent_score": opponent_score,
                        "rating_before": rating_before,
                        "rating_after": rating_after,
                        "cards_unlocked": unlocked_cards,
                    },
                )
                result = self._finish_action(connection, client_id, now, previous_rank_id)
                return {
                    "duplicate": False,
                    "match_id": match_id,
                    "xp_awarded": xp,
                    "rating_before": rating_before,
                    "rating_after": rating_after,
                    "cards_unlocked": unlocked_cards,
                    "duplicate_cards": duplicate_cards,
                    "won": won,
                    "draw": draw,
                    "score": score,
                    "opponent_score": opponent_score,
                    **result,
                }
        except sqlite3.Error as exc:
            raise StorageError() from exc

    def get_leaderboard(self, client_id: str, *, identify_current: bool = True) -> dict[str, Any]:
        now = float(self._clock())
        try:
            with self._db.transaction() as connection:
                rows = connection.execute(
                    "SELECT client_id, nickname, xp, pvp_rating FROM academy_profiles"
                ).fetchall()
                entries: list[dict[str, Any]] = []
                for row in rows:
                    stats, _, _, _ = self._stats(connection, row["client_id"])
                    rank, _ = self._rank_for(stats)
                    entries.append(
                        {
                            "nickname": row["nickname"],
                            "rank_id": rank["id"],
                            "rank_title": rank["title"],
                            "xp": int(row["xp"]),
                            "pvp_rating": int(row["pvp_rating"]),
                            "pvp_matches": int(stats["pvp_matches"]),
                            "pvp_wins": int(stats["pvp_wins"]),
                            "pvp_losses": int(stats["pvp_losses"]),
                            "pvp_draws": int(stats["pvp_draws"]),
                            "is_current": bool(identify_current and row["client_id"] == client_id),
                        }
                    )
                entries.sort(
                    key=lambda item: (
                        -item["xp"],
                        -item["pvp_rating"],
                        item["nickname"].lower(),
                    )
                )
                for index, entry in enumerate(entries, start=1):
                    entry["position"] = index
                your_position = next(
                    (entry["position"] for entry in entries if entry["is_current"]),
                    None,
                )
                return {
                    "client_id": client_id,
                    "total_players": len(entries),
                    "your_position": your_position,
                    "entries": entries,
                }
        except sqlite3.Error as exc:
            raise StorageError() from exc
