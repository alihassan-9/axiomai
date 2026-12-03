"""System audit trail: every data mutation is recorded, in a tamper-evident chain.

Each organisation's entries form a hash chain. An entry stores its sequence number,
the hash of the entry before it and its own hash:

    entry_hash = HMAC-SHA256(AUDIT_LOG_HMAC_KEY, canonical JSON of
                 seq, prev_hash, org_id, user_id, action, entity, entity_id, ip, detail, timestamp)

Changing, deleting or inserting an entry breaks the chain from that point, and
because the hash is keyed, someone with write access to the database alone cannot
recompute a valid chain. ``verify_chain`` walks a chain and reports the first break.
On PostgreSQL the migration also installs a trigger that rejects UPDATE and DELETE
on audit_log, so the API is not the only line of defence.

Writers are serialised per organisation by updating the chain head row first (a
row lock on PostgreSQL, the database write lock on SQLite), so two concurrent
requests can never extend the chain from the same entry. The lock is held until the
request's transaction commits.
"""
import hashlib
import hmac
import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import audit_log_key
from app.models import AuditChainHead, AuditLog

SYSTEM_CHAIN = "_system"


def _timestamp(value: datetime) -> str:
    if value.tzinfo is None:  # SQLite returns naive datetimes; they were written as UTC
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")


def entry_hash(*, seq: int, prev_hash: str, org_id: str | None, user_id: str | None, action: str,
               entity: str, entity_id: str, ip: str, detail: dict[str, Any], timestamp: datetime) -> str:
    payload = json.dumps({"seq": seq, "prev": prev_hash, "org": org_id, "user": user_id, "action": action,
                          "entity": entity, "entity_id": entity_id, "ip": ip, "detail": detail,
                          "ts": _timestamp(timestamp)}, sort_keys=True, separators=(",", ":"), default=str)
    return hmac.new(audit_log_key(), payload.encode("utf-8"), hashlib.sha256).hexdigest()


def hash_of(row: AuditLog) -> str:
    return entry_hash(seq=row.seq, prev_hash=row.prev_hash or "", org_id=row.org_id, user_id=row.user_id,
                      action=row.action, entity=row.entity or "", entity_id=row.entity_id or "",
                      ip=row.ip_address or "", detail=row.detail or {}, timestamp=row.timestamp)


async def _claim_next(db: AsyncSession, chain: str) -> tuple[int, str]:
    """Lock the chain head and return (next seq, previous hash)."""
    bumped = await db.execute(update(AuditChainHead).where(AuditChainHead.chain == chain)
                              .values(seq=AuditChainHead.seq + 1))
    if bumped.rowcount == 0:
        try:
            async with db.begin_nested():
                db.add(AuditChainHead(chain=chain, seq=1, last_hash=""))
                await db.flush()
        except IntegrityError:  # another request created the head first: extend it instead
            await db.execute(update(AuditChainHead).where(AuditChainHead.chain == chain)
                             .values(seq=AuditChainHead.seq + 1))
    head = (await db.execute(select(AuditChainHead).where(AuditChainHead.chain == chain)
                             .execution_options(populate_existing=True))).scalar_one()
    return head.seq, head.last_hash


async def record(db: AsyncSession, *, org_id: str | None, user_id: str | None, action: str,
                 entity: str = "", entity_id: str = "", ip: str = "",
                 detail: dict[str, Any] | None = None) -> None:
    chain = org_id or SYSTEM_CHAIN
    seq, prev = await _claim_next(db, chain)
    # Round-trip through JSON so the hash covers exactly what the column will return.
    detail = json.loads(json.dumps(detail or {}, default=str))
    now = datetime.now(UTC)
    digest = entry_hash(seq=seq, prev_hash=prev, org_id=org_id, user_id=user_id, action=action, entity=entity,
                        entity_id=entity_id, ip=ip, detail=detail, timestamp=now)
    db.add(AuditLog(org_id=org_id, user_id=user_id, action=action, entity=entity, entity_id=entity_id,
                    ip_address=ip, detail=detail, timestamp=now, seq=seq, prev_hash=prev, entry_hash=digest))
    await db.execute(update(AuditChainHead).where(AuditChainHead.chain == chain).values(last_hash=digest))
    await db.flush()


async def verify_chain(db: AsyncSession, org_id: str | None) -> dict[str, Any]:
    """Recompute an organisation's chain. Reports the first break, if any."""
    rows = (await db.execute(select(AuditLog).where(
        AuditLog.org_id == org_id if org_id is not None else AuditLog.org_id.is_(None))
        .order_by(AuditLog.seq.asc().nulls_first(), AuditLog.timestamp.asc()))).scalars().all()
    legacy = [r for r in rows if r.seq is None]
    chained = [r for r in rows if r.seq is not None]
    head = (await db.execute(select(AuditChainHead).where(
        AuditChainHead.chain == (org_id or SYSTEM_CHAIN)))).scalar_one_or_none()
    result: dict[str, Any] = {"valid": True, "entries_checked": len(chained), "legacy_unchained": len(legacy),
                              "head_seq": head.seq if head else 0, "first_break": None}

    def broken(row: AuditLog | None, seq: int, reason: str) -> dict[str, Any]:
        result["valid"] = False
        result["first_break"] = {"seq": seq, "entry_id": row.id if row else None, "reason": reason}
        return result

    prev_hash, expected_seq = "", 1
    for row in chained:
        if row.seq != expected_seq:
            return broken(row, expected_seq, f"entry {expected_seq} is missing (found {row.seq} next)")
        if (row.prev_hash or "") != prev_hash:
            return broken(row, row.seq, "link to the previous entry does not match")
        if not hmac.compare_digest(row.entry_hash or "", hash_of(row)):
            return broken(row, row.seq, "entry content does not match its hash (altered)")
        prev_hash, expected_seq = row.entry_hash, expected_seq + 1
    if head is not None:
        if head.seq != len(chained):
            return broken(None, len(chained) + 1, f"chain head is at {head.seq} but {len(chained)} entries exist "
                                                  f"(entries removed from the end)")
        if head.last_hash != prev_hash:
            return broken(None, head.seq, "chain head does not match the last entry")
    return result
