"""Resolve the original client IP behind a trusted reverse proxy.

# // BEACON SYNC: This file handles tracking logic that Beacon mirrors.
# // Beacon should ignore X-Forwarded-For and CF-Connecting-IP and trust
# // X-Real-IP only when the TCP peer is a private/loopback proxy.


The official Caddyfile sets ``X-Real-IP`` to the socket peer. That header is
honoured only when the direct peer is itself a private or loopback address
(the proxy on the Docker network or localhost). Client-supplied
``X-Forwarded-For``, ``CF-Connecting-IP``, and ``True-Client-IP`` are ignored:
a public client can set those, and preferring them lets callers pick the
address used for rate limits and tracking.
"""
from __future__ import annotations

import ipaddress

from starlette.requests import Request


def _parse_ip(value: str | None) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    if not value:
        return None
    candidate = value.strip()
    if candidate.startswith("[") and "]" in candidate:
        candidate = candidate[1:candidate.index("]")]
    try:
        return ipaddress.ip_address(candidate)
    except ValueError:
        return None


# Reverse proxies we actually run in front of the app: loopback, RFC1918
# (Docker bridge), link-local, and IPv6 ULA. Python's ``ip_address.is_private``
# also covers documentation ranges such as 203.0.113.0/24, which are not proxies.
_TRUSTED_PROXY_NETWORKS = (
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
)


def _is_trusted_proxy(peer: str | None) -> bool:
    """True when *peer* is loopback, RFC1918, link-local, or IPv6 ULA."""
    addr = _parse_ip(peer)
    if addr is None:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    return any(addr in net for net in _TRUSTED_PROXY_NETWORKS)


def client_ip_from_request(request: Request) -> str | None:
    """Client IP for rate limits and tracking.

    Behind a trusted proxy, use ``X-Real-IP`` when it is a real IP. Otherwise
    use the socket peer. Forwarded-for and CDN headers are not consulted.
    """
    peer = request.client.host if request.client else None
    if _is_trusted_proxy(peer):
        real = _parse_ip(request.headers.get("x-real-ip"))
        if real is not None:
            return str(real)
    if peer:
        return peer.strip()
    return None
