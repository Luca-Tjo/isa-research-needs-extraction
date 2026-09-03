/*
 * Everything except the table itself: populating the provider dropdown,
 * looking up a document as its ID is typed, the upload -> cost estimate ->
 * confirm flow, and polling the two-lane status bar while a job runs.
 */

let providers = [];
let stagedUpload = null; // {run_id, doc_id, confidential} while waiting on the confirm dialog

document.addEventListener("DOMContentLoaded", () => {
  initGrid();
  loadProviders();
  wireUploadPanel();
  wireUploadForm();
  wireTabs();
  wireFilters();
  pollRuns();
  setInterval(pollRuns, 3000);
  pollSpend();
  setInterval(pollSpend, 3000);
});

// --------------------------------------------------------------------------
// The collapsible upload panel
// --------------------------------------------------------------------------
//
// The form is needed to start a run and never while reading the results, but
// it held roughly a third of the window open at all times, which is most of
// why the table felt cramped. Collapsed by default now, with the choice
// remembered -- and opened on its own when the table is empty, since an empty
// table means starting a run is the only thing there is to do.

const UPLOAD_PANEL_KEY = "isa.uploadPanelOpen";

function wireUploadPanel() {
  const panel = document.getElementById("upload-panel");
  if (!panel) return;

  let stored = null;
  try {
    stored = localStorage.getItem(UPLOAD_PANEL_KEY);
  } catch (e) {
    // Private windows and locked-down profiles throw on access rather than
    // returning null. A remembered preference is a convenience, not a
    // requirement, so a failure here just means the default is used.
  }
  if (stored !== null) panel.open = stored === "1";

  panel.addEventListener("toggle", () => {
    try {
      localStorage.setItem(UPLOAD_PANEL_KEY, panel.open ? "1" : "0");
    } catch (e) {
      /* see above */
    }
  });
}

// Called by grid.js whenever the row count changes.
function syncUploadPanel(rowCount) {
  const panel = document.getElementById("upload-panel");
  if (!panel || rowCount > 0) return;
  let stored = null;
  try {
    stored = localStorage.getItem(UPLOAD_PANEL_KEY);
  } catch (e) {
    /* no stored preference available */
  }
  // Only when the user has expressed no preference -- never reopen a panel
  // they deliberately collapsed.
  if (stored === null) panel.open = true;
}

// --------------------------------------------------------------------------
// Providers
// --------------------------------------------------------------------------

function loadProviders() {
  fetch("/api/providers")
    .then((r) => r.json())
    .then((list) => {
      providers = list;
      const select = document.getElementById("provider");
      select.innerHTML = list
        .map((p) => {
          const note = p.ready ? "" : " — not ready";
          return `<option value="${p.key}" ${p.ready ? "" : "disabled"}>${p.label}${note}</option>`;
        })
        .join("");
      const firstReady = list.find((p) => p.ready);
      if (firstReady) select.value = firstReady.key;
      populateModels();
    });
  document.getElementById("provider").addEventListener("change", populateModels);
}

function populateModels() {
  const providerKey = document.getElementById("provider").value;
  const provider = providers.find((p) => p.key === providerKey);
  const select = document.getElementById("model");
  if (!provider) {
    select.innerHTML = "";
    return;
  }
  select.innerHTML = provider.models
    .map((m) => `<option value="${m.id}">${m.label}</option>`)
    .join("");
  select.value = provider.default_model;
}

// --------------------------------------------------------------------------
// Document lookup — fills in the read-only metadata as the ID is typed
// --------------------------------------------------------------------------

let docLookupTimer = null;

document.getElementById("doc-id").addEventListener("input", () => {
  clearTimeout(docLookupTimer);
  docLookupTimer = setTimeout(lookupDocument, 300);
});

function lookupDocument() {
  const docId = document.getElementById("doc-id").value.trim();
  const statusEl = document.getElementById("doc-lookup-status");
  const metaEl = document.getElementById("doc-meta");
  if (!docId) {
    metaEl.hidden = true;
    statusEl.textContent = "";
    return;
  }

  fetch(`/api/documents/${encodeURIComponent(docId)}`)
    .then((r) => r.json())
    .then((data) => {
      if (!data.found) {
        metaEl.hidden = true;
        statusEl.textContent = "Not in the document log — check the ID, or add it to the log first.";
        return;
      }
      statusEl.textContent = "";
      metaEl.hidden = false;
      document.getElementById("doc-title").textContent = data.full_title || "(no title on file)";
      document.getElementById("doc-type").textContent = data.doc_type || "—";
      document.getElementById("doc-int-ext").textContent = data.internal_external || "—";
      document.getElementById("doc-date").textContent = data.date_published || "—";

      const confNote = document.getElementById("doc-confidential-note");
      confNote.hidden = !data.confidential;
      if (data.confidential) restrictToLocalProviders();
      else restoreAllProviders();

      const existingNote = document.getElementById("doc-existing-note");
      const totalExisting = Object.values(data.existing_rows || {}).reduce((a, b) => a + b, 0);
      if (totalExisting > 0) {
        existingNote.hidden = false;
        existingNote.textContent = `This document already has ${totalExisting} row(s) — you will be asked what to do after the cost estimate.`;
      } else {
        existingNote.hidden = true;
      }
    });
}

function restrictToLocalProviders() {
  document.querySelectorAll("#provider option").forEach((opt) => {
    const p = providers.find((x) => x.key === opt.value);
    opt.disabled = !p || !p.local;
  });
  const select = document.getElementById("provider");
  const current = providers.find((p) => p.key === select.value);
  if (!current || !current.local) {
    const firstLocal = providers.find((p) => p.local && p.ready);
    if (firstLocal) select.value = firstLocal.key;
  }
  populateModels();
}

function restoreAllProviders() {
  document.querySelectorAll("#provider option").forEach((opt) => {
    const p = providers.find((x) => x.key === opt.value);
    opt.disabled = !p || !p.ready;
  });
  // Without this, the Model list can be left showing whatever it was set to
  // the last time the provider changed -- e.g. Claude's models still listed
  // (and still selected) after switching the LLM dropdown back to Gemini,
  // which is exactly the mismatch that let a document get submitted with
  // "Gemini" as the provider and a Claude model id. Always re-sync Model to
  // whatever Provider currently says, the same way restrictToLocalProviders()
  // already does.
  populateModels();
}

// --------------------------------------------------------------------------
// Upload -> cost estimate -> confirm
// --------------------------------------------------------------------------

function wireUploadForm() {
  document.getElementById("upload-form").addEventListener("submit", (e) => {
    e.preventDefault();

    // Belt-and-braces check, independent of the restoreAllProviders() fix
    // above: if the Model dropdown is somehow still showing a model that
    // does not belong to the currently selected LLM -- from a code path this
    // fix did not anticipate -- correct it here rather than submit a
    // mismatched pair the server would have to reject.
    const providerKey = document.getElementById("provider").value;
    const provider = providers.find((p) => p.key === providerKey);
    const modelSelect = document.getElementById("model");
    if (provider && !provider.models.some((m) => m.id === modelSelect.value)) {
      populateModels();
    }

    const form = e.target;
    const fd = new FormData(form);
    const btn = document.getElementById("upload-btn");
    btn.disabled = true;
    btn.textContent = "Reading…";

    fetch("/api/upload", { method: "POST", body: fd })
      .then(async (r) => {
        const data = await r.json();
        if (!r.ok) throw new Error(data.error || "Upload failed.");
        return data;
      })
      .then((data) => {
        stagedUpload = data;
        showConfirmDialog(data);
      })
      .catch((err) => {
        alert(err.message);
      })
      .finally(() => {
        btn.disabled = false;
        btn.textContent = "Read & estimate cost";
      });
  });

  document.getElementById("confirm-cancel").addEventListener("click", () => {
    if (stagedUpload) fetch(`/api/cancel/${stagedUpload.run_id}`, { method: "POST" });
    stagedUpload = null;
    document.getElementById("confirm-dialog").close();
  });

  document.getElementById("confirm-form").addEventListener("submit", () => {
    if (!stagedUpload) return;
    const runId = stagedUpload.run_id;
    const docId = stagedUpload.doc_id;
    const existing = (stagedUpload.document && stagedUpload.document.existing_rows) || {};
    const totalExisting = Object.values(existing).reduce((a, b) => a + b, 0);

    if (totalExisting > 0) {
      showReplaceDialog(docId, totalExisting, () => startRun(runId));
    } else {
      startRun(runId);
    }
    stagedUpload = null;
  });
}

function showConfirmDialog(data) {
  const summary = document.getElementById("confirm-summary");
  const costEl = document.getElementById("confirm-cost");
  const note = document.getElementById("confirm-note");

  summary.textContent = `Document ${data.doc_id}: ${data.pages} pages, ${data.chunk_count} chunk(s) to send.`;
  costEl.textContent = data.estimate.description;
  costEl.className = "confirm-cost " + (data.estimate.is_free ? "free" : "paid");

  const notes = [];
  if (data.empty_pages > 0) notes.push(`${data.empty_pages} page(s) look blank or scanned.`);
  if (data.shrink_note) notes.push(data.shrink_note);
  if (data.confidential) notes.push("Confidential document — locked to a local provider.");
  note.textContent = notes.join(" ");

  document.getElementById("confirm-dialog").showModal();
}

function showReplaceDialog(docId, totalExisting, onProceed) {
  document.getElementById("replace-summary").textContent =
    `Document ${docId} already has ${totalExisting} row(s) from an earlier run.`;
  const dialog = document.getElementById("replace-dialog");

  const cleanup = () => {
    dialog.close();
    addBtn.removeEventListener("click", onAdd);
    replaceBtn.removeEventListener("click", onReplace);
    cancelBtn.removeEventListener("click", onCancel);
  };
  const addBtn = document.getElementById("replace-add");
  const replaceBtn = document.getElementById("replace-replace");
  const cancelBtn = document.getElementById("replace-cancel");

  const onAdd = () => { cleanup(); onProceed(); };
  const onReplace = () => {
    fetch(`/api/replace/${docId}`, { method: "POST" }).then(() => { cleanup(); onProceed(); });
  };
  const onCancel = () => {
    if (stagedUpload) fetch(`/api/cancel/${stagedUpload.run_id}`, { method: "POST" });
    cleanup();
  };

  addBtn.addEventListener("click", onAdd);
  replaceBtn.addEventListener("click", onReplace);
  cancelBtn.addEventListener("click", onCancel);
  dialog.showModal();
}

function startRun(runId) {
  document.getElementById("confirm-dialog").close();
  fetch(`/api/confirm/${runId}`, { method: "POST" })
    .then((r) => r.json())
    .then(() => {
      document.getElementById("upload-form").reset();
      document.getElementById("doc-meta").hidden = true;
      pollRuns();
    });
}

// --------------------------------------------------------------------------
// Tabs and filters
// --------------------------------------------------------------------------

function wireTabs() {
  document.querySelectorAll(".tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      switchTable(btn.dataset.table);
    });
  });
}

function wireFilters() {
  document.getElementById("filter-doc").addEventListener("change", () => loadTable(currentTable));
  ["filter-priority", "filter-subcategory", "filter-specific-need", "filter-geo", "filter-gap-type"].forEach((id) => {
    document.getElementById(id).addEventListener("change", applyFilters);
  });
  document.getElementById("clear-filters").addEventListener("click", clearFilters);
}

// --------------------------------------------------------------------------
// Two-lane status bar
// --------------------------------------------------------------------------

let previouslyActiveRunIds = new Set();

function pollRuns() {
  fetch("/api/runs")
    .then((r) => r.json())
    .then((data) => {
      const nowActiveIds = new Set(data.active.map((r) => r.run_id));
      // db.active_runs() excludes finished runs by design, so a run that
      // just completed or failed simply drops out of this list rather than
      // appearing in it with status "done" — the grid refresh has to watch
      // for that disappearance, not for a status value that will never
      // actually show up here.
      const justFinished = [...previouslyActiveRunIds].some((id) => !nowActiveIds.has(id));
      previouslyActiveRunIds = nowActiveIds;

      renderStatusBar(data.active);
      renderOutcomes(data.recent);
      if (justFinished) loadTable(currentTable);
    })
    .catch(() => {});
}

function renderStatusBar(activeRuns) {
  const bar = document.getElementById("status-bar");
  if (!activeRuns || activeRuns.length === 0) {
    bar.innerHTML = "";
    bar.hidden = true;
    return;
  }
  bar.hidden = false;

  const byLane = { local: [], cloud: [] };
  for (const run of activeRuns) {
    (byLane[run.lane] || byLane.cloud).push(run);
  }

  bar.innerHTML = ["local", "cloud"]
    .map((lane) => {
      const runs = byLane[lane];
      if (runs.length === 0) return "";
      const label = lane === "local" ? "Local (Ollama)" : "Cloud";
      const items = runs
        .map((run) => {
          const progress = run.chunks_total ? `chunk ${run.chunks_done}/${run.chunks_total}` : run.status;
          return `<div class="run-item"><strong>${run.doc_id}</strong> — ${run.stage || run.status} (${progress})</div>`;
        })
        .join("");
      return `<div class="lane"><h3>${label}</h3>${items}</div>`;
    })
    .join("");
}

// --------------------------------------------------------------------------
// What happened to runs that have finished
// --------------------------------------------------------------------------
//
// A run drops out of the status bar the moment it ends, because
// db.active_runs() excludes finished work by design. That left every outcome
// invisible: the completion summary and the error field were both written to
// the database and never read by anything. A document that failed outright,
// one that finished having silently lost a chunk, and one that worked
// perfectly all looked identical from the screen — the row simply vanished.
// /api/runs already returned `recent` alongside `active`; this is what reads
// it.

const dismissedRuns = new Set();

// How recently a run must have finished to still be worth a card. The point
// of this panel is that the outcome of a run you just watched does not
// vanish -- not that every run ever sits permanently above the table. Without
// a window like this the panel grew to four cards of old history and took
// more room than the upload form it was meant to complement.
const OUTCOME_WINDOW_MS = 30 * 60 * 1000;

function renderOutcomes(recentRuns) {
  const bar = document.getElementById("outcome-bar");
  const now = Date.now();
  const finished = (recentRuns || [])
    .filter((r) => {
      if (r.status !== "done" && r.status !== "failed") return false;
      if (dismissedRuns.has(r.run_id)) return false;
      if (!r.finished_at) return false;
      const finishedAt = Date.parse(r.finished_at);
      return Number.isFinite(finishedAt) && now - finishedAt < OUTCOME_WINDOW_MS;
    })
    .slice(0, 3);

  if (finished.length === 0) {
    bar.innerHTML = "";
    bar.hidden = true;
    return;
  }
  bar.hidden = false;

  bar.innerHTML = finished
    .map((run) => {
      // A finished run carries a warning whenever part of the document did
      // not make it through — chunks that failed, or that hit the model's
      // output limit. Shown on a run whose status is "done" precisely
      // because that is the case a person cannot otherwise detect.
      const failed = run.status === "failed";
      const warned = !failed && run.error;
      const tone = failed ? "bad" : warned ? "warn" : "good";
      const heading = failed ? "Failed" : warned ? "Finished with gaps" : "Finished";
      const detail = failed ? run.error : run.message;
      const warning = warned ? `<div class="outcome-warning">${escapeHtml(run.error)}</div>` : "";
      return `
        <div class="outcome ${tone}">
          <button class="outcome-dismiss" data-run="${run.run_id}" title="Dismiss">&times;</button>
          <strong>${escapeHtml(run.doc_id || "")} — ${heading}</strong>
          <div class="outcome-detail">${escapeHtml(detail || "")}</div>
          ${warning}
        </div>`;
    })
    .join("");

  for (const button of bar.querySelectorAll(".outcome-dismiss")) {
    button.addEventListener("click", () => {
      dismissedRuns.add(button.dataset.run);
      renderOutcomes(recentRuns);
    });
  }
}

// --------------------------------------------------------------------------
// Spend so far — what this tool has actually spent, per provider
// --------------------------------------------------------------------------

function pollSpend() {
  fetch("/api/spend")
    .then((r) => r.json())
    .then(renderSpendBar)
    .catch(() => {});
}

function renderSpendBar(providers) {
  const bar = document.getElementById("spend-bar");
  bar.innerHTML = providers
    .map((p) => {
      if (p.local) {
        return `<span class="spend-item">${p.label}: <span class="spend-amount free">local, no cost</span></span>`;
      }
      const amount = p.total_cost > 0 ? `$${p.total_cost.toFixed(2)}` : "$0.00";
      const docs = p.run_count > 0 ? ` across ${p.run_count} document${p.run_count === 1 ? "" : "s"}` : "";
      return `<span class="spend-item">${p.label} spent: <span class="spend-amount">${amount}</span>${docs}</span>`;
    })
    .join("");
}
