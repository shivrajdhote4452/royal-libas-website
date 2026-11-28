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
from app.models import Admin, ActivityLog, Order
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

    @classmethod
    def setUpClass(cls):
        Base.metadata.create_all(bind=engine)
        cls.client = TestClient(app, base_url="http://127.0.0.1:8000")
        db = SessionLocal()
        try:
            cls.legacy_pwd = "legacy8!"  # 8 characters, created before 15-char policy
            cls.legacy_admin = Admin(
                email="legacy_login_test@royallibas.com",
                name="Legacy Admin",
                role="STORE_MANAGER",
                password_hash=hash_password(cls.legacy_pwd),
                is_active=True,
            )
            db.add(cls.legacy_admin)
            db.commit()
            db.refresh(cls.legacy_admin)
        finally:
            db.close()

    @classmethod
    def tearDownClass(cls):
        db = SessionLocal()
        try:
            db.query(Admin).filter(Admin.email == "legacy_login_test@royallibas.com").delete(synchronize_session=False)
            db.commit()
        finally:
            db.close()

    def test_existing_short_password_verifies_cleanly(self):
        """Existing password hashes (e.g. 8 chars) must continue to verify without error."""
        legacy_pwd = "pass1234"  # 8 characters, from before policy
        legacy_hash = hash_password(legacy_pwd)

        # verify_password must succeed
        self.assertTrue(verify_password(legacy_pwd, legacy_hash))
        self.assertFalse(verify_password("wrongpassword", legacy_hash))

    def test_legacy_short_password_api_login_succeeds(self):
        """Existing accounts with pre-policy passwords authenticate successfully via POST /admin/login."""
        res = self.client.post(
            "/admin/login",
            json={
                "email": "legacy_login_test@royallibas.com",
                "password": self.legacy_pwd,
            },
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertIn("access_token", data)
        self.assertEqual(data.get("token_type"), "bearer")

    def test_legacy_login_wrong_password_rejected(self):
        """POST /admin/login with incorrect credentials returns generic 401 without credential disclosure."""
        res = self.client.post(
            "/admin/login",
            json={
                "email": "legacy_login_test@royallibas.com",
                "password": "WrongPassword123!",
            },
        )
        self.assertEqual(res.status_code, 401)
        self.assertEqual(res.json().get("detail"), "Invalid email or password")


class TestAdminStaffCreationApiPolicy(unittest.TestCase):
    """API integration tests for POST /admin/staff password validation and DB mutation invariants."""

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
                    "unmutated_test@royallibas.com",
                ])
            ).delete(synchronize_session=False)
            db.commit()
        finally:
            db.close()

    def test_owner_create_staff_short_password_rejected(self):
        """Creating staff with < 15 chars must return 400 Bad Request with policy message and NO DB mutation."""
        email = "short_pwd_staff@royallibas.com"
        res = self.client.post(
            "/admin/staff",
            json={
                "email": email,
                "name": "Short Pwd",
                "role": "STORE_MANAGER",
                "password": "Short123!",  # 9 chars
            },
            headers=self.owner_headers,
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn("at least 15 characters", res.json()["detail"])

        # Invariant: Rejection must happen before database mutation
        db = SessionLocal()
        try:
            record = db.query(Admin).filter(Admin.email == email).first()
            self.assertIsNone(record, "Database record must NOT be created when password policy fails.")
        finally:
            db.close()

    def test_owner_create_staff_common_password_rejected(self):
        """Creating staff with a common blocklist password must return 400 Bad Request and NO DB mutation."""
        email = "common_pwd_staff@royallibas.com"
        res = self.client.post(
            "/admin/staff",
            json={
                "email": email,
                "name": "Common Pwd",
                "role": "STORE_MANAGER",
                "password": "password12345678",  # 16 chars, but in blocklist
            },
            headers=self.owner_headers,
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn("too common or easily guessable", res.json()["detail"])

        # Invariant: Rejection must happen before database mutation
        db = SessionLocal()
        try:
            record = db.query(Admin).filter(Admin.email == email).first()
            self.assertIsNone(record, "Database record must NOT be created when password policy fails.")
        finally:
            db.close()

    def test_owner_create_staff_oversized_password_rejected(self):
        """Creating staff with > 72 bytes must return 400 Bad Request and NO DB mutation."""
        email = "long_pwd_staff@royallibas.com"
        res = self.client.post(
            "/admin/staff",
            json={
                "email": email,
                "name": "Long Pwd",
                "role": "STORE_MANAGER",
                "password": "A" * 75,  # 75 bytes
            },
            headers=self.owner_headers,
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn("exceeds the 72-byte limit", res.json()["detail"])

        # Invariant: Rejection must happen before database mutation
        db = SessionLocal()
        try:
            record = db.query(Admin).filter(Admin.email == email).first()
            self.assertIsNone(record, "Database record must NOT be created when password policy fails.")
        finally:
            db.close()

    def test_policy_rejection_prevents_db_mutation_and_activity_log(self):
        """Explicit assertion that failed password policy halts before DB insert and before ActivityLog generation."""
        email = "unmutated_test@royallibas.com"
        res = self.client.post(
            "/admin/staff",
            json={
                "email": email,
                "name": "Unmutated Test",
                "role": "STORE_MANAGER",
                "password": "123456789012345",  # 15 chars, but in common blocklist
            },
            headers=self.owner_headers,
        )
        self.assertEqual(res.status_code, 400)

        db = SessionLocal()
        try:
            # 1. Admin record must not exist
            admin_record = db.query(Admin).filter(Admin.email == email).first()
            self.assertIsNone(admin_record)

            # 2. Activity log must not have a STAFF_CREATED entry for this candidate
            log_entry = (
                db.query(ActivityLog)
                .filter(
                    ActivityLog.action == "STAFF_CREATED",
                    ActivityLog.details.like(f"%{email}%"),
                )
                .first()
            )
            self.assertIsNone(log_entry)
        finally:
            db.close()

    def test_owner_create_staff_valid_passphrase_succeeds(self):
        """Creating staff with a valid 15+ char passphrase succeeds with 201 Created and verifies cleanly."""
        email = "valid_staff_member@royallibas.com"
        valid_passphrase = "autumn rose cashmere silk boutique"
        res = self.client.post(
            "/admin/staff",
            json={
                "email": email,
                "name": "Valid Staff",
                "role": "STORE_MANAGER",
                "password": valid_passphrase,
            },
            headers=self.owner_headers,
        )
        self.assertEqual(res.status_code, 201)
        data = res.json()
        self.assertEqual(data["email"], email)
        self.assertEqual(data["role"], "STORE_MANAGER")

        # Verify DB row and hash verification
        db = SessionLocal()
        try:
            record = db.query(Admin).filter(Admin.email == email).first()
            self.assertIsNotNone(record)
            self.assertTrue(verify_password(valid_passphrase, record.password_hash))
            self.assertFalse(verify_password("wrong_password_attempt!", record.password_hash))
        finally:
            db.close()


class TestAdminStaffPatchAndAbsentResetFlows(unittest.TestCase):
    """Verifies that PATCH /admin/staff/{id} does NOT alter password hashes, and absent reset flows return 404."""

    @classmethod
    def setUpClass(cls):
        Base.metadata.create_all(bind=engine)
        cls.client = TestClient(app, base_url="http://127.0.0.1:8000")
        db = SessionLocal()
        try:
            cls.owner = Admin(
                email="owner_patch_test@royallibas.com",
                name="Patch Test Owner",
                role="OWNER",
                password_hash=hash_password("OwnerPassword123!"),
                is_active=True,
            )
            cls.target_staff = Admin(
                email="staff_patch_target@royallibas.com",
                name="Initial Staff Name",
                role="STORE_MANAGER",
                password_hash=hash_password("InitialValidPass123!"),
                is_active=True,
            )
            db.add_all([cls.owner, cls.target_staff])
            db.commit()
            db.refresh(cls.owner)
            db.refresh(cls.target_staff)
            cls.owner_id = cls.owner.id
            cls.target_id = cls.target_staff.id
            cls.initial_password_hash = cls.target_staff.password_hash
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
                    "owner_patch_test@royallibas.com",
                    "staff_patch_target@royallibas.com",
                ])
            ).delete(synchronize_session=False)
            db.commit()
        finally:
            db.close()

    def test_patch_staff_does_not_mutate_password_hash(self):
        """PATCH /admin/staff/{id} updates role/name/active status only; ignores extra password field."""
        res = self.client.patch(
            f"/admin/staff/{self.target_id}",
            json={
                "name": "Renamed Staff Member",
                "role": "FULFILLMENT_STAFF",
                "password": "AttemptedNewPassword123!",  # Extra field sent to update endpoint
            },
            headers=self.owner_headers,
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["name"], "Renamed Staff Member")
        self.assertEqual(data["role"], "FULFILLMENT_STAFF")

        # Crucial security invariant: password_hash in DB must remain completely unchanged
        db = SessionLocal()
        try:
            refreshed = db.query(Admin).filter(Admin.id == self.target_id).first()
            self.assertIsNotNone(refreshed)
            self.assertEqual(refreshed.password_hash, self.initial_password_hash)
            # Original password still verifies
            self.assertTrue(verify_password("InitialValidPass123!", refreshed.password_hash))
            # Attempted replacement password does not verify
            self.assertFalse(verify_password("AttemptedNewPassword123!", refreshed.password_hash))
        finally:
            db.close()

    def test_absent_password_reset_routes_return_404(self):
        """Verifies that no unvalidated or unauthenticated password reset routes exist in the backend."""
        endpoints_to_test = [
            ("/admin/reset-password", {"email": "staff_patch_target@royallibas.com"}),
            ("/admin/change-password", {"old": "foo", "new": "bar"}),
            ("/admin/forgot-password", {"email": "staff_patch_target@royallibas.com"}),
            ("/admin/staff/reset-password", {"id": self.target_id}),
        ]
        for route, payload in endpoints_to_test:
            res = self.client.post(route, json=payload, headers=self.owner_headers)
            self.assertIn(
                res.status_code,
                [404, 405],
                f"Route {route} should return 404 or 405 as password reset flows are absent.",
            )


class TestUnrelatedCustomerAuthUnaffected(unittest.TestCase):
    """Verifies that customer auth (guest checkout + phone order tracking) is unaffected by admin password policy."""

    @classmethod
    def setUpClass(cls):
        Base.metadata.create_all(bind=engine)
        cls.client = TestClient(app, base_url="http://127.0.0.1:8000")
        db = SessionLocal()
        try:
            cls.test_order = Order(
                order_code="RL-TRACK-TEST-2026",
                customer_name="Test Customer",
                phone="9876543210",
                status="CONFIRMED",
                payment_method="PREPAID",
                payment_status="PAID",
                subtotal=2499.00,
                shipping_charge=0.00,
                discount=0.00,
                total=2499.00,
            )
            db.add(cls.test_order)
            db.commit()
            db.refresh(cls.test_order)
        finally:
            db.close()

    @classmethod
    def tearDownClass(cls):
        db = SessionLocal()
        try:
            db.query(Order).filter(Order.order_code == "RL-TRACK-TEST-2026").delete(synchronize_session=False)
            db.commit()
        finally:
            db.close()

    def test_customer_order_tracking_unaffected(self):
        """Customer order tracking operates via order_code + phone lookup without password interference."""
        # 1. Matching phone number succeeds with 200 OK
        res = self.client.get(
            "/orders/track",
            params={
                "order_code": "RL-TRACK-TEST-2026",
                "phone": "9876543210",
            },
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["order_code"], "RL-TRACK-TEST-2026")
        self.assertEqual(data["status"], "CONFIRMED")

        # 2. Non-matching phone number returns 404 without password or admin policy errors
        res_fail = self.client.get(
            "/orders/track",
            params={
                "order_code": "RL-TRACK-TEST-2026",
                "phone": "9111111111",
            },
        )
        self.assertEqual(res_fail.status_code, 404)



if __name__ == "__main__":
    unittest.main()
