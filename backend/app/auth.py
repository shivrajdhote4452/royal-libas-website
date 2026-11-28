from datetime import datetime, timedelta, timezone
from typing import Optional, List, Callable
import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.config import JWT_SECRET, JWT_ALGORITHM, ACCESS_TOKEN_EXPIRE_MINUTES
from app.database import get_db
from app.models import Admin

security = HTTPBearer(auto_error=False)


MIN_ADMIN_PASSWORD_LENGTH = 15
MAX_BCRYPT_PASSWORD_BYTES = 72

# Offline blocklist of common or easily guessable passwords and known test placeholders
OFFLINE_COMMON_PASSWORDS_BLOCKLIST = frozenset({
    "123456789012345",
    "1234567890123456",
    "password1234567",
    "password12345678",
    "administrator123",
    "adminpassword123",
    "admin12345678901",
    "royallibasadmin2026",
    "royallibas1234567",
    "royallibas2026admin",
    "changeme12345678",
    "correct horse battery staple",
    "correcthorsebatterystaple",
    "qwertyuiopasdfg",
    "letmein12345678",
    "welcome12345678",
    "admin@royallibas",
    "admin@royallibas.com",
})


def validate_admin_password(password: str) -> str:
    """Validate that a newly created or updated admin/staff password adheres to policy.
    
    Invariants:
    1. Single-factor security: Minimum 15 characters (passphrases with spaces supported).
    2. Composition-neutral: Does NOT impose arbitrary uppercase/lowercase/number/symbol rules.
    3. Bcrypt safety: Rejects passwords whose UTF-8 byte length exceeds 72 bytes before hashing,
       preventing silent truncation or hashing library exceptions.
    4. Offline blocklist: Rejects a small offline blocklist of common/default passwords without external network calls.
    5. Non-empty & printable: Rejects empty, whitespace-only, or unprintable strings.
    
    Raises:
        ValueError: If password violates any security constraint.
    Returns:
        The validated password string unchanged.
    """
    if not isinstance(password, str):
        raise ValueError("Password must be a valid string.")

    if not password or not password.strip():
        raise ValueError("Password cannot be empty or whitespace-only.")

    if len(password) < MIN_ADMIN_PASSWORD_LENGTH:
        raise ValueError(
            f"Password must be at least {MIN_ADMIN_PASSWORD_LENGTH} characters long. "
            "Passphrases with spaces and password-manager generated passwords are supported."
        )

    byte_len = len(password.encode("utf-8"))
    if byte_len > MAX_BCRYPT_PASSWORD_BYTES:
        raise ValueError(
            f"Password exceeds the {MAX_BCRYPT_PASSWORD_BYTES}-byte limit for bcrypt hashing (current: {byte_len} bytes). "
            "Please choose a shorter passphrase."
        )

    if not password.isprintable():
        raise ValueError("Password contains invalid unprintable characters.")

    normalized = password.strip().lower()
    if normalized in OFFLINE_COMMON_PASSWORDS_BLOCKLIST:
        raise ValueError("This password is too common or easily guessable. Please choose a more unique passphrase.")

    # Prevent trivial repeated single-character strings (e.g. 'aaaaaaaaaaaaaaa')
    if len(set(password)) < 4:
        raise ValueError("Password is too repetitive. Please choose a more varied passphrase.")

    return password


def hash_password(password: str) -> str:
    """Hash a plaintext password using bcrypt.
    
    Rejects values exceeding bcrypt's 72-byte limit to prevent silent truncation.
    """
    if len(password.encode("utf-8")) > MAX_BCRYPT_PASSWORD_BYTES:
        raise ValueError(
            f"Password exceeds maximum bcrypt limit of {MAX_BCRYPT_PASSWORD_BYTES} bytes."
        )
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plaintext password against a bcrypt hash."""
    try:
        return bcrypt.checkpw(
            plain_password.encode("utf-8"),
            hashed_password.encode("utf-8"),
        )
    except Exception:
        return False


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    """Create a signed JWT access token for an authenticated admin."""
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, JWT_SECRET, algorithm=JWT_ALGORITHM)
    return encoded_jwt


def get_current_admin(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
    db: Session = Depends(get_db),
) -> Admin:
    """FastAPI dependency to validate JWT bearer token and return current Admin."""
    if not credentials or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = credentials.credentials
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        admin_id: Optional[int] = payload.get("sub")
        if admin_id is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token payload",
                headers={"WWW-Authenticate": "Bearer"},
            )
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has expired. Please log in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except jwt.PyJWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        admin_int_id = int(admin_id)
        admin = db.query(Admin).filter(Admin.id == admin_int_id).first()
    except (ValueError, TypeError):
        admin = db.query(Admin).filter(Admin.email == str(admin_id)).first()

    if not admin:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Admin account not found",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not admin.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin account is inactive. Please contact store owner.",
        )

    return admin


def get_current_admin_optional(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
    db: Session = Depends(get_db),
) -> Optional[Admin]:
    """Optional admin dependency: returns Admin if valid bearer token is provided, otherwise None."""
    if not credentials or not credentials.credentials:
        return None

    token = credentials.credentials
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        sub = payload.get("sub")
        if sub is None:
            return None
        admin_id = int(sub)
        admin = db.query(Admin).filter(Admin.id == admin_id).first()
        if admin and admin.is_active:
            return admin
        return None
    except Exception:
        return None


def require_roles(*allowed_roles: str) -> Callable:
    """Dependency factory to enforce role-based access control (RBAC).
    
    Roles:
      - OWNER: Full unrestricted access
      - STORE_MANAGER: Products, inventory, orders, customer service
      - FULFILLMENT_STAFF: Packing, shipping, order tracking
    """
    def role_checker(admin: Admin = Depends(get_current_admin)) -> Admin:
        admin_role = (admin.role or "OWNER").upper().strip()
        # OWNER always has full permissions
        if admin_role == "OWNER":
            return admin

        clean_allowed = [r.upper().strip() for r in allowed_roles]
        if admin_role not in clean_allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access denied. Requires one of roles: {', '.join(allowed_roles)}",
            )
        return admin

    return role_checker
