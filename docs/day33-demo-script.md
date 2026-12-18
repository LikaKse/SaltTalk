# SaltTalk — Day 33. Сценарий демонстрации (5–7 минут)

Демонстрация показывает полный контур мониторинга SaltTalk: Prometheus, Grafana,
SQLite-телеметрию, Agent Observer, ежедневный отчёт и алерты. Все действия локальные,
без платных AI API, без реальных Telegram-сообщений и без удаления volumes/SQLite.

> В этом окружении Nginx опубликован на порту `8081` (порт вычисляется командой
> `docker compose port nginx 80`). Если у вас свободен `8080`, используйте его.
> Backend `:8000` и `/internal/*` намеренно не опубликованы через Nginx — для
> внутренних запросов ниже используется `docker compose exec -T backend`.

## Подготовка терминала (один раз перед записью)

```bash
cd ~/work/SaltTalk

# Адрес веб-интерфейса SaltTalk через Nginx
export WEB_URL="http://127.0.0.1:$(docker compose port nginx 80 | awk -F: '{print $NF}')"
echo "$WEB_URL"   # в этом окружении: http://127.0.0.1:8081

# Если стек ещё не запущен (volumes сохраняются):
# ./scripts/deploy-local.sh
# После изменения backend-кода пересобрать только backend:
# docker compose build backend && docker compose up -d --no-deps backend

# Хелпер для внутреннего API мониторинга (backend не опубликован наружу):
mon() {
  docker compose exec -T backend python - "$@" <<'PY'
import json, sys, urllib.request
method, path = sys.argv[1], sys.argv[2]
body = sys.argv[3].encode() if len(sys.argv) > 3 else None
req = urllib.request.Request(
    "http://127.0.0.1:8000" + path,
    data=body,
    method=method,
    headers={"Content-Type": "application/json"},
)
with urllib.request.urlopen(req, timeout=15) as response:
    print(json.dumps(json.load(response), ensure_ascii=False, indent=2))
PY
}
```

Перед стартом убедиться, что тестовый режим выключен и стек здоров:

```bash
docker compose ps
docker compose exec -T backend python -c \
  'import os; print("MONITORING_TEST_MODE=", os.getenv("MONITORING_TEST_MODE"))'
# Ожидается: MONITORING_TEST_MODE= false
```

---

## 0:00–0:30 — Шаг 1. Архитектура мониторинга

**Что открыть:** слайд/README или просто терминал с диаграммой из `README.md`
(раздел «Day 33 — Monitoring и Agent Observer»).

**Что показать на экране:**

```text
backend FastAPI (:8000 внутри Docker)
  ├─ /metrics ───────────────► Prometheus (:9090, scrape каждые 15s)
  ├─ SQLite telemetry_* ─────► /internal/monitoring/* ──► Agent Observer
  ├─ MonitoringScheduler ────► ежедневный отчёт + проверка алертов
  └─ TelegramNotifier ───────► Telegram (только если заданы token + chat_id)
Grafana (:3000) ──datasource──► Prometheus, dashboard «SaltTalk — Agent Observer»
```

**Что сказать:** все метрики содержат метку `test_event="false|true"`; контролируемые
тестовые события помечаются `test_event="true"` и не смешиваются с обычными метриками
(API телеметрии по умолчанию их исключает, dashboard фильтрует `test_event="false"`).
Observer — read-only инструмент `monitoring_observer`, который читает агрегаты
телеметрии и не может изменять или удалять данные.

---

## 0:30–1:15 — Шаг 2. Grafana и Prometheus

**Что открыть:**

1. `http://localhost:9090` — Prometheus.
   - `Status → Targets`: оба target (`salttalk-backend`, `prometheus`) в статусе **UP**.
   - `Graph`: запрос `salttalk_agent_requests_total` → таблица/график с метками
     `test_event="false"`.
2. `http://localhost:3000` — Grafana (локально; логин `admin`, пароль из
   `GRAFANA_ADMIN_PASSWORD`, по умолчанию `admin`).
   - Открыть `Dashboards → SaltTalk → SaltTalk — Agent Observer`.
   - Убедиться, что dashboard загрузился: 9 панелей.

**Что должно произойти / что показать:**

- панель «Количество запросов» показывает график;
- «Время ответа» показывает `model p95` / `agent p95`;
- «Вызовы инструментов» и «Успешность инструментов» показывают `monitoring_observer`
  и/или `translate_text`;
- «Самые медленные операции» показывает таблицу операций;
- панели токенов/стоимости могут показывать `No data` — это честно, потому что
  mock-провайдер не возвращает usage и цена модели не настроена.

**Точные проверки в терминале (опционально):**

```bash
curl -fsS http://localhost:9090/-/ready && echo
curl -fsS http://localhost:3000/api/health && echo
curl -sS 'http://localhost:9090/api/v1/targets' | python3 -c \
  'import sys,json; d=json.load(sys.stdin); print([(t["labels"]["job"], t["health"]) for t in d["data"]["activeTargets"]])'
# Ожидается: [('prometheus', 'up'), ('salttalk-backend', 'up')]
```

---

## 1:15–1:40 — Шаг 3. Исходная сводка и обычный запрос

**В терминале — исходная сводка до поломки:**

```bash
mon GET '/internal/monitoring/summary?period=1h'
```

Запомнить/показать на экране `requests_count`, `errors_count`, `error_rate`,
`tool_calls_count`, `missing_data`. В чистом окружении за последний час может быть
`requests_count: 0` и `missing_data: ["no_requests_in_period", ...]`.

**В браузере:** открыть `$WEB_URL/#agent` (в этом окружении
`http://127.0.0.1:8081/#agent`), в поле «Сообщение агенту» ввести:

```text
Переведи «мама» на солёный язык
```

Нажать «Отправить напарнику» / Enter.

**Что должно произойти:** ответ «Перевод на солёный язык: масамаса», в блоке
«Действия напарника» — `translate_text` со статусом «выполнен». Это обычный запрос,
он не сохраняет перевод в историю пользователя (нет подтверждения `save_translation`).

**То же через API (для терминальной записи):**

```bash
curl -sS -X POST "$WEB_URL/api/agent/chat" \
  -H 'Content-Type: application/json' \
  -d '{"message":"Переведи «мама» на солёный язык"}'
```

---

## 1:40–2:40 — Шаг 4. Намеренная тестовая ошибка и задержка

**Включить тестовый режим, сохранив volumes** (пересоздаётся только backend,
`salttalk-data` не удаляется):

```bash
MONITORING_TEST_MODE=true docker compose up -d --no-deps backend
until curl -fsS "$WEB_URL/health" >/dev/null; do sleep 1; done
docker compose ps backend
docker compose exec -T backend python -c \
  'import os; print("MONITORING_TEST_MODE=", os.getenv("MONITORING_TEST_MODE"))'
# Ожидается: MONITORING_TEST_MODE= true
```

**Создать 2 контролируемых ошибки и 1 задержку 0.5 с:**

```bash
mon POST '/internal/monitoring/simulate' '{"kind":"error"}'
mon POST '/internal/monitoring/simulate' '{"kind":"error"}'
mon POST '/internal/monitoring/simulate' '{"kind":"delay","delay_seconds":0.5}'
```

**Что должно произойти:** в каждом ответе `test_event: true`,
`synthetic_label: "controlled_test_error"` / `"controlled_test_delay"`,
у задержки `duration_seconds` ≈ `0.5`.

**Проверить, что события попали в мониторинг и отделены от обычных:**

```bash
# Обычная сводка — тестовые события НЕ учитываются:
mon GET '/internal/monitoring/summary?period=1h'
# Сводка с тестовыми событиями:
mon GET '/internal/monitoring/summary?period=1h&include_test_events=true'
```

Ожидается (если до этого был 1 обычный запрос):
обычная сводка — `requests_count: 1, errors_count: 0`;
с тестовыми — `requests_count: 4, errors_count: 2, error_rate: 0.5`,
`max_response_time_seconds >= 0.5`.

**Показать метки Prometheus (без публикации `/metrics` наружу):**

```bash
docker compose exec -T backend python - <<'PY'
import urllib.request
text = urllib.request.urlopen("http://127.0.0.1:8000/metrics").read().decode()
for line in text.splitlines():
    if line.startswith("#"):
        continue
    if 'test_event="true"' in line or line.startswith("salttalk_synthetic_events_total"):
        print(line)
PY
```

Ожидается наличие строк с `test_event="true"` для `synthetic_error` /
`synthetic_delay`, а также `salttalk_synthetic_events_total{kind="error"} 2.0` и
`kind="delay" 1.0`. Обычные запросы идут с `test_event="false"`.

**На экране Prometheus (если открыт):** через 15–30 с (один scrape) в Graph
запрос `salttalk_synthetic_events_total` показывает тестовые события.
На dashboard Grafana тестовые события не появляются, потому что все панели
фильтруют `test_event="false"`.

**Сразу после создания ошибок — проверить алерт и защиту от повторов** (пока доля
ошибок в 15-минутном окне выше порога 25%):

```bash
mon POST '/internal/monitoring/alerts/evaluate?include_test_events=true'
mon POST '/internal/monitoring/alerts/evaluate?include_test_events=true'
mon GET '/internal/monitoring/alerts?limit=5'
```

**Что должно произойти:** первый вызов создаёт `error_rate_spike` (например,
`actual_value: 0.5`, `threshold: 0.25`, `test_event: true`,
`delivery_status: "not_configured"`), второй возвращает `count: 0` — повторное
уведомление подавляется `dedupe_key` на окно cooldown (300 с). Если в окне уже было
много обычных запросов и доля ошибок ниже 25%, создайте ещё контролируемые ошибки.

---

## 2:40–4:10 — Шаги 5–6. Вопросы Agent Observer и реальные метрики

**Что открыть:** `$WEB_URL/#agent`.

**Ввести в чат и нажать Enter:**

```text
Как сейчас работает SaltTalk?
```

**Что должно произойти / что показать на экране:**

- в блоке «Действия напарника» появляется `Проверить состояние` → `выполнен`
  (это вызов `monitoring_observer`);
- в ответе есть период анализа, `Запросов: ...`, `модельных вызовов`, `Ошибок`,
  доля ошибок, токены (`нет данных`), стоимость (`нет данных`), среднее/макс время
  ответа, повторы, число вызовов инструментов и строка `Недостающие данные:
  usage_unavailable, estimated_cost_unavailable`;
- числа совпадают с `/internal/monitoring/summary?period=1h` (тестовые события по
  умолчанию не входят, поэтому `Ошибок: 0`).

**Второй вопрос — про тестовую ошибку:**

```text
Что изменилось после тестовой ошибки?
```

**Что должно произойти:** вызывается `monitoring_observer` с
`report_type=comparison`, `period=1h`, `include_test_events=true`; в ответе:

- `Запросов сейчас: ...`, `ошибок: 2`, `стоимость: нет данных`;
- `В предыдущем периоде запросов: 0, ошибок: 0`;
- `Изменение числа ошибок: 2 (percent=нет данных)`;
- строка `Учитывались тестовые события (include_test_events=true)`;
- `Недостающие данные: usage_unavailable, estimated_cost_unavailable,
  no_previous_period_data`.

Это именно фактические значения telemetry, а не заранее заготовленный текст:
mock-провайдер только маршрутизирует вопрос в инструмент, а текст строится из
`facts` ответа `monitoring_observer`. На экране можно дополнительно открыть
DevTools/терминал и сравнить `facts` в ответе API с `/internal/monitoring/summary`.

**Остальные вопросы из проверки (можно быстро повторить в чате):**

| Вопрос | Ожидаемый вызов Observer |
|---|---|
| `Сколько запросов было за последний час?` | `monitoring_observer`, `summary`, `1h` |
| `Есть ли ошибки?` | `monitoring_observer`, `errors`, `1h` |
| `Какие запросы были самыми медленными?` | `monitoring_observer`, `slowest`, `1h` |
| `Какие инструменты вызывались чаще всего?` | `monitoring_observer`, `tools`, `1h` |
| `Составь сводку мониторинга за последний час` | `monitoring_observer`, `summary`, `1h` |

---

## 4:10–4:50 — Шаг 7. Ежедневный отчёт

```bash
mon POST '/internal/monitoring/reports/daily'
```

**Что показать на экране:** JSON/text отчёта:

- `Запросов: N` (обычные запросы за 24 часа, без тестовых событий);
- `Токены: input=нет данных, output=нет данных, total=нет данных` и
  `Оценочная стоимость: unavailable ...` — mock-провайдер не возвращает usage,
  цена модели не настроена; в `missing_data` будет `usage_unavailable`,
  `estimated_cost_unavailable`;
- среднее/максимальное время ответа, доля ошибок, повторы;
- самые медленные запросы и топ инструментов;
- `delivery_status: "not_configured"` (Telegram credentials не заданы).

**Проверить сохранение в SQLite:**

```bash
mon GET '/internal/monitoring/reports?limit=5'
docker compose exec -T backend python - <<'PY'
import sqlite3
c = sqlite3.connect("file:/data/salttalk.sqlite3?mode=ro", uri=True)
print(c.execute(
    "select id, report_type, delivery_status, test_event, created_at "
    "from telemetry_reports order by created_at desc limit 3"
).fetchall())
PY
```

Ожидается новая запись в `telemetry_reports` со статусом `not_configured`.
При наличии реального usage и настроенного `MODEL_PRICING_JSON` отчёт показывает
токены и стоимость (это проверено тестами, см. `docs/day33-final-report.md`).

---

## 4:50–5:30 — Шаг 8. Alerts и Telegram с честными ограничениями

**Что показать:**

```bash
mon GET '/internal/monitoring/alerts?limit=5'
docker compose exec -T backend python - <<'PY'
import os
print("TELEGRAM_BOT_TOKEN set:", bool(os.getenv("TELEGRAM_BOT_TOKEN")))
print("TELEGRAM_CHAT_ID set:", bool(os.getenv("TELEGRAM_CHAT_ID")))
PY
```

**Что сказать:** алерт `error_rate_spike` уже создан на шаге 4 (или создать сейчас
повторно после новой тестовой ошибки). `delivery_status = not_configured`,
`delivery_error = telegram_credentials_not_configured` — реальные Telegram-сообщения
не отправлялись. Безопасная отправка через `httpx.MockTransport` (без сети) и
дедупликация повторных уведомлений проверены тестами
`test_daily_report_local_save_and_telegram_delivery` и
`test_alert_thresholds_events_and_dedupe`. При заданных `TELEGRAM_BOT_TOKEN` и
`TELEGRAM_CHAT_ID` notifier отправляет `sendMessage`; для демо не задаём реальные
credentials и не шлём сообщения.

---

## 5:30–6:00 — Шаг 9. Выключить тестовый режим и завершить

```bash
MONITORING_TEST_MODE=false docker compose up -d --no-deps backend
until curl -fsS "$WEB_URL/health" >/dev/null; do sleep 1; done
docker compose ps backend
```

**Проверить, что тестовый режим выключен:**

```bash
docker compose exec -T backend python - <<'PY'
import json, urllib.request, urllib.error
req = urllib.request.Request(
    "http://127.0.0.1:8000/internal/monitoring/simulate",
    data=b'{"kind":"error"}',
    method="POST",
    headers={"Content-Type": "application/json"},
)
try:
    urllib.request.urlopen(req)
except urllib.error.HTTPError as exc:
    print(exc.code, exc.read().decode())
PY
# Ожидается: 404 {"detail":"Not found."}
```

**Что сказать в выводах:** мониторинг, телеметрия SQLite, Prometheus, Grafana,
Observer, отчёты и алерты работают воспроизводимо; тестовый режим выключен,
volumes/SQLite сохранены, реальные Telegram-сообщения и платные AI API не
использовались; ограничения — mock-провайдер без usage/стоимости, внутренние
endpoints доступны только внутри Docker-сети, Telegram credentials не настроены.
