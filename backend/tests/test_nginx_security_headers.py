"""Automated Verification Suite for Royal Libas Nginx Security Headers & CSP Configuration.

Verifies:
1. Canonical configuration file existence (deploy/nginx/royal-libas-domain.conf).
2. Server version minimization (server_tokens off;).
3. Baseline HTTP security headers with mandatory 'always' flag:
   - Strict-Transport-Security: max-age=15768000 (subdomains/preload strictly omitted per policy).
   - X-Content-Type-Options: nosniff
   - Referrer-Policy: strict-origin-when-cross-origin
   - Permissions-Policy: camera=(), microphone=(), geolocation=() (no speculative delegations).
   - X-Frame-Options: SAMEORIGIN
4. Content Security Policy (Strict Report-Only Mode):
   - Only Content-Security-Policy-Report-Only is configured (enforced CSP is absent).
   - All audited external domains authorized (Cashfree, Cloudinary, Google Fonts, Google Maps).
   - Mandatory guards preserved: frame-ancestors 'self', object-src 'none', base-uri 'self'.
   - Temporary 'unsafe-inline' allowances preserved for React bundle and Tailwind styles.
   - Zero fictitious server report collection endpoints.
5. Nginx header inheritance safety:
   - Nested location blocks (/api/, /sitemap.xml, /) define no local add_header directives,
     guaranteeing unbroken inheritance of all parent server-level security headers.
   - Core proxy directives (proxy_pass, client_max_body_size, try_files) strictly preserved.
"""

import os
import re
import unittest
from pathlib import Path


class TestNginxSecurityHeadersConfig(unittest.TestCase):
    """Test suite verifying the canonical Nginx security header configuration."""

    @classmethod
    def setUpClass(cls):
        # Resolve path to deploy/nginx/royal-libas-domain.conf relative to this test file
        test_dir = Path(__file__).resolve().parent
        cls.repo_root = test_dir.parent.parent
        cls.nginx_conf_path = cls.repo_root / "deploy" / "nginx" / "royal-libas-domain.conf"
        cls.readme_path = cls.repo_root / "deploy" / "nginx" / "README.md"

        if not cls.nginx_conf_path.exists():
            raise FileNotFoundError(f"Canonical Nginx configuration missing at: {cls.nginx_conf_path}")

        cls.config_text = cls.nginx_conf_path.read_text(encoding="utf-8")

    def test_01_file_exists_and_readable(self):
        """Verify canonical Nginx configuration file exists and contains content."""
        self.assertTrue(self.nginx_conf_path.exists())
        self.assertGreater(len(self.config_text), 500)
        self.assertTrue(self.readme_path.exists())

    def test_02_server_tokens_minimization(self):
        """Verify server_tokens off; is configured to minimize Nginx and OS version disclosure."""
        matches = re.findall(r"server_tokens\s+off\s*;", self.config_text)
        self.assertGreaterEqual(len(matches), 1, "server_tokens off; must be present in Nginx configuration")

    def test_03_hsts_header_conformance(self):
        """Verify HSTS is configured with max-age=15768000 and always, with subdomains/preload omitted."""
        hsts_match = re.search(
            r'add_header\s+Strict-Transport-Security\s+"([^"]+)"\s+always\s*;',
            self.config_text,
        )
        self.assertIsNotNone(hsts_match, "Strict-Transport-Security header with 'always' must be present")
        hsts_val = hsts_match.group(1)
        self.assertIn("max-age=15768000", hsts_val)
        self.assertNotIn("includeSubDomains", hsts_val, "includeSubDomains must NOT be added in this PR")
        self.assertNotIn("preload", hsts_val, "preload must NOT be added in this PR")

    def test_04_x_content_type_options(self):
        """Verify X-Content-Type-Options: nosniff is configured with always."""
        match = re.search(
            r'add_header\s+X-Content-Type-Options\s+"nosniff"\s+always\s*;',
            self.config_text,
        )
        self.assertIsNotNone(match, "X-Content-Type-Options 'nosniff' always; must be present")

    def test_05_referrer_policy(self):
        """Verify Referrer-Policy: strict-origin-when-cross-origin is configured with always."""
        match = re.search(
            r'add_header\s+Referrer-Policy\s+"strict-origin-when-cross-origin"\s+always\s*;',
            self.config_text,
        )
        self.assertIsNotNone(match, "Referrer-Policy 'strict-origin-when-cross-origin' always; must be present")

    def test_06_permissions_policy(self):
        """Verify Permissions-Policy disables camera, microphone, geolocation without speculative additions."""
        match = re.search(
            r'add_header\s+Permissions-Policy\s+"([^"]+)"\s+always\s*;',
            self.config_text,
        )
        self.assertIsNotNone(match, "Permissions-Policy header with 'always' must be present")
        policy_val = match.group(1)
        self.assertIn("camera=()", policy_val)
        self.assertIn("microphone=()", policy_val)
        self.assertIn("geolocation=()", policy_val)
        self.assertNotIn("payment=", policy_val, "Speculative payment delegation must NOT be added in this PR")

    def test_07_x_frame_options(self):
        """Verify X-Frame-Options: SAMEORIGIN is configured with always."""
        match = re.search(
            r'add_header\s+X-Frame-Options\s+"SAMEORIGIN"\s+always\s*;',
            self.config_text,
        )
        self.assertIsNotNone(match, "X-Frame-Options 'SAMEORIGIN' always; must be present")

    def test_08_csp_is_report_only_not_enforced(self):
        """Verify Content-Security-Policy-Report-Only is used and enforcing Content-Security-Policy is absent."""
        # Enforcing CSP must NOT exist in the configuration
        enforced_match = re.search(
            r'add_header\s+Content-Security-Policy\s+"',
            self.config_text,
        )
        self.assertIsNone(enforced_match, "Enforcing Content-Security-Policy must NOT be added in this PR")

        # Report-Only CSP must exist with always
        report_only_match = re.search(
            r'add_header\s+Content-Security-Policy-Report-Only\s+"([^"]+)"\s+always\s*;',
            self.config_text,
        )
        self.assertIsNotNone(report_only_match, "Content-Security-Policy-Report-Only with 'always' must be present")

    def test_09_csp_report_only_origins_and_directives(self):
        """Verify CSP Report-Only permits all verified origins and mandatory directives."""
        report_only_match = re.search(
            r'add_header\s+Content-Security-Policy-Report-Only\s+"([^"]+)"\s+always\s*;',
            self.config_text,
        )
        self.assertIsNotNone(report_only_match)
        csp = report_only_match.group(1)

        # Mandatory base restrictions
        self.assertIn("default-src 'self'", csp)
        self.assertIn("object-src 'none'", csp)
        self.assertIn("base-uri 'self'", csp)
        self.assertIn("frame-ancestors 'self'", csp)

        # Third-party integrations
        self.assertIn("https://sdk.cashfree.com", csp)
        self.assertIn("https://api.cashfree.com", csp)
        self.assertIn("https://sandbox.cashfree.com", csp)
        self.assertIn("https://res.cloudinary.com", csp)
        self.assertIn("https://fonts.googleapis.com", csp)
        self.assertIn("https://fonts.gstatic.com", csp)
        self.assertIn("https://maps.google.com", csp)
        self.assertIn("https://www.google.com", csp)

        # Temporary inline script/style allowances for Vite/Tailwind hydration
        self.assertIn("'unsafe-inline'", csp)

        # No non-existent reporting endpoint claim
        self.assertNotIn("report-uri", csp, "No unconfigured report-uri endpoint should be claimed")
        self.assertNotIn("report-to", csp, "No unconfigured report-to endpoint should be claimed")

    def test_10_nginx_location_inheritance_safety(self):
        """Verify nested locations (/api/, /sitemap.xml, /) do not define local add_header directives."""
        # Find all actual location blocks using line-anchored regex
        location_matches = re.findall(
            r"^\s*location\s+([^{]+)\{([^}]+)\}",
            self.config_text,
            flags=re.MULTILINE,
        )
        self.assertGreaterEqual(len(location_matches), 3, "Expected at least 3 location blocks in server")

        for loc_path, loc_body in location_matches:
            self.assertNotIn(
                "add_header",
                loc_body,
                f"Location block '{loc_path.strip()}' must NOT define local add_header, which would shadow server-level headers",
            )

    def test_11_core_routing_preservation(self):
        """Verify upstream proxying, body sizes, sitemap, and SPA try_files are preserved."""
        self.assertIn("client_max_body_size 110m;", self.config_text)
        self.assertIn("proxy_pass http://127.0.0.1:8000/;", self.config_text)
        self.assertIn("proxy_pass http://127.0.0.1:8000/sitemap.xml;", self.config_text)
        self.assertIn("try_files $uri $uri/ /index.html;", self.config_text)
        self.assertIn("proxy_set_header Host $host;", self.config_text)
        self.assertIn("proxy_set_header X-Real-IP $remote_addr;", self.config_text)
        self.assertIn("proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;", self.config_text)
        self.assertIn("proxy_set_header X-Forwarded-Proto $scheme;", self.config_text)


if __name__ == "__main__":
    unittest.main()
