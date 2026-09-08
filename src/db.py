"""
The local database. One SQLite file, holding everything the tool has extracted.

Five tables:

  documents   the document log imported from the Excel workbook, so typing a
              document ID fills in the title, type, date and so on
  runs        one row per processing job, with its progress
  passages    stage 2 output — the passages found, before any coding
  research_needs / addressing_research_needs / other_info
              stage 3 output — the coded rows shown in the three tabs

Keeping passages separate from coded rows is what lets the framework change
without re-reading a single PDF: stage 3 can be re-run over passages that are
already stored.

WAL mode is on, because a local Ollama job and a cloud job can be writing at the
same time. Without it the second writer gets "database is locked".
"""

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Iterator, Optional

import config
from src.framework import TABLE_ADDRESSING, TABLE_OTHER_INFO, TABLE_RESEARCH_NEEDS

# Serialises writes from the two lanes within this process. WAL handles the
# database side; this keeps our own transactions short and tidy.
_write_lock = threading.Lock()

CODED_TABLES = (TABLE_RESEARCH_NEEDS, TABLE_ADDRESSING)

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    doc_id            TEXT PRIMARY KEY,   -- four digits, e.g. "0007"
    name              TEXT,               -- filename on SharePoint
    full_title        TEXT,
    isa_code          TEXT,
    date_published    TEXT,               -- ISO date
    doc_type          TEXT,
    internal_external TEXT,
    geographic_area   TEXT,
    notes             TEXT,
    confidential      INTEGER DEFAULT 0   -- 1 when the filename carries _Conf
);

CREATE TABLE IF NOT EXISTS runs (
    run_id        TEXT PRIMARY KEY,
    doc_id        TEXT,
    pdf_name      TEXT,
    provider      TEXT,
    model         TEXT,
    lane          TEXT,        -- "cloud" or "local"
    status        TEXT,        -- queued, reading, extracting, classifying, done, failed, cancelled
    stage         TEXT,
    pages         INTEGER DEFAULT 0,
    chunks_total  INTEGER DEFAULT 0,
    chunks_done   INTEGER DEFAULT 0,
    passages_found INTEGER DEFAULT 0,
    rows_written  INTEGER DEFAULT 0,
    user_context  TEXT,
    message       TEXT,
    error         TEXT,
    started_at    TEXT,
    finished_at   TEXT,
    input_tokens  INTEGER DEFAULT 0,  -- running total, updated live as the run progresses
    output_tokens INTEGER DEFAULT 0,
    cached_tokens INTEGER DEFAULT 0,
    actual_cost   REAL DEFAULT 0.0    -- real dollars, from the provider's own reported usage -- never an estimate
);

CREATE TABLE IF NOT EXISTS passages (
    passage_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id            TEXT,
    doc_id            TEXT,
    table_target      TEXT,    -- research_needs | addressing_research_needs | other_info
    verbatim          TEXT,
    page              INTEGER,
    chunk_index       INTEGER,
    gap_type          TEXT,    -- Explicit | Implicit
    need_statement    TEXT,    -- one plain line on what the need actually is
    key_heading       TEXT,    -- section heading where the document calls these key
    scope_flag        TEXT,    -- set when the passage may have no bearing on the Area
    flags             TEXT,    -- JSON list of machine flags
    verbatim_verified INTEGER DEFAULT 0,
    classified        INTEGER DEFAULT 0,
    created_at        TEXT
);

CREATE INDEX IF NOT EXISTS idx_passages_run ON passages(run_id);
CREATE INDEX IF NOT EXISTS idx_passages_doc ON passages(doc_id);
CREATE INDEX IF NOT EXISTS idx_passages_todo ON passages(classified, table_target);
"""

# The two coded tabs share a schema exactly, so the definition is written once
# and created under both names.
CODED_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {name} (
    row_id            INTEGER PRIMARY KEY AUTOINCREMENT,
    passage_id        INTEGER,
    run_id            TEXT,
    gap_id            TEXT,     -- A: four digits, sequential within the document
    doc_id            TEXT,     -- B: the only key you actually type into Excel
    full_title        TEXT,     -- C: XLOOKUP in the workbook
    source_type       TEXT,     -- D: XLOOKUP in the workbook
    priority          INTEGER,  -- E: 1-8, or NULL where it could not be coded
    subcategory       TEXT,     -- F
    specific_need     TEXT,     -- G: priority 1 only
    verbatim          TEXT,     -- H
    geographic_area   TEXT,     -- I
    scale             TEXT,     -- J
    mineral_type      TEXT,     -- K
    gap_type          TEXT,     -- L
    internal_external TEXT,     -- M: XLOOKUP in the workbook
    date_of_source    TEXT,     -- N: XLOOKUP in the workbook
    notes             TEXT,     -- O
    page_start        INTEGER,  -- hidden: for tracing back to the PDF
    page_end          INTEGER,  -- hidden
    provider          TEXT,     -- hidden
    model             TEXT,     -- hidden
    verbatim_verified INTEGER DEFAULT 0,
    created_at        TEXT
);
CREATE INDEX IF NOT EXISTS idx_{name}_doc ON {name}(doc_id);
"""

# One row per document, by design — not one row per passage. An early version
# wrote a scattered row for every flagged passage, which for one real document
# produced eight loose paragraphs of uncertain value. What a researcher
# actually wants here is a synthesis: what does this document contain that is
# worth remembering, not caught elsewhere as a research need? doc_id is the
# primary key because of that "one row" rule, not four digits of habit — a
# second run of the same document REPLACES its row rather than adding another
# one, on every run, regardless of whether the coded tables were told to add
# alongside their existing rows or replace them (see db.upsert_other_info).
OTHER_INFO_SQL = """
CREATE TABLE IF NOT EXISTS other_info (
    doc_id      TEXT PRIMARY KEY,   -- B: "DOC ID"
    run_id      TEXT,
    summary     TEXT,      -- A: "Important passages to keep note of"
    provider    TEXT,
    model       TEXT,
    created_at  TEXT
);
"""


def _now() -> str:
    """Current time as an ISO string, so ordering is plain text sorting."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """
    Open the database with the settings the two-lane design needs.

    WAL lets a reader carry on while a writer works, and the busy timeout means
    a brief collision waits rather than failing outright.
    """
    conn = sqlite3.connect(config.DB_PATH, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init() -> None:
    """Create the tables. Safe to call on every start."""
    with connect() as conn:
        conn.executescript(SCHEMA)
        for name in CODED_TABLES:
            conn.executescript(CODED_TABLE_SQL.format(name=name))
        _migrate_other_info_table(conn)
        conn.executescript(OTHER_INFO_SQL)
        _migrate_runs_table(conn)


def _migrate_other_info_table(conn: sqlite3.Connection) -> None:
    """
    Drop the old per-passage other_info table, if this database still has one.

    Its shape changed outright — many rows keyed by an autoincrement row_id to
    one row keyed by doc_id — which an ALTER TABLE cannot express, unlike the
    plain column additions _migrate_runs_table handles. Safe to just drop:
    other_info is entirely derived from passages, which are untouched by this,
    so anything lost here comes back the next time each document is run.
    Detected by the presence of the old "passage" column, which the new shape
    does not have.
    """
    existing = {row["name"] for row in conn.execute("PRAGMA table_info(other_info)").fetchall()}
    if "passage" in existing:
        conn.execute("DROP TABLE other_info")


# Columns added to `runs` after it was first created. CREATE TABLE IF NOT
# EXISTS does nothing to a table that already exists, so anyone who ran the
# tool before the spend tracker was added would otherwise hit "no such
# column" the first time a run tried to record its cost. Checked and added
# here instead, once, so an existing database upgrades in place rather than
# needing to be deleted.
_RUNS_MIGRATIONS = {
    "input_tokens": "INTEGER DEFAULT 0",
    "output_tokens": "INTEGER DEFAULT 0",
    "cached_tokens": "INTEGER DEFAULT 0",
    "actual_cost": "REAL DEFAULT 0.0",
}


def _migrate_runs_table(conn: sqlite3.Connection) -> None:
    existing = {row["name"] for row in conn.execute("PRAGMA table_info(runs)").fetchall()}
    for column, definition in _RUNS_MIGRATIONS.items():
        if column not in existing:
            conn.execute(f"ALTER TABLE runs ADD COLUMN {column} {definition}")


# --------------------------------------------------------------------------
# Documents
# --------------------------------------------------------------------------


def normalise_doc_id(raw: str) -> str:
    """
    Turn whatever was typed into the four-digit form.

    "8", "08" and "0008" all mean document 0008. Anything that is not a plain
    number is left alone, so an interview ID or similar still works.
    """
    text = str(raw).strip()
    if text.isdigit():
        return text.zfill(4)
    return text


def upsert_document(record: dict) -> None:
    """Add or replace one row of the document log."""
    with _write_lock, connect() as conn:
        conn.execute(
            """
            INSERT INTO documents
                (doc_id, name, full_title, isa_code, date_published,
                 doc_type, internal_external, geographic_area, notes, confidential)
            VALUES (:doc_id, :name, :full_title, :isa_code, :date_published,
                    :doc_type, :internal_external, :geographic_area, :notes, :confidential)
            ON CONFLICT(doc_id) DO UPDATE SET
                name=excluded.name,
                full_title=excluded.full_title,
                isa_code=excluded.isa_code,
                date_published=excluded.date_published,
                doc_type=excluded.doc_type,
                internal_external=excluded.internal_external,
                geographic_area=excluded.geographic_area,
                notes=excluded.notes,
                confidential=excluded.confidential
            """,
            record,
        )


def get_document(doc_id: str) -> Optional[dict]:
    """Look up one document by ID, for filling in the upload form."""
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM documents WHERE doc_id = ?", (normalise_doc_id(doc_id),)
        ).fetchone()
    return dict(row) if row else None


def list_documents() -> list[dict]:
    """Every document in the log, for the picker."""
    with connect() as conn:
        rows = conn.execute("SELECT * FROM documents ORDER BY doc_id").fetchall()
    return [dict(r) for r in rows]


# --------------------------------------------------------------------------
# Runs
# --------------------------------------------------------------------------


def create_run(record: dict) -> None:
    """Record a new processing job as queued."""
    record.setdefault("started_at", _now())
    record.setdefault("status", "queued")
    with _write_lock, connect() as conn:
        columns = ", ".join(record)
        placeholders = ", ".join(f":{k}" for k in record)
        conn.execute(f"INSERT INTO runs ({columns}) VALUES ({placeholders})", record)


def update_run(run_id: str, **fields: Any) -> None:
    """Update a job's progress. Called often, so it stays a single short write."""
    if not fields:
        return
    assignments = ", ".join(f"{k} = :{k}" for k in fields)
    fields["run_id"] = run_id
    with _write_lock, connect() as conn:
        conn.execute(f"UPDATE runs SET {assignments} WHERE run_id = :run_id", fields)


def get_run(run_id: str) -> Optional[dict]:
    with connect() as conn:
        row = conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
    return dict(row) if row else None


# A staged run has no natural way to leave that state on its own — it is
# only waiting on a confirm click, and that click might never come, because
# the tab was closed, the browser crashed, or the cost dialog was simply
# abandoned. Found from a real one that sat in the status bar as "Waiting
# for confirmation" for five days, with no button anywhere in the interface
# that could clear it. Confirmed and queued runs are never touched here —
# once a run is actually processing, chunks_done moving is real progress, not
# staleness, however long a local model takes.
STAGED_RUN_TIMEOUT_MINUTES = 30


def _expire_stale_staged_runs(conn: sqlite3.Connection) -> None:
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=STAGED_RUN_TIMEOUT_MINUTES)).isoformat(
        timespec="seconds"
    )
    stale = conn.execute(
        "SELECT run_id FROM runs WHERE status = 'staged' AND started_at < ?", (cutoff,)
    ).fetchall()
    for row in stale:
        # The uploaded PDF is cleaned up here too, not left for someone to
        # notice later — an abandoned run is exactly as done with its file
        # as an explicitly cancelled one, see app.py's /api/cancel.
        (config.UPLOAD_DIR / f"{row['run_id']}.pdf").unlink(missing_ok=True)
    conn.execute("UPDATE runs SET status = 'cancelled' WHERE status = 'staged' AND started_at < ?", (cutoff,))


def active_runs() -> list[dict]:
    """
    Jobs still in progress, newest first.

    Drives the two-lane status bar, so a four-hour local job is never mistaken
    for a stalled one. Expires abandoned staged runs first — see
    _expire_stale_staged_runs — so polling this (already happening every few
    seconds from the interface) is what keeps the status bar self-cleaning,
    with no separate background sweep needed.
    """
    with _write_lock, connect() as conn:
        _expire_stale_staged_runs(conn)
        rows = conn.execute(
            """
            SELECT * FROM runs
            WHERE status NOT IN ('done', 'failed', 'cancelled')
            ORDER BY started_at DESC
            """
        ).fetchall()
    return [dict(r) for r in rows]


def recent_runs(limit: int = 20) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM runs ORDER BY started_at DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


def total_spend_by_provider() -> dict[str, dict]:
    """
    What this tool has actually spent, per provider, in real dollars.

    Not the same thing as the balance sitting in a Google or Anthropic
    account — neither of those exposes that figure through their API at all,
    only through their own billing consoles — this is a running total of
    what THIS TOOL has spent, computed from the real token counts each
    provider's own response reported. Includes runs still in progress, since
    actual_cost is updated live as a run goes rather than only once it
    finishes.
    """
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT provider,
                   COUNT(*) AS run_count,
                   COALESCE(SUM(actual_cost), 0.0) AS total_cost,
                   COALESCE(SUM(input_tokens), 0) AS total_input_tokens,
                   COALESCE(SUM(output_tokens), 0) AS total_output_tokens
            FROM runs
            WHERE status != 'cancelled'
            GROUP BY provider
            """
        ).fetchall()
    return {row["provider"]: dict(row) for row in rows}


# --------------------------------------------------------------------------
# Passages (stage 2)
# --------------------------------------------------------------------------


def insert_passages(records: list[dict]) -> list[int]:
    """
    Store the passages found in a chunk, before any coding happens.

    Written as soon as a chunk comes back, so that if classification fails
    completely the reading work is not lost.
    """
    if not records:
        return []

    ids: list[int] = []
    with _write_lock, connect() as conn:
        for record in records:
            record.setdefault("created_at", _now())
            record["flags"] = json.dumps(record.get("flags") or [])
            columns = ", ".join(record)
            placeholders = ", ".join(f":{k}" for k in record)
            cursor = conn.execute(
                f"INSERT INTO passages ({columns}) VALUES ({placeholders})", record
            )
            ids.append(cursor.lastrowid)
    return ids


def passages_for_run(run_id: str, only_unclassified: bool = False) -> list[dict]:
    query = "SELECT * FROM passages WHERE run_id = ?"
    if only_unclassified:
        query += " AND classified = 0"
    query += " ORDER BY chunk_index, passage_id"
    with connect() as conn:
        rows = conn.execute(query, (run_id,)).fetchall()
    return [_decode_passage(r) for r in rows]


def passages_for_document(doc_id: str) -> list[dict]:
    """Every passage stored for a document, across all runs of it."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM passages WHERE doc_id = ? ORDER BY page, passage_id",
            (normalise_doc_id(doc_id),),
        ).fetchall()
    return [_decode_passage(r) for r in rows]


def mark_classified(passage_ids: list[int]) -> None:
    """
    Mark passages as done with stage 3.

    Used both for passages that were genuinely coded and for Other Info
    passages, which skip coding entirely — "classified" means "stage 3 has
    finished with this one," not strictly "was assigned a priority."
    """
    if not passage_ids:
        return
    with _write_lock, connect() as conn:
        conn.executemany(
            "UPDATE passages SET classified = 1 WHERE passage_id = ?",
            [(pid,) for pid in passage_ids],
        )


def passages_to_classify(run_id: str) -> list[dict]:
    """
    Passages from a run still needing stage 3 coding.

    Other Info passages are excluded here rather than filtered out by every
    caller — they have no framework coding to do, so stage 3 should never
    see them in the first place.
    """
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT * FROM passages
            WHERE run_id = ? AND classified = 0 AND table_target != ?
            ORDER BY chunk_index, passage_id
            """,
            (run_id, TABLE_OTHER_INFO),
        ).fetchall()
    return [_decode_passage(r) for r in rows]


def delete_passages(passage_ids: list[int]) -> None:
    """Remove passages identified as duplicates during stage 2 dedup."""
    if not passage_ids:
        return
    with _write_lock, connect() as conn:
        conn.executemany(
            "DELETE FROM passages WHERE passage_id = ?", [(pid,) for pid in passage_ids]
        )


def _decode_passage(row: sqlite3.Row) -> dict:
    record = dict(row)
    record["flags"] = json.loads(record.get("flags") or "[]")
    return record


# --------------------------------------------------------------------------
# Coded rows (stage 3)
# --------------------------------------------------------------------------


def next_gap_id(table: str, doc_id: str) -> int:
    """
    The next sequential number for a document, in one table.

    Numbering runs per document, so the first research need found in document
    0007 is 0001. Column A of the workbook is already pre-numbered, so these are
    for reference here rather than for pasting.
    """
    with connect() as conn:
        row = conn.execute(
            f"SELECT COUNT(*) AS n FROM {table} WHERE doc_id = ?",
            (normalise_doc_id(doc_id),),
        ).fetchone()
    return int(row["n"]) + 1


def insert_coded_rows(table: str, records: list[dict]) -> int:
    """Write finished, validated rows into one of the two coded tabs."""
    if table not in CODED_TABLES:
        raise ValueError(f"Unknown table: {table}")
    return _insert_rows(table, records)


def delete_coded_rows_for_run(run_id: str) -> None:
    """
    Remove every research_needs and addressing_research_needs row a run
    produced, for tools/reclassify.py's --fresh mode: re-coding a run from
    scratch after a framework change starts by discarding what the OLD
    framework produced, not adding the new coding alongside it.
    """
    with _write_lock, connect() as conn:
        for table in CODED_TABLES:
            conn.execute(f"DELETE FROM {table} WHERE run_id = ?", (run_id,))


def reset_classification(run_id: str) -> int:
    """
    Mark a run's passages as not yet coded, so run_classification() picks
    them all up again. Other Info passages are excluded — they never go
    through stage 3 and resetting them would be meaningless, since
    passages_to_classify() filters them out on table_target regardless.
    """
    with _write_lock, connect() as conn:
        cursor = conn.execute(
            "UPDATE passages SET classified = 0 WHERE run_id = ? AND table_target != ?",
            (run_id, TABLE_OTHER_INFO),
        )
    return cursor.rowcount


def upsert_other_info(doc_id: str, run_id: str, summary: str, provider: str, model: str) -> None:
    """
    Write this document's one Other Info row, replacing whatever it had.

    Deliberately unconditional — it overwrites the previous summary for this
    doc_id even when the run that produced it chose "add alongside" for the
    two coded tables. Keeping several stale summaries around after a re-run
    would break the "one row per document" invariant the whole point of this
    table rests on; the coded tables can meaningfully accumulate several
    providers' opinions on the same passage, but a document only has one
    current best summary of what it contains.
    """
    doc_id = normalise_doc_id(doc_id)
    with _write_lock, connect() as conn:
        conn.execute(
            """
            INSERT INTO other_info (doc_id, run_id, summary, provider, model, created_at)
            VALUES (:doc_id, :run_id, :summary, :provider, :model, :created_at)
            ON CONFLICT(doc_id) DO UPDATE SET
                run_id = excluded.run_id,
                summary = excluded.summary,
                provider = excluded.provider,
                model = excluded.model,
                created_at = excluded.created_at
            """,
            {
                "doc_id": doc_id,
                "run_id": run_id,
                "summary": summary,
                "provider": provider,
                "model": model,
                "created_at": _now(),
            },
        )


def _insert_rows(table: str, records: list[dict]) -> int:
    if not records:
        return 0
    with _write_lock, connect() as conn:
        for record in records:
            record.setdefault("created_at", _now())
            columns = ", ".join(record)
            placeholders = ", ".join(f":{k}" for k in record)
            conn.execute(f"INSERT INTO {table} ({columns}) VALUES ({placeholders})", record)
    return len(records)


def fetch_rows(table: str, doc_id: Optional[str] = None) -> list[dict]:
    """
    Every row in a tab, in the order the document itself reads, for the grid.

    Was "newest first" (row_id DESC) — insertion order, which tracks neither
    the page a passage came from nor the order pages were read in.
    Classification runs in batches that are not strictly page-sequential, and
    a passage split across categories inserts its rows together regardless of
    where either coding landed, so a page 5 row could easily insert before a
    page 3 row and then sit above it forever. Luca, directly: a verbatim text
    from page 3 should not be below one from page 5. Ordering by page_start
    is what actually guarantees that; row_id only ever guaranteed it by
    accident, when it happened to.

    Grouped by document first (doc_id) so two documents' rows are never
    interleaved with each other when every document is shown at once, then by
    page. row_id is still the final tiebreaker, purely so two rows that share
    a page — most often a passage coded to more than one category — come
    back in a stable, repeatable order rather than however SQLite happens to
    have stored them.
    """
    if table not in (*CODED_TABLES, TABLE_OTHER_INFO):
        raise ValueError(f"Unknown table: {table}")

    query = f"SELECT * FROM {table}"
    params: tuple = ()
    if doc_id:
        query += " WHERE doc_id = ?"
        params = (normalise_doc_id(doc_id),)
    # other_info has no page — it is one synthesized row per document, not a
    # passage traceable to a single page, so "as it reads" does not apply to
    # it the way it does to the coded tables.
    if table == TABLE_OTHER_INFO:
        query += " ORDER BY created_at DESC"
    else:
        query += " ORDER BY doc_id ASC, page_start ASC, row_id ASC"

    with connect() as conn:
        rows = conn.execute(query, params).fetchall()
    return [dict(r) for r in rows]


def count_rows(table: str, doc_id: Optional[str] = None) -> int:
    query = f"SELECT COUNT(*) AS n FROM {table}"
    params: tuple = ()
    if doc_id:
        query += " WHERE doc_id = ?"
        params = (normalise_doc_id(doc_id),)
    with connect() as conn:
        return int(conn.execute(query, params).fetchone()["n"])


def document_has_rows(doc_id: str) -> dict[str, int]:
    """
    How many rows a document already has in each tab.

    Used to catch a re-upload, so the tool can ask whether to replace, add a
    second pass, or only re-classify — rather than silently duplicating
    everything.
    """
    doc_id = normalise_doc_id(doc_id)
    return {
        table: count_rows(table, doc_id)
        for table in (*CODED_TABLES, TABLE_OTHER_INFO)
    }


def delete_document_rows(doc_id: str) -> None:
    """Remove everything stored for a document, for a clean re-run."""
    doc_id = normalise_doc_id(doc_id)
    with _write_lock, connect() as conn:
        for table in (*CODED_TABLES, TABLE_OTHER_INFO, "passages"):
            conn.execute(f"DELETE FROM {table} WHERE doc_id = ?", (doc_id,))
