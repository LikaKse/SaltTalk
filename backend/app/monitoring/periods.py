"""Ограниченные периоды запросов телеметрии."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

MAX_QUERY_PERIOD_SECONDS = 7 * 24 * 3600


class TelemetryQueryError(ValueError):
    """Некорректный или слишком длинный период запроса телеметрии."""


@dataclass(frozen=True)
class Period:
    start: float
    end: float
    label: str

    @property
    def seconds(self) -> float:
        return self.end - self.start

    def to_dict(self) -> dict[str, object]:
        return {
            "start": _iso(self.start),
            "end": _iso(self.end),
            "seconds": round(self.seconds, 3),
            "label": self.label,
        }


def _iso(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, tz=timezone.utc).isoformat()


def _parse_iso(value: str) -> float:
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise TelemetryQueryError("start/end должны быть в формате ISO 8601") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


def resolve_period(
    *,
    period: str | None = None,
    start: str | None = None,
    end: str | None = None,
    now: float,
) -> Period:
    if start is not None or end is not None:
        if start is None or end is None:
            raise TelemetryQueryError("start и end должны быть заданы вместе")
        start_ts = _parse_iso(start)
        end_ts = _parse_iso(end)
        if end_ts <= start_ts:
            raise TelemetryQueryError("end должен быть больше start")
        if end_ts - start_ts > MAX_QUERY_PERIOD_SECONDS:
            raise TelemetryQueryError("Период не должен превышать 7 дней")
        if start_ts > now + 300:
            raise TelemetryQueryError("start не должен быть в будущем")
        return Period(start=start_ts, end=end_ts, label="custom")

    normalized = (period or "24h").strip().lower()
    if normalized == "today":
        now_dt = datetime.fromtimestamp(now, tz=timezone.utc)
        start_ts = now_dt.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        return Period(start=start_ts, end=now, label="today")
    durations = {
        "15m": 15 * 60,
        "1h": 3600,
        "6h": 6 * 3600,
        "24h": 24 * 3600,
        "7d": 7 * 24 * 3600,
    }
    duration = durations.get(normalized)
    if duration is None:
        raise TelemetryQueryError(
            "period должен быть одним из: 15m, 1h, 6h, 24h, 7d, today"
        )
    return Period(start=now - duration, end=now, label=normalized)


def previous_period(period: Period) -> Period:
    duration = period.seconds
    return Period(
        start=period.start - duration,
        end=period.start,
        label=f"{period.label}_previous",
    )


def iso_from_timestamp(timestamp: float) -> str:
    return _iso(timestamp)
