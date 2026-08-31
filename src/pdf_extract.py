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


def _cluster_rows(words: list[dict], tolerance: float = 3.0) -> list[list[dict]]:
    """
    Group words into visual rows by how close their vertical position is.

    Two-column detection needs to know which words sit "on the same line" on
    the page, which is not the same question as which words extract_text()
    would put in the same output line.
    """
    rows: list[list[dict]] = []
    for word in sorted(words, key=lambda w: w["top"]):
        if rows and abs(word["top"] - rows[-1][0]["top"]) <= tolerance:
            rows[-1].append(word)
        else:
            rows.append([word])
    return rows


def _find_column_gap(words: list[dict], page_width: float) -> float | None:
    """
    Look for a real column gutter, and return its centre x-coordinate, or
    None if the page looks like ordinary single-column text.

    The signal is where lines START, not where words END. A word's right
    edge (x1) varies constantly with ordinary line length and justification
    — a long word can end well past a genuine column boundary even on a
    single-column page, which was the first version of this function's bug:
    looking for empty space between word SPANS found the gutter blocked by
    whatever word happened to run closest to it. Where a paragraph's lines
    actually begin (x0) is far steadier, because a column's left margin does
    not move. Two columns of body text produce two tight clusters of line
    starts with real empty space between them; one column produces one.
    """
    if len(words) < 20:
        return None

    lo, hi = page_width * 0.25, page_width * 0.75
    starts = sorted(w["x0"] for w in words if lo <= w["x0"] <= hi)
    if len(starts) < 2:
        return None

    best_gap, best_center = 0.0, None
    for a, b in zip(starts, starts[1:]):
        gap = b - a
        if gap > best_gap:
            best_gap, best_center = gap, (a + b) / 2

    if best_gap < page_width * 0.03 or best_center is None:
        return None  # no gap wide enough to plausibly be a gutter

    # A wide gap alone is not enough. A single wide or centred line — a
    # title, a heading — naturally has some words before the midpoint and
    # some after, which looks like column content unless it is checked
    # further.
    #
    # The check that matters is not whether any one row straddles the gap —
    # on a real two-column page most rows do NOT: a left-column line and a
    # right-column line only coincidentally share a row's vertical position.
    # The true signature is that MANY rows sit entirely on one side, and
    # MANY OTHER rows sit entirely on the other — two parallel, independent
    # blocks of text. A title page never produces this: its lines are
    # single, page-wide rows, so classifying each row as purely-left,
    # purely-right or straddling leaves almost nothing in the "purely one
    # side" buckets.
    rows = _cluster_rows(words)
    pure_left = sum(1 for row in rows if all(w["x1"] <= best_center for w in row))
    pure_right = sum(1 for row in rows if all(w["x0"] >= best_center for w in row))

    if pure_left >= 5 and pure_right >= 5 and (pure_left + pure_right) >= len(rows) * 0.4:
        return best_center
    return None


def _words_to_text(words: list[dict]) -> str:
    """
    Reconstruct ordinary reading-order text from a list of words.

    Groups words into visual rows by vertical position, then joins each row
    left to right and the rows top to bottom. Used on one column's worth of
    words at a time, so each column reads as plain single-column text.
    """
    if not words:
        return ""
    lines = []
    for row in _cluster_rows(words):
        lines.append(" ".join(w["text"] for w in sorted(row, key=lambda w: w["x0"])))
    return "\n".join(lines)


def extract_page_text(page) -> str:
    """
    Extract one page's text, splitting genuine two-column layouts first.

    pdfplumber's own extract_text() reads roughly left-to-right across the
    full page width, which is correct for ordinary text but corrupts a real
    two-column layout: it interleaves whichever words from each column
    happen to share a vertical position, word by word, producing two
    unrelated sentences merged into gibberish.

    Each word is assigned whole to one column or the other by its centre
    x-position, then each column's words are reassembled into text
    separately. Geometric cropping was tried first and rejected: clipping
    the page at an exact x-coordinate can slice straight through a
    character whose glyph straddles the cut line, leaving a stray letter
    stranded at the start of the other column's text.
    """
    words = page.extract_words()
    gap_center = _find_column_gap(words, page.width)
    if gap_center is None:
        return page.extract_text() or ""

    left_words = [w for w in words if (w["x0"] + w["x1"]) / 2 < gap_center]
    right_words = [w for w in words if (w["x0"] + w["x1"]) / 2 >= gap_center]
    return f"{_words_to_text(left_words)}\n{_words_to_text(right_words)}"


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
            raw = [(i + 1, extract_page_text(page)) for i, page in enumerate(pdf.pages)]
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
