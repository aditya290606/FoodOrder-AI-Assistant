"""Password hashing (Argon2id) and JWT token helpers."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from backend.config import Settings, get_settings

_password_hasher = PasswordHasher()


class TokenError(Exception):
    """Raised when a JWT cannot be decoded or is invalid/expired."""


class ConfigError(RuntimeError):
    """Raised when required security configuration (e.g. JWT_SECRET) is missing."""


def _require_jwt_secret(settings: Settings) -> str:
    secret = settings.jwt_secret.strip()
    if not secret:
        raise ConfigError(
            "JWT_SECRET environment variable must be set before issuing or verifying tokens."
        )
    return secret


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _password_hasher.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against an Argon2id hash."""
    try:
        return _password_hasher.verify(password_hash, plain_password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def create_access_token(
    user_id: str,
    *,
    settings: Settings | None = None,
    expires_delta: timedelta | None = None,
) -> tuple[str, datetime]:
    """Create a signed JWT containing `user_id`, `sub`, `iat`, and `exp`."""
    cfg = settings or get_settings()
    secret = _require_jwt_secret(cfg)
    now = datetime.now(timezone.utc)
    expires_at = now + (expires_delta if expires_delta is not None else timedelta(minutes=cfg.jwt_expire_minutes))
    payload = {
        "sub": user_id,
        "user_id": user_id,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    token = jwt.encode(payload, secret, algorithm=cfg.jwt_algorithm)
    return token, expires_at


def decode_access_token(token: str, *, settings: Settings | None = None) -> str:
    """Validate a JWT and return the authenticated `user_id`."""
    cfg = settings or get_settings()
    secret = _require_jwt_secret(cfg)
    try:
        payload = jwt.decode(
            token,
            secret,
            algorithms=[cfg.jwt_algorithm],
            options={"require": ["exp", "sub", "user_id"]},
        )
    except jwt.PyJWTError as exc:
        raise TokenError("Invalid or expired authentication token.") from exc

    user_id = payload.get("user_id")
    sub = payload.get("sub")
    if not isinstance(user_id, str) or not user_id or user_id != sub:
        raise TokenError("Invalid token subject claims.")
    return user_id
