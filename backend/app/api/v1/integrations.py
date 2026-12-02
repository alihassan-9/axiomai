"""Accounting connections (/api/v1/integrations), admins only.

  GET    /integrations                    each provider: connected or not, last sync (no secrets)
  PUT    /integrations/{provider}         save credentials after a live test
  POST   /integrations/{provider}/sync    pull vendors and purchase orders now
  DELETE /integrations/{provider}         disconnect and erase the credentials
"""
import asyncio
from typing import Any, Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import CurrentUser, require_admin
from app.integrations.base import ConnectorError
from app.models import Integration
from app.services import audit_trail, integration_sync

router = APIRouter(prefix="/integrations", tags=["integrations"])
Provider = Literal["odoo", "zoho_books"]


def _ip(request: Request) -> str:
    return request.client.host if request.client else ""


def _view(provider: str, row: Integration | None) -> dict[str, Any]:
    if row is None:
        return {"provider": provider, "connected": False}
    return {"provider": provider, "connected": True, "status": row.status, "settings": integration_sync.summary(
        provider, row.config or {}), "last_sync_at": row.last_sync_at, "last_result": row.last_result or {},
            "last_error": row.last_error or ""}


async def _row(db: AsyncSession, org_id: str, provider: str) -> Integration | None:
    return (await db.execute(select(Integration).where(Integration.org_id == org_id,
                                                       Integration.provider == provider))).scalar_one_or_none()


@router.get("")
async def list_integrations(user: CurrentUser = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    return [_view(p, await _row(db, user.org_id, p)) for p in integration_sync.PROVIDERS]


@router.put("/{provider}")
async def connect(provider: Provider, request: Request, body: dict[str, Any] = Body(...),
                  user: CurrentUser = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    row = await _row(db, user.org_id, provider)
    try:
        config, info = await asyncio.to_thread(integration_sync.connect, provider, body, dict(row.config or {}) if row else {})
    except ConnectorError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    if row is None:
        row = Integration(org_id=user.org_id, provider=provider, created_by=user.id)
        db.add(row)
    row.config, row.status, row.last_error = config, "connected", ""
    await db.flush()
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="integration.connect",
                             entity="integration", entity_id=row.id, ip=_ip(request),
                             detail={"provider": provider, **integration_sync.summary(provider, config)})
    await db.commit()
    return {**_view(provider, row), "test": info}


@router.post("/{provider}/sync")
async def sync_now(provider: Provider, request: Request, user: CurrentUser = Depends(require_admin),
                   db: AsyncSession = Depends(get_db)):
    row = await _row(db, user.org_id, provider)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not connected")
    try:
        result = await integration_sync.sync(db, row, user.id, _ip(request))
    except ConnectorError as exc:
        await db.commit()  # keep the error status and the log entry
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    await db.commit()
    return result


@router.delete("/{provider}", status_code=status.HTTP_204_NO_CONTENT)
async def disconnect(provider: Provider, request: Request, user: CurrentUser = Depends(require_admin),
                     db: AsyncSession = Depends(get_db)):
    row = await _row(db, user.org_id, provider)
    if row is not None:
        await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="integration.disconnect",
                                 entity="integration", entity_id=row.id, ip=_ip(request), detail={"provider": provider})
        await db.delete(row)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
