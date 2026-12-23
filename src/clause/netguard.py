"""Refuse requests to non-public addresses (SSRF protection for the HTTP API).

A CLI user fetching their own URLs needs no guard, but a server that fetches
URLs submitted by others must not be steered at its own network: loopback,
private ranges, link-local cloud metadata endpoints, and so on. The guard runs
on every outgoing request, including each redirect hop.

DNS is resolved once for the check and again by the HTTP client, so a hostile
DNS server could still rebind between the two; run the API behind an egress
firewall for defense in depth.
"""

import ipaddress
import socket
from urllib.parse import urlsplit

__all__ = ["UnsafeURLError", "ensure_public_url"]


class UnsafeURLError(ValueError):
    """The URL's scheme or destination address is not allowed."""


def _is_public(addr: str) -> bool:
    ip = ipaddress.ip_address(addr.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


def ensure_public_url(url: str) -> None:
    """Raise UnsafeURLError unless ``url`` is http(s) and every address it resolves to is public."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise UnsafeURLError(f"scheme not allowed: {parts.scheme or '(none)'}")
    host = parts.hostname
    if not host:
        raise UnsafeURLError("URL has no host")
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except (OSError, ValueError) as exc:
        raise UnsafeURLError(f"cannot resolve {host}") from exc
    addrs = {info[4][0] for info in infos}
    if not addrs or not all(_is_public(a) for a in addrs):
        raise UnsafeURLError(f"{host} resolves to a non-public address")
