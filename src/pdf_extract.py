"""
Stage 1a — getting the text out of a PDF, page by page.

Page numbers are kept throughout, so any passage the tool later extracts can be
traced back to the page it came from. Most ISA documents have a proper text
layer and come out cleanly. Some are scans, and those pages come out nearly
empty; those are sent to OCR instead.

Nothing here talks to an LLM or to the network.
"""

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import pdfplumber

import config

log = logging.getLogger(__name__)


@dataclass
class Page:
    """One page of a document, and where its text came from."""

    number: int  # 1-based, matching what the reader sees
    text: str
    source: str  # "text", "ocr", or "empty"

    @property
    def word_count(self) -> int:
        return len(self.text.split())


class PdfReadError(Exception):
    """Raised when the PDF cannot be opened at all."""


def tesseract_available() -> bool:
    """
    Check whether OCR is usable on this machine.

    Tesseract is a separate program, not a Python package, so it has to be
    installed and on the PATH. When it is missing the tool carries on without
    it rather than failing: a scanned page is skipped with a warning, which is
    much better than losing the other two hundred pages.
    """
    try:
        import pytesseract
    except ImportError:
        return False

    if config.TESSERACT_CMD:
        pytesseract.pytesseract.tesseract_cmd = config.TESSERACT_CMD

    try:
        pytesseract.get_tesseract_version()
        return True
    except Exception:
        return False


def needs_ocr(text: str) -> bool:
    """
    Decide whether a page looks like a scan.

    A page yielding fewer than 100 words is treated as scanned. This is a blunt
    test on purpose: a genuinely sparse page such as a section divider costs one
    wasted OCR attempt, whereas a missed scan silently loses a page of content.
    """
    return len(text.split()) < config.OCR_WORD_THRESHOLD


def ocr_page(pdf_path: Path, page_number: int, dpi: int = 300) -> Optional[str]:
    """
    Re-read a single page as an image and run OCR on it.

    Renders through pdfplumber, which uses pypdfium2 underneath — so this needs
    no separate Ghostscript or ImageMagick install on Windows. Returns None if
    OCR is unavailable or fails, and the caller keeps whatever text it had.
    """
    if not tesseract_available():
        return None

    import pytesseract

    try:
        with pdfplumber.open(str(pdf_path)) as pdf:
            page = pdf.pages[page_number - 1]
            image = page.to_image(resolution=dpi).original
            return pytesseract.image_to_string(image) or None
    except Exception as exc:
        log.warning("OCR failed on page %s: %s", page_number, exc)
        return None


def extract_pages(pdf_path: Path, use_ocr: bool = True) -> list[Page]:
    """
    Read every page of a PDF and return its text with page numbers attached.

    Any page that comes back nearly empty is re-read with OCR when that is
    available. A page that fails both ways is kept as an empty page rather than
    dropped, so the page numbering never shifts.
    """
    pdf_path = Path(pdf_path)
    if not pdf_path.exists():
        raise PdfReadError(f"File not found: {pdf_path}")

    try:
        with pdfplumber.open(str(pdf_path)) as pdf:
            raw = [(i + 1, page.extract_text() or "") for i, page in enumerate(pdf.pages)]
    except Exception as exc:
        # A clear message rather than a stack trace — this surfaces in the
        # status bar, where a traceback would be no help at all.
        raise PdfReadError(f"Could not open this PDF: {exc}") from exc

    ocr_ready = use_ocr and tesseract_available()
    if use_ocr and not ocr_ready:
        log.warning(
            "Tesseract is not available, so scanned pages will be skipped. "
            "See docs/SETUP.md to install it."
        )

    pages: list[Page] = []
    for number, text in raw:
        if not needs_ocr(text):
            pages.append(Page(number=number, text=text, source="text"))
            continue

        if ocr_ready:
            recovered = ocr_page(pdf_path, number)
            if recovered and len(recovered.split()) > len(text.split()):
                pages.append(Page(number=number, text=recovered, source="ocr"))
                continue

        pages.append(
            Page(number=number, text=text, source="text" if text.strip() else "empty")
        )

    return pages


def summarise(pages: list[Page]) -> dict:
    """
    A short account of what came out of the document.

    Shown in the status bar so a document that is mostly unreadable scans is
    obvious immediately, rather than after a run that quietly found nothing.
    """
    return {
        "pages": len(pages),
        "words": sum(p.word_count for p in pages),
        "ocr_pages": sum(1 for p in pages if p.source == "ocr"),
        "empty_pages": sum(1 for p in pages if p.source == "empty"),
    }
