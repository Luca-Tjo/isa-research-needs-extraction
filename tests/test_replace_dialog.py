"""
Offline test for the replace-or-add dialog's gate. No network, no API key
actually used, no cost -- /api/upload never calls a provider, it only reads
the PDF and computes a local cost estimate.

Luca ran document 0032 twice with the fixed extraction code and watched it
silently stack a second copy of every row onto the first, with no dialog
ever appearing to ask. Traced to a field-name mismatch: the interface's
showReplaceDialog() in static/app.js gates on
`stagedUpload.document.existing_rows`, and /api/documents/<doc_id> (the
live-typing preview, hit before a file is even attached) does compute and
return that field -- but /api/upload's own response, built on a completely
separate code path once a run actually starts, returned the bare document
record with no such key. `existing_rows` was always undefined once a real
upload completed, `totalExisting` was always 0, and the dialog's own gate
(`if (totalExisting > 0)`) was never true.

Run with:  python tests/test_replace_dialog.py
"""

import io
import os
import sys
import tempfile
from pathlib import Path

# Redirected BEFORE config or app is imported -- config resolves the data
# directory (and app.py's module-level db.init() creates it) at import
# time. Without this, running the test would create real tables against
# the actual production database.
_TEMP_DATA = tempfile.mkdtemp(prefix="isa-test-replace-")
os.environ["ISA_DATA_DIR"] = _TEMP_DATA

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app as flask_app  # noqa: E402
from src import db  # noqa: E402

DOC_ID = "0099"


def _make_minimal_pdf() -> bytes:
    """
    A real, valid, single-page PDF with enough plain text to read as a
    genuine document -- no table involved, this test is about the replace
    dialog, not extraction. Hand-assembled for the same reason as
    tests/test_tables.py: no reportlab dependency just for a test fixture.
    """
    paragraph = " ".join(["This is ordinary filler text for a test document."] * 20)
    content = ("BT /F1 11 Tf 50 750 Td (" + paragraph[:400] + ") Tj ET").encode("latin-1")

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
    return bytes(out)


def _seed_document_with_existing_rows() -> None:
    """A document that already has coded rows from an earlier run — the exact situation that triggers the dialog."""
    db.upsert_document(
        {
            "doc_id": DOC_ID,
            "name": "test-fixture.pdf",
            "full_title": "A Test Fixture Document",
            "isa_code": "",
            "date_published": "2026-01-01",
            "doc_type": "Test",
            "internal_external": "Internal",
            "geographic_area": "",
            "notes": "",
            "confidential": 0,
        }
    )
    db.create_run(
        {
            "run_id": "priorrun0000",
            "doc_id": DOC_ID,
            "status": "done",
            "provider": "gemini",
            "model": "gemini-3.7-flash",
            "lane": "cloud",
        }
    )
    db.insert_coded_rows(
        "research_needs",
        [
            {
                "run_id": "priorrun0000",
                "gap_id": "0001",
                "doc_id": DOC_ID,
                "priority": 1,
                "subcategory": "Biotic",
                "verbatim": "A previously coded passage.",
            }
        ],
    )


def test_upload_reports_existing_rows_so_the_replace_dialog_can_fire():
    _seed_document_with_existing_rows()

    before = db.document_has_rows(DOC_ID)
    assert before["research_needs"] == 1, "fixture setup failed — nothing to detect"

    client = flask_app.app.test_client()
    response = client.post(
        "/api/upload",
        data={
            "doc_id": DOC_ID,
            "provider": "gemini",
            "model": "gemini-3.7-flash",
            "pdf": (io.BytesIO(_make_minimal_pdf()), "test.pdf"),
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 200, response.get_json()
    body = response.get_json()

    # This is the exact bug: 'document' coming back with no 'existing_rows'
    # key at all (or one that is always zero) is indistinguishable, from the
    # interface's point of view, from a document with nothing on it yet --
    # the dialog's own `if (totalExisting > 0)` check silently never fires.
    assert body["document"] is not None, "document_found was true but document was not returned"
    assert "existing_rows" in body["document"], (
        "the /api/upload response must carry existing_rows on the document — "
        "without it, static/app.js can never show the replace-or-add dialog"
    )
    assert body["document"]["existing_rows"]["research_needs"] == 1, (
        f"expected the one seeded row to be reported, got {body['document']['existing_rows']}"
    )

    # Clean up the run this upload staged, so nothing is left waiting on a
    # confirmation that will never come.
    client.post(f"/api/cancel/{body['run_id']}")


def test_upload_of_a_document_with_nothing_yet_reports_zero_not_missing():
    """A document with no prior rows must still carry the key, just at zero — not omit it."""
    db.upsert_document(
        {
            "doc_id": "0098",
            "name": "empty-fixture.pdf",
            "full_title": "A Document With Nothing Coded Yet",
            "isa_code": "",
            "date_published": "2026-01-01",
            "doc_type": "Test",
            "internal_external": "Internal",
            "geographic_area": "",
            "notes": "",
            "confidential": 0,
        }
    )

    client = flask_app.app.test_client()
    response = client.post(
        "/api/upload",
        data={
            "doc_id": "0098",
            "provider": "gemini",
            "model": "gemini-3.7-flash",
            "pdf": (io.BytesIO(_make_minimal_pdf()), "test.pdf"),
        },
        content_type="multipart/form-data",
    )

    body = response.get_json()
    assert body["document"]["existing_rows"] == {"research_needs": 0, "addressing_research_needs": 0, "other_info": 0}
    client.post(f"/api/cancel/{body['run_id']}")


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
