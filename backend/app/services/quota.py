"""Plan limits: invoices uploaded per calendar month, and seats (active users).

Checked before work is accepted. Re-checking an invoice already uploaded is free.
Concurrent uploads at the very edge of the limit can overshoot it by a few, which is
the customer's gain, not a security issue.
"""
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.plans import PLANS, effective_plan, month_start
from app.models import Document, DocumentType, Organisation, User


class QuotaExceeded(Exception):
    pass


@dataclass
class Usage:
    plan: str
    plan_name: str
    trial_ends_at: str | None
    invoices_this_month: int
    invoice_limit: int | None
    seats_used: int
    seat_limit: int | None


async def usage_of(db: AsyncSession, org_id: str) -> Usage:
    org = await db.get(Organisation, org_id)
    plan_key = effective_plan(org.plan_tier, org.trial_ends_at)
    plan = PLANS[plan_key]
    invoices = (await db.execute(select(func.count(Document.id)).where(
        Document.org_id == org_id, Document.type == DocumentType.invoice,
        Document.created_at >= month_start()))).scalar_one()
    seats = (await db.execute(select(func.count(User.id)).where(
        User.org_id == org_id, User.is_active.is_(True)))).scalar_one()
    return Usage(plan=plan_key, plan_name=plan.name,
                 trial_ends_at=org.trial_ends_at.isoformat() if org.trial_ends_at and org.plan_tier == "trial" else None,
                 invoices_this_month=int(invoices), invoice_limit=plan.invoices_per_month,
                 seats_used=int(seats), seat_limit=plan.seats)


async def check_invoice_quota(db: AsyncSession, org_id: str) -> None:
    usage = await usage_of(db, org_id)
    if usage.invoice_limit is not None and usage.invoices_this_month >= usage.invoice_limit:
        raise QuotaExceeded(f"Your {usage.plan_name} plan includes {usage.invoice_limit} invoices a month and this "
                            f"month's are used. Upgrade the plan, or wait until the 1st.")


async def check_seat(db: AsyncSession, org_id: str) -> None:
    usage = await usage_of(db, org_id)
    if usage.seat_limit is not None and usage.seats_used >= usage.seat_limit:
        raise QuotaExceeded(f"Your {usage.plan_name} plan includes {usage.seat_limit} users. Upgrade the plan or "
                            f"remove a user first.")
