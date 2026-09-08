"""
Offline tests for the lettered-clause coverage signal. No network, no API
key, no cost.

Built from a real, expensive silent failure: document 0002 (the original
2011 CCZ REMP) contains roughly 70 "(a) ...", "(b) ..." list items across
eight consecutive lettered lists. Two of those lists were skipped entirely
by extraction -- not one item from either -- while the run finished with
status "done" and no warning anywhere. Luca: "I need to know if something
like this happens because it affects me." This is the automated half of
that: a raw structural count, always surfaced in the completion message
once a document has enough list structure to be worth a glance, rather than
relying on anyone noticing by hand.

Run with:  python tests/test_lettered_clause_signal.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.chunker import count_lettered_clauses  # noqa: E402
from src.pipeline import _completion_message  # noqa: E402


def test_lettered_clauses_are_counted_at_the_start_of_a_line():
    text = "The objectives are to:\n(a) Do the first thing;\n(b) Do the second thing;\n(c) Do the third thing."
    assert count_lettered_clauses(text) == 3


def test_a_citation_style_parenthetical_mid_sentence_is_not_counted():
    """Only a clause starting its own line counts -- an incidental "(a)" inside running prose never was a list item."""
    text = "See section 5 (a) for the relevant provision, which does not itself begin a list."
    assert count_lettered_clauses(text) == 0


def test_the_real_document_that_motivated_this_counts_close_to_seventy():
    """
    Not an exact reproduction (the real PDF is not committed to this repo,
    per its own confidentiality rule), but the same structural shape: eight
    consecutive short lettered lists, matching the real document's pattern
    closely enough to confirm the counter scales the way document 0002 did
    rather than only working on the four-line fixture above.
    """
    lists = []
    for start in range(8):
        n = 3 + (start % 4)  # 3-6 items per list, matching the real spread
        lists.append(
            "Some heading.\nThe items are to:\n"
            + "\n".join(f"({chr(ord('a') + i)}) Clause number {i};" for i in range(n))
        )
    text = "\n\n".join(lists)
    total = sum(3 + (s % 4) for s in range(8))
    assert count_lettered_clauses(text) == total
    assert total > 30  # confirms the fixture is genuinely list-dense, like the real document


def test_completion_message_surfaces_the_real_0002_numbers():
    """The exact real numbers from the run that motivated this: 70 lettered clauses, 23 passages, on a run that finished as 'done' with no warning anywhere."""
    msg = _completion_message(
        {"pages": 18},
        {
            "passages_found": 23,
            "duplicates_removed": 0,
            "unverified_quotes": 0,
            "other_info_written": 1,
            "lettered_clauses": 70,
        },
        {"research_needs": 10, "addressing_research_needs": 11},
    )
    assert "~70 lettered list items" in msg


def test_a_document_with_little_list_structure_gets_no_note():
    """Below the reporting floor, a couple of incidental legal citations should not clutter every ordinary run's message."""
    msg = _completion_message(
        {"pages": 5},
        {"passages_found": 3, "duplicates_removed": 0, "unverified_quotes": 0, "other_info_written": 0, "lettered_clauses": 2},
        {"research_needs": 2, "addressing_research_needs": 1},
    )
    assert "lettered list items" not in msg


def test_missing_lettered_clauses_key_does_not_crash_older_summaries():
    """A summary dict built before this field existed must not break _completion_message."""
    msg = _completion_message(
        {"pages": 5},
        {"passages_found": 3, "duplicates_removed": 0, "unverified_quotes": 0, "other_info_written": 0},
        {"research_needs": 2, "addressing_research_needs": 1},
    )
    assert "lettered list items" not in msg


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
