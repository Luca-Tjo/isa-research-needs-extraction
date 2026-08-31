"""
Import the Task 1 Document Log from the Excel workbook into the database.

This is what makes the upload form fill itself in: type 0007 and the title,
type, date and Internal/External appear, because they were read from the log
rather than typed again. It is also where the confidential flag comes from —
26 of the 133 documents carry _Conf in the filename, and those are locked to
the local model.

Run it once at setup, and again whenever documents are added to the log:

    python tools/import_doclog.py
    python tools/import_doclog.py --workbook "C:/path/to/workbook.xlsx"

The workbook is only ever read, never written to.
"""

import argparse
import re
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config
from src import db

# The Document Log columns, by position. Reading by position rather than by
# header text because the headers carry stray spaces and a question mark
# ("Document Type ", "Internal or External?").
COLUMNS = {
    "doc_id": 0,             # A
    "name": 1,               # B
    "full_title": 2,         # C
    "isa_code": 3,           # D
    "date_published": 4,     # E
    "doc_type": 5,           # F
    "internal_external": 6,  # G
    "geographic_area": 7,    # H
    "notes": 8,              # I
}

SHEET_NAME = "Task 1 Document Log"

# Excel stores dates as a count of days from this point. 1899-12-30 rather than
# 1900-01-01 because Excel wrongly believes 1900 was a leap year, and the
# offset absorbs the error.
EXCEL_EPOCH = date(1899, 12, 30)


def excel_date(value) -> str:
    """
    Turn whatever is in the date cell into an ISO date string.

    The column holds a mixture: real dates, plain numbers where the cell was
    never formatted as a date, and occasional text. Anything unrecognisable
    comes back as an empty string rather than raising, because one odd date
    should not stop the other 132 documents importing.
    """
    if value is None or value == "":
        return ""
    if hasattr(value, "date"):  # a real datetime
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    try:
        return (EXCEL_EPOCH + timedelta(days=float(value))).isoformat()
    except (TypeError, ValueError):
        text = str(value).strip()
        return text if re.match(r"^\d{4}-\d{2}-\d{2}$", text) else ""


def clean(value) -> str:
    """
    Tidy a cell into a single-line string.

    35 of the 133 titles contain embedded newlines, which would break the
    tab-separated clipboard format when the rows are copied into Excel. They are
    flattened here, once, rather than being worked around later.
    """
    if value is None:
        return ""
    return " ".join(str(value).replace("\xa0", " ").split())


def is_confidential(filename: str, notes: str) -> bool:
    """
    Decide whether a document must stay on this laptop.

    The signal is _Conf in the filename, which is the convention already in use
    on SharePoint. The notes column is checked too, in case a document was
    flagged there instead.
    """
    haystack = f"{filename} {notes}".lower()
    return "_conf" in haystack or "confidential" in haystack


def read_log(workbook_path: Path) -> list[dict]:
    """Read every row of the Document Log into plain dictionaries."""
    from openpyxl import load_workbook

    # read_only because the two coding sheets are formatted out to row
    # 1,048,576 and loading them normally is extremely slow. data_only returns
    # the results of formulas rather than the formulas themselves.
    book = load_workbook(workbook_path, read_only=True, data_only=True)
    if SHEET_NAME not in book.sheetnames:
        raise SystemExit(
            f"Could not find a sheet called '{SHEET_NAME}'. "
            f"This workbook has: {', '.join(book.sheetnames)}"
        )

    sheet = book[SHEET_NAME]
    records: list[dict] = []

    for position, row in enumerate(sheet.iter_rows(values_only=True)):
        if position == 0:  # header
            continue
        if not row or row[COLUMNS["doc_id"]] in (None, ""):
            continue

        raw_id = clean(row[COLUMNS["doc_id"]])
        # The log has one stray non-numeric value in the ID column. Skip it
        # rather than importing a document called "tier".
        if not raw_id.isdigit():
            continue

        name = clean(row[COLUMNS["name"]])
        notes = clean(row[COLUMNS["notes"]])

        records.append(
            {
                "doc_id": db.normalise_doc_id(raw_id),
                "name": name,
                "full_title": clean(row[COLUMNS["full_title"]]),
                "isa_code": clean(row[COLUMNS["isa_code"]]),
                "date_published": excel_date(row[COLUMNS["date_published"]]),
                "doc_type": clean(row[COLUMNS["doc_type"]]),
                "internal_external": clean(row[COLUMNS["internal_external"]]),
                "geographic_area": clean(row[COLUMNS["geographic_area"]]),
                "notes": notes,
                "confidential": 1 if is_confidential(name, notes) else 0,
            }
        )

    book.close()
    return records


def main() -> None:
    parser = argparse.ArgumentParser(description="Import the Document Log into the database.")
    parser.add_argument(
        "--workbook",
        default=config.WORKBOOK_PATH,
        help="Path to the Excel workbook. Defaults to ISA_WORKBOOK in .env",
    )
    args = parser.parse_args()

    if not args.workbook:
        raise SystemExit(
            "No workbook given. Either pass --workbook, or set ISA_WORKBOOK in .env"
        )

    workbook_path = Path(args.workbook)
    if not workbook_path.exists():
        raise SystemExit(f"Workbook not found: {workbook_path}")

    db.init()
    records = read_log(workbook_path)
    for record in records:
        db.upsert_document(record)

    confidential = [r for r in records if r["confidential"]]
    undated = [r for r in records if not r["date_published"]]

    print(f"Imported {len(records)} documents from the log.")
    print(f"  {len(confidential)} marked confidential - these are locked to the local model.")
    if undated:
        ids = ", ".join(r["doc_id"] for r in undated[:8])
        print(f"  {len(undated)} have no usable date: {ids}")

    ids = sorted(r["doc_id"] for r in records)
    if ids:
        expected = {f"{n:04d}" for n in range(1, int(ids[-1]) + 1)}
        missing = sorted(expected - set(ids))
        if missing:
            print(f"  Gaps in the numbering: {', '.join(missing)}")


if __name__ == "__main__":
    main()
