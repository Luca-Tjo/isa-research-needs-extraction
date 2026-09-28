"""
Offline tests for table extraction and the coding-prompt changes it and
Luca's row-by-row feedback on document 0032 led to. No network, no API key,
no cost.

The table-scrambling case is the one that matters most here. A real ISA
summary table -- "Bathymetry, geology and regional-scale mapping" next to
its own proposed action -- came out as "Bathymetry, Collate data and
information from geology and different sources..." with two columns
interleaved word by word. Traced to a document whose table has no ruling
between its data rows at all: only its header row is bracketed by a rule,
and even that rule is drawn as one short filled rectangle per column rather
than one continuous line. Neither of pdfplumber's own table strategies
finds a table like that -- confirmed directly against the real file before
this was written, not assumed.

Building a synthetic PDF with real ruling lines is done by hand rather than
with reportlab (not a project dependency, and not worth adding just for
this): PDF is a plain text-based format, and a minimal valid file with a
content stream, one page, and its own xref table is not much code.

Run with:  python tests/test_tables.py
"""

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pdfplumber  # noqa: E402

from src import framework, pdf_extract  # noqa: E402
from src import prompts  # noqa: E402


# --------------------------------------------------------------------------
# A minimal, real PDF with an actual ruled table -- hand-assembled so no new
# dependency is needed just to generate a test fixture.
# --------------------------------------------------------------------------

def _make_ruled_table_pdf(path: Path) -> None:
    content = b"""
BT /F1 11 Tf 50 760 Td (Ordinary paragraph text above the table, ) Tj
0 -14 Td (which should extract as plain prose exactly as before.) Tj
ET
q 1 w
50 700 m 500 700 l S
50 670 m 500 670 l S
50 640 m 500 640 l S
50 700 m 50 640 l S
275 700 m 275 640 l S
500 700 m 500 640 l S
Q
BT /F1 10 Tf
60 683 Td (Knowledge gap) Tj
215 0 Td (Proposed action) Tj
-215 -30 Td (Bathymetry mapping of the ridge) Tj
215 0 Td (Collate multibeam data from contractors) Tj
ET
BT /F1 11 Tf 50 600 Td (Ordinary paragraph text below the table.) Tj ET
"""
    objs = []
    objs.append((1, b"<< /Type /Catalog /Pages 2 0 R >>"))
    objs.append((2, b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>"))
    objs.append((3, b"<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 4 0 R >> >> "
                     b"/MediaBox [0 0 612 792] /Contents 5 0 R >>"))
    objs.append((4, b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"))
    objs.append((5, b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream"))

    out = bytearray(b"%PDF-1.4\n")
    offsets = {}
    for num, body in objs:
        offsets[num] = len(out)
        out += f"{num} 0 obj\n".encode() + body + b"\nendobj\n"

    xref_start = len(out)
    n = len(objs) + 1
    out += f"xref\n0 {n}\n".encode() + b"0000000000 65535 f \n"
    for num in range(1, n):
        out += f"{offsets[num]:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {n} /Root 1 0 R >>\nstartxref\n{xref_start}\n%%EOF".encode()

    path.write_bytes(bytes(out))


def _make_unruled_table_pdf(path: Path) -> None:
    """
    A table with NO vertical dividers at all, and a header rule broken into
    one segment per column -- the exact structure that defeated pdfplumber's
    own table finder on the real document this fix was traced to.
    """
    # Each rule is drawn as one filled rectangle PER COLUMN (re/f), with a
    # real gap between them at every column boundary -- not as continuous
    # stroked lines. That is the exact real-document detail this test
    # exists to reproduce: pdfplumber classifies filled rects and stroked
    # lines as different object types (page.rects vs page.lines), and only
    # the rect form is what the real table this was traced to actually
    # uses.
    content = b"""
50 700 150 0.8 re f
220 700 180 0.8 re f
420 700 80 0.8 re f
BT /F1 10 Tf
60 685 Td (Knowledge gaps) Tj
160 0 Td (Actions needed) Tj
170 0 Td (Lead organ) Tj
ET
50 670 150 0.8 re f
220 670 180 0.8 re f
420 670 80 0.8 re f
BT /F1 10 Tf
60 650 Td (Bathymetry mapping) Tj
160 0 Td (Collate multibeam surveys) Tj
170 0 Td (Secretariat) Tj
ET
"""
    objs = [
        (1, b"<< /Type /Catalog /Pages 2 0 R >>"),
        (2, b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>"),
        (3, b"<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 4 0 R >> >> "
            b"/MediaBox [0 0 612 792] /Contents 5 0 R >>"),
        (4, b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"),
        (5, b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream"),
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = {}
    for num, body in objs:
        offsets[num] = len(out)
        out += f"{num} 0 obj\n".encode() + body + b"\nendobj\n"
    xref_start = len(out)
    n = len(objs) + 1
    out += f"xref\n0 {n}\n".encode() + b"0000000000 65535 f \n"
    for num in range(1, n):
        out += f"{offsets[num]:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {n} /Root 1 0 R >>\nstartxref\n{xref_start}\n%%EOF".encode()
    path.write_bytes(bytes(out))


def _write_minimal_pdf(path: Path, content: bytes) -> None:
    """The same hand-assembled single-page PDF shell every fixture in this file needs, factored out."""
    objs = [
        (1, b"<< /Type /Catalog /Pages 2 0 R >>"),
        (2, b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>"),
        (3, b"<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 4 0 R >> >> "
            b"/MediaBox [0 0 612 792] /Contents 5 0 R >>"),
        (4, b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"),
        (5, b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream"),
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = {}
    for num, body in objs:
        offsets[num] = len(out)
        out += f"{num} 0 obj\n".encode() + body + b"\nendobj\n"
    xref_start = len(out)
    n = len(objs) + 1
    out += f"xref\n0 {n}\n".encode() + b"0000000000 65535 f \n"
    for num in range(1, n):
        out += f"{offsets[num]:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {n} /Root 1 0 R >>\nstartxref\n{xref_start}\n%%EOF".encode()
    path.write_bytes(bytes(out))


def _make_bracketed_metadata_block_pdf(path: Path) -> None:
    """
    The exact shape of the real corruption on document 0001: two qualifying
    3-segment rules with a 100-point gap between them (real document: 144
    points) bracketing a small metadata block, followed immediately by an
    ordinary paragraph. Before the fix, _find_table_region treated the
    second rule as "data starts here, runs to the bottom of the page" and
    swept the whole paragraph into a six-column table with it.
    """
    content = b"""
50 700 100 0.8 re f
170 700 100 0.8 re f
290 700 100 0.8 re f
BT /F1 10 Tf 60 685 Td (Some short metadata phrase here) Tj ET
50 600 100 0.8 re f
170 600 100 0.8 re f
290 600 100 0.8 re f
BT /F1 11 Tf 50 580 Td (This ordinary paragraph must survive completely intact and unscrambled.) Tj ET
"""
    _write_minimal_pdf(path, content)


def _make_bounded_small_table_then_prose_pdf(path: Path) -> None:
    """
    The exact shape of the real corruption on document 0001's very next
    page: THREE qualifying rules, not two. The first pair (a 30-point gap)
    is a genuine header/data boundary; the third rule, another 30 points
    further down, closes the table. Before data_bottom existed,
    _find_table_region only ever looked at the first two rules and swept
    everything after the second one -- including the paragraph after the
    third rule -- into the table.
    """
    content = b"""
50 700 100 0.8 re f
170 700 100 0.8 re f
290 700 100 0.8 re f
BT /F1 10 Tf 60 685 Td (Header label) Tj 120 0 Td (Header value) Tj ET
50 670 100 0.8 re f
170 670 100 0.8 re f
290 670 100 0.8 re f
BT /F1 10 Tf 60 655 Td (Row one label) Tj 120 0 Td (Row one value) Tj ET
50 640 100 0.8 re f
170 640 100 0.8 re f
290 640 100 0.8 re f
BT /F1 11 Tf 50 615 Td (This second ordinary paragraph must also survive completely intact.) Tj ET
"""
    _write_minimal_pdf(path, content)


_TMPDIR = Path(tempfile.mkdtemp(prefix="isa-test-tables-"))


def test_a_ruled_table_is_read_as_columns_not_scrambled():
    pdf_path = _TMPDIR / "ruled.pdf"
    _make_ruled_table_pdf(pdf_path)
    with pdfplumber.open(str(pdf_path)) as pdf:
        text = pdf_extract.extract_page_text(pdf.pages[0])

    assert "Knowledge gap | Proposed action" in text
    assert "Bathymetry mapping of the ridge | Collate multibeam data from contractors" in text
    assert "Ordinary paragraph text above the table" in text
    assert "Ordinary paragraph text below the table" in text

    prose_only = text.split("[TABLE DETECTED]")[0]
    assert "Knowledge gap" not in prose_only, "table content leaked into the surrounding prose"
    assert "Bathymetry" not in prose_only, "table content leaked into the surrounding prose"


def test_a_table_with_no_vertical_dividers_still_separates_columns():
    """
    The case that actually motivated this: no vertical rules anywhere, and
    the header's own horizontal rule is broken into per-column segments
    rather than drawn as one line. pdfplumber's find_tables() cannot see
    this structure at all -- confirmed directly, this fix does not depend
    on that call succeeding.
    """
    pdf_path = _TMPDIR / "unruled.pdf"
    _make_unruled_table_pdf(pdf_path)
    with pdfplumber.open(str(pdf_path)) as pdf:
        page = pdf.pages[0]
        assert not pdf_extract._find_real_tables(page), (
            "this fixture should NOT be findable via pdfplumber's own ruled-table path -- "
            "if it is, the fixture no longer represents the case this test exists for"
        )
        text = pdf_extract.extract_page_text(page)

    assert "Bathymetry mapping | Collate multibeam surveys | Secretariat" in text, text


def test_a_multi_line_anchor_cell_is_not_split_into_several_rows():
    """
    The bug in the fix itself, found from a real run rather than in review.

    _merge_wrapped_lines shipped first with a simpler rule -- "the anchor
    column has content on this line" -- checked only against cells that fit
    on one line. The first real multi-page run produced this instead:
    "Regional | Practical first steps... | Establish how... | Legal and |
    Secretariat | Long-term," followed by "patterns of | focus on basic..."
    and "biodiversity | and on a compilation..." as three SEPARATE rows,
    because the anchor cell itself -- "Regional patterns of biodiversity" --
    wraps across three lines, and every one of them has content in column 0.

    Shaped directly on that real failure: an anchor cell that wraps across
    several lines, sitting next to a neighbour that wraps across even more.
    """
    visual_rows = [
        ["Regional", "Practical first steps at this scale may", "Establish how such data", "Legal and", "Secretariat", "Long-term,"],
        ["patterns of", "focus on basic ecological matrices", "already in the DeepData", "Technical", "", "continuous"],
        ["biodiversity", "and on a compilation of available", "database could be used.", "Commission", "", "efforts"],
        ["", "regional data on taxa linked to", "", "", "", ""],
        ["", "spatial, temporal variables.", "", "", "", ""],
        ["", "", "", "", "", ""],  # a fully blank line between rows -- must be dropped, not counted
        ["Oceanography", "Elucidate deep-water circulation", "Continue to establish.", "Secretariat", "", "Long-term,"],
    ]

    rows = pdf_extract._merge_wrapped_lines(visual_rows)

    assert len(rows) == 2, f"expected 2 logical rows, got {len(rows)}: {rows}"
    assert rows[0][0] == "Regional patterns of biodiversity"
    assert rows[0][1] == (
        "Practical first steps at this scale may focus on basic ecological matrices "
        "and on a compilation of available regional data on taxa linked to "
        "spatial, temporal variables."
    )
    assert rows[0][3] == "Legal and Technical Commission"
    assert rows[1][0] == "Oceanography"


def test_a_new_row_is_told_apart_from_the_anchors_own_wrap_by_the_blank_line_before_it():
    """
    The actual rule, isolated: a new row is signalled by column 0 going from
    BLANK on the previous line to filled on this one -- not merely by being
    filled. Two lines with identical content in column 0 must be told apart
    purely by what came immediately before them.
    """
    # Column 0 filled on every line, no blank ever separates them -- one
    # single-column cell wrapping across three lines, never a new row.
    all_wrapping = [["Alpha", ""], ["Beta", ""], ["Gamma", ""]]
    assert len(pdf_extract._merge_wrapped_lines(all_wrapping)) == 1

    # The same three lines, but with a blank-column-0 line inserted before
    # the third -- that blank is what makes "Gamma" a genuine new row.
    with_gap = [["Alpha", "x"], ["", "y"], ["Gamma", "z"]]
    rows = pdf_extract._merge_wrapped_lines(with_gap)
    assert len(rows) == 2
    assert rows[0] == ["Alpha", "x y"]
    assert rows[1] == ["Gamma", "z"]


def test_merge_wrapped_lines_on_an_empty_table_returns_nothing():
    assert pdf_extract._merge_wrapped_lines([]) == []


def test_an_ordinary_single_column_page_is_unaffected():
    """No table structure anywhere -- must fall straight through to plain prose."""
    pdf_path = _TMPDIR / "plain.pdf"
    content = b"BT /F1 11 Tf 50 700 Td (Just an ordinary paragraph of text.) Tj ET"
    objs = [
        (1, b"<< /Type /Catalog /Pages 2 0 R >>"),
        (2, b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>"),
        (3, b"<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 4 0 R >> >> "
            b"/MediaBox [0 0 612 792] /Contents 5 0 R >>"),
        (4, b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"),
        (5, b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream"),
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = {}
    for num, body in objs:
        offsets[num] = len(out)
        out += f"{num} 0 obj\n".encode() + body + b"\nendobj\n"
    xref_start = len(out)
    n = len(objs) + 1
    out += f"xref\n0 {n}\n".encode() + b"0000000000 65535 f \n"
    for num in range(1, n):
        out += f"{offsets[num]:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {n} /Root 1 0 R >>\nstartxref\n{xref_start}\n%%EOF".encode()
    pdf_path.write_bytes(bytes(out))

    with pdfplumber.open(str(pdf_path)) as pdf:
        page = pdf.pages[0]
        assert pdf_extract._find_real_tables(page) == []
        assert pdf_extract._find_table_region(page) is None
        text = pdf_extract.extract_page_text(page)
    assert "Just an ordinary paragraph of text." in text


def test_two_bands_bracketing_a_whole_small_table_are_not_read_as_a_header():
    """
    The real, active-corruption bug: document 0001's cover-page metadata
    block (session number, agenda item, date, title) was ALSO bracketed by
    two qualifying segmented rules, 144 points apart -- not a header row
    above unbounded data, but a small table's own opening and closing rule.
    Treating the second rule as "data starts here, runs to the bottom of the
    page" swept an entire ordinary paragraph into six columns and mangled it
    into one unreadable row. This fixture reproduces the same shape (a
    100-point gap) at a fraction of the scale.
    """
    pdf_path = _TMPDIR / "meta_block.pdf"
    _make_bracketed_metadata_block_pdf(pdf_path)
    with pdfplumber.open(str(pdf_path)) as pdf:
        page = pdf.pages[0]
        assert pdf_extract._find_table_region(page) is None, (
            "a 100-point gap between two bands must not be read as one header row"
        )
        text = pdf_extract.extract_page_text(page)

    assert "This ordinary paragraph must survive completely intact and unscrambled." in text
    assert "[TABLE DETECTED]" not in text


def test_a_third_band_bounds_the_table_instead_of_the_page_bottom():
    """
    The same document's very next page: FOUR real bands, not two -- and
    _find_table_region only ever looked at the first two, sweeping a section
    heading and two ordinary paragraphs into the table because nothing
    stopped it before the bottom of the page. A third band, when one exists
    close enough to plausibly close the table, is now used as that bound.
    """
    pdf_path = _TMPDIR / "bounded.pdf"
    _make_bounded_small_table_then_prose_pdf(pdf_path)
    with pdfplumber.open(str(pdf_path)) as pdf:
        page = pdf.pages[0]
        region = pdf_extract._find_table_region(page)
        assert region is not None
        _, data_bottom, _ = region
        assert data_bottom is not None, "a close third band should have been used to bound the table"
        text = pdf_extract.extract_page_text(page)

    assert "Row one label | Row one value" in text
    assert "This second ordinary paragraph must also survive completely intact." in text


def test_within_any_bbox_uses_the_objects_centre():
    obj_inside = {"top": 10, "bottom": 20, "x0": 10, "x1": 20}
    obj_outside = {"top": 100, "bottom": 110, "x0": 100, "x1": 110}
    boxes = [(0, 0, 30, 30)]
    assert pdf_extract._within_any_bbox(obj_inside, boxes) is True
    assert pdf_extract._within_any_bbox(obj_outside, boxes) is False


def test_a_degenerate_ruled_box_is_not_mistaken_for_a_table():
    """A single-row or single-column ruled region is a callout, not a table."""

    class FakeTable:
        def __init__(self, rows):
            self._rows = rows

        def extract(self):
            return self._rows

    class FakePage:
        def find_tables(self, table_settings=None):
            return [
                FakeTable([["one row only"]]),
                FakeTable([["a"], ["b"], ["c"]]),  # one column, several rows
                FakeTable([["", ""], ["", ""]]),  # a grid of nothing
                FakeTable([["real", "table"], ["with", "content"]]),
            ]

    real = pdf_extract._find_real_tables(FakePage())
    assert len(real) == 1
    assert real[0].extract() == [["real", "table"], ["with", "content"]]


# --------------------------------------------------------------------------
# _find_column_gap and the word-splitting tolerance it depends on.
#
# Both bugs here were found on the same two real documents (0019 and 0054),
# reading as fused, word-salad text -- e.g. "...which lacks distinctly
# visible Thedeepseaiscurrentlyb..." -- with 0054 alone flagging 60 of 60
# extracted quotes as unverified because of it. Neither is a guess: every
# coordinate and tolerance value below was measured against those real
# pages before being written into a fixture. See pdf_extract.py's
# _find_column_gap and _WORD_X_TOLERANCE for the full account.
# --------------------------------------------------------------------------


def _make_two_column_pdf(path: Path) -> None:
    """
    Two parallel columns whose lines sit at the same height on every row --
    the shape that broke the first version of _find_column_gap. That
    version required many rows to sit purely on one side of the gutter,
    which real two-column typesetting never satisfies: matching line
    heights put a left-column line and a right-column line on the same row
    almost throughout, exactly as built here.
    """
    left_lines = [
        "The left column reads as one continuous",
        "block of ordinary paragraph text running",
        "down this side of the page in full sentences",
        "describing the same kind of content a real",
        "two column journal article would carry here",
        "before the paragraph finally comes to an end",
    ]
    right_lines = [
        "The right column is a completely separate",
        "block of text describing something else",
        "entirely so that a reader can tell instantly",
        "whether the two blocks were kept apart or",
        "merged together word by word by mistake",
        "which is exactly the defect this guards against",
    ]
    parts = [b"BT /F1 11 Tf\n"]
    y = 700
    for l, r in zip(left_lines, right_lines):
        parts.append(f"1 0 0 1 50 {y} Tm ({l}) Tj\n".encode())
        parts.append(f"1 0 0 1 330 {y} Tm ({r}) Tj\n".encode())
        y -= 16
    parts.append(b"ET")
    _write_minimal_pdf(path, b"".join(parts))


def test_two_aligned_columns_are_read_left_then_right_not_interleaved():
    pdf_path = _TMPDIR / "twocol.pdf"
    _make_two_column_pdf(pdf_path)

    with pdfplumber.open(pdf_path) as pdf:
        page = pdf.pages[0]
        gap = pdf_extract._find_column_gap(page.extract_words(), page.width)
        assert gap is not None, "a real, aligned two-column page must not be read as single-column"

        text = pdf_extract.extract_page_text(page)
        # Every left-column line before every right-column line -- not
        # word-by-word interleaved, which is what a missed gutter produces.
        assert text.index("before the paragraph finally comes to an end") < text.index(
            "The right column is a completely separate"
        )
        assert "instantly whether" not in text  # would only appear if rows got fused mid-sentence


def test_a_single_centred_heading_is_not_mistaken_for_two_columns():
    """A page-wide title naturally has words before and after its midpoint -- that alone must not look like a gutter."""
    content = b"BT /F1 14 Tf 1 0 0 1 150 750 Tm (A Perfectly Ordinary Single Column Document Title Here) Tj ET"
    pdf_path = _TMPDIR / "heading.pdf"
    _write_minimal_pdf(pdf_path, content)

    with pdfplumber.open(pdf_path) as pdf:
        page = pdf.pages[0]
        gap = pdf_extract._find_column_gap(page.extract_words(), page.width)
        assert gap is None


def _make_narrow_gap_words_pdf(path: Path) -> None:
    """
    Two real, separate words placed 2.4pt apart -- the exact gap measured
    between words in document 0054's body text (e.g. "hinders" and "even"
    in "...hinders even the most simplistic..."). pdfplumber's default
    word-splitting tolerance missed every gap this size in that document,
    fusing hundreds of word pairs into single tokens like
    "hinderseventhemostsimplistic...".
    """
    _write_minimal_pdf(path, b"BT /F1 11 Tf 1 0 0 1 50 700 Tm (hinders) Tj ET")
    with pdfplumber.open(path) as pdf:
        x1 = pdf.pages[0].extract_words()[0]["x1"]
    content = (
        f"BT /F1 11 Tf 1 0 0 1 50 700 Tm (hinders) Tj 1 0 0 1 {x1 + 2.4} 700 Tm (even) Tj ET"
    ).encode()
    _write_minimal_pdf(path, content)


def test_a_narrow_real_word_gap_is_not_fused_into_one_token():
    pdf_path = _TMPDIR / "gapword.pdf"
    _make_narrow_gap_words_pdf(pdf_path)

    with pdfplumber.open(pdf_path) as pdf:
        page = pdf.pages[0]
        # The bug, reproduced: pdfplumber's own default tolerance fuses this
        # real gap into one word. Documented here so a future pdfplumber
        # upgrade that changes the default cannot silently invalidate the
        # premise of the fix below without this failing first.
        assert page.extract_words()[0]["text"] == "hinderseven"

        text = pdf_extract.extract_page_text(page)
    assert text == "hinders even"


# --------------------------------------------------------------------------
# The framework and prompt changes from Luca's row-by-row feedback
# --------------------------------------------------------------------------

def test_thresholds_boundary_rule_keeps_the_real_subcategory_available():
    """
    Retiring "code everything mentioning a threshold as Thresholds" must not
    mean retiring the label itself -- a passage genuinely about establishing
    thresholds (Gap 28 in the feedback) still needs somewhere to go.
    """
    assert "Environmental thresholds and limits" in framework.all_subcategories(8)
    assert "threshold" in framework.BOUNDARY_RULES.lower()
    # The worked distinction from the feedback: a passing mention is
    # reassigned to its real topic; the passage's own true subject is not.
    assert "Cumulative impacts" in framework.BOUNDARY_RULES


def test_extraction_prompt_no_longer_pushes_towards_the_shortest_quote():
    """
    Luca's second round of feedback on 0032: real gap statements were being
    quoted as an isolated fragment, naming neither the site nor the subject,
    because the prompt's own "a shorter exact quote is always better" line
    was read as a general instruction to trim rather than as the narrower
    exactness-over-length tradeoff it was meant to be.
    """
    assert "always better than a longer approximate one" not in prompts.EXTRACTION_SYSTEM, (
        "the old unqualified preference for shorter quotes is exactly what caused the "
        "context-stripping Luca reported — it must not still be telling the model this"
    )
    assert "stand on its own" in prompts.EXTRACTION_SYSTEM.lower()
    assert "extend the quote" in prompts.EXTRACTION_SYSTEM.lower()


def test_extraction_prompt_treats_the_research_need_as_the_passage_boundary():
    """The old rule split at every sentence; a gap's own lead-in context must not be a separate passage."""
    assert "per distinct research need" in prompts.EXTRACTION_SYSTEM.lower()
    assert "not per sentence" in prompts.EXTRACTION_SYSTEM.lower()


def test_need_statement_cannot_be_used_to_dodge_the_verbatim_context_rule():
    """
    Luca ran 0032 again after the first context fix and reported real
    progress, but the context landed in Notes rather than in the verbatim
    quote itself. The reason: need_statement's own schema description
    invited exactly that ("say what the need actually is") without ever
    being told that doing so instead of extending verbatim just moves the
    same shortfall one field over, since need_statement is what stage 3's
    Notes column is built from.
    """
    normalized = " ".join(prompts.EXTRACTION_SYSTEM.lower().split())
    assert "need_statement" in prompts.EXTRACTION_SYSTEM
    assert "one field over" in normalized

    need_statement_field = prompts.EXTRACTION_SCHEMA["properties"]["passages"]["items"]["properties"]["need_statement"]
    assert "not a substitute for verbatim context" in need_statement_field["description"].lower()


def test_notes_are_told_never_to_cite_an_internal_passage_id():
    """
    Luca's real question on Gap 6: "What does 'passage 27' mean here?" —
    passage_id is shown to the model only so its answer can be matched back
    to the right row; nothing had told it that number means nothing to a
    person reading Notes afterwards, and it started citing it anyway.
    """
    system = prompts.build_classification_system()
    assert "passage_id" in system
    assert "never" in system.lower() and "cite" in system.lower()


def test_thresholds_vs_criteria_are_told_apart():
    """
    Luca's real correction on Gap 20: coding a passage about the criteria
    for evaluating a site's precautionary status as Environmental thresholds
    and limits was "a bit of a stretch" — criteria for classifying something
    is not the same as a numeric threshold, even though the document itself
    sometimes calls both "criteria".
    """
    assert "not the same thing" in framework.BOUNDARY_RULES.lower()
    assert "numeric limit" in framework.BOUNDARY_RULES.lower()


def test_p1_vs_p2_boundary_rule_exists():
    """
    The real comparison against Luca's 129 hand-coded rows for document 0007
    found 18 priority disagreements between matched passages -- 14 of them
    (78%) the same P1-vs-P2 confusion, in both directions, with no boundary
    rule for this pair ever having existed. Grounded directly in the
    framework's own real subcategories: P1's Species taxonomy is not knowing
    what exists; P2's Morphological Taxonomic / Genetic and eDNA methods is
    the identification technique itself being inadequate.
    """
    rules = " ".join(framework.BOUNDARY_RULES.lower().split())
    assert "p1 vs p2" in rules
    assert "species taxonomy" in rules
    assert "genetic and edna methods" in rules
    # The actual decision rule, not just the pair being mentioned.
    assert "safer default" in rules


def test_extraction_never_sees_the_priority_framework():
    """
    Luca's real concern, stated directly: extraction must find gaps in
    general before any coding judgment narrows what gets found, or whatever
    is easiest to classify quietly becomes the definition of what a gap is.
    This is the architectural half of that -- confirmed, not assumed:
    _framework_block() (the P1-P8 definitions) is only ever included in
    build_classification_system, never in EXTRACTION_SYSTEM. The model doing
    extraction has no access to the coding scheme at all.
    """
    for priority_name in ("Advancing scientific knowledge", "Standardizing and innovating"):
        assert priority_name not in prompts.EXTRACTION_SYSTEM
    # A more general check that nothing framework-shaped leaked in.
    system_source = prompts.build_extraction_prompt.__globals__["EXTRACTION_SYSTEM"]
    assert "PRIORITY 1" not in system_source and "PRIORITY 8" not in system_source


def test_extraction_leads_with_gaps_in_general_not_with_research():
    """
    The narrower, real remainder of the same concern: even with the
    framework genuinely absent, the prompt's own opening WORDING led with
    "deep-seabed mining research" as the first idea the model reads --
    priming a scientific reading of "gap" before any of the later,
    institution-specific examples ever arrive. The opening now leads with
    "gap" in the fully general sense instead.
    """
    normalized = " ".join(prompts.EXTRACTION_SYSTEM.lower().split())
    assert normalized.startswith("you are reading international seabed authority documents and pulling out passages describing a gap")
    assert "not a synonym for" in normalized


def test_the_schema_field_description_matches_the_broadened_heading_prose():
    """
    key_heading's own JSON schema description -- sent to the model as part
    of the response schema, not only read as prose -- still said "knowledge
    gaps or data gaps" after the prose section above it was already
    broadened. A second, easy-to-miss copy of the exact same bias; the
    schema is a real, separate place a narrow definition can hide.
    """
    desc = prompts.EXTRACTION_SCHEMA["properties"]["passages"]["items"]["properties"]["key_heading"]["description"].lower()
    assert "capacity gaps" in desc and "regulatory gaps" in desc


def test_heading_signals_are_not_limited_to_scientific_phrasing():
    """
    "Documents use 'knowledge gap' and 'data gap' freely" named only
    scientific-flavoured heading language, with nothing telling the model
    that a "Recommendations" or "Capacity gaps" heading in a governance
    document signals the same kind of worth-finding section.
    """
    normalized = " ".join(prompts.EXTRACTION_SYSTEM.lower().split())
    assert "capacity gaps" in normalized
    assert "not only the two scientific-sounding phrases" in normalized


def test_institutional_and_regulatory_gaps_are_not_filtered_out_as_non_scientific():
    """
    Checked against document 0009's real 17 hand-coded rows: 7 were never
    extracted in any form, and every one was about institutional or
    regulatory-body design (a specialized regulator, delegating authority to
    a regional body, an underused capacity-building fund, regional
    cooperation). The old research_needs definition was worded entirely in
    scientific/data terms even though the framework it feeds has real
    priorities (P6, P7, P8) for exactly this content -- the extraction
    filter was narrower than the framework it feeds. The specific phrase
    this first carried moved into the opening paragraph on a later tightening
    pass (see test_extraction_leads_with_gaps_in_general_not_with_research)
    -- this checks the destination definition itself still names all three,
    not just that the point is made somewhere.
    """
    system = " ".join(prompts.EXTRACTION_SYSTEM.lower().split())
    assert "p6" in system and "p7" in system and "p8" in system
    assert "a recommendation implies a need" in system
    assert "capacity, regulatory, socioeconomic, financial, or cooperation gap" in system


def test_a_paragraphs_own_proposal_is_not_dropped_after_its_need_statement():
    """
    A real truncation found on the same document: two quotes -- Luca's and
    the tool's -- started identically, word for word, but the tool's stopped
    three sentences in while Luca's continued into a specific proposed
    solution (a "dual EIA system" with regional outsourcing) that the tool's
    quote never captured anywhere, in any table. Not a boundary
    misclassification -- the content was simply gone.
    """
    system = " ".join(prompts.EXTRACTION_SYSTEM.lower().split())
    assert "do not stop partway through a paragraph" in system
    assert "silently dropping the proposal" in system


def test_lettered_subclause_lists_get_the_same_exhaustive_treatment():
    """
    Checked against document 0002, the original 2011 CCZ REMP: sections 37
    and 38 -- both lettered "(a) ...; (b) ...; (c) ..." lists -- were read
    well, but the very next two structurally identical lists (sections 39
    and 40) were skipped entirely, and a sixth-item list (41) caught only
    one of six. 15 of roughly 29 concrete lettered items across the document
    were never extracted in any form. Different from the named-item-list
    rule above: this document's lists have no repeated name at the start of
    each item, just a letter, embedded in one introductory sentence -- the
    single most common way UN/ISA documents present multi-part content, and
    a pattern the earlier rule did not explicitly cover.
    """
    normalized = " ".join(prompts.EXTRACTION_SYSTEM.lower().split())
    assert "a lettered list" in normalized
    assert "(a) ...; (b) ...; (c) ...;" in prompts.EXTRACTION_SYSTEM
    assert "independent of how many came before it" in normalized


def test_named_item_lists_are_told_to_extract_as_several_needs():
    """
    Even Claude — which found far more of Luca's 129 rows than Gemini did —
    still missed passages structured as "Taxon A: ...", "Taxon B: ...", each
    under one shared heading, treating the list as one point rather than N
    candidate needs. Confirmed against the real document: this structure
    repeats often enough (Microbes / Metazoan meiofauna / Foraminifera /
    Sediment macrofauna, each its own paragraph) that it is worth a rule of
    its own rather than relying on the general passage-boundary rule to
    cover it. Broadened on the bias-tightening pass to name the institutional
    equivalent explicitly (country-by-country, working-group-by-working-group)
    rather than leave it to a generic "or the equivalent" clause a model
    reading for scientific content by default could pass over.
    """
    system = " ".join(prompts.EXTRACTION_SYSTEM.lower().split())
    assert "taxon a" in system and "taxon b" in system
    assert "country a" in system and "working group 3" in system
    assert "one per item" in system


def test_classification_prompt_tells_the_model_which_table_a_passage_targets():
    """
    Needed for the "name the responsible body" rule to only apply where it
    makes sense -- an Addressing Research Needs passage, not a bare need.
    """
    passages = [
        {"passage_id": 1, "table_target": framework.TABLE_RESEARCH_NEEDS, "verbatim": "a need"},
        {"passage_id": 2, "table_target": framework.TABLE_ADDRESSING, "verbatim": "an action"},
    ]
    text = prompts.build_classification_prompt(passages)
    assert "This passage is: a research need" in text
    assert "This passage is: addressing a research need" in text


def test_other_info_synthesis_prompt_includes_the_document_and_its_passages():
    document = {"full_title": "Test REMP Document", "doc_type": "REMP Document"}
    passages = [
        {"verbatim": "A definition worth keeping.", "need_statement": "An adopted criterion."},
    ]
    prompt = prompts.build_other_info_synthesis_prompt(document, passages)
    assert "Test REMP Document" in prompt
    assert "A definition worth keeping." in prompt
    assert "1 passage(s)" in prompt


def test_null_priority_instruction_covers_low_confidence_not_only_no_fit():
    system = prompts.build_classification_system([])
    assert "not genuinely confident" in system or "not confident" in system


# --------------------------------------------------------------------------

def main() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    failures = []
    for test in tests:
        try:
            test()
        except Exception as exc:
            failures.append((test.__name__, exc))
            print("FAIL  %s\n        %s: %s" % (test.__name__, type(exc).__name__, exc))
        else:
            print("ok    %s" % test.__name__)

    print("\n%d passed, %d failed" % (len(tests) - len(failures), len(failures)))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
