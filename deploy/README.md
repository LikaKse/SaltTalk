# SaltTalk — перенос на VPS (M3.1)

Конфигурация подготовлена, но деплой на VPS в M3.1 не выполнялся. Все файлы используют
относительные пути и переменные окружения; Mac-специфичных IP и путей нет.

## Что нужно на VPS

- Linux VPS с установленными Docker Engine и плагином `docker compose`;
- открытые порты `80`/`443` (или только `80` при TLS-терминации на хосте);
- DNS-запись домена на IP сервера (для TLS).

## Запуск

```bash
# на сервере, в каталоге с репозиторием
cp deploy/vps.env.example .env
# отредактируйте .env:
#   CORS_ORIGINS=https://your-domain.example
#   HTTP_PORT=80 (вариант A) или HTTP_BIND=127.0.0.1 / HTTP_PORT=8080 (вариант B)
#   AI_PROVIDER=mock (или openai + OPENAI_API_KEY, ключ только в .env на сервере)
docker compose up -d --build
docker compose ps
curl -fsS http://127.0.0.1:${HTTP_PORT:-80}/health
```

Остановка/обновление:

```bash
docker compose down
docker compose up -d --build
docker compose logs -f --tail=100
```

## TLS-варианты

### Вариант A. Внешний reverse proxy с TLS на хосте (рекомендуется)

`nginx`-контейнер SaltTalk слушает только localhost, TLS завершает Caddy/Traefik/системный
Nginx:

```env
HTTP_BIND=127.0.0.1
HTTP_PORT=8080
CORS_ORIGINS=https://your-domain.example
VITE_API_URL=
```

Пример Caddyfile:

```caddyfile
your-domain.example {
    reverse_proxy 127.0.0.1:8080
}
```

### Вариант B. Контейнерный Nginx на порту 80

```env
HTTP_BIND=0.0.0.0
HTTP_PORT=80
CORS_ORIGINS=https://your-domain.example
VITE_API_URL=
```

TLS в этом варианте можно добавить отдельным TLS-proxy перед портом 80 или расширить
конфигурацию `deploy/nginx/default.conf` сертификатами (certbot и т.п.). В M3.1 TLS не
настраивался.

## Полезные заметки

- Секреты (`OPENAI_API_KEY`) храните только в `.env` на сервере; файл в `.gitignore`.
  В web/mobile клиенты ключи не передаются.
- `VITE_API_URL` оставляйте пустым для same-origin через Nginx; web будет обращаться к API
  по origin, с которого открыт сайт. `VITE_API_URL` — build-time аргумент, после изменения
  нужна пересборка (`docker compose build web`).
- Backend хранит сохранённые переводы, диалоги и pending actions в SQLite.
  В `docker-compose.yml` используется named volume `salttalk-data:/data`,
  `SALTALK_DB_PATH=/data/salttalk.sqlite3`. Данные переживают пересоздание контейнера
  (`docker compose up -d --build`), но удаляются при `docker compose down -v` или ручном
  удалении volume. При необходимости делайте резервную копию файла БД из volume
  (`salttalk-data`) до обновлений/удаления.
- Анонимный `client_id` не является аутентификацией; не публикуйте API без внешней защиты,
  если история переводов должна быть приватной.
- Проверка после обновления: `curl -fsS http://127.0.0.1:${HTTP_PORT}/health` и
  `curl -fsS -X POST http://127.0.0.1:${HTTP_PORT}/api/translate -H 'Content-Type: application/json' -d '{"text":"мама"}'`.
- Локальный `scripts/deploy-local.sh` — только для Mac/Linux в локальной сети; на VPS
  используйте `docker compose up -d --build` напрямую.
