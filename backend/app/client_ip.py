"""Trusted Client IP Resolution Module for Royal Libas Backend.

Architecture & Security Trust Model:
1. Reverse Proxy Ingress:
   In production, clients connect to Nginx on port 443. Nginx sets:
     proxy_set_header X-Real-IP $remote_addr;
   where $remote_addr is the kernel TCP socket address (unspoofable).
   Nginx reverse-proxies to Uvicorn running strictly on loopback (127.0.0.1:8000).
2. Strict Loopback Reverse Proxy Verification:
   The backend ONLY trusts the X-Real-IP header when the immediate TCP peer
   (request.client.host) is a valid loopback IP address according to
   `ipaddress.ip_address(peer).is_loopback` (such as 127.0.0.1 and ::1).
   All string-based exceptions (such as 'localhost', 'testclient', etc.) are strictly prohibited.
3. Non-Loopback & Malformed Peers:
   If the immediate peer is missing, malformed, non-IP, or non-loopback, X-Real-IP is
   never trusted. The function returns the valid direct peer IP if it is a valid IP,
   otherwise 'unknown'.
4. Validation & Fail-Safe Fallback:
   Any candidate IP (from X-Real-IP or peer) is rigorously validated as a real IPv4
   or IPv6 address using standard library `ipaddress.ip_address`.
   Empty, malformed, multiple/comma-separated, oversized (>45 chars), or invalid
   values fail safe by falling back to the validated loopback peer IP.
5. X-Forwarded-For Exclusion:
   X-Forwarded-For is never trusted or parsed for client identity because untrusted
   clients can prepend arbitrary spoofed addresses.
"""

import ipaddress
from typing import Optional
from starlette.requests import Request


def is_trusted_proxy_peer(host: Optional[str]) -> bool:
    """Return True strictly if host is a valid loopback IP address according to ipaddress.is_loopback.

    In production this encompasses only true loopback IP addresses such as 127.0.0.1 and ::1.
    No string-based exceptions (such as 'localhost', 'testclient', etc.) are permitted.
    """
    if not host:
        return False
    try:
        parsed = ipaddress.ip_address(host.strip())
        return parsed.is_loopback
    except (ValueError, AttributeError):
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

    SECURITY RULES:
    1. Only trust X-Real-IP if the immediate TCP peer (request.client.host) is a valid
       loopback IP address according to ipaddress.ip_address(peer).is_loopback (e.g. 127.0.0.1, ::1).
       No string-based exceptions (like 'localhost', 'testclient', etc.) are permitted.
    2. If the peer is missing, malformed, non-IP, or non-loopback, X-Real-IP is never trusted;
       the function returns the valid direct peer IP if it is a valid IP, otherwise 'unknown'.
    3. Candidate X-Real-IP values are validated as real IPv4 or IPv6 addresses. Malformed,
       comma-separated (multiple), oversized (>45 chars), or invalid values fail safe and
       fall back to the valid loopback peer IP.
    4. X-Forwarded-For is never evaluated.
    """
    peer_raw = request.client.host if request.client else None
    if not peer_raw:
        return "unknown"

    peer_str = peer_raw.strip()
    if not peer_str:
        return "unknown"

    # Validate immediate peer as a real IP address
    try:
        peer_ip = ipaddress.ip_address(peer_str)
    except ValueError:
        # Peer is malformed or non-IP (e.g. "testclient", "unknown", hostnames)
        return "unknown"

    # Peer is a valid loopback IP address (e.g. 127.0.0.1, ::1 from local Nginx reverse proxy)
    if peer_ip.is_loopback:
        raw_header = request.headers.get("x-real-ip")
        validated_header = validate_ip_address(raw_header)
        if validated_header:
            return validated_header
        # If X-Real-IP is absent, malformed, comma-separated, or invalid: fall back safely to loopback peer IP
        return str(peer_ip)

    # Peer is a valid direct non-loopback IP (e.g. 198.51.100.25): never trust X-Real-IP
    return str(peer_ip)
