"""Атомарные пользовательские лимиты и дневной бюджет сервиса в SQLite."""

from __future__ import annotations

import hashlib
import math
import os
import sqlite3
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from ..config import Settings
from ..storage import Database, StorageError


class ReliabilityError(RuntimeError):
    """Базовая ошибка защитных механизмов Day 34."""


class RateLimitExceededError(ReliabilityError):
    def __init__(
        self,
        *,
        limit: int,
        window_seconds: int,
        retry_after_seconds: float,
    ) -> None:
        self.limit = limit
        self.window_seconds = window_seconds
        self.retry_after_seconds = max(0.0, float(retry_after_seconds))
        super().__init__(
            f"Превышен лимит запросов: {limit} за {window_seconds} с. "
            f"Повторите попытку через {max(1, math.ceil(self.retry_after_seconds))} с."
        )


class BudgetExceededError(ReliabilityError):
    def __init__(
        self,
        *,
        budget: float,
        spent: float,
        currency: str,
        unknown_cost_calls: int = 0,
        reserved_cost: float = 0.0,
        required_cost: float | None = None,
    ) -> None:
        self.budget = budget
        self.spent = spent
        self.currency = currency
        self.unknown_cost_calls = unknown_cost_calls
        self.reserved_cost = reserved_cost
        self.required_cost = required_cost
        unknown_note = (
            f" Стоимость {unknown_cost_calls} вызовов неизвестна."
            if unknown_cost_calls > 0
            else ""
        )
        if required_cost is not None:
            available = max(0.0, budget - spent - reserved_cost)
            message = (
                f"Дневной бюджет сервиса недостаточен: требуется "
                f"{required_cost:.6f} {currency}, доступно {available:.6f} "
                f"{currency} (бюджет {budget:.6f}, израсходовано {spent:.6f}, "
                f"зарезервировано {reserved_cost:.6f}). "
                "Новые AI-запросы временно недоступны."
            )
        else:
            message = (
                f"Дневной бюджет сервиса исчерпан: {spent:.6f} {currency} "
                f"из {budget:.6f} {currency}. Новые AI-запросы временно недоступны."
            )
        super().__init__(message + unknown_note)


@dataclass(frozen=True)
class RateLimitDecision:
    allowed: bool
    limit: int
    remaining: int
    window_seconds: int
    retry_after_seconds: float = 0.0
    disabled: bool = False


@dataclass(frozen=True)
class BudgetStatus:
    day: str
    currency: str
    budget: float | None
    spent_cost: float
    known_cost_calls: int
    unknown_cost_calls: int
    exhausted: bool
    reserved_cost: float = 0.0


class LimitsService:
    def __init__(
        self,
        database: Database,
        settings: Settings,
        *,
        metrics: Any = None,
        clock: Any = time.time,
    ) -> None:
        self._db = database
        self._settings = settings
        self._metrics = metrics
        self._clock = clock
        self._holds_ready = False

    @staticmethod
    def _holds_table_sql() -> str:
        return """
        CREATE TABLE IF NOT EXISTS daily_budget_holds (
            id TEXT PRIMARY KEY,
            day TEXT NOT NULL,
            currency TEXT NOT NULL,
            reserved_cost REAL NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('reserved', 'committed', 'released')),
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        )
        """

    def _ensure_holds_table(self) -> None:
        """Совместимость с уже существующей v3-БД без таблицы резервов."""
        if self._holds_ready:
            return
        try:
            with self._db.transaction() as connection:
                connection.execute(self._holds_table_sql())
                connection.execute(
                    "CREATE INDEX IF NOT EXISTS idx_daily_budget_holds_day_status "
                    "ON daily_budget_holds (day, currency, status)"
                )
            self._holds_ready = True
        except (sqlite3.Error, StorageError) as exc:
            raise ReliabilityError("Ошибка хранилища бюджета.") from exc

    @staticmethod
    def _hash_user_key(user_key: str | None) -> str:
        raw = (user_key or "anonymous").strip() or "anonymous"
        return "u:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]

    @staticmethod
    def _day(now: float) -> str:
        return datetime.fromtimestamp(now, tz=timezone.utc).strftime("%Y-%m-%d")

    def _consume_window(
        self,
        *,
        client_key: str,
        limit: int,
        window: int,
        current: float,
    ) -> RateLimitDecision:
        if limit <= 0:
            return RateLimitDecision(
                allowed=True,
                limit=0,
                remaining=0,
                window_seconds=window,
                disabled=True,
            )
        window_start = int(current // window) * window
        try:
            with self._db.transaction() as connection:
                connection.execute(
                    "DELETE FROM request_rate_limits WHERE window_start < ?",
                    (window_start - window * 2,),
                )
                row = connection.execute(
                    """
                    SELECT request_count FROM request_rate_limits
                    WHERE client_key = ? AND window_start = ?
                    """,
                    (client_key, window_start),
                ).fetchone()
                count = int(row["request_count"]) if row is not None else 0
                if count >= limit:
                    retry_after = (window_start + window) - current
                    return RateLimitDecision(
                        allowed=False,
                        limit=limit,
                        remaining=0,
                        window_seconds=window,
                        retry_after_seconds=max(0.0, retry_after),
                    )
                connection.execute(
                    """
                    INSERT INTO request_rate_limits
                        (client_key, window_start, request_count, updated_at)
                    VALUES (?, ?, 1, ?)
                    ON CONFLICT(client_key, window_start) DO UPDATE SET
                        request_count = request_count + 1,
                        updated_at = excluded.updated_at
                    """,
                    (client_key, window_start, current),
                )
                return RateLimitDecision(
                    allowed=True,
                    limit=limit,
                    remaining=max(0, limit - count - 1),
                    window_seconds=window,
                )
        except (sqlite3.Error, StorageError) as exc:
            raise ReliabilityError("Ошибка хранилища лимитов.") from exc

    def consume_user_request(
        self,
        user_key: str | None,
        *,
        now: float | None = None,
    ) -> RateLimitDecision:
        """Атомарно увеличивает счётчик пользователя в текущем окне."""
        return self._consume_window(
            client_key=self._hash_user_key(user_key),
            limit=int(self._settings.user_rate_limit_requests),
            window=int(self._settings.user_rate_limit_window_seconds),
            current=float(self._clock() if now is None else now),
        )

    def consume_academy_mutation(
        self,
        user_key: str | None,
        *,
        now: float | None = None,
    ) -> RateLimitDecision:
        """Отдельное окно для изменяющих Academy-запросов (не пересекается с AI)."""
        raw = (user_key or "anonymous").strip() or "anonymous"
        client_key = "a:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]
        return self._consume_window(
            client_key=client_key,
            limit=int(self._settings.academy_mutation_rate_limit_requests),
            window=int(self._settings.academy_mutation_rate_limit_window_seconds),
            current=float(self._clock() if now is None else now),
        )

    def _consume_scoped(
        self,
        *,
        namespace: str,
        raw_key: str | None,
        limit: int,
        window: int,
        now: float | None = None,
    ) -> RateLimitDecision:
        raw = (raw_key or "unknown").strip() or "unknown"
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]
        return self._consume_window(
            client_key=f"{namespace}:{digest}",
            limit=int(limit),
            window=int(window),
            current=float(self._clock() if now is None else now),
        )

    def consume_registration(
        self,
        ip_key: str | None,
        *,
        now: float | None = None,
    ) -> RateLimitDecision:
        """Лимит регистрации по IP до ресурсоёмкой scrypt-операции."""
        return self._consume_scoped(
            namespace="reg",
            raw_key=ip_key,
            limit=int(self._settings.registration_rate_limit_requests),
            window=int(self._settings.registration_rate_limit_window_seconds),
            now=now,
        )

    def consume_public_request(
        self,
        ip_key: str | None,
        *,
        now: float | None = None,
    ) -> RateLimitDecision:
        """Лимит публичных/неаутентифицированных endpoint по IP."""
        return self._consume_scoped(
            namespace="pub",
            raw_key=ip_key,
            limit=int(self._settings.public_rate_limit_requests),
            window=int(self._settings.public_rate_limit_window_seconds),
            now=now,
        )

    def consume_auth_attempt(
        self,
        ip_key: str | None,
        *,
        now: float | None = None,
    ) -> RateLimitDecision:
        """Лимит попыток обращения к приватным endpoint до проверки credential."""
        return self._consume_scoped(
            namespace="auth",
            raw_key=ip_key,
            limit=int(self._settings.auth_rate_limit_requests),
            window=int(self._settings.auth_rate_limit_window_seconds),
            now=now,
        )

    def consume_pvp_ticket_profile(
        self,
        client_id: str | None,
        *,
        now: float | None = None,
    ) -> RateLimitDecision:
        return self._consume_scoped(
            namespace="pvp-ticket-profile",
            raw_key=client_id,
            limit=int(self._settings.pvp_ticket_rate_limit_requests),
            window=int(self._settings.pvp_ticket_rate_limit_window_seconds),
            now=now,
        )

    def consume_pvp_ticket_ip(
        self,
        ip_key: str | None,
        *,
        now: float | None = None,
    ) -> RateLimitDecision:
        return self._consume_scoped(
            namespace="pvp-ticket-ip",
            raw_key=ip_key,
            limit=int(self._settings.pvp_ticket_ip_rate_limit_requests),
            window=int(self._settings.pvp_ticket_rate_limit_window_seconds),
            now=now,
        )

    def consume_pvp_room_create(
        self,
        client_id: str | None,
        ip_key: str | None = None,
        *,
        now: float | None = None,
    ) -> RateLimitDecision:
        window = int(self._settings.pvp_room_rate_limit_window_seconds)
        profile_decision = self._consume_scoped(
            namespace="pvp-room-profile",
            raw_key=client_id,
            limit=int(self._settings.pvp_room_create_rate_limit_requests),
            window=window,
            now=now,
        )
        if not profile_decision.allowed:
            return profile_decision
        # Общий IP-лимит создания комнат мягче профильного, но ограничивает флуд.
        ip_limit = max(1, int(self._settings.pvp_room_create_rate_limit_requests) * 4)
        return self._consume_scoped(
            namespace="pvp-room-ip",
            raw_key=ip_key,
            limit=ip_limit,
            window=window,
            now=now,
        )

    def consume_pvp_ws_connect(
        self,
        ip_key: str | None,
        *,
        now: float | None = None,
    ) -> RateLimitDecision:
        return self._consume_scoped(
            namespace="pvp-ws",
            raw_key=ip_key,
            limit=int(self._settings.pvp_ws_connect_rate_limit_requests),
            window=int(self._settings.pvp_ws_connect_rate_limit_window_seconds),
            now=now,
        )

    def get_budget_status(self, *, now: float | None = None) -> BudgetStatus:
        self._ensure_holds_table()
        current = float(self._clock() if now is None else now)
        day = self._day(current)
        currency = self._settings.service_daily_budget_currency.strip() or "USD"
        budget = self._settings.service_daily_budget
        try:
            with self._db.connection() as connection:
                row = connection.execute(
                    """
                    SELECT spent_cost, known_cost_calls
                    FROM daily_budget_usage
                    WHERE day = ? AND currency = ?
                    """,
                    (day, currency),
                ).fetchone()
                unknown_row = connection.execute(
                    """
                    SELECT COALESCE(SUM(unknown_cost_calls), 0) AS unknown_calls
                    FROM daily_budget_usage
                    WHERE day = ?
                    """,
                    (day,),
                ).fetchone()
                reserved_row = connection.execute(
                    """
                    SELECT COALESCE(SUM(reserved_cost), 0) AS reserved_cost
                    FROM daily_budget_holds
                    WHERE day = ? AND currency = ? AND status = 'reserved'
                    """,
                    (day, currency),
                ).fetchone()
        except sqlite3.Error as exc:
            raise ReliabilityError("Ошибка хранилища бюджета.") from exc
        spent = float(row["spent_cost"]) if row is not None else 0.0
        known_calls = int(row["known_cost_calls"]) if row is not None else 0
        unknown_calls = int(unknown_row["unknown_calls"]) if unknown_row is not None else 0
        reserved = (
            float(reserved_row["reserved_cost"]) if reserved_row is not None else 0.0
        )
        exhausted = bool(budget is not None and (spent + reserved) >= budget - 1e-12)
        return BudgetStatus(
            day=day,
            currency=currency,
            budget=budget,
            spent_cost=spent,
            known_cost_calls=known_calls,
            unknown_cost_calls=unknown_calls,
            exhausted=exhausted,
            reserved_cost=reserved,
        )

    def assert_budget_available(self, *, now: float | None = None) -> BudgetStatus:
        status = self.get_budget_status(now=now)
        if status.exhausted:
            if self._metrics is not None:
                self._metrics.budget_limit_rejections_total.inc()
            raise BudgetExceededError(
                budget=float(status.budget or 0.0),
                spent=status.spent_cost,
                currency=status.currency,
                unknown_cost_calls=status.unknown_cost_calls,
                reserved_cost=status.reserved_cost,
            )
        return status

    def reserve_budget(
        self,
        estimated_cost: float | None,
        currency: str | None,
        *,
        now: float | None = None,
        reservation_ttl_seconds: float = 600.0,
    ) -> str | None:
        """Атомарно резервирует известную ожидаемую стоимость до вызова модели."""
        budget = self._settings.service_daily_budget
        configured_currency = self._settings.service_daily_budget_currency.strip() or "USD"
        if budget is None:
            return None
        self._ensure_holds_table()
        if (
            estimated_cost is None
            or currency is None
            or currency != configured_currency
            or not math.isfinite(float(estimated_cost))
            or float(estimated_cost) < 0
        ):
            # Неизвестную стоимость не считаем нулевой и не резервируем как 0.
            return None
        cost = float(estimated_cost)
        current = float(self._clock() if now is None else now)
        day = self._day(current)
        hold_id = uuid.uuid4().hex
        try:
            with self._db.transaction() as connection:
                connection.execute(
                    """
                    UPDATE daily_budget_holds
                    SET status = 'released', updated_at = ?
                    WHERE status = 'reserved' AND created_at < ?
                    """,
                    (current, current - max(1.0, reservation_ttl_seconds)),
                )
                spent_row = connection.execute(
                    """
                    SELECT spent_cost FROM daily_budget_usage
                    WHERE day = ? AND currency = ?
                    """,
                    (day, configured_currency),
                ).fetchone()
                spent = float(spent_row["spent_cost"]) if spent_row is not None else 0.0
                reserved_row = connection.execute(
                    """
                    SELECT COALESCE(SUM(reserved_cost), 0) AS reserved_cost
                    FROM daily_budget_holds
                    WHERE day = ? AND currency = ? AND status = 'reserved'
                    """,
                    (day, configured_currency),
                ).fetchone()
                reserved = (
                    float(reserved_row["reserved_cost"])
                    if reserved_row is not None
                    else 0.0
                )
                available = budget - spent - reserved
                if cost > available + 1e-12:
                    if self._metrics is not None:
                        self._metrics.budget_limit_rejections_total.inc()
                    unknown_row = connection.execute(
                        "SELECT COALESCE(SUM(unknown_cost_calls), 0) AS unknown_calls "
                        "FROM daily_budget_usage WHERE day = ?",
                        (day,),
                    ).fetchone()
                    raise BudgetExceededError(
                        budget=float(budget),
                        spent=spent,
                        currency=configured_currency,
                        unknown_cost_calls=(
                            int(unknown_row["unknown_calls"]) if unknown_row is not None else 0
                        ),
                        reserved_cost=reserved,
                        required_cost=cost,
                    )
                connection.execute(
                    """
                    INSERT INTO daily_budget_holds
                        (id, day, currency, reserved_cost, status, created_at, updated_at)
                    VALUES (?, ?, ?, ?, 'reserved', ?, ?)
                    """,
                    (hold_id, day, configured_currency, cost, current, current),
                )
        except BudgetExceededError:
            raise
        except sqlite3.Error as exc:
            raise ReliabilityError("Ошибка хранилища бюджета.") from exc
        return hold_id

    def release_budget_reservation(
        self,
        hold_id: str | None,
        *,
        now: float | None = None,
    ) -> None:
        if not hold_id:
            return
        self._ensure_holds_table()
        current = float(self._clock() if now is None else now)
        try:
            with self._db.transaction() as connection:
                connection.execute(
                    """
                    UPDATE daily_budget_holds
                    SET status = 'released', updated_at = ?
                    WHERE id = ? AND status = 'reserved'
                    """,
                    (current, hold_id),
                )
        except sqlite3.Error as exc:
            raise ReliabilityError("Ошибка хранилища бюджета.") from exc

    def settle_cancelled_reservation(
        self,
        hold_id: str | None,
        *,
        now: float | None = None,
    ) -> bool:
        """Консервативно закрывает резерв отменённого после старта вызова запроса.

        Резерв переводится в committed, его ожидаемая стоимость списывается в spent_cost,
        а вызов учитывается в unknown_cost_calls: неизвестная стоимость не считается нулевой
        и не позволяет бесконечно обходить дневной бюджет отменой запросов.
        Повторный вызов идемпотентен и не списывает дважды.
        """
        if not hold_id:
            return False
        self._ensure_holds_table()
        current = float(self._clock() if now is None else now)
        day = self._day(current)
        try:
            with self._db.transaction() as connection:
                hold = connection.execute(
                    "SELECT * FROM daily_budget_holds WHERE id = ?",
                    (hold_id,),
                ).fetchone()
                if hold is None or hold["status"] != "reserved":
                    return False
                estimated_cost = float(hold["reserved_cost"])
                currency = str(hold["currency"])
                cursor = connection.execute(
                    "UPDATE daily_budget_holds SET status = 'committed', updated_at = ? "
                    "WHERE id = ? AND status = 'reserved'",
                    (current, hold_id),
                )
                if cursor.rowcount != 1:
                    return False
                connection.execute(
                    """
                    INSERT INTO daily_budget_usage
                        (day, currency, spent_cost, known_cost_calls,
                         unknown_cost_calls, updated_at)
                    VALUES (?, ?, ?, 0, 1, ?)
                    ON CONFLICT(day, currency) DO UPDATE SET
                        spent_cost = spent_cost + excluded.spent_cost,
                        unknown_cost_calls = unknown_cost_calls + excluded.unknown_cost_calls,
                        updated_at = excluded.updated_at
                    """,
                    (day, currency, estimated_cost, current),
                )
                return True
        except sqlite3.Error as exc:
            raise ReliabilityError("Ошибка хранилища бюджета.") from exc

    def commit_budget_reservation(
        self,
        hold_id: str | None,
        estimated_cost: float | None,
        currency: str | None,
        *,
        now: float | None = None,
    ) -> None:
        """Закрывает резерв фактической стоимостью; при отсутствии usage освобождает его."""
        if not hold_id:
            return
        self._ensure_holds_table()
        current = float(self._clock() if now is None else now)
        day = self._day(current)
        try:
            with self._db.transaction() as connection:
                hold = connection.execute(
                    "SELECT * FROM daily_budget_holds WHERE id = ?",
                    (hold_id,),
                ).fetchone()
                if hold is None or hold["status"] != "reserved":
                    if estimated_cost is not None and currency:
                        self._upsert_known_cost(
                            connection,
                            day=day,
                            currency=currency,
                            cost=float(estimated_cost),
                            now=current,
                        )
                    return
                if (
                    estimated_cost is None
                    or not currency
                    or not math.isfinite(float(estimated_cost))
                ):
                    connection.execute(
                        "UPDATE daily_budget_holds SET status = 'released', updated_at = ? "
                        "WHERE id = ?",
                        (current, hold_id),
                    )
                    connection.execute(
                        """
                        INSERT INTO daily_budget_usage
                            (day, currency, spent_cost, known_cost_calls,
                             unknown_cost_calls, updated_at)
                        VALUES (?, '', 0, 0, 1, ?)
                        ON CONFLICT(day, currency) DO UPDATE SET
                            unknown_cost_calls = unknown_cost_calls + 1,
                            updated_at = excluded.updated_at
                        """,
                        (day, current),
                    )
                    return
                actual = float(estimated_cost)
                connection.execute(
                    "UPDATE daily_budget_holds SET status = 'committed', "
                    "reserved_cost = ?, updated_at = ? WHERE id = ?",
                    (actual, current, hold_id),
                )
                self._upsert_known_cost(
                    connection,
                    day=day,
                    currency=currency,
                    cost=actual,
                    now=current,
                )
        except sqlite3.Error as exc:
            raise ReliabilityError("Ошибка хранилища бюджета.") from exc

    @staticmethod
    def _upsert_known_cost(
        connection: sqlite3.Connection,
        *,
        day: str,
        currency: str,
        cost: float,
        now: float,
    ) -> None:
        connection.execute(
            """
            INSERT INTO daily_budget_usage
                (day, currency, spent_cost, known_cost_calls,
                 unknown_cost_calls, updated_at)
            VALUES (?, ?, ?, 1, 0, ?)
            ON CONFLICT(day, currency) DO UPDATE SET
                spent_cost = spent_cost + excluded.spent_cost,
                known_cost_calls = known_cost_calls + 1,
                updated_at = excluded.updated_at
            """,
            (day, currency, cost, now),
        )

    def record_model_cost(
        self,
        estimated_cost: float | None,
        currency: str | None,
        *,
        now: float | None = None,
    ) -> None:
        """Атомарно учитывает известную стоимость или помечает её как неизвестную."""
        current = float(self._clock() if now is None else now)
        day = self._day(current)
        try:
            with self._db.transaction() as connection:
                connection.execute(
                    "DELETE FROM daily_budget_usage WHERE day < ?",
                    (self._day(current - 14 * 24 * 3600),),
                )
                if (
                    estimated_cost is None
                    or not currency
                    or not math.isfinite(float(estimated_cost))
                ):
                    connection.execute(
                        """
                        INSERT INTO daily_budget_usage
                            (day, currency, spent_cost, known_cost_calls,
                             unknown_cost_calls, updated_at)
                        VALUES (?, '', 0, 0, 1, ?)
                        ON CONFLICT(day, currency) DO UPDATE SET
                            unknown_cost_calls = unknown_cost_calls + 1,
                            updated_at = excluded.updated_at
                        """,
                        (day, current),
                    )
                    return
                self._upsert_known_cost(
                    connection,
                    day=day,
                    currency=currency,
                    cost=float(estimated_cost),
                    now=current,
                )
        except sqlite3.Error as exc:
            raise ReliabilityError("Ошибка хранилища бюджета.") from exc
