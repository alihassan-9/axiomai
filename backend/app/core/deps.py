"""FastAPI dependencies: authentication, RBAC, and tenant scoping."""
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.security import decode_token, is_token_revoked
from app.models import Organisation, User, UserRole

bearer_scheme = HTTPBearer(auto_error=False)
PASSWORD_CHANGE_REQUIRED = "Password change required"
# What a user holding a temporary password may still do: read and update their own
# profile (to set a password) and log out.
_ALLOWED_BEFORE_PASSWORD_CHANGE = {("GET", "/auth/me"), ("PUT", "/auth/me"), ("POST", "/auth/logout")}
TWO_FACTOR_REQUIRED = "Two-factor sign-in required"
# What a member of a workspace that requires two-factor sign-in may do before turning it on.
_ALLOWED_BEFORE_2FA = {("GET", "/auth/me"), ("PUT", "/auth/me"), ("POST", "/auth/logout"),
                       ("POST", "/auth/2fa/setup"), ("POST", "/auth/2fa/enable")}


@dataclass(frozen=True)
class CurrentUser:
    id: str
    org_id: str
    role: UserRole
    email: str


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> CurrentUser:
    if credentials is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    try:
        payload = decode_token(credentials.credentials, "access")
    except JWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token")
    if await is_token_revoked(payload):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token revoked")

    row = (await db.execute(select(User, Organisation.require_2fa).join(Organisation, Organisation.id == User.org_id)
                            .where(User.id == payload["sub"]))).one_or_none()
    user, org_requires_2fa = row if row else (None, False)
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User not found or inactive")
    # A password change or reset bumps the version and signs out every older token.
    if payload.get("ver", 0) != (user.session_version or 0):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session ended, please sign in again")

    request.state.user_id = user.id
    request.state.org_id = user.org_id
    path = request.url.path.removeprefix(settings.api_v1_prefix)
    if user.must_change_password and (request.method, path) not in _ALLOWED_BEFORE_PASSWORD_CHANGE:
        raise HTTPException(status.HTTP_403_FORBIDDEN, PASSWORD_CHANGE_REQUIRED)
    if org_requires_2fa and not user.totp_enabled and (request.method, path) not in _ALLOWED_BEFORE_2FA:
        raise HTTPException(status.HTTP_403_FORBIDDEN, TWO_FACTOR_REQUIRED)
    return CurrentUser(id=user.id, org_id=user.org_id, role=user.role, email=user.email)


def require_roles(*roles: UserRole):
    """Dependency factory enforcing RBAC. Admin always passes."""

    async def checker(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if user.role == UserRole.admin or user.role in roles:
            return user
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient permissions")

    return checker


require_admin = require_roles()  # admin only
require_analyst = require_roles(UserRole.analyst)  # analyst or admin
require_any = require_roles(UserRole.analyst, UserRole.viewer)  # any authenticated role


def require_api_key(scope: str):
    """Dependency for system-to-system endpoints: a valid, unrevoked workspace API key
    with ``scope``, sent as ``X-Api-Key: axk_...`` or ``Authorization: Bearer axk_...``."""
    from app.services import api_keys

    async def dependency(request: Request, db: AsyncSession = Depends(get_db)) -> "api_keys.ApiPrincipal":
        raw = request.headers.get("x-api-key", "")
        auth = request.headers.get("authorization", "")
        if not raw and auth.lower().startswith("bearer axk_"):
            raw = auth[7:]
        principal = await api_keys.authenticate(db, raw.strip())
        if principal is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing, invalid or revoked API key",
                                headers={"WWW-Authenticate": "Bearer"})
        if scope not in principal.scopes:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"This API key does not have the '{scope}' permission")
        return principal

    return dependency
