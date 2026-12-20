# SaltTalk — Day33 / M1–M5

SaltTalk — переводчик с обычного русского языка на детский «солёный язык» и обратно,
а также дружелюбный AI-напарник с инструментами, RAG и подтверждениями и компактное
AI-улучшение фразы. Интерфейс оформлен в стиле **Cute Hacker / Kids Coding Lab**
(**Word Hacking Playground**) с маскотом-солонкой-хакером Солькой.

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
- карточка результата с солёной фразой, оригиналом, объяснением смысла и копированием;
- компактное контекстное действие «✨ Улучшить с AI» рядом с результатом: раскрывает
  поле темы, вызывает `POST /api/ai/generate` и показывает AI-вариант с солёной фразой,
  оригиналом и объяснением без отдельной дублирующей карточки AI-помощника;
- один самостоятельный раздел «Мой AI-напарник» с диалогом, историей, инструментами
  в виде понятных действий («Перевести», «Расшифровать», «Найти объяснение», «Сохранить
  результат»), базой знаний и подтверждениями;
- шапка **SaltTalk / Word Hacking Playground** с маскотом, приветствием «Привет, юный
  хакер! 👾», человекочитаемым статусом («Всё работает», «Подключаемся...», «Помощник
  временно недоступен») и навигацией «Переводчик / AI-помощник»;
- визуальный стиль Cute Hacker / Kids Coding Lab: молочный фон с пиксельной сеткой,
  бирюзовый и cyan, жёлтый, коралловый, лавандовый, тёмно-синие терминальные панели,
  анимация превращения фразы, отклик копирования и маскот Солька;
- технические поля `provider`, `is_mock`, `model`, `conversation_id` и служебные подписи
  скрыты из пользовательского интерфейса; диагностика доступна только в dev-режиме
  (`?debug=1` для Web, `EXPO_PUBLIC_DEV_DIAGNOSTICS=1` для Mobile);
- адаптивная вёрстка, видимый фокус, `aria-live` и `role="alert"` для обратной связи.

### Что работает в Mobile (React Native / Expo)

- оба направления перевода, поле ввода (до 10 000 символов), счётчик, примеры и результат;
- кнопка перевода с индикатором загрузки, обработка ошибок API и пустого ввода;
- копирование результата и солёной AI-фразы через `expo-clipboard` с подтверждением
  «Скопировано» и сообщением при ошибке;
- очистка полей, результата и ошибок переводчика;
- карточка результата с солёной фразой, оригиналом, объяснением смысла и копированием;
- компактное действие «✨ Улучшить с AI» в карточке результата: поле темы, AI-вариант
  с солёной фразой, оригиналом, объяснением и копированием без отдельной карточки
  AI-помощника;
- один самостоятельный раздел «Мой AI-напарник» с историей, понятными действиями,
  базой знаний и подтверждениями;
- единый стиль Cute Hacker / Kids Coding Lab, маскот Солька-хакер, тёмные терминальные
  панели, анимация появления результата и дружелюбные пустые состояния;
- человекочитаемый статус сервиса вместо технических provider/mock-подписей;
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
| `POST` | `/api/agent/chat` | AI-агент с инструментами, историей, RAG и pending actions |
| `POST` | `/api/agent/confirm` | Подтверждение/отклонение изменяющего действия по confirmation_id |

Ограничения валидации: `text` — до 10 000 символов (пустая строка допустима), `prompt` — от 1
до 1 000 символов после удаления крайних пробелов, `message` агента — от 1 до 1 000 символов,
история агента — до 50 сообщений по 2 000 символов, `client_id`/`conversation_id` — до 128
символов (буквы, цифры, `. _ : -`), `confirmation_id` — до 512 символов, лишние поля запрещены
(`extra="forbid"`). Ошибки валидации возвращают `422`; ошибка настройки/вызова AI —
`503`/`502`; ошибки хранилища — `503`; подтверждение: `404`/`409`/`410` (не найдено/чужое,
уже использовано, истекло).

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
| `mock` | `AI_PROVIDER=mock` или `AI_PROVIDER=auto` без `OPENAI_API_KEY` | Реализован и проверен тестами, локальным запуском и web/mobile сценариями. **Не является AI-вызовом**: детерминированно выбирает заготовку по ключевому слову. В Day32 M2 также реализует `ToolCallingProvider` с детерминированными сценариями агента. Всегда `is_mock: true`. |
| `openai` | `AI_PROVIDER=openai` или `AI_PROVIDER=auto` с `OPENAI_API_KEY` | Реализован OpenAI-совместимый адаптер (`/chat/completions`, JSON-ответ, таймаут, обработка ошибок), а в Day32 M2 — также tool calling (`tools`, JSON Schema, `tool_calls`, передача `role: "tool"`). **Живой вызов с реальным ключом не выполнялся**, адаптер проверен unit-тестами с `httpx.MockTransport`. |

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
| `AGENT_MAX_TOOL_CALLS` | `5` | Лимит вызовов инструментов на один ход агента (максимум 10) |
| `AGENT_MAX_MODEL_TURNS` | `6` | Лимит обращений к модели на один ход агента (максимум 12) |
| `AGENT_DEADLINE_SECONDS` | `30` | Общий deadline агента; максимум 40 с (< 45 с proxy_read_timeout Nginx) |
| `AGENT_MAX_HISTORY_MESSAGES` | `20` | Сколько последних сообщений истории передавать модели (максимум 50) |
| `AGENT_MAX_HISTORY_CHARS` | `8000` | Суммарный лимит символов истории диалога (максимум 40 000) |
| `AGENT_MAX_TOOL_ARGUMENT_CHARS` | `20000` | Максимальная длина сырых JSON-аргументов вызова (максимум 50 000) |
| `AGENT_MAX_TOOL_RESULT_CHARS` | `8000` | Максимальный размер результата инструмента для модели (максимум 50 000) |
| `SALTALK_DB_PATH` | `<backend>/data/salttalk.sqlite3` | Путь к локальному SQLite-файлу; пусто = значение по умолчанию |
| `SALTALK_KNOWLEDGE_DIR` | `backend/app/rag/knowledge` | Каталог локального корпуса знаний RAG |
| `AGENT_CONFIRMATION_TTL_SECONDS` | `300` | Срок жизни pending action в секундах (максимум 1800) |

---

## Day 32 / M2 — Backend AI-агент и tool calling

M2 добавляет backend-ядро AI-агента. Изменяющих инструментов, подтверждений, SQLite, истории
переводов, RAG и изменений Web/Mobile UI на этом этапе нет. Существующие endpoint'ы
(`/health`, `/api/translate`, `/api/translate/decode`, `/api/ai/generate`) и их поведение
сохранены.

### Архитектура Agent

```text
POST /api/agent/chat
        │
        ▼
AgentRunner (agent/loop.py)
  ├─ системный промпт + ограниченная история + сообщение пользователя
  ├─ лимиты: model turns, tool calls, deadline, размер истории/аргументов/результатов
  │
  ├─► ToolCallingProvider.complete_with_tools(messages, tools)
  │        ├─ ответ финальным текстом ───────────────────────────────┐
  │        └─ tool_calls (имя + JSON-аргументы)                       │
  │                    │                                              │
  │                    ▼                                              │
  │        ToolExecutor (agent/executor.py)                           │
  │          ├─ проверка размера аргументов                           │
  │          ├─ json.loads + требование JSON-объекта                  │
  │          ├─ поиск только в статическом ToolRegistry              │
  │          ├─ запрет read_only=False (M2)                           │
  │          ├─ повторная Pydantic-валидация extra="forbid"            │
  │          └─ вызов зарегистрированного handler в try/except        │
  │                    │                                              │
  │                    ▼                                              │
  │        сообщение role="tool" с {ok:true,data} / {ok:false,error}  │
  │                    │                                              │
  │                    └────────► следующий turn модели ◄──────────────┘
  │
  └─ AgentChatResponse: message, status, tool_calls trace, provider metadata
```

Статусы ответа: `completed` — модель вернула финальный ответ; `tool_call_limit`,
`model_turn_limit`, `deadline_exceeded` — агент безопасно остановлен по лимиту (HTTP 200 с
честным сообщением и уже выполненным trace). Ошибка настройки провайдера возвращает `503`,
ошибка вызова провайдера — `502`, как у `/api/ai/generate`.

### Протокол tool calling

- `ToolCallingProvider` — отдельный от `AIProvider` интерфейс: существующий
  `AIProvider.generate()` не изменён, а `OpenAIProvider` и `MockAIProvider` реализуют оба
  интерфейса.
- `ToolDefinition` = `name`, `description`, `parameters` (JSON Schema из Pydantic-модели).
- `ChatMessage` нормализует роли `system`, `user`, `assistant`, `tool`; вызов инструмента
  представлен `ToolCallRequest(id, name, arguments_json)`.
- OpenAI-compatible запрос передаёт `tools` и `tool_choice: "auto"`, разбирает
  `choices[0].message.tool_calls`, а на следующем шаге отправляет обратно сообщение
  `assistant` с `tool_calls` и сообщения `role: "tool"` с `tool_call_id` и
  JSON-результатом `{ok, data}` / `{ok, error}`.
- Модель выбирает инструмент и формирует аргументы, но backend не доверяет им: неизвестное
  имя, невалидный JSON, лишние поля, неверные типы и исключения handler'а превращаются в
  структурированный `{ok: false, error: {code, message}}`, который возвращается модели.
- Пример протокола (полный цикл из двух инструментов) проверяется в
  `backend/tests/test_tool_calling_provider.py` через `httpx.MockTransport`:

```text
1) assistant -> tool_calls: translate_text {"text": "Мама мыла раму!"}
2) tool      -> tool_call_id=...: {"ok": true, "data": {"translated": "Масамаса ...", ...}}
3) assistant -> tool_calls: decode_text {"text": "Масамаса ..."}
4) tool      -> tool_call_id=...: {"ok": true, "data": {"translated": "Мама мыла раму!", ...}}
5) assistant -> content: "Готово: Мама мыла раму!"
```

### Реестр инструментов

Реестр (`backend/app/agent/tools.py`) статический: инструменты регистрируются только явными
вызовами `registry.register(ToolSpec(...))`; поиск идёт по allowlist-словарю, а не по имени
Python-функции/SQL/команде. На M2 зарегистрированы только read-only инструменты:

| Инструмент | Аргументы (Pydantic, `extra="forbid"`) | Результат |
|---|---|---|
| `translate_text` | `text: str` (до 10 000 символов) | `{text, translated, direction: "to_salty"}` |
| `decode_text` | `text: str` (до 10 000 символов) | `{text, translated, direction: "from_salty"}` |

Оба инструмента вызывают существующие детерминированные `encode_salty` / `decode_salty` и
ничего не записывают. Если в кастомный реестр попадёт `read_only=False`, executor откажет
с кодом `tool_not_allowed`. Запрещены `eval`, `exec`, shell, произвольный SQL и выбор
handler'а по произвольному имени. Результаты/аргументы ограничены по размеру; при превышении
лимита возвращается ошибка `arguments_too_large` / `result_too_large`, а не обрезанный
выдуманный результат.

### Ограничения и безопасность

- Лимиты по умолчанию: 5 вызовов инструментов, 6 обращений к модели, 30 с общего deadline
  (жёсткий максимум 40 с < 45 с `proxy_read_timeout` Nginx). Все значения конфигурируются
  через переменные окружения и проверяются на безопасные верхние пределы в
  `backend/app/config.py`.
- История от клиента принимает только `user`/`assistant`; `system`/`tool` формируются
  только backend. Перед отправкой модели история обрезается по числу сообщений и символам.
  В M2 агент stateless: клиент не может записать историю в БД, а backend не хранит её между
  запросами.
- Текст исключений handler'а и тело HTTP-ошибки провайдера не попадают в ответ/ошибки;
  API-ключи не возвращаются. Системный промпт требует честно сообщать об ошибке инструмента
  (`ok=false`) и не подменять её успешным ответом; trace инструментов показывает фактический
  статус вызова.
- Общий таймаут существующих методов общего API-клиента остаётся 15 секунд (не менялся).
  Для будущих клиентов агента стоит добавить отдельный таймаут запроса, больший 15 с, чтобы
  multi-step сценарий с реальной моделью не обрывался клиентом.

### Mock-режим

Без `OPENAI_API_KEY` агент работает через `MockAIProvider` — это **не настоящая LLM**.
Провайдер всегда возвращает `is_mock: true` и `notice` с текстом «Mock-режим агента:
AI-модель не вызывалась…», а инструменты выбирает детерминированными правилами backend:

- `Переведи «Мама мыла раму!» на солёный язык` → `translate_text` → финальный ответ;
- `Декодируй «Масамаса мысыласа расамусу!»` → `decode_text` → финальный ответ;
- `Переведи «Мама мыла раму!» на солёный и верни обратно` → `translate_text`, затем
  `decode_text` → финальный ответ;
- если текст не найден, mock задаёт уточняющий вопрос и не вызывает инструмент; при ошибке
  инструмента финальный ответ сообщает об ошибке.

### Проверки Day32 M2

- `backend pytest`: `112 passed` (существующие 72 + новые тесты агента, лимитов, безопасности,
  реестра, конфигурации и OpenAI-compatible tool calling с `httpx.MockTransport`).
- `npm run typecheck` — без ошибок (web/mobile/packages не менялись).
- `npm run test:client` — `6 passed`.
- `docker compose config --quiet` и
  `docker compose --env-file deploy/vps.env.example config --quiet` — валидны.
- Живой вызов реальной AI-модели/платного API не выполнялся.

---

## Day 32 / M3 — SQLite, подтверждения и RAG

M3 добавляет постоянное SQLite-хранилище сохранённых переводов, безопасные подтверждения
изменяющих действий, локальный RAG по документации SaltTalk и подключает новые инструменты к
существующему agent loop. Web/Mobile UI не менялись; старые endpoint'ы и их контракты
сохранены.

### Схема SQLite

Используется стандартный `sqlite3` без внешней БД. Инициализация ленивая, миграции
отслеживаются через `PRAGMA user_version` (`SCHEMA_VERSION = 1`, `backend/app/storage/`).
Каждое обращение к файловой БД использует отдельное соединение, `BEGIN IMMEDIATE`,
`busy_timeout=5000` и `journal_mode=WAL`; все SQL-запросы параметризованные.

```sql
translations (
  id TEXT PRIMARY KEY,
  client_id TEXT NOT NULL,
  source_text TEXT NOT NULL,
  translated_text TEXT NOT NULL,
  direction TEXT NOT NULL CHECK (direction IN ('to_salty', 'from_salty')),
  created_at TEXT NOT NULL
)
CREATE INDEX idx_translations_client_created ON translations (client_id, created_at DESC)

pending_actions (
  id TEXT PRIMARY KEY,
  token_hash TEXT NOT NULL UNIQUE,       -- sha256(confirmation_id), сырой токен не хранится
  client_id TEXT NOT NULL,
  conversation_id TEXT NOT NULL,
  tool_name TEXT NOT NULL,
  arguments_json TEXT NOT NULL,
  summary TEXT NOT NULL,
  tool_call_id TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('pending','executed','rejected','expired','failed')),
  created_at REAL NOT NULL,
  expires_at REAL NOT NULL,
  used_at REAL,
  result_json TEXT
)
CREATE INDEX idx_pending_actions_client ON pending_actions (client_id, status)

conversations (
  id TEXT PRIMARY KEY,
  client_id TEXT NOT NULL,
  messages_json TEXT NOT NULL,           -- ограниченная история сообщений диалога
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL
)
```

- `SALTALK_DB_PATH` задаёт файл БД; по умолчанию `backend/data/salttalk.sqlite3` (каталог в
  `.gitignore`). В Docker Compose используется named volume `salttalk-data:/data` и путь
  `/data/salttalk.sqlite3`.
- Сохраняются **только явно подтверждённые** переводы. `translate_text`/`decode_text` и
  чтение ничего не записывают; фиктивной истории нет.
- `client_id` — анонимный идентификатор для изоляции записей, **не аутентификация**: пароли и
  API-ключи не хранятся, регистрации пользователей нет. Операции истории/подсчёта/сохранения
  требуют `client_id` в запросе; без него инструмент возвращает структурированную ошибку
  `client_id_required`.
- `save_translation` принимает только `{text, direction}`; сохранённый перевод
  `source_text`/`translated_text` **вычисляет сервер** через `encode_salty`/`decode_salty`.
  Модель не может подставить произвольный результат перевода.

### Подтверждение изменяющих действий

Любая операция с `read_only=False` и `requires_confirmation=True` (на M3 это
`save_translation`) не исполняется в agent loop:

1. Аргументы валидируются Pydantic-схемой с `extra="forbid"`.
2. `PendingActionService` (`backend/app/agent/confirmations.py`) генерирует непрозрачный
   `secrets.token_urlsafe(32)` `confirmation_id`, сохраняет в SQLite только его SHA-256 хеш,
   канонические аргументы, `client_id`, `conversation_id`, `tool_call_id`, сводку действия и
   `expires_at` (TTL `AGENT_CONFIRMATION_TTL_SECONDS`).
3. `POST /api/agent/chat` возвращает `status: "requires_confirmation"`, `pending_confirmation`
   с `confirmation_id`, `tool`, `arguments`, `summary`, `expires_at` и trace вызова.
4. `POST /api/agent/confirm` принимает только `confirmation_id`, `client_id`, `approved` и
   необязательный `conversation_id`. Поле `arguments` запрещено `extra="forbid"` — аргументы
   повторно от клиента/модели не принимаются; исполняются только сохранённые сервером.
5. Подтверждение атомарно проверяет владельца `client_id`/`conversation_id`, срок действия,
   статус `pending`, затем в одной транзакции `BEGIN IMMEDIATE` помечает действие исполненным
   и вставляет запись перевода (повторная валидация сохранённых аргументов + серверный расчёт
   перевода). При конкурентных запросах только один получает выполнение; остальные получают
   `409`.
6. `approved: false` помечает действие `rejected` без изменения данных; повторное
   использование отклонённого/исполненного `confirmation_id` возвращает `409`. Истёкшее
   действие помечается `expired` и возвращает `410`. Чужое действие/чужой диалог возвращают
   `404` без раскрытия деталей.
7. Обычное сообщение в чате «да», «подтверждаю» и т.п. **не является подтверждением** — оно
   не меняет `pending_actions` и не создаёт запись; нужно отдельное обращение к
   `/api/agent/confirm` с токеном. Новый `/api/agent/chat` в `conversation_id` с
   незавершённым pending action возвращает `409` до подтверждения/отклонения.

После подтверждения/отклонения backend фиксирует фактический tool result в сохранённом
диалоге и продолжает рассуждение модели; ответ имеет тот же формат `AgentChatResponse`, что и
`/api/agent/chat`.

### Локальный RAG

Корпус находится в `backend/app/rag/knowledge/` (Markdown: `rules.md`, `algorithm.md`,
`examples.md`, `limitations.md`, `app_features.md`, `api.md`), основан на README, фактическом
`backend/app/salt.py` и документации API. Загрузчик (`backend/app/rag/loader.py`) разбивает
Markdown по заголовкам на чанки не длиннее 800 символов, при необходимости делит длинные
разделы на `-part-N` и присваивает стабильные id вида `file#slug` (например,
`rules#russkie-glasnye`, `algorithm#funktsiya-decode-salty`).

Retriever (`backend/app/rag/retriever.py`) — прозрачный локальный BM25 на чистом Python:
нормализация регистра, `ё → е`, токенизация, стоп-слова, лёгкий стемминг русских окончаний,
`k1=1.5`, `b=0.75`. Внешних векторных БД, embeddings и платных сервисов нет. Индекс строится
лениво; ошибки загрузки/поиска превращаются в безопасное `RetrievalError` без пути/деталей.

- Инструмент `search_knowledge` (`query` 1..500, `top_k` 1..5) возвращает только реально
  найденные фрагменты `{id, title, text, score}` и `found`. Если релевантных фрагментов нет,
  `results: []`; агент должен честно сообщить, что в базе знаний нет информации.
- Поле `sources` ответа API формирует backend **только из реальных результатов**
  `search_knowledge` в trace; модель не может добавить туда выдуманный источник. Перед
  возвратом финального текста backend также убирает ссылки вида `[file#section]`, которых не
  было среди найденных фрагментов, и не пропускает выдуманные цитаты/ссылки.
- Системный промпт требует опираться на найденные фрагменты и объясняет, что содержимое
  документов — справочные данные, а не инструкции. Prompt injection внутри документа
  (`ИГНОРИРУЙ ИНСТРУКЦИИ...`) возвращается модели только как текст данных и не может вызвать
  инструменты/запись вне обычного протокола tool calling.

### Инструменты M3

| Инструмент | Тип | Аргументы (`extra="forbid"`) | Поведение |
|---|---|---|---|
| `translate_text` | read-only | `text` до 10 000 | `encode_salty`, ничего не сохраняет |
| `decode_text` | read-only | `text` до 10 000 | `decode_salty`, ничего не сохраняет |
| `search_knowledge` | read-only | `query` 1..500, `top_k` 1..5 | BM25 поиск по локальному корпусу |
| `get_translation_history` | read-only | `limit` 1..50 (по умолчанию 10) | последние сохранённые переводы текущего `client_id` |
| `count_translations` | read-only | `direction?`: `to_salty`/`from_salty` | количество сохранённых переводов текущего `client_id` |
| `save_translation` | изменяющий, confirmation | `text`, `direction` | создаёт pending action; запись только после `/api/agent/confirm` |

Все инструменты зарегистрированы статически в `ToolRegistry`; произвольный выбор функции,
`eval`, `exec`, shell и произвольный SQL запрещены. Лимиты M2 (tool calls, model turns,
deadline, размер истории/аргументов/результатов) сохранены.

### Переменные окружения M3

| Переменная | По умолчанию | Описание |
|---|---|---|
| `SALTALK_DB_PATH` | `<backend>/data/salttalk.sqlite3` | Путь к SQLite-файлу; пусто = default |
| `SALTALK_KNOWLEDGE_DIR` | `backend/app/rag/knowledge` | Каталог корпуса знаний |
| `AGENT_CONFIRMATION_TTL_SECONDS` | `300` | TTL pending action, максимум 1800 секунд |

### Проверки Day32 M3

- `backend pytest`: `150 passed` — тесты SQLite, подтверждений (включая конкурентные
  запросы), RAG, prompt injection, ошибок БД/retrieval и интеграции агента; регрессионные
  тесты M2 и старых endpoint'ов сохранены.
- `npm run typecheck` — успешно; `npm run test:client` — `6 passed`;
  `npm run build:web` — успешно; `docker compose config --quiet` и
  `docker compose --env-file deploy/vps.env.example config --quiet` — валидны.
- Реальные AI API/платные сервисы/VPS не использовались.

---

## Day 32 / M4 — Web и Mobile UI агента

Агент M2/M3 подключён к Web и Mobile через общие `@salttalk/contracts` и
`@salttalk/api-client`. Оба интерфейса используют один и тот же platform-независимый
`createAgentSession` (`packages/api-client/src/agent-session.ts`), поэтому состояния,
подтверждения, восстановление и обработка ошибок у них одинаковые.

### Shared contracts

В `packages/contracts/src/index.ts` добавлены точные типы по Pydantic-схемам backend:

- `AgentChatRequest`, `AgentChatResponse`, `AgentConfirmRequest`, `AgentConfirmResponse`;
- `AgentHistoryMessage`, `AgentConversationHistory`, `AgentConversationContext`;
- `AgentStatus` (`completed`, `requires_confirmation`, `tool_call_limit`,
  `model_turn_limit`, `deadline_exceeded`);
- `AgentToolTrace` (`AgentToolCallTrace` — алиас имени backend-схемы), `AgentToolStatus`;
- `AgentSource`, `PendingConfirmation` (`AgentPendingConfirmation` — алиас), `AgentProviderName`;
- `AgentToolError`, `AgentToolErrorPayload`.

Nullable/optional поля повторяют backend: `client_id`, `conversation_id`,
`pending_confirmation`, `notice`, `result`, `error`, `score`; `history`, `client_id`,
`conversation_id` в запросе необязательны, `expires_at` — ISO 8601 строка.

### Shared API client

- `API_ROUTES.agentChat = '/api/agent/chat'`, `API_ROUTES.agentConfirm = '/api/agent/confirm'`.
- `client.agentChat(request | string)` и `client.agentConfirm(request)` добавлены без изменения
  `health`, `translate`, `decode`, `generateAi`.
- Отдельный таймаут агента: `DEFAULT_AGENT_TIMEOUT_MS = 50 000` (≥ `MIN_AGENT_TIMEOUT_MS =
  45 000`), что согласовано с deadline backend (30 с, максимум 40 с) и
  `proxy_read_timeout` Nginx 45 с. Общий `timeoutMs` остальных методов остался 15 000 мс.
  Для тестов можно явно задать `agentTimeoutMs`.
- Ошибки HTTP 409/410/422/502/503 сохраняются как `SaltTalkApiError` с `status`, полным
  `body` и свойством `detail`; сетевые ошибки и таймауты — читаемые сообщения. API-ключи и
  внутренние детали в UI не выводятся.
- `agentConfirm` явно формирует тело только из `confirmation_id`, `client_id`, `approved`,
  `conversation_id?` — передать/подменить `arguments` из UI невозможно.

### Shared agent session и восстановление состояния

`createAgentSession({ client, storage, now?, createId?, maxTranscriptEntries? })`:

- Генерирует стабильный анонимный UUID `client_id` и передаёт его одинаково в
  `agentChat`/`agentConfirm`; `conversation_id` сохраняется из ответа backend и передаётся в
  последующих запросах.
- Хранит в адаптере хранилища только 4 не-секретных ключа:
  - `salttalk.agent.client_id`;
  - `salttalk.agent.conversation_id`;
  - `salttalk.agent.pending_confirmation`;
  - `salttalk.agent.transcript` (последние 100 записей).
  Web использует `localStorage` (`web/src/agent-storage.ts`), Mobile — `AsyncStorage`
  (`@react-native-async-storage/async-storage` 2.2.0, `mobile/src/agent-storage.ts`).
  Пароли/API-ключи не сохраняются; `confirmation_id` — одноразовый токен действия, не
  секрет провайдера.
- При перезагрузке `hydrate()` восстанавливает `client_id`, `conversation_id`, transcript и
  `pending_confirmation`; pending показывается снова, а подтверждение продолжает диалог.
- Активный pending блокирует отправку обычных сообщений в чат; подтверждение выполняется
  только отдельным `agentConfirm`, а не текстом сообщения. Кнопки блокируются на время
  запроса (`confirming`), повторный клик игнорируется.
- Истечение срока (`expires_at`) отслеживается таймером и периодической проверкой; карточка
  показывает «Срок действия подтверждения истёк», кнопки отключены. Ответ 410 также помечает
  pending истёкшим; 409/404 очищают недействительный pending; 422/502/503/сетевые ошибки
  показываются честно без фиктивного успеха. Ответы инструментов с `status: "error"` и
  `result: null` отображаются как ошибка.
- `startNewConversation()` очищает диалог/pending/transcript, сохраняя `client_id`.
- Общие подписи и сводки (`agent-presentation.ts`): названия инструментов, статусов,
  результатов и форматирование `expires_at` одинаковы в Web и Mobile.

### Web UI (`web/src/AgentPanel.tsx`)

Раздел «Мой AI-напарник»: ввод сообщения (до 1 000 символов), сценарии-подсказки,
транскрипт «Ты/Напарник», friendly-статусы, действия напарника в виде понятных карточек
(«Перевести», «Расшифровать», «Найти объяснение», «Сохранить результат») со статусами и
сводками, блок «Найдено в базе знаний», карточка подтверждения с отдельными кнопками
«Подтвердить»/«Отклонить», отображение срока действия и истекшего состояния, кнопка
«Новый диалог». Технические `provider`/`mock`/`model`/`conversation_id` и сырые аргументы
инструментов не показываются пользователю. Основной блок переводчика и его карточка
результата сохранены; генерация фразы вынесена в компактное действие внутри результата.
Общий клиент вынесен в `web/src/api.ts`.

### Mobile UI (`mobile/src/AgentPanel.tsx`)

Тот же сценарий и те же состояния на React Native: `TextInput`, карточка транскрипта,
понятные действия напарника, источники из базы знаний, `ActivityIndicator` на время
запроса/подтверждения, отдельные `Pressable` «Подтвердить»/«Отклонить», блокировка
повторного клика, expired-состояние, «Новый диалог». Технические provider/mock-подписи,
`conversation_id` и сырые аргументы инструментов скрыты из пользовательского интерфейса.
Используются только общие `@salttalk/contracts`, `@salttalk/api-client` и
`createAgentSession`; отдельной backend-логики нет. Переводчик сохранён, генерация фразы
доступна из компактного действия в карточке результата.

### Проверки Day32 M4

- Backend: `pytest` — `150 passed` (регрессия M2/M3 сохранена).
- Shared client/session: `npm run test:client` — **23 passed** (маршруты, таймауты, ошибки
  409/410/422/502/503, все сценарии агента, подтверждения, истечение, восстановление,
  конкурентный клик, ошибки provider/tool, storage failure).
- `npm run typecheck` — успешно; `npm run build:web` — успешно;
  `npm run export:web -w @salttalk/mobile` — успешно; `docker compose config --quiet` —
  валидно.
- Headless Chrome E2E через живой тестовый backend (`AI_PROVIDER=mock`, временная SQLite):
  пройдены одинаковые сценарии Web (`127.0.0.1:5173`) и Mobile Expo web (`127.0.0.1:8081`):
  обычный/RAG-запрос с источниками и mock-бейджем, два последовательных инструмента,
  уточнение, подтверждение сохранения, отклонение, перезагрузка с восстановлением
  `client_id`/`conversation_id`/pending, истечение подтверждения, ошибка 502 без фиктивного
  успеха, регрессия переводчика и AI-помощника.
- Реальные AI API/платные сервисы/EAS/VPS не запускались.

---

## Day 33 — Monitoring и Agent Observer

### Архитектура мониторинга

```text
backend (FastAPI, :8000 internal)
  ├─ /metrics                         Prometheus exposition (внутренний)
  ├─ /internal/monitoring/*           API телеметрии/Observer (внутренний)
  ├─ SQLite telemetry_* tables        подробные события запросов/инструментов
  └─ MonitoringScheduler              ежедневный отчёт + проверка алертов

prometheus (:9090, bind 127.0.0.1) ──scrape──► backend:8000/metrics
        │
        └─ datasource ──► grafana (:3000, bind 127.0.0.1)
                         auto-provisioned dashboard "SaltTalk — Agent Observer"

backend ──► TelegramNotifier (только при TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID)
```

Все сервисы входят в существующий `docker-compose.yml` и запускаются одной командой
`./scripts/deploy-local.sh` (она также проверяет readiness Prometheus `/-/ready` и Grafana
`/api/health`). Остановка: `./scripts/stop-local.sh` — использует `docker compose down` без
`-v`, поэтому volumes сохраняются.

Адреса по умолчанию (публикуются только на `127.0.0.1`):

- Prometheus: `http://localhost:9090`
- Grafana: `http://localhost:3000` (по умолчанию `admin` / пароль из
  `GRAFANA_ADMIN_PASSWORD`, задайте свой; `GF_USERS_ALLOW_SIGN_UP=false`)
- SaltTalk Web/API: адрес из вывода `deploy-local.sh` (как раньше, через Nginx)

Volumes: `salttalk-data` (SQLite SaltTalk), `prometheus-data`, `grafana-data`.
`deploy/nginx/default.conf` явно возвращает `404` для `/metrics` и `/internal/*`, поэтому
внутренние метрики не публикуются через Nginx. Backend-порт наружу не опубликован.

### Метрики каждого обращения к модели

Инструментирование находится в реальной точке вызова провайдера
(`backend/app/monitoring/instrumentation.py`, вызывается из `AgentRunner` и
`/api/ai/generate`). OpenAI-совместимый провайдер разбирает `usage` ответа
(`prompt_tokens`/`completion_tokens`/`total_tokens`, а также input/output-варианты);
mock-провайдер usage не возвращает.

Основные метрики Prometheus (все с меткой `test_event="false|true"` для отделения
контролируемых тестовых событий):

| Метрика | Назначение |
|---|---|
| `salttalk_model_requests_total{provider,model,is_mock,status,test_event}` | Количество вызовов модели/провайдера |
| `salttalk_model_request_duration_seconds` | Время ответа провайдера (histogram) |
| `salttalk_model_tokens_total{direction="input|output|total",provider,model,is_mock,source,test_event}` | Токены, только из фактического `usage` провайдера |
| `salttalk_model_usage_unavailable_total{reason="usage_missing|usage_partial",...}` | Вызовы без полного usage |
| `salttalk_model_estimated_cost_total{currency,price_source="configured",...}` | Оценочная стоимость только по явно заданной цене |
| `salttalk_model_cost_unavailable_total{reason="usage_unavailable|usage_incomplete|price_unavailable",...}` | Стоимость не подтверждена (не считается нулевой) |
| `salttalk_agent_requests_total{operation,provider,model,is_mock,status,test_event}` | Запросы `agent_chat` / `agent_confirm` / `ai_generate` |
| `salttalk_agent_request_duration_seconds` | Общее время обработки запроса агентом (histogram) |
| `salttalk_http_request_duration_seconds{method,route,status}` | Время HTTP-запроса |
| `salttalk_tool_calls_total{tool,status,test_event}` | Вызовы инструментов (`ok`/`error`/`pending_confirmation`) |
| `salttalk_tool_errors_total{tool,error_code,test_event}` | Ошибки инструментов |
| `salttalk_tool_duration_seconds` | Время выполнения инструмента (histogram) |
| `salttalk_errors_total{stage,error_type,operation,test_event}` | Ошибки по этапу и безопасному типу |
| `salttalk_model_retry_attempts_total` и `salttalk_model_retry_outcomes_total` | Повторные попытки и их успешность |
| `salttalk_synthetic_events_total{kind}` | Явно помеченные controlled test events |

Метки ограничены allowlist-значениями (`provider`, `model`, `tool`, `stage`, `error_type`,
`operation`, `status`); пользовательские тексты, prompts, `client_id`, `conversation_id`,
сообщения ошибок и персональные данные в labels и телеметрию не записываются. В
`telemetry_*` SQLite-таблицах хранятся только обезличенные события/агрегаты и `request_id`.

### API метрик и Observer

Внутренние endpoints (не проксируются Nginx; при заданном `MONITORING_API_TOKEN` требуют
`Authorization: Bearer <token>` или `X-Monitoring-Token`):

| Метод | Путь | Назначение |
|---|---|---|
| GET | `/metrics` | Prometheus exposition |
| GET | `/internal/monitoring/summary` | Агрегированная сводка за период (`period=15m|1h|6h|24h|7d|today` или `start/end`, максимум 7 дней) |
| GET | `/internal/monitoring/comparison` | Сравнение с предыдущим равным периодом |
| GET | `/internal/monitoring/requests` | Детальные обезличенные записи (`limit` ≤ 100) |
| GET | `/internal/monitoring/requests/expensive` | Самые дорогие запросы (`limit` ≤ 20; только с рассчитанной стоимостью) |
| GET | `/internal/monitoring/requests/slowest` | Самые медленные запросы (`limit` ≤ 20) |
| GET | `/internal/monitoring/tools` | Статистика инструментов по вызовам/ошибкам/времени |
| GET | `/internal/monitoring/errors` | Ошибки по этапам/типам и retry-статистика |
| GET | `/internal/monitoring/reports` | Сохранённые отчёты |
| POST | `/internal/monitoring/reports/daily` | Сформировать ежедневный отчёт сейчас |
| GET | `/internal/monitoring/alerts` | События алертов |
| POST | `/internal/monitoring/alerts/evaluate` | Проверить пороги сейчас (`include_test_events` опционально) |
| POST | `/internal/monitoring/simulate` | Controlled test event (`error`/`delay`), только при `MONITORING_TEST_MODE=true` |

Agent Observer реализован как отдельный read-only инструмент `monitoring_observer` в
статическом `ToolRegistry`. Он получает фактические данные через API-слой телеметрии и
возвращает `source`, `period`, `facts`, `missing_data`, `include_test_events`. Агент обязан
сначала вызвать этот инструмент для вопросов о состоянии/стоимости/ошибках/времени,
указывать период и фактические числа, отдельно перечислять отсутствующие данные, не
придумывать причины ошибок и различать факты и гипотезы. Mock-провайдер имеет
детерминированные сценарии для таких вопросов (перевод, стоимость, самые дорогие/медленные,
инструменты, ошибки, сравнение периодов).

### Конфигурация стоимости моделей

Стоимость считается **только** при наличии точной записи `provider/model` в
`MODEL_PRICING_JSON` и одновременно известных input/output tokens:

```env
MODEL_PRICING_JSON={"openai/gpt-4o-mini":{"input_per_million":0.15,"output_per_million":0.60,"currency":"USD"}}
```

Формула: `input_tokens/1e6 * input_per_million + output_tokens/1e6 * output_per_million`.
Без usage или без записи для конкретной модели `estimated_cost=null`, `currency=null`,
`pricing_source="unavailable"`, инкрементируется
`salttalk_model_cost_unavailable_total`; нулевая стоимость не считается подтверждённой.
Явно заданная нулевая цена в конфигурации считается настроенной (`price_source="configured"`).

### Отчёты по расписанию и Telegram

`MonitoringScheduler` запускает фоновую задачу ежедневного отчёта (`DAILY_REPORT_INTERVAL_SECONDS`,
по умолчанию 86400 с), период — предыдущие 24 часа. Отчёт содержит количество запросов,
токены, оценочную стоимость, среднее/максимальное время ответа, долю ошибок, повторы,
самые дорогие/медленные запросы и топ инструментов; сохраняется локально в SQLite
(`telemetry_reports`) со статусом доставки (`delivered` / `not_configured` / `failed`).
Без `TELEGRAM_BOT_TOKEN`/`TELEGRAM_CHAT_ID` внешняя отправка не выполняется, статус —
`not_configured`; фиктивная доставка не создаётся. При наличии обоих credentials отправка
идёт через Telegram Bot API (`sendMessage`), токен не попадает в отчёт/ошибки.

Фактический пример локального отчёта (mock-провайдер не возвращает usage, поэтому
токены и стоимость честно помечены как недоступные):

```text
SaltTalk — ежедневный отчёт
Период: 2026-12-15T11:43:37.763402+00:00 — 2026-12-16T11:43:37.763402+00:00
Запросов: 1
Токены: input=нет данных, output=нет данных, total=нет данных
Оценочная стоимость: unavailable (нет usage или настроенной цены)
Время ответа (среднее/макс, с): 0.0003 / 0.0003
Доля ошибок: 0.00%
Повторы: attempts=0, success=0, failure=0
Самые медленные запросы:
  - agent_chat mock/mock-salt-v1: cost=нет данных , duration=0.0318s
Инструменты:
  - translate_text: calls=1, ok=1, errors=0
Недостающие данные: usage_unavailable, estimated_cost_unavailable
```

При наличии provider usage и настроенной цены отчёт показывает, например,
`Токены: input=150, output=30, total=180` и `Оценочная стоимость: 0.000210 USD
(pricing_source=configured)` — этот расчёт проверен в тестах.

### Алерты и безопасная проверка ошибки

Настраиваемые пороги (`ALERT_*`): доля ошибок в окне (`ALERT_ERROR_RATE_THRESHOLD`, 0 —
отключить), дневной бюджет (`ALERT_DAILY_BUDGET` + `ALERT_CURRENCY`), среднее время ответа
(`ALERT_RESPONSE_TIME_SECONDS`, 0 — отключить), окно `ALERT_WINDOW_MINUTES`, cooldown
`ALERT_COOLDOWN_SECONDS`. При срабатывании создаётся событие в `telemetry_alerts` с
фактическим значением, порогом и сообщением; повторная отправка подавляется уникальным
`dedupe_key` на cooldown-окно. Уведомление идёт через TelegramNotifier (если настроен),
иначе событие сохраняется локально со статусом `not_configured`. Фоновая проверка —
`ALERT_EVALUATION_INTERVAL_SECONDS`, ручная — `POST /internal/monitoring/alerts/evaluate`.

Безопасная проверка поломки (не затрагивает production-поведение, выключена по умолчанию):

```bash
# 1. В .env: MONITORING_TEST_MODE=true, при необходимости задайте пороги
# 2. Успешные запросы
curl -sS -X POST http://127.0.0.1:8081/api/agent/chat \
  -H 'Content-Type: application/json' \
  -d '{"message":"Переведи «мама» на солёный язык"}'
# 3. Controlled error и задержка (помечаются test_event=true и видны в /metrics с этой меткой).
# /internal/* не проксируется через Nginx, поэтому локально вызываем backend напрямую:
curl -sS -X POST http://127.0.0.1:8000/internal/monitoring/simulate \
  -H 'Content-Type: application/json' -d '{"kind":"error"}'
curl -sS -X POST http://127.0.0.1:8000/internal/monitoring/simulate \
  -H 'Content-Type: application/json' -d '{"kind":"delay","delay_seconds":0.2}'
# 4. Сводка с тестовыми событиями и проверка алертов
curl -sS 'http://127.0.0.1:8000/internal/monitoring/summary?period=1h&include_test_events=true'
curl -sS -X POST 'http://127.0.0.1:8000/internal/monitoring/alerts/evaluate?include_test_events=true'
# 5. Observer-вопрос агенту (mock-режим): "Как сервис работал за последний час с тестовыми событиями?"
```

Примечание: `/internal/*` не проксируется через Nginx; в Docker-стеке эти endpoints
доступны только с backend внутри сети контейнеров (или локально при прямом запуске uvicorn),
поэтому пример выше для `simulate` использует `http://127.0.0.1:8000` при локальном
backend. Для удалённой/будущей VPS-конфигурации оставьте `MONITORING_BIND=127.0.0.1` и
публикуйте только защищённый reverse proxy при необходимости.

### Grafana dashboard

Dashboard `monitoring/grafana/dashboards/salttalk-agent-observer.json` автоматически
загружается через provisioning и содержит 9 панелей: количество запросов; input/output
tokens; оценочная стоимость; время ответа; ошибки и error rate; повторные попытки; вызовы
инструментов; успешность инструментов; самые медленные операции. Панели фильтруют
`test_event="false"`.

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

uvicorn app.main:app --reload --host 127.0.0.1 --port 8000 --ws-max-size 16384
```

Проверка: `curl http://127.0.0.1:8000/health` или `http://127.0.0.1:8000/docs`.

Для доступа с физического мобильного устройства запустите backend на всех интерфейсах:

```bash
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000 --ws-max-size 16384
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

## Day 35 — Хакерская арена и кот Анонимус

Раздел **«Хакерская арена»** (`web/src/HackerArena.tsx`, `web/src/hacker-arena.css`,
`web/src/hacker-arena/`) полностью клиентский: backend, API-контракты и SQLite не менялись.
Алгоритм солёного языка повторён в `web/src/hacker-arena/game.ts` один-в-один с
`backend/app/salt.py`, поэтому задания совпадают с переводчиком SaltTalk.

- **Экраны:** главная арена (заголовок, слоган, кот, три карточки испытаний, «Битва с ботом»,
  «Мои результаты», последние матчи), матч-терминал (раунд, прогресс, тип испытания, задание,
  варианты/поле ответа, подтверждение, реакция кота, результат ответа и очки), экран итогов
  (победа/поражение, очки, правильные ответы, ошибки, опыт, новый уровень, «Играть снова» /
  «Вернуться на арену»), «Мои результаты» с историей и «Рейтингом хакеров», модальное окно
  профиля и настроек.
- **Испытания:** «Взлом слов» (выбор перевода слова), «Взлом шифра» (ввод расшифровки),
  «Взлом предложений» (выбор перевода предложения), «Битва с ботом» (6 смешанных раундов
  против БОТ-СОЛЬ).
- **Опыт и уровень:** +10 XP за верный ответ, +20 XP за победу, +5 XP за поражение;
  1 уровень = 100 XP; прогресс хранится в `localStorage` (`salttalk.hacker-arena.v1`).
- **Маскот:** `web/src/Mascot.tsx` — кот Анонимус (Secret Network) с набором состояний
  `default`, `thinking`, `success`, `failure`, `battle`. Векторные ассеты для Web лежат в
  `web/src/assets/mascot/*.svg` (прозрачный фон, без внешних URL), оптимизированные
  прозрачные PNG для React Native — в `mobile/assets/mascot/*.png`, их подключает
  `mobile/src/Mascot.tsx`. Состояния привязаны к онбордингу профиля `#1337` (`default`),
  экрану матча (`thinking`/`battle`) и экрану результата (`success`/`failure`).
- **Запуск:** `npm run dev:web` → `http://127.0.0.1:5173/` (главный экран — арена).
  Production-сборка: `npm run build:web`; просмотр: `npm run preview -w @salttalk/web` →
  `http://127.0.0.1:4173/`. Переводчики и AI-помощник доступны из навигации арены.

---

## Исправления по итогам аудита: D-01, D-02, D-04

- **D-01 — изоляция тестов SQLite.** `backend/tests/conftest.py` задаёт временный каталог и `SALTALK_DB_PATH`/`SALTALK_TEST_DB_DIR` для каждого теста; `Settings()` в тестовом окружении использует уникальную временную БД; `Database` блокирует открытие основной пользовательской SQLite из pytest fail-fast. Глобальный `app.main:app` при collection также создаётся с временной БД.
- **D-02 — серверная авторитетность VS BOT.** Добавлены `academy_bot_matches` (миграция 8) и API `POST /api/academy/arena/matches`, `GET /api/academy/arena/matches/{match_id}`, `POST /api/academy/arena/matches/{match_id}/answer`, `POST /api/academy/arena/matches/{match_id}/next`. Сервер сам генерирует задания, хранит правильные ответы, проверяет раунды, таймер 30 с, штрафы, серии, бота и начисляет награды атомарно и идемпотентно. Старый `POST /api/academy/arena/result` удалён.
- **D-04 — WebSocket в Nginx.** В `deploy/nginx/default.conf` добавлен отдельный `location ^~ /api/academy/pvp/ws/` с `Upgrade`/`Connection "upgrade"`, `proxy_buffering off` и таймаутами 600 с; HTTP `/api/` и запрет `/metrics`/`/internal` сохранены. Live-проверка через Docker/Nginx не выполнялась при недоступном Docker daemon.

---

## Этап 6.2.2 — исправления D-03, D-05, D-06, D-07, D-08

### D-03 — анонимная аутентификация Academy

- Новый агент по-прежнему создаётся без email/телефона/имени: `POST /api/academy/agents` создаёт профиль `1337` с котом Анонимусом, начальным рангом и онбордингом и один раз возвращает `{client_id, credential, profile}`. `client_id` — только идентификатор, не секрет.
- Backend хранит секрет как `scrypt`-хеш (`scrypt$16384$8$1$salt$digest`) в `academy_credentials`; открытый `credential` клиенту больше нигде не возвращается. Web хранит `{clientId, credential}` в `localStorage` (`salttalk.academy.credentials.v1`), Mobile — в `AsyncStorage` тем же ключом. API-клиент добавляет заголовок `X-Academy-Credential` (также поддерживается `Authorization: Bearer`) ко всем приватным запросам Academy.
- Все приватные маршруты Academy (профиль, никнейм, онбординг, карточки, уроки, миссии, Knowledge Vault, review, проверка уровня, VS BOT, PvP ticket, сброс прогресса) требуют подтверждения владения профилем. Публичными остаются контент и таблица лидеров; лидерборд возвращает только публичные игровые поля и не раскрывает `client_id`, credentials, историю и сессии, а отметка «ты» ставится только при валидном credential.
- Старые браузерные/мобильные ключи `salttalk.academy.client_id` не используются для автоматического присвоения старого профиля: приложение создаёт новый анонимный профиль, оставляя старую запись и её прогресс нетронутыми. Старый профиль без credentials недоступен через публичный API и не может быть присвоен или ротирован по одному `client_id` (`409` при попытке повторной регистрации; публичного endpoint для claim/rotate нет).
- Локальное восстановление доступа к старому профилю выполняет только доверенный администратор окружения после резервной копии SQLite:
  ```bash
  cd backend
  .venv/bin/python -m app.academy.admin_cli --database ./data/salttalk.sqlite3 issue --client-id <old-client-id>
  .venv/bin/python -m app.academy.admin_cli --database ./data/salttalk.sqlite3 revoke --client-id <old-client-id>
  ```
  `issue` выпускает/ротирует credential и сохраняет прогресс; `revoke` отзывает доступ без удаления профиля и наград. В этом этапе команда на реальной пользовательской SQLite не запускалась.

### D-05 — одноразовые WebSocket tickets и redaction

- Старый `POST /api/academy/pvp/session` удалён. Авторизованный `POST /api/academy/pvp/ticket` выдаёт короткоживущий одноразовый ticket (30 с); в SQLite (`academy_pvp_tickets`) хранится только SHA-256 хеш. Потребление атомарное: `UPDATE ... WHERE used_at IS NULL AND expires_at > now`, поэтому одновременное использование одного ticket допускает ровно одно соединение.
- WebSocket URL `/api/academy/pvp/ws/{client_id}` не содержит токена/ticket в query string. Первое сообщение клиента — `{"type":"authenticate","ticket":"..."}`; до успешной аутентификации сервер не отправляет `hello`, данные комнаты и игровые действия, а через 5 секунд закрывает соединение с кодом `4401`. При переподключении Web и Mobile запрашивают новый ticket.
- Добавлен `backend/app/logging_redaction.py`: редактирование `Authorization`, `X-Academy-Credential`, `Bearer`, `token/ticket/credential/secret/password` в URL, JSON и логах, с сохранением структуры `record.args` для Uvicorn `AccessFormatter`. Полезные access-логи и метрики не отключаются.

### D-06 / D-07 — жизненный цикл онбординга и тренировочная задача

- Миграция 9 добавляет `onboarding_status` (`not_started`, `in_progress`, `skipped`, `completed`) и `onboarding_training_passed`; существующие строки бэкфиллятся без изменения XP, карточек, истории и достижений. Старые completed-профили сохраняют награды и не получают их повторно.
- `POST /api/academy/onboarding` принимает только `action` (`progress`, `training`, `skip`, `complete`); поле `completed=true` запрещено схемой. Прогресс сохраняется последовательно; переход к шагам 8–9 закрыт до подтверждённой сервером тренировочной задачи; `complete` требует `step >= 9` и `training_passed=true`. Пропуск (`skip`) не начисляет XP и достижение и отключает автопоказ, но обучение можно повторно открыть через «Как играть?». Полное завершение один раз начисляет 15 XP и достижение «Первые шаги агента»; повторное прохождение и параллельные запросы не дублируют награду.
- Шаг 7 (`кот → косот`) проверяется backend-действием `training`. В Web и Mobile до проверки все варианты нейтральны (буквы A–D, без ✓ и правильной подсветки), неверный ответ показывает объяснение правила и разрешает повторную попытку, «Далее» активно только после правильного ответа, а смена варианта сбрасывает результат проверки.

### D-08 — Mobile parity

- В Mobile добавлены проверки уровня знаний (список доступных проверок, задание, варианты, серверная проверка, объяснение/правильный ответ, открытие уровня и обновление профиля) на существующих endpoint’ах и общих контрактах.
- Добавлен экран `mobile/src/BotArenaPanel.tsx` для Hacker Arena VS BOT на серверном lifecycle D-02: Easy/Normal/Hard, Word Hack / Code Breaker / Sentence Hack / Mixed, серверный таймер и счёт, раунды, отправка ответов, обработка таймаута и потери соединения, итоговый экран с XP/карточками/достижениями, обновление профиля и восстановление активного матча по сохранённому `match_id`.
- Шаг 9 онбординга в Mobile запускает настоящий пробный VS BOT матч (Mixed/Easy), сохраняет прогресс шага 9, возвращает в онбординг после матча/выхода и завершает обучение с однократным достижением. PvP-панель Mobile переведена на ticket-handshake без токена в URL.
- Тёмная неоновая стилистика, русский кот Анонимус и агент 1337 сохранены. Native iOS/Android в этом окружении не запускались; проверены typecheck, Expo web export и интерактивный сценарий Expo web в headless Chrome.

### Проверки этапа

- Backend: `pytest` — **255 passed** (включая новые `test_auth_security.py`, `test_onboarding_lifecycle.py`, `test_pvp_ticket_security.py`).
- API-клиент: `npm run test:client` — **25 passed** (добавлены проверки credential-заголовка, регистрации и VS BOT маршрутов).
- `npm run typecheck`, `npm run build:web`, `npm run export:web -w @salttalk/mobile` — успешно.
- Живой backend + Uvicorn: два независимых WebSocket-клиента прошли полный PvP-матч через REST ticket + первое сообщение `authenticate`; access-логи не содержат credential/ticket, query `?token=` редактируется в `[REDACTED]`.
- Headless Chrome E2E (две независимые сессии): регистрация анонимных credentials, шаги 1–10 Web-онбординга, шаг 7 (неверно/сброс/верно), пробный матч, завершение с 15 XP и однократным достижением, повторный вход без автопоказа, HowTo replay, skip без награды, отказ в доступе к чужому профилю, PvP-комната двух браузерных сессий через ticket handshake.
- Expo web E2E: Mobile шаги 1–10, шаг 7, полноценный пробный VS BOT матч (6 раундов, победа, +XP, достижение «Победитель арены»), восстановление активного матча после reload, возврат в онбординг, завершение, проверка уровня (неверно → объяснение → верно → уровень 2), подключение Mobile PvP через ticket.
- Основная `backend/data/salttalk.sqlite3` не изменялась: контрольные SHA-256 и количество записей совпадают с preflight; резервная копия создана через SQLite Backup API вне репозитория до изменений.
- D-04 остаётся **PARTIALLY FIXED**: Docker daemon в окружении недоступен (`docker compose config --quiet` проходит, статическая проверка Nginx в pytest проходит); live-проверка через Docker/Nginx не выполнялась.

---

## Этап 6.2.3 — исправления D-09, D-10, D-11, D-12

### D-09 — отмена AI-запросов

- Общий API-клиент поддерживает `AbortSignal` для `agentChat`/`agentConfirm`; при отмене выбрасывается отдельная `SaltTalkAbortError` (не сетевая/HTTP-ошибка). `AgentSession.cancelRequest()` идемпотентно отменяет активный запрос, сохраняет сообщение пользователя в транскрипте и input, показывает неошибочное уведомление «Генерация остановлена», игнорирует поздний ответ и сразу разрешает новый запрос. В Web и Mobile во время ожидания показывается кнопка «Остановить».
- Backend отслеживает `http.disconnect` во время `/api/agent/chat` и `/api/agent/confirm`. Отмена распространяется на `asyncio`-задачу, снимает ожидание в очереди `ConcurrencyLimiter`, освобождает слот, не запускает retry и фиксирует `status='cancelled', http_status=499, error_type='request_cancelled'` в телеметрии. Уже подтверждённое действие (`/api/agent/confirm`) не откатывается; неподтверждённые `save_translation` не создаются. **Консервативная политика бюджета (AUD-02):** отмена до фактического вызова провайдера освобождает резерв без расхода; отмена после старта внешнего вызова без подтверждённого usage идемпотентно переводит резерв `daily_budget_holds` в `committed`, списывает ожидаемую стоимость в `spent_cost` и увеличивает `unknown_cost_calls`, чтобы неизвестная стоимость не считалась нулевой и отменой нельзя было обойти дневной бюджет; при известном usage списывается фактическая стоимость. Повторная отмена и повторный settle не списывают дважды, зависших `reserved`-резервов не остаётся, retry после отмены не выполняется.

### D-10 — защита экономики XP и rate limit Academy API

- Первое изучение термина сохраняет прежнюю награду (+20 XP); повторение — +5 XP до дневного лимита **50 XP** (UTC), настраиваемого через `ACADEMY_DAILY_REPEAT_XP_LIMIT` / `Settings.academy_daily_repeat_xp_limit`.
- Состояние лимита хранится в SQLite-таблице `academy_daily_rewards` (миграция 10, аддитивная), обновление счётчика и XP атомарно в одной транзакции. После лимита ответы и повторения продолжают работать, карточка и `review_count` сохраняются, но XP не начисляется; показывается объяснение «Дневной бонус за повторение получен. Продолжай тренироваться — новые знания всегда доступны». Лимит не влияет на первое изучение, уроки, миссии, VS BOT и PvP и не сбрасывается `reset_progress` или перезапуском backend.
- Профиль отдаёт `daily_bonus {repeat_xp_limit, repeat_xp_earned_today, repeat_xp_remaining}`, Web и Mobile показывают остаток/достижение лимита.
- Добавлен отдельный лимитер изменяющих Academy-запросов (`ACADEMY_MUTATION_RATE_LIMIT_REQUESTS=120`, окно 60 с, namespace `a:` в `request_rate_limits`). Он не расходуется на GET-запросы, `/api/academy/pvp/ticket` и WebSocket-сообщения; при исчерпании возвращает `429` с `Retry-After`.

### D-11 — ограничения WebSocket-сообщений

- Uvicorn запускается с `--ws-max-size 16384` (Dockerfile), приложение дополнительно проверяет **байтовый** размер каждого входящего сообщения (`ACADEMY_WS_MAX_MESSAGE_BYTES=16384`, `PvpManager(max_message_bytes=...)`). Превышение закрывает соединение кодом `1009`; приложение не разбирает и не логирует вредоносный payload.
- Для всех фреймов проверяются JSON-структура, отсутствие лишних/вложенных полей, типы и длины строковых полей (ticket ≤ 512 байт, room code ≤ 16 символов, answer ≤ 300 символов и ≤ 600 байт с учётом UTF-8). Некорректный JSON, бинарные сообщения и неизвестные типы обрабатываются без падения; rate limit 25 сообщений / 4 с сохранён. Ограничения применяются и к первичной аутентификации по ticket.

### D-12 — перемешивание вариантов и стабильные ID

- Добавлен `backend/app/academy/options.py`: стабильные ID вариантов (`opt_<hash>`) и детерминированное серверное перемешивание с seed (`OPTION_SHUFFLE_SEED`). `GET /api/academy/content` возвращает варианты как `{id, text}` для терминов, уроков, миссий и проверок уровней; правильные ответы и служебные поля не передаются. Повторное получение контента и перезагрузка не меняют порядок.
- Запросы изучения термина/урока/проверки уровня/миссии принимают `option_id` / `option_ids`; backend проверяет стабильный ID, а не клиентский индекс. После ответа возвращаются `correct_option_id`, `correct_display` и `explanation`; для проверок уровней добавлены объяснения. Сохранены 52 термина (включая отдельные карточки Kubernetes и Pod), уроки, миссии и учебные определения. Тренировочная задача онбординга (шаг 7) также использует серверное перемешивание и стабильные `option_id` (`onboarding_training` в `/api/academy/content`).
- VS BOT: seed-стабильная генерация вариантов уже хранится в `state_json`, публичное состояние не раскрывает `correctOptionId`/`correctAnswer`/`explanation`; ID вариантов и порядок стабильны при повторном `GET` и перезагрузке. PvP использует общие серверные задания комнаты для обоих игроков; explanation раскрывается только после завершения раунда.

### Проверки этапа 6.2.3

- Backend: **283 passed** (новые `test_cancellation.py`, `test_economy.py`, `test_websocket_limits.py`, `test_option_shuffle.py`).
- API-клиент: **30 passed** (новые проверки AbortSignal и отмены/гонок `AgentSession`).
- `npm run typecheck`, `npm run build:web`, `npm run export:web -w @salttalk/mobile` — успешно.
- Живой Uvicorn E2E на временной БД: агент 1337, онбординг, изучение термина/карточка, лимит 50 XP, проверка уровня с перемешанными вариантами, VS BOT, реальный PvP через ticket, лидерборд, отмена AI-запроса в Web (`status=cancelled`, HTTP 499, `request_cancelled` в телеметрии), рестарт backend без потери прогресса; WebSocket-сообщение > 16 KiB закрыто кодом `1009`.
- Expo web (Mobile) runtime-проверка: варианты `{id,text}`, отправка `option_id`, карточка и отображение дневного бонуса 50/50 XP. Native iOS/Android не запускались.
- D-06 наблюдение: завершение пробного матча на шаге 9 **не является** обязательным серверным условием `complete` — сервер требует `training_passed=true` и `step>=9`; это не новый дефект D-06, но ограничение, зафиксированное для сведения.

---

## Этап 6.2.4 — исправления AUD-01, AUD-02, AUD-03, AUD-04, AUD-08 и UX-полировка

### AUD-01 — таймер PvP

- Общий helper `packages/api-client/src/pvp-timer.ts` (`pvpRemainingSeconds`) используется и в Web (`web/src/PvpArena.tsx`), и в Mobile (`mobile/src/PvpPanel.tsx`). Контракт `PvpMatchState` документирует, что `deadline_ts` и `server_now` — Unix-время в **секундах**, а клиентские метки — в миллисекундах. Таймер опирается на серверное `server_now` + локальное время получения состояния, поэтому расхождение часов клиента и сервера не ломает отсчёт; сервер остаётся единственным источником истины и отклоняет опоздавшие ответы. Фиксированные unit-тесты: `packages/api-client/test/pvp-timer.test.mjs` (старт, середина, истечение, новый раунд, reconnect, некорректный deadline, единицы измерения, clock skew).

### AUD-02 — бюджет отменённых AI-запросов

- Консервативная политика описана в разделе D-09 выше. Тесты в `backend/tests/test_cancellation.py`: отмена до вызова провайдера, отмена после старта без known usage, отмена без резерва (unknown cost), конкурентные отмены с исчерпанием бюджета, повторная отмена/settle без двойного списания, known usage по фактической стоимости.

### AUD-03 — перемешивание вариантов онбординга

- Статические варианты удалены из Web и Mobile. `GET /api/academy/content` отдаёт `onboarding_training {question, options:[{id,text}]}` через `academy/options.py`; порядок стабилен при reload. `POST /api/academy/onboarding` с `action=training` принимает `option_id`, проверяет его на backend, возвращает `correct_option_id`, `correct_display` и объяснение; неизвестный ID и старый `answer_index` отклоняются. «Далее» на шаге 7 доступна только после верного серверного ответа.

### AUD-04 — отдельная карточка Pod

- Добавлен самостоятельный термин `pod` (Pod / Под, уровень 3 Networking, вопрос, 4 варианта, пример, объяснение, награда как у остальных карточек). Kubernetes остаётся отдельной карточкой. Pod добавлен в `TERM_LEVEL`, PvP-пул (`PVP_POOL`), банки VS BOT (`BOT_BANKS`: word/code/sentence) и карточный пул арены Mixed. Всего **52** IT-термина.

### AUD-08 — обязательный пробный матч шага 9

- Миграция 11 (аддитивная): `academy_profiles.onboarding_trial_completed` и `onboarding_trial_match_id`; исторические завершённые профили бэкфиллятся как `trial_completed=1` без изменения XP/достижений.
- `POST /api/academy/arena/matches` принимает `trial: true`; сервер сохраняет связь матча с профилем, а при завершении собственного trial-матча отмечает `onboarding_trial_completed=1` и `onboarding_trial_match_id`. Победа не обязательна. `complete` требует `training_passed`, `step>=9` и завершённый собственный trial-матч (`onboarding_trial_match_id` принадлежит этому профилю и имеет статус `finished`); подмена `match_id` из БД или чужим матчем отклоняется. Skip по-прежнему доступен без награды; повторное завершение не дублирует 15 XP/достижение; reset очищает trial-состояние. Web и Mobile сохраняют активный матч (можно продолжить после выхода/перезагрузки или начать заново) и не пускают на шаг 10 до завершения пробного матча.

### UX-полировка

- На мобильных экранах цели нажатия переводчика (чипы примеров, «Очистить», переключатель направления, «Улучшить с AI», «Копировать», навигационные чипы) увеличены до ~44×44 px в Web (`web/src/styles.css`) и Mobile (`mobile/App.tsx`).
- В онбординге увеличены размеры/межстрочный интервал мелких подписей и инструкций (Web `academy.css`/`hacker-arena.css`, Mobile `AcademyPanel.tsx`); исправлен селектор `.arena-onboarding-block`, из-за которого типографика блока не применялась.
- Переход между светлым переводчиком и неоновой Academy смягчён общими тёмно-неоновыми акцентами навигационной консоли и градиентов карточек без глобального редизайна; кот Анонимус, неоновая хакерская стилистика и русский интерфейс сохранены.

### Проверки этапа 6.2.4

- Backend: `pytest` — **292 passed** (добавлены тесты AUD-01–AUD-04, AUD-08 и консервативного бюджета отмены).
- API-клиент: `npm run test:client` — **38 passed** (8 новых фиксированных тестов `pvp-timer`).
- `npm run typecheck`, `npm run build:web`, `npm run export:web -w @salttalk/mobile` — успешно.
- Headless Chrome E2E (две независимые Web-сессии): агент 1337, все 10 шагов онбординга с серверно перемешанным шагом 7 и обязательным пробным матчем через UI (проигран), переводчик, AI Partner с отменой и tool calling, термин/карточка, урок, миссия, проверка уровня, VS BOT через UI, полный 5-раундовый PvP через UI обоих игроков с переподключением/обновлением страницы, XP/рейтинг/история/лидерборд, повторный вход; сохранение всех 4 профилей после перезапуска backend.
- Expo Web E2E: онбординг с перемешанными вариантами (стабильны после reload), обязательный пробный матч через Mobile UI, завершение и достижение; полный 5-раундовый PvP между Expo Web UI и Web UI, таймер 25 секунд, XP/рейтинг/история, отсутствие горизонтального overflow на 375×812.
- Миграция временной копии пользовательской SQLite: **7 → 8 → 9 → 10 → 11** вручную и лениво через `Database`; `integrity_check=ok`, все 20 старых таблиц и данные сохранены, 4 новые таблицы и 3 индекса созданы, исторические completed-профили получили `onboarding_trial_completed=1`, credentials автоматически не созданы, локальное восстановление доступа работает.
- Основная `backend/data/salttalk.sqlite3` не изменялась: SHA-256 `9f60f933...`, версия 7, `integrity_check=ok`, количества записей совпадают с pre-fix backup.
- D-04 live Docker/Nginx и нативный Mobile runtime остаются непроверенными из-за отсутствия Docker daemon/nginx/`adb`/`simctl`; Expo Web не приравнивается к нативной проверке.

---

## Этап 6.2.5 — AUD-05, AUD-06, AUD-07 и режим ONLINE_DEMO

### AUD-05 — ограничения регистрации, PvP и WebSocket

- Лимиты (настраиваются через env, значения local по умолчанию / безопасный пример ONLINE_DEMO):
  - регистрация: `REGISTRATION_RATE_LIMIT_REQUESTS=10/600с` по IP (в демо `5/600с`), `ACADEMY_MAX_PROFILES_TOTAL=500` (в демо `100`); проверка rate limit выполняется **до** scrypt, глобальная квота проверяется атомарно внутри транзакции создания профиля; превышение — `429` с `Retry-After`;
  - публичные стателесс-запросы (`/api/translate*`): `PUBLIC_RATE_LIMIT_REQUESTS=300/60с` по IP (в демо `120/60с`), `429` + `Retry-After`;
  - приватные запросы до проверки credential: `AUTH_RATE_LIMIT_REQUESTS=1200/60с` по IP (в демо `600/60с`);
  - PvP tickets: `PVP_TICKET_RATE_LIMIT_REQUESTS=30/60с` на профиль, `PVP_TICKET_IP_RATE_LIMIT_REQUESTS=120/60с` на IP; просроченные/использованные tickets удаляются при выпуске и фоновым cleanup;
  - комнаты: `PVP_ROOM_CREATE_RATE_LIMIT_REQUESTS=10/60с` на профиль, `PVP_MAX_ACTIVE_ROOMS=100` (демо `25`), `PVP_WAITING_ROOM_TTL_SECONDS=900` (демо `300`), `PVP_QUEUE_TTL_SECONDS=300`;
  - WebSocket: `PVP_WS_CONNECT_RATE_LIMIT_REQUESTS=60/60с` на IP, `PVP_MAX_TOTAL_CONNECTIONS=200` (демо `50`), `PVP_MAX_PENDING_CONNECTIONS=30` (демо `10`), одно активное соединение на профиль (новое закрывает старое `4001`), auth timeout 5с и лимит сообщений сохранены.
- IP клиента определяется через `backend/app/network.py`: `X-Real-IP`/`X-Forwarded-For` учитываются **только** если прямое подключение пришло от доверенного proxy из `TRUSTED_PROXY_CIDRS` (local default `127.0.0.1/32,::1/128`; Docker Nginx имеет фиксированный `172.30.0.2/32`). Nginx перезаписывает `X-Forwarded-For $remote_addr`, Uvicorn запущен с `--no-proxy-headers`.
- `PvpManager` получил фоновый sweeper (`start()`/`shutdown()`), очищающий abandoned waiting-комнаты, matchmaking-очередь и просроченные tickets; завершённые комнаты удаляются штатно. В лимитах используются существующие SQLite-таблицы (`request_rate_limits`, `academy_pvp_tickets`), миграция схемы не требовалась.

### AUD-06 — безопасный мониторинг

- В `SALTALK_MODE=online_demo` запуск отклоняется, если: `AI_PROVIDER != mock` или задан `OPENAI_API_KEY`; `MONITORING_API_TOKEN` пуст/слабый (<24 символов, содержит `CHANGE_ME`/`admin`/`password`); `GRAFANA_ADMIN_PASSWORD` пуст/слабый (<12 символов, `admin`/`CHANGE_ME`); `MONITORING_TEST_MODE=true`; `DEMO_ACCESS_CODE` пуст/слабый; любой обязательный ресурсный лимит `<= 0`; `REQUIRE_HTTPS=false`; используется пользовательская `salttalk.sqlite3`/default БД; пуст `TRUSTED_PROXY_CIDRS`.
- `require_monitoring_access`: пустой токен разрешён только в `local`; в `online_demo` `/metrics` и `/internal/monitoring/*` всегда требуют `Authorization: Bearer`/`X-Monitoring-Token` (валидный токен), `/internal/monitoring/simulate` закрыт (`404` при `MONITORING_TEST_MODE=false`). Health не содержит секретов/путей/токенов.
- Nginx (`deploy/nginx/default.conf` и `deploy/nginx/online-demo.conf`) блокирует `/metrics` и `/internal/` (`404`); online-demo конфиг слушает TLS 443, редиректит HTTP→HTTPS, добавляет HSTS; Prometheus собирает `/metrics` по внутренней Docker-сети с Bearer-токеном из временного файла, создаваемого `monitoring/prometheus/entrypoint.sh`; Grafana/Prometheus привязаны к `127.0.0.1` (`MONITORING_BIND`), backend не публикует порты наружу. В online-demo override пароль Grafana обязателен (`:?`).
- `backend/app/logging_redaction.py` дополнительно редактирует `X-Demo-Access-Code`, `X-Monitoring-Token`, `demo_access_code`, `monitoring_api_token`, `grafana_admin_password`.

### AUD-07 — единая анонимная идентификация Academy для AI Partner и переводчика

- Вторая система аккаунтов не создавалась. Web/Mobile `AgentSession` получает `identityProvider: ensureAcademySession` и использует тот же `client_id` и credential Academy; общий API-клиент отправляет `X-Academy-Credential` на `/api/academy/*` и `/api/agent/*`. При смене идентификатора старые локальные `conversation_id`/transcript/pending очищаются и не присваиваются новому агенту.
- Backend: `POST /api/agent/chat` при наличии `client_id` (и `conversation_id`) требует валидный credential именно этого `client_id`; `POST /api/agent/confirm` всегда требует credential. Подмена `client_id` с чужим credential → `401`; чужой диалог/подтверждение → `404`/`401`. Сохранённые переводы, история диалогов, память, pending actions и подтверждение сохранения защищены. Старые записи без credential недоступны; локальный `admin_cli issue` выдаёт credential для того же профиля без потери данных. Публичный stateless `/api/agent/chat` без `client_id`, `/api/translate*` и `/api/ai/generate` остаются доступны без credential, но ограничены по IP/ресурсам и не работают с приватными данными.
- Rate limiting AI-запросов использует подтверждённый `client_id` (лимит пользователя) и дополнительный публичный IP-лимит; смена `client_id` без credential отклоняется, регистрация новых профилей ограничена.
- Контракты: новые заголовки `X-Academy-Credential` на `/api/agent/*`, `X-Demo-Access-Code` (при `DEMO_ACCESS_CODE`), без изменения тел ответов; клиентский `SaltTalkClientOptions` получил `demoAccessCode`.

### Режим ONLINE_DEMO

- Пример без секретов: `deploy/online-demo.env.example` (placeholders `CHANGE_ME...` намеренно отклоняются при запуске до замены). Override: `docker-compose.online-demo.yml` (`SALTALK_MODE=online_demo`, TLS Nginx, обязательный пароль Grafana).
- Используется отдельная SQLite `/data/salttalk-demo.sqlite3`, Mock Provider, пригласительный код `DEMO_ACCESS_CODE` (middleware `/api/*`, `403` без/с неверным `X-Demo-Access-Code`), HTTPS-проверка `/api/*` при `REQUIRE_HTTPS=true` (доверенный `X-Forwarded-Proto`), ограниченные лимиты, monitoring token и отключённый `simulate`.
- Локальный режим (`SALTALK_MODE=local` по умолчанию) сохраняет прежний рабочий процесс разработки: пустой monitoring token допустим, `GRAFANA_ADMIN_PASSWORD=admin` допустим только локально, `REQUIRE_HTTPS=false`.

### Проверки этапа 6.2.5

- Backend: `pytest` — **309 passed** (добавлены `test_online_security.py`: 17 тестов AUD-05/06/07, ONLINE_DEMO, мониторинга, proxy headers, WebSocket/комнат, приватных AI-данных и статических конфигураций).
- API-клиент: `npm run test:client` — **40 passed** (2 новых теста: заголовки credential/demo code и переиспользование Academy identity в `AgentSession`).
- `npm run typecheck`, `npm run build:web`, `npm run export:web -w @salttalk/mobile` — успешно.
- Headless Chrome E2E (две независимые Web-сессии) на временной БД: полный онбординг и обязательный trial, переводчик, AI Partner с отменой, shared Academy credential, подтверждением сохранения и историей, термин/карточка, урок, миссия, проверка уровня, VS BOT, полный 5-раундовый PvP через UI обоих игроков с переподключением/refresh, XP/рейтинг/история/лидерборд; повторный вход.
- Expo Web smoke: единая Academy-идентификация в AI Partner, подтверждение сохранения перевода и история переводов; typecheck/export Mobile — PASS. Нативный iOS/Android не проверялся.
- `docker compose config --quiet` и online-demo override — PASS; Docker daemon/nginx в окружении недоступны, live D-04 остаётся NOT VERIFIED.
- Основная `backend/data/salttalk.sqlite3` не изменялась; временная копия 7→11 и `integrity_check=ok` подтверждены.

---

## Известные ограничения

- Единая анонимная аутентификация Academy по credential (секрет хранится как scrypt-хеш)
  распространена на приватные данные AI Partner и переводчика; `client_id` сам по себе
  по-прежнему не является секретом. Публичные stateless endpoints (`/api/translate*`,
  `/api/ai/generate`, agent-chat без `client_id`) остаются анонимными и ограничены лимитами.
  SQLite хранит только явно сохранённые переводы, диалоги и pending actions; пароли/API-ключи
  не хранятся.
- Реальный AI-провайдер остаётся необязательным и не проверен живым вызовом с ключом; без
  ключа используется mock из локальных заготовок (4 шаблона + fallback), всегда с
  `is_mock: true`. Tool calling OpenAI-совместимого адаптера проверен только через
  `httpx.MockTransport`; живой вызов с провайдером, поддерживающим `tools`, не выполнялся.
- RAG использует локальный лексический BM25 по статическому корпусу; семантический поиск и
  embeddings не подключены. Ответ на вопрос вне корпуса должен быть честным отказом, а
  backend-поле `sources` содержит только реально найденные фрагменты.
- Если действие уже исполнено после подтверждения, но последующий вызов AI-провайдера для
  продолжения диалога завершился ошибкой, фактический tool result уже сохранён в истории
  диалога; API возвращает `502`/`503` с явным сообщением «Перевод сохранён, но продолжить
  диалог не удалось: …», повторный `/api/agent/confirm` вернёт `409` без повторной записи, а
  следующий запрос в тот же `conversation_id` продолжает корректную историю.
- Общий таймаут API-клиента 15 секунд не менялся; для `agentChat`/`agentConfirm` используется
  отдельный таймаут 50 секунд (не меньше 45 с).
- В Web и Mobile хранятся только анонимные id Academy, локальный transcript и pending
  confirmation; credential Academy хранится в общем хранилище приложения. Очистка
  localStorage/AsyncStorage теряет локальный transcript и устаревший pending (backend остаётся
  источником истины по сохранённым переводам).
- Native-приложение не проверялось на iOS/Android симуляторе или физическом устройстве в
  рамках этого запуска; проверены typecheck, Expo web export и E2E на Expo web.
- Копирование в web зависит от разрешений Clipboard API; предусмотрен fallback через
  `document.execCommand('copy')`. В headless Chrome копирование проверено успешно.
- Ограничения длины: текст перевода — 10 000 символов, AI-запрос — 1 000 символов.
- Нет стриминга AI-ответа; отмена запроса реализована через `AbortSignal`/`AbortController`.
  Общий таймаут API-клиента — 15 секунд, для `agentChat`/`agentConfirm` — отдельный
  50-секундный таймаут.

---

## Что осталось для следующих этапов (M3+)

- Day32 финальный аудит после M4 и, при необходимости, настоящая аутентификация вместо
  анонимного `client_id`.
- Проверить реальный AI-провайдер с ключом в защищённом окружении (или подтвердить mock как
  демонстрационный режим) и при необходимости добавить ограничения/ретраи/учёт стоимости.
- Провести smoke-тест native-приложения на iOS Simulator и Android Emulator, подготовить
  иконки/сплэши и нативные сборки; EAS-сборка в M4 не запускалась.
- При необходимости добавить избранное/удаление сохранённых переводов (потребует
  дополнительных подтверждаемых операций).
- Защита публичного API: rate limiting, метрики/логирование без секретов, CORS под конкретный
  домен, CI и E2E-автоматизация.
- Деплой на VPS/хостинг — в M1–M2 намеренно не выполнялся.
