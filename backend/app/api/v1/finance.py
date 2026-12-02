"""Finance records and accounting checks (/api/v1/finance).

Master data the audit corroborates invoices against (vendors, purchase orders,
goods receipts, tax rules, FX rates, audit settings), plus journal entry
validation and bank reconciliation. Every change is written to the audit log.
"""
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import CurrentUser, get_current_user, require_admin, require_analyst
from app.finance.controls import mask
from app.finance.dates import to_iso
from app.finance.journal import validate_entry
from app.finance.reconciliation import reconcile
from app.finance.text import normalize_name
from app.models import (Account, Audit, AuditSettings, Employee, FxRate, GoodsReceipt, JournalEntry, PurchaseOrder,
                        Reconciliation, TaxRule, Vendor)
from app.services import audit_trail

router = APIRouter(prefix="/finance", tags=["finance"])


def _ip(request: Request) -> str:
    return request.client.host if request.client else ""


def _row(obj: Any, fields: tuple[str, ...]) -> dict[str, Any]:
    return {f: getattr(obj, f) for f in fields}


async def _owned(db: AsyncSession, model, obj_id: str, org_id: str):
    obj = (await db.execute(select(model).where(model.id == obj_id, model.org_id == org_id))).scalar_one_or_none()
    if obj is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{model.__name__} not found")
    return obj


def _iso_date(value: str) -> str:
    if not value:
        return ""
    iso = to_iso(value)
    if not iso:
        raise ValueError(f"'{value}' is not a recognisable date")
    return iso


# --------------------------------------------------------------------------- settings
class SettingsIO(BaseModel):
    jurisdiction: str = Field(default="", max_length=10)
    base_currency: str = Field(default="USD", min_length=3, max_length=3)
    date_order: Literal["DMY", "MDY"] = "DMY"
    materiality_amount: float = Field(default=100.0, ge=0)
    approval_threshold: float | None = Field(default=None, ge=0)
    po_required_above: float | None = Field(default=None, ge=0)
    price_tolerance_pct: float = Field(default=0.0, ge=0, le=100)
    duplicate_window_days: int = Field(default=90, ge=1, le=3650)
    review_risk_score: int = Field(default=40, ge=0, le=100)

    @field_validator("jurisdiction", "base_currency")
    @classmethod
    def _upper(cls, v: str) -> str:
        return v.strip().upper()


_SETTINGS_FIELDS = tuple(SettingsIO.model_fields)


@router.get("/settings", response_model=SettingsIO)
async def get_settings(user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    row = await db.get(AuditSettings, user.org_id)
    return SettingsIO(**_row(row, _SETTINGS_FIELDS)) if row else SettingsIO()


@router.put("/settings", response_model=SettingsIO)
async def put_settings(body: SettingsIO, request: Request, user: CurrentUser = Depends(require_admin),
                       db: AsyncSession = Depends(get_db)):
    row = await db.get(AuditSettings, user.org_id)
    if row is None:
        row = AuditSettings(org_id=user.org_id)
        db.add(row)
    for field, value in body.model_dump().items():
        setattr(row, field, value)
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="finance.settings_update",
                             entity="audit_settings", entity_id=user.org_id, ip=_ip(request), detail=body.model_dump())
    return body


# --------------------------------------------------------------------------- vendors
class VendorIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    tax_id: str = Field(default="", max_length=64)
    bank_account: str = Field(default="", max_length=64)
    country: str = Field(default="", max_length=10)
    currency: str = Field(default="", max_length=3)
    status: Literal["approved", "pending", "blocked"] = "approved"


class VendorOut(VendorIn):
    id: str


_VENDOR_FIELDS = ("id", "name", "tax_id", "bank_account", "country", "currency", "status")


@router.get("/vendors", response_model=list[VendorOut])
async def list_vendors(user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(Vendor).where(Vendor.org_id == user.org_id).order_by(Vendor.name))).scalars()
    return [VendorOut(**_row(v, _VENDOR_FIELDS)) for v in rows]


@router.post("/vendors", response_model=VendorOut, status_code=status.HTTP_201_CREATED)
async def create_vendor(body: VendorIn, request: Request, user: CurrentUser = Depends(require_analyst),
                        db: AsyncSession = Depends(get_db)):
    vendor = Vendor(org_id=user.org_id, normalized_name=normalize_name(body.name),
                    **{**body.model_dump(), "country": body.country.upper(), "currency": body.currency.upper()})
    db.add(vendor)
    await db.flush()
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="vendor.create", entity="vendor",
                             entity_id=vendor.id, ip=_ip(request), detail=body.model_dump())
    return VendorOut(**_row(vendor, _VENDOR_FIELDS))


@router.put("/vendors/{vendor_id}", response_model=VendorOut)
async def update_vendor(vendor_id: str, body: VendorIn, request: Request,
                        user: CurrentUser = Depends(require_analyst), db: AsyncSession = Depends(get_db)):
    vendor = await _owned(db, Vendor, vendor_id, user.org_id)
    before = _row(vendor, _VENDOR_FIELDS)
    for field, value in body.model_dump().items():
        setattr(vendor, field, value.upper() if field in ("country", "currency") else value)
    vendor.normalized_name = normalize_name(body.name)
    # Bank detail changes are a classic fraud route: keep before and after in the log.
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="vendor.update", entity="vendor",
                             entity_id=vendor.id, ip=_ip(request), detail={"before": before, "after": body.model_dump()})
    return VendorOut(**_row(vendor, _VENDOR_FIELDS))


@router.delete("/vendors/{vendor_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_vendor(vendor_id: str, request: Request, user: CurrentUser = Depends(require_analyst),
                        db: AsyncSession = Depends(get_db)):
    vendor = await _owned(db, Vendor, vendor_id, user.org_id)
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="vendor.delete", entity="vendor",
                             entity_id=vendor.id, ip=_ip(request), detail=_row(vendor, _VENDOR_FIELDS))
    await db.delete(vendor)


# --------------------------------------------------------------------------- employees (conflict of interest)
# Staff bank accounts and tax IDs are personal data: only admins manage the register,
# and they are written but never read back in full (responses and the log are masked).
class EmployeeIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    employee_code: str = Field(default="", max_length=64)
    tax_id: str = Field(default="", max_length=64)
    bank_account: str = Field(default="", max_length=64)
    active: bool = True


class EmployeeUpdate(BaseModel):
    """Blank tax_id / bank_account keep the stored value (the client never sees it)."""
    name: str = Field(min_length=1, max_length=255)
    employee_code: str = Field(default="", max_length=64)
    tax_id: str | None = Field(default=None, max_length=64)
    bank_account: str | None = Field(default=None, max_length=64)
    active: bool = True


class EmployeeOut(BaseModel):
    id: str
    name: str
    employee_code: str
    tax_id_masked: str
    bank_account_masked: str
    active: bool


def _employee_out(e: Employee) -> EmployeeOut:
    return EmployeeOut(id=e.id, name=e.name, employee_code=e.employee_code, active=e.active,
                       tax_id_masked=mask(e.tax_id) if e.tax_id else "",
                       bank_account_masked=mask(e.bank_account) if e.bank_account else "")


def _employee_log(e: Employee) -> dict[str, Any]:
    return _employee_out(e).model_dump(exclude={"id"})


@router.get("/employees", response_model=list[EmployeeOut])
async def list_employees(user: CurrentUser = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(Employee).where(Employee.org_id == user.org_id)
                             .order_by(Employee.name))).scalars()
    return [_employee_out(e) for e in rows]


@router.post("/employees", response_model=EmployeeOut, status_code=status.HTTP_201_CREATED)
async def create_employee(body: EmployeeIn, request: Request, user: CurrentUser = Depends(require_admin),
                          db: AsyncSession = Depends(get_db)):
    employee = Employee(org_id=user.org_id, **body.model_dump())
    db.add(employee)
    await db.flush()
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="employee.create", entity="employee",
                             entity_id=employee.id, ip=_ip(request), detail=_employee_log(employee))
    return _employee_out(employee)


@router.put("/employees/{employee_id}", response_model=EmployeeOut)
async def update_employee(employee_id: str, body: EmployeeUpdate, request: Request,
                          user: CurrentUser = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    employee = await _owned(db, Employee, employee_id, user.org_id)
    before = _employee_log(employee)
    for field, value in body.model_dump().items():
        if value is not None and not (field in ("tax_id", "bank_account") and value == ""):
            setattr(employee, field, value)
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="employee.update", entity="employee",
                             entity_id=employee.id, ip=_ip(request),
                             detail={"before": before, "after": _employee_log(employee)})
    return _employee_out(employee)


@router.delete("/employees/{employee_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_employee(employee_id: str, request: Request, user: CurrentUser = Depends(require_admin),
                          db: AsyncSession = Depends(get_db)):
    employee = await _owned(db, Employee, employee_id, user.org_id)
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="employee.delete", entity="employee",
                             entity_id=employee.id, ip=_ip(request), detail=_employee_log(employee))
    await db.delete(employee)


# --------------------------------------------------------------------------- purchase orders and receipts
class POLine(BaseModel):
    description: str = Field(min_length=1, max_length=255)
    quantity: float = Field(gt=0)
    unit_price: float = Field(ge=0)


class POIn(BaseModel):
    po_number: str = Field(min_length=1, max_length=64)
    vendor_name: str = Field(default="", max_length=255)
    currency: str = Field(default="", max_length=3)
    order_date: str = ""
    lines: list[POLine] = Field(min_length=1)
    status: Literal["open", "closed", "cancelled"] = "open"

    @field_validator("order_date")
    @classmethod
    def _dates(cls, v: str) -> str:
        return _iso_date(v)


class POOut(POIn):
    id: str


class ReceiptLine(BaseModel):
    description: str = Field(min_length=1, max_length=255)
    quantity: float = Field(gt=0)


class ReceiptIn(BaseModel):
    po_number: str = Field(min_length=1, max_length=64)
    receipt_number: str = Field(default="", max_length=64)
    received_date: str = ""
    lines: list[ReceiptLine] = Field(min_length=1)

    @field_validator("received_date")
    @classmethod
    def _dates(cls, v: str) -> str:
        return _iso_date(v)


class ReceiptOut(ReceiptIn):
    id: str


_PO_FIELDS = ("id", "po_number", "vendor_name", "currency", "order_date", "lines", "status")
_RECEIPT_FIELDS = ("id", "po_number", "receipt_number", "received_date", "lines")


@router.get("/purchase-orders", response_model=list[POOut])
async def list_pos(user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(PurchaseOrder).where(PurchaseOrder.org_id == user.org_id)
                             .order_by(PurchaseOrder.created_at.desc()))).scalars()
    return [POOut(**_row(p, _PO_FIELDS)) for p in rows]


@router.post("/purchase-orders", response_model=POOut, status_code=status.HTTP_201_CREATED)
async def create_po(body: POIn, request: Request, user: CurrentUser = Depends(require_analyst),
                    db: AsyncSession = Depends(get_db)):
    data = body.model_dump()
    po = PurchaseOrder(org_id=user.org_id, **{**data, "currency": body.currency.upper()})
    db.add(po)
    await db.flush()
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="po.create", entity="purchase_order",
                             entity_id=po.id, ip=_ip(request), detail={"po_number": body.po_number})
    return POOut(**_row(po, _PO_FIELDS))


@router.delete("/purchase-orders/{po_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_po(po_id: str, request: Request, user: CurrentUser = Depends(require_analyst),
                    db: AsyncSession = Depends(get_db)):
    po = await _owned(db, PurchaseOrder, po_id, user.org_id)
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="po.delete", entity="purchase_order",
                             entity_id=po.id, ip=_ip(request), detail=_row(po, _PO_FIELDS))
    await db.delete(po)


@router.get("/receipts", response_model=list[ReceiptOut])
async def list_receipts(user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(GoodsReceipt).where(GoodsReceipt.org_id == user.org_id)
                             .order_by(GoodsReceipt.created_at.desc()))).scalars()
    return [ReceiptOut(**_row(r, _RECEIPT_FIELDS)) for r in rows]


@router.post("/receipts", response_model=ReceiptOut, status_code=status.HTTP_201_CREATED)
async def create_receipt(body: ReceiptIn, request: Request, user: CurrentUser = Depends(require_analyst),
                         db: AsyncSession = Depends(get_db)):
    receipt = GoodsReceipt(org_id=user.org_id, **body.model_dump())
    db.add(receipt)
    await db.flush()
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="receipt.create",
                             entity="goods_receipt", entity_id=receipt.id, ip=_ip(request),
                             detail={"po_number": body.po_number})
    return ReceiptOut(**_row(receipt, _RECEIPT_FIELDS))


@router.delete("/receipts/{receipt_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_receipt(receipt_id: str, request: Request, user: CurrentUser = Depends(require_analyst),
                         db: AsyncSession = Depends(get_db)):
    receipt = await _owned(db, GoodsReceipt, receipt_id, user.org_id)
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="receipt.delete",
                             entity="goods_receipt", entity_id=receipt.id, ip=_ip(request),
                             detail=_row(receipt, _RECEIPT_FIELDS))
    await db.delete(receipt)


# --------------------------------------------------------------------------- tax rules and FX
class TaxRuleIn(BaseModel):
    jurisdiction: str = Field(min_length=2, max_length=10)
    category: str = Field(default="*", max_length=100)
    rate: float = Field(ge=0, le=1, description="decimal fraction: 0.18 = 18%")
    treatment: Literal["standard", "exempt", "zero_rated", "reverse_charge"] = Field(
        default="standard", description="exempt and zero_rated carry rate 0; reverse_charge is the rate the "
                                         "buyer self-accounts at on supplies from vendors in other countries")
    name: str = Field(default="", max_length=255)
    effective_from: str = ""
    effective_to: str = ""

    @field_validator("effective_from", "effective_to")
    @classmethod
    def _dates(cls, v: str) -> str:
        return _iso_date(v)

    @model_validator(mode="after")
    def _nil_rate(self) -> "TaxRuleIn":
        if self.treatment in ("exempt", "zero_rated") and self.rate != 0:
            raise ValueError(f"a {self.treatment} rule must have rate 0")
        if self.treatment == "reverse_charge" and self.rate == 0:
            raise ValueError("a reverse_charge rule needs the rate the buyer self-accounts at")
        return self


class TaxRuleOut(TaxRuleIn):
    id: str


class FxIn(BaseModel):
    currency: str = Field(min_length=3, max_length=3)
    rate: float = Field(gt=0)
    rate_date: str = ""

    @field_validator("rate_date")
    @classmethod
    def _dates(cls, v: str) -> str:
        return _iso_date(v)


class FxOut(FxIn):
    id: str


_TAX_FIELDS = ("id", "jurisdiction", "category", "rate", "treatment", "name", "effective_from", "effective_to")


@router.get("/tax-rules", response_model=list[TaxRuleOut])
async def list_tax_rules(user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(TaxRule).where(TaxRule.org_id == user.org_id)
                             .order_by(TaxRule.jurisdiction, TaxRule.category))).scalars()
    return [TaxRuleOut(**_row(r, _TAX_FIELDS)) for r in rows]


@router.post("/tax-rules", response_model=TaxRuleOut, status_code=status.HTTP_201_CREATED)
async def create_tax_rule(body: TaxRuleIn, request: Request, user: CurrentUser = Depends(require_admin),
                          db: AsyncSession = Depends(get_db)):
    rule = TaxRule(org_id=user.org_id, **{**body.model_dump(), "jurisdiction": body.jurisdiction.upper()})
    db.add(rule)
    await db.flush()
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="tax_rule.create", entity="tax_rule",
                             entity_id=rule.id, ip=_ip(request), detail=body.model_dump())
    return TaxRuleOut(**_row(rule, _TAX_FIELDS))


@router.delete("/tax-rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_tax_rule(rule_id: str, request: Request, user: CurrentUser = Depends(require_admin),
                          db: AsyncSession = Depends(get_db)):
    rule = await _owned(db, TaxRule, rule_id, user.org_id)
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="tax_rule.delete", entity="tax_rule",
                             entity_id=rule.id, ip=_ip(request), detail=_row(rule, _TAX_FIELDS))
    await db.delete(rule)


@router.get("/fx-rates", response_model=list[FxOut])
async def list_fx(user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(FxRate).where(FxRate.org_id == user.org_id)
                             .order_by(FxRate.currency, FxRate.rate_date.desc()))).scalars()
    return [FxOut(**_row(r, ("id", "currency", "rate", "rate_date"))) for r in rows]


@router.post("/fx-rates", response_model=FxOut, status_code=status.HTTP_201_CREATED)
async def create_fx(body: FxIn, request: Request, user: CurrentUser = Depends(require_admin),
                    db: AsyncSession = Depends(get_db)):
    rate = FxRate(org_id=user.org_id, **{**body.model_dump(), "currency": body.currency.upper()})
    db.add(rate)
    await db.flush()
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="fx_rate.create", entity="fx_rate",
                             entity_id=rate.id, ip=_ip(request), detail=body.model_dump())
    return FxOut(**_row(rate, ("id", "currency", "rate", "rate_date")))


# --------------------------------------------------------------------------- chart of accounts and journals
class AccountIn(BaseModel):
    code: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=255)
    type: Literal["asset", "liability", "equity", "revenue", "expense"]
    is_active: bool = True


class AccountOut(AccountIn):
    id: str


class JournalLine(BaseModel):
    account: str = Field(min_length=1, max_length=32)
    debit: float = 0.0
    credit: float = 0.0
    memo: str = Field(default="", max_length=255)


class JournalIn(BaseModel):
    entry_number: str = Field(default="", max_length=64)
    entry_date: str = ""
    description: str = Field(default="", max_length=2000)
    lines: list[JournalLine]
    source_audit_id: str | None = None

    @field_validator("entry_date")
    @classmethod
    def _dates(cls, v: str) -> str:
        return _iso_date(v)


class JournalCheck(BaseModel):
    valid: bool
    debit_total: float
    credit_total: float
    findings: list[dict[str, Any]]


class JournalOut(JournalIn):
    id: str
    valid: bool
    findings: list[dict[str, Any]]


_ACCOUNT_FIELDS = ("id", "code", "name", "type", "is_active")
_JOURNAL_FIELDS = ("id", "entry_number", "entry_date", "description", "lines", "source_audit_id", "valid", "findings")


@router.get("/accounts", response_model=list[AccountOut])
async def list_accounts(user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(Account).where(Account.org_id == user.org_id).order_by(Account.code))).scalars()
    return [AccountOut(**_row(a, _ACCOUNT_FIELDS)) for a in rows]


@router.post("/accounts", response_model=AccountOut, status_code=status.HTTP_201_CREATED)
async def create_account(body: AccountIn, request: Request, user: CurrentUser = Depends(require_admin),
                         db: AsyncSession = Depends(get_db)):
    exists = (await db.execute(select(Account).where(Account.org_id == user.org_id,
                                                     Account.code == body.code))).scalar_one_or_none()
    if exists:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Account {body.code} already exists")
    account = Account(org_id=user.org_id, **body.model_dump())
    db.add(account)
    await db.flush()
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="account.create", entity="account",
                             entity_id=account.id, ip=_ip(request), detail=body.model_dump())
    return AccountOut(**_row(account, _ACCOUNT_FIELDS))


async def _check_journal(body: JournalIn, user: CurrentUser, db: AsyncSession) -> dict[str, Any]:
    accounts = (await db.execute(select(Account).where(Account.org_id == user.org_id))).scalars()
    chart = [_row(a, _ACCOUNT_FIELDS) for a in accounts]
    invoice = None
    if body.source_audit_id:
        audit = await _owned(db, Audit, body.source_audit_id, user.org_id)
        invoice = (audit.findings_json or {}).get("invoice") or {}
    return validate_entry([line.model_dump() for line in body.lines], chart, invoice)


@router.post("/journal-entries/validate", response_model=JournalCheck)
async def validate_journal(body: JournalIn, user: CurrentUser = Depends(get_current_user),
                           db: AsyncSession = Depends(get_db)):
    return await _check_journal(body, user, db)


@router.post("/journal-entries", response_model=JournalOut, status_code=status.HTTP_201_CREATED)
async def create_journal(body: JournalIn, request: Request, user: CurrentUser = Depends(require_analyst),
                         db: AsyncSession = Depends(get_db)):
    result = await _check_journal(body, user, db)
    entry = JournalEntry(org_id=user.org_id, created_by=user.id, valid=result["valid"], findings=result["findings"],
                         **{**body.model_dump(), "lines": [line.model_dump() for line in body.lines]})
    db.add(entry)
    await db.flush()
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="journal.create", entity="journal_entry",
                             entity_id=entry.id, ip=_ip(request), detail={"valid": result["valid"]})
    return JournalOut(**_row(entry, _JOURNAL_FIELDS))


@router.get("/journal-entries", response_model=list[JournalOut])
async def list_journals(user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(JournalEntry).where(JournalEntry.org_id == user.org_id)
                             .order_by(JournalEntry.created_at.desc()).limit(500))).scalars()
    return [JournalOut(**_row(e, _JOURNAL_FIELDS)) for e in rows]


# --------------------------------------------------------------------------- reconciliation
class TxnIn(BaseModel):
    date: str = ""
    amount: float | str
    reference: str = ""
    description: str = ""


class ReconcileIn(BaseModel):
    name: str = Field(default="", max_length=255)
    bank: list[TxnIn]
    ledger: list[TxnIn]
    date_tolerance_days: int = Field(default=3, ge=0, le=60)
    amount_tolerance: float = Field(default=0.0, ge=0)


class ReconciliationOut(BaseModel):
    id: str
    name: str
    result: dict[str, Any]


@router.post("/reconciliations", response_model=ReconciliationOut, status_code=status.HTTP_201_CREATED)
async def run_reconciliation(body: ReconcileIn, request: Request, user: CurrentUser = Depends(require_analyst),
                             db: AsyncSession = Depends(get_db)):
    settings_row = await db.get(AuditSettings, user.org_id)
    result = reconcile([t.model_dump() for t in body.bank], [t.model_dump() for t in body.ledger],
                       body.date_tolerance_days, body.amount_tolerance,
                       settings_row.date_order if settings_row else "DMY")
    rec = Reconciliation(org_id=user.org_id, name=body.name, result_json=result, created_by=user.id)
    db.add(rec)
    await db.flush()
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="reconciliation.run",
                             entity="reconciliation", entity_id=rec.id, ip=_ip(request),
                             detail={"reconciled": result["reconciled"], "difference": result["difference"]})
    return ReconciliationOut(id=rec.id, name=rec.name, result=result)


@router.get("/reconciliations", response_model=list[ReconciliationOut])
async def list_reconciliations(user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(Reconciliation).where(Reconciliation.org_id == user.org_id)
                             .order_by(Reconciliation.created_at.desc()).limit(100))).scalars()
    return [ReconciliationOut(id=r.id, name=r.name, result=r.result_json) for r in rows]
