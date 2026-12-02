"""Online payments (/api/v1/billing): Paddle checkout settings and the Paddle webhook."""
import json

import structlog
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.deps import CurrentUser, get_current_user
from app.schemas import BillingConfigOut
from app.services import billing

log = structlog.get_logger(__name__)
router = APIRouter(prefix="/billing", tags=["billing"])


@router.get("/config", response_model=BillingConfigOut)
async def billing_config(user: CurrentUser = Depends(get_current_user)):
    """What the browser needs to open Paddle's checkout. The client token is public by design."""
    if not billing.enabled():
        return BillingConfigOut(enabled=False)
    return BillingConfigOut(enabled=True, environment=settings.paddle_environment,
                            client_token=settings.paddle_client_token, prices=billing.price_ids())


@router.post("/paddle")
async def paddle_webhook(request: Request, db: AsyncSession = Depends(get_db)):
    """Paddle notification destination. The signature covers the exact raw body."""
    if not billing.enabled():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Online payments are not enabled")
    raw = await request.body()
    if not billing.verify_signature(raw, request.headers.get("Paddle-Signature", ""),
                                    settings.paddle_webhook_secret):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid signature")
    try:
        event = json.loads(raw)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Body must be JSON") from exc
    if not isinstance(event, dict):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Body must be a JSON object")
    outcome = await billing.apply_event(db, event)
    log.info("billing_event", event_type=event.get("event_type"), event_id=event.get("event_id"), outcome=outcome)
    # Always 200 for a correctly signed event, so Paddle does not retry events we chose to skip.
    return {"outcome": outcome}
