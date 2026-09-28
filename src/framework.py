"""
The MSR coding framework, held as data in one place.

Both the classification prompt and the validator read from here, so the labels
the model is asked to use and the labels checked on the way into the database
can never drift apart.

Labels are reproduced exactly as they appear in the workbook, because they are
matched against rows that have already been coded by hand. Three of them are
marked new: they are used in the framework but are not yet in the workbook's
Lists tab, so pasted rows carrying them will fail Excel's data validation until
that tab is extended.

The full prose definitions live in docs/READ_ME_updated.md. What is here is
what the code needs: the labels, their structure, and the boundary rules.
"""

from typing import Optional

# --------------------------------------------------------------------------
# The Excel dropdown tokens
# --------------------------------------------------------------------------
# The MSR Strategic Priority cells in the workbook do NOT hold readable
# sentences. They hold these underscored tokens, which Excel uses as defined
# names so the Subcategory dropdown can resolve against them with INDIRECT.
# Paste a readable sentence into that column and the dependent dropdown breaks.
#
# So: the table on screen shows the readable name, and the clipboard emits the
# token. These strings are copied character for character out of the Lists tab
# and must not be tidied — the doubled underscores stand in for commas, and the
# hyphens in "deep-sea" have become underscores. Both are correct.

PRIORITY_TOKENS = {
    1: "_1._Advancing_scientific_knowledge_and_understanding_of_deep_sea_ecosystems__including_biodiversity_and_ecosystem_functions__in_the_Area.",
    2: "_2._Standardizing_and_innovating_methodologies_for_deep_sea_biodiversity_assessment__including_taxonomic_identification_and_description__in_the_Area.",
    3: "_3._Facilitating_technology_development_for_activities_in_the_Area__including_ocean_observation_and_monitoring.",
    4: "_4._Enhancing_scientific_knowledge_and_understanding_of_potential_impacts_of_activities_in_the_Area",
    5: "_5._Promoting_dissemination__exchange_and_sharing_of_scientific_data_and_deep_sea_research_outputs_and_increasing_deep_sea_literacy",
    6: "_6._Strengthening_deep_sea_scientific_capacity_of_ISA_Members__in_particular_developing_States",
    7: "_7._Understanding_the_social_and_economic_challenges_and_impacts_of_deep_seabed_resulting_from_externalities_relating_to_deep_seabed_mining.",
    8: "_8._The_regulatory_and_management_outputs_that_need_to_be_produced_to_inform_monitoring_after_implementation",
}

# --------------------------------------------------------------------------
# The eight priorities
# --------------------------------------------------------------------------
# Priority 1 is the odd one out: its Subcategory is Biotic or Abiotic, and the
# named item goes in the Specific Research Need column. For priorities 2 to 8
# the named item IS the Subcategory, and Specific Research Need stays blank.

PRIORITIES = {
    1: {
        "name": "Advancing scientific knowledge and understanding of deep-sea ecosystems, including biodiversity and ecosystem functions, in the Area",
        "short": "Ecosystem function and biodiversity",
        "gloss": "The deep-sea system as it exists. Baseline science, independent of mining.",
        "two_level": True,
        "subcategories": {
            "Biotic": [
                "Life Histories",
                "Evolutionary history",
                "Connectivity",
                "Species taxonomy",
                "Ecosystems functions",
                "Microbial ecology",
                "Key indicator species",
                "Biodiversity",
                "Genetics and DNA",
                "Pelagic ecosystems",
            ],
            "Abiotic": [
                "Bathymetry",
                "Seabed and sediment properties",
                "Oceanographic and hydrodynamic setting",
                "Natural disturbance regimes",
            ],
        },
    },
    2: {
        "name": "Standardizing and innovating methodologies for deep-sea biodiversity assessment, including taxonomic identification and description, in the Area",
        "short": "Methods of biodiversity assessment",
        "gloss": "Methodologies for biodiversity assessment only.",
        "two_level": False,
        "subcategories": [
            "Genetic and eDNA methods",
            "Morphological Taxonomic",
            "Image analysis",
            "Reference collections and sample archiving methodology",
            "Sampling and survey design methods",
            "AI modelling",
        ],
    },
    3: {
        "name": "Facilitating technology development for activities in the Area, including ocean observation and monitoring",
        "short": "Technological development",
        "gloss": "Technology development for any purpose other than biodiversity assessment.",
        "two_level": False,
        "subcategories": [
            "Ocean observation, communication and monitoring",
            "Autonomy, automation and robotics",
            "Resource estimation and subsurface characterization technology",
            "Machine learning and artificial intelligence",
            "Mining and metal processing",
            "Cross-sectoral collaboration between land and ocean mining",
        ],
    },
    4: {
        "name": "Enhancing scientific knowledge and understanding of potential impacts of activities in the Area",
        "short": "Impacts of activities in the Area",
        "gloss": "Pressures acting on the system, from mining and from other sources.",
        "two_level": False,
        "subcategories": [
            "Removal of resources",
            "Behaviour of plumes",
            "Contaminant release and toxicity",
            "Carbon cycle interactions",
            "Noise and vibration",
            "Light",
            "How ecosystems respond to disturbance",
            "DSM impact on pelagic ecosystems",
            "Transboundary impacts",
            "Cumulative impacts",
            "Climate change and deep-sea ecosystems",
            "Other pollution",
        ],
    },
    5: {
        "name": "Promoting dissemination, exchange and sharing of scientific data and deep-sea research outputs and increasing deep-sea literacy",
        "short": "Sharing of research and outputs",
        "gloss": "Sharing scientific research and outputs.",
        "two_level": False,
        # "Data standardisation" was proposed as a fifth label here and
        # deliberately NOT adopted: 158 rows have already been coded without it,
        # and a category that exists for some rows and not others makes the
        # analysis harder than having no category at all. Passages about common
        # formats, vocabularies and intercalibration are coded to "Enhancing
        # transparency of data and research" and marked in Notes, so they can be
        # split out later by re-running stage 3 — no PDFs need re-reading.
        "subcategories": [
            "Deep-sea literacy",
            "Underwater cultural heritage",
            "Public and private partnerships",
            "Enhancing transparency of data and research",
            "Traditional/Indigenous Knowledge",
        ],
    },
    6: {
        "name": "Strengthening deep-sea scientific capacity of ISA Members, in particular developing States",
        "short": "Capacity building of developing States",
        "gloss": "Building the scientific capacity of developing States.",
        "two_level": False,
        "subcategories": [
            "Training programs",
            "Technology transfer",
            "Women's empowerment",
            "Promoting international cooperation of relevant stakeholders",
            "Capacity building",
        ],
    },
    7: {
        "name": "Understanding the social and economic challenges and impacts resulting from externalities relating to deep-seabed mining",
        "short": "Socioeconomic impacts of mining",
        "gloss": "Socioeconomic consequences of mining.",
        "two_level": False,
        "subcategories": [
            "Future mineral demand",
            "Revenue sharing",
            "Mining financial viability",
            "Socioeconomic impacts",
            "Non-market and existence values",
            "Lifecycle assessment",
        ],
    },
    8: {
        "name": "The regulatory and management outputs that need to be produced to implement and monitor the regulatory framework",
        "short": "Implementation and management methodology",
        "gloss": "The regulatory and management outputs science must produce.",
        "two_level": False,
        # Confirmed against the Lists tab, 31 August 2026. Note that
        # "APEIs effectiveness" and "APEIs management" were merged into a single
        # label here. Seven rows coded earlier still use the two separate
        # values; see LEGACY_SUBCATEGORY_SYNONYMS below.
        "subcategories": [
            "Compliance and monitoring",
            "APEIs effectiveness and management",
            "Environmental thresholds and limits",
            "Standards and Guidelines",
        ],
    },
}

# Labels that appear in rows coded before the framework settled, mapped to the
# label now in use. The tool never writes the old values; this exists so that
# comparing new output against the 158 hand-coded rows lines up correctly, and
# so a stray old label coming back from the model is corrected rather than
# flagged as unrecognised.
#
# The APEIs merge is the live case: seven existing rows use the two separate
# labels (four "APEIs effectiveness", three "APEIs management") and will not
# match new rows until they are updated in the workbook by hand.
LEGACY_SUBCATEGORY_SYNONYMS = {
    "apeis effectiveness": "APEIs effectiveness and management",
    "apeis management": "APEIs effectiveness and management",
    "aepis effectiveness": "APEIs effectiveness and management",
    "aepis management": "APEIs effectiveness and management",
    "genetics": "Genetics and DNA",  # one existing row is coded this way
}

# Labels used by the framework that are not in the workbook's Lists tab. Rows
# carrying one of these would fail Excel data validation on paste.
#
# Empty as of 31 August 2026: "Environmental thresholds and limits" and
# "APEIs management" were added to Lists!A91 and A92 with the priority 8 defined
# name extended to $A$92, and "Data standardisation" was not adopted at all.
# If a label is ever added here again, extend the Lists tab at the same time.
#
# Two more added 28 September 2026, at Luca's direction: "Traditional/
# Indigenous Knowledge" (P5) and "Standards and Guidelines" (P8). Flagged
# here rather than assumed already present in the Lists tab — remove each
# once its dropdown entry is confirmed added there, the same way the two
# above were resolved.
LABELS_NOT_YET_IN_LISTS: set[str] = {
    "Traditional/Indigenous Knowledge",
    "Standards and Guidelines",
}

# --------------------------------------------------------------------------
# Controlled vocabularies
# --------------------------------------------------------------------------

GEOGRAPHIC_AREAS = [
    "CCZ",
    "Northern Mid-Atlantic Ridge",
    "Northwest Pacific",
    "Indian Ocean",
    "Global",
    "Unspecified",
]

# Wordings found elsewhere in the workbook, mapped to the standard above.
GEOGRAPHY_SYNONYMS = {
    "nmar": "Northern Mid-Atlantic Ridge",
    "north mar": "Northern Mid-Atlantic Ridge",
    "northern mar": "Northern Mid-Atlantic Ridge",
    "mid-atlantic ridge": "Northern Mid-Atlantic Ridge",
    "north atlantic ridge": "Northern Mid-Atlantic Ridge",
    "north west pacific": "Northwest Pacific",
    "global/cross-cutting": "Global",
    "n/a": "Unspecified",
}

MINERAL_TYPES = [
    "Polymetallic Nodules",
    "Polymetallic Sulphides",
    "Cobalt-rich Ferromanganese Crusts",
    "All",
    "Unspecified",
]

# Older wordings for the same minerals, mapped to the standard above.
MINERAL_SYNONYMS = {
    "ferromanganese crusts": "Cobalt-rich Ferromanganese Crusts",
    "cobalt-rich crusts": "Cobalt-rich Ferromanganese Crusts",
    "cobalt rich crusts": "Cobalt-rich Ferromanganese Crusts",
    "polymetallic sulphide deposits": "Polymetallic Sulphides",
    "polymetallic sulfides": "Polymetallic Sulphides",
    "polymetallic nodule": "Polymetallic Nodules",
    "n/a": "Unspecified",
}

GAP_TYPES = ["Explicit", "Implicit"]

# The three destinations. Every extracted passage goes to exactly one.
TABLE_RESEARCH_NEEDS = "research_needs"
TABLE_ADDRESSING = "addressing_research_needs"
TABLE_OTHER_INFO = "other_info"

TABLES = {
    TABLE_RESEARCH_NEEDS: "Research Needs",
    TABLE_ADDRESSING: "Addressing Research Needs",
    TABLE_OTHER_INFO: "Other Info",
}

# --------------------------------------------------------------------------
# Boundary rules
# --------------------------------------------------------------------------
# Sent verbatim with every classification request. These are the calls that get
# made wrongly most often, so they are stated as contrasting pairs rather than
# as definitions.

BOUNDARY_RULES = """\
P1 vs P4. P1 covers the deep-sea system as it exists — baseline science
independent of mining. P4 covers pressures acting on that system, whether from
mining or from other sources. "More baseline surveys of benthic biodiversity are
needed" is P1. "How sediment plumes affect benthic biodiversity is unknown" is P4.

P4 vs P8. P4 is the underlying science needed to understand an impact. P8 is the
regulatory or management output that science must produce. "More information on
noise impacts on fauna is needed" is P4. "Minimum noise threshold values need to
be established" is P8.

Climate change within P4. Effects of climate change on deep-sea ecosystems go to
P4, Climate change and deep-sea ecosystems. Climate change described as one
stressor combining with mining goes to P4, Cumulative impacts.

P1 vs P2 — the most common real confusion, seen most often on taxonomy,
sampling coverage and eDNA passages. Ask what is actually missing: knowledge
of the ecosystem itself, or a working method to study it. "Most species
collected are undescribed" and "sampling has only covered the eastern part of
the region, so the west is unknown" are both P1, Species taxonomy or
Biodiversity — the missing thing is what exists or where, regardless of why
it is missing. "Inconsistent sieve mesh sizes make comparing samples across
studies unreliable" and "no reference barcode library exists to match eDNA
reads to known species" are P2, Morphological Taxonomic or Genetic and eDNA
methods — the missing thing is the tool or technique working well enough to
produce an answer at all, independent of what that answer would be. The same
word — "under-sampled" — appears on both sides of this line; what decides it
is whether the sentence is complaining about the METHOD or reporting a gap IN
WHAT IS KNOWN using whatever method exists. When genuinely unclear, P1 is the
safer default: it is the broader category, and elevating a real knowledge gap
to a methods complaint loses more than the reverse.

P2 vs P3 scope. P2 covers methodologies for biodiversity assessment only. Any
technology or method for a non-biodiversity purpose is P3.

AI and machine learning — three-way rule. AI used to identify species or analyse
biodiversity data is P2, AI modelling. AI used to estimate resource abundance or
characterise the subsurface is P3, Resource estimation and subsurface
characterization technology. All other AI and machine learning development for
activities in the Area is P3, Machine learning and artificial intelligence.

P4 vs P7 on lifecycle. Environmental impacts occurring in the Area are P4.
Comparative accounting across the full production chain, used to weigh
deep-seabed against terrestrial sources, is P7, Lifecycle assessment.

Biodiversity vs Ecosystems functions within P1 Biotic. Use Biodiversity where the
need concerns what life is present and in what quantity. Use Ecosystems functions
where the need concerns what that life does.

Data standardisation is not a category. There is no subcategory for common
formats, vocabularies or intercalibration. Where a passage is about making data
from different sources comparable or shareable, code it P5, Enhancing
transparency of data and research, and begin the Notes with "Data standardisation
case —" so these can be found together later. Where the passage is instead about
how data are collected in the first place, it is P2, Sampling and survey design
methods.

Geographic Area vs Scale. Geographic Area is the coarse controlled value from the
fixed list. Scale is the finest location the text actually supports, written
freely — "APEIs in the CCZ", "western and central CCZ", "contract areas adjacent
to APEIs 1, 4 and 7". Use Regional or Global for Scale only where the text
supports nothing narrower. Always write APEIs, never AEPIs.

Thresholds. A threshold is usually a detail belonging to some other topic, not a
topic of its own. Where the text mentions a threshold in service of a
substantive point, code that substantive point and add a Notes line flagging the
detail — a passage saying thresholds are needed to evaluate and control mining
impacts is P4, Cumulative impacts, noted "Threshold on impact of mining
activities". Only use Environmental thresholds and limits itself when
establishing a genuine THRESHOLD — a numeric limit or trigger value — IS the
passage's whole subject, with nothing else being the point of the passage and
so no other topic to reassign it to.

Thresholds vs criteria. These are not the same thing, and "criteria" is not a
softer way of saying "thresholds". A threshold is a numeric limit or trigger
value. Criteria for evaluating or classifying something — whether a site
qualifies for a protected designation, whether a habitat counts as sensitive —
are a qualitative, administrative determination, not a quantity, even when the
text calls them "criteria" the same way it might describe a threshold. A
passage about developing criteria to decide whether a site qualifies for some
protective status names no quantity at all and is not Environmental
thresholds and limits — code it under whatever the underlying determination
is really about (APEIs effectiveness and management, most often), not under
thresholds merely because the word "criteria" appears in both.\
"""


# --------------------------------------------------------------------------
# Lookups
# --------------------------------------------------------------------------


def canonical(value: str) -> str:
    """
    Flatten a label for comparison purposes.

    Needed because the workbook's own labels are not always clean. Cell A89 of
    the Lists tab holds "Compliance and monitoring" followed by a non-breaking
    space, which looks identical on screen but is a different string. Matching
    on the raw text would report a perfectly good label as unrecognised.

    Non-breaking spaces become ordinary ones, runs of whitespace collapse, and
    case is ignored.
    """
    return " ".join(value.replace("\xa0", " ").split()).casefold()


def all_subcategories(priority: int) -> list[str]:
    """Every valid Subcategory label for a priority.

    For priority 1 that is just Biotic and Abiotic; for the rest it is the list
    of named items.
    """
    spec = PRIORITIES[priority]
    if spec["two_level"]:
        return list(spec["subcategories"].keys())
    return list(spec["subcategories"])


def all_specific_needs(priority: int) -> list[str]:
    """Every valid Specific Research Need label for a priority.

    Only priority 1 has any; every other priority leaves that column blank.
    """
    spec = PRIORITIES[priority]
    if not spec["two_level"]:
        return []
    return [need for needs in spec["subcategories"].values() for need in needs]


def priority_from_token(token: str) -> Optional[int]:
    """Turn an Excel dropdown token back into a priority number."""
    for number, known in PRIORITY_TOKENS.items():
        if known == token:
            return number
    return None


def token_for_priority(priority: Optional[int]) -> str:
    """The Excel dropdown token for a priority, or blank if it is uncoded."""
    if priority is None:
        return ""
    return PRIORITY_TOKENS.get(priority, "")


def readable_name(priority: Optional[int]) -> str:
    """The readable priority name shown on screen, numbered for easy scanning."""
    if priority is None:
        return ""
    return f"{priority}. {PRIORITIES[priority]['name']}"


def find_priority_for_subcategory(subcategory: str) -> Optional[int]:
    """Which priority a Subcategory label belongs to, if it is unambiguous.

    Used to catch the case where the model names a real label but files it under
    the wrong priority. Biotic and Abiotic are skipped because they only ever
    belong to priority 1 and would match nothing else anyway.
    """
    needle = canonical(subcategory)
    for number, spec in PRIORITIES.items():
        if spec["two_level"]:
            continue
        for label in spec["subcategories"]:
            if canonical(label) == needle:
                return number
    return None
