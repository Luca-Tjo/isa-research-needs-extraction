"""
Stage 3 — coding stored passages against the MSR framework.

Runs independently of stages 1 and 2: point it at passages already sitting in
the database and it codes them. That independence is what makes a framework
change cheap — change framework.py or examples.json, then run this again over
passages that already exist, at a fraction of the cost of reading the PDF a
second time. tools/reclassify.py is the command-line entry point for that.

Other Info passages never reach this module — extract.py writes those
straight to their table, since they have no framework coding to do.
"""

import config
from src import db, framework, prompts, validate
from src.providers.base import Provider


def classify_batch(
    provider: Provider,
    passages: list[dict],
    examples: list[dict] | None,
    max_tokens: int,
) -> tuple[dict[str, list[dict]], set[int], object]:
    """
    Code one batch of passages.

    A passage can produce more than one row: a passage making genuinely
    distinct claims about two categories is coded twice, once for each,
    repeating the verbatim text — most passages produce exactly one row.

    Returns the coded rows grouped by destination table, the set of
    passage_ids the model actually answered (so a passage it silently
    skipped can be told apart from one it answered), and the raw provider
    result for token and cost accounting.
    """
    system = prompts.build_classification_system(examples)
    user = prompts.build_classification_prompt(passages)
    result = provider.complete(
        system=system, user=user, schema=prompts.CLASSIFICATION_SCHEMA, max_tokens=max_tokens
    )

    by_id = {p["passage_id"]: p for p in passages}
    raw_results = result.parsed.get("results", []) if isinstance(result.parsed, dict) else []

    rows_by_table: dict[str, list[dict]] = {
        framework.TABLE_RESEARCH_NEEDS: [],
        framework.TABLE_ADDRESSING: [],
    }
    answered_ids: set[int] = set()

    for item in raw_results:
        passage_id = item.get("passage_id")
        passage = by_id.get(passage_id)
        if passage is None:
            # The model named a passage_id that was never sent to it. Ignoring
            # it is safer than guessing which real passage was meant.
            continue

        answered_ids.add(passage_id)
        table = passage["table_target"]
        if table not in rows_by_table:
            continue  # defensive only — Other Info never reaches this stage

        for coding in item.get("codings") or []:
            validated = validate.validate_coding(coding)
            rows_by_table[table].append(
                {
                    "passage_id": passage_id,
                    "doc_id": passage["doc_id"],
                    "priority": validated.priority,
                    "subcategory": validated.subcategory,
                    "specific_need": validated.specific_need,
                    "verbatim": passage["verbatim"],
                    "geographic_area": validated.geographic_area,
                    "scale": validated.scale,
                    "mineral_type": validated.mineral_type,
                    # Gap Type is decided in stage 2, against the source text
                    # directly — stage 3 codes against the framework and does
                    # not re-derive it.
                    "gap_type": passage.get("gap_type") or "",
                    "notes": validated.compose_notes(coding.get("notes", "")),
                    "page_start": passage.get("page"),
                    "page_end": passage.get("page"),
                    "verbatim_verified": passage.get("verbatim_verified", 0),
                }
            )

    return rows_by_table, answered_ids, result


def store_coded_rows(run_id: str, rows_by_table: dict[str, list[dict]]) -> dict[str, int]:
    """
    Write validated rows to the database, assigning each a Gap ID.

    Numbered sequentially per document, per table, per the brief. This is the
    tool's own numbering for the rows it writes — it makes no attempt to
    continue whatever numbering already exists in the Excel workbook, which is
    a separate, pre-existing sequence.

    The starting number is looked up once per document, not once per row.
    Looking it up per row asks the database the same question for every row
    in the batch before any of them have actually been written — a passage
    split into three categories would then have all three land on the same
    number, since the database genuinely has not changed between those
    lookups. Counting up in memory from a single starting point avoids that.
    """
    run = db.get_run(run_id) or {}
    written: dict[str, int] = {}
    documents: dict[str, dict] = {}  # doc_id -> db.get_document(doc_id), fetched once each

    for table, rows in rows_by_table.items():
        if not rows:
            written[table] = 0
            continue

        next_number: dict[str, int] = {}
        for row in rows:
            doc_id = row["doc_id"]
            if doc_id not in next_number:
                next_number[doc_id] = db.next_gap_id(table, doc_id)
            if doc_id not in documents:
                documents[doc_id] = db.get_document(doc_id) or {}
            document = documents[doc_id]

            row["run_id"] = run_id
            row["gap_id"] = f"{next_number[doc_id]:04d}"
            next_number[doc_id] += 1
            row["provider"] = run.get("provider", "")
            row["model"] = run.get("model", "")

            # Full Title, Source Type, Internal/External and Date of Source
            # were left for the workbook's own XLOOKUP formulas to fill in
            # after pasting. The tool already has this exact data in the
            # document register it looked up to build the extraction prompt
            # in the first place — writing it directly here means a pasted
            # row is already complete, with nothing depending on XLOOKUP
            # resolving correctly (or existing at all) once it lands.
            row["full_title"] = document.get("full_title") or ""
            row["source_type"] = document.get("doc_type") or ""
            row["internal_external"] = document.get("internal_external") or ""
            row["date_of_source"] = document.get("date_published") or ""
        written[table] = db.insert_coded_rows(table, rows)

    return written


def run_classification(
    provider: Provider,
    run_id: str,
    examples: list[dict] | None = None,
    batch_size: int = config.CLASSIFY_BATCH_SIZE,
    max_tokens: int = 4000,
    on_batch_done=None,
) -> dict[str, int]:
    """
    Code every unclassified passage stored for a run, in batches.

    Safe to call again for the same run: only passages still marked
    unclassified are picked up. A run interrupted partway through resumes
    without re-coding anything already done; a reclassify after a framework
    change starts clean because those passages were reset to unclassified
    first — see tools/reclassify.py.
    """
    to_code = db.passages_to_classify(run_id)
    totals = {framework.TABLE_RESEARCH_NEEDS: 0, framework.TABLE_ADDRESSING: 0}

    for start in range(0, len(to_code), batch_size):
        batch = to_code[start : start + batch_size]
        rows_by_table, answered_ids, result = classify_batch(provider, batch, examples, max_tokens)
        written = store_coded_rows(run_id, rows_by_table)
        for table, count in written.items():
            totals[table] = totals.get(table, 0) + count

        db.mark_classified(list(answered_ids))

        if on_batch_done:
            # Usage is for THIS batch only, not a running total — the caller
            # (pipeline.py) accumulates across both stages itself, since a
            # run's cost is stage 2 and stage 3 combined.
            usage = {
                "input_tokens": result.input_tokens,
                "output_tokens": result.output_tokens,
                "cached_tokens": result.cached_tokens,
            }
            on_batch_done(min(start + batch_size, len(to_code)), len(to_code), totals, usage)

    return totals
