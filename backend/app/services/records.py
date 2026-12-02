"""Saving master data (vendors, purchase orders, goods receipts, staff) from any source.

One path for every way records arrive: CSV import, the workspace API (API keys) and
accounting connectors (Odoo, Zoho Books). Items are already validated (the Pydantic
models in ``app.api.v1.finance``). Re-sending updates instead of duplicating: vendors
match on name, POs on PO number, staff on employee code (else name); a receipt
already recorded is skipped. A changed vendor bank account is returned with masked
before and after values, so the caller logs it: an import is as much a fraud route as
a manual edit.
"""
from __future__ import annotations

from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.finance.controls import mask
from app.finance.text import normalize_name, normalize_reference
from app.models import Employee, GoodsReceipt, PurchaseOrder, Vendor

Kind = Literal["vendors", "purchase-orders", "receipts", "employees"]


async def upsert(db: AsyncSession, org_id: str, kind: Kind, items: list[Any]) -> dict[str, Any]:
    created = updated = skipped = 0
    bank_changes: list[dict[str, str]] = []
    if kind == "vendors":
        existing = {v.normalized_name: v for v in (await db.execute(
            select(Vendor).where(Vendor.org_id == org_id))).scalars()}
        for item in items:
            key = normalize_name(item.name)
            values = {**item.model_dump(), "country": item.country.upper(), "currency": item.currency.upper()}
            vendor = existing.get(key)
            if vendor is None:
                vendor = Vendor(org_id=org_id, normalized_name=key, **values)
                db.add(vendor)
                existing[key] = vendor
                created += 1
                continue
            if values["bank_account"] and normalize_reference(values["bank_account"]) != normalize_reference(vendor.bank_account):
                bank_changes.append({"vendor": vendor.name, "before": mask(vendor.bank_account) if vendor.bank_account else "",
                                     "after": mask(values["bank_account"])})
            for field, value in values.items():
                if value or field == "status":  # a blank cell keeps the stored value
                    setattr(vendor, field, value)
            updated += 1
    elif kind == "purchase-orders":
        existing = {normalize_reference(p.po_number): p for p in (await db.execute(
            select(PurchaseOrder).where(PurchaseOrder.org_id == org_id))).scalars()}
        for item in items:
            values = {**item.model_dump(), "currency": item.currency.upper()}
            po = existing.get(normalize_reference(item.po_number))
            if po is None:
                po = PurchaseOrder(org_id=org_id, **values)
                db.add(po)
                existing[normalize_reference(item.po_number)] = po
                created += 1
            else:
                for field, value in values.items():
                    setattr(po, field, value)
                updated += 1
    elif kind == "receipts":
        seen = {(normalize_reference(r.po_number), normalize_reference(r.receipt_number)) for r in (await db.execute(
            select(GoodsReceipt).where(GoodsReceipt.org_id == org_id))).scalars()}
        for item in items:
            key = (normalize_reference(item.po_number), normalize_reference(item.receipt_number))
            if item.receipt_number and key in seen:
                skipped += 1  # already recorded: importing it twice would double the quantity received
                continue
            db.add(GoodsReceipt(org_id=org_id, **item.model_dump()))
            seen.add(key)
            created += 1
    else:
        rows = (await db.execute(select(Employee).where(Employee.org_id == org_id))).scalars().all()
        by_code = {e.employee_code.strip().lower(): e for e in rows if e.employee_code}
        by_name = {normalize_name(e.name): e for e in rows}
        for item in items:
            employee = (by_code.get(item.employee_code.strip().lower()) if item.employee_code
                        else by_name.get(normalize_name(item.name)))
            if employee is None:
                employee = Employee(org_id=org_id, **item.model_dump())
                db.add(employee)
                created += 1
            else:
                for field, value in item.model_dump().items():
                    if value or field == "active":
                        setattr(employee, field, value)
                updated += 1
    await db.flush()
    return {"created": created, "updated": updated, "skipped": skipped, "vendor_bank_changes": bank_changes}
