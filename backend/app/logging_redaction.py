"""Редакция секретов в логах приложения, Uvicorn и обработчиках."""

from __future__ import annotations

import logging
import re

_KEY_VALUE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # query string / key=value / key: value, включая JSON-ключи в кавычках
    (
        re.compile(
            r"(?i)(?P<key>[\"']?(?:access_token|refresh_token|session_token|token|ticket|credential|secret|password|demo_access_code|access_code|monitoring_api_token|grafana_admin_password)[\"']?\s*[:=]\s*[\"']?)(?P<value>(?!\[REDACTED\])[^\s&,;\"'}\]]+)"
        ),
        r"\g<key>[REDACTED]",
    ),
    # Authorization: Bearer <secret>
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]+"), r"\1 [REDACTED]"),
    # Заголовки целиком
    (
        re.compile(
            r"(?i)\b(authorization|x-academy-credential|x-demo-access-code|x-monitoring-token)"
            r"\s*[:=]\s*[^\s,;]+"
        ),
        r"\1: [REDACTED]",
    ),
)


def redact_secrets(value: str) -> str:
    result = value
    for pattern, replacement in _KEY_VALUE_PATTERNS:
        result = pattern.sub(replacement, result)
    return result


class SecretRedactionFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        # Uvicorn AccessFormatter распаковывает record.args как кортеж из 5 полей.
        # Не ломаем его структуру: редактируем строковые аргументы (включая full_path).
        if (
            record.name.startswith("uvicorn.access")
            and isinstance(record.args, tuple)
            and len(record.args) == 5
        ):
            record.args = tuple(
                redact_secrets(item) if isinstance(item, str) else item
                for item in record.args
            )
            if isinstance(record.msg, str):
                record.msg = redact_secrets(record.msg)
            return True
        try:
            message = record.getMessage()
        except Exception:  # noqa: BLE001
            message = str(record.msg)
        record.msg = redact_secrets(message)
        record.args = ()
        return True


def _attach_filter(logger: logging.Logger) -> None:
    if not any(isinstance(item, SecretRedactionFilter) for item in logger.filters):
        logger.addFilter(SecretRedactionFilter())
    for handler in logger.handlers:
        if not any(isinstance(item, SecretRedactionFilter) for item in handler.filters):
            handler.addFilter(SecretRedactionFilter())


def install_log_redaction() -> None:
    """Ставит redaction на логгеры и обработчики, не отключая мониторинг."""
    for name in ("", "app", "uvicorn", "uvicorn.access", "uvicorn.error"):
        _attach_filter(logging.getLogger(name))
    for handler in logging.getLogger().handlers:
        if not any(isinstance(item, SecretRedactionFilter) for item in handler.filters):
            handler.addFilter(SecretRedactionFilter())
