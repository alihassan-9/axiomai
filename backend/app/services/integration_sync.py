"""Connect, test and sync a workspace's accounting system (Odoo, Zoho Books).

Calls to the customer's system are blocking HTTP and run in a thread. Records that
fail validation are skipped and counted rather than blocking the whole sync (one bad
PO in an ERP should not stop the rest), and the first few problems are reported. Every
sync, with any vendor bank account changes, goes to the activity log.
"""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.finance import POIn, VendorIn
from app.integrations.base import ConnectorError
from app.integrations.odoo import OdooConnector
from app.integrations.zoho_books import REGIONS, ZohoBooksConnector
from app.models import Integration
from app.services import audit_trail, records

PROVIDERS = ("odoo", "zoho_books")
_SAFE_FIELDS = {"odoo": ("url", "database", "username"), "zoho_books": ("region", "organization_id", "organization")}


class OdooConfigIn(BaseModel):
    url: str = Field(min_length=8, max_length=300)
    database: str = Field(min_length=1, max_length=120)
    username: str = Field(min_length=1, max_length=200)
    api_key: str = Field(default="", max_length=200)  # blank on edit keeps the stored key


class ZohoConfigIn(BaseModel):
    region: Literal[tuple(REGIONS)] = "com"  # type: ignore[valid-type]
    client_id: str = Field(min_length=5, max_length=200)
    client_secret: str = Field(default="", max_length=200)  # blank on edit keeps the stored secret
    code: str = Field(default="", max_length=300)  # one-time grant code; needed on first connect
    organization_id: str = Field(default="", max_length=40)


def summary(provider: str, config: dict[str, Any]) -> dict[str, Any]:
    """What may be shown back: never a key, secret or token."""
    return {k: config.get(k, "") for k in _SAFE_FIELDS[provider]}


def connect(provider: str, body: dict[str, Any], stored: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Validate, test against the customer's system, and return (config to store, info)."""
    try:
        if provider == "odoo":
            data = OdooConfigIn(**body)
            config = {"url": data.url, "database": data.database, "username": data.username,
                      "api_key": data.api_key or stored.get("api_key", "")}
            if not config["api_key"]:
                raise ConnectorError("Enter an API key")
            connector = OdooConnector(config)
            info = connector.test()
            config["url"] = connector.url
            return config, info
        data = ZohoConfigIn(**body)
        same_client = data.client_id == stored.get("client_id")
        config = {"region": data.region, "client_id": data.client_id,
                  "client_secret": data.client_secret or (stored.get("client_secret", "") if same_client else ""),
                  "refresh_token": stored.get("refresh_token", "") if same_client and data.region == stored.get("region")
                  else "", "organization_id": data.organization_id}
        connector = ZohoBooksConnector(config)
        if data.code:
            connector.exchange_code(data.code)
        info = connector.test()
        config.update(refresh_token=connector.refresh_token, organization_id=connector.organization_id,
                      organization=info.get("organization", ""))
        return config, info
    except ValidationError as exc:
        first = exc.errors()[0]
        raise ConnectorError(f"{'.'.join(map(str, first['loc']))}: {first['msg']}") from exc


def fetch(provider: str, config: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    connector = OdooConnector(config) if provider == "odoo" else ZohoBooksConnector(config)
    return {"vendors": connector.vendors(), "purchase-orders": connector.purchase_orders()}


def _validate(kind: str, rows: list[dict[str, Any]]) -> tuple[list[Any], list[str]]:
    model = VendorIn if kind == "vendors" else POIn
    items, problems = [], []
    for row in rows:
        try:
            items.append(model(**row))
        except ValidationError as exc:
            label = row.get("name") or row.get("po_number") or "record"
            problems.append(f"{kind} {str(label)[:60]}: {exc.errors()[0]['msg']}")
    return items, problems


async def sync(db: AsyncSession, integration: Integration, user_id: str | None, ip: str = "") -> dict[str, Any]:
    started = datetime.now(UTC)
    try:
        data = await asyncio.to_thread(fetch, integration.provider, dict(integration.config or {}))
    except ConnectorError as exc:
        integration.status, integration.last_error, integration.last_sync_at = "error", str(exc), started
        await audit_trail.record(db, org_id=integration.org_id, user_id=user_id, action="integration.sync_failed",
                                 entity="integration", entity_id=integration.id, ip=ip,
                                 detail={"provider": integration.provider, "error": str(exc)})
        raise
    result: dict[str, Any] = {"skipped_invalid": 0, "problems": [], "vendor_bank_changes": []}
    for kind in ("vendors", "purchase-orders"):
        items, problems = _validate(kind, data[kind])
        saved = await records.upsert(db, integration.org_id, kind, items)
        result[kind] = {"created": saved["created"], "updated": saved["updated"]}
        result["vendor_bank_changes"] += saved["vendor_bank_changes"]
        result["skipped_invalid"] += len(problems)
        result["problems"] += problems
    result["problems"] = result["problems"][:10]
    integration.status, integration.last_error = "connected", ""
    integration.last_sync_at, integration.last_result = started, result
    await audit_trail.record(db, org_id=integration.org_id, user_id=user_id, action="integration.sync",
                             entity="integration", entity_id=integration.id, ip=ip,
                             detail={"provider": integration.provider, **result})
    return result
