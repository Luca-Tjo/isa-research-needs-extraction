/*
 * The table itself: column layout for the three tabs, using Tabulator
 * rather than AG Grid Community. AG Grid Community does not include range
 * selection or clipboard support at all (Enterprise-only features), and a
 * second attempt at custom-building both hit a separate, documented and
 * unresolved AG Grid packaging bug (ag-grid/ag-grid#12305) before any of
 * that custom code was even reached. Tabulator has real range selection and
 * clipboard copy built in and free — this file is Luca's pre-agreed
 * fallback, exercised because AG Grid genuinely did not work.
 *
 * Exposes the same functions app.js already calls (initGrid, switchTable,
 * loadTable, applyFilters, clearFilters) so nothing outside this file needed
 * to change for the swap.
 */

// Columns for the two coded tables. `field` is what both displays and gets
// copied; where the two must differ (MSR Strategic Priority), the field
// holds the value that should be COPIED and a formatter supplies what is
// DISPLAYED, reading a sibling field off the same row.
//
// formatter: "textarea" on every column that holds real prose. It sets
// white-space: pre-wrap on the cell, and the layout engine treats a textarea
// column as variable-height, so a row grows to fit the longest wrapped cell
// in it instead of clipping a verbatim passage to one line. Short coded
// fields (Gap ID, page, dates, vocabulary terms) are left alone -- giving
// them wrapping would only make the rows taller for no gain.
const TEXT = "textarea";

const CODED_COLUMNS = [
  // Gap ID is deliberately not a column here. The tool numbers it
  // sequentially within one document (research_needs.gap_id is still
  // computed and stored — see db.next_gap_id — for the tool's own internal
  // bookkeeping), which reads as a real bug once two documents' rows sit
  // in the same workbook tab: 0007's Gap 0001 and 0032's Gap 0001 are not
  // continuations of each other, but nothing about the pasted column says
  // so. Luca numbers this column himself in the workbook rather than trust
  // a per-document count that looks continuous but is not.
  { title: "Source Document ID", field: "doc_id", width: 110 },
  { title: "Full Title", field: "full_title", width: 240, formatter: TEXT },
  { title: "Source Type", field: "source_type", width: 130, formatter: TEXT },
  {
    title: "MSR Strategic Priority",
    field: "priority_token",
    width: 230,
    // A custom formatter cannot also be "textarea", so the variable-height
    // behaviour is asked for explicitly and the wrapping comes from CSS.
    variableHeight: true,
    cssClass: "wrap-cell",
    formatter: (cell) => escapeHtml(cell.getRow().getData().priority_label || ""),
    // Tabulator's clipboard export copies a cell's RENDERED output by
    // default -- whatever the formatter above produced -- not the raw
    // field value, unless told otherwise here. That silently defeated the
    // whole point of this column: pasted rows were getting the readable
    // sentence in the workbook's MSR Strategic Priority cell instead of
    // the underscored token the Subcategory dropdown actually resolves
    // against via INDIRECT, breaking that dropdown on every pasted row.
    // formatterClipboard: false skips the display formatter for copying
    // specifically, so the clipboard gets priority_token -- the field
    // itself -- exactly as framework.py's token table spells it.
    formatterClipboard: false,
  },
  { title: "Subcategory", field: "subcategory", width: 150, formatter: TEXT },
  { title: "Specific Research Need", field: "specific_need", width: 170, formatter: TEXT },
  { title: "Verbatim Text", field: "verbatim", width: 460, formatter: TEXT },
  { title: "Geographic Area", field: "geographic_area", width: 150, formatter: TEXT },
  { title: "Scale", field: "scale", width: 170, formatter: TEXT },
  { title: "Mineral Type", field: "mineral_type", width: 140, formatter: TEXT },
  { title: "Gap Type", field: "gap_type", width: 95 },
  { title: "Internal or External", field: "internal_external", width: 120 },
  { title: "Date of Source", field: "date_of_source", width: 115 },
  { title: "Notes", field: "notes", width: 380, formatter: TEXT },
];

// One row per document — a synthesized summary, not a passage. Both columns
// match the workbook's own two-column tab exactly, so both are fully
// copyable; there is no separate Page/Reason to protect from a copy any
// more, since those belonged to the old per-passage design this replaced.
const OTHER_INFO_COLUMNS = [
  { title: "Important passages to keep note of", field: "summary", width: 700, formatter: TEXT },
  { title: "DOC ID", field: "doc_id", width: 100 },
];

// Addressing Research Needs shares every other column with Research Needs,
// but Gap Type (Explicit/Implicit) describes whether the document states a
// gap outright or only implies one -- a question about the need itself,
// not about how it's being addressed. Luca: drop that column from this tab.
const ADDRESSING_COLUMNS = CODED_COLUMNS.filter((c) => c.field !== "gap_type");

let table = null;
let currentTable = "research_needs";

function columnsForTable(t) {
  if (t === "other_info") return OTHER_INFO_COLUMNS;
  if (t === "addressing_research_needs") return ADDRESSING_COLUMNS;
  return CODED_COLUMNS;
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function initGrid() {
  table = new Tabulator("#grid", {
    columns: columnsForTable(currentTable),
    data: [],
    layout: "fitDataFill",
    height: "100%",

    // Wrapped text reads as one block per cell, so it has to start at the top
    // of the row. Left at the default it would sit vertically centred, and a
    // two-line cell beside a ten-line one would float in the middle of the
    // row with no obvious connection to either neighbour.
    columnDefaults: { vertAlign: "top", headerVertical: false },

    // Real range selection and clipboard copy, both free in Tabulator.
    selectableRange: true,
    selectableRangeColumns: true,
    selectableRangeRows: false,
    selectableRangeClearCells: false,
    clipboard: true,
    clipboardCopyStyled: false,
    clipboardCopyConfig: { rowHeaders: false, columnHeaders: false },
    clipboardCopyRowRange: "range",

    dataLoaded: updateRowCount,
    dataFiltered: updateRowCount,
  });

  // Called directly rather than from a "table is ready" event: Tabulator's
  // own setData() is documented to work even before the table has finished
  // its first internal render, and a constructor-option callback named
  // tableBuilt (confirmed present as a real string in this exact bundle)
  // still did not fire in testing — rather than chase which event name or
  // registration style this version actually wants, calling straight after
  // construction sidesteps the question entirely.
  loadTable(currentTable);
}

function switchTable(t) {
  currentTable = t;
  table.setColumns(columnsForTable(t));
  loadTable(t);
}

function loadTable(t) {
  const params = new URLSearchParams();
  const docFilter = document.getElementById("filter-doc").value;
  if (docFilter) params.set("doc_id", docFilter);

  fetch(`/api/rows/${t}?${params.toString()}`)
    .then((r) => r.json())
    .then((rows) => {
      // setData() returns a promise in this Tabulator version; not awaited
      // here because rebuildFilterOptions only needs `rows`, which is
      // already in hand, and nothing after this point needs to wait on the
      // internal render finishing.
      table.setData(rows);
      rebuildFilterOptions(rows);
    });
}

// --------------------------------------------------------------------------
// External filter bar
// --------------------------------------------------------------------------

const FILTER_FIELD_MAP = {
  "filter-doc": "doc_id",
  "filter-priority": "priority_label",
  "filter-subcategory": "subcategory",
  "filter-specific-need": "specific_need",
  "filter-geo": "geographic_area",
  "filter-gap-type": "gap_type",
};

function rebuildFilterOptions(rows) {
  for (const [selectId, field] of Object.entries(FILTER_FIELD_MAP)) {
    const select = document.getElementById(selectId);
    const current = select.value;
    const values = [...new Set(rows.map((r) => r[field]).filter((v) => v))].sort();
    select.innerHTML =
      '<option value="">All</option>' +
      values.map((v) => `<option value="${escapeHtml(v)}">${escapeHtml(v)}</option>`).join("");
    if (values.includes(current)) select.value = current;
  }
}

function applyFilters() {
  // filter-doc is handled server-side (loadTable re-fetches for that doc),
  // so it is left out of the client-side filter list here on purpose.
  const filters = Object.entries(FILTER_FIELD_MAP)
    .filter(([selectId]) => selectId !== "filter-doc")
    .map(([selectId, field]) => ({ field, type: "=", value: document.getElementById(selectId).value }))
    .filter((f) => f.value !== "");

  if (filters.length === 0) table.clearFilter();
  else table.setFilter(filters);
}

function updateRowCount() {
  const total = table.getDataCount("active");
  document.getElementById("row-count").textContent = `${total} row${total === 1 ? "" : "s"}`;
  // Defined in app.js, which loads after this file -- guarded so the grid
  // still works if that ever stops being true.
  if (typeof syncUploadPanel === "function") syncUploadPanel(total);
}

function clearFilters() {
  for (const selectId of Object.keys(FILTER_FIELD_MAP)) {
    document.getElementById(selectId).value = "";
  }
  table.clearFilter();
  loadTable(currentTable);
}
