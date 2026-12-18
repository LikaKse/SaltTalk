"""Ограничение одновременных AI-вызовов с ограниченной очередью."""

from __future__ import annotations

import asyncio
from collections import deque
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, AsyncIterator

from .limits import ReliabilityError


class QueueRejectedError(ReliabilityError):
    def __init__(self, reason: str, *, retry_after_seconds: float = 1.0) -> None:
        self.reason = reason if reason in {"full", "timeout"} else "full"
        self.retry_after_seconds = max(0.0, float(retry_after_seconds))
        if self.reason == "timeout":
            message = (
                "Сервис временно перегружен: превышено время ожидания в очереди "
                "AI-вызовов. Попробуйте повторить запрос позже."
            )
        else:
            message = (
                "Сервис временно перегружен: очередь AI-вызовов заполнена. "
                "Попробуйте повторить запрос позже."
            )
        super().__init__(message)


@dataclass
class _Waiter:
    future: asyncio.Future[None]
    granted: bool = False
    cancelled: bool = False


class ConcurrencyLimiter:
    """Семафор с явной очередью ожидания и таймаутом; без бесконечной очереди."""

    def __init__(
        self,
        *,
        max_concurrent: int,
        max_queue_size: int,
        queue_timeout_seconds: float,
        metrics: Any = None,
    ) -> None:
        self._max_concurrent = max(1, int(max_concurrent))
        self._max_queue_size = max(0, int(max_queue_size))
        self._queue_timeout = max(0.001, float(queue_timeout_seconds))
        self._metrics = metrics
        self._active = 0
        self._waiters: deque[_Waiter] = deque()
        self._sync_metrics()

    @property
    def active_calls(self) -> int:
        return self._active

    @property
    def queue_depth(self) -> int:
        return len(self._waiters)

    def _sync_metrics(self) -> None:
        if self._metrics is not None:
            self._metrics.ai_active_calls.set(self._active)
            self._metrics.ai_queue_depth.set(len(self._waiters))

    def _release_slot(self) -> None:
        while self._waiters:
            waiter = self._waiters.popleft()
            if waiter.cancelled or waiter.future.done():
                continue
            waiter.granted = True
            waiter.future.set_result(None)
            self._sync_metrics()
            return
        self._active = max(0, self._active - 1)
        self._sync_metrics()

    async def acquire(self) -> None:
        if self._active < self._max_concurrent:
            self._active += 1
            self._sync_metrics()
            return
        if len(self._waiters) >= self._max_queue_size:
            if self._metrics is not None:
                self._metrics.ai_queue_rejections_total.labels(reason="full").inc()
            raise QueueRejectedError("full")
        loop = asyncio.get_running_loop()
        waiter = _Waiter(loop.create_future())
        self._waiters.append(waiter)
        self._sync_metrics()
        try:
            await asyncio.wait_for(
                asyncio.shield(waiter.future),
                timeout=self._queue_timeout,
            )
        except asyncio.TimeoutError:
            if waiter.granted:
                self._release_slot()
            else:
                waiter.cancelled = True
                try:
                    self._waiters.remove(waiter)
                except ValueError:
                    pass
                self._sync_metrics()
            if self._metrics is not None:
                self._metrics.ai_queue_rejections_total.labels(reason="timeout").inc()
            raise QueueRejectedError("timeout") from None
        except asyncio.CancelledError:
            if waiter.granted:
                self._release_slot()
            else:
                waiter.cancelled = True
                try:
                    self._waiters.remove(waiter)
                except ValueError:
                    pass
                self._sync_metrics()
            raise

    def release(self) -> None:
        self._release_slot()

    @asynccontextmanager
    async def slot(self) -> AsyncIterator[None]:
        await self.acquire()
        try:
            yield
        finally:
            self.release()
