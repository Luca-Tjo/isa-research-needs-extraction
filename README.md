# ISA Research Needs Extraction Tool

A local web app for extracting deep-seabed mining **research needs** from PDFs and
coding them against the ISA's MSR strategic priority framework.

Upload a PDF, the tool reads it, pulls out passages describing research that is
needed or missing, classifies them against the framework, and puts them in a table
you can select and paste into the coding workbook.

**Everything runs on this laptop.** Nothing is hosted. The only outbound traffic is
the call to the language model, and only when a cloud provider is chosen — documents
marked `_Conf` are locked to the local model and never leave the machine.

## Running it

```bash
python app.py
```

Then open <http://localhost:5000>. The app runs until you close the terminal.

## How it works — three stages

| Stage | What happens | Where |
|---|---|---|
| **1. Read** | PDF text extracted page by page; scanned pages re-read with OCR; split into overlapping chunks | on this laptop |
| **2. Extract** | Each chunk is read for passages describing a research need, a way of meeting one, or material worth keeping | language model |
| **3. Classify** | Passages are coded against the MSR framework in batches | language model |

Stages 2 and 3 are separate on purpose. Extraction is not narrowed to whatever
happens to be classifiable, and **the framework can change without re-reading a single
PDF** — stage 3 re-runs on its own over passages already stored.

## Three output tables

| Table | The question it answers |
|---|---|
| Research Needs | *What research is missing?* |
| Addressing Research Needs | *How should that research be done?* |
| Other Info | *What else in this document do I need for the report?* |

## Documentation

- **[`docs/READ_ME_updated.md`](docs/READ_ME_updated.md)** — the coding system: every
  column, the full framework, the boundary rules, and the controlled vocabularies.
  This is the specification the tool is built against.
- **`docs/SETUP.md`** — installing dependencies, API keys, Tesseract and Ollama.

## What is deliberately not in this repository

Source PDFs, the Excel workbook, the extractions database and the `.env` file are all
excluded. 26 of the 133 logged documents are confidential, so no ISA document can be
committed by accident — even though this repository is private.
