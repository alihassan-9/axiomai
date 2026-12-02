"""JWT issuance/validation, password hashing, and token revocation."""
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

import redis.asyncio as aioredis
import structlog
from jose import JWTError, jwt
from passlib.context import CryptContext
from redis.exceptions import RedisError

from app.core.config import settings
from app.core.redis_client import make_async_redis

log = structlog.get_logger(__name__)

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

_redis: aioredis.Redis | None = None


def get_redis() -> aioredis.Redis:
    global _redis
    if _redis is None:
        _redis = make_async_redis()
    return _redis


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)


TokenType = Literal["access", "refresh", "mfa", "reset"]


def _create_token(subject: str, token_type: TokenType, expires_delta: timedelta,
                  extra: dict[str, Any] | None = None) -> str:
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": subject,
        "type": token_type,
        "jti": uuid.uuid4().hex,
        "iat": now,
        "exp": now + expires_delta,
    }
    if extra:
        payload.update(extra)
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def create_access_token(user_id: str, org_id: str, role: str, ver: int = 0) -> str:
    return _create_token(user_id, "access", timedelta(minutes=settings.access_token_expire_minutes),
                         {"org_id": org_id, "role": role, "ver": ver})


def create_refresh_token(user_id: str, ver: int = 0) -> str:
    return _create_token(user_id, "refresh", timedelta(days=settings.refresh_token_expire_days), {"ver": ver})


def create_mfa_token(user_id: str, ver: int) -> str:
    """Proves the password was right; exchanged for a token pair with a 2FA code."""
    return _create_token(user_id, "mfa", timedelta(minutes=5), {"ver": ver})


def create_reset_token(user_id: str, ver: int) -> str:
    """Single use: a reset bumps the session version, which invalidates it."""
    return _create_token(user_id, "reset", timedelta(minutes=settings.password_reset_expire_minutes), {"ver": ver})


def decode_token(token: str, expected_type: TokenType) -> dict[str, Any]:
    """Decode and validate a JWT. Raises JWTError on any failure."""
    payload = jwt.decode(token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
    if payload.get("type") != expected_type:
        raise JWTError(f"Expected {expected_type} token")
    return payload


async def revoke_token(payload: dict[str, Any]) -> None:
    """Add a token's jti to the Redis denylist until its natural expiry.

    Best-effort: if Redis is unreachable the logout simply isn't enforced
    server-side (the short-lived token still expires on its own) rather than
    failing the request."""
    jti = payload.get("jti")
    exp = payload.get("exp")
    if not jti or not exp:
        return
    ttl = max(1, int(exp - datetime.now(timezone.utc).timestamp()))
    try:
        await get_redis().setex(f"revoked:{jti}", ttl, "1")
    except RedisError as exc:
        log.warning("token_revoke_failed_redis_down", error=str(exc))


async def is_token_revoked(payload: dict[str, Any]) -> bool:
    jti = payload.get("jti")
    if not jti:
        return True
    try:
        return bool(await get_redis().exists(f"revoked:{jti}"))
    except RedisError as exc:
        # Fail open: a Redis outage shouldn't 500 every authenticated request.
        # Access tokens are short-lived (15 min), so the exposure window is small.
        log.warning("revocation_check_skipped_redis_down", error=str(exc))
        return False


# --------------------------------------------------------------------------- login lockout
# Three counters, all reset after LOGIN_LOCKOUT_MINUTES:
#   email + client address  locks after LOGIN_MAX_FAILURES. Keyed by address too, so a
#                           stranger guessing passwords cannot lock the real user out.
#   client address          locks after LOGIN_MAX_FAILURES x 6 across any addresses, which
#                           stops one machine spraying a common password at many accounts.
#   email (all addresses)   locks after LOGIN_MAX_FAILURES x 10, which stops a distributed
#                           guess at one account while needing many machines to abuse.
_IP_FACTOR, _EMAIL_FACTOR = 6, 10


def _fail_keys(email: str, ip: str) -> list[tuple[str, int]]:
    e = email.strip().lower()
    base = settings.login_max_failures
    return [(f"login_fail:{e}:{ip}", base), (f"login_fail_ip:{ip}", base * _IP_FACTOR),
            (f"login_fail:{e}", base * _EMAIL_FACTOR)]


async def login_locked(email: str, ip: str = "") -> bool:
    try:
        keys = _fail_keys(email, ip)
        counts = await get_redis().mget([k for k, _ in keys])
    except RedisError as exc:
        log.warning("login_lockout_check_skipped_redis_down", error=str(exc))
        return False
    return any(int(c or 0) >= limit for c, (_, limit) in zip(counts, keys))


async def record_login_failure(email: str, ip: str = "") -> None:
    """Counted whether or not the account exists, so the lockout does not reveal
    which addresses are registered."""
    try:
        redis = get_redis()
        for key, _ in _fail_keys(email, ip):
            count = await redis.incr(key)
            if count == 1:
                await redis.expire(key, settings.login_lockout_minutes * 60)
    except RedisError as exc:
        log.warning("login_failure_not_recorded_redis_down", error=str(exc))


async def clear_login_failures(email: str, ip: str = "", whole_account: bool = False) -> None:
    """A correct sign-in clears this address's count for the account only; the shared
    per-address and per-account counters keep running so they cannot be reset by an
    attacker who also controls one valid account. A completed password reset proves
    ownership of the mailbox, so it also clears the account-wide counter."""
    keys = _fail_keys(email, ip)
    try:
        await get_redis().delete(keys[0][0], *([keys[2][0]] if whole_account else []))
    except RedisError as exc:
        log.warning("login_failures_not_cleared_redis_down", error=str(exc))


async def over_limit(key: str, limit: int, window_seconds: int) -> bool:
    """Count one hit on ``key``; True once more than ``limit`` hits fall in the window."""
    try:
        redis = get_redis()
        count = await redis.incr(f"limit:{key}")
        if count == 1:
            await redis.expire(f"limit:{key}", window_seconds)
    except RedisError as exc:
        log.warning("limit_check_skipped_redis_down", key=key, error=str(exc))
        return False
    return count > limit
