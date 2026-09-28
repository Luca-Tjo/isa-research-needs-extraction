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

# pdfplumber's own default word-splitting tolerance (x_tolerance=3) missed
# every inter-word gap in document 0054's body font, which measured a
# consistent ~2.4pt between real, separate words ("to PPD of deep-sea taxa
# hinders...") -- verified character-by-character: within-word gaps were
# ~0, between-word gaps were consistently ~2.4, comfortably inside 1.5 on
# either side. That gap ran under the default threshold throughout the
# document, fusing hundreds of word pairs into single unsplittable tokens
# ("toPPDofdeep-seataxahinders...") wherever it hit -- which is also why
# verify_verbatim flagged most of that document's real quotes as
# unverified: a quote correctly spaced could never match a source that
# had collapsed the words it came from. Confirmed harmless on two
# known-good documents (0001, 0002): word counts per page barely move
# (off by at most 1) with this tighter value.
_WORD_X_TOLERANCE = 1.5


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


def _find_column_gap(words: list[dict], page_width: float, margin: float = 4.0, sample_step: float = 2.0) -> float | None:
    """
    Look for a real column gutter, and return its centre x-coordinate, or
    None if the page looks like ordinary single-column text.

    Rewritten after the first version (which picked the single widest gap
    between where lines START, then required many rows to sit purely on
    one side of it) proved unable to find a gutter on either of two real
    documents it was built for, 0019 and 0054 — both flooded pipeline
    output with sentences fused mid-word ("...which lacks distinctly
    visible Thedeepseaiscurrentlyb...") because the gutter it needed was
    never even considered a candidate, or was rejected once found. Two
    separate, confirmed-against-real-pages reasons:

    1. "Widest gap between line-start x-positions" is not the same
       question as "where is the empty vertical band". On 0054 page 3, an
       indentation artifact produced a wider start-to-start gap at x=174
       than the real gutter's own gap near x=298, so the real gutter was
       never even the winning candidate.

    2. "Many rows sit purely on one side" assumes a real two-column page's
       left and right lines rarely share a vertical position. Checked
       against both documents: the opposite is true for a properly
       typeset page — matching line heights put a left-column line and a
       right-column line at *the same* height on nearly every row, so
       "pure" rows (all-left or all-right) were nearly nonexistent even on
       pages that are genuinely, confirmably two-column throughout.

    This version instead asks, at each x position across the page's middle
    half: how many rows have a word covering it? A real gutter is a band
    where almost none do — tolerant of the odd repeated header/footer row
    bleeding into that band (0019's running title did, on every page), since
    it only asks for a low count, not zero. The widest such band is the
    candidate; a lower-bar confirmation (no more than half the rows
    straddling its centre — no longer "purely on one side", since that
    isn't the real two-column signature either) guards against a single
    centred title or heading looking like a gutter by coincidence. Verified
    against both real documents (every previously-fused page now renders as
    clean, ordered left-then-right prose) and against two known-single-
    column documents from this project's earlier work (0001, 0002: zero
    pages fire) plus the table pages of 0032 that motivated the original
    version (already excluded before this ever runs — see extract_page_text).
    """
    if len(words) < 20:
        return None

    rows = _cluster_rows(words)
    # A row with only a handful of words (a heading, a page number, a
    # caption) says little about column structure either way — restricting
    # to rows with real body-text density is what makes the coverage count
    # below meaningful.
    testable = [row for row in rows if len(row) >= 4]
    if len(testable) < 4:
        return None

    lo, hi = page_width * 0.25, page_width * 0.75
    n = len(testable)
    low_coverage = max(1, n * 0.1)

    best_width, best_center = 0.0, None
    run_start = None
    x = lo
    while x <= hi:
        coverage = sum(1 for row in testable if any(w["x0"] <= x <= w["x1"] for w in row))
        if coverage <= low_coverage:
            if run_start is None:
                run_start = x
        elif run_start is not None:
            width = x - run_start
            if width > best_width:
                best_width, best_center = width, (run_start + x) / 2
            run_start = None
        x += sample_step
    if run_start is not None and hi - run_start > best_width:
        best_width, best_center = hi - run_start, (run_start + hi) / 2

    if best_center is None or best_width < page_width * 0.02:
        return None  # no band wide enough to plausibly be a gutter

    confirmed = sum(
        1 for row in testable if not any(w["x0"] < best_center + margin and w["x1"] > best_center - margin for w in row)
    )
    if confirmed >= max(4, n * 0.5):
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


def _find_real_tables(page) -> list:
    """
    Real, ruled tables on this page — not ordinary text mistaken for one.

    Left at pdfplumber's default "lines" strategy on purpose: it only calls
    something a table when actual ruling lines are present in the PDF, which
    is exactly what a formal ISA summary table has and an ordinary paragraph
    does not. The looser "text" strategy (alignment without ruling lines)
    would catch unruled tables too, but risks mistaking two-column prose for
    a grid — the same failure _find_column_gap exists to avoid, approached
    from the opposite direction. A borderless table is a known remaining gap.

    A single ruled box around a callout or a figure is structurally
    indistinguishable from a table until its contents are checked — rejected
    here rather than left for the caller to discover mid-chunk.
    """
    try:
        candidates = page.find_tables()
    except Exception:
        return []

    real = []
    for table in candidates:
        try:
            rows = table.extract()
        except Exception:
            continue
        if len(rows) < 2:
            continue  # one row is a ruled box, not a table
        if not any(len(row) >= 2 for row in rows):
            continue  # one column is the same thing turned sideways
        if not any(cell and str(cell).strip() for row in rows for cell in row):
            continue  # a grid of empty cells — decorative, not data
        real.append(table)
    return real


def _render_rows_as_text(rows: list[list[str]]) -> str:
    """
    Render a table's rows as plain text, one line per row.

    Cells are joined with " | " rather than reassembled as prose. A table's
    whole point is that each column is an independent value — a knowledge
    gap, its priority, the proposed action, who is responsible for it — and
    running them together as a sentence is exactly the scrambling this
    exists to avoid. The separator is enough for the extraction prompt to
    tell columns apart without needing the source PDF's own grid lines.
    """
    lines = []
    for row in rows:
        cells = [(cell or "").strip().replace("\n", " ") for cell in row]
        if any(cells):
            lines.append(" | ".join(cells))
    return "[TABLE DETECTED]\n" + "\n".join(lines)


def _render_table_text(table) -> str:
    return _render_rows_as_text(table.extract())


# How tall a genuine wrapped header row can plausibly be, versus two rules
# that bracket an entire small table rather than one row of it. Set well
# clear of both real measurements this was checked against: 32.6 points on
# the document the header/data pattern was built for, 144.1 points on the
# cover-page metadata table that turned out to be bracketed top-to-bottom by
# the same kind of rule and got its own page's prose swept in as "data"
# because of it.
_MAX_HEADER_ROW_HEIGHT = 60.0


def _find_table_region(
    page, min_segments: int = 3
) -> tuple[float, float | None, list[float]] | None:
    """
    Find a table's column layout from its header's segmented rule line, when
    the table itself has no ruling pdfplumber's own table finder can use.

    Traced to a real ISA document (the "summary of knowledge gaps" annex a
    REMP document ends with) that produces exactly the scrambling this file
    exists to fix: "Bathymetry, Collate data and information from geology
    and different sources, including the regional-..." where two columns'
    words interleave. That table has NO vertical divider lines anywhere and
    NO ruling at all between its data rows — only its header row is
    bracketed top and bottom by a horizontal rule, and even that rule is
    drawn as one short filled rectangle PER COLUMN rather than one
    continuous line, with a real gap at every column boundary. This is why
    neither of pdfplumber's own table strategies finds it: "lines" has no
    vertical rule and no ruling below the header to bound rows with; "text"
    has nothing but word spacing to go on and was confirmed, directly
    against this file, to instead mis-slice an unrelated single-column
    banner elsewhere on the same page into spurious columns.

    What the segmented rule DOES still reliably give us is the true column
    x-ranges — the gaps between its segments are exactly where the document's
    own renderer drew the column boundaries. This reads them directly rather
    than re-inferring them from word positions, then reuses them for every
    row below, on the working assumption that a table's columns do not move
    partway down the page.

    Returns (data_top, data_bottom, column_boundaries) for the first
    qualifying pair of bands found — the header sits between them, and the
    data starts right after the second. data_bottom is a third band's own
    top, if a third one exists close enough to plausibly close the table;
    None means nothing bounds the data except the bottom of the page. Returns
    None outright if no such structure is on this page.
    `min_segments` of 3 rules out an ordinary two-segment underline (a title
    rule broken only by, say, a page-number gutter) being mistaken for a
    multi-column table header.

    The gap between the two bands has to be checked, not just their count.
    Traced to a real, active-corruption case: a cover-page metadata block
    (session number, agenda item, date, title) is ALSO bracketed by two
    qualifying segmented rules, at 64.8 and 208.9 — a 144-point gap, because
    those two rules bracket the whole small table, not a header row sitting
    above its own data. Treating band two as "data starts here, continuing
    to the bottom of the page" swept the entire rest of the page — a normal
    single-column paragraph — into six columns, and _merge_wrapped_lines
    then folded most of it into one unreadable row. The real header/data
    pair this function exists for has a small gap: 32.6 points on the
    document that motivated it, one wrapped header row's height. A gap this
    much larger is not a header — it is the table's own closing rule, and
    everything past it is not the table's data at all.
    """
    thin_wide = [r for r in page.rects if (r["bottom"] - r["top"]) < 2 and (r["x1"] - r["x0"]) > 5]
    by_y: dict[float, list[dict]] = {}
    for rect in thin_wide:
        by_y.setdefault(round(rect["top"], 1), []).append(rect)

    bands: list[tuple[float, list[float]]] = []
    for y, segments in sorted(by_y.items()):
        if len(segments) < min_segments:
            continue
        segments.sort(key=lambda r: r["x0"])
        boundaries = [segments[0]["x0"]] + [s["x1"] for s in segments]
        bands.append((y, boundaries))

    if len(bands) < 2:
        return None

    (header_top, header_boundaries), (data_top, _) = bands[0], bands[1]
    if data_top - header_top > _MAX_HEADER_ROW_HEIGHT:
        return None

    # A third band, when one exists, is the closer and safer place to stop
    # than the bottom of the page — found on the very next page of the same
    # document that produced the fix above: four bands, not two, and the
    # third sat only 24.6 points after the second. Everything past it was a
    # section heading and two ordinary paragraphs, swept in as table data
    # for exactly the same reason — nothing was bounding the sweep except
    # "the page ends here". Where no third band exists (the real annex
    # table this function was built for has none), data_bottom stays None
    # and the sweep still runs to the bottom of the page, unchanged.
    data_bottom = bands[2][0] if len(bands) >= 3 else None

    # The outer edges are widened to the page's own edges rather than left at
    # the header's own first/last segment edge, so a data-row word that runs
    # slightly wider than the header text above it — a long agency name, a
    # wrapped line — still lands in the right column instead of being lost
    # off the end of the known range.
    boundaries = [0.0] + header_boundaries[1:-1] + [page.width]
    return data_top, data_bottom, boundaries


def _merge_wrapped_lines(visual_rows: list[list[str]], anchor_column: int = 0) -> list[list[str]]:
    """
    Fold a table's wrapped lines back into logical rows.

    _table_from_column_boundaries buckets one VISUAL LINE of words at a time
    into columns — correct as far as it goes, but a real row is not one
    line, and treating every wrapped line as its own row is what this
    function replaces, not a design this file settled on. Confirmed on the
    real "Summary of knowledge gaps" table: a row whose Knowledge gaps cell
    ("Regional patterns of biodiversity") wrapped to 3 lines sat beside a
    Research priorities cell that wrapped to 10, and treating each visual
    line as its own row left seven lines with nothing in the first column
    and the priorities text trailing off with no gap or action beside it —
    exactly the row-misalignment scrambling this file exists to prevent,
    just produced from the opposite direction of the original bug.

    The rule is not simply "the anchor column (0, by default — the
    leftmost) has content on this line" — a first attempt at that, checked
    against the real table, split "Bathymetry, geology and regional-scale
    mapping" into four separate rows, because that ANCHOR CELL ITSELF wraps
    across four lines and every one of them has content in column 0. What
    actually distinguishes a new row is that the anchor column was BLANK on
    the line before it: a wrapping anchor cell has content there on
    consecutive lines with no gap, while a genuine new row follows however
    many lines it took the PREVIOUS row's longer cells to finish wrapping,
    during which column 0 sat empty. Checked line by line against the real
    table, that transition — blank, then filled — lines up exactly with
    where a new row actually starts, in every case including the one that
    broke the simpler rule.

    This assumes the table names each row in its leftmost column, true of
    the table this exists to fix and of most cross-reference tables, but
    not universal — a table anchored by a different column is a known
    remaining gap. A line with nothing in ANY column (a blank line between
    sections) changes nothing and is dropped.
    """
    if not visual_rows:
        return []

    rows = [list(visual_rows[0])]
    anchor_open = bool(visual_rows[0][anchor_column].strip())
    for line in visual_rows[1:]:
        if not any(cell.strip() for cell in line):
            continue

        anchor_now = bool(line[anchor_column].strip())
        if anchor_now and not anchor_open:
            rows.append(list(line))
        else:
            current = rows[-1]
            for i, cell in enumerate(line):
                if cell.strip():
                    current[i] = f"{current[i]} {cell}".strip()
        anchor_open = anchor_now
    return rows


def _table_from_column_boundaries(
    page, data_top: float, boundaries: list[float], data_bottom: float | None = None
) -> list[list[str]]:
    """
    Bucket every word below a table's header into the header's own columns,
    then fold wrapped lines back into logical rows — see _merge_wrapped_lines.

    data_bottom, when given, stops the sweep there instead of at the bottom
    of the page — see _find_table_region for why an unbounded sweep is not
    safe to assume just because no closer bound was found.
    """
    words = [
        w
        for w in page.extract_words(x_tolerance=_WORD_X_TOLERANCE)
        if w["top"] >= data_top and (data_bottom is None or w["top"] < data_bottom)
    ]
    visual_rows: list[list[str]] = []
    for row in _cluster_rows(words):
        cells = ["" for _ in range(len(boundaries) - 1)]
        for word in sorted(row, key=lambda w: w["x0"]):
            x_mid = (word["x0"] + word["x1"]) / 2
            column = len(cells) - 1  # falls back to the last column if nothing else matches
            for i in range(len(boundaries) - 1):
                if boundaries[i] <= x_mid < boundaries[i + 1]:
                    column = i
                    break
            cells[column] = (cells[column] + " " + word["text"]).strip()
        visual_rows.append(cells)
    return _merge_wrapped_lines(visual_rows)


def _within_any_bbox(obj: dict, bboxes: list[tuple[float, float, float, float]]) -> bool:
    """
    True when an object's centre point falls inside any of the given boxes.

    The standard pdfplumber recipe for excluding a region: a word or other
    object is tested by its centre rather than any edge, since an edge can
    sit exactly on a boundary while the object plainly belongs to one side
    or the other.
    """
    v_mid = (obj["top"] + obj["bottom"]) / 2
    h_mid = (obj["x0"] + obj["x1"]) / 2
    for x0, top, x1, bottom in bboxes:
        if x0 <= h_mid < x1 and top <= v_mid < bottom:
            return True
    return False


def _extract_prose_text(source, page_width: float) -> str:
    """
    The column-aware text extraction, factored out so it can run either on a
    whole page or on a page with its tables filtered out first.
    """
    words = source.extract_words(x_tolerance=_WORD_X_TOLERANCE)
    gap_center = _find_column_gap(words, page_width)
    if gap_center is None:
        return source.extract_text(x_tolerance=_WORD_X_TOLERANCE) or ""

    left_words = [w for w in words if (w["x0"] + w["x1"]) / 2 < gap_center]
    right_words = [w for w in words if (w["x0"] + w["x1"]) / 2 >= gap_center]
    return f"{_words_to_text(left_words)}\n{_words_to_text(right_words)}"


def extract_page_text(page) -> str:
    """
    Extract one page's text, tables and genuine two-column layouts handled
    separately from ordinary prose.

    pdfplumber's own extract_text() reads roughly left-to-right across the
    full page width, which is correct for ordinary text but corrupts two
    structures it cannot tell apart from prose: a real two-column layout
    (handled by _find_column_gap) and a table, where the same left-to-right
    reading interleaves one row's columns together — "Bathymetry, geology
    and regional-scale mapping" next to its own proposed action comes out as
    "Bathymetry, Collate data and information from geology and different
    sources...". Traced to exactly that on a real ISA summary table.

    Two different table structures are checked for, because the real one
    that motivated this turned out to have neither borders nor ruling
    between its rows — see _find_real_tables for a genuinely bordered table,
    and _find_table_region for a header rule broken into per-column segments
    with nothing ruling the rows beneath it. Either way, the detected
    table's own words are excluded from the ordinary text so the same
    content is not also produced a second time, scrambled, by the path
    meant for prose. Geometric cropping by coordinate was tried first for
    the two-column case and rejected: clipping the page at an exact
    x-coordinate can slice through a character whose glyph straddles the
    cut line. The same reasoning applies here, which is why a table is
    excluded by filtering whole objects rather than cropping a region.
    """
    tables = _find_real_tables(page)
    if tables:
        table_bboxes = [t.bbox for t in tables]
        rest_of_page = page.filter(lambda obj: not _within_any_bbox(obj, table_bboxes))
        prose_text = _extract_prose_text(rest_of_page, page.width)
        table_texts = [_render_table_text(t) for t in tables]
        return "\n\n".join([prose_text, *table_texts]).strip()

    region = _find_table_region(page)
    if region is not None:
        data_top, data_bottom, boundaries = region
        # Everything before the table is prose, and — when a data_bottom was
        # found — so is everything after it. Excluding only "before" and
        # assuming the table runs the rest of the page was fine when that
        # assumption held; once it does not, whatever comes after data_bottom
        # would otherwise be inside neither the table nor this "rest of page"
        # text, and would simply be dropped from the output.
        rest_of_page = page.filter(
            lambda obj: obj["top"] < data_top or (data_bottom is not None and obj["top"] >= data_bottom)
        )
        prose_text = _extract_prose_text(rest_of_page, page.width)
        table_text = _render_rows_as_text(
            _table_from_column_boundaries(page, data_top, boundaries, data_bottom)
        )
        return "\n\n".join([prose_text, table_text]).strip()

    return _extract_prose_text(page, page.width)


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
