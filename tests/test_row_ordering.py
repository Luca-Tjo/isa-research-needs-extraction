"""
Offline test for the grid's row order. No network, no API key, no cost.

Luca, directly: "in the table the entries should be put in as it reads so a
verbatim text from page 3 should not be below a verbatim text from page 5".
fetch_rows() previously ordered by row_id DESC -- insertion order, not page
order. Classification runs in batches that are not strictly page-sequential
(confirmed against the real database: document 0058's gap 0013, from page
11, was written in a later batch than gaps 0007-0012 from pages 13-15), so a
later page's rows could easily insert before an earlier page's and then sit
above them in the grid indefinitely.

Run with:  python tests/test_row_ordering.py
"""

import os
import sys
import tempfile
from pathlib import Path

_TEMP_DATA = tempfile.mkdtemp(prefix="isa-test-ordering-")
os.environ["ISA_DATA_DIR"] = _TEMP_DATA

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import db, framework  # noqa: E402

db.init()


def _row(row_id_hint: int, doc_id: str, page: int, run_id: str = "run1") -> dict:
    return {
        "run_id": run_id,
        "gap_id": f"{row_id_hint:04d}",
        "doc_id": doc_id,
        "priority": 1,
        "subcategory": "Biotic",
        "verbatim": f"passage from page {page}, inserted as row hint {row_id_hint}",
        "page_start": page,
        "page_end": page,
    }


def test_rows_come_back_in_page_order_not_insertion_order():
    """
    Inserted deliberately out of page order (page 5 first, then page 3) --
    exactly the shape a real classification batch produces. fetch_rows()
    must still return page 3 before page 5, the opposite of insertion order.
    """
    db.insert_coded_rows(framework.TABLE_RESEARCH_NEEDS, [_row(1, "0099", page=5)])
    db.insert_coded_rows(framework.TABLE_RESEARCH_NEEDS, [_row(2, "0099", page=3)])

    rows = db.fetch_rows(framework.TABLE_RESEARCH_NEEDS, "0099")
    pages = [r["page_start"] for r in rows]
    assert pages == sorted(pages), f"rows are not in page order: {pages}"
    assert rows[0]["page_start"] == 3
    assert rows[1]["page_start"] == 5


def test_rows_on_the_same_page_keep_a_stable_order():
    """Two rows sharing a page (a passage split into more than one category) must not swap order between calls."""
    db.insert_coded_rows(
        framework.TABLE_RESEARCH_NEEDS,
        [_row(10, "0098", page=7), _row(11, "0098", page=7)],
    )
    first_call = [r["gap_id"] for r in db.fetch_rows(framework.TABLE_RESEARCH_NEEDS, "0098")]
    second_call = [r["gap_id"] for r in db.fetch_rows(framework.TABLE_RESEARCH_NEEDS, "0098")]
    assert first_call == second_call


def test_viewing_every_document_at_once_does_not_interleave_them():
    """Document A's pages must not mix with document B's just because their page numbers overlap."""
    db.insert_coded_rows(framework.TABLE_RESEARCH_NEEDS, [_row(20, "0097", page=2)])
    db.insert_coded_rows(framework.TABLE_RESEARCH_NEEDS, [_row(21, "0096", page=1)])
    db.insert_coded_rows(framework.TABLE_RESEARCH_NEEDS, [_row(22, "0097", page=1)])

    rows = db.fetch_rows(framework.TABLE_RESEARCH_NEEDS)
    doc_ids = [r["doc_id"] for r in rows if r["doc_id"] in ("0096", "0097")]
    # every 0096 row must come before every 0097 row (or vice versa) --
    # never interleaved just because a page number happens to repeat
    switches = sum(1 for a, b in zip(doc_ids, doc_ids[1:]) if a != b)
    assert switches <= 1, f"documents were interleaved: {doc_ids}"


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
