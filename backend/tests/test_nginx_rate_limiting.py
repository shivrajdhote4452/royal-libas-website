"""Automated Verification Suite for Royal Libas Nginx Targeted Rate Limiting (Phase 2).

Part 1: Static Configuration & Route Inspection
- Shared-memory rate-limiting zone declarations in http context:
  * Keyed strictly by $binary_remote_addr (kernel TCP socket address, unspoofable).
  * X-Forwarded-For is never trusted as a rate-limiting key.
  * limit_req_status 429; ensures standard HTTP 429 Too Many Requests response.
- Targeted protection on confirmed high-abuse public endpoints with conservative limits:
  * Admin login: zone=rl_admin_login (5r/m, burst=5 nodelay)
  * Order tracking: zone=rl_orders_track (20r/m, burst=10 nodelay)
  * Coupon validation: zone=rl_coupon_val (10r/m, burst=10 nodelay)
  * Contact concierge inquiry: zone=rl_contact (3r/m, burst=3 nodelay)
  * Newsletter subscription: zone=rl_newsletter (3r/m, burst=3 nodelay)
  * Order creation: zone=rl_orders_create (10r/m, burst=10 nodelay)
  * Cashfree create-order: zone=rl_cf_create_order (10r/m, burst=10 nodelay)
  * Cashfree customer payment sync: zone=rl_cf_sync (15r/m, burst=10 nodelay)
- Strict exemptions from rate limiting:
  * Cashfree webhook (= /api/payments/cashfree/webhook): NO limit_req
  * Shiprocket webhook (= /api/shiprocket/webhook): NO limit_req
  * Health check (= /api/health): NO limit_req
  * Blanket fallback (/api/): NO limit_req
- Nginx header inheritance safety on 429 responses:
  * Targeted and exempt location blocks define no local add_header directives,
    ensuring full unbroken inheritance of all baseline security headers and CSP Report-Only.
- Upstream proxy headers preserved across all proxy blocks:
  * Host $host, X-Real-IP $remote_addr, X-Forwarded-For $proxy_add_x_forwarded_for, X-Forwarded-Proto $scheme.

Part 2: Guarded Installer Candidate Compatibility
- Verifies that deploy/install_nginx_config.sh processes and validates the updated candidate configuration.
"""

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


def _find_bash_binary() -> str | None:
    """Find a functional bash binary across POSIX and Windows (preferring Git Bash over WSL relay)."""
    candidates = [
        "C:\\Program Files\\Git\\bin\\bash.exe",
        "C:\\Program Files\\Git\\usr\\bin\\bash.exe",
        shutil.which("bash"),
    ]
    for c in candidates:
        if c and os.path.isfile(c):
            try:
                res = subprocess.run([c, "-c", "echo BASH_AVAILABLE"], capture_output=True, text=True, timeout=3)
                if res.returncode == 0 and "BASH_AVAILABLE" in res.stdout:
                    return c
            except Exception:
                continue
    return None


class TestNginxRateLimitingStaticInspection(unittest.TestCase):
    """Static inspection tests verifying repository candidate Nginx rate-limiting rules."""

    @classmethod
    def setUpClass(cls):
        test_dir = Path(__file__).resolve().parent
        cls.repo_root = test_dir.parent.parent
        cls.nginx_conf_path = cls.repo_root / "deploy" / "nginx" / "royal-libas-domain.conf"
        cls.readme_path = cls.repo_root / "deploy" / "nginx" / "README.md"
        cls.installer_path = cls.repo_root / "deploy" / "install_nginx_config.sh"

        if not cls.nginx_conf_path.exists():
            raise FileNotFoundError(f"Canonical Nginx configuration missing at: {cls.nginx_conf_path}")

        cls.config_text = cls.nginx_conf_path.read_text(encoding="utf-8")

    def test_01_zones_keyed_strictly_by_binary_remote_addr(self):
        """Verify all rate-limiting zones are keyed strictly by $binary_remote_addr."""
        zone_matches = re.findall(
            r"limit_req_zone\s+(\S+)\s+zone=(\w+):(\w+)\s+rate=(\S+);",
            self.config_text,
        )
        self.assertGreaterEqual(len(zone_matches), 8, "Expected at least 8 targeted rate-limiting zones")

        for key, zone_name, size, rate in zone_matches:
            self.assertEqual(
                key,
                "$binary_remote_addr",
                f"Zone '{zone_name}' must be keyed strictly by $binary_remote_addr, got '{key}'",
            )
            self.assertNotIn(
                "$proxy_add_x_forwarded_for",
                key,
                "X-Forwarded-For must NEVER be used as a rate-limiting key",
            )
            self.assertNotIn(
                "$http_x_forwarded_for",
                key,
                "X-Forwarded-For must NEVER be used as a rate-limiting key",
            )

    def test_02_limit_req_status_429_configured(self):
        """Verify limit_req_status 429; is explicitly declared."""
        self.assertRegex(
            self.config_text,
            r"limit_req_status\s+429\s*;",
            "limit_req_status 429; must be explicitly configured",
        )

    def test_03_zones_declared_in_http_context_outside_server(self):
        """Verify limit_req_zone directives are declared outside server block (http context)."""
        server_pos = self.config_text.find("server {")
        self.assertGreater(server_pos, 0, "server { block must be present")

        # Every limit_req_zone must appear BEFORE the first server { block
        for match in re.finditer(r"limit_req_zone\s+", self.config_text):
            self.assertLess(
                match.start(),
                server_pos,
                "limit_req_zone must be declared in http context outside server block",
            )

    def test_04_admin_login_rate_limit(self):
        """Verify POST /api/admin/login is protected with rl_admin_login (5r/m, burst=5 nodelay)."""
        self.assertRegex(
            self.config_text,
            r"zone=rl_admin_login:\w+\s+rate=5r/m;",
            "Zone rl_admin_login must be configured with rate=5r/m",
        )
        match = re.search(
            r"location\s+=\s+/api/admin/login\s*\{([^}]+)\}",
            self.config_text,
        )
        self.assertIsNotNone(match, "location = /api/admin/login must exist")
        body = match.group(1)
        self.assertIn("limit_req zone=rl_admin_login burst=5 nodelay;", body)
        self.assertIn("proxy_pass http://127.0.0.1:8000/admin/login;", body)

    def test_05_order_tracking_rate_limit(self):
        """Verify GET /api/orders/track is protected with rl_orders_track (20r/m, burst=10 nodelay)."""
        self.assertRegex(
            self.config_text,
            r"zone=rl_orders_track:\w+\s+rate=20r/m;",
            "Zone rl_orders_track must be configured with rate=20r/m",
        )
        match = re.search(
            r"location\s+=\s+/api/orders/track\s*\{([^}]+)\}",
            self.config_text,
        )
        self.assertIsNotNone(match, "location = /api/orders/track must exist")
        body = match.group(1)
        self.assertIn("limit_req zone=rl_orders_track burst=10 nodelay;", body)
        self.assertIn("proxy_pass http://127.0.0.1:8000/orders/track;", body)

    def test_06_coupon_validation_rate_limit(self):
        """Verify POST /api/coupons/validate is protected with rl_coupon_val (10r/m, burst=10 nodelay)."""
        self.assertRegex(
            self.config_text,
            r"zone=rl_coupon_val:\w+\s+rate=10r/m;",
            "Zone rl_coupon_val must be configured with rate=10r/m",
        )
        match = re.search(
            r"location\s+=\s+/api/coupons/validate\s*\{([^}]+)\}",
            self.config_text,
        )
        self.assertIsNotNone(match, "location = /api/coupons/validate must exist")
        body = match.group(1)
        self.assertIn("limit_req zone=rl_coupon_val burst=10 nodelay;", body)
        self.assertIn("proxy_pass http://127.0.0.1:8000/coupons/validate;", body)

    def test_07_contact_inquiry_rate_limit(self):
        """Verify POST /api/contact is protected with rl_contact (3r/m, burst=3 nodelay)."""
        self.assertRegex(
            self.config_text,
            r"zone=rl_contact:\w+\s+rate=3r/m;",
            "Zone rl_contact must be configured with rate=3r/m",
        )
        match = re.search(
            r"location\s+=\s+/api/contact\s*\{([^}]+)\}",
            self.config_text,
        )
        self.assertIsNotNone(match, "location = /api/contact must exist")
        body = match.group(1)
        self.assertIn("limit_req zone=rl_contact burst=3 nodelay;", body)
        self.assertIn("proxy_pass http://127.0.0.1:8000/contact;", body)

    def test_08_newsletter_subscription_rate_limit(self):
        """Verify POST /api/newsletter is protected with rl_newsletter (3r/m, burst=3 nodelay)."""
        self.assertRegex(
            self.config_text,
            r"zone=rl_newsletter:\w+\s+rate=3r/m;",
            "Zone rl_newsletter must be configured with rate=3r/m",
        )
        match = re.search(
            r"location\s+=\s+/api/newsletter\s*\{([^}]+)\}",
            self.config_text,
        )
        self.assertIsNotNone(match, "location = /api/newsletter must exist")
        body = match.group(1)
        self.assertIn("limit_req zone=rl_newsletter burst=3 nodelay;", body)
        self.assertIn("proxy_pass http://127.0.0.1:8000/newsletter;", body)

    def test_09_order_creation_rate_limit(self):
        """Verify POST /api/orders (and with trailing slash) is protected with rl_orders_create (10r/m, burst=10 nodelay)."""
        self.assertRegex(
            self.config_text,
            r"zone=rl_orders_create:\w+\s+rate=10r/m;",
            "Zone rl_orders_create must be configured with rate=10r/m",
        )
        for pattern in (r"location\s+=\s+/api/orders\s*\{([^}]+)\}", r"location\s+=\s+/api/orders/\s*\{([^}]+)\}"):
            match = re.search(pattern, self.config_text)
            self.assertIsNotNone(match, f"Location matching '{pattern}' must exist")
            body = match.group(1)
            self.assertIn("limit_req zone=rl_orders_create burst=10 nodelay;", body)

    def test_10_cashfree_create_order_rate_limit(self):
        """Verify POST /api/payments/cashfree/create-order is protected with rl_cf_create_order (10r/m, burst=10 nodelay)."""
        self.assertRegex(
            self.config_text,
            r"zone=rl_cf_create_order:\w+\s+rate=10r/m;",
            "Zone rl_cf_create_order must be configured with rate=10r/m",
        )
        match = re.search(
            r"location\s+=\s+/api/payments/cashfree/create-order\s*\{([^}]+)\}",
            self.config_text,
        )
        self.assertIsNotNone(match, "location = /api/payments/cashfree/create-order must exist")
        body = match.group(1)
        self.assertIn("limit_req zone=rl_cf_create_order burst=10 nodelay;", body)
        self.assertIn("proxy_pass http://127.0.0.1:8000/payments/cashfree/create-order;", body)

    def test_11_cashfree_sync_rate_limit(self):
        """Verify POST /api/payments/cashfree/sync/ is protected with rl_cf_sync (15r/m, burst=10 nodelay)."""
        self.assertRegex(
            self.config_text,
            r"zone=rl_cf_sync:\w+\s+rate=15r/m;",
            "Zone rl_cf_sync must be configured with rate=15r/m",
        )
        match = re.search(
            r"location\s+\^~\s+/api/payments/cashfree/sync/\s*\{([^}]+)\}",
            self.config_text,
        )
        self.assertIsNotNone(match, "location ^~ /api/payments/cashfree/sync/ must exist")
        body = match.group(1)
        self.assertIn("limit_req zone=rl_cf_sync burst=10 nodelay;", body)
        self.assertIn("proxy_pass http://127.0.0.1:8000/payments/cashfree/sync/;", body)

    def test_12_strict_exemptions_no_limit_req(self):
        """Verify Cashfree webhook, Shiprocket webhook, and health check have NO limit_req directive."""
        exempt_patterns = [
            ("Cashfree Webhook", r"location\s+=\s+/api/payments/cashfree/webhook\s*\{([^}]+)\}"),
            ("Shiprocket Webhook", r"location\s+=\s+/api/shiprocket/webhook\s*\{([^}]+)\}"),
            ("Health Check", r"location\s+=\s+/api/health\s*\{([^}]+)\}"),
            ("General /api/ Fallback", r"location\s+/api/\s*\{([^}]+)\}"),
        ]
        for name, pattern in exempt_patterns:
            match = re.search(pattern, self.config_text)
            self.assertIsNotNone(match, f"{name} location block must exist")
            body = match.group(1)
            self.assertNotIn(
                "limit_req",
                body,
                f"{name} must be STRICTLY EXEMPT from rate limiting (no limit_req directive allowed)",
            )

    def test_13_header_inheritance_preserved_on_all_locations(self):
        """Verify NO child location defines local add_header, ensuring unbroken inheritance on 429 responses."""
        location_matches = re.findall(
            r"^\s*location\s+([^{]+)\{([^}]+)\}",
            self.config_text,
            flags=re.MULTILINE,
        )
        self.assertGreaterEqual(len(location_matches), 10, "Expected at least 10 location blocks in server")

        for loc_path, loc_body in location_matches:
            self.assertNotIn(
                "add_header",
                loc_body,
                f"Location block '{loc_path.strip()}' must NOT define local add_header, which would shadow server security headers",
            )

    def test_14_proxy_headers_and_body_sizes_preserved(self):
        """Verify all targeted reverse-proxy blocks preserve necessary headers and request body limits."""
        location_matches = re.findall(
            r"^\s*location\s+([^{]+)\{([^}]+)\}",
            self.config_text,
            flags=re.MULTILINE,
        )
        for loc_path, loc_body in location_matches:
            clean_path = loc_path.strip()
            # Static file serving route (location /) does not proxy_pass
            if clean_path == "/":
                continue
            self.assertIn("proxy_pass", loc_body, f"Route '{clean_path}' must specify proxy_pass")
            self.assertIn("proxy_set_header Host $host;", loc_body)
            self.assertIn("proxy_set_header X-Real-IP $remote_addr;", loc_body)
            self.assertIn("proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;", loc_body)
            self.assertIn("proxy_set_header X-Forwarded-Proto $scheme;", loc_body)


class TestNginxRateLimitingInstallerCompatibility(unittest.TestCase):
    """Verifies guarded installer compatibility with updated rate-limiting candidate."""

    @classmethod
    def setUpClass(cls):
        test_dir = Path(__file__).resolve().parent
        cls.repo_root = test_dir.parent.parent
        cls.candidate_path = cls.repo_root / "deploy" / "nginx" / "royal-libas-domain.conf"
        cls.installer_path = cls.repo_root / "deploy" / "install_nginx_config.sh"
        cls.bash_bin = _find_bash_binary()

    def test_installer_idempotent_skip_on_identical_config(self):
        """Test installer skips reload cleanly when candidate matches live."""
        if not self.bash_bin:
            self.skipTest("bash binary not available in test environment")

        with tempfile.TemporaryDirectory(prefix="rl_nginx_installer_test_") as tmpdir:
            tmp = Path(tmpdir)
            live_path = tmp / "royal-libas-domain.conf"
            shutil.copyfile(self.candidate_path, live_path)

            res = subprocess.run(
                [
                    self.bash_bin,
                    str(self.installer_path).replace("\\", "/"),
                    str(self.candidate_path).replace("\\", "/"),
                    str(live_path).replace("\\", "/"),
                ],
                capture_output=True,
                text=True,
                timeout=10,
                env={**os.environ, "ALLOW_NON_ROOT_TEST": "1"},
            )
            self.assertEqual(res.returncode, 0)
            self.assertIn("identical to active live configuration", res.stdout)
            self.assertIn("Skipping backup creation", res.stdout)


class TestNginxDeploymentPathInvariantsAndDocs(unittest.TestCase):
    """Static tests preventing path mismatches across installer, workflow, and documentation."""

    @classmethod
    def setUpClass(cls):
        test_dir = Path(__file__).resolve().parent
        cls.repo_root = test_dir.parent.parent
        cls.installer_path = cls.repo_root / "deploy" / "install_nginx_config.sh"
        cls.readme_path = cls.repo_root / "deploy" / "nginx" / "README.md"
        cls.deploy_workflow_path = cls.repo_root / ".github" / "workflows" / "main.yml"

        cls.installer_text = cls.installer_path.read_text(encoding="utf-8")
        cls.readme_text = cls.readme_path.read_text(encoding="utf-8")
        cls.workflow_text = cls.deploy_workflow_path.read_text(encoding="utf-8")

    def test_installer_default_paths_and_invariants(self):
        """Installer defaults must strictly use verified release path, conf.d live path, and no /var/backups."""
        # CANDIDATE_PATH default must be in /var/www/royal-libas-releases/current/...
        self.assertIn(
            "/var/www/royal-libas-releases/current/deploy/nginx/royal-libas-domain.conf",
            self.installer_text,
            "Installer default CANDIDATE_PATH must point to /var/www/royal-libas-releases/current/deploy/nginx/royal-libas-domain.conf",
        )
        # Never use unverified /var/www/royal-libas/current
        self.assertNotIn(
            "/var/www/royal-libas/current",
            self.installer_text,
            "Installer must never refer to /var/www/royal-libas/current (must be /var/www/royal-libas-releases/current)",
        )

        # LIVE_PATH default must be /etc/nginx/conf.d/royal-libas-domain.conf
        self.assertIn("/etc/nginx/conf.d/royal-libas-domain.conf", self.installer_text)

        # BACKUP_DIR must default to $(dirname "$LIVE_PATH") (/etc/nginx/conf.d), NOT /var/backups/nginx
        self.assertIn('BACKUP_DIR="${BACKUP_DIR:-$(dirname "$LIVE_PATH")}"', self.installer_text)
        self.assertNotIn("/var/backups/nginx", self.installer_text)

        # Exact backup filename format: royal-libas-domain.conf.bak-<YYYYMMDDHHMMSS>
        self.assertIn(".bak-${EXACT_TIMESTAMP}", self.installer_text)
        self.assertIn("date -u +%Y%m%d%H%M%S", self.installer_text)

        # Rollback output must be exact, non-wildcard, and chained safely
        self.assertIn(
            'sudo cp -p \\"$EXACT_BACKUP_PATH\\" \\"$LIVE_PATH\\" && sudo nginx -t && sudo systemctl reload nginx',
            self.installer_text,
        )

    def test_readme_deployment_instructions_match_installer(self):
        """README documentation must strictly use verified release path and exact backup path format."""
        # Activation command must use /var/www/royal-libas-releases/current/
        self.assertIn(
            "sudo bash /var/www/royal-libas-releases/current/deploy/install_nginx_config.sh",
            self.readme_text,
        )
        # Must NOT mention /var/www/royal-libas/current (without -releases)
        self.assertNotIn("/var/www/royal-libas/current", self.readme_text)

        # Must NOT mention /var/backups/
        self.assertNotIn("/var/backups/", self.readme_text)

        # Must mention exact backup pattern /etc/nginx/conf.d/royal-libas-domain.conf.bak-
        self.assertIn("/etc/nginx/conf.d/royal-libas-domain.conf.bak-", self.readme_text)

        # Must explicitly warn against wildcard restoration
        self.assertIn("Never use wildcards", self.readme_text)

        # Rollback command must match installer
        self.assertIn(
            'sudo cp -p "$EXACT_BACKUP" /etc/nginx/conf.d/royal-libas-domain.conf && sudo nginx -t && sudo systemctl reload nginx',
            self.readme_text,
        )

    def test_workflow_deploy_uses_verified_releases_path(self):
        """GitHub Actions deploy workflow must use /var/www/royal-libas-releases/."""
        self.assertIn("/var/www/royal-libas-releases/current", self.workflow_text)
        self.assertIn("/var/www/royal-libas-releases/builds", self.workflow_text)
        self.assertNotIn("/var/www/royal-libas/current", self.workflow_text)


if __name__ == "__main__":
    unittest.main()
