"""Email intake (/api/v1/intake): forward invoices to a workspace address."""
import secrets

import structlog
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.audit import dispatch
from app.core.config import settings
from app.core.database import get_db
from app.core.deps import CurrentUser, get_current_user, require_admin
from app.models import InboundEmail, Organisation
from app.schemas import EmailIntakeOut, InboundEmailOut
from app.services import audit_trail, email_intake

log = structlog.get_logger(__name__)
router = APIRouter(prefix="/intake", tags=["intake"])
_basic = HTTPBasic(auto_error=False)


def _check_webhook_auth(credentials: HTTPBasicCredentials | None = Depends(_basic)) -> None:
    if not email_intake.enabled() or not settings.postmark_webhook_password:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Email intake is not enabled")
    ok = credentials is not None and (
        secrets.compare_digest(credentials.username.encode(), settings.postmark_webhook_user.encode())
        & secrets.compare_digest(credentials.password.encode(), settings.postmark_webhook_password.encode()))
    if not ok:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid webhook credentials",
                            headers={"WWW-Authenticate": "Basic"})


@router.post("/postmark", dependencies=[Depends(_check_webhook_auth)])
async def postmark_inbound(request: Request, db: AsyncSession = Depends(get_db)):
    """Postmark inbound webhook. Postmark retries on most errors, but not on 403, so an
    unknown or rotated address is answered with 403 to stop pointless retries."""
    try:
        payload = await request.json()
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Body must be JSON") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Body must be a JSON object")
    token = email_intake.mailbox_hash(payload)
    org = None
    if token:
        org = (await db.execute(select(Organisation).where(Organisation.inbound_token == token))).scalar_one_or_none()
    if org is None:
        log.info("email_intake_unknown_mailbox", has_token=bool(token))
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Unknown mailbox")

    result = await email_intake.process(db, org, payload)
    for audit_id in result.audit_ids:
        await dispatch(audit_id)
    log.info("email_intake", org_id=org.id, status=result.status, accepted=result.accepted,
             rejected=len(result.rejected))
    return {"status": result.status, "accepted": result.accepted, "rejected": result.rejected}


async def _intake_view(db: AsyncSession, org_id: str) -> EmailIntakeOut:
    org = await db.get(Organisation, org_id)
    if org is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Organisation not found")
    address = ""
    if email_intake.enabled():
        address = email_intake.address_for(await email_intake.ensure_token(db, org))
        await db.commit()
    recent = (await db.execute(select(InboundEmail).where(InboundEmail.org_id == org_id)
                               .order_by(InboundEmail.created_at.desc()).limit(20))).scalars().all()
    return EmailIntakeOut(enabled=email_intake.enabled(), address=address,
                          recent=[InboundEmailOut.model_validate(e) for e in recent])


@router.get("/email", response_model=EmailIntakeOut)
async def get_email_intake(user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """The workspace's forwarding address and the last 20 emails received on it."""
    return await _intake_view(db, user.org_id)


@router.post("/email/rotate", response_model=EmailIntakeOut)
async def rotate_email_address(request: Request, user: CurrentUser = Depends(require_admin),
                               db: AsyncSession = Depends(get_db)):
    """Issue a new address; mail to the old one is refused from now on."""
    if not email_intake.enabled():
        raise HTTPException(status.HTTP_409_CONFLICT, "Email intake is not enabled on this server")
    org = await db.get(Organisation, user.org_id)
    if org is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Organisation not found")
    org.inbound_token = email_intake.new_token()
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="intake.rotate_address",
                             entity="organisation", entity_id=user.org_id,
                             ip=request.client.host if request.client else "")
    await db.commit()
    return await _intake_view(db, user.org_id)
