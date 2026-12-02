"""Bulk import of master data from CSV (/api/v1/finance/import/{kind}).

Every accounting system (QuickBooks, Xero, Odoo, Tally, SAP, Zoho, Excel) can export
CSV, so this is the universal way in until direct connections exist. All rows are
validated first; if any row is wrong nothing is imported and every problem is
listed by row number, so a half-imported file never needs cleaning up.

Columns (header names are case-insensitive; common alternatives are accepted):
  vendors          name, tax_id, bank_account, country, currency, status
  purchase-orders  po_number, vendor_name, currency, order_date, status, description, quantity, unit_price
                   (one row per PO line; rows with the same po_number form one PO)
  receipts         po_number, receipt_number, received_date, description, quantity
                   (one row per received line; grouped by po_number + receipt_number)
  employees        name, employee_code, tax_id, bank_account, active   (admins only)

Re-importing updates instead of duplicating: vendors match on name, POs on PO number,
employees on employee code (else name); a receipt already recorded is skipped.
A changed vendor bank account is logged with its before and after values, because
an import is as much a fraud route as a manual edit.
"""
import csv
import io
from collections import OrderedDict
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, status
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.finance import EmployeeIn, POIn, ReceiptIn, VendorIn, _ip
from app.core.database import get_db
from app.core.deps import CurrentUser, require_analyst
from app.finance.controls import mask
from app.finance.text import normalize_name, normalize_reference
from app.models import Employee, GoodsReceipt, PurchaseOrder, UserRole, Vendor
from app.services import audit_trail

router = APIRouter(prefix="/finance/import", tags=["finance"])

MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 20000
_ALIASES = {
    "vendor": "name", "vendor_name": "vendor_name", "supplier": "vendor_name", "supplier_name": "vendor_name",
    "iban": "bank_account", "account_number": "bank_account", "bank_account_number": "bank_account",
    "ntn": "tax_id", "vat_number": "tax_id", "tax_number": "tax_id", "gstin": "tax_id", "ein": "tax_id",
    "cnic": "tax_id", "national_id": "tax_id",
    "po": "po_number", "po_no": "po_number", "purchase_order": "po_number",
    "qty": "quantity", "price": "unit_price", "rate": "unit_price", "item": "description",
    "grn": "receipt_number", "grn_number": "receipt_number", "receipt_no": "receipt_number",
    "employee_id": "employee_code", "staff_id": "employee_code", "full_name": "name",
}
Kind = Literal["vendors", "purchase-orders", "receipts", "employees"]


def _read_rows(data: bytes) -> list[dict[str, str]]:
    if len(data) > MAX_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "CSV files are limited to 5 MB")
    for encoding in ("utf-8-sig", "cp1252"):  # Excel on Windows often saves cp1252
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The file is not a readable CSV")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The CSV has no header row")
    rows = []
    for raw in reader:
        row = {}
        for key, value in raw.items():
            if key is None:
                continue
            name = "_".join(key.strip().lower().replace("-", " ").split())
            row[_ALIASES.get(name, name)] = (value or "").strip()
        if any(row.values()):
            rows.append(row)
        if len(rows) > MAX_ROWS:
            raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, f"At most {MAX_ROWS} rows per file")
    if not rows:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The CSV has no data rows")
    return rows


def _errors(exc: ValidationError, line: int) -> list[str]:
    return [f"row {line}: {'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()]


def _num(value: str) -> str | float:
    try:
        return float(value.replace(",", "")) if value else value
    except ValueError:
        return value  # left for validation to report


def _parse(kind: Kind, rows: list[dict[str, str]]) -> tuple[list[Any], list[str]]:
    """Validate every row; group line rows into documents. Line numbers count the header as 1."""
    items: list[Any] = []
    problems: list[str] = []
    if kind in ("vendors", "employees"):
        model = VendorIn if kind == "vendors" else EmployeeIn
        for i, row in enumerate(rows, start=2):
            if kind == "employees" and "active" in row:
                row["active"] = row["active"].lower() not in ("no", "false", "0", "inactive", "left", "former")
            if kind == "vendors" and row.get("status"):
                row["status"] = row["status"].lower()
            try:
                items.append(model(**{k: v for k, v in row.items() if k in model.model_fields}))
            except ValidationError as exc:
                problems += _errors(exc, i)
        return items, problems

    groups: OrderedDict[tuple, dict[str, Any]] = OrderedDict()
    first_line: dict[tuple, int] = {}
    for i, row in enumerate(rows, start=2):
        if kind == "purchase-orders":
            key = (normalize_reference(row.get("po_number", "")),)
            head = {k: row.get(k, "") for k in ("po_number", "vendor_name", "currency", "order_date")}
            head["status"] = (row.get("status") or "open").lower()
            line = {"description": row.get("description", ""), "quantity": _num(row.get("quantity", "")),
                    "unit_price": _num(row.get("unit_price", ""))}
        else:
            key = (normalize_reference(row.get("po_number", "")), normalize_reference(row.get("receipt_number", "")))
            head = {k: row.get(k, "") for k in ("po_number", "receipt_number", "received_date")}
            line = {"description": row.get("description", ""), "quantity": _num(row.get("quantity", ""))}
        group = groups.setdefault(key, {**head, "lines": []})
        first_line.setdefault(key, i)
        group["lines"].append(line)
    model = POIn if kind == "purchase-orders" else ReceiptIn
    for key, group in groups.items():
        try:
            items.append(model(**group))
        except ValidationError as exc:
            problems += _errors(exc, first_line[key])
    return items, problems


@router.post("/{kind}")
async def import_csv(kind: Kind, file: UploadFile, request: Request, dry_run: bool = False,
                     user: CurrentUser = Depends(require_analyst), db: AsyncSession = Depends(get_db)):
    """Import a CSV. With ?dry_run=true nothing is saved: only the check runs."""
    if kind == "employees" and user.role != UserRole.admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only admins can import the staff register")
    items, problems = _parse(kind, _read_rows(await file.read()))
    if problems:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            {"message": f"{len(problems)} problem(s); nothing was imported", "problems": problems[:200]})
    if dry_run:
        return {"created": 0, "updated": 0, "skipped": 0, "checked": len(items), "dry_run": True}

    created = updated = skipped = 0
    bank_changes: list[dict[str, str]] = []
    if kind == "vendors":
        existing = {v.normalized_name: v for v in (await db.execute(
            select(Vendor).where(Vendor.org_id == user.org_id))).scalars()}
        for item in items:
            key = normalize_name(item.name)
            values = {**item.model_dump(), "country": item.country.upper(), "currency": item.currency.upper()}
            vendor = existing.get(key)
            if vendor is None:
                vendor = Vendor(org_id=user.org_id, normalized_name=key, **values)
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
            select(PurchaseOrder).where(PurchaseOrder.org_id == user.org_id))).scalars()}
        for item in items:
            values = {**item.model_dump(), "currency": item.currency.upper()}
            po = existing.get(normalize_reference(item.po_number))
            if po is None:
                db.add(PurchaseOrder(org_id=user.org_id, **values))
                created += 1
            else:
                for field, value in values.items():
                    setattr(po, field, value)
                updated += 1
    elif kind == "receipts":
        seen = {(normalize_reference(r.po_number), normalize_reference(r.receipt_number)) for r in (await db.execute(
            select(GoodsReceipt).where(GoodsReceipt.org_id == user.org_id))).scalars()}
        for item in items:
            key = (normalize_reference(item.po_number), normalize_reference(item.receipt_number))
            if item.receipt_number and key in seen:
                skipped += 1  # already recorded: importing it twice would double the quantity received
                continue
            db.add(GoodsReceipt(org_id=user.org_id, **item.model_dump()))
            seen.add(key)
            created += 1
    else:
        rows = (await db.execute(select(Employee).where(Employee.org_id == user.org_id))).scalars().all()
        by_code = {e.employee_code.strip().lower(): e for e in rows if e.employee_code}
        by_name = {normalize_name(e.name): e for e in rows}
        for item in items:
            employee = (by_code.get(item.employee_code.strip().lower()) if item.employee_code
                        else by_name.get(normalize_name(item.name)))
            if employee is None:
                employee = Employee(org_id=user.org_id, **item.model_dump())
                db.add(employee)
                created += 1
            else:
                for field, value in item.model_dump().items():
                    if value or field == "active":
                        setattr(employee, field, value)
                updated += 1
    await db.flush()
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action=f"import.{kind}", entity=kind,
                             ip=_ip(request), detail={"file": file.filename or "", "created": created,
                                                      "updated": updated, "skipped": skipped,
                                                      "vendor_bank_changes": bank_changes})
    return {"created": created, "updated": updated, "skipped": skipped, "checked": len(items),
            "vendor_bank_changes": bank_changes, "dry_run": False}
