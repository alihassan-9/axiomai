"""Encrypt existing data at rest, or re-encrypt it after a key rotation.

Rows and files written before encryption was enabled are still readable (they carry
no marker), but stay in plain text until saved again. This script saves every
encrypted column and every stored document file with the first key of
DATA_ENCRYPTION_KEYS. Run it once after enabling encryption, and again after putting
a new key first; then the old key can be removed.

    python scripts/encrypt_at_rest.py            # do it
    python scripts/encrypt_at_rest.py --dry-run  # count what would change

Safe to run repeatedly. Uses DATABASE_SYNC_URL.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import sqlalchemy as sa  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402
from sqlalchemy.orm.attributes import flag_modified  # noqa: E402

from app.core import crypto  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.models import Audit, Document, Employee, Extraction, Review, Vendor, Violation  # noqa: E402
from app.services.storage import storage  # noqa: E402

# audit_log.detail is encrypted for new rows only: the log is append-only, so earlier
# rows are not rewritten (that would break the tamper-evident chain's guarantee).
COLUMNS = ((Vendor, ("tax_id", "bank_account")), (Employee, ("tax_id", "bank_account")),
           (Audit, ("findings_json",)), (Extraction, ("raw_json",)),
           (Violation, ("explanation", "detail_json")), (Review, ("reasons", "notes")))
BATCH = 500


def resave_columns(db: Session, dry_run: bool) -> dict[str, int]:
    counts: dict[str, int] = {}
    for model, fields in COLUMNS:
        n = 0
        for offset in range(0, db.scalar(sa.select(sa.func.count()).select_from(model)) or 0, BATCH):
            rows = db.execute(sa.select(model).order_by(model.id).offset(offset).limit(BATCH)).scalars().all()
            for row in rows:
                for field in fields:
                    flag_modified(row, field)  # loaded decrypted; written back with the first key
                n += 1
            if not dry_run:
                db.commit()
        counts[model.__tablename__] = n
    return counts


def resave_files(db: Session, dry_run: bool) -> tuple[int, int]:
    done = missing = 0
    for doc in db.execute(sa.select(Document)).scalars():
        try:
            raw = storage.download_raw(doc.s3_key)
        except Exception:  # noqa: BLE001 - missing files are reported, not fatal
            missing += 1
            continue
        if not dry_run:
            storage.upload_raw(doc.s3_key, crypto.encrypt_bytes(crypto.decrypt_bytes(raw)), doc.content_type)
        done += 1
    return done, missing


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if not settings.data_encryption_keys and settings.environment != "development":
        print("DATA_ENCRYPTION_KEYS is not set")
        return 1
    engine = sa.create_engine(settings.database_sync_url)
    with Session(engine) as db:
        counts = resave_columns(db, args.dry_run)
        files, missing = resave_files(db, args.dry_run)
        if args.dry_run:
            db.rollback()
    verb = "would re-encrypt" if args.dry_run else "re-encrypted"
    print(f"{verb}: " + ", ".join(f"{t} {n} row(s)" for t, n in counts.items())
          + f", {files} file(s); {missing} file(s) missing from storage")
    return 0


if __name__ == "__main__":
    sys.exit(main())
