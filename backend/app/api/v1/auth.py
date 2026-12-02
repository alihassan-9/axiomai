"""API 1: Authentication & Authorization (/api/v1/auth).

Sign-in hardening:
- Login lockout per email address after LOGIN_MAX_FAILURES wrong passwords, counted
  whether or not the account exists; unknown emails still pay for a password hash,
  so neither the answer nor its timing reveals who is registered.
- Two-factor sign-in (authenticator app codes, app.core.totp) with one-time recovery
  codes. A workspace admin can require it for every member.
- Password reset by email link (single use, 30 minutes).
- Every token carries the user's session version; changing or resetting the
  password bumps it, which signs that user out everywhere.
"""
import hmac
import secrets

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials
from jose import JWTError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import totp
from app.core.config import settings
from app.core.database import get_db
from app.core.deps import CurrentUser, bearer_scheme, get_current_user
from app.core.plans import trial_end
from app.core.security import (clear_login_failures, create_access_token, create_mfa_token, create_refresh_token,
                               create_reset_token, decode_token, hash_password, is_token_revoked, login_locked,
                               over_limit, record_login_failure, revoke_token, verify_password)
from app.models import Organisation, User, UserRole
from app.schemas import (LoginRequest, MfaVerifyRequest, OAuthRequest, PasswordResetConfirm,
                         PasswordResetRequest, RecoveryCodesOut, RefreshRequest, RegisterRequest, TokenPair,
                         TwoFactorCode, TwoFactorDisable, TwoFactorSetupOut, UserOut, UserUpdate)
from app.services import audit_trail
from app.services.mailer import send_email

router = APIRouter(prefix="/auth", tags=["auth"])

# Verified against when the email is unknown, so a miss costs the same time as a hit.
_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))
_LOCKED = "Too many failed sign-in attempts. Try again in {minutes} minutes or reset your password."
_TOO_MANY_SIGNUPS = "Too many new accounts from this network. Try again in an hour."


def _ip(request: Request) -> str:
    return request.client.host if request.client else ""


def _session(user: User) -> TokenPair:
    ver = user.session_version or 0
    return TokenPair(access_token=create_access_token(user.id, user.org_id, user.role.value, ver),
                     refresh_token=create_refresh_token(user.id, ver),
                     password_change_required=bool(user.must_change_password))


def _signed_in(user: User) -> TokenPair:
    """A full session, or the two-factor step when the user has it turned on."""
    if user.totp_enabled:
        return TokenPair(mfa_required=True, mfa_token=create_mfa_token(user.id, user.session_version or 0))
    return _session(user)


def _check_code(user: User, code: str) -> bool:
    """An authenticator code (each 30-second code usable once) or an unused recovery code."""
    step = totp.matching_step(user.totp_secret, code)
    if step is not None and step > (user.totp_last_step or 0):
        user.totp_last_step = step
        return True
    hashed = totp.hash_recovery_code(code)
    remaining = list(user.recovery_codes or [])
    for stored in remaining:
        if hmac.compare_digest(stored, hashed):
            remaining.remove(stored)
            user.recovery_codes = remaining  # each recovery code works once
            return True
    return False


@router.post("/register", response_model=TokenPair, status_code=status.HTTP_201_CREATED)
async def register(body: RegisterRequest, request: Request, db: AsyncSession = Depends(get_db)):
    """Create a new organisation (on a 14-day trial) with its first (admin) user."""
    # Each sign-up creates a workspace with its own storage and AI usage: cap how many one
    # address can create, so bots cannot mass-create accounts.
    if await over_limit(f"register:{_ip(request)}", settings.signup_limit_per_hour, 3600):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, _TOO_MANY_SIGNUPS)
    existing = (await db.execute(select(User).where(User.email == body.email))).scalar_one_or_none()
    if existing:
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")

    org = Organisation(name=body.organisation_name, plan_tier="trial", trial_ends_at=trial_end())
    db.add(org)
    await db.flush()
    user = User(org_id=org.id, email=body.email, full_name=body.full_name,
                role=UserRole.admin, password_hash=hash_password(body.password))
    db.add(user)
    await db.flush()
    await audit_trail.record(db, org_id=org.id, user_id=user.id, action="auth.register",
                             entity="organisation", entity_id=org.id, ip=_ip(request))
    return _session(user)


@router.post("/login", response_model=TokenPair)
async def login(body: LoginRequest, request: Request, db: AsyncSession = Depends(get_db)):
    if await login_locked(body.email, _ip(request)):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, _LOCKED.format(minutes=settings.login_lockout_minutes))
    user = (await db.execute(select(User).where(User.email == body.email))).scalar_one_or_none()
    password_ok = verify_password(body.password, user.password_hash if user else _DUMMY_HASH)
    if user is None or not password_ok:
        await record_login_failure(body.email, _ip(request))
        if user is not None:
            await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="auth.login_failed", ip=_ip(request))
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid credentials")
    if not user.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Account disabled")
    await clear_login_failures(body.email, _ip(request))
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id,
                             action="auth.login_password_ok" if user.totp_enabled else "auth.login", ip=_ip(request))
    return _signed_in(user)


@router.post("/2fa/verify", response_model=TokenPair)
async def verify_two_factor(body: MfaVerifyRequest, request: Request, db: AsyncSession = Depends(get_db)):
    """Second sign-in step: exchange the mfa_token and a code for a session."""
    try:
        payload = decode_token(body.mfa_token, "mfa")
    except JWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign-in expired, enter your password again")
    user = (await db.execute(select(User).where(User.id == payload["sub"]))).scalar_one_or_none()
    if user is None or not user.is_active or payload.get("ver", 0) != (user.session_version or 0):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign-in expired, enter your password again")
    # Codes are guessable in 10^6 tries: wrong codes count toward the same lockout.
    if await login_locked(user.email, _ip(request)):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, _LOCKED.format(minutes=settings.login_lockout_minutes))
    if not user.totp_enabled or not _check_code(user, body.code):
        await record_login_failure(user.email, _ip(request))
        await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="auth.2fa_failed", ip=_ip(request))
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid code")
    await clear_login_failures(user.email, _ip(request))
    await revoke_token(payload)
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="auth.login", ip=_ip(request),
                             detail={"two_factor": True})
    return _session(user)


@router.post("/oauth", response_model=TokenPair)
async def oauth_login(body: OAuthRequest, request: Request, db: AsyncSession = Depends(get_db)):
    """Exchange a verified Supabase OAuth (e.g. Google) session for an app token pair.

    The Supabase access token is verified by asking Supabase for the user; on
    first sign-in we provision an organisation + admin user for that email."""
    if not settings.supabase_url:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "OAuth is not configured")
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(
                f"{settings.supabase_url}/auth/v1/user",
                headers={"Authorization": f"Bearer {body.access_token}",
                         "apikey": settings.supabase_publishable_key},
            )
    except httpx.HTTPError:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Could not reach the auth provider")
    if resp.status_code != 200:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid OAuth session")

    data = resp.json()
    email = (data.get("email") or "").strip().lower()
    if not email:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "OAuth account has no email")
    # Sign-in is linked to an existing account by email, so the provider must have
    # verified that the person controls it.
    if not (data.get("email_confirmed_at") or data.get("confirmed_at")):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "OAuth email address is not verified")
    meta = data.get("user_metadata") or {}
    full_name = meta.get("full_name") or meta.get("name") or email.split("@")[0]

    user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if user is None:
        if await over_limit(f"register:{_ip(request)}", settings.signup_limit_per_hour, 3600):
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, _TOO_MANY_SIGNUPS)
        org = Organisation(name=f"{full_name}'s workspace", plan_tier="trial", trial_ends_at=trial_end())
        db.add(org)
        await db.flush()
        # Random unusable password - this account authenticates via OAuth.
        user = User(org_id=org.id, email=email, full_name=full_name, role=UserRole.admin,
                    password_hash=hash_password(secrets.token_urlsafe(32)))
        db.add(user)
        await db.flush()
        await audit_trail.record(db, org_id=org.id, user_id=user.id, action="auth.oauth_register",
                                 entity="organisation", entity_id=org.id, ip=_ip(request))
    else:
        if not user.is_active:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Account disabled")
        await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="auth.oauth_login", ip=_ip(request))
    return _signed_in(user)  # Google sign-in still asks for the app code when 2FA is on


@router.post("/refresh", response_model=TokenPair)
async def refresh(body: RefreshRequest, db: AsyncSession = Depends(get_db)):
    """Rotate the refresh token: old one is revoked, new pair issued."""
    try:
        payload = decode_token(body.refresh_token, "refresh")
    except JWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid refresh token")
    if await is_token_revoked(payload):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Refresh token revoked")
    user = (await db.execute(select(User).where(User.id == payload["sub"]))).scalar_one_or_none()
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User not found or inactive")
    if payload.get("ver", 0) != (user.session_version or 0):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session ended, please sign in again")
    await revoke_token(payload)
    return _session(user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
                 user: CurrentUser = Depends(get_current_user)):
    """Revoke the presented access token."""
    payload = decode_token(credentials.credentials, "access")
    await revoke_token(payload)


@router.post("/logout-everywhere", status_code=status.HTTP_204_NO_CONTENT)
async def logout_everywhere(request: Request, user: CurrentUser = Depends(get_current_user),
                            db: AsyncSession = Depends(get_db)):
    """End every session of this user on every device (lost laptop, shared computer)."""
    record = (await db.execute(select(User).where(User.id == user.id))).scalar_one()
    record.session_version = (record.session_version or 0) + 1
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="auth.logout_everywhere", ip=_ip(request))


@router.get("/me", response_model=UserOut)
async def me(user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    record = (await db.execute(select(User).where(User.id == user.id))).scalar_one()
    return record


@router.put("/me", response_model=UserOut)
async def update_me(body: UserUpdate, request: Request, user: CurrentUser = Depends(get_current_user),
                    db: AsyncSession = Depends(get_db)):
    record = (await db.execute(select(User).where(User.id == user.id))).scalar_one()
    if body.full_name is not None:
        record.full_name = body.full_name
    tokens = None
    if body.password is not None:
        # A stolen 15-minute access token must not be enough to take over the account.
        if not body.current_password or not verify_password(body.current_password, record.password_hash):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Current password is incorrect")
        if verify_password(body.password, record.password_hash):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "New password must differ from the current one")
        record.password_hash = hash_password(body.password)
        record.must_change_password = False
        # Every other session ends; this one continues with the new tokens returned.
        record.session_version = (record.session_version or 0) + 1
        tokens = _session(record)
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="auth.update_profile", ip=_ip(request),
                             detail={"password_changed": body.password is not None})
    out = UserOut.model_validate(record)
    out.tokens = tokens
    return out


# --------------------------------------------------------------------------- two-factor setup
@router.post("/2fa/setup", response_model=TwoFactorSetupOut)
async def two_factor_setup(user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Start setup: a new secret for the authenticator app. Not active until confirmed
    with a code at /2fa/enable, so a half-finished setup cannot lock anyone out."""
    record = (await db.execute(select(User).where(User.id == user.id))).scalar_one()
    if record.totp_enabled:
        raise HTTPException(status.HTTP_409_CONFLICT, "Two-factor sign-in is already on")
    record.totp_secret = totp.new_secret()
    return TwoFactorSetupOut(secret=record.totp_secret,
                             otpauth_uri=totp.provisioning_uri(record.totp_secret, record.email, settings.app_name))


@router.post("/2fa/enable", response_model=RecoveryCodesOut)
async def two_factor_enable(body: TwoFactorCode, request: Request, user: CurrentUser = Depends(get_current_user),
                            db: AsyncSession = Depends(get_db)):
    """Confirm setup with a code from the app. Returns recovery codes, shown once."""
    record = (await db.execute(select(User).where(User.id == user.id))).scalar_one()
    if record.totp_enabled:
        raise HTTPException(status.HTTP_409_CONFLICT, "Two-factor sign-in is already on")
    step = totp.matching_step(record.totp_secret, body.code)
    if step is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "That code is not right. Check the time on your phone and try again")
    codes = totp.new_recovery_codes()
    record.totp_enabled, record.totp_last_step = True, step
    record.recovery_codes = [totp.hash_recovery_code(c) for c in codes]
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="auth.2fa_enabled", ip=_ip(request))
    return RecoveryCodesOut(recovery_codes=codes)


@router.post("/2fa/disable", status_code=status.HTTP_204_NO_CONTENT)
async def two_factor_disable(body: TwoFactorDisable, request: Request, user: CurrentUser = Depends(get_current_user),
                             db: AsyncSession = Depends(get_db)):
    record = (await db.execute(select(User).where(User.id == user.id))).scalar_one()
    if not verify_password(body.password, record.password_hash) or not _check_code(record, body.code):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Password or code is incorrect")
    org = await db.get(Organisation, record.org_id)
    if org is not None and org.require_2fa:
        raise HTTPException(status.HTTP_409_CONFLICT, "Your workspace requires two-factor sign-in")
    record.totp_enabled, record.totp_secret, record.recovery_codes = False, "", []
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="auth.2fa_disabled", ip=_ip(request))


@router.post("/2fa/recovery-codes", response_model=RecoveryCodesOut)
async def regenerate_recovery_codes(body: TwoFactorCode, request: Request,
                                    user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Replace all recovery codes (the old ones stop working). Needs a current code."""
    record = (await db.execute(select(User).where(User.id == user.id))).scalar_one()
    if not record.totp_enabled or not _check_code(record, body.code):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Invalid code")
    codes = totp.new_recovery_codes()
    record.recovery_codes = [totp.hash_recovery_code(c) for c in codes]
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="auth.2fa_recovery_regenerated",
                             ip=_ip(request))
    return RecoveryCodesOut(recovery_codes=codes)


# --------------------------------------------------------------------------- password reset
@router.post("/password-reset/request", status_code=status.HTTP_202_ACCEPTED)
async def password_reset_request(body: PasswordResetRequest, request: Request, db: AsyncSession = Depends(get_db)):
    """Email a reset link. The answer is the same whether or not the address is
    registered. At most 3 emails per address per hour (no mail bombing); this limit is
    separate from the login lockout, so a locked-out person can still reset."""
    email = body.email.strip().lower()
    if not await over_limit(f"reset:{email}", 3, 3600):
        user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
        if user is not None and user.is_active:
            link = (f"{settings.app_public_url.rstrip('/')}/auth/reset?token="
                    f"{create_reset_token(user.id, user.session_version or 0)}")
            await send_email(user.email, f"Reset your {settings.app_name} password",
                             f"Someone asked to reset the password for {user.email}.\n\n"
                             f"Open this link within {settings.password_reset_expire_minutes} minutes to choose a "
                             f"new password:\n{link}\n\nIf this wasn't you, ignore this email; your password "
                             f"stays the same.")
            await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="auth.password_reset_requested",
                                     ip=_ip(request))
    return {"detail": "If that address has an account, a reset link is on its way."}


@router.post("/password-reset/confirm", status_code=status.HTTP_204_NO_CONTENT)
async def password_reset_confirm(body: PasswordResetConfirm, request: Request, db: AsyncSession = Depends(get_db)):
    try:
        payload = decode_token(body.token, "reset")
    except JWTError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This reset link has expired. Ask for a new one")
    user = (await db.execute(select(User).where(User.id == payload["sub"]))).scalar_one_or_none()
    # The version check makes the link single use: the reset below bumps it.
    if user is None or not user.is_active or payload.get("ver", 0) != (user.session_version or 0):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This reset link has already been used or has expired")
    user.password_hash = hash_password(body.password)
    user.must_change_password = False
    user.session_version = (user.session_version or 0) + 1  # signs out every existing session
    await clear_login_failures(user.email, _ip(request), whole_account=True)
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="auth.password_reset", ip=_ip(request))
