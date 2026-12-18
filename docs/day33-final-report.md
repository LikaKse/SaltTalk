# SaltTalk — Day 33. Итоговый отчёт по демонстрации мониторинга и Agent Observer

Дата проверки: 2026-12-18 (локальный Docker Compose, mock AI-провайдер, без платных API
и без реальных Telegram-сообщений).

## 1. Что уже работало до этой задачи

В рабочем дереве уже были реализованы и запущены:

- Prometheus `:9090` и Grafana `:3000` (локальный bind `127.0.0.1`), target
  `salttalk-backend` в статусе `UP`, provisioned dashboard `SaltTalk — Agent Observer`
  с 9 панелями;
- метрики запросов, времени ответа, токенов, стоимости, ошибок, retry, инструментов,
  HTTP-запросов и `salttalk_synthetic_events_total` с меткой `test_event`;
- SQLite-таблицы `telemetry_requests`, `telemetry_model_calls`,
  `telemetry_tool_calls`, `telemetry_alerts`, `telemetry_reports`;
- read-only инструмент `monitoring_observer` и Agent Observer, читающий агрегаты
  телеметрии через `TelemetryService`;
- безопасный `MONITORING_TEST_MODE` и `POST /internal/monitoring/simulate`
  (`error` / `delay`, события с `test_event=true`);
- ежедневный отчёт, алерты с `dedupe_key`, `TelegramNotifier` с честным статусом
  `not_configured` без credentials;
- автоматический запуск через `docker-compose.yml`, Nginx закрывает `/metrics` и
  `/internal/*` (404);
- существующие SQLite-данные и volumes.

Мониторинг не переписывался. Точечно исправлена только mock-маршрутизация вопроса
«Как сейчас работает SaltTalk?» и форматирование отсутствующих значений в ответах
mock-провайдера (подробнее в разделе 2).

## 2. Что пришлось исправить

1. **Маршрутизация Mock Provider.** Вопрос «Как сейчас работает SaltTalk?» содержал
   `salttalk` и `как работает`, поэтому попадал в `search_knowledge`, а не в
   `monitoring_observer`. В `observer_keywords` добавлены фразы
   `как сейчас работает`, `как работает сервис`, `состояние сервиса` (блок observer
   проверяется раньше блока knowledge). Остальные 6 проверяемых вопросов уже
   маршрутизировались в `monitoring_observer`.
2. **Честное отображение отсутствующих метрик.** В mock-ответах Observer значения
   `None` заменены на `нет данных` (токены, стоимость, проценты изменения, время
   ответа); для `comparison` недостающие данные теперь берутся из
   `facts.missing_data`; добавлены изменение числа ошибок и явная пометка
   `include_test_events=true`. Это не заготовленные ответы: текст по-прежнему строится
   из `facts`, которые вернул инструмент `monitoring_observer`.
3. **Регрессионные тесты.** В `backend/tests/test_mock_agent_routing.py` добавлены
   тесты на все 7 вопросов и на совпадение чисел Observer с реальной телеметрией.

## 3. Как проверена намеренная ошибка

Сценарий выполнен на реальном Docker-стеке, volumes сохранены.

1. **Исходная сводка (`period=1h`)**: `requests_count: 0`, `model_calls_count: 0`,
   `errors_count: 0`, `missing_data: ["no_requests_in_period",
   "no_model_calls_in_period"]`. В SQLite до начала: `translations=1`,
   `telemetry_requests=8`, `telemetry_model_calls=13`, `telemetry_tool_calls=5`,
   `telemetry_reports=1`.
2. **Включение тестового режима**:
   `MONITORING_TEST_MODE=true docker compose up -d --no-deps backend`.
   Пересоздан только backend, `salttalk-data` сохранён; количество записей в SQLite
   не изменилось.
3. **Обычный запрос** через `POST /api/agent/chat`: «Переведи «мама» на солёный язык» →
   ответ «Перевод на солёный язык: масамаса», инструмент `translate_text` — `ok`.
4. **Контролируемые события**: 2 × `{"kind":"error"}` и 1 ×
   `{"kind":"delay","delay_seconds":0.5}`. Все ответы содержали `test_event: true`,
   `synthetic_label: controlled_test_error` / `controlled_test_delay`; задержка
   заняла `0.502262` с.
5. **Проверка разделения метрик**:
   - обычная сводка: `requests_count: 1`, `errors_count: 0`, `error_rate: 0.0`,
     `tool_calls_count: 1`;
   - с `include_test_events=true`: `requests_count: 4`, `errors_count: 2`,
     `error_rate: 0.5`, `avg_response_time_seconds: 0.100696`,
     `max_response_time_seconds: 0.502262`, `tool_calls_count: 1`;
   - `/metrics` содержал отдельные серии:
     `salttalk_agent_requests_total{... operation="synthetic_error", status="error", test_event="true"} 2.0`,
     `operation="synthetic_delay", test_event="true" 1.0`,
     `operation="agent_chat", status="completed", test_event="false" 1.0`,
     `salttalk_synthetic_events_total{kind="error"} 2.0`,
     `{kind="delay"} 1.0`.
6. **Выключение тестового режима**:
   `MONITORING_TEST_MODE=false docker compose up -d --no-deps backend`;
   `POST /internal/monitoring/simulate` вернул `404 {"detail":"Not found."}`.
   Итоговая проверка SQLite: `translations=1` (не изменилось),
   `telemetry_requests=29` (26 обычных + 3 тестовых), `telemetry_alerts=1`,
   `telemetry_reports=2` (старый отчёт от 2026-12-16 сохранён).

## 4. Какие реальные значения увидел Observer

Проверка выполнена через настоящий веб-интерфейс AI-напарника
(`http://127.0.0.1:8081/#agent`) в headless Chrome: вопросы вводились в поле
«Сообщение агенту», в каждом ответе присутствовал tool trace
`Проверить состояние` (`monitoring_observer`) со статусом «выполнен». Числа ниже —
фактические ответы UI на момент проверки; каждое новое обращение к агенту само
добавляет запись в телеметрию, поэтому счётчики растут от вопроса к вопросу.

| Вопрос | Реальные значения из ответа Observer |
|---|---|
| Как сейчас работает SaltTalk? | период 1h, запросов 10, модельных вызовов 21, ошибок 0 (0.00%), токены/стоимость — `нет данных`, среднее/макс время ответа 0.000392 / 0.001070 с, вызовов инструментов 10, `missing_data: usage_unavailable, estimated_cost_unavailable` |
| Сколько запросов было за последний час? | запросов 11, модельных вызовов 23, ошибок 0 (0.00%), вызовов инструментов 11 |
| Есть ли ошибки? | запросов 12, ошибок 0, доля ошибок 0.00%, повторы attempts=0/success=0/failure=0, `missing_data: usage_unavailable, estimated_cost_unavailable` |
| Какие запросы были самыми медленными? | топ-3: `agent_chat` 0.1622 с, 0.0984 с, 0.0900 с (все `status=completed`) |
| Какие инструменты вызывались чаще всего? | всего вызовов 14, успешных 14, ошибок 0; `monitoring_observer`: calls=13, ok=13, errors=0; `translate_text`: calls=1, ok=1, errors=0 |
| Что изменилось после тестовой ошибки? | `comparison` + `include_test_events=true`: сейчас запросов 18, ошибок 2; в предыдущем периоде запросов 0, ошибок 0; изменение числа ошибок +2; пометка «Учитывались тестовые события»; `missing_data: usage_unavailable, estimated_cost_unavailable, no_previous_period_data` |
| Составь сводку мониторинга за последний час | запросов 16, модельных вызовов 33, ошибок 0 (0.00%), токены/стоимость — `нет данных`, среднее/макс 0.000288 / 0.001070 с, вызовов инструментов 16 |

Отдельно проверено отсутствие данных: в тесте `test_observer_tool_mock_scenarios_and_missing_data`
на пустой базе Observer возвращает `requests_count: 0` и
`missing_data: ["no_requests_in_period", ...]`, а сообщение содержит «Недостающие
данные».

**Read-only доступ:** `monitoring_observer` зарегистрирован в `ToolRegistry` с
`read_only=True`; его handler вызывает только `AgentObserver.build_report`, который
использует методы чтения `TelemetryService` (`get_summary`, `get_comparison`,
`get_slowest_requests`, `get_expensive_requests`, `get_tool_stats`,
`get_error_stats`). `ObserverArgs` запрещает лишние поля (`extra="forbid"`). В
существующем executor есть проверка, запрещающая не-read-only инструменты в обычном
режиме (тест `test_non_read_only_tool_is_refused_in_m2`). Изменить или удалить данные
через Observer нельзя.

## 5. Работает ли ежедневный отчёт

Да. `POST /internal/monitoring/reports/daily` сформировал отчёт
`id=49f8bcba58c6481abb8d557632072a4e` (период 2026-12-17T07:20:19Z —
2026-12-18T07:20:19Z) и сохранил его в SQLite (`telemetry_reports`, всего записей 2 —
старая сохранена).

Фактические показатели отчёта:

- запросов: **18** (обычные запросы за 24 ч; 3 тестовых события исключены, т.к.
  `include_test_events=false`);
- токены: `input/output/total = null`, `calls_missing_usage: 36` — mock-провайдер не
  возвращает usage;
- стоимость: `available: false`, `estimated_cost: null`, `pricing_source:
  unavailable`, `calls_without_cost: 36` — usage отсутствует и цена модели не задана;
- среднее/максимальное время ответа: **0.000278 / 0.001070 с**;
- ошибки: **0**, error rate **0.00%**;
- повторы: attempts=0, successes=0, failures=0;
- самые медленные запросы: `agent_chat` 0.1622 / 0.0984 / 0.0900 с;
- инструменты: `monitoring_observer` calls=17, ok=17, errors=0;
  `translate_text` calls=1, ok=1, errors=0;
- причины недоступности показателей: `missing_data: ["usage_unavailable",
  "estimated_cost_unavailable"]`;
- доставка: `delivery_status: "not_configured"`,
  `delivery_error: "telegram_credentials_not_configured"`.

Путь с реальными токенами и стоимостью (при usage провайдера и настроенном
`MODEL_PRICING_JSON`) проверен существующим тестом
`test_daily_report_local_save_and_telegram_delivery` и тестами метрик.

## 6. Проверены ли alerts

Да, на реальном стеке через `POST /internal/monitoring/alerts/evaluate?include_test_events=true`:

- первый вызов создал 1 алерт `error_rate_spike`,
  `id=781feab5bf224219afa141131ee54e86`, окно 15 минут,
  `actual_value: 0.5` (50.00%), `threshold: 0.25` (25.00%),
  сообщение «Доля ошибок 50.00% за последние 15 мин превышает порог 25.00%
  (ошибок 2 из 4)», `test_event: true`,
  `delivery_status: "not_configured"`,
  `delivery_error: "telegram_credentials_not_configured"`;
- повторный вызов в пределах cooldown вернул `count: 0, alerts: []` — дубликат
  подавлен уникальным `dedupe_key: error_rate_spike:test:5991927`;
- в `telemetry_alerts` / `GET /internal/monitoring/alerts` ровно 1 запись.

В тестах также проверены `response_time_spike`, `daily_budget_exceeded` и отправка
через записывающий mock-notifier.

## 7. Статус Telegram

- В live-окружении `TELEGRAM_BOT_TOKEN` и `TELEGRAM_CHAT_ID` не заданы (пустые),
  поэтому реальные сообщения **не отправлялись**;
- алерт и ежедневный отчёт сохранены локально со статусом `not_configured` и
  причиной `telegram_credentials_not_configured`;
- ветка успешной доставки проверена только тестом с `httpx.MockTransport`
  (`test_daily_report_local_save_and_telegram_delivery`): запрос на
  `sendMessage` формируется, токен не попадает в payload/ошибки; для алертов —
  `test_alert_thresholds_events_and_dedupe` с локальным `RecordingNotifier`;
- **ограничение:** без реальных credentials живая отправка в Telegram не проверялась
  (и не должна была выполняться без отдельного разрешения).

## 8. Grafana, Prometheus и скриншоты

- `GET http://localhost:3000/api/health` → `database: ok`, `version: 11.4.0`;
- `GET http://localhost:9090/-/ready` → `Prometheus Server is Ready.`;
- Prometheus targets: `prometheus` — `up`, `salttalk-backend` — `up`;
- dashboard `salttalk-agent-observer` «SaltTalk — Agent Observer» загружается,
  9 панелей: «Количество запросов», «Input/output tokens», «Оценочная стоимость»,
  «Время ответа», «Ошибки и error rate», «Повторные попытки», «Вызовы инструментов»,
  «Успешность инструментов», «Самые медленные операции»;
- Prometheus API подтвердил данные для запросов, p95 времени ответа, вызовов и
  успешности инструментов, самых медленных операций;
- все панели dashboard используют фильтр `test_event="false"`, поэтому тестовые
  события не смешиваются с обычными метриками (на скриншоте Grafana видны обычные
  данные, а панели ошибок/токенов/стоимости показывают `No data` — ошибок среди
  обычных запросов нет, usage/цена mock недоступны);
- `http://localhost:8081/metrics` и
  `http://localhost:8081/internal/monitoring/summary` возвращают `404` (Nginx не
  публикует внутренние endpoints);
- реальные скриншоты (сняты headless Chrome с работающего стека):
  - `screenshots/day33-grafana.png` — dashboard с данными;
  - `screenshots/day33-prometheus.png` — Graph/Table с `salttalk_agent_requests_total`
    (`test_event="false"`);
  - `screenshots/day33-observer.png` — ответ AI-напарника по вопросу
    «Что изменилось после тестовой ошибки?» с tool trace «Проверить состояние» и
    фактическими числами (ошибок 2, пометка об учёте тестовых событий).

## 9. Ограничения

- Mock-провайдер не возвращает `usage`, поэтому в live-отчёте и Observer токены и
  стоимость честно помечены как недоступные; расчёт стоимости проверен тестами с
  настроенным `MODEL_PRICING_JSON`.
- Внутренние endpoints `/metrics`, `/internal/monitoring/*` не опубликованы через
  Nginx и backend `:8000` не проброшен на хост — для демо используются
  `docker compose exec -T backend`.
- Prometheus-счётчики живут в памяти backend-процесса и сбрасываются при пересоздании
  контейнера backend (`docker compose up -d --no-deps backend`). SQLite-телеметрия и
  события с `test_event=true` при этом сохраняются. Поэтому для показа
  `salttalk_synthetic_events_total` в Prometheus нужно смотреть его до выключения
  тестового режима (после scrape ~15 с); в проведённой проверке серии с
  `test_event="true"` зафиксированы в `/metrics` до пересоздания backend, а Grafana
  после восстановления показывает обычные метрики.
- `MONITORING_TEST_MODE` включался через переменную окружения команды `docker compose`,
  а не через изменение `.env`; после проверки режим возвращён в `false`.
- Реальные Telegram-сообщения и платные AI API не использовались.
- Изменения не коммитились и не отправлялись в remote.

## 10. Новые и изменённые файлы (в рамках этой задачи)

Новые:

- `docs/day33-demo-script.md`
- `docs/day33-final-report.md`
- `screenshots/day33-grafana.png`
- `screenshots/day33-prometheus.png`
- `screenshots/day33-observer.png`

Изменённые:

- `backend/app/ai/mock.py` — маршрутизация вопроса о текущем состоянии сервиса в
  `monitoring_observer`, человекочитаемое отображение отсутствующих метрик и
  `missing_data`/`include_test_events` в ответе Observer.
- `backend/tests/test_mock_agent_routing.py` — тесты на 7 мониторинговых вопросов и
  совпадение ответа с реальной телеметрией.

(Остальные изменения рабочего дерева, включая `backend/app/monitoring/`, dashboard,
`docker-compose.yml`, UI и существующие тесты, были в проекте до этой задачи и не
переписывались.)

## 11. Результаты проверок

| Проверка | Результат |
|---|---|
| `backend/.venv/bin/python -m pytest backend/tests/test_monitoring_api.py backend/tests/test_monitoring_metrics.py backend/tests/test_mock_agent_routing.py -q` | **37 passed** |
| `npm run typecheck` | успешно (`contracts`, `api-client`, `web`, `mobile`) |
| `npm run build:web` | успешно (`vite build`, 27 modules, dist собран) |
| `docker compose config --quiet` | успешно |
| Grafana readiness `http://localhost:3000/api/health` | 200, `database: ok` |
| Prometheus readiness `http://localhost:9090/-/ready` | 200, `Prometheus Server is Ready.` |
| Prometheus targets | `salttalk-backend: up`, `prometheus: up` |
| Dashboard `salttalk-agent-observer` | загружается, 9 панелей, данные есть |
| Реальный Observer-сценарий через UI | 7 вопросов + контрольный вопрос, все 8 ответов с tool trace `monitoring_observer` |
| Проверка намеренной ошибки | 2 error + 1 delay 0.5 с, разделение `test_event`, алерт и dedupe подтверждены |
| Ежедневный отчёт | сформирован, сохранён в SQLite, `delivery_status=not_configured` |
| Client tests | не запускались: клиентский код не менялся |
