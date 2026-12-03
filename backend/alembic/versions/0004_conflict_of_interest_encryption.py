"""employee register for conflict-of-interest checks; encrypt findings, reviews and log detail

Revision ID: 0004_conflict_encryption
Revises: 0003_email_intake
Create Date: 2026-11-30

- employees: staff register (name, code, tax ID and bank account encrypted at rest)
- encrypted columns become TEXT: violations.explanation, violations.detail_json,
  reviews.reasons, reviews.notes, audit_log.detail. They quote amounts, vendor
  names and bank account numbers. Existing plain values stay readable; run
  scripts/encrypt_at_rest.py to encrypt them at once (audit_log rows are
  append-only on PostgreSQL, so earlier log rows stay as written).

Each step checks the live schema first, as in 0002, because scripts/init_db.py may
already have created the new objects with create_all.
"""
import sqlalchemy as sa
from alembic import op

revision = "0004_conflict_encryption"
down_revision = "0003_email_intake"
branch_labels = None
depends_on = None

_TO_TEXT = (("violations", "explanation", sa.Text()), ("violations", "detail_json", sa.JSON()),
            ("reviews", "reasons", sa.JSON()), ("reviews", "notes", sa.Text()),
            ("audit_log", "detail", sa.JSON()))


def _inspector():
    return sa.inspect(op.get_bind())


def upgrade() -> None:
    if "employees" not in _inspector().get_table_names():
        op.create_table(
            "employees",
            sa.Column("id", sa.String(length=32), nullable=False),
            sa.Column("org_id", sa.String(length=32), nullable=False),
            sa.Column("name", sa.String(length=255), nullable=False),
            sa.Column("employee_code", sa.String(length=64), nullable=False),
            sa.Column("tax_id", sa.Text(), nullable=False),
            sa.Column("bank_account", sa.Text(), nullable=False),
            sa.Column("active", sa.Boolean(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"),
                      nullable=False),
            sa.ForeignKeyConstraint(["org_id"], ["organisations.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_employees_org_id", "employees", ["org_id"], unique=False)

    for table, column, old in _TO_TEXT:
        current = {c["name"]: c for c in _inspector().get_columns(table)}[column]
        if isinstance(current["type"], sa.Text) and isinstance(old, sa.JSON):
            continue  # already TEXT (created by create_all)
        if isinstance(old, sa.Text):
            continue  # TEXT already: the encrypted value fits as it is
        with op.batch_alter_table(table) as batch:
            batch.alter_column(column, existing_type=old, type_=sa.Text(), existing_nullable=False,
                               postgresql_using=f"{column}::text")


def downgrade() -> None:
    # Only possible while the values are still plain text (before any were encrypted).
    for table, column, old in _TO_TEXT:
        if isinstance(old, sa.JSON):
            with op.batch_alter_table(table) as batch:
                batch.alter_column(column, existing_type=sa.Text(), type_=old, existing_nullable=False,
                                   postgresql_using=f"{column}::json")
    op.drop_index("ix_employees_org_id", table_name="employees")
    op.drop_table("employees")
