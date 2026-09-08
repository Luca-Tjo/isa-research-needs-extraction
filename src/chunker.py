"""
Stage 1b — splitting a document into chunks the model can read in one go.

Chunks overlap by a page or two so a passage spanning a boundary is not cut in
half. The cost of that is seeing some passages twice, which the deduplication
step in stage 2 clears up.

Nothing here talks to an LLM or to the network.
"""

import re
from dataclasses import dataclass

import config
from src.pdf_extract import Page

# A lettered sub-clause -- "(a) ...", "(b) ..." -- as a UN/ISA document
# actually renders it: its own line, a single lowercase letter in
# parentheses, then the clause. Anchored to the start of a line rather than
# matched anywhere so an incidental "(a)" inside running prose (a citation,
# an aside) is not counted as a list item it never was.
_LETTERED_CLAUSE = re.compile(r"(?:^|\n)\s*\([a-z]\)\s")


def count_lettered_clauses(text: str) -> int:
    """
    How many "(a) ...", "(b) ..." list items sit in a chunk's raw text.

    Not a passage count and not a claim that every one of these is a real
    research need -- most documents mix genuine multi-part objectives with
    vision statements and other prose that legitimately extracts nothing.
    This exists purely as a cheap structural signal: a chunk with a great
    many lettered clauses and very few extracted passages is worth a second
    look, the same way a chunk that failed outright already is. See
    extract.py's low_coverage_chunks and pipeline.py's _loss_warning, built
    after a chunk with 29 real lettered items returned only 10 passages,
    silently, with a status of "done".
    """
    return len(_LETTERED_CLAUSE.findall(text))


@dataclass
class Chunk:
    """A run of pages sent to the model as one request."""

    index: int  # 0-based position in the list of chunks
    start_page: int  # 1-based, inclusive
    end_page: int  # 1-based, inclusive
    text: str
    total_pages: int  # pages in the whole document, for the position line

    @property
    def position_note(self) -> str:
        """
        The sentence telling the model where it is in the document.

        Worth the tokens: without it the model treats a mid-document chunk as a
        whole document, and reads section headings as if they were the title.
        """
        return (
            f"You are reading pages {self.start_page}-{self.end_page} "
            f"of a {self.total_pages}-page document."
        )


def estimate_tokens(text: str) -> int:
    """
    A rough token count, for the size check before a run starts.

    Deliberately approximate — the providers count properly, and this is only
    used to decide whether a chunk will fit and roughly what it will cost.
    """
    return int(len(text) / config.CHARS_PER_TOKEN)


def make_chunks(pages: list[Page], size: int, overlap: int) -> list[Chunk]:
    """
    Group pages into overlapping windows.

    A `size` of 20 with an `overlap` of 2 gives pages 1-20, 19-38, 37-56 and so
    on. Page markers are inserted into the text so the model can report which
    page a passage came from.
    """
    if size <= 0:
        raise ValueError("Chunk size must be at least 1 page")
    if overlap >= size:
        raise ValueError("Overlap must be smaller than the chunk size")
    if not pages:
        return []

    total = len(pages)
    step = size - overlap
    chunks: list[Chunk] = []
    start = 0
    index = 0

    while start < total:
        window = pages[start : start + size]
        body = "\n\n".join(f"[page {p.number}]\n{p.text}" for p in window if p.text.strip())

        # Skip a window that is entirely blank — a run of scanned pages that OCR
        # could not recover. Sending it would cost a request and return nothing.
        if body.strip():
            chunks.append(
                Chunk(
                    index=index,
                    start_page=window[0].number,
                    end_page=window[-1].number,
                    text=body,
                    total_pages=pages[-1].number,
                )
            )
            index += 1

        # Stop once the window has reached the end, rather than emitting a
        # final chunk that is nothing but overlap already covered.
        if start + size >= total:
            break
        start += step

    return chunks


def fits_context(prompt_tokens: int, chunk_tokens: int, model_spec: dict) -> tuple[bool, str]:
    """
    Check a chunk will fit in the model's context window before anything is sent.

    The failure this guards against is quiet: a model whose window is too small
    truncates the end of the chunk and answers confidently about the part it
    could see, so the run looks successful and the last pages of every chunk are
    simply never read. Better to shrink the chunks and say so.

    Returns whether it fits, and a message to show if it does not.
    """
    window = model_spec["context_window"]
    reserved = model_spec["max_output"]
    needed = prompt_tokens + chunk_tokens + reserved

    if needed <= window:
        return True, ""

    over = needed - window
    return False, (
        f"This chunk needs about {needed:,} tokens but the model only has "
        f"{window:,} — {over:,} too many. Reducing the pages per chunk."
    )


def shrink_to_fit(
    pages: list[Page], prompt_tokens: int, model_spec: dict, start_size: int, overlap: int
) -> tuple[list[Chunk], str]:
    """
    Build chunks, halving the pages per chunk until they fit the model.

    Returns the chunks and a note for the status bar when the size had to be
    reduced, so a smaller-than-requested chunk size is always visible rather
    than silently applied.
    """
    size = start_size
    note = ""

    while size >= 1:
        chunks = make_chunks(pages, size, min(overlap, size - 1) if size > 1 else 0)
        if not chunks:
            return [], ""

        biggest = max(estimate_tokens(c.text) for c in chunks)
        ok, message = fits_context(prompt_tokens, biggest, model_spec)
        if ok:
            if size != start_size:
                note = (
                    f"Chunk size reduced from {start_size} to {size} pages "
                    f"so the document fits this model's context window."
                )
            return chunks, note

        size = size // 2

    # A single page that will not fit is a genuinely unusual document; say so
    # rather than truncating it.
    return [], "Even a single page is too large for this model's context window."
