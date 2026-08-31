"""
Fuzzy deduplication of extracted passages.

Chunks overlap by design (2 pages for cloud providers, 1 for Ollama), so a
passage sitting in the overlap is read twice and comes back twice. The model
will not return byte-identical spans for it — its exact word boundaries drift a
little between the two readings — so matching has to be approximate.

This runs in stage 2, on passages, before any category exists. Stage 3 later
creates one row per category for a multi-category passage, and those rows are
never re-deduplicated — they are supposed to look identical, that is the whole
point of a multi-category row.
"""

import re
from difflib import SequenceMatcher

import config


def normalise(text: str) -> str:
    """
    Flatten a passage for comparison, not for storage.

    Only used to decide whether two passages are "the same" — the original,
    unflattened text is what gets written to the database.
    """
    text = text.replace("\xa0", " ")
    text = re.sub(r"\s+", " ", text)
    return text.strip().casefold()


def similarity(a: str, b: str) -> float:
    """How alike two passages are, from 0 to 1, after normalising whitespace and case."""
    return SequenceMatcher(None, normalise(a), normalise(b)).ratio()


def dedupe_passages(passages: list[dict], threshold: float = config.DEDUPE_THRESHOLD) -> list[dict]:
    """
    Collapse near-identical passages, keeping the longer version of each.

    O(n^2) comparisons, which is fine here — a chunk-overlap collision only
    happens between passages a page or two apart, and a single chunk's output is
    at most a few dozen passages, not thousands.

    The longer passage is kept on the reasoning that a fuller quote is a fuller
    quote — the overlap read sometimes catches slightly more context than the
    first pass did, and there is no reason to prefer whichever one happened to
    be seen first.
    """
    kept: list[dict] = []

    for candidate in passages:
        replaced_index = None

        for index, existing in enumerate(kept):
            if similarity(candidate["verbatim"], existing["verbatim"]) >= threshold:
                if len(candidate["verbatim"]) > len(existing["verbatim"]):
                    replaced_index = index
                break
        else:
            kept.append(candidate)
            continue

        if replaced_index is not None:
            kept[replaced_index] = candidate
        # else: a shorter or equal duplicate — dropped, nothing to do

    return kept
