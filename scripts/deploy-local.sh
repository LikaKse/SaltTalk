#!/usr/bin/env bash
# Локальный запуск SaltTalk в Docker Compose с доступом по LAN IP Mac.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if ! command -v docker >/dev/null 2>&1; then
  echo "Ошибка: Docker CLI не найден. Установите Docker Desktop и повторите." >&2
  exit 1
fi

if ! docker compose version >/dev/null 2>&1; then
  echo "Ошибка: плагин 'docker compose' недоступен." >&2
  exit 1
fi

if ! docker info >/dev/null 2>&1; then
  echo "Ошибка: Docker daemon недоступен. Запустите Docker Desktop и повторите." >&2
  exit 1
fi

if ! command -v curl >/dev/null 2>&1; then
  echo "Ошибка: для проверки health нужен curl." >&2
  exit 1
fi

detect_lan_ip() {
  if [[ -n "${LAN_IP:-}" ]]; then
    printf '%s' "$LAN_IP"
    return 0
  fi

  if command -v ipconfig >/dev/null 2>&1; then
    local iface=""
    iface="$(route -n get default 2>/dev/null | awk '/interface:/{print $2; exit}')" || true
    if [[ -n "$iface" ]]; then
      local ip=""
      ip="$(ipconfig getifaddr "$iface" 2>/dev/null || true)"
      if [[ -n "$ip" ]]; then
        printf '%s' "$ip"
        return 0
      fi
    fi
    local candidate
    for candidate in en0 en1 en2; do
      local ip=""
      ip="$(ipconfig getifaddr "$candidate" 2>/dev/null || true)"
      if [[ -n "$ip" ]]; then
        printf '%s' "$ip"
        return 0
      fi
    done
  fi

  if command -v hostname >/dev/null 2>&1; then
    local ip=""
    ip="$(hostname -I 2>/dev/null | awk '{print $1}')" || true
    if [[ -n "$ip" ]]; then
      printf '%s' "$ip"
      return 0
    fi
  fi

  if command -v ip >/dev/null 2>&1; then
    local ip=""
    ip="$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for (i = 1; i <= NF; i++) if ($i == "src") {print $(i + 1); exit}}')" || true
    if [[ -n "$ip" ]]; then
      printf '%s' "$ip"
      return 0
    fi
  fi

  return 1
}

NO_BUILD=0
if [[ "${1:-}" == "--no-build" ]]; then
  NO_BUILD=1
elif [[ -n "${1:-}" ]]; then
  echo "Использование: $0 [--no-build]" >&2
  exit 2
fi

read_env_value() {
  local key="$1"
  if [[ -f "$ROOT_DIR/.env" ]]; then
    awk -F= -v key="$key" '
      $0 !~ /^[[:space:]]*#/ && $1 == key {
        sub(/^[^=]*=/, "")
        gsub(/^["'\''[:space:]]+|["'\''[:space:]]+$/, "")
        print
        exit
      }
    ' "$ROOT_DIR/.env"
  fi
}

port_in_use() {
  local port="$1"
  if command -v lsof >/dev/null 2>&1; then
    lsof -nP -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1
    return $?
  fi
  if command -v ss >/dev/null 2>&1; then
    ss -ltn 2>/dev/null | awk '{print $4}' | grep -Eq "[:.]${port}$"
    return $?
  fi
  if command -v nc >/dev/null 2>&1; then
    nc -z 127.0.0.1 "$port" >/dev/null 2>&1
    return $?
  fi
  return 1
}

# Если наш nginx уже запущен — переиспользуем его опубликованный порт.
EXISTING_PORT=""
if docker compose -f "$ROOT_DIR/docker-compose.yml" ps --status running --services 2>/dev/null | grep -qx "nginx"; then
  EXISTING_PORT="$(docker compose -f "$ROOT_DIR/docker-compose.yml" port nginx 80 2>/dev/null | head -n 1 | awk -F: '{print $NF}' || true)"
fi

if [[ -n "$EXISTING_PORT" ]]; then
  PORT="$EXISTING_PORT"
else
  REQUESTED_PORT="${HTTP_PORT:-$(read_env_value HTTP_PORT)}"
  REQUESTED_PORT="${REQUESTED_PORT:-8080}"
  if ! [[ "$REQUESTED_PORT" =~ ^[0-9]+$ ]] || [[ "$REQUESTED_PORT" -lt 1 ]] || [[ "$REQUESTED_PORT" -gt 65535 ]]; then
    echo "Ошибка: некорректный HTTP_PORT=$REQUESTED_PORT" >&2
    exit 1
  fi
  PORT=""
  for offset in $(seq 0 20); do
    CANDIDATE=$((REQUESTED_PORT + offset))
    if [[ "$CANDIDATE" -gt 65535 ]]; then
      break
    fi
    if ! port_in_use "$CANDIDATE"; then
      PORT="$CANDIDATE"
      break
    fi
  done
  if [[ -z "$PORT" ]]; then
    echo "Ошибка: не найден свободный порт в диапазоне ${REQUESTED_PORT}..$((REQUESTED_PORT + 20))." >&2
    echo "Освободите порт или задайте HTTP_PORT=<порт>." >&2
    exit 1
  fi
  if [[ "$PORT" != "$REQUESTED_PORT" ]]; then
    echo "Порт ${REQUESTED_PORT} занят, использую свободный порт ${PORT}."
  fi
fi

export HTTP_PORT="$PORT"

pick_free_port() {
  local label="$1"
  local requested="$2"
  if ! [[ "$requested" =~ ^[0-9]+$ ]] || [[ "$requested" -lt 1 ]] || [[ "$requested" -gt 65535 ]]; then
    echo "Ошибка: некорректный ${label}=${requested}" >&2
    return 1
  fi
  if ! port_in_use "$requested"; then
    printf '%s' "$requested"
    return 0
  fi
  local offset candidate
  for offset in $(seq 1 20); do
    candidate=$((requested + offset))
    if [[ "$candidate" -gt 65535 ]]; then
      break
    fi
    if ! port_in_use "$candidate"; then
      printf '%s' "$candidate"
      return 0
    fi
  done
  echo "Ошибка: не найден свободный порт для ${label} в диапазоне ${requested}..$((requested + 20))." >&2
  return 1
}

resolve_monitoring_port() {
  local service="$1"
  local container_port="$2"
  local env_name="$3"
  local default_port="$4"
  local existing=""
  if docker compose -f "$ROOT_DIR/docker-compose.yml" ps --status running --services 2>/dev/null | grep -qx "$service"; then
    existing="$(docker compose -f "$ROOT_DIR/docker-compose.yml" port "$service" "$container_port" 2>/dev/null | head -n 1 | awk -F: '{print $NF}' || true)"
  fi
  if [[ -n "$existing" ]]; then
    printf '%s' "$existing"
    return 0
  fi
  local requested="${!env_name:-$(read_env_value "$env_name")}"
  requested="${requested:-$default_port}"
  local chosen
  chosen="$(pick_free_port "$env_name" "$requested")"
  if [[ "$chosen" != "$requested" ]]; then
    echo "Порт ${requested} для ${env_name} занят, использую ${chosen}." >&2
  fi
  printf '%s' "$chosen"
}

PROMETHEUS_PORT_VALUE="$(resolve_monitoring_port prometheus 9090 PROMETHEUS_PORT 9090)"
GRAFANA_PORT_VALUE="$(resolve_monitoring_port grafana 3000 GRAFANA_PORT 3000)"
export PROMETHEUS_PORT="$PROMETHEUS_PORT_VALUE"
export GRAFANA_PORT="$GRAFANA_PORT_VALUE"

echo "Сборка и запуск SaltTalk (Docker Compose) на порту ${PORT}..."
if [[ "$NO_BUILD" -eq 1 ]]; then
  docker compose -f "$ROOT_DIR/docker-compose.yml" up -d --remove-orphans
else
  docker compose -f "$ROOT_DIR/docker-compose.yml" up -d --build --remove-orphans
fi

PUBLISHED_PORT="$(docker compose -f "$ROOT_DIR/docker-compose.yml" port nginx 80 | head -n 1 | awk -F: '{print $NF}')"
if [[ -z "$PUBLISHED_PORT" ]]; then
  echo "Не удалось определить опубликованный порт nginx." >&2
  docker compose -f "$ROOT_DIR/docker-compose.yml" ps
  exit 1
fi
PORT="$PUBLISHED_PORT"

HEALTH_URL="http://127.0.0.1:${PORT}/health"
READY=0
for _ in $(seq 1 90); do
  if curl -fsS --max-time 2 "$HEALTH_URL" >/dev/null 2>&1; then
    READY=1
    break
  fi
  sleep 1
done

if [[ "$READY" -ne 1 ]]; then
  echo "SaltTalk не прошёл health-check за 90 секунд: $HEALTH_URL" >&2
  docker compose -f "$ROOT_DIR/docker-compose.yml" ps >&2 || true
  docker compose -f "$ROOT_DIR/docker-compose.yml" logs --tail=80 >&2 || true
  exit 1
fi

MONITORING_BIND_VALUE="${MONITORING_BIND:-$(read_env_value MONITORING_BIND)}"
MONITORING_BIND_VALUE="${MONITORING_BIND_VALUE:-127.0.0.1}"
MONITORING_CHECK_HOST="127.0.0.1"
if [[ "$MONITORING_BIND_VALUE" != "127.0.0.1" && "$MONITORING_BIND_VALUE" != "0.0.0.0" ]]; then
  MONITORING_CHECK_HOST="$MONITORING_BIND_VALUE"
fi

PROMETHEUS_READY=0
for _ in $(seq 1 120); do
  if curl -fsS --max-time 2 "http://${MONITORING_CHECK_HOST}:${PROMETHEUS_PORT}/-/ready" >/dev/null 2>&1; then
    PROMETHEUS_READY=1
    break
  fi
  sleep 1
done

if [[ "$PROMETHEUS_READY" -ne 1 ]]; then
  echo "Prometheus не прошёл readiness-check за 120 секунд." >&2
  docker compose -f "$ROOT_DIR/docker-compose.yml" ps >&2 || true
  docker compose -f "$ROOT_DIR/docker-compose.yml" logs --tail=80 prometheus >&2 || true
  exit 1
fi

GRAFANA_READY=0
for _ in $(seq 1 120); do
  if curl -fsS --max-time 2 "http://${MONITORING_CHECK_HOST}:${GRAFANA_PORT}/api/health" >/dev/null 2>&1; then
    GRAFANA_READY=1
    break
  fi
  sleep 1
done

if [[ "$GRAFANA_READY" -ne 1 ]]; then
  echo "Grafana не прошла health-check за 120 секунд." >&2
  docker compose -f "$ROOT_DIR/docker-compose.yml" ps >&2 || true
  docker compose -f "$ROOT_DIR/docker-compose.yml" logs --tail=80 grafana >&2 || true
  exit 1
fi

LAN_IP_VALUE="$(detect_lan_ip || true)"

echo
echo "SaltTalk запущен."
echo "  Health:          $HEALTH_URL"
echo "  Web (Mac):       http://localhost:${PORT}"
if [[ -n "$LAN_IP_VALUE" ]]; then
  echo "  Web (телефон):   http://${LAN_IP_VALUE}:${PORT}"
  echo "  Mobile (Expo):   EXPO_PUBLIC_API_URL=http://${LAN_IP_VALUE}:${PORT}"
  echo "                   (API и health проксируются через тот же Nginx)"
else
  echo "  LAN IP не определён. Задайте LAN_IP=<ip> и проверьте сеть вручную."
fi
echo "  Prometheus:      http://localhost:${PROMETHEUS_PORT}"
echo "  Grafana:         http://localhost:${GRAFANA_PORT} (доступ только с localhost по умолчанию)"
echo "  Остановка:       ./scripts/stop-local.sh"
echo
echo "Если телефон не открывает страницу: убедитесь, что он в той же Wi-Fi сети,"
echo "и при запросе от системы разрешите входящие подключения для Docker."
echo
docker compose -f "$ROOT_DIR/docker-compose.yml" ps
