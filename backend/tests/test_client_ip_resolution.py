"""Unit and Integration Tests for Trusted Client-IP Resolution and Rate Limiting.

Verifies:
1. Strict loopback rule: X-Real-IP is trusted ONLY when the immediate TCP peer is a valid
   loopback IP address per ipaddress.ip_address(peer).is_loopback (e.g. 127.0.0.1, ::1).
2. Elimination of all string-based exceptions: 'localhost', 'testclient', 'test harness peer',
   and any other non-IP or malformed string are strictly rejected and never trust X-Real-IP.
3. Non-loopback peer + spoofed X-Real-IP ignores the header and uses the direct peer IP.
4. Invalid, multiple (comma-separated), oversized, or whitespace headers fail safe.
5. X-Forwarded-For is never evaluated as client identity.
6. Distinct client IPs receive separate in-memory rate-limiting buckets (no cross-IP collision).
7. Legacy behavior works when headers are absent.
8. Generic anti-enumeration response status and wording remain unchanged.
9. In-memory dictionary pruning bounds memory growth under high-entropy key creation.
"""

import time
import unittest
from starlette.requests import Request
from fastapi.testclient import TestClient

from app.main import app
from app.client_ip import (
    get_trusted_client_ip,
    is_trusted_proxy_peer,
    validate_ip_address,
)
from app.routers.admin import (
    _login_failed_attempts,
    LOGIN_MAX_FAILED_ATTEMPTS,
    LOGIN_LOCKOUT_SECONDS,
    LOGIN_MAX_TRACKED_KEYS,
)
from app.routers.orders import (
    _order_lookup_attempts,
    LOOKUP_MAX_PER_WINDOW,
    LOOKUP_WINDOW_SECONDS,
    LOOKUP_MAX_TRACKED_IPS,
)


class TestClientIPResolutionUnit(unittest.TestCase):
    """Unit tests for client IP validation and strict loopback proxy detection."""

    def test_validate_ip_address_valid_ipv4(self):
        self.assertEqual(validate_ip_address("203.0.113.195"), "203.0.113.195")
        self.assertEqual(validate_ip_address("  192.168.1.1  "), "192.168.1.1")
        self.assertEqual(validate_ip_address("10.0.0.1"), "10.0.0.1")

    def test_validate_ip_address_valid_ipv6(self):
        self.assertEqual(validate_ip_address("2001:db8::1"), "2001:db8::1")
        self.assertEqual(
            validate_ip_address("2001:0db8:85a3:0000:0000:8a2e:0370:7334"),
            "2001:db8:85a3::8a2e:370:7334",
        )
        self.assertEqual(validate_ip_address("::1"), "::1")

    def test_validate_ip_address_invalid_formats(self):
        self.assertIsNone(validate_ip_address(None))
        self.assertIsNone(validate_ip_address(""))
        self.assertIsNone(validate_ip_address("   "))
        self.assertIsNone(validate_ip_address("not-an-ip"))
        self.assertIsNone(validate_ip_address("256.256.256.256"))
        self.assertIsNone(validate_ip_address("1.2.3.4.5"))
        # Comma-separated (multiple IPs) must be rejected
        self.assertIsNone(validate_ip_address("203.0.113.1, 198.51.100.2"))
        # Whitespace-separated
        self.assertIsNone(validate_ip_address("203.0.113.1 198.51.100.2"))
        # Oversized (>45 characters)
        self.assertIsNone(validate_ip_address("2001:0db8:85a3:0000:0000:8a2e:0370:7334:extra:long:address"))
        self.assertIsNone(validate_ip_address("A" * 100))

    def test_is_trusted_proxy_peer_strict_loopback_only(self):
        """Strict check: Only true IP addresses where is_loopback is True are trusted."""
        # Valid IPv4 loopback
        self.assertTrue(is_trusted_proxy_peer("127.0.0.1"))
        self.assertTrue(is_trusted_proxy_peer("127.0.0.2"))
        self.assertTrue(is_trusted_proxy_peer("127.255.255.254"))
        # Valid IPv6 loopback
        self.assertTrue(is_trusted_proxy_peer("::1"))

        # String-based exceptions must be REJECTED (no non-IP special cases)
        self.assertFalse(is_trusted_proxy_peer("localhost"))
        self.assertFalse(is_trusted_proxy_peer("testclient"))
        self.assertFalse(is_trusted_proxy_peer("test harness peer"))
        self.assertFalse(is_trusted_proxy_peer("unknown"))
        self.assertFalse(is_trusted_proxy_peer("127.0.0.1.com"))

        # Public or remote IPs are NOT trusted proxies
        self.assertFalse(is_trusted_proxy_peer("198.51.100.5"))
        self.assertFalse(is_trusted_proxy_peer("203.0.113.195"))
        self.assertFalse(is_trusted_proxy_peer("2001:db8::5"))
        self.assertFalse(is_trusted_proxy_peer(None))
        self.assertFalse(is_trusted_proxy_peer(""))

    def test_non_ip_peer_strings_never_trust_header(self):
        """Peers with non-IP string values never trust X-Real-IP and fall back to 'unknown'."""
        for invalid_peer in ("localhost", "testclient", "test harness peer", "unknown", "127.0.0.1.nip.io"):
            req = Request({
                "type": "http",
                "client": (invalid_peer, 54321),
                "headers": [(b"x-real-ip", b"203.0.113.195")],
            })
            self.assertEqual(get_trusted_client_ip(req), "unknown")

    def test_loopback_peer_uses_valid_x_real_ip(self):
        req = Request({
            "type": "http",
            "client": ("127.0.0.1", 54321),
            "headers": [(b"x-real-ip", b"203.0.113.195")],
        })
        self.assertEqual(get_trusted_client_ip(req), "203.0.113.195")

    def test_loopback_peer_uses_valid_ipv6_x_real_ip(self):
        req = Request({
            "type": "http",
            "client": ("::1", 54321),
            "headers": [(b"x-real-ip", b"2001:db8::42")],
        })
        self.assertEqual(get_trusted_client_ip(req), "2001:db8::42")

    def test_non_loopback_peer_ignores_spoofed_header(self):
        # Attacker connects directly from 198.51.100.25 and spoofs X-Real-IP: 10.0.0.1
        req = Request({
            "type": "http",
            "client": ("198.51.100.25", 54321),
            "headers": [(b"x-real-ip", b"10.0.0.1")],
        })
        self.assertEqual(get_trusted_client_ip(req), "198.51.100.25")

    def test_non_loopback_ipv6_peer_ignores_spoofed_header(self):
        req = Request({
            "type": "http",
            "client": ("2001:db8::99", 54321),
            "headers": [(b"x-real-ip", b"192.168.1.1")],
        })
        self.assertEqual(get_trusted_client_ip(req), "2001:db8::99")

    def test_invalid_header_fails_safe_to_peer(self):
        req = Request({
            "type": "http",
            "client": ("127.0.0.1", 54321),
            "headers": [(b"x-real-ip", b"invalid-ip-string")],
        })
        self.assertEqual(get_trusted_client_ip(req), "127.0.0.1")

    def test_comma_separated_header_fails_safe_to_peer(self):
        req = Request({
            "type": "http",
            "client": ("127.0.0.1", 54321),
            "headers": [(b"x-real-ip", b"203.0.113.1, 10.0.0.1")],
        })
        self.assertEqual(get_trusted_client_ip(req), "127.0.0.1")

    def test_oversized_header_fails_safe_to_peer(self):
        req = Request({
            "type": "http",
            "client": ("127.0.0.1", 54321),
            "headers": [(b"x-real-ip", b"9" * 100)],
        })
        self.assertEqual(get_trusted_client_ip(req), "127.0.0.1")

    def test_x_forwarded_for_is_ignored(self):
        # Ensure X-Forwarded-For is never evaluated as client IP
        req = Request({
            "type": "http",
            "client": ("127.0.0.1", 54321),
            "headers": [(b"x-forwarded-for", b"203.0.113.195")],
        })
        self.assertEqual(get_trusted_client_ip(req), "127.0.0.1")

    def test_absent_header_uses_peer_fallback(self):
        req = Request({
            "type": "http",
            "client": ("127.0.0.1", 54321),
            "headers": [],
        })
        self.assertEqual(get_trusted_client_ip(req), "127.0.0.1")

    def test_none_client_returns_unknown(self):
        req = Request({
            "type": "http",
            "client": None,
            "headers": [(b"x-real-ip", b"203.0.113.1")],
        })
        self.assertEqual(get_trusted_client_ip(req), "unknown")


class TestRateLimitingIsolation(unittest.TestCase):
    """Integration tests verifying distinct client IPs receive isolated rate-limiting buckets."""

    def setUp(self):
        _login_failed_attempts.clear()
        _order_lookup_attempts.clear()
        # Explicitly construct loopback client (simulating trusted local Nginx reverse proxy)
        self.client = TestClient(app, client=("127.0.0.1", 50000))

    def tearDown(self):
        _login_failed_attempts.clear()
        _order_lookup_attempts.clear()

    def test_admin_login_distinct_ips_separate_buckets(self):
        """Verify 5 failed attempts from IP_A lock out IP_A but do not lock out IP_B."""
        ip_a = "203.0.113.10"
        ip_b = "198.51.100.20"
        target_email = "admin@royallibas.com"

        # 1. 5 failed login attempts from IP_A
        for _ in range(LOGIN_MAX_FAILED_ATTEMPTS):
            res = self.client.post(
                "/admin/login",
                json={"email": target_email, "password": "WrongPassword123!"},
                headers={"X-Real-IP": ip_a},
            )
            self.assertEqual(res.status_code, 401)
            self.assertIn("Invalid email or password", res.json()["detail"])

        # 2. 6th attempt from IP_A triggers HTTP 429 lockout
        res_lockout = self.client.post(
            "/admin/login",
            json={"email": target_email, "password": "WrongPassword123!"},
            headers={"X-Real-IP": ip_a},
        )
        self.assertEqual(res_lockout.status_code, 429)
        self.assertEqual(res_lockout.headers.get("Retry-After"), str(LOGIN_LOCKOUT_SECONDS))
        self.assertIn("temporarily locked", res_lockout.json()["detail"].lower())

        # 3. Attempt from IP_B for the EXACT SAME target email is NOT locked out (returns 401)
        res_ip_b = self.client.post(
            "/admin/login",
            json={"email": target_email, "password": "WrongPassword123!"},
            headers={"X-Real-IP": ip_b},
        )
        self.assertEqual(res_ip_b.status_code, 401)
        self.assertIn("Invalid email or password", res_ip_b.json()["detail"])

    def test_direct_non_loopback_client_ignores_spoofed_header(self):
        """Verify a non-loopback direct connection cannot spoof IP to bypass or poison rate limiting."""
        # Client directly connects from 198.51.100.25 (not loopback)
        remote_client = TestClient(app, client=("198.51.100.25", 50000))
        target_email = "victim_admin@royallibas.com"

        # Attacker sends spoofed header X-Real-IP: 10.0.0.1
        res = remote_client.post(
            "/admin/login",
            json={"email": target_email, "password": "BadPassword123!"},
            headers={"X-Real-IP": "10.0.0.1"},
        )
        self.assertEqual(res.status_code, 401)

        # Rate limiter must be keyed on direct peer 198.51.100.25, NOT spoofed 10.0.0.1
        self.assertIn(f"198.51.100.25:{target_email}", _login_failed_attempts)
        self.assertNotIn(f"10.0.0.1:{target_email}", _login_failed_attempts)

    def test_ipv6_loopback_client_trusts_x_real_ip(self):
        """Verify an IPv6 loopback client (::1) correctly trusts valid X-Real-IP."""
        ipv6_loopback = TestClient(app, client=("::1", 50000))
        target_email = "ipv6_admin@royallibas.com"
        real_ip = "203.0.113.88"

        res = ipv6_loopback.post(
            "/admin/login",
            json={"email": target_email, "password": "BadPassword123!"},
            headers={"X-Real-IP": real_ip},
        )
        self.assertEqual(res.status_code, 401)
        self.assertIn(f"{real_ip}:{target_email}", _login_failed_attempts)

    def test_order_tracking_distinct_ips_separate_buckets(self):
        """Verify 25 lookup attempts from IP_A lock out IP_A but do not lock out IP_B."""
        ip_a = "203.0.113.50"
        ip_b = "198.51.100.60"

        # 1. Make 25 lookup requests from IP_A
        for i in range(LOOKUP_MAX_PER_WINDOW):
            res = self.client.get(
                "/orders/track",
                params={"order_code": f"RL-2026-{1000 + i}"},
                headers={"X-Real-IP": ip_a},
            )
            self.assertNotEqual(res.status_code, 429)

        # 2. 26th request from IP_A triggers HTTP 429
        res_throttled = self.client.get(
            "/orders/track",
            params={"order_code": "RL-2026-9999"},
            headers={"X-Real-IP": ip_a},
        )
        self.assertEqual(res_throttled.status_code, 429)
        self.assertEqual(res_throttled.headers.get("Retry-After"), str(LOOKUP_WINDOW_SECONDS))
        self.assertIn("too many lookup attempts", res_throttled.json()["detail"].lower())

        # 3. Request from IP_B is NOT throttled
        res_ip_b = self.client.get(
            "/orders/track",
            params={"order_code": "RL-2026-9999"},
            headers={"X-Real-IP": ip_b},
        )
        self.assertNotEqual(res_ip_b.status_code, 429)

    def test_admin_login_bounded_pruning(self):
        """Verify that thousands of arbitrary email attempts are pruned to prevent memory exhaustion."""
        now_ts = time.time()
        for i in range(LOGIN_MAX_TRACKED_KEYS + 200):
            _login_failed_attempts[f"10.0.0.1:fake{i}@example.com"] = [now_ts - 500]

        self.assertGreater(len(_login_failed_attempts), LOGIN_MAX_TRACKED_KEYS)

        # A new failed login triggers pruning
        self.client.post(
            "/admin/login",
            json={"email": "attacker@example.com", "password": "WrongPassword!"},
            headers={"X-Real-IP": "203.0.113.1"},
        )

        self.assertLessEqual(len(_login_failed_attempts), LOGIN_MAX_TRACKED_KEYS)

    def test_order_tracking_bounded_pruning(self):
        """Verify that high-entropy IP enumeration is pruned to prevent memory exhaustion."""
        now_ts = time.time()
        for i in range(LOOKUP_MAX_TRACKED_IPS + 200):
            _order_lookup_attempts[f"192.0.2.{i % 250}_{i}"] = [now_ts - 200]

        self.assertGreater(len(_order_lookup_attempts), LOOKUP_MAX_TRACKED_IPS)

        self.client.get(
            "/orders/track",
            params={"order_code": "RL-2026-1001"},
            headers={"X-Real-IP": "203.0.113.99"},
        )

        self.assertLessEqual(len(_order_lookup_attempts), LOOKUP_MAX_TRACKED_IPS)


if __name__ == "__main__":
    unittest.main()
