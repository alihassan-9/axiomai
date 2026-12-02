"""Plans and their limits.

Prices live in your billing system or sales agreement, not here; this module only
enforces what each plan includes. Plans are changed by an operator with
``python scripts/set_plan.py <org_id> <plan>`` (manual invoicing), or later by a
payment-provider webhook calling ``set_plan``.

A new workspace starts on a 14-day trial. When it ends, the workspace falls back to
the free plan: everything stays readable, only new audits and new seats are limited.
"""
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta


@dataclass(frozen=True)
class Plan:
    name: str
    invoices_per_month: int | None  # None = unlimited
    seats: int | None


PLANS: dict[str, Plan] = {
    "free": Plan("Free", 50, 2),
    "trial": Plan("Trial", 500, 10),
    "starter": Plan("Starter", 500, 5),
    "professional": Plan("Professional", 3000, 25),
    "enterprise": Plan("Enterprise", None, None),
}
TRIAL_DAYS = 14


def trial_end(now: datetime | None = None) -> datetime:
    return (now or datetime.now(UTC)) + timedelta(days=TRIAL_DAYS)


def effective_plan(plan_tier: str, trial_ends_at: datetime | None, now: datetime | None = None) -> str:
    """The plan whose limits apply now (an expired trial is the free plan)."""
    now = now or datetime.now(UTC)
    if plan_tier == "trial" and trial_ends_at is not None:
        ends = trial_ends_at if trial_ends_at.tzinfo else trial_ends_at.replace(tzinfo=UTC)
        if ends <= now:
            return "free"
    return plan_tier if plan_tier in PLANS else "free"


def month_start(now: datetime | None = None) -> datetime:
    now = now or datetime.now(UTC)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
