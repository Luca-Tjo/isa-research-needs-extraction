"""
Working out how big a job is, and what it will cost, before anything is sent.

Two separate estimates live here: a rough one from plain character counts,
used the moment a PDF is uploaded so the status bar can say something
immediately; and a real one from the provider's own token counter, used right
before the confirmation button is shown, since that is the number that
actually determines the bill.

Nothing in this file makes a paid call by itself. Ollama has no cost to
estimate — every function here returns zero for a local provider without
needing to say so at each call site.
"""

from dataclasses import dataclass

import config
from src import prompts
from src.chunker import Chunk, estimate_tokens


@dataclass
class CostEstimate:
    """What one document is expected to cost, and how sure that number is."""

    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    input_cost: float
    output_cost: float
    exact: bool  # True once real token counts are used, not the rough guess

    @property
    def total_cost(self) -> float:
        return self.input_cost + self.output_cost

    @property
    def is_free(self) -> bool:
        return self.total_cost == 0.0

    def describe(self) -> str:
        """A short line for the status bar or the confirmation prompt."""
        if self.is_free:
            return f"{self.provider} / {self.model} — runs on this laptop, no cost"
        qualifier = "" if self.exact else "roughly "
        return (
            f"{self.provider} / {self.model} — {qualifier}${self.total_cost:.2f} "
            f"(~{self.input_tokens:,} input + {self.output_tokens:,} output tokens)"
        )


# A typical passage that comes back from stage 2 is short; a typical stage 3
# batch response is a handful of coding objects per passage. These are rough
# multipliers used only for the up-front estimate, before any real chunk has
# been built or any real response has been seen.
#
# The passage count was 8, guessed before any document had been run. The
# first real measurement contradicted it badly: the three 20-page chunks of
# document 0032 produced at least 38, 8 and 33 passages. A policy document
# whose own text contains a table of knowledge gaps yields far more per page
# than a guess based on prose assumed. 25 is the mean of those three, and the
# two large ones are floors rather than counts — they were still going when
# the output limit stopped them.
#
# Corrected upward rather than left alone because this number feeds the
# confirmation dialog, and that dialog is the tool's only guard against an
# unexpected bill. Of the two ways to be wrong, quoting three times less than
# the real cost is the one that matters.
ASSUMED_PASSAGES_PER_CHUNK = 25
ASSUMED_OUTPUT_TOKENS_PER_PASSAGE_STAGE2 = 120  # verbatim text + the surrounding fields
ASSUMED_OUTPUT_TOKENS_PER_PASSAGE_STAGE3 = 90  # one coding object


def _model_spec(provider_key: str, model_id: str) -> dict:
    return config.PROVIDERS[provider_key]["models"][model_id]


def rough_estimate_from_page_count(
    provider_key: str, model_id: str, page_count: int, word_count: int
) -> CostEstimate:
    """
    A quick guess shown the moment a PDF finishes reading, before any chunk
    has actually been built. Good enough to warn about an unusually large or
    expensive document; not accurate enough to make the final go-ahead
    decision on.
    """
    spec = _model_spec(provider_key, model_id)
    provider_spec = config.PROVIDERS[provider_key]

    chunk_pages = provider_spec["chunk_pages"]
    overlap = provider_spec["chunk_overlap"]
    step = max(1, chunk_pages - overlap)
    chunk_count = max(1, -(-page_count // step))  # ceiling division

    chars_per_page = (word_count * 6) if page_count else 0  # ~6 chars per word, roughly
    input_tokens_stage2 = int(chunk_count * chunk_pages * (chars_per_page / max(page_count, 1)) / config.CHARS_PER_TOKEN)
    output_tokens_stage2 = chunk_count * ASSUMED_PASSAGES_PER_CHUNK * ASSUMED_OUTPUT_TOKENS_PER_PASSAGE_STAGE2

    passage_count = chunk_count * ASSUMED_PASSAGES_PER_CHUNK
    batches = max(1, -(-passage_count // config.CLASSIFY_BATCH_SIZE))
    system_tokens = prompts.estimate_system_tokens()
    input_tokens_stage3 = batches * (system_tokens + config.CLASSIFY_BATCH_SIZE * 60)
    output_tokens_stage3 = passage_count * ASSUMED_OUTPUT_TOKENS_PER_PASSAGE_STAGE3

    return _priced(
        provider_key,
        model_id,
        spec,
        input_tokens_stage2 + input_tokens_stage3,
        output_tokens_stage2 + output_tokens_stage3,
        exact=False,
    )


def exact_estimate_from_chunks(
    provider_key: str, model_id: str, chunks: list[Chunk], examples: list[dict] | None
) -> CostEstimate:
    """
    A tighter estimate once the real chunks exist, using the actual character
    counts of the actual text that will be sent for stage 2. Stage 3's cost
    still relies on an assumed passage count, since the real number is not
    known until stage 2 has actually run — but the biggest input cost, the
    document text itself, is now measured rather than guessed.
    """
    spec = _model_spec(provider_key, model_id)

    system_tokens_stage2 = int(len(prompts.EXTRACTION_SYSTEM) / config.CHARS_PER_TOKEN)
    input_tokens_stage2 = sum(system_tokens_stage2 + estimate_tokens(c.text) for c in chunks)
    output_tokens_stage2 = len(chunks) * ASSUMED_PASSAGES_PER_CHUNK * ASSUMED_OUTPUT_TOKENS_PER_PASSAGE_STAGE2

    passage_count = len(chunks) * ASSUMED_PASSAGES_PER_CHUNK
    batches = max(1, -(-passage_count // config.CLASSIFY_BATCH_SIZE))
    system_tokens_stage3 = prompts.estimate_system_tokens(examples)
    input_tokens_stage3 = batches * (system_tokens_stage3 + config.CLASSIFY_BATCH_SIZE * 60)
    output_tokens_stage3 = passage_count * ASSUMED_OUTPUT_TOKENS_PER_PASSAGE_STAGE3

    return _priced(
        provider_key,
        model_id,
        spec,
        input_tokens_stage2 + input_tokens_stage3,
        output_tokens_stage2 + output_tokens_stage3,
        exact=False,  # output side is still an assumption until stage 2 has actually run
    )


def actual_cost_from_usage(
    provider_key: str, model_id: str, input_tokens: int, output_tokens: int, cached_tokens: int = 0
) -> CostEstimate:
    """
    The real, final cost of a run, from the token counts the provider itself
    reported. This is what gets shown in the completion summary — no
    assumptions left in it at all.
    """
    spec = _model_spec(provider_key, model_id)
    billable_input = max(0, input_tokens - cached_tokens)
    estimate = _priced(provider_key, model_id, spec, billable_input, output_tokens, exact=True)
    if cached_tokens:
        # Cached tokens are billed at a fraction of the normal rate, not
        # zero. Charged separately here at 10% of the input rate, which is
        # the standard ballpark for prompt-cache reads; good enough for a
        # completion summary, not offered as an exact invoice figure.
        estimate.input_cost += cached_tokens * spec["input_cost"] / 1_000_000 * 0.1
    return estimate


def _priced(provider_key: str, model_id: str, spec: dict, input_tokens: int, output_tokens: int, exact: bool) -> CostEstimate:
    input_tokens = max(0, input_tokens)
    output_tokens = max(0, output_tokens)
    return CostEstimate(
        provider=config.PROVIDERS[provider_key]["label"],
        model=spec["label"],
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        input_cost=input_tokens * spec["input_cost"] / 1_000_000,
        output_cost=output_tokens * spec["output_cost"] / 1_000_000,
        exact=exact,
    )
