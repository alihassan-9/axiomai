"""PDF/image text extraction: pdfplumber first, Tesseract OCR fallback for scans."""
import hashlib
import io
import threading
from collections import OrderedDict
from dataclasses import dataclass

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


@dataclass(frozen=True)
class _Scan:
    pages: int
    text: str | None  # None: not extracted in this pass
    tables: tuple | None


# The worker reads a PDF's text, then the Reader agent asks for its tables. Parsing a
# page is the expensive part, so a text read also takes the tables in the same pass,
# and the result is kept for a few documents (keyed by content hash, never stale). A
# tables-only request on an unseen document parses only what tables need.
_CACHE_SIZE = 8
_cache: "OrderedDict[str, _Scan]" = OrderedDict()
_cache_lock = threading.Lock()


def _scan(data: bytes, text: bool = True, tables: bool = True) -> _Scan:
    key = hashlib.sha256(data).hexdigest()
    with _cache_lock:
        hit = _cache.get(key)
        if hit is not None and (not text or hit.text is not None) and (not tables or hit.tables is not None):
            _cache.move_to_end(key)
            return hit
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        pages = len(pdf.pages)
        if pages > MAX_PAGES:  # checked before any page is parsed
            raise DocumentTooLarge(f"document has {pages} pages; the limit is {MAX_PAGES}")
        texts: list[str] = []
        found: list = []
        for page in pdf.pages:
            if text:
                texts.append(page.extract_text() or "")
            if tables:
                found.extend(page.extract_tables() or [])  # reuses the page's parsed objects
            page.flush_cache()
    scan = _Scan(pages=pages, text="\n".join(texts) if text else None, tables=tuple(found) if tables else None)
    with _cache_lock:
        _cache[key] = scan
        while len(_cache) > _CACHE_SIZE:
            _cache.popitem(last=False)
    return scan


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
        text = _scan(data).text
        if len(text.strip()) >= 40:  # enough native text, so not a scan
            return text, "pdfplumber"
        ocr = _ocr_pdf(data)
        return (ocr, "ocr") if ocr.strip() else (text, "pdfplumber")
    # PNG / JPEG uploads go straight to OCR.
    return _ocr_image(data), "ocr"


def extract_tables(data: bytes) -> list[list[list[str | None]]]:
    """Extract raw tables from a native PDF (used by the deterministic extractor).
    Returns fresh lists, so a caller can never alter the cached scan."""
    return [[list(row) for row in table] for table in _scan(data, text=False).tables or ()]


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
