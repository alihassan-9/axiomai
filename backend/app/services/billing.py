"""Online payments through Paddle Billing (merchant of record).

Paddle runs the checkout, holds the card details, charges sales tax or VAT and sends
the receipt; Axiom never sees card data. The flow:

1. An admin presses "Upgrade" on the Admin page. The browser opens Paddle's checkout
   with the workspace ID and the admin's user ID in ``custom_data``.
2. Paddle calls ``POST /api/v1/billing/paddle`` on every subscription change, signed
   with the notification secret.
3. ``apply_event`` moves the workspace to the plan of the subscribed price, or back to
   the free plan when the subscription is cancelled or paused. Every change is written
   to the workspace's tamper-evident audit log.

Manual invoicing (scripts/set_plan.py) keeps working alongside this.
"""
import hashlib
import hmac
import time
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import Organisation, User, UserRole
from app.services import audit_trail

log = structlog.get_logger(__name__)

# Paddle signs "<ts>:<raw body>"; a signature older than this is treated as a replay.
SIGNATURE_TOLERANCE_SECONDS = 300
# Statuses that keep the paid plan. past_due: Paddle is retrying the card, so access stays
# while it does; Paddle cancels the subscription (and we downgrade) if every retry fails.
ACTIVE = {"active", "trialing", "past_due"}
ENDED = {"canceled", "paused"}


def price_ids() -> dict[str, str]:
    """Paid plan -> Paddle price ID, for the plans that have one configured."""
    configured = {"starter": settings.paddle_price_starter, "professional": settings.paddle_price_professional}
    return {plan: price for plan, price in configured.items() if price}


def enabled() -> bool:
    return bool(settings.paddle_client_token and settings.paddle_webhook_secret and price_ids())


def verify_signature(raw_body: bytes, header: str, secret: str, now: float | None = None) -> bool:
    """Check a ``Paddle-Signature: ts=<unix>;h1=<hex>`` header against the raw request body.

    Several h1 values may be present while a secret is being rotated; any match passes."""
    if not header or not secret:
        return False
    ts = ""
    signatures: list[str] = []
    for part in header.split(";"):
        key, _, value = part.strip().partition("=")
        if key == "ts":
            ts = value
        elif key == "h1" and value:
            signatures.append(value)
    if not ts.isdigit() or not signatures:
        return False
    if abs((now if now is not None else time.time()) - int(ts)) > SIGNATURE_TOLERANCE_SECONDS:
        return False
    expected = hmac.new(secret.encode(), ts.encode() + b":" + raw_body, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(expected, s) for s in signatures)


def _plan_of(data: dict[str, Any]) -> str | None:
    by_price = {price: plan for plan, price in price_ids().items()}
    for item in data.get("items") or []:
        price = (item or {}).get("price") or {}
        plan = by_price.get(price.get("id") or (item or {}).get("price_id"))
        if plan:
            return plan
    return None


def _when(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _aware(value: datetime | None) -> datetime | None:
    # SQLite returns naive datetimes; PostgreSQL returns aware ones.
    return value if value is None or value.tzinfo else value.replace(tzinfo=UTC)


async def apply_event(db: AsyncSession, event: dict[str, Any]) -> str:
    """Apply one Paddle notification. Returns what happened, for the log and the response.

    Safe to receive twice and out of order: an event no newer than the last one applied
    for the same subscription changes nothing."""
    event_type = str(event.get("event_type") or "")
    if not event_type.startswith("subscription."):
        return "ignored"
    data = event.get("data") or {}
    if not isinstance(data, dict):
        return "ignored"
    custom = data.get("custom_data") or {}
    org_id = custom.get("org_id") if isinstance(custom, dict) else None
    user_id = custom.get("user_id") if isinstance(custom, dict) else None
    org = await db.get(Organisation, org_id) if isinstance(org_id, str) else None
    if org is None:
        return "unknown_workspace"
    # The checkout is opened by an admin of this workspace. custom_data comes from the
    # browser, so a stranger who learned a workspace ID could otherwise attach their own
    # subscription to it and later cancel it to downgrade the workspace.
    payer = await db.get(User, user_id) if isinstance(user_id, str) else None
    if payer is None or payer.org_id != org.id or payer.role != UserRole.admin:
        return "unknown_payer"

    subscription_id = str(data.get("id") or "")
    status = str(data.get("status") or "")
    occurred = _when(event.get("occurred_at")) or datetime.now(UTC)
    current = org.billing_subscription_id
    if current and subscription_id != current:
        if status in ENDED:
            return "stale"  # an old subscription ending must not downgrade the current one
        if org.billing_status in ACTIVE:
            # A second live subscription for the same workspace: keep the first, flag it.
            log.warning("billing_second_subscription", org_id=org.id, subscription_id=subscription_id)
            return "second_subscription"
    elif current and (last := _aware(org.billing_event_at)) and occurred <= last:
        return "stale"

    if status in ACTIVE:
        plan = _plan_of(data)
        if plan is None:
            log.warning("billing_unknown_price", org_id=org.id, subscription_id=subscription_id)
            return "unknown_price"
    elif status in ENDED:
        plan = "free"
    else:
        return "ignored"

    before = org.plan_tier
    org.plan_tier = plan
    org.trial_ends_at = None
    org.billing_subscription_id = subscription_id
    org.billing_status = status
    org.billing_event_at = occurred
    await audit_trail.record(db, org_id=org.id, user_id=None, action="billing.plan_change", entity="organisation",
                             entity_id=org.id, detail={"before": before, "after": plan, "source": "paddle",
                                                       "subscription_status": status})
    await db.commit()
    return "applied"
