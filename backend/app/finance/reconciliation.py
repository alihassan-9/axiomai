"""Bank to ledger reconciliation.

Matching is one-to-one and deterministic, in three passes:
  1. same amount and same normalised reference
  2. same amount, dates within the tolerance window (closest date wins)
  3. amounts within the amount tolerance and dates within the window
Everything left over is reported as unmatched on its side. The statement
difference (bank total minus ledger total) is reported in full, so the
reconciliation can never "pass" by ignoring a line.
"""
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from app.finance.dates import parse_date
from app.finance.text import normalize_reference


def _prepare(rows: list[dict[str, Any]], side: str, order: str) -> tuple[list[dict], list[dict]]:
    good, bad = [], []
    for i, row in enumerate(rows):
        try:
            amount = Decimal(str(row.get("amount")).replace(",", ""))
        except (InvalidOperation, AttributeError):
            bad.append({"side": side, "index": i, "row": row, "problem": "amount is not a number"})
            continue
        when, _ = parse_date(str(row.get("date", "")), order)
        good.append({"index": i, "amount": amount, "date": when,
                     "reference": normalize_reference(str(row.get("reference", ""))), "row": row})
    return good, bad


def _days(a: date | None, b: date | None) -> int | None:
    return None if a is None or b is None else abs((a - b).days)


def reconcile(bank: list[dict[str, Any]], ledger: list[dict[str, Any]], date_tolerance_days: int = 3,
              amount_tolerance: float = 0.0, date_order: str = "DMY") -> dict[str, Any]:
    b_rows, b_bad = _prepare(bank, "bank", date_order)
    l_rows, l_bad = _prepare(ledger, "ledger", date_order)
    tol = Decimal(str(amount_tolerance))
    used_b: set[int] = set()
    used_l: set[int] = set()
    matches: list[dict[str, Any]] = []

    def pair(rule: str, accept) -> None:
        for b in b_rows:
            if b["index"] in used_b:
                continue
            candidates = [(g, _days(b["date"], g["date"])) for g in l_rows
                          if g["index"] not in used_l and accept(b, g)]
            if not candidates:
                continue
            g, gap = min(candidates, key=lambda c: (c[1] if c[1] is not None else 10**6, c[0]["index"]))
            used_b.add(b["index"])
            used_l.add(g["index"])
            matches.append({"rule": rule, "bank_index": b["index"], "ledger_index": g["index"],
                            "amount": float(b["amount"]), "ledger_amount": float(g["amount"]),
                            "difference": float(b["amount"] - g["amount"]), "date_gap_days": gap})

    def within_window(b, g) -> bool:
        gap = _days(b["date"], g["date"])
        return gap is not None and gap <= date_tolerance_days

    pair("amount+reference", lambda b, g: b["amount"] == g["amount"] and b["reference"]
         and b["reference"] == g["reference"])
    pair("amount+date", lambda b, g: b["amount"] == g["amount"] and within_window(b, g))
    if tol > 0:
        pair("near-amount+date", lambda b, g: abs(b["amount"] - g["amount"]) <= tol and within_window(b, g))

    def leftovers(rows, used):
        return [{"index": r["index"], "amount": float(r["amount"]),
                 "date": r["date"].isoformat() if r["date"] else "", "reference": r["row"].get("reference", ""),
                 "description": r["row"].get("description", "")} for r in rows if r["index"] not in used]

    bank_total = sum((r["amount"] for r in b_rows), Decimal("0"))
    ledger_total = sum((r["amount"] for r in l_rows), Decimal("0"))
    seen: dict[tuple, int] = {}
    duplicates = []
    for r in b_rows:
        key = (r["amount"], r["date"], r["reference"])
        if key in seen:
            duplicates.append({"index": r["index"], "duplicate_of": seen[key], "amount": float(r["amount"])})
        else:
            seen[key] = r["index"]
    unmatched_bank, unmatched_ledger = leftovers(b_rows, used_b), leftovers(l_rows, used_l)
    difference = bank_total - ledger_total
    return {
        "matched": matches,
        "unmatched_bank": unmatched_bank,
        "unmatched_ledger": unmatched_ledger,
        "possible_duplicate_bank_lines": duplicates,
        "invalid_rows": b_bad + l_bad,
        "bank_total": float(bank_total),
        "ledger_total": float(ledger_total),
        "difference": float(difference),
        "reconciled": not unmatched_bank and not unmatched_ledger and not b_bad and not l_bad
                      and difference == 0 and all(m["difference"] == 0 for m in matches),
        "settings": {"date_tolerance_days": date_tolerance_days, "amount_tolerance": amount_tolerance},
    }
