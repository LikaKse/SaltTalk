"""SQLite-хранилище подробной телеметрии SaltTalk (без пользовательских текстов)."""

from __future__ import annotations

import json
import sqlite3
import uuid
from typing import Any

from ..storage import Database, StorageError


class TelemetryRepository:
    def __init__(self, database: Database) -> None:
        self._db = database

    def insert_model_call(
        self,
        *,
        request_id: str,
        created_at: float,
        operation: str,
        provider: str,
        model: str,
        is_mock: bool,
        attempt: int,
        duration_seconds: float,
        status: str,
        error_type: str | None,
        error_stage: str | None,
        input_tokens: int | None,
        output_tokens: int | None,
        total_tokens: int | None,
        usage_source: str,
        estimated_cost: float | None,
        currency: str | None,
        pricing_source: str,
        test_event: bool,
        synthetic_label: str | None,
    ) -> str:
        record_id = uuid.uuid4().hex
        try:
            with self._db.transaction() as connection:
                connection.execute(
                    """
                    INSERT INTO telemetry_model_calls
                        (id, request_id, created_at, operation, provider, model,
                         is_mock, attempt, duration_seconds, status, error_type,
                         error_stage, input_tokens, output_tokens, total_tokens,
                         usage_source, estimated_cost, currency, pricing_source,
                         test_event, synthetic_label)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        record_id,
                        request_id,
                        created_at,
                        operation,
                        provider,
                        model,
                        int(is_mock),
                        attempt,
                        duration_seconds,
                        status,
                        error_type,
                        error_stage,
                        input_tokens,
                        output_tokens,
                        total_tokens,
                        usage_source,
                        estimated_cost,
                        currency,
                        pricing_source,
                        int(test_event),
                        synthetic_label,
                    ),
                )
        except sqlite3.Error as exc:
            raise StorageError() from exc
        return record_id

    def insert_tool_call(
        self,
        *,
        request_id: str,
        created_at: float,
        tool: str,
        status: str,
        duration_seconds: float,
        error_code: str | None,
        error_stage: str | None,
        test_event: bool,
        synthetic_label: str | None,
    ) -> str:
        record_id = uuid.uuid4().hex
        try:
            with self._db.transaction() as connection:
                connection.execute(
                    """
                    INSERT INTO telemetry_tool_calls
                        (id, request_id, created_at, tool, status, duration_seconds,
                         error_code, error_stage, test_event, synthetic_label)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        record_id,
                        request_id,
                        created_at,
                        tool,
                        status,
                        duration_seconds,
                        error_code,
                        error_stage,
                        int(test_event),
                        synthetic_label,
                    ),
                )
        except sqlite3.Error as exc:
            raise StorageError() from exc
        return record_id

    def insert_request(
        self,
        *,
        request_id: str,
        created_at: float,
        operation: str,
        provider: str,
        model: str,
        is_mock: bool,
        status: str,
        http_status: int | None,
        error_stage: str | None,
        error_type: str | None,
        duration_seconds: float,
        model_duration_seconds: float | None,
        input_tokens: int | None,
        output_tokens: int | None,
        total_tokens: int | None,
        usage_source: str,
        estimated_cost: float | None,
        currency: str | None,
        pricing_source: str,
        retry_count: int,
        retry_outcome: str | None,
        tool_call_count: int,
        test_event: bool,
        synthetic_label: str | None,
    ) -> str:
        try:
            with self._db.transaction() as connection:
                connection.execute(
                    """
                    INSERT OR REPLACE INTO telemetry_requests
                        (id, created_at, operation, provider, model, is_mock, status,
                         http_status, error_stage, error_type, duration_seconds,
                         model_duration_seconds, input_tokens, output_tokens, total_tokens,
                         usage_source, estimated_cost, currency, pricing_source,
                         retry_count, retry_outcome, tool_call_count, test_event,
                         synthetic_label)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        request_id,
                        created_at,
                        operation,
                        provider,
                        model,
                        int(is_mock),
                        status,
                        http_status,
                        error_stage,
                        error_type,
                        duration_seconds,
                        model_duration_seconds,
                        input_tokens,
                        output_tokens,
                        total_tokens,
                        usage_source,
                        estimated_cost,
                        currency,
                        pricing_source,
                        retry_count,
                        retry_outcome,
                        tool_call_count,
                        int(test_event),
                        synthetic_label,
                    ),
                )
        except sqlite3.Error as exc:
            raise StorageError() from exc
        return request_id

    def insert_alert(
        self,
        *,
        alert_type: str,
        triggered_at: float,
        window_start: float,
        window_end: float,
        actual_value: float | None,
        threshold: float | None,
        currency: str | None,
        message: str,
        details: dict[str, Any],
        delivery_status: str,
        delivery_error: str | None,
        dedupe_key: str,
        test_event: bool,
    ) -> dict[str, Any] | None:
        """Вставляет алерт; при дубликате dedupe_key возвращает None."""
        record_id = uuid.uuid4().hex
        details_json = json.dumps(details, ensure_ascii=False, separators=(",", ":"))
        try:
            with self._db.transaction() as connection:
                cursor = connection.execute(
                    """
                    INSERT OR IGNORE INTO telemetry_alerts
                        (id, alert_type, triggered_at, window_start, window_end,
                         actual_value, threshold, currency, message, details_json,
                         delivery_status, delivery_error, dedupe_key, test_event)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        record_id,
                        alert_type,
                        triggered_at,
                        window_start,
                        window_end,
                        actual_value,
                        threshold,
                        currency,
                        message,
                        details_json,
                        delivery_status,
                        delivery_error,
                        dedupe_key,
                        int(test_event),
                    ),
                )
                if cursor.rowcount == 0:
                    return None
        except sqlite3.Error as exc:
            raise StorageError() from exc
        return {
            "id": record_id,
            "alert_type": alert_type,
            "triggered_at": triggered_at,
            "window_start": window_start,
            "window_end": window_end,
            "actual_value": actual_value,
            "threshold": threshold,
            "currency": currency,
            "message": message,
            "details": details,
            "delivery_status": delivery_status,
            "delivery_error": delivery_error,
            "dedupe_key": dedupe_key,
            "test_event": bool(test_event),
        }

    def update_alert_delivery(
        self,
        alert_id: str,
        *,
        delivery_status: str,
        delivery_error: str | None,
    ) -> None:
        try:
            with self._db.transaction() as connection:
                connection.execute(
                    """
                    UPDATE telemetry_alerts
                    SET delivery_status = ?, delivery_error = ?
                    WHERE id = ?
                    """,
                    (delivery_status, delivery_error, alert_id),
                )
        except sqlite3.Error as exc:
            raise StorageError() from exc

    def insert_report(
        self,
        *,
        report_type: str,
        created_at: float,
        period_start: float,
        period_end: float,
        payload: dict[str, Any],
        delivery_status: str,
        delivery_error: str | None,
        test_event: bool,
    ) -> dict[str, Any]:
        record_id = uuid.uuid4().hex
        payload_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        try:
            with self._db.transaction() as connection:
                connection.execute(
                    """
                    INSERT INTO telemetry_reports
                        (id, report_type, created_at, period_start, period_end,
                         payload_json, delivery_status, delivery_error, test_event)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        record_id,
                        report_type,
                        created_at,
                        period_start,
                        period_end,
                        payload_json,
                        delivery_status,
                        delivery_error,
                        int(test_event),
                    ),
                )
        except sqlite3.Error as exc:
            raise StorageError() from exc
        return {
            "id": record_id,
            "report_type": report_type,
            "created_at": created_at,
            "period_start": period_start,
            "period_end": period_end,
            "payload": payload,
            "delivery_status": delivery_status,
            "delivery_error": delivery_error,
            "test_event": bool(test_event),
        }

    @staticmethod
    def _test_filter(include_test: bool) -> str:
        return "" if include_test else " AND test_event = 0"

    def _where_period(self, include_test: bool) -> str:
        return (
            "WHERE created_at >= ? AND created_at <= ?"
            + self._test_filter(include_test)
        )

    def request_aggregate(
        self,
        start: float,
        end: float,
        *,
        include_test: bool = False,
    ) -> dict[str, Any]:
        try:
            with self._db.connection() as connection:
                row = connection.execute(
                    f"""
                    SELECT
                        COUNT(*) AS requests_count,
                        SUM(CASE WHEN status = 'error' THEN 1 ELSE 0 END) AS errors_count,
                        AVG(duration_seconds) AS avg_duration_seconds,
                        MAX(duration_seconds) AS max_duration_seconds,
                        SUM(retry_count) AS retry_attempts,
                        SUM(CASE WHEN retry_outcome = 'success' THEN 1 ELSE 0 END) AS retry_successes,
                        SUM(CASE WHEN retry_outcome = 'failure' THEN 1 ELSE 0 END) AS retry_failures,
                        SUM(tool_call_count) AS tool_call_count
                    FROM telemetry_requests
                    {self._where_period(include_test)}
                    """,
                    (start, end),
                ).fetchone()
        except sqlite3.Error as exc:
            raise StorageError() from exc
        if row is None:
            return {}
        return {
            "requests_count": int(row["requests_count"] or 0),
            "errors_count": int(row["errors_count"] or 0),
            "avg_duration_seconds": row["avg_duration_seconds"],
            "max_duration_seconds": row["max_duration_seconds"],
            "retry_attempts": int(row["retry_attempts"] or 0),
            "retry_successes": int(row["retry_successes"] or 0),
            "retry_failures": int(row["retry_failures"] or 0),
            "tool_call_count": int(row["tool_call_count"] or 0),
        }

    def model_aggregate(
        self,
        start: float,
        end: float,
        *,
        include_test: bool = False,
    ) -> dict[str, Any]:
        try:
            with self._db.connection() as connection:
                row = connection.execute(
                    f"""
                    SELECT
                        COUNT(*) AS calls_count,
                        SUM(CASE WHEN status = 'error' THEN 1 ELSE 0 END) AS errors_count,
                        AVG(duration_seconds) AS avg_duration_seconds,
                        MAX(duration_seconds) AS max_duration_seconds,
                        SUM(input_tokens) AS input_tokens,
                        COUNT(input_tokens) AS input_tokens_count,
                        SUM(output_tokens) AS output_tokens,
                        COUNT(output_tokens) AS output_tokens_count,
                        SUM(total_tokens) AS total_tokens,
                        COUNT(total_tokens) AS total_tokens_count,
                        SUM(CASE WHEN usage_source = 'unavailable' THEN 1 ELSE 0 END)
                            AS usage_unavailable_calls,
                        SUM(CASE WHEN estimated_cost IS NULL THEN 1 ELSE 0 END)
                            AS cost_unavailable_calls,
                        COUNT(estimated_cost) AS cost_available_calls,
                        SUM(CASE WHEN attempt > 1 THEN 1 ELSE 0 END) AS retry_attempts,
                        COUNT(DISTINCT CASE WHEN attempt > 1 THEN request_id END)
                            AS retried_requests
                    FROM telemetry_model_calls
                    {self._where_period(include_test)}
                    """,
                    (start, end),
                ).fetchone()
                cost_rows = connection.execute(
                    f"""
                    SELECT currency, SUM(estimated_cost) AS estimated_cost,
                           COUNT(*) AS calls_count
                    FROM telemetry_model_calls
                    WHERE created_at >= ? AND created_at <= ?
                      AND estimated_cost IS NOT NULL AND currency IS NOT NULL
                      {self._test_filter(include_test)}
                    GROUP BY currency
                    ORDER BY currency
                    """,
                    (start, end),
                ).fetchall()
        except sqlite3.Error as exc:
            raise StorageError() from exc
        if row is None:
            return {}
        costs = [
            {
                "currency": cost_row["currency"],
                "estimated_cost": cost_row["estimated_cost"],
                "calls_count": int(cost_row["calls_count"] or 0),
            }
            for cost_row in cost_rows
        ]
        return {
            "calls_count": int(row["calls_count"] or 0),
            "errors_count": int(row["errors_count"] or 0),
            "avg_duration_seconds": row["avg_duration_seconds"],
            "max_duration_seconds": row["max_duration_seconds"],
            "input_tokens": row["input_tokens"],
            "input_tokens_count": int(row["input_tokens_count"] or 0),
            "output_tokens": row["output_tokens"],
            "output_tokens_count": int(row["output_tokens_count"] or 0),
            "total_tokens": row["total_tokens"],
            "total_tokens_count": int(row["total_tokens_count"] or 0),
            "usage_unavailable_calls": int(row["usage_unavailable_calls"] or 0),
            "cost_unavailable_calls": int(row["cost_unavailable_calls"] or 0),
            "cost_available_calls": int(row["cost_available_calls"] or 0),
            "retry_attempts": int(row["retry_attempts"] or 0),
            "retried_requests": int(row["retried_requests"] or 0),
            "costs": costs,
        }

    def tool_aggregate(
        self,
        start: float,
        end: float,
        *,
        include_test: bool = False,
    ) -> dict[str, Any]:
        try:
            with self._db.connection() as connection:
                rows = connection.execute(
                    f"""
                    SELECT tool,
                           COUNT(*) AS calls,
                           SUM(CASE WHEN status = 'ok' THEN 1 ELSE 0 END) AS successes,
                           SUM(CASE WHEN status = 'error' THEN 1 ELSE 0 END) AS errors,
                           SUM(CASE WHEN status = 'pending_confirmation' THEN 1 ELSE 0 END)
                               AS pending,
                           AVG(duration_seconds) AS avg_duration_seconds,
                           MAX(duration_seconds) AS max_duration_seconds
                    FROM telemetry_tool_calls
                    {self._where_period(include_test)}
                    GROUP BY tool
                    ORDER BY calls DESC, tool ASC
                    """,
                    (start, end),
                ).fetchall()
                error_rows = connection.execute(
                    f"""
                    SELECT tool, COALESCE(error_code, 'unknown') AS error_code,
                           COUNT(*) AS errors
                    FROM telemetry_tool_calls
                    WHERE created_at >= ? AND created_at <= ? AND status = 'error'
                      {self._test_filter(include_test)}
                    GROUP BY tool, COALESCE(error_code, 'unknown')
                    ORDER BY errors DESC, tool ASC
                    """,
                    (start, end),
                ).fetchall()
        except sqlite3.Error as exc:
            raise StorageError() from exc
        error_breakdown: dict[str, dict[str, int]] = {}
        for error_row in error_rows:
            error_breakdown.setdefault(error_row["tool"], {})[
                error_row["error_code"]
            ] = int(error_row["errors"] or 0)
        items = []
        for row in rows:
            tool = row["tool"]
            items.append(
                {
                    "tool": tool,
                    "calls": int(row["calls"] or 0),
                    "successes": int(row["successes"] or 0),
                    "errors": int(row["errors"] or 0),
                    "pending_confirmation": int(row["pending"] or 0),
                    "avg_duration_seconds": row["avg_duration_seconds"],
                    "max_duration_seconds": row["max_duration_seconds"],
                    "errors_by_code": error_breakdown.get(tool, {}),
                }
            )
        return {"items": items}

    def error_aggregate(
        self,
        start: float,
        end: float,
        *,
        include_test: bool = False,
    ) -> dict[str, Any]:
        try:
            with self._db.connection() as connection:
                request_rows = connection.execute(
                    f"""
                    SELECT COALESCE(error_stage, 'unknown') AS stage,
                           COALESCE(error_type, 'unknown') AS error_type,
                           COUNT(*) AS count
                    FROM telemetry_requests
                    WHERE created_at >= ? AND created_at <= ? AND status = 'error'
                      {self._test_filter(include_test)}
                    GROUP BY COALESCE(error_stage, 'unknown'),
                             COALESCE(error_type, 'unknown')
                    ORDER BY count DESC
                    """,
                    (start, end),
                ).fetchall()
                model_rows = connection.execute(
                    f"""
                    SELECT COALESCE(error_stage, 'unknown') AS stage,
                           COALESCE(error_type, 'unknown') AS error_type,
                           COUNT(*) AS count
                    FROM telemetry_model_calls
                    WHERE created_at >= ? AND created_at <= ? AND status = 'error'
                      {self._test_filter(include_test)}
                    GROUP BY COALESCE(error_stage, 'unknown'),
                             COALESCE(error_type, 'unknown')
                    ORDER BY count DESC
                    """,
                    (start, end),
                ).fetchall()
                tool_rows = connection.execute(
                    f"""
                    SELECT COALESCE(error_stage, 'tool_execution') AS stage,
                           COALESCE(error_code, 'unknown') AS error_code,
                           COUNT(*) AS count
                    FROM telemetry_tool_calls
                    WHERE created_at >= ? AND created_at <= ? AND status = 'error'
                      {self._test_filter(include_test)}
                    GROUP BY COALESCE(error_stage, 'tool_execution'),
                             COALESCE(error_code, 'unknown')
                    ORDER BY count DESC
                    """,
                    (start, end),
                ).fetchall()
        except sqlite3.Error as exc:
            raise StorageError() from exc
        return {
            "request_errors": [dict(row) for row in request_rows],
            "model_errors": [dict(row) for row in model_rows],
            "tool_errors": [dict(row) for row in tool_rows],
        }

    def model_calls_for_request(self, request_id: str) -> list[dict[str, Any]]:
        try:
            with self._db.connection() as connection:
                rows = connection.execute(
                    """
                    SELECT attempt, status, duration_seconds, input_tokens,
                           output_tokens, total_tokens, usage_source,
                           estimated_cost, currency, pricing_source
                    FROM telemetry_model_calls
                    WHERE request_id = ?
                    ORDER BY attempt ASC, created_at ASC
                    """,
                    (request_id,),
                ).fetchall()
        except sqlite3.Error as exc:
            raise StorageError() from exc
        return [dict(row) for row in rows]

    def count_tool_calls_for_request(self, request_id: str) -> int:
        try:
            with self._db.connection() as connection:
                row = connection.execute(
                    "SELECT COUNT(*) AS count FROM telemetry_tool_calls WHERE request_id = ?",
                    (request_id,),
                ).fetchone()
        except sqlite3.Error as exc:
            raise StorageError() from exc
        return int(row["count"]) if row is not None else 0

    def list_requests(
        self,
        start: float,
        end: float,
        *,
        include_test: bool = False,
        limit: int = 50,
        order_by: str = "created_at",
        descending: bool = True,
    ) -> list[dict[str, Any]]:
        allowed = {
            "created_at": "created_at",
            "duration": "duration_seconds",
            "cost": "estimated_cost",
        }
        column = allowed.get(order_by)
        if column is None:
            raise ValueError("Недопустимый порядок сортировки")
        direction = "DESC" if descending else "ASC"
        extra_order = ", id ASC" if descending else ", id DESC"
        try:
            with self._db.connection() as connection:
                rows = connection.execute(
                    f"""
                    SELECT id, created_at, operation, provider, model, is_mock, status,
                           http_status, error_stage, error_type, duration_seconds,
                           model_duration_seconds, input_tokens, output_tokens,
                           total_tokens, usage_source, estimated_cost, currency,
                           pricing_source, retry_count, retry_outcome, tool_call_count,
                           test_event, synthetic_label
                    FROM telemetry_requests
                    {self._where_period(include_test)}
                    ORDER BY {column} {direction}{extra_order}
                    LIMIT ?
                    """,
                    (start, end, limit),
                ).fetchall()
        except sqlite3.Error as exc:
            raise StorageError() from exc
        return [dict(row) for row in rows]

    def list_expensive_requests(
        self,
        start: float,
        end: float,
        *,
        include_test: bool = False,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        try:
            with self._db.connection() as connection:
                rows = connection.execute(
                    f"""
                    SELECT id, created_at, operation, provider, model, is_mock, status,
                           duration_seconds, total_tokens, estimated_cost, currency,
                           pricing_source, test_event, synthetic_label
                    FROM telemetry_requests
                    WHERE created_at >= ? AND created_at <= ?
                      AND estimated_cost IS NOT NULL
                      {self._test_filter(include_test)}
                    ORDER BY estimated_cost DESC, created_at DESC, id ASC
                    LIMIT ?
                    """,
                    (start, end, limit),
                ).fetchall()
        except sqlite3.Error as exc:
            raise StorageError() from exc
        return [dict(row) for row in rows]

    def list_reports(self, *, limit: int = 10) -> list[dict[str, Any]]:
        try:
            with self._db.connection() as connection:
                rows = connection.execute(
                    """
                    SELECT id, report_type, created_at, period_start, period_end,
                           payload_json, delivery_status, delivery_error, test_event
                    FROM telemetry_reports
                    ORDER BY created_at DESC, id ASC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        except sqlite3.Error as exc:
            raise StorageError() from exc
        items = []
        for row in rows:
            item = dict(row)
            payload_json = item.pop("payload_json")
            try:
                item["payload"] = json.loads(payload_json)
            except (TypeError, ValueError) as exc:
                raise StorageError() from exc
            items.append(item)
        return items

    def list_alerts(self, *, limit: int = 20) -> list[dict[str, Any]]:
        try:
            with self._db.connection() as connection:
                rows = connection.execute(
                    """
                    SELECT id, alert_type, triggered_at, window_start, window_end,
                           actual_value, threshold, currency, message, details_json,
                           delivery_status, delivery_error, dedupe_key, test_event
                    FROM telemetry_alerts
                    ORDER BY triggered_at DESC, id ASC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        except sqlite3.Error as exc:
            raise StorageError() from exc
        items = []
        for row in rows:
            item = dict(row)
            details_json = item.pop("details_json")
            try:
                item["details"] = json.loads(details_json)
            except (TypeError, ValueError) as exc:
                raise StorageError() from exc
            items.append(item)
        return items
