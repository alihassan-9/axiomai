"""Audit controls beyond arithmetic: evidence an auditor would corroborate.

Every function takes the extracted invoice and an audit context (plain dicts, see
``empty_context``) and returns findings built from ``app.finance.codes``. Each
also reports what it did to the audit scope, so the report can state what was
checked, what was not, and why.

Context keys (all optional; absent master data means the check is out of scope,
never that it passed):
  today            ISO date the audit runs
  settings         AuditSettings fields (jurisdiction, base_currency, materiality...)
  vendors          vendor master rows
  history          earlier invoices of the org (latest completed audit per document);
                   those against a PO carry their line_items for cumulative matching
  file_duplicates  ids of other documents with the same SHA-256
  purchase_orders  {normalised PO number: PO}
  receipts         {normalised PO number: [goods receipts]}
  tax_rules        [{jurisdiction, category, rate, effective_from, effective_to}]
  fx_rates         {currency: rate to base currency}
  policy_thresholds  invoice-total thresholds taken from active policy rules
"""
from datetime import date
from decimal import Decimal
from statistics import median
from typing import Any

from app.finance.codes import finding
from app.finance.dates import parse_date
from app.finance.taxids import supported, validate_tax_id
from app.finance.text import best_match, normalize_name, normalize_reference, references_similar, similarity

DEFAULT_SETTINGS: dict[str, Any] = {
    "jurisdiction": "", "base_currency": "USD", "date_order": "DMY", "materiality_amount": 100.0,
    "approval_threshold": None, "po_required_above": None, "price_tolerance_pct": 0.0,
    "duplicate_window_days": 90, "review_risk_score": 40,
}

VENDOR_MATCH = 0.85      # name similarity to treat two vendor names as the same vendor
LINE_MATCH = 0.6         # description similarity to pair an invoice line with a PO line
STALE_DAYS = 365
SPLIT_WINDOW_DAYS = 7
NEAR_THRESHOLD = 0.95    # "just below" = within 5% under a threshold


def empty_context(today: date | None = None) -> dict[str, Any]:
    return {"today": (today or date.today()).isoformat(), "settings": dict(DEFAULT_SETTINGS),
            "vendors": [], "history": [], "file_duplicates": [], "purchase_orders": {},
            "receipts": {}, "tax_rules": [], "fx_rates": {}, "policy_thresholds": []}


def settings_of(ctx: dict[str, Any]) -> dict[str, Any]:
    return {**DEFAULT_SETTINGS, **(ctx.get("settings") or {})}


def _num(value: Any) -> float | None:
    try:
        return None if value is None or isinstance(value, bool) else float(value)
    except (TypeError, ValueError):
        return None


def _today(ctx: dict[str, Any]) -> date:
    try:
        return date.fromisoformat(ctx.get("today", ""))
    except ValueError:
        return date.today()


def _scope(area: str, status: str, detail: str) -> dict[str, str]:
    return {"area": area, "status": status, "detail": detail}


# --------------------------------------------------------------------------- dates
def check_dates(invoice: dict[str, Any], ctx: dict[str, Any]) -> tuple[list, list, dict]:
    findings: list[dict] = []
    order = settings_of(ctx)["date_order"]
    today = _today(ctx)
    normalized: dict[str, str] = {}
    raw = invoice.get("invoice_date") or ""
    if not raw:
        findings.append(finding("DATE_MISSING", "the invoice shows no issue date"))
        return findings, [_scope("dates", "not_performed", "no invoice date")], normalized
    issued, ambiguous = parse_date(raw, order)
    if issued is None:
        findings.append(finding("DATE_UNPARSEABLE", f"invoice date \"{raw}\" could not be read"))
        return findings, [_scope("dates", "not_performed", "invoice date unreadable")], normalized
    normalized["invoice_date"] = issued.isoformat()
    if ambiguous:
        findings.append(finding("DATE_AMBIGUOUS", f"\"{raw}\" read as {issued.isoformat()} "
                                f"using the organisation's {order} date order"))
    if issued > today:
        findings.append(finding("DATE_FUTURE", f"invoice dated {issued.isoformat()}, after the audit date "
                                f"{today.isoformat()}"))
    elif (today - issued).days > STALE_DAYS:
        findings.append(finding("DATE_STALE", f"invoice dated {issued.isoformat()}, "
                                f"{(today - issued).days} days before the audit"))
    if issued.weekday() >= 5:
        findings.append(finding("ANOM_WEEKEND", f"{issued.isoformat()} is a {issued.strftime('%A')}"))
    due_raw = invoice.get("due_date") or ""
    if due_raw:
        due, _ = parse_date(due_raw, order)
        if due is None:
            findings.append(finding("DATE_UNPARSEABLE", f"due date \"{due_raw}\" could not be read"))
        else:
            normalized["due_date"] = due.isoformat()
            if due < issued:
                findings.append(finding("DATE_DUE_BEFORE_ISSUE",
                                        f"due {due.isoformat()} is before issue {issued.isoformat()}"))
    return findings, [_scope("dates", "performed", f"issue date {issued.isoformat()}")], normalized


# --------------------------------------------------------------------------- currency
def fx_rate(currency: str, ctx: dict[str, Any]) -> float | None:
    """Rate from invoice currency to base currency (1.0 when they are the same)."""
    base = settings_of(ctx)["base_currency"]
    if not currency:
        return None
    if currency.upper() == (base or "").upper():
        return 1.0
    return _num((ctx.get("fx_rates") or {}).get(currency.upper()))


def to_base(amount: float | None, currency: str, ctx: dict[str, Any]) -> float | None:
    """Amount in the base currency, or None when it cannot be converted."""
    rate = fx_rate((currency or "").upper(), ctx)
    return None if amount is None or rate is None else amount * rate


def check_currency(invoice: dict[str, Any], ctx: dict[str, Any]) -> tuple[list, list]:
    currency = (invoice.get("currency") or "").upper()
    base = settings_of(ctx)["base_currency"]
    if not currency:
        return ([finding("CURRENCY_UNKNOWN", "no currency code or symbol identified on the invoice")],
                [_scope("currency", "not_performed", "currency not identified")])
    if fx_rate(currency, ctx) is None:
        return ([finding("FX_RATE_MISSING", f"no {currency} to {base} rate configured; materiality is "
                         f"judged on the {currency} amount")],
                [_scope("currency", "partial", f"{currency}, no rate to {base}")])
    return [], [_scope("currency", "performed", f"{currency} (base {base})")]


# --------------------------------------------------------------------------- duplicates
def check_duplicates(invoice: dict[str, Any], ctx: dict[str, Any]) -> tuple[list, list]:
    findings: list[dict] = []
    total = _num(invoice.get("grand_total"))
    for doc_id in ctx.get("file_duplicates") or []:
        findings.append(finding("DUP_FILE", f"byte-identical file already uploaded as document {doc_id}",
                                amount_at_risk=total or 0.0, related_doc_id=doc_id))
    history = ctx.get("history") or []
    vendor = normalize_name(invoice.get("vendor", ""))
    number = normalize_reference(invoice.get("invoice_number", ""))
    window = int(settings_of(ctx)["duplicate_window_days"])
    issued, _ = parse_date(invoice.get("invoice_date", ""), settings_of(ctx)["date_order"])
    exact_ids: set[str] = set()
    for prior in history:
        if similarity(vendor, normalize_name(prior.get("vendor", ""))) < VENDOR_MATCH:
            continue
        prior_number = normalize_reference(prior.get("invoice_number", ""))
        if number and prior_number == number:
            exact_ids.add(prior.get("doc_id", ""))
            findings.append(finding("DUP_EXACT", f"invoice {invoice.get('invoice_number')} from "
                                    f"{prior.get('vendor')} was already audited (audit {prior.get('audit_id')})",
                                    amount_at_risk=total or 0.0, related_audit_id=prior.get("audit_id")))
    for prior in history:
        if prior.get("doc_id") in exact_ids:
            continue
        if similarity(vendor, normalize_name(prior.get("vendor", ""))) < VENDOR_MATCH:
            continue
        prior_total = _num(prior.get("grand_total"))
        if total is None or prior_total is None or abs(total - prior_total) > 0.01:
            continue
        prior_date = parse_date(prior.get("invoice_date", ""), "DMY")[0] if prior.get("invoice_date") else None
        close_in_time = issued is None or prior_date is None or abs((issued - prior_date).days) <= window
        similar_ref = references_similar(invoice.get("invoice_number", ""), prior.get("invoice_number", ""))
        if close_in_time or similar_ref:
            why = "a similar invoice number" if similar_ref else f"within {window} days"
            findings.append(finding("DUP_NEAR", f"same vendor and same total {total:.2f} as invoice "
                                    f"{prior.get('invoice_number') or '(no number)'} (audit {prior.get('audit_id')}), "
                                    f"{why}", amount_at_risk=total, related_audit_id=prior.get("audit_id")))
    scope = _scope("duplicates", "performed", f"compared with {len(history)} earlier invoice(s) and file hashes")
    return findings, [scope]


# --------------------------------------------------------------------------- vendor
def match_vendor(name: str, vendors: list[dict]) -> dict | None:
    target = normalize_name(name)
    for v in vendors:
        if v.get("normalized_name", normalize_name(v.get("name", ""))) == target and target:
            return v
    idx, _ = best_match(name, [v.get("name", "") for v in vendors], threshold=VENDOR_MATCH)
    return vendors[idx] if idx >= 0 else None


def check_vendor(invoice: dict[str, Any], ctx: dict[str, Any]) -> tuple[list, list, dict | None]:
    vendors = ctx.get("vendors") or []
    total = _num(invoice.get("grand_total")) or 0.0
    if not vendors:
        return ([finding("VENDOR_NO_MASTER", "no vendor master data is configured for this organisation")],
                [_scope("vendor", "not_performed", "no vendor master data")], None)
    if not normalize_name(invoice.get("vendor", "")):
        # Nothing was read: that is missing evidence, not a vendor outside the master.
        return ([finding("VENDOR_MISSING", "the document shows no readable vendor name")],
                [_scope("vendor", "not_performed", "no vendor name on the document")], None)
    vendor = match_vendor(invoice.get("vendor", ""), vendors)
    if vendor is None:
        return ([finding("VENDOR_UNKNOWN", f"\"{invoice.get('vendor') or '(no vendor name)'}\" matches no "
                         f"vendor in the master", amount_at_risk=total)],
                [_scope("vendor", "performed", "vendor not found in master")], None)
    findings: list[dict] = []
    if vendor.get("status") == "blocked":
        findings.append(finding("VENDOR_BLOCKED", f"{vendor['name']} is blocked in the vendor master",
                                amount_at_risk=total))
    elif vendor.get("status") == "pending":
        findings.append(finding("VENDOR_PENDING", f"{vendor['name']} has not completed onboarding"))
    inv_tax, master_tax = normalize_reference(invoice.get("vendor_tax_id", "")), normalize_reference(vendor.get("tax_id", ""))
    if inv_tax and master_tax and inv_tax != master_tax:
        findings.append(finding("VENDOR_TAXID_MISMATCH", f"invoice shows {invoice['vendor_tax_id']}, master "
                                f"has {vendor['tax_id']}", amount_at_risk=total))
    inv_bank, master_bank = normalize_reference(invoice.get("bank_account", "")), normalize_reference(vendor.get("bank_account", ""))
    if inv_bank and master_bank and inv_bank != master_bank:
        findings.append(finding("VENDOR_BANK_CHANGED", f"invoice asks for payment to {invoice['bank_account']}, "
                                f"master has {vendor['bank_account']}: confirm with the vendor through a known "
                                f"contact before paying", amount_at_risk=total))
    inv_cur, master_cur = (invoice.get("currency") or "").upper(), (vendor.get("currency") or "").upper()
    if inv_cur and master_cur and inv_cur != master_cur:
        findings.append(finding("VENDOR_CURRENCY_MISMATCH", f"invoice in {inv_cur}, vendor normally bills in {master_cur}"))
    return findings, [_scope("vendor", "performed", f"matched to {vendor['name']}")], vendor


# --------------------------------------------------------------------------- conflict of interest
def mask(value: str) -> str:
    """Show only the last four characters of an account or ID number."""
    return f"****{value[-4:]}" if len(value) > 4 else "****"


def _who(employee: dict) -> str:
    code = f" ({employee['employee_code']})" if employee.get("employee_code") else ""
    return f"{'former employee' if not employee.get('active', True) else 'employee'} {employee.get('name', '')}{code}"


def _name_matches(vendor_name: str, employee_name: str) -> bool:
    """A vendor trading under an employee's full name ('Ali Hassan Traders'). A single
    name is too common to accuse anyone on, so at least two words must match."""
    if not vendor_name or len(employee_name.split()) < 2:
        return False
    return f" {employee_name} " in f" {vendor_name} " or similarity(vendor_name, employee_name) >= 0.92


def check_conflicts(invoice: dict[str, Any], vendor: dict | None, ctx: dict[str, Any]) -> tuple[list, list]:
    """Compare the payee with the staff register. Former employees are included: a
    vendor set up by someone who has since left is still a loss route."""
    employees = ctx.get("employees") or []
    if not employees:
        return [], [_scope("conflict", "not_performed", "no employee register")]
    total = _num(invoice.get("grand_total")) or 0.0
    banks = {normalize_reference(invoice.get("bank_account", "")), normalize_reference((vendor or {}).get("bank_account", ""))} - {""}
    tax_ids = {normalize_reference(invoice.get("vendor_tax_id", "")), normalize_reference((vendor or {}).get("tax_id", ""))} - {""}
    vendor_name = normalize_name(invoice.get("vendor", ""))
    findings: list[dict] = []
    for emp in employees:
        bank, tax = normalize_reference(emp.get("bank_account", "")), normalize_reference(emp.get("tax_id", ""))
        if bank and bank in banks:
            findings.append(finding("COI_EMPLOYEE_BANK", f"payment goes to bank account {mask(bank)}, which is on "
                                    f"record for {_who(emp)}", amount_at_risk=total))
        if tax and tax in tax_ids:
            findings.append(finding("COI_EMPLOYEE_TAXID", f"vendor tax ID {mask(tax)} is on record for {_who(emp)}",
                                    amount_at_risk=total))
        if _name_matches(vendor_name, normalize_name(emp.get("name", ""))):
            findings.append(finding("COI_EMPLOYEE_NAME", f"vendor \"{invoice.get('vendor')}\" matches the name of "
                                    f"{_who(emp)}: confirm the relationship was declared and approved"))
    return findings, [_scope("conflict", "performed", f"compared with {len(employees)} employee record(s)")]


# --------------------------------------------------------------------------- three-way match
def _pair_lines(items: list[dict], po_lines: list[dict]) -> list[int]:
    descriptions = [str(line.get("description", "")) for line in po_lines]
    return [best_match(str(item.get("description", "")), descriptions, threshold=LINE_MATCH)[0] for item in items]


def _net_value(invoice: dict[str, Any]) -> Decimal:
    """Invoice value before tax: subtotal (or the sum of line totals) less discount."""
    subtotal = _num(invoice.get("subtotal"))
    if subtotal is None:
        subtotal = sum(_num(i.get("line_total")) or 0.0 for i in invoice.get("line_items") or [])
    return Decimal(str(subtotal)) - Decimal(str(abs(_num(invoice.get("discount_amount")) or 0.0)))


def earlier_against_po(invoice: dict[str, Any], po_ref: str, ctx: dict[str, Any]) -> list[dict]:
    """Earlier invoices against the same PO. Copies of this invoice (same file, or same
    vendor and invoice number) are left out: they are duplicates, reported as such,
    and must not also count as consumption of the PO."""
    key = normalize_reference(po_ref)
    number = normalize_reference(invoice.get("invoice_number", ""))
    vendor = normalize_name(invoice.get("vendor", ""))
    same_file = set(ctx.get("file_duplicates") or [])
    result = []
    for prior in ctx.get("history") or []:
        if normalize_reference(prior.get("po_number", "")) != key or prior.get("doc_id") in same_file:
            continue
        same_number = number and normalize_reference(prior.get("invoice_number", "")) == number
        if same_number and similarity(vendor, normalize_name(prior.get("vendor", ""))) >= VENDOR_MATCH:
            continue
        result.append(prior)
    return result


def check_three_way(invoice: dict[str, Any], ctx: dict[str, Any]) -> tuple[list, list, float]:
    """Invoice vs purchase order vs goods receipt. Returns (findings, scope, PO overcharge)."""
    settings = settings_of(ctx)
    total = _num(invoice.get("grand_total")) or 0.0
    po_ref = invoice.get("po_number") or ""
    if not po_ref:
        required = _num(settings.get("po_required_above"))
        base_total = to_base(total, invoice.get("currency", ""), ctx)  # the limit is in base currency
        if required is not None and base_total is not None and base_total > required:
            return ([finding("PO_REQUIRED", f"total {base_total:.2f} (base currency) exceeds the {required:.2f} "
                             f"limit above which a purchase order is required", amount_at_risk=total)],
                    [_scope("three_way_match", "performed", "no PO reference")], 0.0)
        if required is not None and base_total is None:
            return [], [_scope("three_way_match", "not_performed",
                               "no PO reference; PO limit not tested (no FX rate to base currency)")], 0.0
        return [], [_scope("three_way_match", "not_performed", "invoice has no PO reference")], 0.0
    po = (ctx.get("purchase_orders") or {}).get(normalize_reference(po_ref))
    if po is None:
        return ([finding("PO_NOT_FOUND", f"PO {po_ref} is not in the purchase order records", amount_at_risk=total)],
                [_scope("three_way_match", "performed", f"PO {po_ref} not found")], 0.0)
    findings: list[dict] = []
    if po.get("status") in ("closed", "cancelled"):
        findings.append(finding("PO_CLOSED", f"PO {po_ref} is {po['status']}", amount_at_risk=total))
    if po.get("vendor_name") and similarity(normalize_name(po["vendor_name"]),
                                            normalize_name(invoice.get("vendor", ""))) < VENDOR_MATCH:
        findings.append(finding("PO_VENDOR_MISMATCH", f"PO {po_ref} was raised for {po['vendor_name']}, invoice "
                                f"is from {invoice.get('vendor') or '(no vendor)'}", amount_at_risk=total))
    inv_cur, po_cur = (invoice.get("currency") or "").upper(), (po.get("currency") or "").upper()
    if inv_cur and po_cur and inv_cur != po_cur:
        findings.append(finding("PO_CURRENCY_MISMATCH", f"PO {po_ref} is in {po_cur}, invoice in {inv_cur}",
                                amount_at_risk=total))
    issued, _ = parse_date(invoice.get("invoice_date", ""), settings["date_order"])
    ordered_on, _ = parse_date(po.get("order_date", ""), "DMY")
    if issued and ordered_on and issued < ordered_on:
        findings.append(finding("DATE_BEFORE_PO", f"invoice {issued.isoformat()} predates PO {ordered_on.isoformat()}"))

    po_lines = po.get("lines") or []
    items = invoice.get("line_items") or []
    pairs = _pair_lines(items, po_lines)
    earlier = earlier_against_po(invoice, po_ref, ctx)
    tolerance = Decimal(str(settings.get("price_tolerance_pct") or 0)) / 100
    overcharge = Decimal("0")
    invoiced_qty = [Decimal("0")] * len(po_lines)
    for item, j in zip(items, pairs):
        desc = str(item.get("description", ""))[:60]
        if j < 0:
            findings.append(finding("PO_LINE_NOT_ORDERED", f"\"{desc}\" does not match any line of PO {po_ref}",
                                    amount_at_risk=abs(_num(item.get("line_total")) or 0.0)))
            continue
        qty = Decimal(str(_num(item.get("quantity")) or 0))
        invoiced_qty[j] += qty
        price, po_price = _num(item.get("unit_price")), _num(po_lines[j].get("unit_price"))
        if price is not None and po_price is not None:
            p, pp = Decimal(str(price)), Decimal(str(po_price))
            if abs(p - pp) > pp * tolerance + Decimal("0.005"):
                excess = (p - pp) * qty
                if excess > 0:
                    overcharge += excess
                findings.append(finding(
                    "PO_PRICE_MISMATCH", f"\"{desc}\": invoiced at {p} per unit, PO {po_ref} agreed {pp}"
                    f" ({qty} units, difference {excess:+.2f})", expected=float(pp), actual=float(p),
                    delta=float(excess), amount_at_risk=float(abs(excess))))
    prior_qty = [Decimal("0")] * len(po_lines)
    for prior in earlier:
        plines = prior.get("line_items") or []
        for pline, j in zip(plines, _pair_lines(plines, po_lines)):
            if j >= 0:
                prior_qty[j] += Decimal(str(_num(pline.get("quantity")) or 0))
    earlier_refs = ", ".join(p.get("invoice_number") or "(no number)" for p in earlier)
    for j, line in enumerate(po_lines):
        ordered = Decimal(str(_num(line.get("quantity")) or 0))
        price = Decimal(str(_num(line.get("unit_price")) or 0))
        label = f"\"{line.get('description', '')[:60]}\""
        if invoiced_qty[j] > ordered:
            findings.append(finding("PO_QTY_EXCEEDS_ORDER", f"{label}: invoiced "
                                    f"{invoiced_qty[j]}, ordered {ordered} on PO {po_ref}",
                                    amount_at_risk=float((invoiced_qty[j] - ordered) * price)))
        elif invoiced_qty[j] and invoiced_qty[j] + prior_qty[j] > ordered:
            to_date = invoiced_qty[j] + prior_qty[j]
            findings.append(finding("PO_CUMULATIVE_QTY", f"{label}: {invoiced_qty[j]} on this invoice plus "
                                    f"{prior_qty[j]} already invoiced ({earlier_refs}) = {to_date}, ordered "
                                    f"{ordered} on PO {po_ref}",
                                    amount_at_risk=float(min(to_date - ordered, invoiced_qty[j]) * price)))
    po_value = sum((Decimal(str(_num(line.get("quantity")) or 0)) * Decimal(str(_num(line.get("unit_price")) or 0))
                    for line in po_lines), Decimal("0"))
    if earlier and po_value > 0:
        this_net = _net_value(invoice)
        prior_net = sum((_net_value(p) for p in earlier), Decimal("0"))
        limit = po_value * (1 + tolerance)
        if this_net + prior_net > limit + Decimal("0.005"):
            findings.append(finding("PO_VALUE_EXCEEDED", f"{this_net:.2f} on this invoice plus {prior_net:.2f} "
                                    f"already invoiced ({earlier_refs}) = {this_net + prior_net:.2f}, PO {po_ref} "
                                    f"value {po_value:.2f} (before tax)", expected=float(po_value),
                                    actual=float(this_net + prior_net),
                                    amount_at_risk=float(min(this_net + prior_net - limit, this_net))))

    receipts = (ctx.get("receipts") or {}).get(normalize_reference(po_ref)) or []
    if not receipts:
        findings.append(finding("GRN_MISSING", f"no goods receipt recorded against PO {po_ref}",
                                amount_at_risk=total))
    else:
        received = [Decimal("0")] * len(po_lines)
        for receipt in receipts:
            rlines = receipt.get("lines") or []
            for rline, j in zip(rlines, _pair_lines(rlines, po_lines)):
                if j >= 0:
                    received[j] += Decimal(str(_num(rline.get("quantity")) or 0))
        for j, line in enumerate(po_lines):
            price = Decimal(str(_num(line.get("unit_price")) or 0))
            if invoiced_qty[j] > received[j]:
                short = invoiced_qty[j] - received[j]
                findings.append(finding("GRN_QTY_SHORT", f"\"{line.get('description', '')[:60]}\": invoiced "
                                        f"{invoiced_qty[j]}, received {received[j]}",
                                        amount_at_risk=float(short * price)))
            elif invoiced_qty[j] and invoiced_qty[j] + prior_qty[j] > received[j]:
                to_date = invoiced_qty[j] + prior_qty[j]
                findings.append(finding("GRN_CUMULATIVE_SHORT", f"\"{line.get('description', '')[:60]}\": "
                                        f"{to_date} invoiced to date ({invoiced_qty[j]} here, {prior_qty[j]} on "
                                        f"{earlier_refs}), {received[j]} received",
                                        amount_at_risk=float(min(to_date - received[j], invoiced_qty[j]) * price)))
    detail = f"PO {po_ref}, {len(receipts)} goods receipt(s), {len(earlier)} earlier invoice(s) against it"
    return findings, [_scope("three_way_match", "performed", detail)], float(overcharge.quantize(Decimal("0.01")))


# --------------------------------------------------------------------------- tax
def _rule_applies(rule: dict, jurisdiction: str, on: date | None) -> bool:
    if (rule.get("jurisdiction") or "").upper() != jurisdiction:
        return False
    if on is not None:
        start, end = rule.get("effective_from") or "", rule.get("effective_to") or ""
        if start and on.isoformat() < start:
            return False
        if end and on.isoformat() > end:
            return False
    return True


TREATMENTS = ("standard", "exempt", "zero_rated", "reverse_charge")
_NIL_RATED = ("exempt", "zero_rated")


def _treatment(rule: dict) -> str:
    return (rule.get("treatment") or "standard").lower()


def _category_matches(rule: dict, category: str) -> bool:
    return (rule.get("category") or "*") == "*" or str(rule["category"]).lower() == category


def tax_jurisdiction(vendor: dict | None, ctx: dict[str, Any]) -> str:
    """Where the supply is taxed by the vendor: the vendor's country, else the organisation's."""
    return ((vendor or {}).get("country") or settings_of(ctx).get("jurisdiction") or "").upper()


def _issued(invoice: dict[str, Any], ctx: dict[str, Any]) -> date | None:
    return parse_date(invoice.get("invoice_date", ""), settings_of(ctx)["date_order"])[0]


def reverse_charge_rules(invoice: dict[str, Any], vendor: dict | None, ctx: dict[str, Any]) -> list[dict]:
    """Reverse-charge rules of the organisation's jurisdiction that apply to this invoice.

    Reverse charge applies to a cross-border supply: the vendor's country is known and
    differs from the organisation's, and the organisation's jurisdiction has a
    reverse-charge rule for the invoiced categories. The buyer then accounts for the
    tax at the rule's rate and the vendor should charge none."""
    home = (settings_of(ctx).get("jurisdiction") or "").upper()
    vendor_country = ((vendor or {}).get("country") or "").upper()
    if not home or not vendor_country or vendor_country == home:
        return []
    categories = {str(i.get("category") or "").lower() for i in invoice.get("line_items") or []} or {""}
    issued = _issued(invoice, ctx)
    return [r for r in ctx.get("tax_rules") or [] if _treatment(r) == "reverse_charge"
            and _rule_applies(r, home, issued) and any(_category_matches(r, c) for c in categories)]


def exempt_categories(invoice: dict[str, Any], vendor: dict | None, ctx: dict[str, Any]) -> dict[str, str]:
    """Invoice categories that are exempt or zero-rated where the vendor taxes the supply,
    as {lower-case category: treatment}. A category with both a nil rule and a
    standard rule is treated as taxable (the narrower nil rule must be explicit)."""
    jurisdiction = tax_jurisdiction(vendor, ctx)
    if not jurisdiction:
        return {}
    issued = _issued(invoice, ctx)
    rules = [r for r in ctx.get("tax_rules") or [] if _rule_applies(r, jurisdiction, issued)]
    result: dict[str, str] = {}
    for category in {str(i.get("category") or "").lower() for i in invoice.get("line_items") or []}:
        if not category:
            continue
        specific = [r for r in rules if (r.get("category") or "*") != "*" and str(r["category"]).lower() == category]
        if specific and all(_treatment(r) in _NIL_RATED for r in specific):
            result[category] = _treatment(specific[0])
    return result


def _line_sum(items: list[dict], keep) -> float:
    return sum(_num(i.get("line_total")) or 0.0 for i in items if keep(str(i.get("category") or "").lower()))


def _check_reverse_charge(invoice: dict[str, Any], vendor: dict | None, rc_rules: list[dict],
                          ctx: dict[str, Any]) -> tuple[list, list]:
    home = settings_of(ctx)["jurisdiction"].upper()
    vendor_country = (vendor or {}).get("country", "").upper()
    tax_amount = _num(invoice.get("tax_amount")) or 0.0
    rate = max(float(r["rate"]) for r in rc_rules)
    base = _num(invoice.get("subtotal"))
    if base is None:
        base = _line_sum(invoice.get("line_items") or [], lambda _c: True)
    base -= abs(_num(invoice.get("discount_amount")) or 0.0)
    self_assessed = round(base * rate, 2)
    findings: list[dict] = []
    if tax_amount > 0.005:
        findings.append(finding("TAX_REVERSE_CHARGE_CHARGED", f"{vendor_country} vendor charged {tax_amount:,.2f} tax; "
                                f"{home} applies reverse charge to this supply, so the buyer accounts for the tax "
                                f"and the vendor should charge none", amount_at_risk=tax_amount))
    elif (invoice.get("tax_treatment") or "") != "reverse_charge":
        findings.append(finding("TAX_REVERSE_CHARGE_NOTICE", f"no tax charged on a {vendor_country} supply to "
                                f"{home}, but the invoice does not state that reverse charge applies"))
    detail = (f"reverse charge ({vendor_country} vendor, {home} buyer): buyer self-accounts {rate * 100:g}% "
              f"on {base:,.2f} = {self_assessed:,.2f}")
    return findings, [_scope("tax_rules", "performed", detail)]


def check_tax(invoice: dict[str, Any], vendor: dict | None, ctx: dict[str, Any]) -> tuple[list, list]:
    jurisdiction = tax_jurisdiction(vendor, ctx)
    findings: list[dict] = []
    scope: list[dict] = []
    rate = _num(invoice.get("tax_rate"))
    tax_amount = _num(invoice.get("tax_amount")) or 0.0
    items = invoice.get("line_items") or []
    rc_rules = reverse_charge_rules(invoice, vendor, ctx)
    nil = exempt_categories(invoice, vendor, ctx) if not rc_rules else {}
    if rc_rules:
        findings, scope = _check_reverse_charge(invoice, vendor, rc_rules, ctx)
    elif not jurisdiction:
        scope.append(_scope("tax_rules", "not_performed", "no jurisdiction set for the organisation or vendor"))
    elif rate is not None:
        rules = [r for r in ctx.get("tax_rules") or [] if _rule_applies(r, jurisdiction, _issued(invoice, ctx))
                 and _treatment(r) != "reverse_charge"]
        if not rules:
            findings.append(finding("TAX_NO_RULES", f"no tax rules configured for {jurisdiction}"))
            scope.append(_scope("tax_rules", "not_performed", f"no rules for {jurisdiction}"))
        else:
            categories = {str(i.get("category") or "").lower() for i in items} or {""}
            allowed = sorted({round(float(r["rate"]), 6) for r in rules
                              if any(_category_matches(r, c) for c in categories)})
            if not any(abs(rate - a) < 1e-6 for a in allowed):
                shown = ", ".join(f"{a * 100:g}%" for a in allowed) or "none"
                findings.append(finding("TAX_RATE_INVALID", f"{rate * 100:g}% charged; allowed in {jurisdiction} "
                                        f"for these items: {shown}", amount_at_risk=tax_amount))
            scope.append(_scope("tax_rules", "performed", f"{jurisdiction}, {len(rules)} rule(s)"))
    else:
        scope.append(_scope("tax_rules", "not_performed", "no tax rate stated on the invoice"))

    if nil and tax_amount > 0.005:
        # The tax can be at most the rate on the taxable lines plus freight and charges.
        taxable = _line_sum(items, lambda c: c not in nil)
        exempt_total = _line_sum(items, lambda c: c in nil)
        extras = (_num(invoice.get("shipping_amount")) or 0.0) + (_num(invoice.get("other_charges")) or 0.0)
        ceiling = (rate or 0.0) * (taxable + extras) if taxable else 0.0
        if tax_amount > ceiling + 0.01:
            names = ", ".join(f"{c} ({t.replace('_', '-')})" for c, t in sorted(nil.items()))
            excess = round(tax_amount - ceiling, 2)
            findings.append(finding("TAX_CHARGED_ON_EXEMPT", f"{tax_amount:,.2f} tax charged, at most {ceiling:,.2f} "
                                    f"is due: {exempt_total:,.2f} of the lines are {names} in {jurisdiction}",
                                    expected=round(ceiling, 2), actual=tax_amount, delta=excess,
                                    amount_at_risk=excess))
    claim = invoice.get("tax_treatment") or ""
    if claim in _NIL_RATED and tax_amount <= 0.005 and not rc_rules and jurisdiction:
        categories = sorted({str(i.get("category") or "").lower() for i in items} - {""})
        uncovered = [c for c in categories if c not in nil]
        if uncovered or not categories:
            shown = ", ".join(uncovered) or "(no categories on the invoice)"
            findings.append(finding("TAX_EXEMPTION_UNSUPPORTED", f"invoice states the supply is "
                                    f"{claim.replace('_', '-')}, but no {jurisdiction} rule makes {shown} "
                                    f"exempt or zero-rated"))

    tax_id = invoice.get("vendor_tax_id") or ""
    if tax_amount > 0 and not tax_id:
        findings.append(finding("TAX_ID_MISSING", f"tax of {tax_amount:.2f} charged but the invoice shows no "
                                f"vendor tax registration number"))
    if tax_id and jurisdiction and supported(jurisdiction):
        valid, fmt = validate_tax_id(tax_id, jurisdiction)
        if valid is False:
            findings.append(finding("TAX_ID_INVALID", f"{tax_id} is not a valid {jurisdiction} {fmt}"))
        scope.append(_scope("tax_id", "performed", f"format check ({jurisdiction} {fmt}); registration not "
                            f"confirmed with the tax authority"))
    elif tax_id:
        scope.append(_scope("tax_id", "not_performed", f"no tax ID format known for '{jurisdiction or 'unset'}'"))
    return findings, scope


# --------------------------------------------------------------------------- anomalies
def check_anomalies(invoice: dict[str, Any], ctx: dict[str, Any]) -> tuple[list, list]:
    settings = settings_of(ctx)
    total = _num(invoice.get("grand_total"))
    if total is None:
        return [], [_scope("anomalies", "not_performed", "no invoice total")]
    findings: list[dict] = []
    currency = (invoice.get("currency") or "").upper()
    # Thresholds are configured in the base currency, so totals are converted first.
    base_total = to_base(total, currency, ctx)
    thresholds = sorted({t for t in [_num(settings.get("approval_threshold")), *map(_num, ctx.get("policy_thresholds") or [])]
                         if t}) if base_total is not None else []
    if total >= 1000 and total % 100 == 0:
        findings.append(finding("ANOM_ROUND_AMOUNT", f"total is exactly {total:,.2f}"))
    for t in thresholds:
        if NEAR_THRESHOLD * t <= base_total < t:
            findings.append(finding("ANOM_BELOW_THRESHOLD", f"total {base_total:,.2f} (base currency) is within 5% "
                                    f"under the {t:,.2f} approval threshold"))
    vendor = normalize_name(invoice.get("vendor", ""))
    same_vendor = [h for h in ctx.get("history") or []
                   if similarity(vendor, normalize_name(h.get("vendor", ""))) >= VENDOR_MATCH]
    issued, _ = parse_date(invoice.get("invoice_date", ""), settings["date_order"])
    anchor = issued or _today(ctx)
    for t in thresholds:
        if base_total >= t:
            continue
        nearby = []
        for h in same_vendor:
            h_base = to_base(_num(h.get("grand_total")), h.get("currency", ""), ctx)
            d = parse_date(h.get("invoice_date", ""), "DMY")[0]
            if h_base is not None and h_base < t and d is not None and abs((anchor - d).days) <= SPLIT_WINDOW_DAYS:
                nearby.append(h_base)
        combined = base_total + sum(nearby)
        if nearby and combined >= t:
            findings.append(finding("ANOM_SPLIT", f"{len(nearby) + 1} invoices from this vendor within "
                                    f"{SPLIT_WINDOW_DAYS} days total {combined:,.2f} (base currency), over the "
                                    f"{t:,.2f} threshold, while each is under it", amount_at_risk=total))
            break
    amounts = [_num(h.get("grand_total")) for h in same_vendor
               if (h.get("currency") or "").upper() == currency and _num(h.get("grand_total"))]
    if len(amounts) >= 5:
        mid = median(amounts)
        mad = median(abs(a - mid) for a in amounts) or (mid * 0.1) or 1.0
        if total > 2 * mid and (total - mid) / (1.4826 * mad) > 3.5:
            findings.append(finding("ANOM_UNUSUAL_AMOUNT", f"total {total:,.2f} against a median of {mid:,.2f} "
                                    f"over {len(amounts)} earlier invoices", amount_at_risk=total - mid))
    elif not same_vendor and base_total is not None:
        large = _num(settings.get("approval_threshold")) or 10 * float(settings["materiality_amount"])
        if base_total >= large:
            findings.append(finding("ANOM_NEW_VENDOR_LARGE", f"first invoice from this vendor, total "
                                    f"{base_total:,.2f} in base currency"))
    detail = f"{len(same_vendor)} earlier invoice(s) from this vendor"
    if base_total is None:
        return findings, [_scope("anomalies", "partial", detail + "; threshold checks skipped (no FX rate)")]
    return findings, [_scope("anomalies", "performed", detail)]


def run_all(invoice: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    """All controls. Returns findings, scope, normalised dates and PO-price overcharge."""
    findings: list[dict] = []
    scope: list[dict] = []
    f, s, normalized = check_dates(invoice, ctx)
    findings += f
    scope += s
    for check in (check_currency, check_duplicates):
        f, s = check(invoice, ctx)
        findings += f
        scope += s
    f, s, vendor = check_vendor(invoice, ctx)
    findings += f
    scope += s
    f, s = check_conflicts(invoice, vendor, ctx)
    findings += f
    scope += s
    f, s, po_overcharge = check_three_way(invoice, ctx)
    findings += f
    scope += s
    f, s = check_tax(invoice, vendor, ctx)
    findings += f
    scope += s
    f, s = check_anomalies(invoice, ctx)
    findings += f
    scope += s
    return {"findings": findings, "scope": scope, "normalized": normalized,
            "po_overcharge": po_overcharge, "vendor": vendor}
