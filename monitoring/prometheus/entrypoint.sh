#!/bin/sh
set -eu
# Токен передаётся Prometheus только внутри контейнера и не попадает в конфиг/логи.
printf '%s' "${MONITORING_API_TOKEN:-}" > /tmp/monitoring_token
chmod 600 /tmp/monitoring_token
exec /bin/prometheus "$@"
