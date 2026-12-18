"""Доставка уведомлений и отчётов в Telegram без обязательных credentials."""

from __future__ import annotations

from dataclasses import dataclass

import httpx


@dataclass(frozen=True)
class DeliveryResult:
    status: str
    error: str | None = None


class TelegramNotifier:
    def __init__(
        self,
        *,
        bot_token: str | None,
        chat_id: str | None,
        timeout_seconds: float = 10.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._bot_token = bot_token.strip() if bot_token else None
        self._chat_id = chat_id.strip() if chat_id else None
        self._timeout_seconds = timeout_seconds
        self._http_client = http_client

    @property
    def configured(self) -> bool:
        return bool(self._bot_token and self._chat_id)

    async def send_text(self, text: str) -> DeliveryResult:
        if not self.configured:
            return DeliveryResult(
                status="not_configured",
                error="telegram_credentials_not_configured",
            )
        url = f"https://api.telegram.org/bot{self._bot_token}/sendMessage"
        payload = {
            "chat_id": self._chat_id,
            "text": text[:4096],
            "disable_web_page_preview": True,
        }
        try:
            if self._http_client is not None:
                response = await self._http_client.post(
                    url,
                    json=payload,
                    timeout=self._timeout_seconds,
                )
            else:
                async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
                    response = await client.post(url, json=payload)
        except httpx.TimeoutException:
            return DeliveryResult(status="failed", error="telegram_timeout")
        except httpx.HTTPError:
            return DeliveryResult(status="failed", error="telegram_connection_error")
        if response.status_code >= 400:
            return DeliveryResult(
                status="failed",
                error=f"telegram_http_{response.status_code}",
            )
        return DeliveryResult(status="delivered", error=None)
