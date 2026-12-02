"""Tax identifier format validation per jurisdiction.

Format checks only (and the published check-digit algorithms where they exist:
GB VAT mod-97, IN GSTIN). A valid format does not prove the number is registered:
confirming registration needs the tax authority's lookup service, which this
module does not call.
"""
import re

_GSTIN_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def _gb_vat_checksum(digits: str) -> bool:
    """HMRC 9-digit VAT check: weighted sum + check digits, mod 97 (old or 9755 scheme)."""
    weights = [8, 7, 6, 5, 4, 3, 2]
    total = sum(int(d) * w for d, w in zip(digits[:7], weights)) + int(digits[7:9])
    return total % 97 == 0 or (total + 55) % 97 == 0


def _gstin_checksum(value: str) -> bool:
    total = 0
    for i, ch in enumerate(value[:14]):
        v = _GSTIN_CHARS.index(ch) * (2 if i % 2 else 1)
        total += v // 36 + v % 36
    return _GSTIN_CHARS[(36 - total % 36) % 36] == value[14]


# jurisdiction -> list of (format name, regex, optional checksum)
_FORMATS = {
    "PK": [("NTN", r"\d{7}-?\d", None), ("STRN", r"\d{13}", None), ("CNIC", r"\d{5}-?\d{7}-?\d", None)],
    "GB": [("VAT", r"(?:GB)?(\d{9})", _gb_vat_checksum)],
    "US": [("EIN", r"\d{2}-?\d{7}", None)],
    "IN": [("GSTIN", r"\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]", _gstin_checksum)],
    "AE": [("TRN", r"\d{15}", None)],
    "SA": [("VAT", r"3\d{13}3", None)],
    "DE": [("VAT", r"(?:DE)?\d{9}", None)],
    "FR": [("VAT", r"(?:FR)?[0-9A-Z]{2}\d{9}", None)],
}


def supported(jurisdiction: str) -> bool:
    return jurisdiction.upper() in _FORMATS


def validate_tax_id(value: str, jurisdiction: str) -> tuple[bool | None, str]:
    """(True/False, format name) or (None, "") when the jurisdiction is not supported."""
    formats = _FORMATS.get((jurisdiction or "").upper())
    if not formats:
        return None, ""
    cleaned = re.sub(r"[\s.]", "", (value or "").upper())
    for name, pattern, checksum in formats:
        match = re.fullmatch(pattern, cleaned)
        if match:
            if checksum is None:
                return True, name
            payload = match.group(1) if match.groups() else cleaned
            return bool(checksum(payload)), name
    return False, "/".join(name for name, _, _ in formats)
