"""Automated Verification Suite for Royal Libas Nginx Security Headers & Deployment Helper.

Part 1: Static Configuration Inspection
- Canonical candidate configuration existence (deploy/nginx/royal-libas-domain.conf).
- Server version minimization (server_tokens off;).
- Baseline HTTP security headers with mandatory 'always' flag:
  * Strict-Transport-Security: max-age=15768000 (subdomains/preload strictly omitted per policy).
  * X-Content-Type-Options: nosniff
  * Referrer-Policy: strict-origin-when-cross-origin
  * Permissions-Policy: camera=(), microphone=(), geolocation=() (no speculative delegations).
  * X-Frame-Options: SAMEORIGIN
- Content Security Policy (Strict Report-Only Mode):
  * Only Content-Security-Policy-Report-Only is configured (enforced CSP is absent).
  * All audited external domains authorized (Cashfree, Cloudinary, Google Fonts, Google Maps).
  * Mandatory guards preserved: frame-ancestors 'self', object-src 'none', base-uri 'self'.
  * Temporary 'unsafe-inline' allowances preserved for React bundle and Tailwind styles.
  * Zero fictitious server report collection endpoints.
- Nginx header inheritance safety:
  * Nested location blocks (/api/, /sitemap.xml, /) define no local add_header directives,
    guaranteeing unbroken inheritance of all parent server-level security headers.
  * Core proxy directives (proxy_pass, client_max_body_size, try_files) strictly preserved.

Part 2: Deployment Helper Decision Logic Verification
- Tests the decision logic of deploy/install_nginx_config.sh strictly in local ephemeral directories:
  * Unchanged config skips backup creation, file modification, and service reload.
  * Failed candidate validation halts before live configuration modification.
  * Successful validation creates an exact non-wildcard backup file (.bak-<timestamp>).
  * Failed live reload triggers immediate restoration strictly from the recorded exact backup file.
  * Missing candidate fails closed immediately.
"""

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


def _find_bash_binary() -> str | None:
    """Find a functional bash binary across POSIX and Windows (Git Bash)."""
    candidates = [
        shutil.which("bash"),
        "C:\\Program Files\\Git\\bin\\bash.exe",
        "C:\\Program Files\\Git\\usr\\bin\\bash.exe",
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


class TestNginxStaticConfigurationInspection(unittest.TestCase):
    """Static inspection tests verifying the repository candidate Nginx configuration."""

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

    def test_01_static_files_exist_and_readable(self):
        """Verify candidate Nginx configuration, documentation, and installer exist."""
        self.assertTrue(self.nginx_conf_path.exists())
        self.assertGreater(len(self.config_text), 500)
        self.assertTrue(self.readme_path.exists())
        self.assertTrue(self.installer_path.exists())

    def test_02_static_server_tokens_minimization(self):
        """Verify server_tokens off; is configured to minimize Nginx and OS version disclosure."""
        matches = re.findall(r"server_tokens\s+off\s*;", self.config_text)
        self.assertGreaterEqual(len(matches), 1, "server_tokens off; must be present in Nginx configuration")

    def test_03_static_hsts_header_conformance(self):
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

    def test_04_static_x_content_type_options(self):
        """Verify X-Content-Type-Options: nosniff is configured with always."""
        match = re.search(
            r'add_header\s+X-Content-Type-Options\s+"nosniff"\s+always\s*;',
            self.config_text,
        )
        self.assertIsNotNone(match, "X-Content-Type-Options 'nosniff' always; must be present")

    def test_05_static_referrer_policy(self):
        """Verify Referrer-Policy: strict-origin-when-cross-origin is configured with always."""
        match = re.search(
            r'add_header\s+Referrer-Policy\s+"strict-origin-when-cross-origin"\s+always\s*;',
            self.config_text,
        )
        self.assertIsNotNone(match, "Referrer-Policy 'strict-origin-when-cross-origin' always; must be present")

    def test_06_static_permissions_policy(self):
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

    def test_07_static_x_frame_options(self):
        """Verify X-Frame-Options: SAMEORIGIN is configured with always."""
        match = re.search(
            r'add_header\s+X-Frame-Options\s+"SAMEORIGIN"\s+always\s*;',
            self.config_text,
        )
        self.assertIsNotNone(match, "X-Frame-Options 'SAMEORIGIN' always; must be present")

    def test_08_static_csp_is_report_only_not_enforced(self):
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

    def test_09_static_csp_report_only_origins_and_directives(self):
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

    def test_10_static_nginx_location_inheritance_safety(self):
        """Verify nested locations (/api/, /sitemap.xml, /) do not define local add_header directives."""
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

    def test_11_static_core_routing_preservation(self):
        """Verify upstream proxying, body sizes, sitemap, and SPA try_files are preserved."""
        self.assertIn("client_max_body_size 110m;", self.config_text)
        self.assertIn("proxy_pass http://127.0.0.1:8000/;", self.config_text)
        self.assertIn("proxy_pass http://127.0.0.1:8000/sitemap.xml;", self.config_text)
        self.assertIn("try_files $uri $uri/ /index.html;", self.config_text)
        self.assertIn("proxy_set_header Host $host;", self.config_text)
        self.assertIn("proxy_set_header X-Real-IP $remote_addr;", self.config_text)
        self.assertIn("proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;", self.config_text)
        self.assertIn("proxy_set_header X-Forwarded-Proto $scheme;", self.config_text)


class TestNginxDeploymentHelperLogic(unittest.TestCase):
    """Decision logic tests for deploy/install_nginx_config.sh running strictly in local isolated temp environments."""

    @classmethod
    def setUpClass(cls):
        test_dir = Path(__file__).resolve().parent
        cls.repo_root = test_dir.parent.parent
        cls.script_path = cls.repo_root / "deploy" / "install_nginx_config.sh"
        cls.bash_bin = _find_bash_binary()

        if not cls.script_path.exists():
            raise FileNotFoundError(f"install_nginx_config.sh missing at: {cls.script_path}")

    def setUp(self):
        if not self.bash_bin:
            self.skipTest("Bash binary not available in local test environment.")

        # Create isolated temporary workspace for each test
        self.test_dir = tempfile.mkdtemp(prefix="test_nginx_deploy_logic_")
        self.mock_bin_dir = Path(self.test_dir) / "bin"
        self.mock_bin_dir.mkdir(parents=True, exist_ok=True)

        # Create mock nginx binary
        self.mock_nginx = self.mock_bin_dir / "mock_nginx.sh"
        self.mock_nginx.write_text(
            "#!/bin/bash\n"
            "if [ \"${MOCK_NGINX_FAIL:-0}\" = \"1\" ]; then\n"
            "    echo 'MOCK ERROR: invalid syntax in nginx config' >&2\n"
            "    exit 1\n"
            "fi\n"
            "echo 'MOCK: nginx syntax is ok'\n"
            "exit 0\n",
            encoding="utf-8",
        )

        # Create mock systemctl binary
        self.mock_systemctl = self.mock_bin_dir / "mock_systemctl.sh"
        self.mock_systemctl.write_text(
            "#!/bin/bash\n"
            "if [ \"${MOCK_SYSTEMCTL_FAIL:-0}\" = \"1\" ]; then\n"
            "    echo 'MOCK ERROR: systemctl reload failed' >&2\n"
            "    exit 1\n"
            "fi\n"
            "echo 'MOCK: systemctl reload succeeded'\n"
            "exit 0\n",
            encoding="utf-8",
        )

        # Make mock scripts executable if on POSIX
        for p in (self.mock_nginx, self.mock_systemctl):
            try:
                p.chmod(0o755)
            except Exception:
                pass

        self.conf_dir = Path(self.test_dir) / "conf.d"
        self.conf_dir.mkdir(parents=True, exist_ok=True)

        self.live_file = self.conf_dir / "royal-libas-domain.conf"
        self.candidate_file = Path(self.test_dir) / "candidate.conf"
        self.main_nginx_file = Path(self.test_dir) / "nginx.conf"

        self.live_file.write_text("# LIVE CONF V1\nserver { server_name royallibasbytanya.com; }\n", encoding="utf-8")
        self.candidate_file.write_text("# CANDIDATE CONF V2\nserver { server_name royallibasbytanya.com; server_tokens off; }\n", encoding="utf-8")
        self.main_nginx_file.write_text(
            "events {}\nhttp {\n    include " + str(self.conf_dir).replace("\\", "/") + "/*.conf;\n}\n",
            encoding="utf-8",
        )

    def tearDown(self):
        if os.path.exists(self.test_dir):
            shutil.rmtree(self.test_dir, ignore_errors=True)

    def _run_installer(self, env_overrides=None):
        env = os.environ.copy()
        env["ALLOW_NON_ROOT_TEST"] = "1"
        env["CANDIDATE_PATH"] = str(self.candidate_file).replace("\\", "/")
        env["LIVE_PATH"] = str(self.live_file).replace("\\", "/")
        env["NGINX_CONF_PATH"] = str(self.main_nginx_file).replace("\\", "/")
        env["BACKUP_DIR"] = str(self.conf_dir).replace("\\", "/")
        env["NGINX_BIN"] = str(self.mock_nginx).replace("\\", "/")
        env["SYSTEMCTL_BIN"] = str(self.mock_systemctl).replace("\\", "/")

        if env_overrides:
            env.update(env_overrides)

        res = subprocess.run(
            [self.bash_bin, str(self.script_path).replace("\\", "/")],
            capture_output=True,
            text=True,
            env=env,
            timeout=10,
        )
        return res

    def test_01_unchanged_config_skips_backup_and_reload(self):
        """When candidate and live files are identical, script exits 0 without backup or reload."""
        # Make candidate identical to live
        self.candidate_file.write_text(self.live_file.read_text(encoding="utf-8"), encoding="utf-8")

        res = self._run_installer()
        self.assertEqual(res.returncode, 0)
        self.assertIn("identical to active live configuration", res.stdout)
        self.assertIn("Skipping backup creation", res.stdout)

        # Verify no backup file was created
        backup_files = [f for f in self.conf_dir.iterdir() if ".bak-" in f.name]
        self.assertEqual(len(backup_files), 0, "No backup file should be generated when configuration is unchanged")

    def test_02_failed_candidate_validation_aborts_without_replacement(self):
        """When isolated candidate validation fails, live configuration remains untouched and script exits 1."""
        original_live_content = self.live_file.read_text(encoding="utf-8")

        # Simulate syntax validation failure
        res = self._run_installer(env_overrides={"MOCK_NGINX_FAIL": "1"})
        self.assertEqual(res.returncode, 1)
        self.assertIn("Candidate Nginx configuration syntax validation failed", res.stderr)
        self.assertIn("was NOT modified", res.stderr)

        # Verify live file was NOT modified
        self.assertEqual(self.live_file.read_text(encoding="utf-8"), original_live_content)

        # Verify no backup file was created
        backup_files = [f for f in self.conf_dir.iterdir() if ".bak-" in f.name]
        self.assertEqual(len(backup_files), 0, "No backup file should be generated when validation fails")

    def test_03_successful_validation_creates_exact_backup_and_replaces(self):
        """When candidate is valid and differs, creates exact timestamped backup and replaces live file."""
        original_live_content = self.live_file.read_text(encoding="utf-8")
        candidate_content = self.candidate_file.read_text(encoding="utf-8")

        res = self._run_installer()
        self.assertEqual(res.returncode, 0)
        self.assertIn("SUCCESS: Royal Libas Nginx configuration successfully updated and reloaded", res.stdout)

        # Verify live file was updated to candidate content
        self.assertEqual(self.live_file.read_text(encoding="utf-8"), candidate_content)

        # Verify exact backup file was created and matches old live content
        backup_files = [f for f in self.conf_dir.iterdir() if ".bak-" in f.name]
        self.assertEqual(len(backup_files), 1, "Exactly one backup file should be created")
        exact_backup = backup_files[0]
        self.assertTrue(re.match(r"^royal-libas-domain\.conf\.bak-\d{14}$", exact_backup.name))
        self.assertEqual(exact_backup.read_text(encoding="utf-8"), original_live_content)

        # Verify exact backup path was printed in output (no wildcards)
        self.assertIn(f"Exact Rollback Target:  {str(exact_backup).replace(os.sep, '/')}", res.stdout)

    def test_04_failed_live_reload_triggers_rollback_to_exact_backup(self):
        """When service reload fails post-replacement, restores strictly from exact recorded backup."""
        original_live_content = self.live_file.read_text(encoding="utf-8")

        # Simulate systemctl reload failure
        res = self._run_installer(env_overrides={"MOCK_SYSTEMCTL_FAIL": "1"})
        self.assertEqual(res.returncode, 1)
        self.assertIn("systemctl reload nginx' failed", res.stderr)
        self.assertIn("Restoring strictly from exact recorded backup", res.stderr)

        # Verify live file was rolled back to original content
        self.assertEqual(self.live_file.read_text(encoding="utf-8"), original_live_content)

    def test_05_missing_candidate_fails_closed(self):
        """When candidate file does not exist, installer aborts immediately with exit code 1."""
        self.candidate_file.unlink()

        res = self._run_installer()
        self.assertEqual(res.returncode, 1)
        self.assertIn("Candidate configuration", res.stderr)
        self.assertIn("missing or empty", res.stderr)


if __name__ == "__main__":
    unittest.main()
