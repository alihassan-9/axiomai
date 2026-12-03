"""two-factor sign-in, session versions, plans and trial

Revision ID: 0005_2fa_sessions_plans
Revises: 0004_conflict_encryption
Create Date: 2026-12-01

- users: totp_secret (encrypted), totp_enabled, totp_last_step, recovery_codes
  (encrypted list of SHA-256 hashes), session_version (in every token; bumped on
  password change or reset to sign the user out everywhere)
- organisations: trial_ends_at, require_2fa
- workspaces created before plans existed were on "free"; they move to "trial" with
  no end date (grandfathered) so nobody is suddenly limited by this upgrade

Each step checks the live schema first, as in 0002.
"""
import sqlalchemy as sa
from alembic import op

revision = "0005_2fa_sessions_plans"
down_revision = "0004_conflict_encryption"
branch_labels = None
depends_on = None

_USER_COLUMNS = (
    sa.Column("totp_secret", sa.Text(), server_default="", nullable=False),
    sa.Column("totp_enabled", sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column("totp_last_step", sa.Integer(), server_default="0", nullable=False),
    sa.Column("recovery_codes", sa.Text(), server_default="[]", nullable=False),
    sa.Column("session_version", sa.Integer(), server_default="0", nullable=False),
)
_ORG_COLUMNS = (
    sa.Column("trial_ends_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("require_2fa", sa.Boolean(), server_default=sa.false(), nullable=False),
)


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    for table, columns in (("users", _USER_COLUMNS), ("organisations", _ORG_COLUMNS)):
        existing = _columns(table)
        missing = [c for c in columns if c.name not in existing]
        if missing:
            with op.batch_alter_table(table) as batch:
                for column in missing:
                    batch.add_column(column.copy())
    op.execute("UPDATE organisations SET plan_tier = 'trial' WHERE plan_tier = 'free' AND trial_ends_at IS NULL")


def downgrade() -> None:
    with op.batch_alter_table("organisations") as batch:
        batch.drop_column("require_2fa")
        batch.drop_column("trial_ends_at")
    with op.batch_alter_table("users") as batch:
        for column in reversed(_USER_COLUMNS):
            batch.drop_column(column.name)
