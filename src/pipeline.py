"""
Orchestration across the three stages, for one run.

app.py creates a run row in the database, then hands the run_id to
src.jobs.runner, which calls process_run() here on the appropriate lane's
worker thread. Nothing above this file needs to know how PDF reading,
extraction and classification actually work — it only needs a run_id and a
provider already chosen, and everything else happens here in order:
read the PDF, find the passages, code them against the framework.

process_run() itself does not need a blanket try/except — src.jobs already
catches whatever escapes and marks the run failed. What matters here is
catching the SPECIFIC failures worth a clear message (a PDF that will not
open, a provider that rejects the API key) close to where they happen, so
the run's error field says something a person can act on rather than a bare
stack trace.
"""

import logging
from datetime import datetime, timezone
from pathlib import Path

import config
from src import chunker, classify, cost, db, examples, extract, pdf_extract, prompts
from src.providers import get_provider
from src.providers.base import ProviderError

log = logging.getLogger(__name__)

# Generous ceilings, not tight budgets — a reply that gets cut off mid-object
# is worse than a slightly larger request. See config.py for where the
# provider's own max_output is enforced separately.
STAGE2_MAX_TOKENS = 4000
STAGE3_MAX_TOKENS = 4000

# How many chunks the cloud lane sends at once. The local lane always uses 1
# — see the note in extract.run_extraction for why more would not help.
CLOUD_CHUNK_CONCURRENCY = config.CLOUD_MAX_CONCURRENCY


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def upload_path(run_id: str) -> Path:
    """
    Where an uploaded PDF actually lives on disk, for one run.

    The runs table's own `pdf_name` column holds the ORIGINAL filename for
    display in the interface — not a path, and not safe to open directly,
    since two documents can share a filename and a user-supplied name should
    never be trusted as a filesystem path. app.py's upload handler must save
    the incoming file to exactly this path — config.UPLOAD_DIR/{run_id}.pdf —
    for process_run() to find it here.
    """
    return config.UPLOAD_DIR / f"{run_id}.pdf"


def _fail(run_id: str, message: str) -> None:
    log.warning("Run %s failed: %s", run_id, message)
    db.update_run(run_id, status="failed", error=message, finished_at=_now())


def process_run(run_id: str) -> None:
    """
    Run stages 1 through 3 for one document, updating its status as it goes.

    This is the function src.jobs.runner calls on a worker thread. A run
    already carries everything it needs — doc_id, provider, model, lane,
    the uploaded PDF's path, and any free-text context — because app.py
    wrote all of it into the runs table before handing off to the job queue.
    """
    run = db.get_run(run_id)
    if run is None:
        log.error("process_run called with an unknown run_id: %s", run_id)
        return

    document = db.get_document(run["doc_id"]) or {"doc_id": run["doc_id"], "confidential": 0}
    provider_key = run["provider"]
    model_id = run["model"]
    confidential = bool(document.get("confidential"))

    try:
        provider = get_provider(provider_key, model_id, confidential=confidential)
    except ProviderError as exc:
        _fail(run_id, str(exc))
        return

    provider_spec = config.PROVIDERS[provider_key]
    model_spec = provider_spec["models"][model_id]

    # --- Stage 1: read and chunk -------------------------------------------
    db.update_run(run_id, status="reading", stage="Reading the PDF")
    try:
        pages = pdf_extract.extract_pages(upload_path(run_id), use_ocr=True)
    except pdf_extract.PdfReadError as exc:
        _fail(run_id, str(exc))
        return

    page_summary = pdf_extract.summarise(pages)
    db.update_run(run_id, pages=page_summary["pages"])

    system_tokens_stage2 = chunker.estimate_tokens(prompts.EXTRACTION_SYSTEM)
    chunks, shrink_note = chunker.shrink_to_fit(
        pages,
        system_tokens_stage2,
        model_spec,
        provider_spec["chunk_pages"],
        provider_spec["chunk_overlap"],
    )
    if not chunks:
        _fail(
            run_id,
            "No readable text came out of this document. If it is a scan, "
            "install Tesseract (see docs/SETUP.md) and try again.",
        )
        return

    db.update_run(run_id, chunks_total=len(chunks), message=shrink_note)

    # --- Running spend, accumulated across both stages ------------------------
    # Real dollars, computed from what the provider's own response actually
    # reported using each call — never an estimate. Written to the run
    # record after every chunk and every batch, which is what lets the
    # spend panel in the interface update live while a run is still going,
    # not only once it finishes. Ollama's cost is always zero, so this runs
    # unconditionally rather than branching on provider.
    usage_totals = {"input_tokens": 0, "output_tokens": 0, "cached_tokens": 0}

    def record_usage(usage_or_result) -> None:
        if usage_or_result is None or isinstance(usage_or_result, Exception):
            return  # a failed chunk or batch reported nothing billable
        if isinstance(usage_or_result, dict):
            input_tokens = usage_or_result.get("input_tokens", 0)
            output_tokens = usage_or_result.get("output_tokens", 0)
            cached_tokens = usage_or_result.get("cached_tokens", 0)
        else:
            input_tokens = usage_or_result.input_tokens
            output_tokens = usage_or_result.output_tokens
            cached_tokens = usage_or_result.cached_tokens

        usage_totals["input_tokens"] += input_tokens
        usage_totals["output_tokens"] += output_tokens
        usage_totals["cached_tokens"] += cached_tokens

        estimate = cost.actual_cost_from_usage(
            provider_key,
            model_id,
            usage_totals["input_tokens"],
            usage_totals["output_tokens"],
            usage_totals["cached_tokens"],
        )
        db.update_run(
            run_id,
            input_tokens=usage_totals["input_tokens"],
            output_tokens=usage_totals["output_tokens"],
            cached_tokens=usage_totals["cached_tokens"],
            actual_cost=round(estimate.total_cost, 6),
        )

    # --- Stage 2: extract passages ------------------------------------------
    db.update_run(run_id, status="extracting", stage="Finding research needs")

    def on_chunk_done(done: int, total: int, found_so_far: int, result) -> None:
        record_usage(result)
        db.update_run(
            run_id,
            chunks_done=done,
            passages_found=found_so_far,
            stage=f"Finding research needs — chunk {done} of {total}",
        )

    concurrency = CLOUD_CHUNK_CONCURRENCY if run.get("lane") == "cloud" else 1
    try:
        extraction_summary = extract.run_extraction(
            provider,
            chunks,
            document,
            run.get("user_context") or "",
            run_id,
            max_tokens=STAGE2_MAX_TOKENS,
            max_workers=concurrency,
            on_chunk_done=on_chunk_done,
        )
    except ProviderError as exc:
        _fail(run_id, f"Reading stopped partway through: {exc}")
        return

    db.update_run(run_id, passages_found=extraction_summary["passages_found"])

    # --- Stage 3: classify against the framework -----------------------------
    db.update_run(run_id, status="classifying", stage="Coding against the framework")
    example_list = examples.load_examples()

    def on_batch_done(done: int, total: int, totals: dict, usage: dict) -> None:
        record_usage(usage)
        written = sum(totals.values())
        db.update_run(
            run_id,
            rows_written=written,
            stage=f"Coding against the framework — passage {done} of {total}",
        )

    try:
        classification_totals = classify.run_classification(
            provider,
            run_id,
            examples=example_list,
            max_tokens=STAGE3_MAX_TOKENS,
            on_batch_done=on_batch_done,
        )
    except ProviderError as exc:
        # Extraction already succeeded and is safely stored — this is
        # exactly the case the split pipeline exists for. The run is marked
        # failed so it is not mistaken for a clean finish, but nothing found
        # in stage 2 is lost, and tools/reclassify.py can pick up from here.
        db.update_run(
            run_id,
            status="failed",
            error=f"Classification stopped partway through: {exc}. "
            f"{extraction_summary['passages_found']} passages were found and saved; "
            f"re-run classification alone once the problem is fixed.",
            finished_at=_now(),
        )
        return

    rows_written = sum(classification_totals.values())
    db.update_run(
        run_id,
        status="done",
        stage="Done",
        rows_written=rows_written,
        finished_at=_now(),
        message=_completion_message(page_summary, extraction_summary, classification_totals),
    )


def _completion_message(page_summary: dict, extraction_summary: dict, classification_totals: dict) -> str:
    """The short summary shown once a run finishes."""
    parts = [
        f"{page_summary['pages']} pages read",
        f"{extraction_summary['passages_found']} passages found",
    ]
    if extraction_summary["duplicates_removed"]:
        parts.append(f"{extraction_summary['duplicates_removed']} overlap duplicates removed")
    if extraction_summary["unverified_quotes"]:
        parts.append(f"{extraction_summary['unverified_quotes']} quotes flagged for review")
    parts.append(
        f"{classification_totals.get('research_needs', 0)} research needs, "
        f"{classification_totals.get('addressing_research_needs', 0)} addressing rows"
    )
    if extraction_summary["other_info_written"]:
        parts.append(f"{extraction_summary['other_info_written']} other info rows")
    return "; ".join(parts)
