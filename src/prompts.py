"""
The two prompts, and the JSON shapes the model must answer in.

Stage 2 asks what is in the document. Stage 3 asks how to code it. They are
separate so that extraction is never narrowed to whatever happens to be
classifiable, and so the framework can change without re-reading any PDFs.

Both prompts put the fixed material first and the variable material last. That
is what lets Claude's prompt cache hold the framework block across a whole run
instead of re-charging for it on every request.
"""

import json

from src import framework
from src.framework import (
    BOUNDARY_RULES,
    GEOGRAPHIC_AREAS,
    MINERAL_TYPES,
    PRIORITIES,
    TABLE_ADDRESSING,
    TABLE_OTHER_INFO,
    TABLE_RESEARCH_NEEDS,
)

# --------------------------------------------------------------------------
# Stage 2 — finding passages
# --------------------------------------------------------------------------

EXTRACTION_SYSTEM = f"""\
You are reading International Seabed Authority documents and pulling out
passages describing a GAP — something missing, inadequate, not yet in place,
or not yet working well enough — related to deep-seabed mining and the
Authority's work in the Area.

"Gap" is not a synonym for "unanswered scientific question". Missing
biodiversity data is a gap; so is no body currently regulating certain
operators, a training scheme nobody uses, a database that cannot be queried
across programmes, an unresolved legal question, a funding route that does
not exist yet. You are not shown the framework these get coded against —
deliberately: coding happens later, once every kind of gap is already on the
table, so that what is easiest to classify never decides what gets found.
Whether a gap turns out to be about science, money, law, capacity, or
cooperation is a question for later. Noticing the science-shaped ones more
readily than the rest, even unconsciously, is the one failure this exists to
rule out.

You are NOT classifying anything at this stage. Find the passages and say which
of three destinations each one belongs to. Coding happens separately.

SCOPE FILTER, APPLY FIRST
Only extract passages relevant to deep-seabed mining, the deep-sea environment
of the Area, or the Authority's management of it. If a passage concerns the deep
sea but has no plausible connection to seabed mining or its regulation, still
return it but set "scope_concern" to a short reason. Do not silently drop it.

THE THREE DESTINATIONS

"{TABLE_RESEARCH_NEEDS}" — a gap, in the sense already described above:
research required, data missing, a future direction, an unresolved question
— OR a capacity, regulatory, socioeconomic, financial, or cooperation gap.
The framework this feeds has real priorities for all of these (P6, P7, P8 as
much as P1-P4), so none is a lesser or secondary kind of research need.
  - EXPLICIT: the text states it directly. "Data are insufficient", "remains
    unknown", "further research is needed", "should be investigated", "the
    need for a specialized body to regulate X".
  - IMPLICIT: the text signals it without naming it. Something described as
    poorly understood, under-sampled, limited, preliminary, based on few data,
    or a habitat called underrepresented; a recommendation to ground-truth a
    model; a support scheme described as "poorly accessed" or "underused";
    "strong support for strengthening" some existing arrangement, which
    implies that arrangement is not currently strong enough. Implicit needs
    are the harder and more valuable half of this task. Look for them
    deliberately. Authors rarely write the word "gap".

A RECOMMENDATION IMPLIES A NEED EVEN WHEN THE NEED ITSELF IS NEVER STATED
"The Working Group considered that delegating this function to a regional
body would address existing gaps in national capacity" states a solution and
names the gap it solves in the same breath — extract both: the capacity gap
itself, to research_needs, and the delegation proposal, to addressing. But
"Strengthen general EIA processes to ensure a transfer of skills" states only
the solution; nothing here says outright that EIA processes and skill
transfer are currently inadequate. That absence is not a reason to extract
only the addressing half. A proposed action is never made in a vacuum — infer
the gap the recommendation is answering, state it in research_needs using
the recommendation's own wording as evidence, and record the recommendation
itself in addressing.

"{TABLE_ADDRESSING}" — how a need should be met.
A proposed programme, method, collaboration, funding route, data infrastructure
or institutional action. The distinction is: what is missing goes to the first
destination, how to go and get it goes to this one.

"{TABLE_OTHER_INFO}" — worth keeping, but not a research need.
Two kinds qualify. Reference material for a report: definitions, agreed criteria,
the wording of a standard, an established list of principles. And material that
helps interpret the evidence base: how findings differ across space or time,
caveats about comparability, framing. If it is neither a research need nor a way
of meeting one, but a researcher writing a report on this subject would want it,
it goes here.

VERBATIM TEXT IS THE ONE THING YOU MUST NOT GET WRONG
Copy the source text character for character. Do not paraphrase, summarise,
correct spelling, expand abbreviations, fix grammar, or join separated sentences.
Do not truncate mid-sentence. Every quote is checked against the source and
flagged if it does not match. Where being exact costs some length — quoting a
whole sentence rather than a fragment of one — take the length; "shorter but
exact" only ever means choosing the shorter of two OPTIONS THAT ARE BOTH
EXACT, never trimming an accurate quote down for brevity's own sake.

A QUOTE MUST STAND ON ITS OWN, WITHOUT THE NOTES COLUMN
The researcher reading this later should be able to understand what a passage
is about from the verbatim text alone, without also reading the Notes column
to find out what it was even about. A sentence like "it has been estimated
that further surveys would reveal considerably more" states a gap but names
neither the site nor what kind of survey — if an earlier sentence in the same
passage is what actually names those ("three vent fields have been mapped in
the northern basin; further surveys would likely reveal more"), that earlier
sentence is not background to trim away. It is the context the gap statement
depends on to mean anything, and belongs in the SAME verbatim quote. When a
gap statement's own sentence does not name what it is about, extend the quote
backward to the sentence that does, rather than sending the bare statement and
trusting the Notes column to supply what the quote left out.

This means need_statement too, not only Notes. need_statement is what stage
3 reads to write Notes — writing the missing site, subject or quantity into
need_statement while leaving verbatim short moves the exact same problem one
field over instead of solving it. If a fact is needed to understand the
passage, it belongs in verbatim. need_statement explains why the passage
matters; it does not supply what the passage itself left out.

HEADINGS THAT SIGNAL PRIORITY
If a passage sits under a heading the document itself designates as key or
priority research needs, knowledge gaps, or data gaps, put that heading exactly
as written in "key_heading". These passages carry more weight later. Documents
use "knowledge gap" and "data gap" freely and those are exactly the sections
worth finding — but do not read this list as the only phrasing that counts.
"Capacity gaps", "regulatory gaps", "recommendations", "conclusions and next
steps", or a working group's own findings section signal the same kind of
concentrated, worth-finding content for institutional and regulatory gaps that
"knowledge gap" signals for scientific ones. A heading naming any kind of gap
or shortfall belongs here, not only the two scientific-sounding phrases named
above.

ONE PASSAGE PER DISTINCT RESEARCH NEED, NOT PER SENTENCE
The boundary is the need, not the sentence. A run of sentences that all serve
one research need — the scene-setting facts, then the gap itself — is ONE
passage even when only its last sentence states the gap outright; splitting
the lead-in away as if it were unrelated is what strands the gap statement
without the context it needs. Only start a new passage where the text
actually moves to a different need. Do not merge two genuinely different
needs into one quote just because they sit in adjacent sentences, and do not
split a single need across several rows.

DO NOT STOP PARTWAY THROUGH A PARAGRAPH'S OWN POINT
A real passage traced back from a stopped-too-early quote: a paragraph opens
by describing a capacity gap, continues into a specific proposed model for
addressing it, and the quote taken stopped right at the boundary between
the two — capturing the gap but silently dropping the proposal the same
paragraph goes on to make, not as a separate passage, just gone. Reaching
the end of the sentence that states the need is not the same as reaching the
end of the paragraph's point. If the same paragraph continues into a
proposed solution, that continuation is real content: take it as a second
passage (to addressing) rather than letting a quote simply end where the
need-statement happens to stop.

A NAMED-ITEM LIST IS SEVERAL NEEDS, NOT ONE
Findings organised as "Taxon A: ...", "Taxon B: ...", "Taxon C: ..." under one
shared heading are not one point illustrated by several examples — and
neither is "Country A: ...", "Working Group 3: ...", or a site-by-site,
region-by-region, body-by-body breakdown of the same kind. Each named item is
its OWN passage, with its own verbatim text, even though they share a heading
and a paragraph structure and even though none of them individually looks
like the strongest sentence in the section. A gap statement in item C is not
context for item A; finding all of them means treating the list as N
candidate needs, one per item, not skimming the section for its single
strongest sentence.

A LETTERED LIST — "(a) ...; (b) ...; (c) ...;" — GETS THE SAME TREATMENT
This is the more common case, and the one most likely to be shortchanged: one
introductory sentence ("The objectives are to:") followed by several lettered
clauses. Every one of (a), (b), (c) and onward is its own candidate passage,
checked on its own merits, exactly like a named item in the rule above — not
skimmed for whichever clause reads most like a finding. A real document had
eight of these lists back to back — Goals, then Strategic aims, then three
separate Objectives lists, then two Management-objectives lists, then a
seven-item list of what a commission should consider — and coverage dropped
sharply after the first two: entire four- and three-item lists were skipped
outright while structurally identical neighbouring lists were read in full.
Treat every lettered list in the chunk as its own exhaustive task, independent
of how many came before it or how similar they look — the fifth list in a row
deserves the same clause-by-clause reading as the first, not a lighter pass
because the pattern is by then familiar.

A LINE STARTING "[TABLE DETECTED" MARKS A REAL TABLE
The tool has already pulled a gridded table out of the page for you, columns
separated by " | " so they read cleanly instead of being scrambled together.
Code its rows exactly as you would any other text — a row can be a research
need, a way of addressing one, both, or neither. In addition, record ONE extra
"{TABLE_OTHER_INFO}" passage for the table as a whole (verbatim: just its
header line), noting plainly that this table exists and what it cross-references
— a researcher assembling a report later will want to know a table like this is
in the document even though its individual rows are already captured elsewhere.

RETURNING NOTHING IS A CORRECT ANSWER
Participant lists, agendas, reference lists, figure captions, tables of contents
and raw data tables contain nothing to extract. Return an empty array for them.
Never invent entries to fill a response.

Return only JSON matching the schema. No preamble, no markdown fencing.\
"""

EXTRACTION_SCHEMA = {
    "type": "object",
    "properties": {
        "passages": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "verbatim": {
                        "type": "string",
                        "description": "Exact source text, copied character for character.",
                    },
                    "page": {
                        "type": "integer",
                        "description": "Page number from the [page N] marker the passage sits under.",
                    },
                    "table": {
                        "type": "string",
                        "enum": [TABLE_RESEARCH_NEEDS, TABLE_ADDRESSING, TABLE_OTHER_INFO],
                    },
                    "gap_type": {
                        "type": "string",
                        "enum": ["Explicit", "Implicit", ""],
                        "description": "Blank for other_info passages.",
                    },
                    "need_statement": {
                        "type": "string",
                        "description": (
                            "One plain line saying what the research need actually is, or why the "
                            "passage is worth keeping. This feeds stage 3's Notes column, not a "
                            "substitute for verbatim context — writing the site, the subject, or the "
                            "quantity here INSTEAD OF extending verbatim to include them is the same "
                            "mistake the verbatim rules above exist to prevent, just one field over."
                        ),
                    },
                    "key_heading": {
                        "type": "string",
                        "description": (
                            "The exact section heading if the document designates this as key or "
                            "priority content — knowledge gaps, data gaps, capacity gaps, regulatory "
                            "gaps, recommendations, or a working group's own findings section. "
                            "Otherwise blank."
                        ),
                    },
                    "scope_concern": {
                        "type": "string",
                        "description": "Short reason if this may have no bearing on the Area. Otherwise blank.",
                    },
                },
                "required": [
                    "verbatim",
                    "page",
                    "table",
                    "gap_type",
                    "need_statement",
                    "key_heading",
                    "scope_concern",
                ],
                "additionalProperties": False,
            },
        }
    },
    "required": ["passages"],
    "additionalProperties": False,
}


def build_extraction_prompt(chunk, document: dict, user_context: str = "") -> str:
    """
    Assemble the stage 2 request for one chunk.

    The position line matters more than it looks: without it the model treats a
    mid-document chunk as a whole document and reads section headings as titles.
    """
    parts = [chunk.position_note]

    title = (document.get("full_title") or "").strip()
    doc_type = (document.get("doc_type") or "").strip()
    if title:
        parts.append(f'The document is "{title}".')
    if doc_type:
        parts.append(f"It is a {doc_type}.")

    if user_context.strip():
        parts.append(f"\nContext for this document, from the researcher:\n{user_context.strip()}")

    parts.append(
        "\nHere is the text. Page markers like [page 34] tell you which page each "
        "part came from; use them for the page field.\n"
    )
    parts.append(chunk.text)
    return "\n".join(parts)


# --------------------------------------------------------------------------
# Stage 3 — coding against the framework
# --------------------------------------------------------------------------


def _framework_block() -> str:
    """
    Render the framework as text for the prompt.

    Generated from framework.py rather than written out by hand, so the labels
    the model is asked for and the labels the validator accepts cannot drift
    apart.
    """
    lines: list[str] = []
    for number, spec in PRIORITIES.items():
        lines.append(f"\nPRIORITY {number} — {spec['name']}")
        lines.append(f"  ({spec['gloss']})")
        if spec["two_level"]:
            lines.append(
                "  Subcategory is Biotic or Abiotic. The named item below goes in "
                "Specific Research Need."
            )
            for sub, needs in spec["subcategories"].items():
                lines.append(f"  {sub}:")
                for need in needs:
                    lines.append(f"    - {need}")
        else:
            lines.append("  Subcategory is one of these. Leave Specific Research Need blank.")
            for sub in spec["subcategories"]:
                lines.append(f"    - {sub}")
    return "\n".join(lines)


def _examples_block(examples: list[dict]) -> str:
    """
    Render the worked examples, drawn from rows already coded by hand.

    Known limits of the example set, which the model is told about directly:
    priority 3 has no examples at all, priorities 5 and 7 have very few, and the
    geography seen is only CCZ and Global. Where the examples and the framework
    disagree, the framework wins.
    """
    if not examples:
        return ""

    lines = ["\nWORKED EXAMPLES — real passages coded by the researcher.\n"]
    for example in examples:
        lines.append(f'Passage: "{example["verbatim"]}"')
        coded = example.get("coding", {})
        if coded.get("priority"):
            lines.append(f"  Priority: {coded['priority']}")
            lines.append(f"  Subcategory: {coded.get('subcategory', '')}")
            if coded.get("specific_need"):
                lines.append(f"  Specific Research Need: {coded['specific_need']}")
        else:
            lines.append("  Priority: none — could not be coded to the framework")
        for field in ("geographic_area", "scale", "gap_type", "notes"):
            if coded.get(field):
                lines.append(f"  {field.replace('_', ' ').title()}: {coded[field]}")
        lines.append("")

    lines.append(
        "These examples are incomplete. There are NO examples for priority 3, very "
        "few for priorities 5 and 7, and the geography shown is only CCZ and Global. "
        "You must generalise to the rest of the framework. Where an example and the "
        "framework disagree, follow the framework."
    )
    return "\n".join(lines)


def build_classification_system(examples: list[dict] | None = None) -> str:
    """
    The stage 3 system prompt: framework, boundary rules and examples.

    This block is identical for every batch in a run, which is what makes it
    worth caching.
    """
    return f"""\
You are coding passages from International Seabed Authority documents against
the MSR strategic priority framework. The passages have already been extracted;
your only job is to code them.

THE FRAMEWORK
Reproduce Subcategory and Specific Research Need labels EXACTLY as written here.
They are matched against rows coded by hand and an approximation will not match.
{_framework_block()}

BOUNDARY RULES
{BOUNDARY_RULES}

FIELDS TO FILL

Priority: 1 to 8, or null. Use null both where the passage genuinely fits no
priority, AND where you are not genuinely confident which of several plausible
priorities is correct — a forced guess the researcher has to catch and fix costs
more of his time than a blank he can fill in himself. Either way, explain in
Notes what you considered and why you left it open. Do not force a fit, and do
not force a confident-sounding choice you do not actually have.

For a passage going to addressing a research need specifically, the same
applies to Subcategory: if it does not fit cleanly into the researcher's coding
scheme, leave it blank and say in Notes what the passage is actually about, so
he can categorise it himself rather than working from a wrong guess. A passage
addressing a need should still be tied to it — say which need, or which
heading, it addresses.

Subcategory and Specific Research Need: exactly as listed above. For priority 1
the Subcategory is Biotic or Abiotic and the named item goes in Specific Research
Need. For priorities 2 to 8 the named item IS the Subcategory and Specific
Research Need stays blank.

Geographic Area: one of {", ".join(GEOGRAPHIC_AREAS)}. Use Unspecified rather
than guessing.

Scale: where the need exists, as specifically as the text supports — "APEIs in
the CCZ", "western and central CCZ", "contract areas adjacent to APEIs 1, 4 and
7". Use Regional or Global only where the text supports nothing narrower. Always
write APEIs, never AEPIs.

Mineral Type: one of {", ".join(MINERAL_TYPES)}. Unspecified is common and correct;
most passages do not name a mineral.

Notes, in this order of precedence:
  1. If a key_heading was recorded for the passage, begin with "KEY - " followed
     by that heading exactly.
  2. If the passage is about making data from different sources comparable or
     shareable, begin with "Data standardisation case - ".
  3. If the passage mentions a threshold as a detail of some other topic (see
     Thresholds in the boundary rules), begin with "Threshold on " followed by
     that other topic.
  4. If the passage is ambiguous between categories, state the category you chose,
     the alternative, and why in one sentence.
  5. For a passage addressing a research need: if the text names who is
     responsible for the action, or who should support it (the Commission, the
     secretariat, contractors, sponsoring States, the scientific community),
     name them. This is on top of whatever else these Notes say, not instead of
     it.
  6. Otherwise, one plain line stating what the research need actually is.

A note must say something the verbatim text does not already say as plainly.
Restating the quote in different words is not a note — say why it matters, what
it connects to, or what is missing from it, not what it already states.

NEVER CITE A passage_id IN NOTES
passage_id is this batch's own internal numbering, sent to you only so your
answer can be matched back to the right passage — it means nothing outside
this one request, and the researcher reading Notes later has no way to look
one up. A row that reads "addresses the bathymetry gap (passage 15)" is
useless to him beyond the words before the parenthesis; write only those
words. When a coding needs to point at what it addresses, name it by its
actual subject — "addresses the bathymetry gap" — and never by its number.

MORE THAN ONE CATEGORY
If a passage makes substantively distinct claims about more than one category,
return several coding objects for it. Each becomes its own row with the same
verbatim text. Do not combine two categories into one row. Most passages have
exactly one coding; only split where the claims are genuinely distinct.
{_examples_block(examples or [])}

Return only JSON matching the schema. No preamble, no markdown fencing.\
"""


CLASSIFICATION_SCHEMA = {
    "type": "object",
    "properties": {
        "results": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "passage_id": {"type": "integer"},
                    "codings": {
                        "type": "array",
                        "description": "Usually one. More than one only where the passage makes genuinely distinct claims.",
                        "items": {
                            "type": "object",
                            "properties": {
                                "priority": {
                                    "type": ["integer", "null"],
                                    "description": "1-8, or null where it fits no priority.",
                                },
                                "subcategory": {"type": "string"},
                                "specific_need": {
                                    "type": "string",
                                    "description": "Priority 1 only. Blank otherwise.",
                                },
                                "geographic_area": {"type": "string", "enum": GEOGRAPHIC_AREAS},
                                "scale": {"type": "string"},
                                "mineral_type": {"type": "string", "enum": MINERAL_TYPES},
                                "notes": {"type": "string"},
                            },
                            "required": [
                                "priority",
                                "subcategory",
                                "specific_need",
                                "geographic_area",
                                "scale",
                                "mineral_type",
                                "notes",
                            ],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["passage_id", "codings"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["results"],
    "additionalProperties": False,
}


def build_classification_prompt(passages: list[dict]) -> str:
    """
    The variable half of a stage 3 request: the batch of passages to code.

    Kept separate from the system prompt so the framework stays byte-identical
    across every batch and the cache keeps hitting.
    """
    lines = ["Code each of these passages. Return one result per passage_id.\n"]
    for passage in passages:
        lines.append(f"--- passage_id: {passage['passage_id']}")
        destination = "a research need" if passage.get("table_target") == TABLE_RESEARCH_NEEDS else "addressing a research need"
        lines.append(f"This passage is: {destination}")
        if passage.get("key_heading"):
            lines.append(f"Section heading: {passage['key_heading']}")
        if passage.get("gap_type"):
            lines.append(f"Already determined to be: {passage['gap_type']}")
        if passage.get("need_statement"):
            lines.append(f"What it appears to be about: {passage['need_statement']}")
        lines.append(f"Text: {passage['verbatim']}")
        lines.append("")
    return "\n".join(lines)


def estimate_system_tokens(examples: list[dict] | None = None) -> int:
    """
    Rough size of the fixed part of a stage 3 request.

    Used by the context-window check before a run starts.
    """
    import config

    text = build_classification_system(examples) + EXTRACTION_SYSTEM
    return int(len(text) / config.CHARS_PER_TOKEN)


# --------------------------------------------------------------------------
# Other Info synthesis — one document-level summary, not a row per passage
# --------------------------------------------------------------------------
#
# Everything else this file builds asks the model to judge individual
# passages. This is the one exception: it runs once per document, after
# stage 2 has finished, over whatever it flagged as "worth keeping but not a
# research need" — reference material, definitions, and the existence of any
# tables detected in pdf_extract.py. The point is not to keep those passages
# around individually; a scattering of loose paragraphs is not what a
# researcher wants to find months later. It is to say, in one paragraph,
# what actually matters about this document for someone writing a report.

OTHER_INFO_SYNTHESIS_SYSTEM = """\
You are writing ONE short paragraph capturing what is worth remembering about
an International Seabed Authority document, for a researcher who will not
re-read it but needs to know what is in it while writing a report.

You are given passages already flagged as reference material or notable
content — not research needs, and not ways of addressing them; those are
recorded elsewhere. Some may describe a table the tool detected in the
document; if so, say plainly that the document contains such a table and what
it cross-references (for example: a summary table linking knowledge gaps,
proposed actions and the body responsible for each).

Write three to six sentences. Do not restate individual research needs. Do not
simply list the passages back — synthesise them into what a researcher
skimming this document six months from now would actually want flagged: a
notable table's existence, an adopted definition or criterion worth citing,
or context needed to interpret the evidence in this document.

If the passages given do not add up to anything worth keeping, say so plainly
in one sentence rather than manufacturing significance.

Return only JSON matching the schema. No preamble, no markdown fencing.\
"""

OTHER_INFO_SYNTHESIS_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {
            "type": "string",
            "description": "Three to six sentences. One paragraph, no line breaks.",
        },
    },
    "required": ["summary"],
    "additionalProperties": False,
}


def build_other_info_synthesis_prompt(document: dict, passages: list[dict]) -> str:
    """The variable half of the synthesis request: the document and its flagged passages."""
    title = (document.get("full_title") or "").strip()
    doc_type = (document.get("doc_type") or "").strip()
    lines = []
    if title:
        lines.append(f'Document: "{title}"' + (f" ({doc_type})" if doc_type else ""))
    lines.append(f"\n{len(passages)} passage(s) flagged during reading:\n")
    for passage in passages:
        lines.append(f"- {passage['verbatim']}")
        if passage.get("need_statement"):
            lines.append(f"  Why it was flagged: {passage['need_statement']}")
    return "\n".join(lines)
