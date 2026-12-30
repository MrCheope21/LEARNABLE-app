"""Password hashing and JWT issuance/verification.

Kept free of web-framework and DB imports so it's unit-testable in isolation.
"""

import uuid
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.core.config import get_settings

# Pinned rather than configurable: letting config pick the algorithm opens the door to
# algorithm-confusion attacks (e.g. "none", or RS/HS key mix-ups).
_JWT_ALGORITHM = "HS256"
_ACCESS_TOKEN_TYPE = "access"  # noqa: S105 — JWT "type" claim value, not a secret

# Argon2id with argon2-cffi's defaults (OWASP's first-choice password hash); no 72-byte input
# truncation, unlike bcrypt.
_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def password_needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


@lru_cache
def _dummy_hash() -> str:
    return _hasher.hash("timing-equalization-placeholder")


def spend_equivalent_verification_time(password: str) -> None:
    """Run a real hash verification for a login with an unknown email.

    Without this, "no such user" returns measurably faster than "wrong password", letting an
    attacker enumerate registered emails by timing the login endpoint.
    """
    verify_password(password, _dummy_hash())


def create_access_token(
    user_id: uuid.UUID, version: int = 0, signed_in_at: int | None = None
) -> str:
    """`version` is the user's token_version: a password change makes older tokens invalid.
    `signed_in_at` (seconds): when the password was given, kept by a renewed token."""
    settings = get_settings()
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "ver": version,
        "type": _ACCESS_TOKEN_TYPE,
        "auth": int(now.timestamp()) if signed_in_at is None else signed_in_at,
        "iat": now,
        "exp": now + timedelta(minutes=settings.auth_access_token_expire_minutes),
    }
    return jwt.encode(payload, settings.auth_secret.get_secret_value(), algorithm=_JWT_ALGORITHM)


def _valid_payload(token: str) -> dict[str, Any] | None:
    settings = get_settings()
    try:
        payload: dict[str, Any] = jwt.decode(
            token,
            settings.auth_secret.get_secret_value(),
            algorithms=[_JWT_ALGORITHM],
            options={"require": ["sub", "exp", "iat"]},
        )
    except jwt.InvalidTokenError:
        return None
    return payload if payload.get("type") == _ACCESS_TOKEN_TYPE else None


def renew_access_token(token: str) -> str | None:
    """A new token for the holder of a valid one, or None once the sign-in behind it is older
    than AUTH_SESSION_MAX_DAYS. The caller has already checked the user."""
    payload, claims = _valid_payload(token), decode_access_token(token)
    if payload is None or claims is None:
        return None
    signed_in_at = payload.get("auth")
    if not isinstance(signed_in_at, int):
        signed_in_at = int(payload["iat"])
    oldest = datetime.now(UTC) - timedelta(days=get_settings().auth_session_max_days)
    if signed_in_at < oldest.timestamp():
        return None
    return create_access_token(*claims, signed_in_at=signed_in_at)


def decode_access_token(token: str) -> tuple[uuid.UUID, int] | None:
    """Return (user id, token version) for a valid, unexpired access token, else None. Tokens
    issued before versions existed count as version 0."""
    payload = _valid_payload(token)
    if payload is None:
        return None
    version = payload.get("ver", 0)
    if not isinstance(version, int):
        return None
    try:
        return uuid.UUID(payload["sub"]), version
    except (ValueError, TypeError):
        return None
