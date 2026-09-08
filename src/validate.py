"""
Checks applied between the model's answer and the database.

Two kinds of thing happen here. Correction: AEPIs, mineral names and geography
spellings that have already drifted in the real workbook are fixed rather than
just flagged, because the standard form is unambiguous and there is no reason to
make Luca fix the same typo by hand a hundred times. Verification: whether a
label is one the framework actually defines, and whether a verbatim quote
actually appears in the source, are checked but never silently corrected — a row
that fails either check is still written, flagged, and left for a human to look
at, because guessing at a fix would be worse than asking.
"""

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher

import config
from src import framework


@dataclass
class ValidationResult:
    """
    One coded row after checking, with the flags that will end up in Notes.

    `notes_prefix` carries flags that must lead the field (KEY —, Report
    material —, Data standardisation case —) and `notes_suffix` carries
    machine-added flags that always append at the end, so the two can never
    collide over which one gets to be first.
    """

    priority: int | None
    subcategory: str
    specific_need: str
    geographic_area: str
    scale: str
    mineral_type: str
    notes_suffix: list[str] = field(default_factory=list)
    label_recognised: bool = True

    def compose_notes(self, notes_prefix: str) -> str:
        text = notes_prefix.strip()
        for flag in self.notes_suffix:
            text = f"{text} [{flag}]" if text else f"[{flag}]"
        return text


def fix_apeis(text: str) -> tuple[str, bool]:
    """
    Correct the transposed spelling AEPIs -> APEIs.

    This is not a hypothetical typo: it appears seven times in the real Scale
    column already. Case-insensitive and whole-word, so it does not touch
    anything else.
    """
    fixed, count = re.subn(r"\bAEPIs\b", "APEIs", text, flags=re.IGNORECASE)
    return fixed, count > 0


def normalise_geography(value: str) -> str:
    """Map a known variant spelling to the controlled Geographic Area value."""
    if not value:
        return "Unspecified"
    key = value.strip().casefold()
    return framework.GEOGRAPHY_SYNONYMS.get(key, value.strip())


def normalise_mineral(value: str) -> str:
    """Map a known variant spelling to the controlled Mineral Type value."""
    if not value:
        return "Unspecified"
    key = value.strip().casefold()
    return framework.MINERAL_SYNONYMS.get(key, value.strip())


def resolve_subcategory(priority: int | None, subcategory: str) -> tuple[str, bool, int | None]:
    """
    Check a Subcategory label against the framework, correcting known drift.

    Returns the label to store, whether it was recognised as belonging to the
    given priority, and — separately — the priority it actually belongs to, if
    it is a real label filed under the wrong one. That third value is what lets
    the caller tell "the model invented a category" apart from "the model named
    a real category but got the boundary call wrong", which are different
    mistakes and were being conflated before this was split out.

    A legacy label from before the framework closed (the old split APEIs
    labels, "Genetics" for "Genetics and DNA") is corrected silently, the same
    as AEPIs — these are known, fixed mistakes, not open questions. Anything
    else that fails to match under its own priority is kept as the model wrote
    it and flagged, because guessing at the closest label is exactly the kind
    of silent narrowing this checker exists to avoid.
    """
    if not subcategory or priority is None:
        return subcategory, True, None

    legacy = framework.LEGACY_SUBCATEGORY_SYNONYMS.get(framework.canonical(subcategory))
    if legacy:
        return legacy, True, None

    valid = framework.all_subcategories(priority)
    if any(framework.canonical(subcategory) == framework.canonical(v) for v in valid):
        # Return the framework's exact spelling, not the model's — this is what
        # keeps a stray trailing space or wrong capitalisation out of the sheet.
        return next(v for v in valid if framework.canonical(v) == framework.canonical(subcategory)), True, None

    true_priority = framework.find_priority_for_subcategory(subcategory)
    if true_priority is not None:
        # A real label, just filed under the wrong priority. Correct the
        # spelling to the framework's own, same as the matched case above, but
        # still report it as unrecognised for *this* priority — the caller
        # decides what to do with the mismatch.
        correct_labels = framework.all_subcategories(true_priority)
        corrected = next(v for v in correct_labels if framework.canonical(v) == framework.canonical(subcategory))
        return corrected, False, true_priority

    return subcategory, False, None


def resolve_specific_need(priority: int | None, subcategory: str, need: str) -> tuple[str, bool, str]:
    """
    Check a Specific Research Need label. Only meaningful for priority 1.

    Checked against the subcategory it was actually filed under, not against
    priority 1 as a whole — "Bathymetry" is a real priority 1 label, but only
    under Abiotic. Filed under Biotic, it is exactly the kind of mismatch this
    check exists to catch, and checking against the flattened list of every
    priority 1 need regardless of subcategory would miss it.

    The third return value names the subcategory the label actually belongs to
    when it was filed under the wrong one, and is empty otherwise — the same
    pattern as resolve_subcategory's true_priority, so the caller does not have
    to infer which failure case happened from the string it got back.
    """
    if not need:
        return "", True, ""
    if priority != 1:
        # A value here for any priority other than 1 is itself a mistake worth
        # flagging, not silently dropping.
        return need, False, ""

    by_subcategory = framework.PRIORITIES[1]["subcategories"]
    own_list = by_subcategory.get(subcategory, [])
    if any(framework.canonical(need) == framework.canonical(v) for v in own_list):
        return next(v for v in own_list if framework.canonical(v) == framework.canonical(need)), True, ""

    # A real label, just under the other half of priority 1 — worth telling
    # apart from an outright invented one, same reasoning as the subcategory
    # check above.
    other = "Abiotic" if subcategory == "Biotic" else "Biotic"
    other_list = by_subcategory.get(other, [])
    if any(framework.canonical(need) == framework.canonical(v) for v in other_list):
        corrected = next(v for v in other_list if framework.canonical(v) == framework.canonical(need))
        return corrected, False, other

    return need, False, ""


def validate_coding(coding: dict) -> ValidationResult:
    """
    Run every correction and check on one coding result from the model.

    Takes the raw dict the model returned for one (priority, subcategory,
    specific_need, geographic_area, scale, mineral_type) coding and returns a
    ValidationResult ready to be written to the database.
    """
    priority = coding.get("priority")
    flags: list[str] = []

    subcategory, sub_ok, true_priority = resolve_subcategory(priority, coding.get("subcategory", ""))
    if not sub_ok:
        if true_priority is not None:
            # A real label, just filed under the wrong priority — a boundary
            # mistake, not an invented category. Worth a distinct flag because
            # it points straight at the fix (move the row), rather than at a
            # label that needs deciding on.
            flags.append(f"Subcategory belongs to P{true_priority}, filed under P{priority}")
        else:
            flags.append(f"UNRECOGNISED LABEL: {coding.get('subcategory', '')}")

    specific_need, need_ok, need_belongs_to = resolve_specific_need(
        priority, subcategory, coding.get("specific_need", "")
    )
    if not need_ok:
        if need_belongs_to:
            flags.append(f"Specific Research Need belongs to {need_belongs_to}, filed under {subcategory}")
        else:
            flags.append(f"UNRECOGNISED LABEL: {specific_need}")

    scale, apeis_fixed = fix_apeis(coding.get("scale", ""))
    if apeis_fixed:
        flags.append("AEPIs corrected to APEIs")

    geographic_area = normalise_geography(coding.get("geographic_area", ""))
    mineral_type = normalise_mineral(coding.get("mineral_type", ""))

    return ValidationResult(
        priority=priority,
        subcategory=subcategory,
        specific_need=specific_need,
        geographic_area=geographic_area,
        scale=scale,
        mineral_type=mineral_type,
        notes_suffix=flags,
        label_recognised=sub_ok and need_ok,
    )


def verify_verbatim(quote: str, source_text: str, threshold: float = config.VERBATIM_THRESHOLD) -> bool:
    """
    Confirm a quoted passage genuinely appears in the page it claims to be from.

    This is the check the original brief did not have, and the worst possible
    silent failure for a coding workflow is a quietly reworded quote — it looks
    exactly like a real one until someone happens to check the source by hand.

    An exact substring match is tried first, since that is what "verbatim"
    actually means and it is fast. Where formatting differences (a hyphenated
    line break, a rendered ligature, doubled whitespace from a table) prevent an
    exact match, a sliding best-match comparison against windows of the source
    the same length as the quote catches a genuine quote that PDF extraction
    mangled slightly, without accepting a paraphrase.

    The coarse pass alone is not enough: two real rows from document 0002
    were flagged unverified even though each differs from its source by
    exactly one character — a curly apostrophe some embedded PDF font maps
    to a bare replacement character (U+FFFD) instead of a real quote mark.
    That one character sits at the true alignment (0.99+ ratio) but the
    coarse stride skips straight past it — for a ~500-character quote the
    stride is ~64 characters, and the true offset landed roughly 30-33
    characters from either neighbouring stride point the loop actually
    checks. A ~30-character shift on a several-hundred-character window
    drags the ratio from 0.99 down to ~0.94, just under threshold, so the
    genuine near-perfect match was never seen at all. A short local refine
    around whichever coarse offset scored best — checking every position
    within one stride of it, not just the stride points — costs at most
    2*step extra comparisons and catches exactly this: confirmed against
    both real rows, which the coarse pass alone misses and this refine step
    recovers.
    """
    quote_norm = _normalise_for_matching(quote)
    source_norm = _normalise_for_matching(source_text)

    if not quote_norm:
        return False
    if quote_norm in source_norm:
        return True

    window = len(quote_norm)
    if window == 0 or len(source_norm) < window:
        return SequenceMatcher(None, quote_norm, source_norm).ratio() >= threshold

    best = 0.0
    best_start = 0
    step = max(1, window // 8)  # coarse stride keeps this cheap on long chunks
    for start in range(0, len(source_norm) - window + 1, step):
        chunk = source_norm[start : start + window]
        ratio = SequenceMatcher(None, quote_norm, chunk).ratio()
        if ratio > best:
            best, best_start = ratio, start
        if best >= threshold:
            return True

    # The true alignment can sit between two stride points the coarse pass
    # checked — refine around whichever one scored best rather than trusting
    # the stride grid to have landed on it.
    lo = max(0, best_start - step)
    hi = min(len(source_norm) - window, best_start + step)
    for start in range(lo, hi + 1):
        chunk = source_norm[start : start + window]
        ratio = SequenceMatcher(None, quote_norm, chunk).ratio()
        best = max(best, ratio)
        if best >= threshold:
            return True

    return best >= threshold


def _normalise_for_matching(text: str) -> str:
    """
    Flatten whitespace and undo PDF line-wrap hyphenation before comparing.

    A hyphen sitting right before a line break is genuinely ambiguous: most of
    the time it is a typesetting artifact splitting one word across two lines
    ("under-\\nstanding" -> "understanding", no space), but real hyphenated
    compounds ("geographically-driven") land there just as often by
    coincidence, and joining those with nothing produces a run-together
    non-word that will not match a human transcription.

    Rejoining with a SPACE rather than nothing is the safer default: it makes
    a genuine hyphenated compound match exactly, and a true word-wrap split
    ends up as two words with a stray space between them — a one-character
    difference the similarity check comfortably absorbs. Confirmed against a
    real 1,933-character passage from document 0007 where joining with
    nothing scored 0.9395 (a false failure just under the 0.95 threshold) and
    joining with a space scored a perfect 1.0 exact match.

    Page markers are stripped for the same reason. chunker.py inserts a
    literal "[page 34]" between two pages' text so the model can cite where a
    passage came from — but a real passage spanning that exact page break
    then has that marker sitting inside the source text at precisely the
    point its own sentence continues, which the model's clean quote
    obviously does not contain. Found from real rows in document 0007: 4 of
    5 flagged "unverified" checked by hand against a marker-free re-read of
    the source turned out to be entirely accurate quotes, wrongly flagged
    only because chunk.text's own bookkeeping was sitting in the way of the
    comparison. This is a false positive in the flag, not a lenient check —
    an actually reworded quote still fails: stripping five characters of
    marker text does not make unrelated prose look like a match.
    """
    text = text.replace("\xa0", " ")
    text = re.sub(r"-\s*\n\s*", " ", text)
    text = re.sub(r"\[page \d+\]", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip().casefold()
