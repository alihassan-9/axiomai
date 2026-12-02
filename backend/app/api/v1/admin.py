"""API 6: Admin & Organisation (/api/v1/admin). All endpoints admin-only."""
import secrets

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import CurrentUser, require_admin
from app.core import totp
from app.core.security import hash_password, verify_password
from app.models import (Audit, AuditLog, Document, DocumentStatus, Organisation, User, UserRole)
from app.schemas import (AuditChainOut, AuditLogOut, InviteOut, InviteRequest, RoleUpdateRequest, SecuritySettingsIn,
                         UsageOut, UserOut, WorkspaceDeleteRequest)
from app.services.quota import QuotaExceeded, check_seat, usage_of
from app.services import audit_trail, workspace_data

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/users", response_model=list[UserOut])
async def list_users(user: CurrentUser = Depends(require_admin),
                     db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(User).where(User.org_id == user.org_id)
                             .order_by(User.created_at))).scalars().all()
    return rows


@router.post("/users/invite", response_model=InviteOut, status_code=status.HTTP_201_CREATED)
async def invite_user(body: InviteRequest, request: Request,
                      user: CurrentUser = Depends(require_admin),
                      db: AsyncSession = Depends(get_db)):
    """Create a team member with a temporary password (returned once; the user
    must change it on first login). Email delivery is handled out-of-band."""
    existing = (await db.execute(select(User).where(User.email == body.email))).scalar_one_or_none()
    if existing:
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")
    try:
        await check_seat(db, user.org_id)
    except QuotaExceeded as exc:
        raise HTTPException(status.HTTP_402_PAYMENT_REQUIRED, str(exc)) from exc
    temp_password = secrets.token_urlsafe(12)
    invited = User(org_id=user.org_id, email=body.email, full_name=body.full_name,
                   role=UserRole(body.role), password_hash=hash_password(temp_password),
                   must_change_password=True)
    db.add(invited)
    await db.flush()
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="admin.invite",
                             entity="user", entity_id=invited.id,
                             ip=request.client.host if request.client else "",
                             detail={"email": body.email, "role": body.role})
    return InviteOut(email=body.email, temporary_password=temp_password, role=body.role)


@router.put("/users/{user_id}/role", response_model=UserOut)
async def update_role(user_id: str, body: RoleUpdateRequest, request: Request,
                      user: CurrentUser = Depends(require_admin),
                      db: AsyncSession = Depends(get_db)):
    target = (await db.execute(select(User).where(User.id == user_id,
                                                  User.org_id == user.org_id))).scalar_one_or_none()
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    if target.id == user.id and body.role != UserRole.admin.value:
        raise HTTPException(status.HTTP_409_CONFLICT, "Cannot demote yourself")
    target.role = UserRole(body.role)
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="admin.role_change",
                             entity="user", entity_id=user_id,
                             ip=request.client.host if request.client else "",
                             detail={"new_role": body.role})
    return target


@router.get("/usage", response_model=UsageOut)
async def usage(user: CurrentUser = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    documents = (await db.execute(select(func.count(Document.id)).where(
        Document.org_id == user.org_id, Document.status != DocumentStatus.deleted))).scalar_one()
    audits = (await db.execute(select(func.count(Audit.id)).where(
        Audit.org_id == user.org_id))).scalar_one()
    storage_bytes = (await db.execute(select(func.coalesce(func.sum(Document.size_bytes), 0)).where(
        Document.org_id == user.org_id, Document.status != DocumentStatus.deleted))).scalar_one()
    org = (await db.execute(select(Organisation).where(
        Organisation.id == user.org_id))).scalar_one()
    plan = await usage_of(db, user.org_id)
    return UsageOut(documents_uploaded=documents, audits_run=audits, storage_bytes=int(storage_bytes),
                    plan_tier=plan.plan, plan_name=plan.plan_name, trial_ends_at=plan.trial_ends_at,
                    invoices_this_month=plan.invoices_this_month, invoice_limit=plan.invoice_limit,
                    seats_used=plan.seats_used, seat_limit=plan.seat_limit, require_2fa=org.require_2fa)


@router.put("/security", response_model=UsageOut)
async def update_security(body: SecuritySettingsIn, request: Request, user: CurrentUser = Depends(require_admin),
                          db: AsyncSession = Depends(get_db)):
    """Require two-factor sign-in for every member. The admin turning it on must have
    it already, so they cannot lock themselves out."""
    me = await db.get(User, user.id)
    if body.require_2fa and not me.totp_enabled:
        raise HTTPException(status.HTTP_409_CONFLICT, "Turn on two-factor sign-in for your own account first")
    org = await db.get(Organisation, user.org_id)
    org.require_2fa = body.require_2fa
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="admin.require_2fa",
                             ip=request.client.host if request.client else "", detail={"require_2fa": body.require_2fa})
    return await usage(user, db)


@router.get("/export")
async def export_workspace(request: Request, user: CurrentUser = Depends(require_admin),
                           db: AsyncSession = Depends(get_db)):
    """Everything the workspace holds, as one zip (records as JSON plus the original
    documents). For the customer's own records, or to move to another system."""
    content = await workspace_data.export_zip(db, user.org_id)
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="workspace.export",
                             ip=request.client.host if request.client else "", detail={"bytes": len(content)})
    return Response(content=content, media_type="application/zip",
                    headers={"Content-Disposition": "attachment; filename=axiom-workspace-export.zip"})


@router.post("/workspace/delete", status_code=status.HTTP_204_NO_CONTENT)
async def delete_workspace(body: WorkspaceDeleteRequest, request: Request, user: CurrentUser = Depends(require_admin),
                           db: AsyncSession = Depends(get_db)):
    """Permanently delete the workspace: every file, record and user. Cannot be undone.
    Needs the workspace name typed exactly, the admin's password and, when two-factor
    sign-in is on, a current code."""
    org = await db.get(Organisation, user.org_id)
    me = await db.get(User, user.id)
    if body.organisation_name.strip() != org.name.strip():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Type the workspace name exactly to confirm")
    if not verify_password(body.password, me.password_hash):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Password is incorrect")
    if me.totp_enabled:
        step = totp.matching_step(me.totp_secret, body.code or "")
        if step is None or step <= (me.totp_last_step or 0):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Two-factor code is incorrect")
    counts = await workspace_data.delete_workspace(db, user.org_id)
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="workspace.delete",
                             ip=request.client.host if request.client else "", detail=counts)


@router.get("/audit-log", response_model=list[AuditLogOut])
async def system_audit_log(user: CurrentUser = Depends(require_admin),
                           db: AsyncSession = Depends(get_db), limit: int = 200):
    rows = (await db.execute(select(AuditLog).where(AuditLog.org_id == user.org_id)
                             .order_by(AuditLog.timestamp.desc())
                             .limit(min(limit, 1000)))).scalars().all()
    return rows


@router.get("/audit-log/verify", response_model=AuditChainOut)
async def verify_audit_log(user: CurrentUser = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    """Recompute the organisation's audit log hash chain and report the first break."""
    return await audit_trail.verify_chain(db, user.org_id)
