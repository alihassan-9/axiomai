"""PDF/image text extraction: pdfplumber first, Tesseract OCR fallback for scans."""
import io

import pdfplumber
import structlog

from app.core.config import settings
from app.finance.text import normalize_digits

log = structlog.get_logger(__name__)

# An invoice is a few pages. Larger files (or PDF bombs) would tie up a worker in OCR
# and, if silently truncated, could hide content from the audit, so they are refused.
MAX_PAGES = 50


class DocumentTooLarge(ValueError):
    pass


def page_count(data: bytes) -> int:
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        return len(pdf.pages)


def extract_text(data: bytes, content_type: str) -> tuple[str, str]:
    """Return (text, method). Method is 'pdfplumber' | 'ocr'.

    Arabic-Indic digits are converted to ASCII here, once, so every later step (parsing,
    grounding, math) sees the same numbers."""
    text, method = _extract_raw(data, content_type)
    return normalize_digits(text), method


def _extract_raw(data: bytes, content_type: str) -> tuple[str, str]:
    if content_type == "application/pdf":
        pages = page_count(data)
        if pages > MAX_PAGES:
            raise DocumentTooLarge(f"document has {pages} pages; the limit is {MAX_PAGES}")
        text = _pdf_text(data)
        if len(text.strip()) >= 40:  # enough native text, so not a scan
            return text, "pdfplumber"
        ocr = _ocr_pdf(data)
        return (ocr, "ocr") if ocr.strip() else (text, "pdfplumber")
    # PNG / JPEG uploads go straight to OCR.
    return _ocr_image(data), "ocr"


def _pdf_text(data: bytes) -> str:
    parts: list[str] = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for page in pdf.pages:
            parts.append(page.extract_text() or "")
    return "\n".join(parts)


def extract_tables(data: bytes) -> list[list[list[str | None]]]:
    """Extract raw tables from a native PDF (used by the deterministic extractor)."""
    tables: list[list[list[str | None]]] = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for page in pdf.pages:
            tables.extend(page.extract_tables() or [])
    return tables


def _ocr_pdf(data: bytes) -> str:
    try:
        import pytesseract
        from pdf2image import convert_from_bytes
    except ImportError:  # OCR stack optional in dev environments
        return ""
    try:
        pages = convert_from_bytes(data, dpi=200)
        return "\n".join(_ocr(pytesseract, p) for p in pages)
    except Exception as exc:  # noqa: BLE001 - OCR is best-effort; empty text falls through
        log.warning("ocr_pdf_failed", error=str(exc))
        return ""


def _ocr_image(data: bytes) -> str:
    try:
        import pytesseract
        from PIL import Image
    except ImportError:
        return ""
    try:
        return _ocr(pytesseract, Image.open(io.BytesIO(data)))
    except Exception as exc:  # noqa: BLE001 - OCR is best-effort; empty text falls through
        log.warning("ocr_image_failed", error=str(exc))
        return ""


def _ocr(pytesseract, image) -> str:
    """OCR with the configured language packs; retry in English if a pack is not installed."""
    languages = settings.ocr_languages.strip() or "eng"
    try:
        return pytesseract.image_to_string(image, lang=languages)
    except pytesseract.TesseractError as exc:
        if languages == "eng":
            raise
        log.warning("ocr_language_unavailable", languages=languages, error=str(exc))
        return pytesseract.image_to_string(image, lang="eng")
