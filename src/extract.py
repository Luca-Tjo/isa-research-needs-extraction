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

import config
from src import db, dedupe, framework, prompts, validate
from src.chunker import Chunk
from src.providers.base import Provider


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


def finalise_other_info(run_id: str) -> int:
    """
    Write Other Info passages straight to their table.

    These need no framework coding, so they skip stage 3 entirely rather than
    being sent for classification and coming back blank. Marked classified all
    the same, so db.passages_to_classify never has to filter them out itself.
    """
    run = db.get_run(run_id) or {}
    passages = [
        p
        for p in db.passages_for_run(run_id)
        if p["table_target"] == framework.TABLE_OTHER_INFO and not p["classified"]
    ]
    if not passages:
        return 0

    records = [
        {
            "passage_id": p["passage_id"],
            "run_id": run_id,
            "passage": p["verbatim"],
            "doc_id": p["doc_id"],
            "page": p["page"],
            "reason": p["need_statement"],
            "provider": run.get("provider", ""),
            "model": run.get("model", ""),
            "verbatim_verified": p["verbatim_verified"],
        }
        for p in passages
    ]
    db.insert_other_info(records)
    db.mark_classified([p["passage_id"] for p in passages])
    return len(records)


def run_extraction(
    provider: Provider,
    chunks: list[Chunk],
    document: dict,
    user_context: str,
    run_id: str,
    max_tokens: int = 4000,
    on_chunk_done=None,
) -> dict:
    """
    Run stage 2 over every chunk of a document.

    Stores as it goes, deduplicates once every chunk is in, and writes Other
    Info rows immediately since they need no further processing. Returns a
    short summary for the status bar; `on_chunk_done(done, total, found_so_far,
    result)` is called after each chunk if given, for a live progress update.
    """
    total_found = 0
    total_unverified = 0

    for chunk in chunks:
        records, result = extract_from_chunk(provider, chunk, document, user_context, max_tokens)
        for record in records:
            record["run_id"] = run_id
        db.insert_passages(records)

        total_found += len(records)
        total_unverified += sum(1 for r in records if not r["verbatim_verified"])

        if on_chunk_done:
            on_chunk_done(chunk.index + 1, len(chunks), total_found, result)

    removed = dedupe_run(run_id)
    other_info_written = finalise_other_info(run_id)

    return {
        "passages_found": total_found - removed,
        "duplicates_removed": removed,
        "unverified_quotes": total_unverified,
        "other_info_written": other_info_written,
    }
