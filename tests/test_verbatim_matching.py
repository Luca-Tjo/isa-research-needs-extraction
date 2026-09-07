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
