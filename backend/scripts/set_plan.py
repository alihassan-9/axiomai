"""Change a workspace's plan (manual invoicing: run this when a customer has paid).

    python scripts/set_plan.py --list
    python scripts/set_plan.py <org_id> professional
    python scripts/set_plan.py <org_id> trial --days 30     # extend or restart a trial

Plans and their limits: app/core/plans.py. The change is written to the workspace's
tamper-evident audit log. Uses DATABASE_URL.
"""
import argparse
import asyncio
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from datetime import UTC, datetime, timedelta  # noqa: E402

from sqlalchemy import select  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402
from app.core.plans import PLANS, effective_plan  # noqa: E402
from app.models import Organisation  # noqa: E402
from app.services import audit_trail  # noqa: E402


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("org_id", nargs="?")
    parser.add_argument("plan", nargs="?", choices=sorted(PLANS))
    parser.add_argument("--days", type=int, default=14, help="trial length when setting the trial plan")
    parser.add_argument("--list", action="store_true", help="list workspaces and their plans")
    args = parser.parse_args()
    async with SessionLocal() as db:
        if args.list:
            for org in (await db.execute(select(Organisation).order_by(Organisation.created_at))).scalars():
                print(f"{org.id}  {effective_plan(org.plan_tier, org.trial_ends_at):12}  {org.name}")
            return 0
        if not (args.org_id and args.plan):
            parser.error("give an org_id and a plan, or --list")
        org = await db.get(Organisation, args.org_id)
        if org is None:
            print(f"No workspace {args.org_id}")
            return 1
        before = org.plan_tier
        org.plan_tier = args.plan
        org.trial_ends_at = datetime.now(UTC) + timedelta(days=args.days) if args.plan == "trial" else None
        await audit_trail.record(db, org_id=org.id, user_id=None, action="billing.plan_change", entity="organisation",
                                 entity_id=org.id, detail={"before": before, "after": args.plan,
                                                           "trial_ends_at": str(org.trial_ends_at or "")})
        await db.commit()
        print(f"{org.name}: {before} -> {args.plan}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
