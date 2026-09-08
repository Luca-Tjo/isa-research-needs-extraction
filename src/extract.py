"""
Stage 2 — turning document chunks into stored passages.

Runs one call per chunk (see chunker.py for how a document is split into
chunks), checks every quoted passage against the chunk's own text before
anything is kept, then — once every chunk in a run is in — collapses the
near-duplicates that chunk overlap produces.

Passages are written to the database as soon as each chunk comes back, not
held in memory until the document is finished. A long document is many
chunks; a crash or a lost connection on chunk 25 of 30 should not cost the
24 chunks already read.
"""

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed

import config
from src import db, dedupe, framework, prompts, validate
from src.chunker import Chunk, count_lettered_clauses
from src.providers.base import Provider, ProviderError

log = logging.getLogger(__name__)


def extract_from_chunk(
    provider: Provider,
    chunk: Chunk,
    document: dict,
    user_context: str,
    max_tokens: int,
) -> tuple[list[dict], object]:
    """
    Run stage 2 on one chunk.

    Returns the passage records found, ready for the database, and the raw
    provider result — the caller uses the latter for token and cost
    accounting. An empty list is a correct answer, not a failure: a chunk
    that is all reference lists and figure captions should produce nothing.
    """
    prompt = prompts.build_extraction_prompt(chunk, document, user_context)
    result = provider.complete(
        system=prompts.EXTRACTION_SYSTEM,
        user=prompt,
        schema=prompts.EXTRACTION_SCHEMA,
        max_tokens=max_tokens,
    )

    raw = result.parsed.get("passages", []) if isinstance(result.parsed, dict) else []
    records: list[dict] = []

    for item in raw:
        verbatim = (item.get("verbatim") or "").strip()
        if not verbatim:
            continue  # nothing to check or store

        verified = validate.verify_verbatim(verbatim, chunk.text)
        flags: list[str] = []
        if not verified:
            # Kept, not dropped — a suspect quote is still useful once flagged,
            # and dropping it would be exactly the silent narrowing this check
            # exists to prevent.
            flags.append("VERBATIM UNVERIFIED")

        scope_concern = (item.get("scope_concern") or "").strip()
        if scope_concern:
            flags.append(f"Possible scope concern: {scope_concern}")

        table = item.get("table") or framework.TABLE_RESEARCH_NEEDS
        if table not in (
            framework.TABLE_RESEARCH_NEEDS,
            framework.TABLE_ADDRESSING,
            framework.TABLE_OTHER_INFO,
        ):
            flags.append(f"Unrecognised destination from model: {table}")
            table = framework.TABLE_RESEARCH_NEEDS

        records.append(
            {
                "doc_id": document["doc_id"],
                "table_target": table,
                "verbatim": verbatim,
                "page": item.get("page") or chunk.start_page,
                "chunk_index": chunk.index,
                "gap_type": item.get("gap_type") or "",
                "need_statement": (item.get("need_statement") or "").strip(),
                "key_heading": (item.get("key_heading") or "").strip(),
                "scope_flag": scope_concern,
                "flags": flags,
                "verbatim_verified": 1 if verified else 0,
                "classified": 0,
            }
        )

    return records, result


def dedupe_run(run_id: str) -> int:
    """
    Collapse chunk-overlap duplicates, once every chunk in a run is stored.

    Compared within the whole run rather than within one chunk on purpose:
    the two copies of a passage caught in the overlap between chunk 3 and
    chunk 4 live in two different chunks' results and can never both appear
    in a single chunk's own output. Grouped by destination table first, so a
    passage is only ever compared against others sent to the same place.
    """
    all_passages = db.passages_for_run(run_id)
    by_table: dict[str, list[dict]] = {}
    for passage in all_passages:
        by_table.setdefault(passage["table_target"], []).append(passage)

    to_delete: list[int] = []
    for group in by_table.values():
        kept_ids = {p["passage_id"] for p in dedupe.dedupe_passages(group)}
        to_delete.extend(p["passage_id"] for p in group if p["passage_id"] not in kept_ids)

    if to_delete:
        db.delete_passages(to_delete)
    return len(to_delete)


NO_OTHER_INFO_FLAGGED = (
    "Nothing was flagged as reference material or notable content while reading this document."
)


def finalise_other_info(provider: Provider, run_id: str, document: dict, max_tokens: int) -> tuple[int, object]:
    """
    Write this document's one Other Info row — a synthesis, not a transcript.

    Passages flagged during stage 2 as worth keeping but not a research need
    skip framework coding (they have nothing to code), same as before. What
    changed is what happens to them: rather than each becoming its own row,
    every flagged passage for this document across every run is handed to one
    small model call that writes a few sentences on what actually matters —
    a notable table's existence, an adopted definition, context for the
    evidence base. A scattering of loose paragraphs is not what a researcher
    wants to find months later; a synthesis is.

    Every flagged passage across the DOCUMENT is used, not just this run's —
    an "add alongside" re-run should not silently drop the first run's
    material from the summary just because a second run happened to be the
    one that finalised it.

    Returns (1, usage) when a real synthesis call was made, or (1, None) for
    the cheap default written when nothing was flagged at all — no call
    needed to say there was nothing to say. Marked classified all the same,
    so db.passages_to_classify never has to filter them out itself.
    """
    run = db.get_run(run_id) or {}
    all_passages = [
        p
        for p in db.passages_for_document(document["doc_id"])
        if p["table_target"] == framework.TABLE_OTHER_INFO
    ]
    this_run_ids = [p["passage_id"] for p in all_passages if p["run_id"] == run_id and not p["classified"]]

    if not all_passages:
        db.upsert_other_info(document["doc_id"], run_id, NO_OTHER_INFO_FLAGGED, run.get("provider", ""), run.get("model", ""))
        if this_run_ids:
            db.mark_classified(this_run_ids)
        return 1, None

    prompt = prompts.build_other_info_synthesis_prompt(document, all_passages)
    try:
        result = provider.complete(
            system=prompts.OTHER_INFO_SYNTHESIS_SYSTEM,
            user=prompt,
            schema=prompts.OTHER_INFO_SYNTHESIS_SCHEMA,
            max_tokens=max_tokens,
        )
    except ProviderError as exc:
        # Not allowed to fail the run over this. By the time this call
        # happens every real passage and, soon, every coded row is stage
        # 2's actual output — the document summary is a convenience on top
        # of it, and letting an error here propagate out of run_extraction
        # would trip pipeline.py's own ProviderError handler and mark the
        # WHOLE run failed before stage 3 (classification) ever runs,
        # losing everything for what is, relatively, a small thing to say.
        log.warning("Other Info synthesis failed for %s: %s", document["doc_id"], exc)
        db.upsert_other_info(
            document["doc_id"], run_id,
            f"Could not summarise this document: {exc}",
            run.get("provider", ""), run.get("model", ""),
        )
        if this_run_ids:
            db.mark_classified(this_run_ids)
        return 1, None

    summary = (result.parsed.get("summary") or "").strip() if isinstance(result.parsed, dict) else ""
    db.upsert_other_info(document["doc_id"], run_id, summary or NO_OTHER_INFO_FLAGGED, run.get("provider", ""), run.get("model", ""))
    if this_run_ids:
        db.mark_classified(this_run_ids)
    return 1, result


def run_extraction(
    provider: Provider,
    chunks: list[Chunk],
    document: dict,
    user_context: str,
    run_id: str,
    max_tokens: int = 4000,
    max_workers: int = 1,
    on_chunk_done=None,
) -> dict:
    """
    Run stage 2 over every chunk of a document.

    Stores as it goes, deduplicates once every chunk is in, and writes Other
    Info rows immediately since they need no further processing. Returns a
    short summary for the status bar; `on_chunk_done(done, total, found_so_far,
    result_or_error)` is called after each chunk if given, for a live
    progress update.

    `max_workers` controls how many chunks are sent at once. The cloud lane
    passes a value above 1 so a long document does not wait on its chunks one
    at a time — several requests genuinely are in flight together, which is
    most of where the multi-minute-to-under-a-minute speed difference comes
    from. The local lane passes 1: Ollama on this laptop is bound by memory
    bandwidth, not by how many requests are queued, so asking for several at
    once would only make each one slower, not finish the document faster.
    """
    total_found = 0
    total_unverified = 0
    total_lettered_clauses = 0
    done_count = 0
    failed_chunks: list[int] = []
    truncated_chunks: list[int] = []

    def handle_result(chunk: Chunk, records: list[dict], result_or_error) -> None:
        nonlocal total_found, total_unverified, total_lettered_clauses, done_count
        for record in records:
            record["run_id"] = run_id
        db.insert_passages(records)

        total_found += len(records)
        total_unverified += sum(1 for r in records if not r["verbatim_verified"])
        # A rough structural count, not a claim that this many research needs
        # exist — most documents legitimately mix real gaps with vision
        # statements, legal citations and guiding principles that extract
        # nothing. Reported unconditionally rather than turned into a
        # pass/fail verdict on some threshold: after finding a chunk with 70
        # of these that returned only 23 passages, silently, on a run marked
        # "done", the honest thing is to surface the raw number and let the
        # researcher judge it, not to invent an unproven cutoff for what
        # counts as suspicious.
        total_lettered_clauses += count_lettered_clauses(chunk.text)
        done_count += 1

        # A chunk that produced nothing because the call failed, and one that
        # produced nothing because there was genuinely nothing in it, are the
        # same number here and completely different facts. Recording which is
        # which is the whole point: a run that lost a chunk must not be able
        # to report itself as a clean success — see _completion_message in
        # pipeline.py, where these end up on screen.
        if isinstance(result_or_error, Exception):
            failed_chunks.append(chunk.index)
        elif getattr(result_or_error, "truncated", False):
            truncated_chunks.append(chunk.index)

        if on_chunk_done:
            on_chunk_done(done_count, len(chunks), total_found, result_or_error)

    def run_one(chunk: Chunk):
        """
        One chunk, with its failure contained.

        Used by both lanes. Previously only the concurrent path caught a
        failing chunk, which meant the same broken chunk lost one chunk of a
        cloud run and the entire remainder of a local one — the lane a
        confidential document is required to use, and the slowest to redo.
        """
        try:
            return extract_from_chunk(provider, chunk, document, user_context, max_tokens)
        except Exception as exc:
            log.warning("Chunk %s of run %s failed: %s", chunk.index, run_id, exc)
            return [], exc

    if max_workers <= 1:
        for chunk in chunks:
            records, result = run_one(chunk)
            handle_result(chunk, records, result)
    else:
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = {pool.submit(run_one, chunk): chunk for chunk in chunks}
            for future in as_completed(futures):
                chunk = futures[future]
                records, result = future.result()
                handle_result(chunk, records, result)

    removed = dedupe_run(run_id)
    other_info_written, other_info_usage = finalise_other_info(provider, run_id, document, max_tokens)

    return {
        "passages_found": total_found - removed,
        "duplicates_removed": removed,
        "unverified_quotes": total_unverified,
        "other_info_written": other_info_written,
        "other_info_usage": other_info_usage,
        "failed_chunks": sorted(failed_chunks),
        "truncated_chunks": sorted(truncated_chunks),
        "chunks_total": len(chunks),
        "lettered_clauses": total_lettered_clauses,
    }
