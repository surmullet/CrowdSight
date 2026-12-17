"""Cryptographic authentication, password hashing, and JWT utilities."""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any

import jwt
from sqlalchemy import select
from sqlalchemy.orm import Session

from crowdsight.service.storage.models import UserRecord

# JWT Secret & Algorithm
#
# A committed fallback secret would let anyone with repository access mint
# valid admin tokens for any deployment that forgot to set the variable, so
# there is no production default. Development gets a clearly-labelled
# ephemeral key instead; set CROWDSIGHT_JWT_SECRET for anything else.
JWT_ALGORITHM = "HS256"
DEFAULT_TOKEN_EXPIRE_HOURS = 24
MIN_SECRET_BYTES = 32  # RFC 7518 section 3.2 for HS256
MIN_PBKDF2_ITERATIONS = 100_000  # matches get_password_hash

_DEV_SECRET = "insecure-development-only-do-not-deploy-" + "0" * 24


def _load_jwt_secret() -> str:
    secret = os.environ.get("CROWDSIGHT_JWT_SECRET", "").strip()
    environment = os.environ.get("CROWDSIGHT_ENVIRONMENT", "development").strip().lower()

    if secret:
        if len(secret.encode("utf-8")) < MIN_SECRET_BYTES:
            raise RuntimeError(
                "CROWDSIGHT_JWT_SECRET must be at least "
                f"{MIN_SECRET_BYTES} bytes for HS256; got {len(secret.encode('utf-8'))}."
            )
        return secret

    if environment in ("production", "staging"):
        raise RuntimeError(
            "CROWDSIGHT_JWT_SECRET is required when "
            f"CROWDSIGHT_ENVIRONMENT={environment!r}. Refusing to start with a "
            "default signing key."
        )

    return _DEV_SECRET


JWT_SECRET_KEY = _load_jwt_secret()


class UserRole(str, Enum):
    """User roles for Role-Based Access Control (RBAC)."""
    ADMIN = "ADMIN"
    OPERATOR = "OPERATOR"
    VIEWER = "VIEWER"


def get_password_hash(password: str) -> str:
    """Hash password using PBKDF2-HMAC-SHA256 with 100,000 iterations and 16-byte salt."""
    salt = secrets.token_bytes(16)
    iterations = 100_000
    derived = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2:sha256:{iterations}${salt.hex()}${derived.hex()}"


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify password against pbkdf2 hash in constant time."""
    try:
        parts = hashed_password.split("$")
        if len(parts) != 3:
            return False
        header, salt_hex, hash_hex = parts
        prefix, algo, iters_str = header.split(":")
        # Pin both the digest and a minimum work factor. Taking either from the
        # stored row would let a tampered record downgrade verification to
        # md5/sha1 or to a single iteration.
        if prefix != "pbkdf2" or algo != "sha256":
            return False
        iterations = int(iters_str)
        if iterations < MIN_PBKDF2_ITERATIONS:
            return False
        salt = bytes.fromhex(salt_hex)
        expected_hash = bytes.fromhex(hash_hex)
        candidate_hash = hashlib.pbkdf2_hmac(algo, plain_password.encode("utf-8"), salt, iterations)
        return hmac.compare_digest(candidate_hash, expected_hash)
    except Exception:
        return False


def create_access_token(data: dict[str, Any], expires_delta: timedelta | None = None) -> str:
    """Create signed JWT access token."""
    to_encode = data.copy()
    now = datetime.now(timezone.utc)
    if expires_delta:
        expire = now + expires_delta
    else:
        expire = now + timedelta(hours=DEFAULT_TOKEN_EXPIRE_HOURS)
    to_encode.update({"exp": expire, "iat": now})
    return jwt.encode(to_encode, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> dict[str, Any]:
    """Decode and validate signed JWT access token."""
    return jwt.decode(token, JWT_SECRET_KEY, algorithms=[JWT_ALGORITHM])


MIN_ADMIN_PASSWORD_CHARS = 12


def seed_default_users_if_empty(session: Session) -> None:
    """Seed initial users when the users table is empty.

    Development: the three documented demo accounts (admin/operator/viewer),
    whose passwords are printed in the README.

    Production/staging: those public passwords are never created. A single
    ADMIN is created only if CROWDSIGHT_ADMIN_PASSWORD is set (at least 12
    characters); otherwise no accounts are seeded. Existing users are never
    modified.
    """
    existing_count = session.scalar(select(UserRecord.id).limit(1))
    if existing_count is not None:
        return

    environment = os.environ.get("CROWDSIGHT_ENVIRONMENT", "development").strip().lower()
    if environment in ("production", "staging"):
        admin_password = os.environ.get("CROWDSIGHT_ADMIN_PASSWORD", "")
        if not admin_password:
            return
        if len(admin_password) < MIN_ADMIN_PASSWORD_CHARS:
            raise RuntimeError(
                f"CROWDSIGHT_ADMIN_PASSWORD must be at least {MIN_ADMIN_PASSWORD_CHARS} characters."
            )
        session.add(
            UserRecord(
                username="admin",
                email="admin@crowdsight.local",
                hashed_password=get_password_hash(admin_password),
                role=UserRole.ADMIN.value,
                full_name="Administrator",
                is_active=True,
            )
        )
        session.commit()
        return

    defaults = [
        {
            "username": "admin",
            "email": "admin@crowdsight.ai",
            "password": "admin123",
            "role": UserRole.ADMIN.value,
            "full_name": "Quản Trị Viên (Admin)",
        },
        {
            "username": "operator",
            "email": "operator@crowdsight.ai",
            "password": "operator123",
            "role": UserRole.OPERATOR.value,
            "full_name": "Giám Sát Viên (Operator)",
        },
        {
            "username": "viewer",
            "email": "viewer@crowdsight.ai",
            "password": "viewer123",
            "role": UserRole.VIEWER.value,
            "full_name": "Khách Xem (Viewer)",
        },
    ]

    for item in defaults:
        user = UserRecord(
            username=item["username"],
            email=item["email"],
            hashed_password=get_password_hash(item["password"]),
            role=item["role"],
            full_name=item["full_name"],
            is_active=True,
        )
        session.add(user)
    session.commit()
