"""
Offline tests for verify_verbatim's page-marker blind spot. No network, no
API key, no cost.

Checked by hand against document 0007's real unverified rows: 4 of 5 sampled
"verbatim_verified = 0" flags turned out, on inspection, to be entirely
accurate quotes. The cause was chunker.py's own bookkeeping, not the model:
it inserts a literal "[page 34]" between one page's text and the next so the
model can cite where a passage came from, and a real passage that happens to
span exactly that page break then has the marker sitting inside the source
text at the one point its own clean quote does not. Fixed against the real
document: 12 of 19 originally-unverified rows for 0007 now verify correctly.
The other 7 include at least one genuine defect (a stray page-number
footer bleeding into running text at a real page break) that the fix
correctly leaves flagged — this is a false-positive fix, not a laxer check.

Run with:  python tests/test_verbatim_matching.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import validate  # noqa: E402


def test_a_quote_spanning_a_page_marker_verifies():
    """The exact shape of the real bug: a sentence continues right where chunker.py inserted its own marker."""
    source = (
        "[page 12]\nSome introductory text on this page discusses the site in general terms before the "
        "relevant finding. There is a lack of quantitative sampling in the western part of the region,\n\n"
        "[page 13]\nrepresenting a major gap in baseline biodiversity knowledge for that area."
    )
    quote = (
        "There is a lack of quantitative sampling in the western part of the region, representing a "
        "major gap in baseline biodiversity knowledge for that area."
    )
    assert validate.verify_verbatim(quote, source) is True


def test_an_actually_reworded_quote_still_fails():
    """The fix must not become a laxer check generally — a genuine paraphrase is still caught."""
    source = "[page 5]\nThe complex geomorphology of the region makes habitat classification difficult."
    reworded = "Classifying habitats in this region is difficult because the geomorphology is so complex."
    assert validate.verify_verbatim(reworded, source) is False


def test_page_markers_are_stripped_during_normalisation():
    normalised = validate._normalise_for_matching("before [page 34] after")
    assert "page" not in normalised
    assert "34" not in normalised
    assert "before" in normalised and "after" in normalised


def test_a_number_that_is_not_a_page_marker_is_left_alone():
    """Only the exact "[page N]" bracket form chunker.py writes is stripped — an ordinary number in prose is real content."""
    normalised = validate._normalise_for_matching("approximately 34 species were recorded at this site")
    assert "34" in normalised


def _stride_gap_fixture() -> tuple[str, str]:
    """
    Reproduce the shape of two real unverified rows from document 0002: a
    long quote that differs from its source by exactly one character — an
    embedded PDF font mapping a curly apostrophe to a bare replacement
    character (U+FFFD) instead of a real quote mark — sitting at an offset
    that lands almost exactly halfway between two of the coarse sliding
    window's stride points, rather than lining up with one of them.

    Built programmatically, not typed by hand, so the "almost exactly
    halfway" offset is exact rather than approximate — confirmed by probing
    (see the diagnostic script used to find pad=27) that this filler length
    puts the true alignment 17 characters off a stride point whose spacing
    is 35, close to the worst case of step // 2.
    """
    clean_quote = (
        "The consultants will carry out a structured programme of survey work across the licence area, "
        "documenting species distribution, sediment characteristics and water column properties before "
        "reporting findings to the relevant committee for review and further action by the secretariat."
    )
    mangled_index = clean_quote.index("committee")
    mangled_quote = clean_quote[:mangled_index] + "�" + clean_quote[mangled_index + 1 :]

    base_filler = "Introductory material discussing unrelated background context before the passage begins. "
    filler_before = (base_filler * 20)[:227]
    filler_after = " Further unrelated filler text continues afterward." * 6

    source = filler_before + mangled_quote + filler_after
    return clean_quote, source


def test_a_single_mangled_character_far_from_a_stride_point_still_verifies():
    """
    The coarse-only sliding window misses this: at the true alignment the
    quote scores 0.99+, but neither stride point the coarse loop actually
    checks lands closer than ~17 characters away, which drags the ratio to
    ~0.94 on both sides — just under threshold. A local refine around
    whichever coarse offset scored best is what finds the true alignment.
    """
    quote, source = _stride_gap_fixture()
    assert validate.verify_verbatim(quote, source) is True


def test_a_long_paraphrase_still_fails_even_with_the_refine_step():
    """The refine step must not turn into a laxer check on long quotes either — a genuine paraphrase this long still fails."""
    _, source = _stride_gap_fixture()
    paraphrase = (
        "Survey work covering species distribution, sediment properties and water column characteristics "
        "across the licence area will be carried out by the consultants, who will then report their "
        "findings so the appropriate committee can review them and the secretariat can act."
    )
    assert validate.verify_verbatim(paraphrase, source) is False


def main() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    failures = []
    for test in tests:
        try:
            test()
        except Exception as exc:
            failures.append((test.__name__, exc))
            print(f"FAIL  {test.__name__}\n        {type(exc).__name__}: {exc}")
        else:
            print(f"ok    {test.__name__}")

    print(f"\n{len(tests) - len(failures)} passed, {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
