"""online payments: Paddle subscription on the workspace

Revision ID: 0006_online_billing
Revises: 0005_2fa_sessions_plans
Create Date: 2026-12-02

- organisations: billing_subscription_id, billing_status, billing_event_at
  (see app/services/billing.py)

Each step checks the live schema first, as in 0002.
"""
import sqlalchemy as sa
from alembic import op

revision = "0006_online_billing"
down_revision = "0005_2fa_sessions_plans"
branch_labels = None
depends_on = None

_ORG_COLUMNS = (
    sa.Column("billing_subscription_id", sa.String(64), nullable=True),
    sa.Column("billing_status", sa.String(32), server_default="", nullable=False),
    sa.Column("billing_event_at", sa.DateTime(timezone=True), nullable=True),
)


def upgrade() -> None:
    existing = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("organisations")}
    missing = [c for c in _ORG_COLUMNS if c.name not in existing]
    if missing:
        with op.batch_alter_table("organisations") as batch:
            for column in missing:
                batch.add_column(column.copy())


def downgrade() -> None:
    with op.batch_alter_table("organisations") as batch:
        for column in reversed(_ORG_COLUMNS):
            batch.drop_column(column.name)
