"""Normalisation and fuzzy matching for names, references and line descriptions."""
import re
from difflib import SequenceMatcher

_LEGAL_SUFFIXES = r"\b(?:ltd|limited|llc|inc|incorporated|corp|corporation|co|company|plc|gmbh|pvt|private|sa|bv)\b"

# Arabic-Indic (U+0660 to U+0669) and Extended Arabic-Indic, used for Persian and Urdu
# (U+06F0 to U+06F9), plus the Arabic decimal and thousands separators, mapped to ASCII so
# amounts on Gulf and South Asian invoices parse and audit like any other.
_DIGITS = {**{0x0660 + i: str(i) for i in range(10)}, **{0x06F0 + i: str(i) for i in range(10)},
           0x066B: ".", 0x066C: ","}


def normalize_digits(text: str) -> str:
    """Arabic-Indic '١٢٣٫٥٠' -> '123.50'. ASCII text is returned unchanged."""
    return (text or "").translate(_DIGITS)


def normalize_name(name: str) -> str:
    """'Apex Industrial Parts (Pvt.) Ltd.' -> 'apex industrial parts'."""
    text = re.sub(r"[^a-z0-9 ]+", " ", (name or "").lower())
    text = re.sub(_LEGAL_SUFFIXES, " ", text)
    return re.sub(r"\s+", " ", text).strip()


def normalize_reference(ref: str) -> str:
    """'INV-2026/0042' -> 'INV20260042' (case, spaces and punctuation ignored)."""
    return re.sub(r"[^A-Z0-9]", "", (ref or "").upper())


def similarity(a: str, b: str) -> float:
    """0..1 similarity of two already-normalised strings."""
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def references_similar(a: str, b: str) -> bool:
    """Invoice numbers that differ by one character or a suffix (INV-1001 vs INV-1001A)."""
    x, y = normalize_reference(a), normalize_reference(b)
    if not x or not y or x == y:
        return False
    if x.startswith(y) or y.startswith(x):
        return abs(len(x) - len(y)) <= 2
    if len(x) == len(y):
        return sum(1 for p, q in zip(x, y) if p != q) == 1
    return False


def best_match(text: str, candidates: list[str], threshold: float = 0.75) -> tuple[int, float]:
    """Index and score of the most similar candidate, or (-1, score) below threshold."""
    target = normalize_name(text)
    best_i, best_s = -1, 0.0
    for i, cand in enumerate(candidates):
        s = similarity(target, normalize_name(cand))
        if s > best_s:
            best_i, best_s = i, s
    return (best_i, best_s) if best_s >= threshold else (-1, best_s)
