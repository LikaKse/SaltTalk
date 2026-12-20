"""Статическая проверка D-04: production Nginx поддерживает PvP WebSocket."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG = (ROOT / "deploy" / "nginx" / "default.conf").read_text(encoding="utf-8")
COMPOSE = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")


def test_nginx_has_websocket_upgrade_location_for_pvp() -> None:
    start = CONFIG.index("location ^~ /api/academy/pvp/ws/")
    end = CONFIG.index("location /api/", start)
    block = CONFIG[start:end]
    assert "proxy_http_version 1.1;" in block
    assert "proxy_set_header Upgrade $http_upgrade;" in block
    assert 'proxy_set_header Connection "upgrade";' in block
    assert "proxy_read_timeout 600s;" in block
    assert "proxy_send_timeout 600s;" in block
    assert "proxy_pass $backend_upstream;" in block
    assert "proxy_buffering off;" in block


def test_nginx_preserves_http_routes_and_blocks_internal_endpoints() -> None:
    start = CONFIG.index("location /api/")
    api_block = CONFIG[start : CONFIG.index("location = /health", start)]
    assert "proxy_pass $backend_upstream;" in api_block
    assert 'proxy_set_header Connection "";' in api_block
    assert "location = /metrics" in CONFIG
    metrics_block = CONFIG[CONFIG.index("location = /metrics") : CONFIG.index("location ^~ /internal/")]
    assert "return 404;" in metrics_block
    internal_start = CONFIG.index("location ^~ /internal/")
    assert "return 404;" in CONFIG[internal_start : internal_start + 120]
    assert "./deploy/nginx/default.conf:/etc/nginx/conf.d/default.conf:ro" in COMPOSE
    assert "8080:80" in COMPOSE or ":80" in COMPOSE
