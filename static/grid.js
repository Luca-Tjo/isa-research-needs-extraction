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
const CODED_COLUMNS = [
  { title: "Gap ID", field: "gap_id", width: 90 },
  { title: "Source Document ID", field: "doc_id", width: 140 },
  { title: "Full Title", field: "full_title", width: 220 },
  { title: "Source Type", field: "source_type", width: 140 },
  {
    title: "MSR Strategic Priority",
    field: "priority_token",
    width: 260,
    formatter: (cell) => escapeHtml(cell.getRow().getData().priority_label || ""),
  },
  { title: "Subcategory", field: "subcategory", width: 180 },
  { title: "Specific Research Need", field: "specific_need", width: 180 },
  { title: "Verbatim Text", field: "verbatim", width: 380 },
  { title: "Geographic Area", field: "geographic_area", width: 150 },
  { title: "Scale", field: "scale", width: 180 },
  { title: "Mineral Type", field: "mineral_type", width: 160 },
  { title: "Gap Type", field: "gap_type", width: 100 },
  { title: "Internal or External", field: "internal_external", width: 140 },
  { title: "Date of Source", field: "date_of_source", width: 130 },
  { title: "Notes", field: "notes", width: 320 },
];

// Other Info's workbook tab has only two real columns. Page and reason are
// shown for triage but marked clipboard:false, so a copied range matches
// the workbook's real two-column tab exactly.
const OTHER_INFO_COLUMNS = [
  { title: "Important passages to keep note of", field: "passage", width: 460 },
  { title: "DOC ID", field: "doc_id", width: 110 },
  { title: "Page", field: "page", width: 90, clipboard: false },
  { title: "Why it was kept", field: "reason", width: 260, clipboard: false },
];

let table = null;
let currentTable = "research_needs";

function columnsForTable(t) {
  return t === "other_info" ? OTHER_INFO_COLUMNS : CODED_COLUMNS;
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
}

function clearFilters() {
  for (const selectId of Object.keys(FILTER_FIELD_MAP)) {
    document.getElementById(selectId).value = "";
  }
  table.clearFilter();
  loadTable(currentTable);
}
