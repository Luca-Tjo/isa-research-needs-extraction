"""
The Flask app — routes only. Every route is a thin wrapper: it reads the
request, calls into src/, and returns JSON or a rendered page. None of the
actual PDF-reading, extraction, classification or cost logic lives here.

Run with:  python app.py
Then open: http://localhost:5000
"""

import logging
import mimetypes
import uuid

from flask import Flask, jsonify, render_template, request

import config
from src import cost, db, examples, framework, pdf_extract
from src import chunker as chunker_mod
from src import pipeline, prompts
from src.jobs import runner
from src.providers import check_configured

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger(__name__)

app = Flask(__name__)

# 100 MB was a guess ("generous for a scanned 300-page PDF") that real
# documents in the mapping corpus disproved outright: at least 9 exceed it,
# up to document 0070's 272 MB EIS. 400 MB clears the largest real file
# (285,640,294 bytes) with real headroom rather than exactly grazing it.
app.config["MAX_CONTENT_LENGTH"] = 400 * 1024 * 1024

db.init()
runner.set_handler(pipeline.process_run)
runner.start()


@app.errorhandler(413)
def _too_large(_exc):
    """
    Without this, a request over MAX_CONTENT_LENGTH never reaches api_upload
    at all — Werkzeug rejects it and renders its own HTML error page. Every
    other error in this file returns JSON on purpose (see api_upload's own
    comment on that), but this one path bypassed that because it isn't
    raised from inside a route; the frontend's fetch(...).then(r => r.json())
    then tried to parse that HTML page and failed with a confusing
    "Unexpected token '<'" — the real 413 was never seen. Found from
    document 0070 (a 272 MB EIS) hitting the old 100 MB cap.
    """
    limit_mb = round(app.config["MAX_CONTENT_LENGTH"] / (1024 * 1024))
    return jsonify({"error": f"That PDF is larger than the {limit_mb} MB limit."}), 413


@app.errorhandler(500)
def _server_error(exc):
    """
    Same reasoning as the 413 handler just above: an /api/ route that raises
    an uncaught exception otherwise falls through to Werkzeug's own HTML
    error page, and the frontend's r.json() breaks on it exactly the same
    way — a real server error reported back as "Unexpected token '<'"
    instead of whatever actually went wrong. Scoped to /api/ only; the two
    plain HTML pages (index, and Flask's own 404) should still get an HTML
    error page if they ever hit one.
    """
    if request.path.startswith("/api/"):
        log.exception("Unhandled error on %s", request.path)
        return jsonify({"error": "Something went wrong handling that request."}), 500
    raise exc


# --------------------------------------------------------------------------
# Pages
# --------------------------------------------------------------------------


@app.route("/")
def index():
    return render_template("index.html")


# --------------------------------------------------------------------------
# Providers and the document register
# --------------------------------------------------------------------------


@app.route("/api/providers")
def api_providers():
    """
    Every provider, whether it is currently usable, and its models — for the
    dropdown and for greying out an option that has no key or isn't running.
    """
    result = []
    for key, spec in config.PROVIDERS.items():
        ok, message = check_configured(key)
        result.append(
            {
                "key": key,
                "label": spec["label"],
                "local": spec["local"],
                "ready": ok,
                "message": message,
                "default_model": spec["default_model"],
                "models": [
                    {
                        "id": model_id,
                        "label": model["label"],
                        "free": model["input_cost"] == 0.0,
                    }
                    for model_id, model in spec["models"].items()
                ],
            }
        )
    return jsonify(result)


@app.route("/api/documents/<doc_id>")
def api_document(doc_id):
    """Look up one document, for filling in the upload form as soon as an ID is typed."""
    record = db.get_document(doc_id)
    if record is None:
        return jsonify({"found": False, "doc_id": db.normalise_doc_id(doc_id)})
    existing = db.document_has_rows(record["doc_id"])
    return jsonify({"found": True, **record, "existing_rows": existing})


@app.route("/api/documents")
def api_documents():
    return jsonify(db.list_documents())


# --------------------------------------------------------------------------
# Upload -> estimate -> confirm
# --------------------------------------------------------------------------


@app.route("/api/upload", methods=["POST"])
def api_upload():
    """
    Stage 1 of the two-step upload: save the file, read it, and return a cost
    estimate. Nothing is queued for processing yet — see /api/confirm. This
    is what makes the brief's rule real: no paid call fires without an
    explicit click, and the click needs a real number to click on.
    """
    upload = request.files.get("pdf")
    if upload is None or upload.filename == "":
        return jsonify({"error": "No PDF was attached."}), 400
    if mimetypes.guess_type(upload.filename)[0] != "application/pdf" and not upload.filename.lower().endswith(".pdf"):
        return jsonify({"error": "That does not look like a PDF."}), 400

    doc_id = db.normalise_doc_id(request.form.get("doc_id", "").strip())
    provider_key = request.form.get("provider", config.DEFAULT_PROVIDER)
    user_context = request.form.get("context", "").strip()

    # Checked before touching config.PROVIDERS[provider_key] anywhere else in
    # this function — that lookup itself raises on an unknown key, which
    # previously meant this exact check ran one line too late to catch it.
    if provider_key not in config.PROVIDERS:
        return jsonify({"error": f"Unknown provider: {provider_key}"}), 400

    model_id = request.form.get("model") or config.PROVIDERS[provider_key]["default_model"]
    if model_id not in config.PROVIDERS[provider_key]["models"]:
        # The one error a provider/model mismatch in the interface should
        # produce — not a raw 500. Found from a real case: the Model dropdown
        # was left showing an earlier provider's model after switching the
        # LLM dropdown back, and this is what a document submitted with that
        # stale pairing used to hit instead.
        return jsonify(
            {
                "error": (
                    f"'{model_id}' is not a model {config.PROVIDERS[provider_key]['label']} offers. "
                    "Reselect the model and try again."
                )
            }
        ), 400

    document = db.get_document(doc_id)
    confidential = bool(document and document.get("confidential"))
    if confidential and provider_key not in config.CONFIDENTIAL_PROVIDERS:
        return jsonify(
            {
                "error": (
                    f"Document {doc_id} is marked confidential and cannot be sent to "
                    f"{config.PROVIDERS[provider_key]['label']}. Choose a local provider."
                )
            }
        ), 400

    ready, message = check_configured(provider_key)
    if not ready:
        return jsonify({"error": message}), 400

    run_id = uuid.uuid4().hex[:12]
    dest = pipeline.upload_path(run_id)
    upload.save(dest)

    try:
        pages = pdf_extract.extract_pages(dest, use_ocr=False)  # OCR happens for real during the run, not the estimate
    except pdf_extract.PdfReadError as exc:
        dest.unlink(missing_ok=True)
        return jsonify({"error": str(exc)}), 400

    page_summary = pdf_extract.summarise(pages)
    provider_spec = config.PROVIDERS[provider_key]
    model_spec = provider_spec["models"][model_id]
    system_tokens = chunker_mod.estimate_tokens(prompts.EXTRACTION_SYSTEM)
    chunks, shrink_note = chunker_mod.shrink_to_fit(
        pages, system_tokens, model_spec, provider_spec["chunk_pages"], provider_spec["chunk_overlap"]
    )

    estimate = cost.exact_estimate_from_chunks(provider_key, model_id, chunks, examples.load_examples())

    db.create_run(
        {
            "run_id": run_id,
            "doc_id": doc_id,
            "pdf_name": upload.filename,
            "provider": provider_key,
            "model": model_id,
            "lane": "local" if provider_spec["local"] else "cloud",
            "status": "staged",
            "stage": "Waiting for confirmation",
            "pages": page_summary["pages"],
            "chunks_total": len(chunks),
            "user_context": user_context,
            "message": shrink_note,
        }
    )

    # The replace-or-add dialog in the interface gates on
    # document.existing_rows, exactly like the live-typing preview at
    # /api/documents/<doc_id> already does — that endpoint is a different
    # code path, hit before a file is even attached, and its own
    # existing_rows never reaches this response. Missing here, this key was
    # always undefined once an upload actually completed, so the dialog's
    # own "more than zero existing rows" check was always false and a
    # second run of the same document silently stacked its rows onto the
    # first's without ever offering the choice — confirmed against two real
    # runs of 0032 that both did exactly this.
    existing_rows = db.document_has_rows(doc_id)
    document_with_rows = {**document, "existing_rows": existing_rows} if document else None

    return jsonify(
        {
            "run_id": run_id,
            "doc_id": doc_id,
            "document_found": document is not None,
            "document": document_with_rows,
            "confidential": confidential,
            "pages": page_summary["pages"],
            "empty_pages": page_summary["empty_pages"],
            "chunk_count": len(chunks),
            "shrink_note": shrink_note,
            "estimate": {
                "provider": estimate.provider,
                "model": estimate.model,
                "total_cost": round(estimate.total_cost, 4),
                "is_free": estimate.is_free,
                "description": estimate.describe(),
            },
        }
    )


@app.route("/api/confirm/<run_id>", methods=["POST"])
def api_confirm(run_id):
    """The explicit click that actually starts processing — the only place a paid call can begin."""
    run = db.get_run(run_id)
    if run is None:
        return jsonify({"error": "Unknown run."}), 404
    if run["status"] != "staged":
        return jsonify({"error": f"This run is already {run['status']}, not waiting for confirmation."}), 400

    db.update_run(run_id, status="queued", stage="Queued")
    runner.submit(run_id, run["lane"])
    return jsonify({"ok": True})


@app.route("/api/cancel/<run_id>", methods=["POST"])
def api_cancel(run_id):
    """Discard a staged (not yet confirmed) upload without processing it."""
    run = db.get_run(run_id)
    if run is None:
        return jsonify({"error": "Unknown run."}), 404
    if run["status"] not in ("staged", "failed"):
        return jsonify({"error": f"Cannot cancel a run that is already {run['status']}."}), 400

    pipeline.upload_path(run_id).unlink(missing_ok=True)
    db.update_run(run_id, status="cancelled")
    return jsonify({"ok": True})


@app.route("/api/replace/<doc_id>", methods=["POST"])
def api_replace(doc_id):
    """Delete a document's existing rows before a re-upload, when the user chose to replace them."""
    db.delete_document_rows(doc_id)
    return jsonify({"ok": True})


# --------------------------------------------------------------------------
# Run status — polled by the two-lane status bar
# --------------------------------------------------------------------------


@app.route("/api/runs")
def api_runs():
    return jsonify({"active": db.active_runs(), "recent": db.recent_runs(15)})


@app.route("/api/runs/<run_id>")
def api_run(run_id):
    run = db.get_run(run_id)
    if run is None:
        return jsonify({"error": "Unknown run."}), 404
    return jsonify(run)


@app.route("/api/spend")
def api_spend():
    """
    What this tool has spent so far, per provider, in real dollars.

    Not a live balance from Google or Anthropic — neither exposes that
    through their API at all, only through their own billing consoles.
    This is a running total of what THIS TOOL has actually spent, computed
    from the token counts each provider's own response reported, updated
    live as runs progress rather than only once they finish.
    """
    spend = db.total_spend_by_provider()
    result = []
    for key, spec in config.PROVIDERS.items():
        row = spend.get(key, {})
        result.append(
            {
                "provider": key,
                "label": spec["label"],
                "local": spec["local"],
                "total_cost": round(row.get("total_cost", 0.0), 4),
                "run_count": row.get("run_count", 0),
            }
        )
    return jsonify(result)


# --------------------------------------------------------------------------
# The grid
# --------------------------------------------------------------------------


@app.route("/api/rows/<table>")
def api_rows(table):
    if table not in ("research_needs", "addressing_research_needs", "other_info"):
        return jsonify({"error": f"Unknown table: {table}"}), 404
    doc_id = request.args.get("doc_id") or None
    rows = db.fetch_rows(table, doc_id)

    if table != "other_info":
        for row in rows:
            _enrich_priority(row)

    return jsonify(rows)


def _enrich_priority(row: dict) -> None:
    """
    Add the two forms of MSR Strategic Priority a coded row needs on screen.

    The database stores the plain integer 1-8. The grid shows the readable
    sentence (priority_label) but must COPY the underscored Excel token
    (priority_token), because that token is what the workbook's Subcategory
    dropdown resolves against — see docs/READ_ME_updated.md section 3. Doing
    this conversion once here, in Python, means the frontend never needs its
    own copy of the token table to drift out of sync with framework.py.
    """
    priority = row.get("priority")
    row["priority_label"] = framework.readable_name(priority) if priority else ""
    row["priority_token"] = framework.token_for_priority(priority)


if __name__ == "__main__":
    # debug=False in normal use: the reloader would spawn a second process,
    # which would start its own copy of the two-lane job runner and quietly
    # double-run every job. Template auto-reload is turned on separately
    # below so an edited page still shows up without a restart, without
    # bringing the reloader's process-duplication risk along with it.
    app.jinja_env.auto_reload = True
    app.config["TEMPLATES_AUTO_RELOAD"] = True
    # threaded=True: without it, Werkzeug's dev server handles one HTTP
    # request at a time. Stage 1 reads a PDF synchronously inside
    # /api/upload -- a 200-page document takes tens of seconds -- and
    # without this, every other tab's status polling would sit queued
    # behind that single request the whole time, multiple tabs or not.
    # Safe to turn on: db.py's WAL mode and write lock, and the job
    # runner's own background threads, were already built for concurrent
    # access, not single-threaded request handling.
    app.run(host="127.0.0.1", port=5000, debug=False, threaded=True)
