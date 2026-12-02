"""Database initialisation and migration (safe to run repeatedly; used by the Docker entrypoint).

  empty database            -> alembic upgrade head
  database created earlier  -> create any missing tables (all schema changes since
  by create_all, no Alembic    the baseline only ADD tables), then stamp the
  version table               baseline so later migrations apply normally
  database under Alembic    -> alembic upgrade head
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import sqlalchemy as sa  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402

import app.models  # noqa: E402,F401
from app.core.config import settings  # noqa: E402
from app.core.database import Base  # noqa: E402

BASELINE = "0001_baseline"
MIGRATION_LOCK = 7_401_220_031  # arbitrary fixed pg_advisory_lock key for schema migrations


def main() -> None:
    root = os.path.join(os.path.dirname(__file__), "..")
    config = Config(os.path.join(root, "alembic.ini"))
    config.set_main_option("script_location", os.path.join(root, "alembic"))
    engine = sa.create_engine(settings.database_sync_url)
    # Several API containers may start at once; on PostgreSQL only one migrates at a
    # time (the others wait, then find nothing left to do).
    lock = engine.connect() if engine.dialect.name == "postgresql" else None
    if lock is not None:
        lock.execute(sa.text("SELECT pg_advisory_lock(:k)"), {"k": MIGRATION_LOCK})
    try:
        tables = set(sa.inspect(engine).get_table_names())
        if tables and "alembic_version" not in tables:
            Base.metadata.create_all(engine)
            command.stamp(config, BASELINE)
            print("Existing schema brought up to the baseline and stamped.")
        command.upgrade(config, "head")
        print("Database schema is at the latest migration.")
    finally:
        if lock is not None:
            lock.execute(sa.text("SELECT pg_advisory_unlock(:k)"), {"k": MIGRATION_LOCK})
            lock.close()


if __name__ == "__main__":
    main()
