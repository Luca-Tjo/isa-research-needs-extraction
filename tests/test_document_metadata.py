"""
Offline test for auto-filling a coded row's document metadata. No network,
no API key, no cost -- this is pure database and Python logic.

Luca: "can you just autofill the title to match the database because it is
annoying with the Xlookup for some reason". Full Title, Source Type,
Internal/External and Date of Source were all left blank in the database on
purpose, for the workbook's own XLOOKUP formulas to fill in after pasting --
but the tool already looked this exact information up from the document
register to build the extraction prompt in the first place, so there was no
real reason to make a pasted row depend on a separate formula resolving
correctly (or existing at all) to be complete.

Run with:  python tests/test_document_metadata.py
"""

import os
import sys
import tempfile
from pathlib import Path

# Redirected BEFORE config or db is imported, for the same reason as the
# other test files: config resolves the data directory at import time.
_TEMP_DATA = tempfile.mkdtemp(prefix="isa-test-metadata-")
os.environ["ISA_DATA_DIR"] = _TEMP_DATA

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import classify, db, framework  # noqa: E402

db.init()

DOC_ID = "0097"


def _seed() -> None:
    db.upsert_document(
        {
            "doc_id": DOC_ID,
            "name": "fixture.pdf",
            "full_title": "A Test Fixture REMP Document",
            "isa_code": "",
            "date_published": "2024-06-15",
            "doc_type": "REMP Document",
            "internal_external": "Internal",
            "geographic_area": "",
            "notes": "",
            "confidential": 0,
        }
    )
    db.create_run(
        {
            "run_id": "metarun00000",
            "doc_id": DOC_ID,
            "status": "done",
            "provider": "gemini",
            "model": "gemini-3.7-flash",
            "lane": "cloud",
        }
    )


def test_a_coded_row_carries_its_document_metadata_without_xlookup():
    _seed()
    rows_by_table = {
        framework.TABLE_RESEARCH_NEEDS: [
            {
                "passage_id": 1,
                "doc_id": DOC_ID,
                "priority": 1,
                "subcategory": "Biotic",
                "specific_need": "Biodiversity",
                "verbatim": "A test passage.",
                "geographic_area": "Unspecified",
                "scale": "",
                "mineral_type": "Unspecified",
                "gap_type": "Explicit",
                "notes": "",
                "page_start": 1,
                "page_end": 1,
                "verbatim_verified": 1,
            }
        ],
        framework.TABLE_ADDRESSING: [],
    }

    classify.store_coded_rows("metarun00000", rows_by_table)

    rows = db.fetch_rows(framework.TABLE_RESEARCH_NEEDS, DOC_ID)
    assert len(rows) == 1, rows
    row = rows[0]
    assert row["full_title"] == "A Test Fixture REMP Document"
    assert row["source_type"] == "REMP Document"
    assert row["internal_external"] == "Internal"
    assert row["date_of_source"] == "2024-06-15"


def test_a_row_for_an_unregistered_document_gets_blanks_not_a_crash():
    """A doc_id with nothing in the register must not blow up store_coded_rows — it simply has nothing to fill in."""
    rows_by_table = {
        framework.TABLE_RESEARCH_NEEDS: [
            {
                "passage_id": 2,
                "doc_id": "9999",
                "priority": None,
                "subcategory": "",
                "specific_need": "",
                "verbatim": "Another test passage.",
                "geographic_area": "Unspecified",
                "scale": "",
                "mineral_type": "Unspecified",
                "gap_type": "Implicit",
                "notes": "",
                "page_start": 1,
                "page_end": 1,
                "verbatim_verified": 1,
            }
        ],
        framework.TABLE_ADDRESSING: [],
    }
    classify.store_coded_rows("metarun00000", rows_by_table)
    rows = db.fetch_rows(framework.TABLE_RESEARCH_NEEDS, "9999")
    assert rows[0]["full_title"] == ""
    assert rows[0]["source_type"] == ""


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
