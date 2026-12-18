# SaltTalk — Day 34. Сценарий демонстрации Reliability and Cost Under Load

Демонстрация локальная: используются только Mock/controlled provider, временная SQLite
и локальный Docker Compose. Платные AI API, реальный Telegram и облачные сборки EAS не
используются. Существующая SQLite SaltTalk и Docker volumes не удаляются.

## Подготовка терминала

```bash
cd ~/work/SaltTalk
```

Все проверки ниже не обращаются к внешней сети и не меняют рабочую SQLite в Docker
volume: `scripts/load_test_day34.py` создаёт временные базы в `tempfile` и удаляет их
после сценария.

## 1. Что добавлено в Day 34 (0:00–0:50)

**Что показать:** список новых механизмов и конфигурации.

- **SQLite-кэш** (`backend/app/reliability/cache.py`, таблица `response_cache`):
  TTL `CACHE_TTL_SECONDS`, ключ SHA-256 включает нормализованный запрос, историю,
  provider/model, параметры генерации и версию промпта; кэш не сохраняет ошибки
  провайдера, подтверждения и операции с побочными эффектами; просроченные записи
  удаляются при чтении/записи и через `purge_expired`.
- **Оптимизация промпта и контекста** (`backend/app/agent/prompts.py`,
  `backend/app/agent/service.py`): системный промпт сокращён с 2076 до 1458 символов
  без удаления правил безопасности, добавлены версии промптов, сохранённая история
  диалога ограничивается последними завершёнными репликами.
- **Routing** (`backend/app/ai/routing.py`): простые сценарии (короткий перевод,
  приветствие) идут на `AI_SIMPLE_MODEL`, сложные (правила, история, сохранение,
  мониторинг, длинный контекст) — на `AI_COMPLEX_MODEL`; переключается
  `AI_ROUTING_ENABLED=true|false`.
- **Лимиты и бюджет** (`backend/app/reliability/limits.py`, таблицы
  `request_rate_limits`, `daily_budget_usage`): атомарные SQLite-счётчики,
  `USER_RATE_LIMIT_REQUESTS`/`USER_RATE_LIMIT_WINDOW_SECONDS`,
  `SERVICE_DAILY_BUDGET`/`SERVICE_DAILY_BUDGET_CURRENCY`; HTTP `429` с понятным
  сообщением; отсутствие usage не считается нулевой стоимостью.
- **Timeout / retry / provider failure**: `asyncio.wait_for` отменяет зависший вызов,
  повторяются только временные ошибки (`AIProviderTimeoutError`,
  `AIProviderTransientError`, HTTP 408/409/425/429/5xx), exponential backoff
  `AI_RETRY_BACKOFF_SECONDS * 2^(attempt-1)`; ошибки валидации, `AINotConfiguredError`,
  HTTP 401 и постоянные ошибки не повторяются.
- **Очередь и concurrency** (`backend/app/reliability/concurrency.py`):
  `AI_MAX_CONCURRENCY`, `AI_QUEUE_MAX_SIZE`, `AI_QUEUE_TIMEOUT_SECONDS`; при
  переполнении/таймауте — HTTP `503` с понятным сообщением; слоты освобождаются в
  `finally` при ошибках и отмене.

## 2. Показать конфигурацию (0:50–1:20)

```bash
grep -nE 'CACHE_|USER_RATE_LIMIT|SERVICE_DAILY_BUDGET|AI_ROUTING|AI_SIMPLE_MODEL|AI_COMPLEX_MODEL|AI_MAX_CONCURRENCY|AI_QUEUE' \
  .env.example docker-compose.yml
```

**Что сказать:** значения по умолчанию для Docker Compose включают кэш
(`CACHE_ENABLED=true`, TTL 300 с), routing и ограничение concurrency 4; дневной
бюджет и пользовательский лимит настраиваются через окружение. Секреты в клиенты не
передаются, в labels метрик не попадают пользовательские ID и тексты.

## 3. Нагрузочный сценарий одной командой (1:20–3:40)

```bash
backend/.venv/bin/python scripts/load_test_day34.py
```

**Что должно появиться (реальные значения из локального mock-запуска):**

1. `sequential_and_cache`:
   - `baseline_no_cache`: 10 запросов, 10 model calls, 0 errors;
   - `day34_cache`: 10 запросов, **1 model call**, **9 cache hits**, 1 cache miss,
     0 errors; средняя локальная latency mock (не скорость реальной AI-модели)
     снизилась с ~36.6 до ~25.8 мс.
2. `parallel_users`: 5 пользователей × 4 параллельных запроса = 20 запросов, все
   200, `max_observed_concurrency: 2` при `AI_MAX_CONCURRENCY=2`, после завершения
   `active_after: 0`, `queue_after: 0`, errors 0.
3. `user_limit`: 5 запросов при лимите 3 → статусы `[200, 200, 200, 429, 429]`,
   3 model calls, `rate_limit_rejections: 2`, сообщение:
   «Превышен лимит запросов: 3 за 60 с. Повторите попытку через ... с.»
4. `daily_budget`: при цене `mock/load-test-mock` и usage 1000/500 токенов
   ожидаемая стоимость запроса 0.002 USD. При бюджете 0.001 USD первый же запрос
   получает 429 до вызова модели (`model_calls=0`, `spent=0`, `reserved=0`); при
   бюджете 0.003 USD последовательно `[200, 429]`, `spent=0.002`, `reserved=0`;
   параллельно 5 запросов при 0.003 USD → `[200, 429, 429, 429, 429]`,
   `model_calls=1` — резерв атомарный, бюджет не превышается.
5. `provider_timeout`: провайдер «завис» дольше `AI_TIMEOUT_SECONDS=0.05` → HTTP
   `504`, `cancelled: true`, `provider_timeouts: 1`, `active_after: 0`.
6. `provider_failure_and_retry`:
   - временная ошибка 2 раза → 3 model calls, `retry_attempts: 2`,
     `retry_successes: 1`, HTTP 200;
   - `provider_unavailable` (`AINotConfiguredError`) → HTTP `503`, 1 model call,
     `not_retried: true`.
7. `queue_overflow`: при `AI_MAX_CONCURRENCY=1`, `AI_QUEUE_MAX_SIZE=0` первый запрос
   `200`, второй сразу `503` («очередь AI-вызовов заполнена»), после освобождения
   слота третий запрос снова `200`; `queue_rejections: 1`, `active_after: 0`.
8. `recovery`: первый запрос `502`, второй `200`, в телеметрии 2 запроса, 1 ошибка,
   error rate 0.5.

**Что показать на экране:** JSON-вывод сценария; отдельно подчеркнуть, что это
детерминированные mock-сценарии без платных вызовов, а latency mock не является
скоростью реальной AI-модели. При отсутствии usage/цены денежная экономия не
придумывается: в сценарии с mock без usage `spent_cost=0`, а
`unknown_cost_calls >= 1`.

## 4. Проверить тесты и метрики (3:40–4:30)

```bash
backend/.venv/bin/python -m pytest backend/tests/test_day34.py -q
backend/.venv/bin/python -m pytest backend/tests/test_monitoring_api.py \
  backend/tests/test_monitoring_metrics.py backend/tests/test_mock_agent_routing.py -q

# Показать новые метрики на тестовом клиенте (без изменения рабочей SQLite):
PYTHONPATH=backend backend/.venv/bin/python - <<'PY'
from fastapi.testclient import TestClient
from app.config import Settings
from app.main import create_app
import tempfile
from pathlib import Path

with tempfile.TemporaryDirectory() as tmp:
    app = create_app(Settings(
        ai_provider="mock",
        database_path=str(Path(tmp) / "demo.sqlite3"),
        monitoring_scheduler_enabled=False,
    ))
    with TestClient(app) as client:
        for _ in range(3):
            client.post("/api/agent/chat", json={"message": "Привет"})
        text = client.get("/metrics").text
        for line in text.splitlines():
            if line.startswith("salttalk_") and any(
                key in line for key in ("cache_", "rate_limit", "budget_limit",
                                        "provider_timeout", "provider_errors",
                                        "ai_active", "ai_queue")
            ):
                print(line)
PY
```

**Что должно появиться:** строки `salttalk_cache_hits_total`,
`salttalk_cache_misses_total`, `salttalk_cache_hit_ratio`,
`salttalk_rate_limit_rejections_total`, `salttalk_budget_limit_rejections_total`,
`salttalk_provider_timeout_total`, `salttalk_provider_errors_total`,
`salttalk_ai_active_calls`, `salttalk_ai_queue_depth`,
`salttalk_ai_queue_rejections_total`.

## 5. Grafana dashboard и Prometheus (4:30–5:30)

**Что открыть:** `http://localhost:3000` → Dashboards → SaltTalk →
«SaltTalk — Agent Observer» (provisioning из
`monitoring/grafana/dashboards/salttalk-agent-observer.json`, auto-reload по
`updateIntervalSeconds: 30`).

**Что показать:** все 9 панелей Day 33 сохранены и работают, ниже добавлены 6 новых
панелей Day 34:

- «Cache hits / misses» — `salttalk_cache_hits_total` / `salttalk_cache_misses_total`;
- «Cache hit ratio» — `hits / (hits + misses)` без ложного 0% при отсутствии данных;
- «Лимиты и дневной бюджет» — `salttalk_rate_limit_rejections_total`,
  `salttalk_budget_limit_rejections_total`;
- «Надёжность AI-провайдера» — `salttalk_provider_errors_total`,
  `salttalk_provider_timeout_total`;
- «Активные AI-вызовы и очередь» — `salttalk_ai_active_calls`,
  `salttalk_ai_queue_depth`;
- «Отказы очереди AI-вызовов» — `salttalk_ai_queue_rejections_total{reason}`.

Отсутствие событий отображается понятным `noValue`-сообщением, нули не
подставляются. В Docker-стеке новые метрики появятся после безопасной пересборки
только backend (volumes сохраняются):

```bash
# Выполнять только если нужно показать Day 34 в живом Docker Compose:
docker compose build backend
docker compose up -d --no-deps backend
# НЕ использовать docker compose down -v!
```

## 6. Завершение и выводы (5:30–6:00)

**Что сказать:**

- кэш обсужил 9 из 10 повторных запросов без вызова модели (10 → 1 model call в
  сценарии), ошибки и подтверждения не кэшируются;
- routing, сокращённый промпт и ограничение истории уменьшают лишний контекст;
- пользовательский лимит и дневной бюджет возвращают понятный `429`, модель при
  отказе не вызывается; неизвестная стоимость не считается нулевой;
- timeout отменяет провайдера и освобождает слот, transient errors повторяются с
  exponential backoff, постоянные — нет;
- очередь ограничена, переполнение даёт понятный `503`, после освобождения слота
  сервис восстанавливается;
- реальные деньги не измерялись: mock не возвращает usage; при наличии usage и
  `MODEL_PRICING_JSON` стоимость считается существующим pricing-механизмом;
- SQLite/volumes Day 33 сохранены, commit/push не выполнялись.
