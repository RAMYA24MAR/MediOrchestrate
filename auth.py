"""
MediOrchestrate — Backend Authentication & Role-Based Access Control (RBAC)

Uses Python standard library cryptography only (PBKDF2-HMAC-SHA256 with per-user
random salt, SHA-256 hashed opaque session tokens stored in PostgreSQL).
No external auth libraries, no hardcoded secrets in API responses, no fake
UI-only access checks.
"""

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import os
import secrets
from typing import Iterable, Optional

from fastapi import Depends, HTTPException, Header, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from database import get_db


PBKDF2_ITERATIONS = 210_000
SESSION_TTL_HOURS = int(os.getenv("SESSION_TTL_HOURS", "12"))

VALID_ROLES = ("admin", "clinician", "coordinator", "staff")


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        PBKDF2_ITERATIONS,
    )
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        scheme, iterations_str, salt_hex, digest_hex = stored_hash.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        iterations = int(iterations_str)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
    except (ValueError, TypeError):
        return False

    actual = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        iterations,
    )
    return hmac.compare_digest(actual, expected)


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def ensure_auth_tables(db: Session) -> None:
    """Create additive auth tables if they do not yet exist."""
    db.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id       SERIAL PRIMARY KEY,
                username      VARCHAR(80) NOT NULL UNIQUE,
                full_name     VARCHAR(150) NOT NULL,
                role          VARCHAR(30) NOT NULL
                                CHECK (role IN ('admin', 'clinician', 'coordinator', 'staff')),
                password_hash TEXT NOT NULL,
                is_active     BOOLEAN NOT NULL DEFAULT TRUE,
                created_at    TIMESTAMP NOT NULL DEFAULT now()
            );
            """
        )
    )
    db.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS user_sessions (
                token_hash  VARCHAR(64) PRIMARY KEY,
                user_id     INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
                created_at  TIMESTAMP NOT NULL DEFAULT now(),
                expires_at  TIMESTAMP NOT NULL
            );
            """
        )
    )
    db.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_user_sessions_expires_at
                ON user_sessions (expires_at);
            """
        )
    )
    db.commit()


def create_user_if_missing(
    db: Session,
    username: str,
    full_name: str,
    role: str,
    password: str,
) -> bool:
    if role not in VALID_ROLES:
        raise ValueError(f"Invalid role: {role}")

    existing = db.execute(
        text("SELECT user_id FROM users WHERE username = :username"),
        {"username": username},
    ).first()

    if existing is not None:
        return False

    db.execute(
        text(
            """
            INSERT INTO users (username, full_name, role, password_hash, is_active)
            VALUES (:username, :full_name, :role, :password_hash, TRUE)
            """
        ),
        {
            "username": username,
            "full_name": full_name,
            "role": role,
            "password_hash": hash_password(password),
        },
    )
    db.commit()
    return True


MIN_PASSWORD_LENGTH = 12


def _validate_configured_password(env_name: str, password: Optional[str]) -> str:
    if not password or not password.strip():
        raise RuntimeError(
            f"Required environment variable '{env_name}' is not set. "
            "Configure it in your local .env file before seeding user accounts."
        )
    value = password.strip()
    if len(value) < MIN_PASSWORD_LENGTH:
        raise RuntimeError(
            f"Environment variable '{env_name}' must be at least "
            f"{MIN_PASSWORD_LENGTH} characters long."
        )
    weak_markers = ("changeme", "password", "admin123", "123456", "default")
    if (
        value.lower() in weak_markers
        or "changeme" in value.lower()
        or value.lower().startswith("replace_with_")
    ):
        raise RuntimeError(
            f"Environment variable '{env_name}' appears to be a placeholder or weak password. "
            "Set a strong unique password in your local .env file."
        )
    return value


def seed_default_users(db: Session) -> dict:
    """
    Create auth tables if missing and seed initial staff accounts using
    passwords explicitly configured via environment variables:
      - ADMIN_PASSWORD
      - CLINICIAN_PASSWORD
      - COORDINATOR_PASSWORD

    No hardcoded or default fallback passwords are permitted.
    Returns a summary containing usernames, roles, and created/skipped counts
    (never passwords or hashes).
    """
    ensure_auth_tables(db)

    seed_specs = [
        (
            os.getenv("ADMIN_USERNAME", "admin").strip(),
            "Dr. System Administrator",
            "admin",
            _validate_configured_password("ADMIN_PASSWORD", os.getenv("ADMIN_PASSWORD")),
        ),
        (
            os.getenv("CLINICIAN_USERNAME", "clinician").strip(),
            "Dr. Ananya Rao",
            "clinician",
            _validate_configured_password("CLINICIAN_PASSWORD", os.getenv("CLINICIAN_PASSWORD")),
        ),
        (
            os.getenv("COORDINATOR_USERNAME", "coordinator").strip(),
            "Care Coordinator Desk",
            "coordinator",
            _validate_configured_password("COORDINATOR_PASSWORD", os.getenv("COORDINATOR_PASSWORD")),
        ),
    ]

    created = []
    skipped = []
    for username, full_name, role, password in seed_specs:
        if create_user_if_missing(db, username, full_name, role, password):
            created.append({"username": username, "role": role})
        else:
            skipped.append({"username": username, "role": role})

    return {"created": created, "skipped": skipped}


def authenticate_user(db: Session, username: str, password: str) -> Optional[dict]:
    if not username or not password:
        return None

    row = db.execute(
        text(
            """
            SELECT user_id, username, full_name, role, password_hash, is_active
            FROM users
            WHERE LOWER(username) = LOWER(:username)
            """
        ),
        {"username": username.strip()},
    ).mappings().first()

    if not row or not row["is_active"]:
        return None

    if not verify_password(password, row["password_hash"]):
        return None

    return {
        "user_id": row["user_id"],
        "username": row["username"],
        "full_name": row["full_name"],
        "role": row["role"],
    }


def create_session(db: Session, user_id: int) -> dict:
    raw_token = secrets.token_urlsafe(32)
    token_hash = hash_token(raw_token)
    expires_at = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=SESSION_TTL_HOURS)

    try:
        # Opportunistically clean expired sessions
        db.execute(text("DELETE FROM user_sessions WHERE expires_at < now()"))
        db.execute(
            text(
                """
                INSERT INTO user_sessions (token_hash, user_id, expires_at)
                VALUES (:token_hash, :user_id, :expires_at)
                """
            ),
            {
                "token_hash": token_hash,
                "user_id": user_id,
                "expires_at": expires_at,
            },
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    return {
        "token": raw_token,
        "expires_at": expires_at.isoformat() + "Z",
    }


def revoke_session(db: Session, raw_token: str) -> None:
    if not raw_token:
        return
    try:
        db.execute(
            text("DELETE FROM user_sessions WHERE token_hash = :token_hash"),
            {"token_hash": hash_token(raw_token)},
        )
        db.commit()
    except Exception:
        db.rollback()
        raise


def _extract_bearer_token(authorization: Optional[str]) -> Optional[str]:
    if not authorization:
        return None
    parts = authorization.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    token = parts[1].strip()
    return token or None


def get_current_user(
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
) -> dict:
    raw_token = _extract_bearer_token(authorization)
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    row = db.execute(
        text(
            """
            SELECT u.user_id, u.username, u.full_name, u.role, u.is_active, s.expires_at
            FROM user_sessions s
            JOIN users u ON u.user_id = s.user_id
            WHERE s.token_hash = :token_hash
              AND s.expires_at > now()
            """
        ),
        {"token_hash": hash_token(raw_token)},
    ).mappings().first()

    if not row or not row["is_active"]:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return {
        "user_id": row["user_id"],
        "username": row["username"],
        "full_name": row["full_name"],
        "role": row["role"],
        "expires_at": row["expires_at"].isoformat() if row["expires_at"] else None,
        "_token": raw_token,
    }


def require_roles(allowed_roles: Iterable[str]):
    allowed = tuple(allowed_roles)

    def _checker(current_user: dict = Depends(get_current_user)) -> dict:
        if current_user["role"] not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Insufficient permissions. Required role: {', '.join(allowed)}.",
            )
        return current_user

    return _checker
