"""Безопасное определение IP клиента и доверенных proxy headers."""

from __future__ import annotations

import ipaddress
from collections.abc import Iterable, Mapping
from typing import Any

IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network
IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address


def parse_trusted_proxy_networks(cidrs: Iterable[str]) -> tuple[IPNetwork, ...]:
    networks: list[IPNetwork] = []
    for raw in cidrs:
        value = str(raw).strip()
        if not value:
            continue
        try:
            networks.append(ipaddress.ip_network(value, strict=False))
        except ValueError:
            continue
    return tuple(networks)


def _parse_ip(value: str | None) -> IPAddress | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip().strip('"')
    if not cleaned or "," in cleaned or len(cleaned) > 64:
        return None
    if "%" in cleaned:
        cleaned = cleaned.split("%", 1)[0]
    try:
        address = ipaddress.ip_address(cleaned)
    except ValueError:
        return None
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        return address.ipv4_mapped
    return address


def _normalize_network_for(address: IPAddress, network: IPNetwork) -> IPNetwork:
    if address.version == network.version:
        return network
    if address.version == 6 and isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        return ipaddress.ip_network(
            f"{address.ipv4_mapped}/{network.prefixlen}" if network.prefixlen <= 32 else str(network),
            strict=False,
        )
    if network.version == 6 and isinstance(network, ipaddress.IPv6Network) and network.ipv4_mapped:
        mapped = network.ipv4_mapped
        return ipaddress.ip_network(f"{mapped}/{max(0, network.prefixlen - 96)}", strict=False)
    return network


def _in_networks(address: IPAddress, networks: tuple[IPNetwork, ...]) -> bool:
    for network in networks:
        if address.version == network.version and address in network:
            return True
    return False


def _header_get(headers: Any, name: str) -> str | None:
    if headers is None:
        return None
    try:
        value = headers.get(name)
    except Exception:  # noqa: BLE001
        value = None
    if value is None and isinstance(headers, Mapping):
        lowered = name.lower()
        for key, item in headers.items():
            if str(key).lower() == lowered:
                value = item
                break
    if isinstance(value, bytes):
        try:
            value = value.decode("latin-1")
        except Exception:  # noqa: BLE001
            return None
    return value if isinstance(value, str) else None


def resolve_client_ip(
    direct_host: str | None,
    headers: Any,
    trusted_cidrs: Iterable[str],
) -> str:
    """Возвращает IP клиента, доверяя proxy headers только доверенному peer.

    Если прямое подключение пришло не от доверенного reverse proxy, любые
    X-Forwarded-For / X-Real-IP игнорируются. Для доверенного прокси берётся
    X-Real-IP (если это валидный IP) либо правый недоверенный адрес из цепочки
    X-Forwarded-For.
    """
    networks = parse_trusted_proxy_networks(trusted_cidrs)
    direct_ip = _parse_ip(direct_host)
    if direct_ip is None:
        cleaned = (direct_host or "").strip()
        return cleaned[:64] if cleaned else "unknown"
    if not _in_networks(direct_ip, networks):
        return str(direct_ip)

    real_ip = _parse_ip(_header_get(headers, "x-real-ip"))
    if real_ip is not None:
        return str(real_ip)

    raw_xff = _header_get(headers, "x-forwarded-for")
    if raw_xff:
        parsed: list[IPAddress] = []
        for item in raw_xff.split(","):
            address = _parse_ip(item)
            if address is None:
                break
            parsed.append(address)
        current = direct_ip
        for address in reversed(parsed):
            if not _in_networks(current, networks):
                break
            current = address
        return str(current)
    return str(direct_ip)


def request_is_https(
    direct_host: str | None,
    headers: Any,
    scheme: str | None,
    trusted_cidrs: Iterable[str],
) -> bool:
    if (scheme or "").lower() in {"https", "wss"}:
        return True
    networks = parse_trusted_proxy_networks(trusted_cidrs)
    direct_ip = _parse_ip(direct_host)
    if direct_ip is None or not _in_networks(direct_ip, networks):
        return False
    proto = (_header_get(headers, "x-forwarded-proto") or "").strip().lower()
    if "," in proto:
        proto = proto.split(",", 1)[0].strip()
    return proto in {"https", "wss"}
