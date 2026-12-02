"""money recovery tracking on documents

Revision ID: 0007_money_recovery
Revises: 0006_online_billing
Create Date: 2026-12-03

- documents: recovery_status, recovered_amount, recovery_note (encrypted),
  recovery_updated_at: what happened to the overcharge Axiom found on an invoice

Each step checks the live schema first, as in 0002.
"""
import sqlalchemy as sa
from alembic import op

revision = "0007_money_recovery"
down_revision = "0006_online_billing"
branch_labels = None
depends_on = None

_COLUMNS = (
    sa.Column("recovery_status", sa.String(20), server_default="", nullable=False),
    sa.Column("recovered_amount", sa.Float(), server_default="0", nullable=False),
    sa.Column("recovery_note", sa.Text(), server_default="", nullable=False),  # encrypted by the app
    sa.Column("recovery_updated_at", sa.DateTime(timezone=True), nullable=True),
)


def upgrade() -> None:
    existing = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("documents")}
    missing = [c for c in _COLUMNS if c.name not in existing]
    if missing:
        with op.batch_alter_table("documents") as batch:
            for column in missing:
                batch.add_column(column.copy())


def downgrade() -> None:
    with op.batch_alter_table("documents") as batch:
        for column in reversed(_COLUMNS):
            batch.drop_column(column.name)
