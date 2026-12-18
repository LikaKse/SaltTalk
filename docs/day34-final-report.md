# SaltTalk — Day 34. Reliability and Cost Under Load — итоговый отчёт

Дата проверки: 2026-12-18. Все нагрузочные сценарии выполнены локально на
Mock/controlled provider и временной SQLite; платные API, реальный Telegram и EAS не
использовались.

## 1. Что реализовано

- **SQLite-кэш ответов** (`backend/app/reliability/cache.py`, таблица
  `response_cache`): TTL через `CACHE_TTL_SECONDS`, ключ SHA-256 из
  нормализованного запроса (Unicode NFKC + пробелы), истории, provider/model,
  параметров генерации, версии промпта и scope пользователя (хеш); очистка
  просроченных записей при чтении/записи и через `purge_expired()`.
- **Метрики кэша**: `salttalk_cache_hits_total{cache}`, `salttalk_cache_misses_total{cache}`,
  `salttalk_cache_hit_ratio`.
- **Оптимизация AI**: системный промпт сокращён с 2076 до 1458 символов с сохранением
  всех правил безопасности и инструкций по инструментам; добавлены
  `AGENT_PROMPT_VERSION`/`GENERATE_PROMPT_VERSION`; сохранённая история диалога
  обрезается до последних завершённых реплик в пределах существующих лимитов.
- **Routing моделей** (`backend/app/ai/routing.py`): простые короткие сценарии идут
  на `AI_SIMPLE_MODEL`, сложные — на `AI_COMPLEX_MODEL`; отключается
  `AI_ROUTING_ENABLED`. При одинаковых моделях wrapper не создаётся, поведение
  существующих провайдеров сохранено.
- **Пользовательский лимит и дневной бюджет** (`backend/app/reliability/limits.py`,
  таблицы `request_rate_limits`, `daily_budget_usage`): атомарные SQLite-транзакции
  `BEGIN IMMEDIATE`, `USER_RATE_LIMIT_REQUESTS` / `USER_RATE_LIMIT_WINDOW_SECONDS`,
  `SERVICE_DAILY_BUDGET` / `SERVICE_DAILY_BUDGET_CURRENCY`; HTTP `429`,
  `Retry-After`, понятные сообщения; отсутствие usage не превращается в нулевую
  стоимость.
- **Отказоустойчивость**: `asyncio.wait_for` вокруг вызова провайдера с отменой
  зависшего coroutine; transient-ошибки повторяются с exponential backoff
  `base * 2^(attempt-1)`; постоянные ошибки, `AINotConfiguredError`, HTTP 4xx (кроме
  408/409/425/429) не повторяются; ошибки провайдера/таймауты учитываются в
  telemetry и метриках.
- **Concurrency и очередь** (`backend/app/reliability/concurrency.py`):
  `AI_MAX_CONCURRENCY`, `AI_QUEUE_MAX_SIZE`, `AI_QUEUE_TIMEOUT_SECONDS`;
  ограниченная очередь, `QueueRejectedError` → HTTP `503`, освобождение слотов в
  `finally` при успехе, ошибке, timeout и отмене; метрики
  `salttalk_ai_active_calls`, `salttalk_ai_queue_depth`,
  `salttalk_ai_queue_rejections_total{reason}`.
- **Новые метрики**: `salttalk_rate_limit_rejections_total`,
  `salttalk_budget_limit_rejections_total`, `salttalk_provider_timeout_total`,
  `salttalk_provider_errors_total`; существующие retry-метрики сохранены.
- **Клиенты**: Web и Mobile показывают понятное сообщение об очереди/лимитах/бюджете
  через существующий механизм ошибок; дизайн не менялся.
- **Локальный load-test**: `scripts/load_test_day34.py` — 9 сценариев на временной
  SQLite, без сети и без изменения рабочей базы.

## 2. Изменённые и новые файлы

Новые:
- `backend/app/reliability/__init__.py`
- `backend/app/reliability/cache.py`
- `backend/app/reliability/limits.py`
- `backend/app/reliability/concurrency.py`
- `backend/app/ai/routing.py`
- `backend/tests/test_day34.py`
- `scripts/load_test_day34.py`
- `docs/day34-demo-script.md`
- `docs/day34-final-report.md`

Изменённые:
- `backend/app/config.py`, `backend/app/main.py`
- `backend/app/agent/prompts.py`, `backend/app/agent/loop.py`, `backend/app/agent/service.py`
- `backend/app/ai/base.py`, `backend/app/ai/openai_provider.py`, `backend/app/ai/mock.py`, `backend/app/ai/__init__.py`
- `backend/app/monitoring/metrics.py`, `backend/app/monitoring/service.py`, `backend/app/monitoring/instrumentation.py`
- `backend/app/storage/database.py`
- `backend/tests/test_agent.py`, `test_agent_m3.py`, `test_api.py`, `test_mock_agent_routing.py`, `test_monitoring_api.py`, `test_monitoring_metrics.py`, `test_tool_calling_provider.py` (изоляция старых тестов от нового кэша, обновление ожидаемой версии схемы v3)
- `web/src/AgentPanel.tsx`, `mobile/src/AgentPanel.tsx`
- `docker-compose.yml`, `.env.example`
- `monitoring/grafana/dashboards/salttalk-agent-observer.json`

## 3. Как работает кэш

- Ключ: `SHA-256(JSON{kind, request (NFKC + пробелы), history, provider, model,
  generation_params, prompt_version, scope})`. Изменение модели, параметров,
  версии промпта, истории или пользователя даёт другой ключ.
- TTL берётся из `CACHE_TTL_SECONDS` (по умолчанию 300 с), `CACHE_ENABLED=false`
  отключает кэш. Запись содержит только безопасный результат (`message`, `status`,
  `model`, tool traces), без `client_id`/`conversation_id`.
- Кэшируются только успешные `completed` ответы read-only сценариев без ошибок
  инструментов. Не кэшируются: ошибки/исключения провайдера, `requires_confirmation`,
  `save_translation`, `/api/agent/confirm`, а также stateful-инструменты
  `get_translation_history` и `count_translations` (чтобы не отдать чужие/устаревшие
  данные).
- При попадании модель и инструменты не вызываются; для сохранённого диалога
  ответ добавляется в историю. Просроченные строки удаляются при `get`/`set` и
  `purge_expired()`; в тесте проверено удаление по TTL.
- Проверено: 10 одинаковых последовательных запросов → **1 model call, 9 cache hits,
  1 miss**; 10 разных/без кэша → 10 model calls.

## 4. Пользовательские лимиты и дневной бюджет

- Пользовательский ключ хешируется (`u:<sha256[:32]>`), в БД и labels не попадают
  raw `client_id`. В транзакции `BEGIN IMMEDIATE` удаляются старые окна, читается
  счётчик, при `< limit` атомарно увеличивается; иначе возвращается отказ с
  `Retry-After`.
- При превышении: HTTP **429** (не 5xx), текст «Превышен лимит запросов: N за T с.
  Повторите попытку через ... с.», модель не вызывается, счётчик
  `salttalk_rate_limit_rejections_total` увеличивается, ошибка пишется в telemetry.
- Дневной бюджет хранится по UTC-дню и валюте в `daily_budget_usage`; каждый вызов
  модели атомарно добавляет известную стоимость либо увеличивает
  `unknown_cost_calls`. Если ожидаемая стоимость запроса известна (provider может
  сообщить `estimate_request_usage`/`estimate_usage` и есть цена в
  `MODEL_PRICING_JSON`), перед вызовом модели атомарно резервируется hold в
  `daily_budget_holds`; если `spent + reserved + expected > budget`, запрос получает
  HTTP **429** «Дневной бюджет сервиса недостаточен...» без вызова модели. Резерв
  освобождается при ошибке провайдера и закрывается фактической стоимостью при
  успехе. Неизвестная ожидаемая стоимость не считается нулевой и учитывается как
  `unknown_cost_calls`.
- Если usage нет (mock), `spent_cost` не подменяется нулевой стоимостью как факт:
  `estimated_cost` остаётся `null`/`unavailable`, а `unknown_cost_calls`
  увеличивается; Observer/отчёт показывают `usage_unavailable` /
  `estimated_cost_unavailable`. При наличии usage и `MODEL_PRICING_JSON` стоимость
  считается существующим pricing-кодом.

## 5. Timeout, retry и provider failure

- **Timeout**: `call_model_with_observability` оборачивает вызов в
  `asyncio.wait_for(min(AI_TIMEOUT_SECONDS, remaining deadline))`. При таймауте
  выбрасывается `AIProviderTimeoutError` («AI-провайдер не ответил вовремя.»),
  coroutine отменяется (`CancelledError` доходит до провайдера), endpoint отвечает
  HTTP **504**, слот concurrency освобождается, метрики
  `salttalk_provider_timeout_total` и telemetry `provider_timeout` заполняются.
- **Retry**: повторяются только `AIProviderTimeoutError`,
  `AIProviderTransientError` и совместимые transient-ошибки (HTTP 408/409/425/429/5xx,
  сеть, timeout). `AINotConfiguredError`, `AIProviderPermanentError`, HTTP 401/403/400
  и ошибки формата не повторяются. Backoff экспоненциальный:
  `AI_RETRY_BACKOFF_SECONDS * 2^(attempt-1)` (ограничен 30 с). Побочные действия
  подтверждений не повторяются: retry оборачивает только вызов модели; подтверждение
  исполняется один раз.
- **Provider failure**: `AINotConfiguredError` → HTTP 503, `AIProviderPermanentError`
  → HTTP 502, timeout → HTTP 504; backend не падает, ошибка фиксируется в telemetry
  (`failed` запрос, `model_errors`), диалог не сохраняет оборванный ход, pending
  confirmations остаются в `pending_actions` и могут быть подтверждены после
  восстановления (проверено существующими и новыми тестами).

## 6. Очередь и concurrency

- `ConcurrencyLimiter` хранит `active` и bounded `deque` ожидающих; при заполнении
  `max_queue_size` сразу возвращает `QueueRejectedError("full")`, при ожидании дольше
  `queue_timeout_seconds` — `QueueRejectedError("timeout")`; оба → HTTP 503 с
  понятным текстом и `Retry-After`.
- Слот выдаётся только после освобождения; освобождение идемпотентно происходит в
  `finally`/при `CancelledError`, освобождённый слот передаётся следующему ожидающему.
  Метрики `salttalk_ai_active_calls` и `salttalk_ai_queue_depth` возвращаются в 0
  после завершения/ошибки/таймаута; очередь не бесконечна.

## 7. Результаты локального нагрузочного тестирования

Команда: `backend/.venv/bin/python scripts/load_test_day34.py` (локальный
mock/controlled provider, временная SQLite, без случайных задержек и без сети).

| Сценарий | Результат |
|---|---|
| 10 последовательных одинаковых запросов без кэша | 10/10 HTTP 200, 10 model calls, 0 ошибок, средняя локальная latency mock ~35–37 мс |
| 10 последовательных одинаковых запросов с кэшем Day 34 | 10/10 HTTP 200, **1 model call, 9 cache hits, 1 cache miss**, 0 ошибок, средняя latency mock ~25–31 мс |
| 20 параллельных запросов от 5 пользователей | 20/20 HTTP 200, 20 model calls, max observed concurrency **2** при лимите 2, errors 0, `active_after=0`, `queue_after=0` |
| Превышение пользовательского лимита (лимит 3) | статусы `[200, 200, 200, 429, 429]`, 3 model calls, `rate_limit_rejections=2` |
| Исчерпание дневного бюджета | бюджет 0.001 USD < ожидаемых 0.002 USD → 1-й запрос сразу 429, model calls=0, `spent=0`, `reserved=0`; при бюджете 0.003 USD: `[200, 429]`, model calls=1, `spent=0.002`, `reserved=0`; параллельно 5 запросов при 0.003 USD → 1×200 и 4×429, model calls=1 |
| Timeout провайдера | HTTP 504, `cancelled=true`, model calls=1, `provider_timeouts=1`, `active_after=0` |
| Временная ошибка с retry | 2 transient errors → HTTP 200, model calls=3, `retry_attempts=2`, `retry_successes=1`, `provider_errors=2` |
| Недоступность провайдера (`AINotConfiguredError`) | HTTP 503, model calls=1, `not_retried=true`, `provider_not_configured` |
| Переполнение очереди (`concurrency=1, queue=0`) | 1-й 200, 2-й 503 «очередь AI-вызовов заполнена», `queue_rejections=1`, `active_after=0`, 3-й после освобождения 200 |
| Восстановление после сбоя провайдера | 1-й 502, 2-й 200; записей 2, ошибок 1, error_rate 0.5 |

**Важно:** latency в таблице — это скорость локального mock/ASGI, а не скорость
реальной AI-модели. Денежная экономия от кэша не придумывается: при mock usage
неизвестен (`unknown_cost_calls >= 1`, `spent_cost=0`); в budget-сценарии цена
задана явно (`MODEL_PRICING_JSON`) и получена искусственная usage-метрика, поэтому
там 0.002 USD — арифметика существующего pricing-механизма, а не реальный счёт
провайдера.

## 8. Сравнение Day 33 / Day 34

| Метрика | Day 33 (baseline) | Day 34 (измерено) |
|---|---|---|
| Количество запросов | 17 за час в последнем baseline-замере | 10 в sequential-сценарии; 20 в parallel-сценарии; все 200 при штатной работе |
| Model calls | 34 за час baseline | **1** на 10 повторных запросов с кэшем (было бы 10 без кэша); 20 на 20 параллельных без кэша; 3 при лимите 3 |
| Cache hits | не было | **9** (из 10 повторных) |
| Cache misses | не было | **1** |
| Ошибки | 0 | 0 в штатных сценариях; 1 в специальном recovery-сценарии (error_rate 0.5) |
| Retry attempts | 0 | 0 без сбоев; **2** в transient-сценарии (2 ошибки → успех) |
| Время ответа | Day 33: mock model ~0.0003–0.0011 с (из отчёта Day 33) | mock HTTP sequential: ~35–37 мс без кэша / ~25–31 мс с кэшем (не сравнивать с реальной AI-моделью) |
| Максимальная concurrency | не ограничивалась/не измерялась | **2** при `AI_MAX_CONCURRENCY=2` (observed provider.max_active), ограниченная очередь |
| Отклонённые запросы | 0, защитных отказов не было | user limit: 2×429; budget: 1×429; queue: 1×503 (в отдельных сценариях) |
| Оценочная стоимость | неизвестна (mock без usage) | неизвестна при mock (`unknown_cost_calls>=1`); 0.002 USD в контролируемом pricing+usage budget-сценарии |

Отдельно:

- **Повторные запросы из кэша:** 9 из 10 в sequential-сценарии; модель вызвана 1 раз
  вместо 10 (снижение model calls на 90% в этом сценарии).
- **Отключение провайдера:** HTTP 503 с понятным сообщением, 1 вызов (без
  бессмысленных retry), backend продолжает работать; после восстановления новый
  запрос проходит (200).
- **Параллельная нагрузка:** 20 запросов от 5 пользователей, одновременно к
  провайдеру не более 2, после завершения active/queue = 0.
- **Что получает пользователь при лимитах:** HTTP 429 с текстом про лимит/бюджет
  (и `Retry-After` для лимита); при перегрузке очереди — HTTP 503 с текстом
  «Сервис временно перегружен: очередь AI-вызовов заполнена...». Web/Mobile показывают
  этот текст через существующую обработку ошибок.

## 9. Новые Grafana panels

В `monitoring/grafana/dashboards/salttalk-agent-observer.json` сохранены все 9 панелей
Day 33 (id 1–9) и добавлены 6 панелей Day 34 (id 10–15, dashboard version 3):

1. **Cache hits / misses** — `sum by (cache) (increase(salttalk_cache_hits_total[...]))`,
   `sum by (cache) (increase(salttalk_cache_misses_total[...]))`.
2. **Cache hit ratio** — отношение hits к hits+misses с защитой от деления на 0 и
   без ложного 0% при отсутствии обращений.
3. **Лимиты и дневной бюджет** — `salttalk_rate_limit_rejections_total`,
   `salttalk_budget_limit_rejections_total`.
4. **Надёжность AI-провайдера** — `salttalk_provider_errors_total{error_type}`,
   `salttalk_provider_timeout_total`.
5. **Активные AI-вызовы и очередь** — `salttalk_ai_active_calls`,
   `salttalk_ai_queue_depth`.
6. **Отказы очереди AI-вызовов** — `salttalk_ai_queue_rejections_total{reason}`.

Все панели имеют `description`/`noValue`; метки имеют ограниченную cardinality
(`cache`, `provider`, `model`, `is_mock`, `error_type`, `reason`), пользовательские ID
и тексты в метрики не пишутся. Все PromQL-выражения проверены через Prometheus API
(синтаксис и выполнение без ошибок); JSON валиден. В живом Docker-контейнере пока
работает образ Day 33, поэтому новые метрики появятся после безопасной пересборки
только backend (`docker compose build backend && docker compose up -d --no-deps backend`,
без `down -v`).

## 10. Результаты тестов

- `backend/.venv/bin/python -m pytest backend/tests -q` — **216 passed**.
- `backend/.venv/bin/python -m pytest backend/tests/test_day34.py -q` — 26 passed
  (кэш, TTL/очистка, ошибки/побочные эффекты, routing, промпт/история, атомарные
  лимиты, предварительное резервирование бюджета и его освобождение при ошибке,
  параллельные запросы при ограниченном бюджете, unknown cost, timeout/cancel,
  retry/backoff, постоянные ошибки, provider failure, concurrency/queue,
  API queue full/recovery, миграция v2→v3).
- `npm run test:client` — **23 passed**.
- `npm run typecheck` — успешно (`contracts`, `api-client`, `web`, `mobile`).
- `npm run build:web` — успешно (Vite build, 27 modules).
- `npm run export:web -w @salttalk/mobile` — успешно (Expo web export, 301 modules,
  `mobile/dist-web`).
- `docker compose config --quiet` — OK.
- `python3 -m json.tool monitoring/grafana/dashboards/salttalk-agent-observer.json` — OK.
- `git diff --check` — OK.
- Проверка секретов grep по репозиторию — совпадений с ключами/токенами нет.
- `scripts/load_test_day34.py` — все 9 сценариев выполнены успешно.

## 11. Сохранность SQLite и Docker volumes

- Проверено: Docker volumes на месте — `salttalk_salttalk-data`,
  `salttalk_prometheus-data`, `salttalk_grafana-data`; `docker compose down -v` не
  выполнялся, контейнеры healthy, `MONITORING_TEST_MODE=false`.
- Рабочая SQLite внутри volume не удалялась и не пересоздавалась; чтение только
  `mode=ro`. На момент проверки в ней сохранены данные Day 33/предыдущих дней
  (`translations=1`, `telemetry_requests=44`, `telemetry_model_calls=80`,
  `telemetry_tool_calls=36`, `telemetry_alerts=1`, `telemetry_reports=2`,
  `PRAGMA user_version=2` — миграция v3 применится автоматически при следующем
  запуске нового backend-образа, аддитивно и без потери данных).
- Тест `test_day34_migration_preserves_day33_sqlite_data` отдельно проверяет переход
  v2→v3 на временной копии: translations, telemetry_requests и telemetry_reports
  сохраняются, новые таблицы создаются.
- Все load-test сценарии используют `tempfile.TemporaryDirectory`; тесты —
  `tmp_path`, рабочая SQLite не затрагивалась.

## 12. Commit/push

Commit и push в рамках Day 34 **не выполнялись**. Изменения находятся в рабочем
дереве; последний существующий commit остаётся `a1c3f5f` (Day 33 dashboard fix).
