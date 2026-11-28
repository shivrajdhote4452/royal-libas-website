"""Trusted Client IP Resolution Module for Royal Libas Backend.

Architecture & Security Trust Model:
1. Reverse Proxy Ingress:
   In production, clients connect to Nginx on port 443. Nginx sets:
     proxy_set_header X-Real-IP $remote_addr;
   where $remote_addr is the kernel TCP socket address (unspoofable).
   Nginx reverse-proxies to Uvicorn running on loopback (127.0.0.1:8000).
2. Trusted Reverse Proxy Verification:
   The backend ONLY trusts the X-Real-IP header if the immediate TCP peer
   (request.client.host) is a verified loopback address (127.0.0.1, ::1, localhost,
   or testing harness peer).
3. Non-Loopback Peers:
   If a request connects directly from any non-loopback host, X-Real-IP is completely
   ignored, eliminating header spoofing attacks.
4. Validation & Fail-Safe Fallback:
   Any candidate IP (from X-Real-IP or peer) is rigorously validated as a real IPv4
   or IPv6 address using standard library `ipaddress.ip_address`.
   Empty, malformed, multiple/comma-separated, oversized (>45 chars), or invalid
   values fail safe by falling back to the validated peer IP or "unknown".
5. X-Forwarded-For Exclusion:
   X-Forwarded-For is never trusted or parsed for client identity because untrusted
   clients can prepend arbitrary spoofed addresses.
"""

import ipaddress
from typing import Optional
from starlette.requests import Request

_TRUSTED_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost", "testclient"})


def is_trusted_proxy_peer(host: Optional[str]) -> bool:
    """Return True if host is a trusted local reverse proxy (loopback)."""
    if not host:
        return False
    cleaned = host.strip().lower()
    if cleaned in _TRUSTED_LOOPBACK_HOSTS:
        return True
    try:
        parsed = ipaddress.ip_address(cleaned)
        return parsed.is_loopback
    except ValueError:
        return False


def validate_ip_address(ip_str: Optional[str]) -> Optional[str]:
    """Validate that ip_str is a single real IPv4 or IPv6 address.

    Returns the normalized string representation if valid, None otherwise.
    Rejects empty, whitespace-only, comma-separated, multiple, or oversized strings.
    """
    if not ip_str:
        return None
    cleaned = ip_str.strip()
    # RFC: max IPv6 string representation length is 45 characters
    if not cleaned or len(cleaned) > 45:
        return None
    # Reject multiple or comma-separated addresses
    if "," in cleaned or " " in cleaned:
        return None
    try:
        parsed = ipaddress.ip_address(cleaned)
        return str(parsed)
    except ValueError:
        return None


def get_trusted_client_ip(request: Request) -> str:
    """Resolve the trusted client IP address for the incoming request.

    Rules:
    - If request.client is None, returns 'unknown'.
    - If peer is loopback (trusted proxy), validates and returns X-Real-IP.
    - If X-Real-IP is absent, malformed, multiple, or invalid, falls back to peer IP.
    - If peer is non-loopback, X-Real-IP is ignored and peer IP is returned.
    - X-Forwarded-For is never evaluated.
    """
    peer_host = request.client.host if request.client else None
    fallback = peer_host.strip() if peer_host and peer_host.strip() else "unknown"

    if peer_host and is_trusted_proxy_peer(peer_host):
        # Immediate peer is trusted local proxy (Nginx)
        raw_header = request.headers.get("x-real-ip")
        validated_header = validate_ip_address(raw_header)
        if validated_header:
            return validated_header
        # Header missing, malformed, or invalid: fall back safely to peer
        validated_peer = validate_ip_address(peer_host)
        return validated_peer if validated_peer else fallback

    # Non-loopback direct peer: ignore X-Real-IP completely
    validated_peer = validate_ip_address(peer_host)
    if validated_peer:
        return validated_peer
    return fallback
