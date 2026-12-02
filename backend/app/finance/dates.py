"""Date parsing for invoice dates as printed.

Handles ISO (2026-05-14), numeric with any separator (14/05/2026, 05.14.26) and
textual months (14 May 2026, May 14, 2026). For numeric dates where both day and
month could be either (03/04/2026), the organisation's ``date_order`` decides and
the result is flagged ambiguous so a reviewer knows the reading was a choice.
"""
import re
from datetime import date

_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}


def _year(value: int) -> int:
    return value + 2000 if value < 100 else value


def _make(y: int, m: int, d: int) -> date | None:
    try:
        return date(_year(y), m, d)
    except ValueError:
        return None


def parse_date(text: str, order: str = "DMY") -> tuple[date | None, bool]:
    """Return (date or None, ambiguous)."""
    raw = (text or "").strip()
    if not raw:
        return None, False
    lowered = raw.lower()

    textual = re.search(r"(\d{1,2})\s+([a-z]{3,9})\.?,?\s+(\d{4})", lowered)  # 14 May 2026
    if textual and textual.group(2)[:3] in _MONTHS:
        return _make(int(textual.group(3)), _MONTHS[textual.group(2)[:3]], int(textual.group(1))), False
    textual = re.search(r"([a-z]{3,9})\.?\s+(\d{1,2}),?\s+(\d{4})", lowered)  # May 14, 2026
    if textual and textual.group(1)[:3] in _MONTHS:
        return _make(int(textual.group(3)), _MONTHS[textual.group(1)[:3]], int(textual.group(2))), False

    numeric = re.search(r"(\d{1,4})[\-/. ](\d{1,2})[\-/. ](\d{1,4})", raw)
    if not numeric:
        return None, False
    a, b, c = (int(g) for g in numeric.groups())
    if len(numeric.group(1)) == 4:  # ISO-like: year first
        return _make(a, b, c), False
    if a > 12 and b <= 12:
        return _make(c, b, a), False  # day first
    if b > 12 and a <= 12:
        return _make(c, a, b), False  # month first
    if a == b:
        return _make(c, a, b), False  # 05/05: same either way
    if order.upper() == "MDY":
        return _make(c, a, b), True
    return _make(c, b, a), True


def to_iso(text: str, order: str = "DMY") -> str:
    parsed, _ = parse_date(text, order)
    return parsed.isoformat() if parsed else ""
