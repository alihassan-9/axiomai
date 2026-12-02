"""Workspace API keys: how systems (Zapier, Make, n8n, scripts) talk to Axiom.

A key looks like ``axk_1a2b3c4d_<43 random characters>``. Only its SHA-256 hash is
stored; it is shown once, when an admin creates it. The ``axk_1a2b3c4d`` prefix finds
the stored row and is safe to display. Keys carry scopes (what they may do), belong to
one workspace, can be revoked at any time, and can never act as a person: they reach
only the ``/inbound`` endpoints, never user, admin or billing routes.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ApiKey

SCOPES = {
    "invoices:write": "Send invoices to be checked",
    "records:write": "Send vendors, purchase orders and goods receipts",
    "audits:read": "Read audit results",
}
_FORMAT = re.compile(r"^(axk_[0-9a-f]{8})_[A-Za-z0-9_-]{40,}$")
MAX_KEYS_PER_WORKSPACE = 20


@dataclass(frozen=True)
class ApiPrincipal:
    key_id: str
    org_id: str
    name: str
    prefix: str
    scopes: frozenset[str]


def hash_key(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def generate() -> tuple[str, str, str]:
    """(full key, prefix, hash)."""
    prefix = f"axk_{secrets.token_hex(4)}"
    raw = f"{prefix}_{secrets.token_urlsafe(32)}"
    return raw, prefix, hash_key(raw)


def prefix_of(raw: str) -> str | None:
    match = _FORMAT.match(raw or "")
    return match.group(1) if match else None


async def authenticate(db: AsyncSession, raw: str) -> ApiPrincipal | None:
    prefix = prefix_of(raw)
    if prefix is None:
        return None
    key = (await db.execute(select(ApiKey).where(ApiKey.prefix == prefix))).scalar_one_or_none()
    if key is None or key.revoked_at is not None or not hmac.compare_digest(key.key_hash, hash_key(raw)):
        return None
    now = datetime.now(UTC)
    last = key.last_used_at if key.last_used_at is None or key.last_used_at.tzinfo else \
        key.last_used_at.replace(tzinfo=UTC)
    if last is None or now - last > timedelta(minutes=1):  # one write a minute, not one per request
        key.last_used_at = now
    return ApiPrincipal(key_id=key.id, org_id=key.org_id, name=key.name, prefix=key.prefix,
                        scopes=frozenset(key.scopes or []))
