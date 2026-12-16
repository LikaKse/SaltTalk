# SaltTalk — Day31 / M1–M2

SaltTalk — переводчик с обычного русского языка на детский «солёный язык» и обратно,
а также AI-помощник, который придумывает забавную фразу по запросу и объясняет её смысл.

Монорепозиторий содержит три слоя:

- **Backend** — Python 3.12 + FastAPI;
- **Web** — React 19 + TypeScript + Vite;
- **Mobile** — React Native + Expo;
- **packages/** — общие TypeScript-контракты и API-клиент для web и mobile.

Перевод реализован **детерминированным алгоритмом без LLM**. AI-запросы идут только через
backend; клиенты не обращаются к модели напрямую и не содержат API-ключей.

---

## Статус M2 — READY

M2 развивает интерфейсы web и mobile поверх существующего backend и общих пакетов.
Публичные контракты API, алгоритм перевода и общий `@salttalk/api-client` сохранены;
web и mobile по-прежнему не дублируют запросы к backend в компонентах.

### Что работает в Web

- переключение направлений «Обычный → Солёный» и «Солёный → Обычный»;
- большое поле ввода (до 10 000 символов) со счётчиком, примерами и очисткой;
- перевод по кнопке и по `Ctrl`/`⌘` + `Enter`, состояние загрузки со спиннером;
- результат с копированием в буфер обмена (Clipboard API + fallback для старых/небезопасных
  контекстов), подтверждением «Скопировано» и сообщением при ошибке копирования;
- очистка текста, результата и ошибок переводчика;
- обработка пустого ввода и ошибок API (включая недоступный backend);
- отдельный блок AI-помощника: запрос/тема, обычная фраза, солёный перевод, объяснение,
  копирование солёной фразы, очистка полей и результата;
- честное отображение AI: бейдж `MOCK · без вызова AI-модели`, поля `provider`, `is_mock`,
  `model`, `notice`; для реального провайдера — бейдж `AI · provider / model`;
- адаптивная вёрстка, видимый фокус, `aria-live` и `role="alert"` для обратной связи.

### Что работает в Mobile (React Native / Expo)

- оба направления перевода, поле ввода (до 10 000 символов), счётчик, примеры и результат;
- кнопка перевода с индикатором загрузки, обработка ошибок API и пустого ввода;
- копирование результата и солёной AI-фразы через `expo-clipboard` с подтверждением
  «Скопировано» и сообщением при ошибке;
- очистка полей, результата и ошибок переводчика;
- AI-помощник: тема/запрос, обычная фраза, солёный перевод, объяснение, копирование
  солёной фразы, очистка;
- честный mock/real статус: бейдж, `provider`, `is_mock`, `model`, `notice`;
- `KeyboardAvoidingView`, `SafeAreaView`, адаптация под узкие экраны и увеличенные поля.

**Статус M2:** `READY`. Native-приложение не запускалось на iOS/Android симуляторе в этом
окружении; проверены typecheck, Expo export для web и android, а также интерактивный сценарий
mobile-бандла в браузере (Expo web). Подробности — в разделах ниже.

---

## M3.1 — Docker Compose, Nginx и локальный LAN-запуск

Стек контейнеров:

```text
телефон / браузер :${HTTP_PORT} (по умолчанию 8080)
                 │
                 ▼
        nginx (reverse proxy, published 0.0.0.0:${HTTP_PORT})
          ├── /                 → web (nginx: static production build, :8080)
          ├── /api/*, /health   → backend (FastAPI/uvicorn, :8000)
          └── /nginx-health     → health самого proxy
```

- Наружу опубликован только `nginx`; `backend` и `web` доступны только во внутренней сети
  Compose (`expose`, без `ports`).
- `backend` работает не от root (`salttalk`), с `no-new-privileges` и `cap_drop: ALL`.
- `web` — multi-stage Dockerfile: `node:22-bookworm-slim` собирает общие пакеты и production
  Vite-бандл, `nginx:1.27-alpine` раздаёт статику с SPA fallback и кэшированием ассетов.
- Web в production использует same-origin API (`window.location.origin`), если
  `VITE_API_URL` пуст; поэтому приложение и API работают с любого адреса (localhost, LAN IP,
  будущий домен VPS) без пересборки под IP. Для dev-режима сохранён `http://localhost:8000`.
- Nginx proxy резолвит `backend`/`web` через Docker DNS с `valid=10s`, поэтому переживает
  пересоздание контейнеров.
- `restart: unless-stopped`, healthcheck'и у всех трёх сервисов, `init: true`.

### Файлы M3.1

- `backend/Dockerfile`, `backend/.dockerignore`
- `web/Dockerfile`, `web/nginx.conf`, корневой `.dockerignore`
- `docker-compose.yml`
- `deploy/nginx/default.conf` — reverse proxy
- `scripts/deploy-local.sh`, `scripts/stop-local.sh`
- `.env.example` — локальные/Compose-переменные (без секретов)
- `deploy/vps.env.example`, `deploy/README.md` — переносимая конфигурация для VPS

### Локальный запуск в Docker (Mac + телефон по Wi-Fi)

Требуется установленный и запущенный Docker Desktop (скрипт не устанавливает Docker).

```bash
cd ~/work/SaltTalk
./scripts/deploy-local.sh
./scripts/stop-local.sh
```

`deploy-local.sh`:

1. проверяет Docker CLI, Compose и daemon;
2. собирает образы и поднимает `backend`, `web`, `nginx`;
3. определяет LAN IP Mac (`en0`/default route; можно задать `LAN_IP=...`);
4. если порт `8080` занят другим процессом, автоматически выбирает следующий свободный
   (`8081`, `8082`, …) и сообщает об этом; можно заранее задать `HTTP_PORT=...` в окружении
   или `.env`;
5. ждёт `GET /health` через Nginx и печатает адреса.

Адреса для текущего Mac (LAN IP `192.168.100.212`, порт `8081`, так как `8080` занят
посторонним контейнером):

- Mac: `http://localhost:8081`
- телефон (тот же Wi-Fi): `http://192.168.100.212:8081`
- health: `http://192.168.100.212:8081/health`
- mobile Expo (`EXPO_PUBLIC_API_URL`): `http://192.168.100.212:8081` — `/health` и `/api/*`
  проксируются тем же Nginx.

Если телефон не открывает страницу: проверьте, что он в той же Wi-Fi сети, и разрешите
входящие подключения для Docker в системном firewall Mac.

### Перенос на VPS

Конфигурация не содержит Mac-специфичных путей и IP: достаточно перенести репозиторий,
создать `.env` по `deploy/vps.env.example` (домен, `HTTP_PORT=80`, `CORS_ORIGINS`, при
необходимости AI-ключ) и выполнить `docker compose up -d --build`. Для TLS рекомендуется
внешний Caddy/Traefik/системный Nginx перед контейнером (`HTTP_BIND=127.0.0.1`,
`HTTP_PORT=8080`). Подробнее — в `deploy/README.md`.

### Результаты проверок M3.1

- `docker compose config` — валиден; образы `salttalk-backend:local` и `salttalk-web:local`
  собраны; `nginx:1.27-alpine` запущен.
- Все три контейнера `healthy`; наружу опубликован только `nginx` (`0.0.0.0:8081->80/tcp`),
  прямой порт backend `8000` на хосте недоступен.
- Через Nginx по LAN IP `192.168.100.212:8081`: `/health` → `ok`/`mock`/`is_mock: true`;
  `/api/translate` и `/api/translate/decode` — прямой и обратный перевод с эмодзи и цифрами;
  `/api/ai/generate` — `provider: mock`, `is_mock: true`, `notice`, солёная фраза
  декодируется обратно; production web и JS-ассет отдаются с `200`.
- Web в headless Chrome по LAN IP: статус `API онлайн · AI: mock (mock)`, интерфейс
  переводчика и AI-блока отрисован (same-origin API работает).
- `docker compose restart` → все сервисы снова `healthy`; health, оба направления перевода
  и AI mock работают после перезапуска.
- Примечание: `HTTP_PORT=8080` на машине был занят посторонним контейнером `draco-front-1`;
  он не изменялся, `deploy-local.sh` автоматически выбрал `8081`.

---

## M3.2 — GitHub Actions CI и автоматический локальный деплой

Workflows находятся в `.github/workflows/` и рассчитаны на то, что **корнем GitHub-репозитория
`LikaKse/SaltTalk` является сам каталог проекта SaltTalk** (GitHub не запускает workflow из
вложенного каталога другого репозитория). Все пути в workflow относительные и не зависят от
родительского каталога.

### Workflow `ci.yml`

- Триггеры: любой `push` и любой `pull_request`.
- `permissions: contents: read` на уровне всего workflow; секреты не используются.
- `runs-on: ubuntu-latest` (GitHub-hosted), `concurrency` с отменой устаревших запусков.
- Jobs:
  - `backend-tests` — Python 3.12, установка `backend/requirements-dev.txt`, `python -m pytest`;
  - `frontend` — Node из `.nvmrc`, `npm ci`, `npm run typecheck` (сборка `@salttalk/contracts`
    и `@salttalk/api-client` + `tsc` для web и mobile), `npm run test:client`, `npm run build:web`;
  - `docker-compose-config` — `docker compose config --quiet`,
    `docker compose --env-file deploy/vps.env.example config --quiet`, `bash -n` для
    `scripts/deploy-local.sh`, `scripts/stop-local.sh`, `scripts/with-node.sh`.
- Actions закреплены на commit SHA с комментарием версии (`actions/checkout`,
  `actions/setup-python`, `actions/setup-node`).

### Workflow `deploy-local.yml`

- Триггер: **только** `push` в ветку `main` (`pull_request`, `workflow_dispatch` и другие
  события отсутствуют).
- Дополнительная проверка в job: `github.event_name == 'push' && github.ref == 'refs/heads/main'`.
- `runs-on: [self-hosted, macOS, salttalk-local]` — только Mac-runner с меткой
  `salttalk-local`.
- `permissions: contents: read`; секреты не используются.
- `concurrency: salttalk-local-deploy`, `cancel-in-progress: false` — деплои выполняются по
  одному, новый не отменяет уже идущий.
- Шаги: checkout `main` (`persist-credentials: false`, `clean: true`, `fetch-depth: 1`) →
  проверка `GITHUB_EVENT_NAME=push` и `GITHUB_REF=refs/heads/main` → вызов существующего
  `./scripts/deploy-local.sh`.
- Необязательная переменная репозитория `SALTALK_LAN_IP` (не секрет) передаётся в `LAN_IP`;
  если она пуста, скрипт определяет LAN IP автоматически. Реальные секреты workflow не нужны.

### Безопасность workflow

- Минимальные права: только `contents: read`, без `write`-прав и без `GITHUB_TOKEN` в
  `persist-credentials`.
- В workflow нет `secrets.*`, ключи не выводятся и не передаются; `.env` остаётся в
  `.gitignore`.
- Deploy-workflow не запускается на `pull_request` и не использует `pull_request_target`,
  поэтому непроверенный код из PR не попадает на self-hosted runner. PR-код выполняет только
  `ci.yml` на GitHub-hosted `ubuntu-latest` с read-only токеном.
- `scripts/deploy-local.sh` запускается только для коммита из `main`; для дополнительной
  защиты ветку `main` стоит закрыть branch protection/ruleset (PR + обязательный CI +
  запрет прямых push).
- В self-hosted workflow используется только официальный `actions/checkout`, закреплённый на
  commit SHA. Не добавляйте на этот Mac другие workflows, доступные из PR. Для публичного
  репозитория self-hosted runner рекомендуется не использовать (или ограничить runner group
  доверенными workflows и включить approval для fork PR): недоверенный PR не должен получать
  доступ к метке `salttalk-local`.

### Ручная настройка self-hosted runner на Mac

Эти действия **не выполнялись** (по условию M3.2 runner не устанавливался и не
регистрировался). Нужны права администратора репозитория GitHub.

1. **Предварительно:** на Mac установлен и запущен Docker Desktop (с доступом к нему у
   текущего пользователя), Mac подключён к сети, в GitHub включены Actions.
2. В GitHub откройте `Settings → Actions → Runners → New self-hosted runner`, выберите
   `macOS` и скопируйте команды скачивания/распаковки runner из UI. Используйте отдельный
   каталог вне проекта, например `~/actions-runner-salttalk`.
3. Зарегистрируйте runner с меткой `salttalk-local` (команду `config.sh` с токеном из UI
   выполните в терминале Mac; токен одноразовый, его не нужно добавлять в репозиторий или
   workflow):

   ```bash
   mkdir -p ~/actions-runner-salttalk
   cd ~/actions-runner-salttalk
   # здесь выполните команды скачивания и распаковки из GitHub UI

   ./config.sh \
     --url https://github.com/<owner>/<repo> \
     --token <RUNNER_TOKEN_ИЗ_GITHUB_UI> \
     --name salttalk-mac \
     --labels salttalk-local \
     --work _work
   ```

   GitHub автоматически добавит системные метки `self-hosted`, `macOS` (и метку
   архитектуры); workflow выбирает runner по `[self-hosted, macOS, salttalk-local]`.
4. Установите и запустите runner как пользовательский сервис (без `sudo`, чтобы сервис имел
   доступ к Docker Desktop текущего пользователя):

   ```bash
   ./svc.sh install
   ./svc.sh start
   ./svc.sh status
   ```

   Альтернатива без установки сервиса — `./run.sh` в открытом терминале. Для удаления runner
   используйте `./config.sh remove --token <REMOVE_TOKEN_ИЗ_GITHUB_UI>`.
5. Включите автозапуск Docker Desktop при входе в систему и при необходимости разрешите
   входящие подключения Docker в firewall Mac (это уже требовалось для `deploy-local.sh`).

### Какие настройки нужны в GitHub

- **Actions → General → Workflow permissions:** `Read repository contents` (соответствует
  `permissions: contents: read`); при желании ограничьте разрешённые actions только
  `actions/*` — workflow использует только официальные actions.
- **Runners:** зарегистрированный self-hosted runner с метками `self-hosted`, `macOS`,
  `salttalk-local` в статусе Online.
- **Secrets:** ничего добавлять не нужно. При необходимости задайте **Actions variable**
  (не secret) `SALTALK_LAN_IP=192.168.100.212` в `Settings → Secrets and variables →
  Actions → Variables`.
- **Branch protection / ruleset для `main`:** обязательный pull request, обязательный статус
  CI, запрет прямых push в `main` — чтобы на self-hosted runner попадал только проверенный
  код.
- **Environment protection:** не требуется; workflow не использует `environment`.

### Как работает автоматический деплой

1. Изменения попадают в `main` (через merge проверенного PR или разрешённый push).
2. GitHub запускает `deploy-local.yml`; job попадает в очередь self-hosted runner’а
   `salttalk-local`.
3. Runner скачивает `main` в `_work`, проверяет событие/ref и запускает
   `./scripts/deploy-local.sh`.
4. Скрипт собирает образы, поднимает `backend`, `web`, `nginx`, ждёт `/health` и печатает в
   лог адреса, включая LAN URL для телефона. Порт выбирается автоматически, если `8080`
   занят.
5. При падении job становится красным в GitHub Actions; контейнеры могут остаться в
   частично обновлённом состоянии — повторный запуск/ручной `./scripts/deploy-local.sh`
   пересоберёт стек. Автоматического rollback нет.

Важно: `.env` не коммитится и не попадает в checkout runner’а, поэтому автоматический деплой
на Mac использует конфигурацию по умолчанию (`AI_PROVIDER=auto` без ключа → mock). Ключи
реального AI-провайдера через этот workflow не передаются.

### Ограничения локального Mac-хостинга

- Mac должен быть включён, не спать (сон останавливает runner и Docker), подключён к сети;
  Docker Desktop должен быть запущен, а пользовательский LaunchAgent — активен.
- Доступ с телефона работает только в той же локальной сети/Wi-Fi; LAN IP может меняться по
  DHCP (желательно закрепить IP на роутере или задать `SALTALK_LAN_IP`).
- Нет публичного домена и TLS; Mac-хостинг не предназначен для прямого выхода в интернет
  (для VPS используйте `deploy/vps.env.example` и `deploy/README.md`).
- Один runner и один стек на машине; во время деплоя возможно кратковременное пересоздание
  контейнеров. Порт `8080` может быть занят другим ПО — скрипт автоматически берёт следующий
  свободный (`8081` в текущем окружении).
- Автоматический деплой через GitHub Actions **не проверялся запуском**: runner ещё не
  зарегистрирован, push в GitHub не выполнялся. Проверены только конфигурация workflow и
  локальные команды, которые workflow вызывает.

### Проверки M3.2

- YAML обоих workflow разобран без ошибок; проверены триггеры, `permissions`, jobs, шаги и
  отсутствие `pull_request`/`secrets` в deploy-workflow.
- Локально выполнены команды, соответствующие job’ам CI: backend `pytest` — `72 passed`;
  `npm run typecheck`, `npm run test:client` — `6 passed`, `npm run build:web`;
  `docker compose config --quiet` и
  `docker compose --env-file deploy/vps.env.example config --quiet`; `bash -n` для скриптов.
- Автоматический self-hosted деплой из GitHub Actions не запускался (нет
  зарегистрированного runner’а и push в GitHub).

---

## M4 — Android APK (подготовка EAS Build)

В текущем окружении локальная сборка APK не выполнялась: есть Java 17 из Android Studio
(`/Applications/Android Studio.app/Contents/jbr/Contents/Home`), но нет Android SDK
(`ANDROID_HOME`/`ANDROID_SDK_ROOT` не заданы), `adb`, эмулятора и системного Gradle.
Установка Android SDK — тяжёлая системная зависимость, поэтому выбран **EAS Build**
(облачная сборка из managed-проекта Expo).

### Что подготовлено

- `mobile/eas.json` — профиль `preview`: `distribution: internal`, Android `buildType: apk`,
  `EXPO_PUBLIC_API_URL=http://192.168.1.38:8081` (LAN IP Mac и опубликованный порт Nginx
  из `scripts/deploy-local.sh`; при смене IP/порта значение нужно обновить и пересобрать APK).
- `mobile/app.json`:
  - application ID / package: `com.salttalk.mobile`, `versionCode: 1`, `versionName: 0.1.0`;
  - плагин `expo-build-properties` с `android.usesCleartextTraffic: true` — разрешает
    установленному APK обращаться к локальному backend по `http://` в LAN.
- `mobile/package.json` — `eas-build-post-install` собирает workspace-пакеты
  (`@salttalk/contracts`, `@salttalk/api-client`) перед Android-сборкой EAS.
- `mobile/.env.example` — уточнён пример LAN-адреса через Nginx.

### Ручные шаги для получения APK

Требуется аккаунт Expo и согласование использования EAS Build (облачная сборка может
расходовать бесплатную квоту/тариф); в этом окружении вход не выполнялся, сборка не
запускалась.

```bash
cd ~/work/SaltTalk/mobile
npx eas-cli login
npx eas-cli init          # привязать проект к аккаунту Expo, записать projectId
npx eas-cli build -p android --profile preview
```

EAS вернёт ссылку на скачивание APK. Установка на устройство: `adb install <file>.apk` или
перенос файла на телефон. Телефон и Mac должны быть в одной Wi-Fi сети, а локальный стек
(`./scripts/deploy-local.sh`) — запущен; проверять `http://192.168.1.38:8081/health` из
браузера телефона. После установки проверить оба направления перевода, AI mock и
отображение ошибки при недоступном backend (например, выключить Wi-Fi на телефоне).

Альтернатива при установленном Android SDK: `npx expo prebuild -p android` и сборка через
`mobile/android/gradlew` (потребуется Android SDK, JDK 17 и настройка подписи release-APK).

---

## Статус M1 (сохранено)

Реализовано:

- структура монорепозитория `backend` + `web` + `mobile` + `packages`;
- `GET /health`;
- `POST /api/translate` и `POST /api/translate/decode`;
- `POST /api/ai/generate` с провайдерами `mock` и OpenAI-совместимым адаптером;
- детерминированный прямой и обратный перевод;
- общие контракты `@salttalk/contracts` и общий клиент `@salttalk/api-client`;
- запускаемые каркасы web и mobile с переводчиком и AI-помощником;
- unit-тесты алгоритма, API, AI-провайдера и API-клиента;
- конфигурация локального запуска (`.env.example`, npm-скрипты, Expo/Vite config).

**Статус AI-провайдера:** по умолчанию без `OPENAI_API_KEY` используется **mock** — это
локальные заготовки backend, а **не реальный вызов AI-модели**. Mock всегда честно помечается
в ответе (`provider: "mock"`, `is_mock: true`, текстовый `notice`). Реальный
OpenAI-совместимый адаптер написан, но в рамках M1–M2 **не проверялся живым вызовом с ключом**.
Подробности — в разделе [AI-провайдер](#ai-провайдер).

---

## Архитектура

```text
┌──────────────────────┐        ┌──────────────────────────┐
│  web (React + Vite)  │        │ mobile (React Native +   │
│  localhost:5173      │        │ Expo, localhost:8081)    │
└──────────┬───────────┘        └────────────┬─────────────┘
           │  @salttalk/api-client           │
           │  @salttalk/contracts            │
           └────────────────┬────────────────┘
                            │ HTTP/JSON
                            ▼
              ┌───────────────────────────┐
              │  backend (FastAPI :8000)  │
              │                           │
              │  /health                  │
              │  /api/translate ──────────┼──► app/salt.py (encode_salty)
              │  /api/translate/decode ───┼──► app/salt.py (decode_salty)
              │  /api/ai/generate ────────┼──► AIProvider
              │                           │      ├─ mock (локальные заготовки)
              │                           │      └─ openai (OpenAI-compatible API)
              │                           │            ▲
              │                           │            └─ OPENAI_API_KEY только из env backend
              └───────────────────────────┘
```

- **packages/contracts** — типы запросов/ответов и константы маршрутов. Единственный источник
  истины по контрактам — Pydantic-схемы backend (`backend/app/schemas.py`), TypeScript-типы
  повторяют их имена полей (snake_case).
- **packages/api-client** — `createSaltTalkClient({ baseUrl, fetch?, headers?, timeoutMs? })`.
  Использует только `fetch` (работает и в браузере, и в React Native), умеет таймауты и
  преобразует ошибки FastAPI в `SaltTalkApiError`. Секретов внутри клиента нет.
- **web** и **mobile** импортируют один и тот же клиент и типы из workspace-пакетов.

### Структура проекта

```text
SaltTalk/
├── .env.example                  # конфигурация backend (ключи только здесь)
├── .gitignore
├── .nvmrc
├── package.json                  # npm workspaces и общие скрипты
├── package-lock.json
├── tsconfig.base.json
├── scripts/
│   └── with-node.sh              # запуск инструментов Node, которым запущен npm
├── backend/
│   ├── pyproject.toml
│   ├── requirements.txt
│   ├── requirements-dev.txt
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py               # FastAPI, маршруты, CORS
│   │   ├── config.py             # Settings из переменных окружения
│   │   ├── salt.py               # encode_salty / decode_salty
│   │   ├── schemas.py            # Pydantic-контракты
│   │   └── ai/
│   │       ├── __init__.py       # build_provider
│   │       ├── base.py           # AIProvider, ошибки, GeneratedIdea
│   │       ├── mock.py           # MockAIProvider
│   │       └── openai_provider.py# OpenAIProvider (httpx)
│   └── tests/
│       ├── test_salt.py
│       ├── test_api.py
│       └── test_ai_provider.py
├── packages/
│   ├── contracts/
│   │   ├── package.json
│   │   ├── tsconfig.json
│   │   └── src/index.ts
│   └── api-client/
│       ├── package.json
│       ├── tsconfig.json
│       ├── src/index.ts
│       └── test/client.test.mjs
├── web/
│   ├── .env.example              # VITE_API_URL
│   ├── index.html
│   ├── package.json
│   ├── tsconfig.json
│   ├── vite.config.ts
│   └── src/
│       ├── main.tsx
│       ├── App.tsx
│       ├── clipboard.ts         # копирование с fallback
│       ├── styles.css
│       └── vite-env.d.ts
└── mobile/
    ├── .env.example              # EXPO_PUBLIC_API_URL
    ├── app.json
    ├── babel.config.js
    ├── metro.config.js           # monorepo watchFolders/nodeModulesPaths
    ├── expo-env.d.ts
    ├── index.ts
    ├── App.tsx
    ├── package.json
    ├── tsconfig.json
    └── src/api.ts
```

---

## Алгоритм перевода

Файл: `backend/app/salt.py`.

Русские гласные (в обоих регистрах):
`а, е, ё, и, о, у, ы, э, ю, я` → `А, Е, Ё, И, О, У, Ы, Э, Ю, Я`.
Латинские гласные и остальные символы не трогаем.

### Прямой перевод (`encode_salty`)

Для каждого символа `c`:

1. вывести `c`;
2. если `c` — русская гласная, вывести строчную `с`, затем ещё раз `c`.

Вставляемая буква **всегда строчная `с`**; исходная гласная и её повтор сохраняют регистр.
Согласные, пробелы, переводы строк, знаки препинания, цифры, эмодзи и любые другие символы
остаются без изменений.

Примеры:

```text
мама                → масамаса
Мама мыла раму!     → Масамаса мысыласа расамусу!
Аня                 → АсАняся
Ёжик                → ЁсЁжисик
Привет, мир! 123 🧂 → Присивесет, мисир! 123 🧂
```

### Обратный перевод (`decode_salty`)

Идём по строке слева направо с индексом `i`:

- если `text[i]` — русская гласная, `text[i + 1] == "с"` и `text[i + 2] == text[i]`
  (точное совпадение символа, включая регистр), выводим `text[i]` и сдвигаемся на 3;
- иначе выводим `text[i]` как есть и сдвигаемся на 1.

Примеры:

```text
масамаса        → мама
АсАняся         → Аня
асасаса         → аса
сасамаса        → сама
```

Почему это обратный перевод: при кодировании каждая исходная гласная на границе разбора
превращается ровно в тройку `v + "с" + v`, а каждый негласный символ — в себя. Поэтому
жадный разбор однозначно восстанавливает исходную строку:

```text
decode_salty(encode_salty(x)) == x   для любого x
```

Некорректные или неполные тройки (например, `асу`, `Аса`, `ас`) декодер не ломает, а
оставляет как есть. Пробелы, пунктуация, цифры и эмодзи сохраняются и в прямом, и в обратном
переводе.

---

## API

Базовый URL локального backend: `http://127.0.0.1:8000`.
Интерактивная документация OpenAPI: `http://127.0.0.1:8000/docs`.

| Метод | Путь | Назначение |
|---|---|---|
| `GET` | `/health` | Статус сервиса и AI-провайдера |
| `POST` | `/api/translate` | Обычный текст → солёный |
| `POST` | `/api/translate/decode` | Солёный текст → обычный |
| `POST` | `/api/ai/generate` | Забавная фраза от AI-провайдера + объяснение + солёный перевод |

Ограничения валидации: `text` — до 10 000 символов (пустая строка допустима), `prompt` — от 1
до 1 000 символов после удаления крайних пробелов, лишние поля запрещены (`extra="forbid"`).
Ошибки валидации возвращают `422`; ошибка настройки/вызова AI — `503`/`502` с `detail`.

### `GET /health`

```json
{
  "status": "ok",
  "service": "salttalk-api",
  "version": "0.1.0",
  "ai": {
    "provider": "mock",
    "model": "mock-salt-v1",
    "is_mock": true,
    "available": true,
    "notice": "Mock-режим: AI-модель не вызывалась. Фраза выбрана из локальных заготовок backend, API-ключ не требуется."
  }
}
```

Если явно выбран `AI_PROVIDER=openai`, но ключа нет: `status: "degraded"`,
`ai.available: false`, `ai.notice` сообщает об отсутствии `OPENAI_API_KEY`.

### `POST /api/translate`

```bash
curl -X POST http://127.0.0.1:8000/api/translate \
  -H 'Content-Type: application/json' \
  -d '{"text":"Мама мыла раму! 123 🧂"}'
```

```json
{
  "text": "Мама мыла раму! 123 🧂",
  "translated": "Масамаса мысыласа расамусу! 123 🧂",
  "direction": "to_salty"
}
```

### `POST /api/translate/decode`

```bash
curl -X POST http://127.0.0.1:8000/api/translate/decode \
  -H 'Content-Type: application/json' \
  -d '{"text":"Масамаса мысыласа расамусу! 123 🧂"}'
```

```json
{
  "text": "Масамаса мысыласа расамусу! 123 🧂",
  "translated": "Мама мыла раму! 123 🧂",
  "direction": "from_salty"
}
```

### `POST /api/ai/generate`

Запрос:

```json
{ "prompt": "Придумай фразу про кота" }
```

Пример реального ответа mock-провайдера (не AI-вызов):

```json
{
  "prompt": "Придумай фразу про кота",
  "plain_phrase": "Кот Барсик съел солёный огурец и гордо усами шевелит.",
  "salty_phrase": "Косот Басарсисик съесел сосолёсёнысый осогусуресец иси госордосо усусасамиси шесевеселисит.",
  "explanation": "Смысл в том, что кот ведёт себя как победитель после очень солёного перекуса: усы у него явно шевелятся неспроста.",
  "provider": "mock",
  "model": "mock-salt-v1",
  "is_mock": true,
  "notice": "Mock-режим: AI-модель не вызывалась. Фраза выбрана из локальных заготовок backend, API-ключ не требуется."
}
```

Как устроено: провайдер (mock или модель) возвращает `plain_phrase` и `explanation`; backend
сам переводит `plain_phrase` на солёный язык детерминированным `encode_salty`, поэтому
`salty_phrase` всегда соответствует правилу.

---

## AI-провайдер

| Провайдер | Когда выбирается | Статус в M1–M2 |
|---|---|---|
| `mock` | `AI_PROVIDER=mock` или `AI_PROVIDER=auto` без `OPENAI_API_KEY` | Реализован и проверен тестами, локальным запуском и web/mobile сценариями. **Не является AI-вызовом**: детерминированно выбирает заготовку по ключевому слову. Всегда `is_mock: true`. |
| `openai` | `AI_PROVIDER=openai` или `AI_PROVIDER=auto` с `OPENAI_API_KEY` | Реализован OpenAI-совместимый адаптер (`/chat/completions`, JSON-ответ, таймаут, обработка ошибок). **Живой вызов с реальным ключом в M1–M2 не выполнялся**, адаптер проверен только unit-тестом с подменённым HTTP-транспортом. |

Важно:

- `AI_PROVIDER=openai` без ключа **не подменяется mock**: `/api/ai/generate` вернёт `503`, а
  `/health` покажет `degraded`.
- Ключ читается только backend из `OPENAI_API_KEY` (переменная окружения или корневой `.env`).
- Ключи **нельзя** класть в `web/.env`, `mobile/.env`, `VITE_*` или `EXPO_PUBLIC_*`: всё, что
  начинается с `VITE_`/`EXPO_PUBLIC_`, попадает в клиентский бандл.
- Клиенты web и mobile обращаются только к `/api/ai/generate` на backend.

### Переменные окружения backend (корневой `.env`)

Скопируйте `.env.example` в `.env` при необходимости (файл `.env` в `.gitignore`).

| Переменная | По умолчанию | Описание |
|---|---|---|
| `AI_PROVIDER` | `auto` | `auto` — `openai` при наличии ключа, иначе `mock`; `mock` — всегда mock; `openai` — только реальный провайдер |
| `OPENAI_API_KEY` | пусто | Ключ реального провайдера; пусто → mock в режиме `auto` |
| `OPENAI_MODEL` | `gpt-4o-mini` | Имя модели для OpenAI-совместимого API |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | Базовый URL OpenAI-совместимого API |
| `AI_TIMEOUT_SECONDS` | `30` | Таймаут запроса к AI-провайдеру |
| `CORS_ORIGINS` | localhost/127.0.0.1:5173, :4173 и :8081 | Разрешённые origins для web dev/preview и Expo web |

---

## Локальный запуск

Требования: macOS/Linux, Python 3.12+, Node.js 22.13+ (см. `.nvmrc`), npm 10+.
Все команды выполняются из корня репозитория `~/work/SaltTalk`, если не указано иное.

### 1. Backend

```bash
cd ~/work/SaltTalk/backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt

# опционально: конфигурация backend
# cp ../.env.example ../.env

uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Проверка: `curl http://127.0.0.1:8000/health` или `http://127.0.0.1:8000/docs`.

Для доступа с физического мобильного устройства запустите backend на всех интерфейсах:

```bash
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

### 2. Web

```bash
cd ~/work/SaltTalk
npm install
# опционально: cp web/.env.example web/.env
npm run dev:web
```

Откройте `http://127.0.0.1:5173`. По умолчанию web обращается к `http://localhost:8000`;
изменить можно через `VITE_API_URL` в `web/.env`.

Production-сборка: `npm run build:web` (результат в `web/dist`).
Локальный просмотр production-сборки: `npm run preview -w @salttalk/web` → `http://127.0.0.1:4173`
(origin `:4173` уже включён в стандартный `CORS_ORIGINS`).

### 3. Mobile (Expo)

```bash
cd ~/work/SaltTalk
npm install
# опционально: cp mobile/.env.example mobile/.env
npm run dev:mobile
```

В Expo DevTools выберите `i` (iOS Simulator), `a` (Android Emulator), `w` (web) или
отсканируйте QR-код в Expo Go. Альтернативно: `npm run ios -w @salttalk/mobile`,
`npm run android -w @salttalk/mobile`, `npm run web -w @salttalk/mobile`.

URL backend для mobile задаётся `EXPO_PUBLIC_API_URL` в `mobile/.env`:

- iOS Simulator / Expo web: `http://localhost:8000` (значение по умолчанию);
- Android Emulator: `http://10.0.2.2:8000`;
- физическое устройство: `http://<LAN-IP-компьютера>:8000`, backend запущен с `--host 0.0.0.0`.

После изменения `mobile/.env` перезапустите Expo dev server. Секреты AI-провайдера в
`EXPO_PUBLIC_*` не добавлять.

> Примечание: npm-скрипты вызывают инструменты через `scripts/with-node.sh`, чтобы
> использовать тот же Node.js, которым запущен npm, даже если в PATH выше стоит старый
> `node`-shim из родительской директории `node_modules/.bin`.

### Проверки и тесты

```bash
# из корня проекта
npm test                 # backend pytest + тесты @salttalk/api-client
npm run typecheck        # сборка packages + tsc для web и mobile
npm run build:web        # production-сборка web
npm run export:web -w @salttalk/mobile
npm run export:android -w @salttalk/mobile
```

---

## Результаты проверок M1

Проверено локально (без реального вызова AI-модели):

- **Backend unit/API-тесты:** `72 passed` (алгоритм, round-trip, регистр, пунктуация/цифры/эмодзи,
  все endpoints, валидация, mock-провайдер, выбор провайдера, OpenAI-адаптер с mock-транспортом).
- **API-клиент:** `6 passed` (маршруты, тело запросов, заголовки, ошибки FastAPI, таймаут).
- **TypeScript:** `tsc --noEmit` для web и mobile — без ошибок.
- **Web:** `vite build` — успешно.
- **Mobile:** `expo export --platform web` и `--platform android` — бандлы собраны успешно.
- **Живой backend (`uvicorn`):** проверены `GET /health`, `POST /api/translate`,
  `POST /api/translate/decode`, `POST /api/ai/generate` (mock, `is_mock: true`).
- **Реальный AI-провайдер:** сетевой вызов с ключом не выполнялся; статус — только адаптер и
  тесты с подменённым транспортом.

---

## Результаты проверок M2

Проверки выполнены после доработки интерфейсов; реальный AI-провайдер не вызывался.

- **Backend-тесты:** `72 passed` (существующие тесты M1; логика перевода и AI не менялась,
  в `config.py` добавлены только origins Vite preview `:4173`).
- **Тесты API-клиента:** `6 passed`.
- **TypeScript (`npm run typecheck`):** web и mobile — без ошибок.
- **Production build web (`npm run build:web`):** успешно, Vite собрал 19 модулей.
- **Expo export web:** успешно (210 модулей, бандл ~446 KB).
- **Expo export android:** успешно (614 модулей, Hermes-бандл ~1.5 MB).
- **Живой backend + общий API-клиент:** одинаковый сценарий выполнен через web-конфигурацию
  (`http://localhost:8000`) и mobile-конфигурацию (`http://127.0.0.1:8000`):
  - `/health` → `ok`, `provider: mock`, `is_mock: true`;
  - `Мама мыла раму! 123 🧂` → `Масамаса мысыласа расамусу! 123 🧂` → обратно без потерь;
  - AI-запросы про кота и море/чайку → `provider: mock`, `is_mock: true`, `salty_phrase`
    декодируется обратно в `plain_phrase`, есть объяснение и `notice`;
  - невалидный запрос → `422`; результаты обоих клиентов совпали.
- **Web E2E в headless Chrome (Vite dev + живой backend):** проверены оба направления,
  копирование результата и чтение из буфера, очистка, валидация пустого ввода, AI mock
  (бейдж, `provider`/`is_mock`/`model`, фраза, объяснение, `notice`), копирование и очистка
  AI-фразы, ошибка при остановленном backend.
- **Mobile web E2E (Expo web export в headless Chrome):** проверены оба направления,
  копирование через `expo-clipboard` (включая чтение из буфера), очистка, валидация, AI mock
  и его метаданные, копирование и очистка AI-фразы.
- **Native iOS/Android:** приложение не запускалось на симуляторе/устройстве; проверен
  успешный Android export и интерактивный Expo web бандл.

---

## Известные ограничения

- Backend stateless: нет регистрации, базы данных и истории пользователей — по требованиям M2.
- Реальный AI-провайдер остаётся необязательным и не проверен живым вызовом с ключом; без
  ключа используется mock из локальных заготовок (4 шаблона + fallback), всегда с
  `is_mock: true`.
- Native-приложение не проверялось на iOS/Android симуляторе или физическом устройстве в
  рамках этого запуска.
- Копирование в web зависит от разрешений Clipboard API; предусмотрен fallback через
  `document.execCommand('copy')`. В headless Chrome копирование проверено успешно.
- Ограничения длины: текст перевода — 10 000 символов, AI-запрос — 1 000 символов.
- Нет стриминга AI-ответа и отмены запроса; таймаут клиента — 15 секунд.

---

## Что осталось для следующих этапов (M3+)

- Проверить реальный AI-провайдер с ключом в защищённом окружении (или подтвердить mock как
  демонстрационный режим) и при необходимости добавить ограничения/ретраи/учёт стоимости.
- Провести smoke-тест native-приложения на iOS Simulator и Android Emulator, подготовить
  иконки/сплэши и нативные сборки.
- При необходимости добавить историю/избранное (потребует хранения, которого сейчас нет).
- Защита публичного API: rate limiting, метрики/логирование без секретов, CORS под конкретный
  домен, CI и E2E-автоматизация.
- Деплой на VPS/хостинг — в M1–M2 намеренно не выполнялся.
