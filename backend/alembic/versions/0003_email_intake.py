"""email intake: workspace forwarding address and received-email log

Revision ID: 0003_email_intake
Revises: 0002_controls_security
Create Date: 2026-11-30

- organisations.inbound_token (unique): secret part of the forwarding address
- inbound_emails: one row per received email, unique per (org_id, message_id)
- documents.uploaded_by and audits.triggered_by become nullable: invoices that arrive
  by email were not uploaded or started by any user, so none is credited

Each step checks the live schema first, as in 0002, because scripts/init_db.py may
already have created the new objects with create_all.
"""
import sqlalchemy as sa
from alembic import op

revision = "0003_email_intake"
down_revision = "0002_controls_security"
branch_labels = None
depends_on = None


def _inspector():
    return sa.inspect(op.get_bind())


def _columns(table: str) -> dict[str, dict]:
    return {c["name"]: c for c in _inspector().get_columns(table)}


def upgrade() -> None:
    if "inbound_token" not in _columns("organisations"):
        with op.batch_alter_table("organisations") as batch:
            batch.add_column(sa.Column("inbound_token", sa.String(length=32), nullable=True))
            batch.create_index("ix_organisations_inbound_token", ["inbound_token"], unique=True)

    if "inbound_emails" not in _inspector().get_table_names():
        op.create_table(
            "inbound_emails",
            sa.Column("id", sa.String(length=32), nullable=False),
            sa.Column("org_id", sa.String(length=32), sa.ForeignKey("organisations.id"), nullable=False),
            sa.Column("message_id", sa.String(length=255), nullable=False),
            sa.Column("sender", sa.String(length=320), nullable=False, server_default=""),
            sa.Column("subject", sa.String(length=500), nullable=False, server_default=""),
            sa.Column("status", sa.String(length=20), nullable=False, server_default="processed"),
            sa.Column("accepted", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("rejected", sa.JSON(), nullable=False),
            sa.Column("audit_ids", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("org_id", "message_id", name="uq_inbound_emails_org_message"),
        )
        op.create_index("ix_inbound_emails_org_id", "inbound_emails", ["org_id"], unique=False)

    for table, column in (("documents", "uploaded_by"), ("audits", "triggered_by")):
        if not _columns(table)[column]["nullable"]:
            with op.batch_alter_table(table) as batch:
                batch.alter_column(column, existing_type=sa.String(length=32), nullable=True)


def downgrade() -> None:
    # uploaded_by / triggered_by stay nullable: rows created by email intake have no user,
    # and forcing NOT NULL back would fail on them or require deleting customer documents.
    op.drop_index("ix_inbound_emails_org_id", table_name="inbound_emails")
    op.drop_table("inbound_emails")
    with op.batch_alter_table("organisations") as batch:
        batch.drop_index("ix_organisations_inbound_token")
        batch.drop_column("inbound_token")
