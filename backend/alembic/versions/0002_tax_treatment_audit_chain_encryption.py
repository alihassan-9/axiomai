"""tax treatment, tamper-evident audit log, encryption at rest, forced password change

Revision ID: 0002_controls_security
Revises: 0001_baseline
Create Date: 2026-11-29

- tax_rules.treatment (standard | exempt | zero_rated | reverse_charge)
- audit_log.seq / prev_hash / entry_hash and the audit_chain_heads table
- users.must_change_password
- encrypted columns become TEXT: audits.findings_json, extractions.raw_json,
  vendors.tax_id, vendors.bank_account (existing plain values stay readable and are
  encrypted when next saved, or at once with scripts/encrypt_at_rest.py)
- PostgreSQL only: a trigger that rejects UPDATE and DELETE on audit_log

Each step checks the live schema first, because scripts/init_db.py may already
have created new tables with create_all on databases that predate Alembic.
"""
import sqlalchemy as sa
from alembic import op

revision = "0002_controls_security"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None

_APPEND_ONLY = """
CREATE OR REPLACE FUNCTION audit_log_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'audit_log is append-only: % is not allowed', TG_OP;
END;
$$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS audit_log_append_only ON audit_log;
CREATE TRIGGER audit_log_append_only BEFORE UPDATE OR DELETE ON audit_log
    FOR EACH ROW EXECUTE FUNCTION audit_log_append_only();
"""


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _indexes(table: str) -> set[str]:
    return {i["name"] for i in sa.inspect(op.get_bind()).get_indexes(table)}


def upgrade() -> None:
    if "treatment" not in _columns("tax_rules"):
        op.add_column("tax_rules", sa.Column("treatment", sa.String(length=20), server_default="standard",
                                             nullable=False))
    if "must_change_password" not in _columns("users"):
        op.add_column("users", sa.Column("must_change_password", sa.Boolean(), server_default=sa.false(),
                                         nullable=False))

    existing = _columns("audit_log")
    with op.batch_alter_table("audit_log") as batch:
        if "seq" not in existing:
            batch.add_column(sa.Column("seq", sa.Integer(), nullable=True))
        if "prev_hash" not in existing:
            batch.add_column(sa.Column("prev_hash", sa.String(length=64), server_default="", nullable=False))
        if "entry_hash" not in existing:
            batch.add_column(sa.Column("entry_hash", sa.String(length=64), server_default="", nullable=False))
    if "ix_audit_log_org_seq" not in _indexes("audit_log"):
        op.create_index("ix_audit_log_org_seq", "audit_log", ["org_id", "seq"], unique=False)
    if "audit_chain_heads" not in _tables():
        op.create_table("audit_chain_heads",
                        sa.Column("chain", sa.String(length=32), nullable=False),
                        sa.Column("seq", sa.Integer(), nullable=False),
                        sa.Column("last_hash", sa.String(length=64), nullable=False),
                        sa.PrimaryKeyConstraint("chain"))

    for table, column, old in (("audits", "findings_json", sa.JSON()), ("extractions", "raw_json", sa.JSON()),
                               ("vendors", "tax_id", sa.String(length=64)),
                               ("vendors", "bank_account", sa.String(length=64))):
        with op.batch_alter_table(table) as batch:
            batch.alter_column(column, existing_type=old, type_=sa.Text(), existing_nullable=False,
                               postgresql_using=f"{column}::text")

    if op.get_bind().dialect.name == "postgresql":
        op.execute(_APPEND_ONLY)


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS audit_log_append_only ON audit_log;"
                   "DROP FUNCTION IF EXISTS audit_log_append_only();")
    # Only possible while the values are still plain text (before any were encrypted).
    for table, column, new in (("audits", "findings_json", sa.JSON()), ("extractions", "raw_json", sa.JSON()),
                               ("vendors", "tax_id", sa.String(length=64)),
                               ("vendors", "bank_account", sa.String(length=64))):
        with op.batch_alter_table(table) as batch:
            batch.alter_column(column, existing_type=sa.Text(), type_=new, existing_nullable=False,
                               postgresql_using=f"{column}::json" if isinstance(new, sa.JSON) else None)
    op.drop_table("audit_chain_heads")
    op.drop_index("ix_audit_log_org_seq", table_name="audit_log")
    with op.batch_alter_table("audit_log") as batch:
        batch.drop_column("entry_hash")
        batch.drop_column("prev_hash")
        batch.drop_column("seq")
    op.drop_column("users", "must_change_password")
    op.drop_column("tax_rules", "treatment")
