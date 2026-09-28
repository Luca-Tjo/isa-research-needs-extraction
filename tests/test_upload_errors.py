"""
Offline tests for /api/upload's error responses. No network, no API key, no
cost -- /api/upload never calls a provider on this path.

Luca hit this for real with document 0070, a 272 MB EIS -- comfortably over
the app's old 100 MB cap. Werkzeug rejects an over-limit request before it
ever reaches api_upload, and by default renders its own HTML error page, not
JSON. The frontend's fetch(...).then(r => r.json()) then breaks on that page
with "Unexpected token '<', "<!doctype "... is not valid JSON" -- the real
413 was never seen, just a parser crash one step removed from it. The same
blind spot applies to any uncaught exception inside an /api/ route: Werkzeug
renders its own HTML 500 page unless something intercepts it first.

Run with:  python tests/test_upload_errors.py
"""

import io
import os
import sys
import tempfile
from pathlib import Path

_TEMP_DATA = tempfile.mkdtemp(prefix="isa-test-upload-errors-")
os.environ["ISA_DATA_DIR"] = _TEMP_DATA

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app as flask_app  # noqa: E402
from src import pdf_extract  # noqa: E402


def _make_minimal_pdf() -> bytes:
    """A real, valid, single-page PDF — same hand-assembled fixture as tests/test_replace_dialog.py."""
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


def test_an_oversized_upload_gets_json_not_an_html_error_page():
    """
    The exact shape of the real bug. MAX_CONTENT_LENGTH is dropped to a few
    bytes for this test only (restored after) so a small fixture PDF is
    enough to trigger it — no need to actually push hundreds of megabytes
    through a test.
    """
    client = flask_app.app.test_client()
    original_limit = flask_app.app.config["MAX_CONTENT_LENGTH"]
    flask_app.app.config["MAX_CONTENT_LENGTH"] = 100  # smaller than the fixture PDF
    try:
        response = client.post(
            "/api/upload",
            data={
                "doc_id": "0070",
                "provider": "gemini",
                "model": "gemini-3.7-flash",
                "pdf": (io.BytesIO(_make_minimal_pdf()), "test.pdf"),
            },
            content_type="multipart/form-data",
        )
    finally:
        flask_app.app.config["MAX_CONTENT_LENGTH"] = original_limit

    assert response.status_code == 413
    assert response.content_type.startswith("application/json"), (
        f"expected JSON, got {response.content_type} — the frontend's r.json() will crash on this"
    )
    body = response.get_json()
    assert "error" in body and "MB" in body["error"]


def test_an_unhandled_exception_in_an_api_route_also_gets_json():
    """
    Same failure shape, different trigger: any uncaught exception inside an
    /api/ route — not just the ones api_upload already catches by hand
    (PdfReadError, unknown provider, etc.) — must still come back as JSON,
    not Werkzeug's default HTML 500 page.
    """
    client = flask_app.app.test_client()
    flask_app.app.testing = False  # testing=True would let the exception propagate past the error handler
    original = pdf_extract.extract_pages
    pdf_extract.extract_pages = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("simulated crash"))
    try:
        response = client.post(
            "/api/upload",
            data={
                "doc_id": "0070",
                "provider": "gemini",
                "model": "gemini-3.7-flash",
                "pdf": (io.BytesIO(_make_minimal_pdf()), "test.pdf"),
            },
            content_type="multipart/form-data",
        )
    finally:
        pdf_extract.extract_pages = original

    assert response.status_code == 500
    assert response.content_type.startswith("application/json"), (
        f"expected JSON, got {response.content_type} — the frontend's r.json() will crash on this"
    )
    assert "error" in response.get_json()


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
