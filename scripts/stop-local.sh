#!/usr/bin/env bash
# Остановка локального стека SaltTalk (контейнеры и сеть проекта).
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if ! command -v docker >/dev/null 2>&1; then
  echo "Ошибка: Docker CLI не найден." >&2
  exit 1
fi

if ! docker info >/dev/null 2>&1; then
  echo "Ошибка: Docker daemon недоступен. Запустите Docker Desktop." >&2
  exit 1
fi

docker compose -f "$ROOT_DIR/docker-compose.yml" down --remove-orphans
echo "SaltTalk остановлен. Named volumes (SQLite, Prometheus, Grafana) сохранены."
