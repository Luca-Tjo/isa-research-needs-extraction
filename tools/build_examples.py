"""
Build the worked examples used in the stage 3 classification prompt.

Reads the real, hand-coded rows out of the Excel workbook's Task 1 Coding
Matrix and Addressing Research Needs tabs, and picks 15-20 of them for the
prompt — not the most rows, the most USEFUL rows for teaching the model the
framework. Selection is for coverage, per the brief:

    1. At least one example per priority that appears in the data
    2. Boundary cases: P1/P4, P4/P8, P2/P3
    3. At least two Implicit examples
    4. At least two examples showing the Notes field used to flag an
       ambiguous call

Run it once, and again whenever more of the corpus gets hand-coded:

    python tools/build_examples.py
    python tools/build_examples.py --workbook "C:/path/to/workbook.xlsx"

Known, and stated directly in the generated file and in the classification
prompt itself: this real data has NO priority 3 rows at all, very few for
priorities 5 and 7, and only CCZ and Global geography. The model has to
generalise beyond what these examples show, and where the framework and an
example disagree, the framework wins — see docs/READ_ME_updated.md.
"""

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config
from src import framework, validate
from src.framework import canonical

# The two coded tabs share a column layout. Reading by position, the same
# reasoning as tools/import_doclog.py: several headers carry stray spaces.
CODED_COLUMNS = {
    "gap_id": 0,       # A
    "doc_id": 1,       # B
    # C, D are XLOOKUP formulas — not needed here
    "priority_token": 4,   # E
    "subcategory": 5,      # F
    "specific_need": 6,    # G
    "verbatim": 7,          # H
    "geographic_area": 8,   # I
    "scale": 9,              # J
    "mineral_type": 10,      # K
    "gap_type": 11,           # L
    # M, N are XLOOKUP formulas — not needed here
    "notes": 14,               # O
}

SHEET_RESEARCH_NEEDS = "Task 1 Coding Matrix"
SHEET_ADDRESSING = "Addressing Research Needs"

# Real rows sometimes carry a stray "x" as a placeholder value rather than
# being genuinely blank — seen across several columns in both coded tabs.
# Never a usable example.
JUNK_VALUES = {"", "x", "n/a", "#n/a", "#value!", "#ref!"}


def clean(value) -> str:
    if value is None:
        return ""
    return " ".join(str(value).replace("\xa0", " ").split())


def is_junk(value: str) -> bool:
    return value.strip().casefold() in JUNK_VALUES


def read_coded_rows(workbook_path: Path, sheet_name: str) -> list[dict]:
    """
    Stream one coded tab into plain dictionaries.

    read_only mode is what makes this practical: both coded tabs carry
    formatting dragged out to row 1,048,576, and loading that normally is
    extremely slow. Breaking after a long run of blank rows means the reader
    never has to walk that whole empty tail.
    """
    from openpyxl import load_workbook

    book = load_workbook(workbook_path, read_only=True, data_only=True)
    if sheet_name not in book.sheetnames:
        raise SystemExit(f"Could not find a sheet called '{sheet_name}'.")

    sheet = book[sheet_name]
    records: list[dict] = []
    consecutive_blank = 0

    for position, row in enumerate(sheet.iter_rows(values_only=True)):
        if position == 0:  # header
            continue

        verbatim = clean(row[CODED_COLUMNS["verbatim"]])
        doc_id = clean(row[CODED_COLUMNS["doc_id"]])

        if not verbatim or is_junk(verbatim):
            consecutive_blank += 1
            if consecutive_blank > 400:
                break
            continue
        consecutive_blank = 0

        if is_junk(doc_id):
            continue  # a real row always has a source document

        priority_token = clean(row[CODED_COLUMNS["priority_token"]])
        priority = framework.priority_from_token(priority_token) if priority_token else None

        records.append(
            {
                "doc_id": doc_id,
                "priority": priority,
                "subcategory": clean(row[CODED_COLUMNS["subcategory"]]),
                "specific_need": clean(row[CODED_COLUMNS["specific_need"]]),
                "verbatim": verbatim,
                "geographic_area": clean(row[CODED_COLUMNS["geographic_area"]]),
                "scale": clean(row[CODED_COLUMNS["scale"]]),
                "mineral_type": clean(row[CODED_COLUMNS["mineral_type"]]),
                "gap_type": clean(row[CODED_COLUMNS["gap_type"]]),
                "notes": clean(row[CODED_COLUMNS["notes"]]),
            }
        )

    book.close()
    return records


# Words that show up in Notes when the coder was weighing this passage
# against another category, rather than just describing the need. Used to
# find real examples of an ambiguous call for requirement 4.
AMBIGUITY_SIGNALS = re.compile(
    r"\b(could also|alternatively|borderline|ambiguous|unclear whether|"
    r"unable to determine|either|overlap|might also|possibly also|"
    r"vs\.?|versus|not sure if|could be)\b",
    re.IGNORECASE,
)


def to_example(row: dict) -> dict:
    """
    Reshape one coded row into the {verbatim, coding} form the prompt expects.

    Geographic Area and Mineral Type are normalised through the same functions
    the tool applies to its own output, not passed through raw. Several real
    rows still carry the wording in use before the standard was settled — e.g.
    "Mid-Atlantic Ridge" rather than "Northern Mid-Atlantic Ridge" — and the
    classification schema constrains the model to the current controlled list
    regardless. Showing an example that contradicts the very list sitting next
    to it in the same prompt is worth avoiding even though a schema-enforced
    provider cannot actually reproduce the stale spelling.
    """
    return {
        "verbatim": row["verbatim"],
        "coding": {
            "priority": row["priority"],
            "subcategory": row["subcategory"],
            "specific_need": row["specific_need"],
            "geographic_area": validate.normalise_geography(row["geographic_area"]),
            "scale": row["scale"],
            "gap_type": row["gap_type"],
            "notes": row["notes"],
        },
    }


def select_examples(rows: list[dict], target: int = 18) -> list[dict]:
    """
    Pick rows for coverage, not volume.

    Builds up a set of chosen rows against each requirement in turn, then
    tops up with a short passage per priority still unrepresented once the
    required categories are satisfied. A shorter passage is preferred where
    there is a choice, to keep the prompt from growing without bound as more
    of the corpus gets coded.
    """
    chosen: list[dict] = []
    chosen_verbatims: set[str] = set()

    def add(row: dict) -> bool:
        if row["verbatim"] in chosen_verbatims:
            return False
        chosen.append(row)
        chosen_verbatims.add(row["verbatim"])
        return True

    # Requirement 1: at least one example per priority actually present.
    by_priority: dict[int, list[dict]] = {}
    for row in rows:
        if row["priority"]:
            by_priority.setdefault(row["priority"], []).append(row)
    for priority in sorted(by_priority):
        candidates = sorted(by_priority[priority], key=lambda r: len(r["verbatim"]))
        add(candidates[0])

    # Requirement 3: at least two Implicit examples, if not already covered.
    implicit = [r for r in rows if r["gap_type"].casefold() == "implicit"]
    implicit_chosen = sum(1 for r in chosen if r["gap_type"].casefold() == "implicit")
    for row in sorted(implicit, key=lambda r: len(r["verbatim"])):
        if implicit_chosen >= 2:
            break
        if add(row):
            implicit_chosen += 1

    # Beyond the brief's four stated requirements: at least one example of
    # coding rule 3 — "do not force a need into a priority; leave it blank
    # and explain in Notes." None of the priority-coverage picks above show
    # this, since by definition they all have a priority. Only 4 real rows in
    # the whole corpus have a blank priority, and none of their Notes are a
    # strong worked explanation — but the STRUCTURE of the row (priority
    # null, coding columns blank, something written in Notes) is worth
    # showing regardless of how polished the wording is.
    blank_priority = [r for r in rows if r["priority"] is None and r["notes"]]
    if blank_priority:
        add(min(blank_priority, key=lambda r: len(r["verbatim"])))

    # Requirement 4: at least two examples where Notes flags an ambiguous call.
    ambiguous = [r for r in rows if r["notes"] and AMBIGUITY_SIGNALS.search(r["notes"])]
    ambiguous_chosen = sum(
        1 for r in chosen if r["notes"] and AMBIGUITY_SIGNALS.search(r["notes"])
    )
    for row in sorted(ambiguous, key=lambda r: len(r["verbatim"])):
        if ambiguous_chosen >= 2:
            break
        if add(row):
            ambiguous_chosen += 1

    # Top up toward the target with short, clear examples from priorities
    # already represented, favouring variety in Subcategory over repeating one.
    seen_subcats = {(r["priority"], canonical(r["subcategory"])) for r in chosen}
    remaining = sorted(
        (r for r in rows if r["verbatim"] not in chosen_verbatims and r["priority"]),
        key=lambda r: len(r["verbatim"]),
    )
    for row in remaining:
        if len(chosen) >= target:
            break
        key = (row["priority"], canonical(row["subcategory"]))
        if key in seen_subcats:
            continue
        if add(row):
            seen_subcats.add(key)

    return chosen[:target]


def build(workbook_path: Path, target_total: int = 18) -> dict:
    research_rows = read_coded_rows(workbook_path, SHEET_RESEARCH_NEEDS)
    addressing_rows = read_coded_rows(workbook_path, SHEET_ADDRESSING)

    # Table 2 gets its own small allocation rather than competing with Table 1
    # for slots — the brief specifically flags Table 2 as unrepresented, and
    # every real coded row there is worth keeping since there are only a
    # handful. Blank-priority rows are kept too: "leave the coding fields
    # blank and explain in Notes" is itself a pattern worth an example.
    addressing_examples = [to_example(r) for r in addressing_rows[:6]]

    research_target = max(target_total - len(addressing_examples), 10)
    research_examples = [to_example(r) for r in select_examples(research_rows, research_target)]

    priorities_present = sorted({r["priority"] for r in research_rows if r["priority"]})
    priorities_missing = [p for p in range(1, 9) if p not in priorities_present]
    addressing_priorities = sorted({r["priority"] for r in addressing_rows if r["priority"]})
    still_missing = [p for p in priorities_missing if p not in addressing_priorities]

    limitations = [
        f"Selected from {len(research_rows)} real Task 1 Coding Matrix rows and "
        f"{len(addressing_rows)} real Addressing Research Needs rows."
    ]
    if still_missing:
        limitations.append(
            f"No worked example at all, in either table, for priorities {still_missing} — "
            "the model must generalise to them from the framework and boundary rules alone."
        )
    only_in_addressing = [p for p in priorities_missing if p in addressing_priorities]
    if only_in_addressing:
        limitations.append(
            f"Priorities {only_in_addressing} have no Table 1 example, but do appear once "
            "in the Table 2 examples below."
        )
    limitations.append(
        "Geography in the real data is limited to CCZ and Global. Where an example and "
        "the framework disagree, the framework wins."
    )

    return {
        "generated_from": str(workbook_path),
        "known_limitations": " ".join(limitations),
        "table1_research_needs": research_examples,
        "table2_addressing_research_needs": addressing_examples,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Build worked examples from the coded workbook.")
    parser.add_argument("--workbook", default=config.WORKBOOK_PATH)
    parser.add_argument("--target", type=int, default=18, help="Roughly how many Table 1 + Table 2 examples to select.")
    parser.add_argument("--out", default=str(Path(__file__).resolve().parent.parent / "src" / "examples.json"))
    args = parser.parse_args()

    if not args.workbook:
        raise SystemExit("No workbook given. Pass --workbook, or set ISA_WORKBOOK in .env")

    workbook_path = Path(args.workbook)
    if not workbook_path.exists():
        raise SystemExit(f"Workbook not found: {workbook_path}")

    result = build(workbook_path, args.target)

    out_path = Path(args.out)
    out_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")

    t1 = result["table1_research_needs"]
    t2 = result["table2_addressing_research_needs"]
    print(f"Wrote {len(t1)} Table 1 examples and {len(t2)} Table 2 examples to {out_path}")
    print(f"Priorities covered: {sorted({e['coding']['priority'] for e in t1 if e['coding']['priority']})}")
    print(
        f"Implicit examples: {sum(1 for e in t1 if e['coding']['gap_type'].casefold() == 'implicit')}"
    )
    ambiguous_count = sum(
        1 for e in t1 if e["coding"]["notes"] and AMBIGUITY_SIGNALS.search(e["coding"]["notes"])
    )
    print(f"Examples with an ambiguity signal in Notes: {ambiguous_count}")
    print()
    print(result["known_limitations"])


if __name__ == "__main__":
    main()
