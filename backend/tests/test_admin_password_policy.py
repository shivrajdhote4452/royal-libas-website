"""Automated Verification Suite for Royal Libas Admin Password Policy.

Requirements Tested:
1. Minimum 15-character length enforced on new/changed passwords.
2. Composition-neutral: Passphrases with spaces and password-manager strings accepted.
3. Bcrypt safety: Passwords exceeding 72 bytes are rejected clearly before hashing
   (never silently truncated).
4. Offline blocklist: Common/default passwords rejected without external network calls.
5. Repetitive / simple patterns rejected.
6. Empty, whitespace-only, and unprintable strings rejected.
7. Existing accounts & login compatibility: Existing shorter passwords continue to log in
   without forced resets or authentication breakage.
8. API staff creation endpoint (/api/admin/staff) enforces the policy for authorized owners.
"""

import atexit
import os
import shutil
import sys
import tempfile
import unittest

backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

TEMP_TEST_DIR = tempfile.mkdtemp(prefix="rl_pwd_test_isolated_")
TEMP_TEST_DB_PATH = os.path.join(TEMP_TEST_DIR, "isolated_test_pwd.db")
os.environ["DATABASE_URL"] = f"sqlite:///{TEMP_TEST_DB_PATH.replace(os.sep, '/')}"
os.environ["JWT_SECRET"] = "pwd-test-isolated-jwt-secret-royal-libas-32bytes!"

def _cleanup_test_dir():
    if os.path.exists(TEMP_TEST_DIR):
        shutil.rmtree(TEMP_TEST_DIR, ignore_errors=True)

atexit.register(_cleanup_test_dir)

from fastapi.testclient import TestClient
from app.database import Base, SessionLocal, engine
from app.main import app
from app.models import Admin
from app.auth import (
    validate_admin_password,
    hash_password,
    verify_password,
    create_access_token,
    MIN_ADMIN_PASSWORD_LENGTH,
    MAX_BCRYPT_PASSWORD_BYTES,
    OFFLINE_COMMON_PASSWORDS_BLOCKLIST,
)


class TestAdminPasswordPolicyIsolated(unittest.TestCase):
    """Unit tests for validate_admin_password logic."""

    def test_minimum_15_characters_boundary(self):
        """Passwords under 15 characters must fail; 15 and above must pass."""
        # 14 characters -> reject
        with self.assertRaises(ValueError) as ctx:
            validate_admin_password("FourteenChars!")
        self.assertIn("at least 15 characters", str(ctx.exception))

        # 15 characters -> accept
        valid_15 = "FifteenChars12!"
        self.assertEqual(len(valid_15), 15)
        self.assertEqual(validate_admin_password(valid_15), valid_15)

        # 16 characters -> accept
        valid_16 = "SixteenChars123!"
        self.assertEqual(len(valid_16), 16)
        self.assertEqual(validate_admin_password(valid_16), valid_16)

    def test_composition_neutrality_passphrases(self):
        """Ordinary lowercase passphrases with spaces and manager strings must be supported."""
        # Pure lowercase passphrase with spaces
        passphrase = "velvet silk boutique collection"
        self.assertEqual(validate_admin_password(passphrase), passphrase)

        # Dashed passphrase
        dashed = "emerald-sapphire-velvet-dupatta"
        self.assertEqual(validate_admin_password(dashed), dashed)

        # Complex password-manager string
        pwd_mgr = "k9#mP$2vL!xQ8*zR5^tW"
        self.assertEqual(validate_admin_password(pwd_mgr), pwd_mgr)

    def test_bcrypt_72_byte_limit_enforced_strictly(self):
        """Passwords exceeding 72 bytes must be rejected before hashing (no silent truncation)."""
        # Exactly 72 ASCII bytes -> accept
        exact_72 = "A" * 20 + "b" * 20 + "c" * 20 + "d" * 12
        self.assertEqual(len(exact_72.encode("utf-8")), 72)
        self.assertEqual(validate_admin_password(exact_72), exact_72)

        # 73 ASCII bytes -> reject
        over_73 = "A" * 20 + "b" * 20 + "c" * 20 + "d" * 13
        self.assertEqual(len(over_73.encode("utf-8")), 73)
        with self.assertRaises(ValueError) as ctx:
            validate_admin_password(over_73)
        self.assertIn("exceeds the 72-byte limit", str(ctx.exception))

        # Multi-byte UTF-8 string exceeding 72 bytes (25 3-byte unicode chars = 75 bytes)
        unicode_heavy = "₹" * 25
        self.assertEqual(len(unicode_heavy), 25)
        self.assertGreater(len(unicode_heavy.encode("utf-8")), 72)
        with self.assertRaises(ValueError) as ctx:
            validate_admin_password(unicode_heavy)
        self.assertIn("exceeds the 72-byte limit", str(ctx.exception))

        # Ensure hash_password also rejects > 72 bytes rather than silently truncating
        with self.assertRaises(ValueError) as ctx_hash:
            hash_password(over_73)
        self.assertIn("exceeds maximum bcrypt limit", str(ctx_hash.exception))

    def test_offline_common_passwords_rejected(self):
        """Offline blocklist of common/default passwords must be rejected."""
        common_candidates = [
            "123456789012345",
            "password1234567",
            "password12345678",
            "administrator123",
            "adminpassword123",
            "correct horse battery staple",
            "correcthorsebatterystaple",
            "royallibasadmin2026",
            "royallibas1234567",
            "changeme12345678",
            "qwertyuiopasdfg",
            "admin@royallibas.com",
        ]
        for pwd in common_candidates:
            with self.assertRaises(ValueError, msg=f"Candidate '{pwd}' should be rejected") as ctx:
                validate_admin_password(pwd)
            self.assertIn("too common or easily guessable", str(ctx.exception))

        # Case-insensitivity check
        with self.assertRaises(ValueError):
            validate_admin_password("Password12345678")

    def test_repetitive_passwords_rejected(self):
        """Trivially repetitive strings must be rejected."""
        with self.assertRaises(ValueError) as ctx:
            validate_admin_password("aaaaaaaaaaaaaaaa")
        self.assertIn("too repetitive", str(ctx.exception))

        with self.assertRaises(ValueError) as ctx:
            validate_admin_password("abababababababa")
        self.assertIn("too repetitive", str(ctx.exception))

    def test_empty_whitespace_and_unprintable_rejected(self):
        """Empty, whitespace-only, and unprintable characters must be rejected."""
        with self.assertRaises(ValueError) as ctx:
            validate_admin_password("")
        self.assertIn("cannot be empty", str(ctx.exception))

        with self.assertRaises(ValueError) as ctx:
            validate_admin_password("   " * 8)
        self.assertIn("cannot be empty", str(ctx.exception))

        # Unprintable null-byte or escape character
        with self.assertRaises(ValueError) as ctx:
            validate_admin_password("ValidLengthPass\x00word!")
        self.assertIn("unprintable", str(ctx.exception))


class TestAdminPasswordExistingLoginCompatibility(unittest.TestCase):
    """Verifies that existing accounts with legacy/short passwords can still authenticate."""

    def test_existing_short_password_verifies_cleanly(self):
        """Existing password hashes (e.g. 8 chars) must continue to verify without error."""
        legacy_pwd = "pass1234"  # 8 characters, from before policy
        legacy_hash = hash_password(legacy_pwd)

        # verify_password must succeed
        self.assertTrue(verify_password(legacy_pwd, legacy_hash))
        self.assertFalse(verify_password("wrongpassword", legacy_hash))


class TestAdminStaffCreationApiPolicy(unittest.TestCase):
    """API integration tests for POST /admin/staff password validation."""

    @classmethod
    def setUpClass(cls):
        Base.metadata.create_all(bind=engine)
        cls.client = TestClient(app, base_url="http://127.0.0.1:8000")
        db = SessionLocal()
        try:
            cls.owner = Admin(
                email="owner_policy_test@royallibas.com",
                name="Policy Owner",
                role="OWNER",
                password_hash=hash_password("OwnerPassword123!"),
                is_active=True,
            )
            db.add(cls.owner)
            db.commit()
            db.refresh(cls.owner)
            cls.owner_id = cls.owner.id
        finally:
            db.close()

        cls.owner_token = create_access_token(
            data={"sub": str(cls.owner_id), "email": cls.owner.email, "role": "OWNER"}
        )
        cls.owner_headers = {"Authorization": f"Bearer {cls.owner_token}"}

    @classmethod
    def tearDownClass(cls):
        db = SessionLocal()
        try:
            db.query(Admin).filter(
                Admin.email.in_([
                    "owner_policy_test@royallibas.com",
                    "valid_staff_member@royallibas.com",
                    "short_pwd_staff@royallibas.com",
                    "common_pwd_staff@royallibas.com",
                    "long_pwd_staff@royallibas.com",
                ])
            ).delete(synchronize_session=False)
            db.commit()
        finally:
            db.close()

    def test_owner_create_staff_short_password_rejected(self):
        """Creating staff with < 15 chars must return 400 Bad Request with policy message."""
        res = self.client.post(
            "/admin/staff",
            json={
                "email": "short_pwd_staff@royallibas.com",
                "name": "Short Pwd",
                "role": "STORE_MANAGER",
                "password": "Short123!",  # 9 chars
            },
            headers=self.owner_headers,
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn("at least 15 characters", res.json()["detail"])

    def test_owner_create_staff_common_password_rejected(self):
        """Creating staff with a common blocklist password must return 400 Bad Request."""
        res = self.client.post(
            "/admin/staff",
            json={
                "email": "common_pwd_staff@royallibas.com",
                "name": "Common Pwd",
                "role": "STORE_MANAGER",
                "password": "password12345678",  # 16 chars, but in blocklist
            },
            headers=self.owner_headers,
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn("too common or easily guessable", res.json()["detail"])

    def test_owner_create_staff_oversized_password_rejected(self):
        """Creating staff with > 72 bytes must return 400 Bad Request."""
        res = self.client.post(
            "/admin/staff",
            json={
                "email": "long_pwd_staff@royallibas.com",
                "name": "Long Pwd",
                "role": "STORE_MANAGER",
                "password": "A" * 75,  # 75 bytes
            },
            headers=self.owner_headers,
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn("exceeds the 72-byte limit", res.json()["detail"])

    def test_owner_create_staff_valid_passphrase_succeeds(self):
        """Creating staff with a valid 15+ char passphrase succeeds with 201 Created."""
        valid_passphrase = "autumn rose cashmere silk boutique"
        res = self.client.post(
            "/admin/staff",
            json={
                "email": "valid_staff_member@royallibas.com",
                "name": "Valid Staff",
                "role": "STORE_MANAGER",
                "password": valid_passphrase,
            },
            headers=self.owner_headers,
        )
        self.assertEqual(res.status_code, 201)
        data = res.json()
        self.assertEqual(data["email"], "valid_staff_member@royallibas.com")
        self.assertEqual(data["role"], "STORE_MANAGER")


if __name__ == "__main__":
    unittest.main()
