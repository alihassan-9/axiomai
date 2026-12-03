"""Long-term memory: what the organisation's own past audits say about a vendor.

Memory is rebuilt for every case from the database (see
``app.services.audit_context``): completed audits and reviewer decisions. Nothing
is cached in a process, so memory is always consistent with the books, survives
restarts, is encrypted at rest like the audits it comes from, and is separated by
organisation.

Poisoning guard: baselines (bank accounts a vendor uses, its normal unit prices)
are learned only from TRUSTED earlier invoices: audits with no high or critical
finding, or whose findings a reviewer overruled. Otherwise someone could submit a
run of doctored invoices to make a new bank account or an inflated price look
normal. Warnings that only add caution (an account another vendor also used, an
account on an invoice reviewers confirmed as a problem, a long silence) use all
history, because an attacker gains nothing by triggering them.
"""
from __future__ import annotations

from collections import Counter
from datetime import date
from typing import Any

from app.finance.text import normalize_name, normalize_reference


def _num(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None  # drop NaN


def _date(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def vendor_profile(context: dict[str, Any], vendor: str) -> dict[str, Any]:
    """Everything memory holds about one vendor."""
    key = normalize_name(vendor or "")
    profile: dict[str, Any] = {
        "vendor": vendor, "invoices": 0, "trusted_invoices": 0, "bank_accounts": set(),
        # (description, currency) -> [(invoice date or None, unit price)], trusted invoices only
        "unit_prices": {}, "last_invoice_date": None,
        "confirmed_reviews": 0, "overridden_codes": Counter(),
    }
    if not key:
        return profile
    for h in context.get("history") or []:
        if normalize_name(h.get("vendor") or "") != key:
            continue
        profile["invoices"] += 1
        issued = _date(h.get("invoice_date"))
        if issued and (profile["last_invoice_date"] is None or issued > profile["last_invoice_date"]):
            profile["last_invoice_date"] = issued
        if not h.get("trusted"):
            continue
        profile["trusted_invoices"] += 1
        bank = normalize_reference(h.get("bank_account") or "")
        if bank:
            profile["bank_accounts"].add(bank)
        currency = (h.get("currency") or "").upper()
        for item in h.get("unit_prices") or []:
            price = _num(item.get("unit_price"))
            desc = normalize_name(item.get("description") or "")
            if price and price > 0 and desc:
                profile["unit_prices"].setdefault((desc, currency), []).append((issued, price))
    for r in context.get("review_memory") or []:
        if normalize_name(r.get("vendor") or "") != key:
            continue
        if r.get("decision") == "confirm" and r.get("severe"):
            profile["confirmed_reviews"] += 1
        elif r.get("decision") == "override":
            profile["overridden_codes"].update(r.get("codes") or [])
    return profile


def bank_usage(context: dict[str, Any], bank: str, vendor: str) -> dict[str, Any]:
    """Who else was paid into this account: other vendors, and invoices that reviewers
    confirmed as problems (any vendor)."""
    account = normalize_reference(bank or "")
    own = normalize_name(vendor or "")
    others: set[str] = set()
    flagged = 0
    if account:
        for h in context.get("history") or []:
            name = normalize_name(h.get("vendor") or "")
            if name and name != own and normalize_reference(h.get("bank_account") or "") == account:
                others.add(h.get("vendor") or name)
        for r in context.get("review_memory") or []:
            if r.get("decision") == "confirm" and r.get("severe") \
                    and normalize_reference(r.get("bank_account") or "") == account:
                flagged += 1
    return {"other_vendors": sorted(others), "flagged_reviews": flagged}


def has_memory(context: dict[str, Any], vendor: str, bank: str = "") -> bool:
    profile = vendor_profile(context, vendor)
    if profile["invoices"] or profile["confirmed_reviews"] or profile["overridden_codes"]:
        return True
    usage = bank_usage(context, bank, vendor)
    return bool(usage["other_vendors"] or usage["flagged_reviews"])
