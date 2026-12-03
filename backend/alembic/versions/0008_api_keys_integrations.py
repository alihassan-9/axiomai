"""workspace API keys and accounting integrations

Revision ID: 0008_api_keys_integrations
Revises: 0007_money_recovery
Create Date: 2026-12-03

- api_keys: hashed workspace keys for systems (Zapier, Make, n8n, scripts)
- integrations: per-workspace connections to Odoo and Zoho Books (credentials encrypted
  by the application)
"""
import sqlalchemy as sa
from alembic import op

revision = "0008_api_keys_integrations"
down_revision = "0007_money_recovery"
branch_labels = None
depends_on = None


def upgrade() -> None:
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    if "api_keys" not in existing:
        op.create_table(
            "api_keys",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("org_id", sa.String(32), sa.ForeignKey("organisations.id"), nullable=False),
            sa.Column("name", sa.String(100), nullable=False),
            sa.Column("prefix", sa.String(20), nullable=False),
            sa.Column("key_hash", sa.String(64), nullable=False),
            sa.Column("scopes", sa.JSON(), nullable=False),
            sa.Column("created_by", sa.String(32), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index("ix_api_keys_org_id", "api_keys", ["org_id"])
        op.create_index("ix_api_keys_prefix", "api_keys", ["prefix"], unique=True)
    if "integrations" not in existing:
        op.create_table(
            "integrations",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("org_id", sa.String(32), sa.ForeignKey("organisations.id"), nullable=False),
            sa.Column("provider", sa.String(30), nullable=False),
            sa.Column("config", sa.Text(), nullable=False),  # encrypted JSON
            sa.Column("status", sa.String(20), nullable=False),
            sa.Column("last_sync_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_result", sa.JSON(), nullable=False),
            sa.Column("last_error", sa.Text(), nullable=False),
            sa.Column("created_by", sa.String(32), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.UniqueConstraint("org_id", "provider", name="uq_integrations_org_provider"),
        )
        op.create_index("ix_integrations_org_id", "integrations", ["org_id"])


def downgrade() -> None:
    op.drop_index("ix_integrations_org_id", table_name="integrations")
    op.drop_table("integrations")
    op.drop_index("ix_api_keys_prefix", table_name="api_keys")
    op.drop_index("ix_api_keys_org_id", table_name="api_keys")
    op.drop_table("api_keys")
