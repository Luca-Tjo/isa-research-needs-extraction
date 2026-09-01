# Setup Guide

A plain-English, step-by-step guide to getting the ISA Research Needs
Extraction Tool running on your laptop. No coding experience assumed —
every step says exactly what to click or type.

You only need to do most of this **once**. After that, running the tool
day to day is just two steps, covered at the bottom.

---

## What you need, and why

| Thing | Why you need it | Do you already have it? |
|---|---|---|
| Python | Runs the tool itself | Yes — already installed |
| A few Python packages | Reading PDFs, talking to the AI, running the web page | Already installed in this project's `.venv` folder |
| An API key (Gemini and/or Claude) | Lets the tool actually call the AI to read a document | **Not yet — you need to get these** |
| Tesseract | Reads text out of scanned pages (images), not just typed text | **Not installed** |
| Ollama | Runs an AI model locally, for confidential documents that can never leave the laptop | **Not installed** |

Tesseract and Ollama are both optional in the sense that the tool runs
without them — but Tesseract is needed the moment you hit a scanned page,
and Ollama is required for any of your 26 confidential documents.

---

## Step 1 — Get an API key

You need at least one of these to process a non-confidential document. You
don't need both.

### Gemini (recommended default — fast and inexpensive)

1. Go to **[aistudio.google.com/apikey](https://aistudio.google.com/apikey)**
   and sign in with a Google account.
2. Click **Create API key**.
3. Copy the key it gives you (a long string of letters and numbers) —
   you'll paste it in Step 3.

> **Important:** Google's **free** tier uses what you submit to improve
> their products. Do not use a free-tier key for ISA material — only the
> **paid** tier keeps your data private, and it costs a few cents per
> document. If you're not sure which you have, check the billing section
> of AI Studio.

### Claude (better for the trickier boundary calls — P1/P4, P4/P8)

1. Go to **[console.anthropic.com/settings/keys](https://console.anthropic.com/settings/keys)**
   and sign in or create an account.
2. Click **Create Key**, give it any name (e.g. "isa-extractor"), and copy it.
3. You will need to add a small amount of billing credit to the account
   before it works — Anthropic's console will prompt you for this.

Claude's API does **not** train on your data on any tier, so this one is
safe to use for confidential-adjacent material — though your 26
`_Conf`-flagged documents still must go through Ollama regardless, not
Claude, per the tool's own rule.

---

## Step 2 — Install Tesseract (for scanned pages)

Only needed once a document turns out to have scanned pages. The tool
warns you in the status bar if it hits one and Tesseract isn't installed —
you can always come back and do this step later.

1. Go to **[github.com/UB-Mannheim/tesseract/wiki](https://github.com/UB-Mannheim/tesseract/wiki)**
   — this is the standard Windows build.
2. Download the `.exe` installer (pick the 64-bit version).
3. Run it. Accept the defaults — it installs to
   `C:\Program Files\Tesseract-OCR` by default.
4. Open the `.env` file in the `isa-extractor` folder (see Step 3 if you
   haven't created it yet) and set:
   ```
   TESSERACT_CMD=C:\Program Files\Tesseract-OCR\tesseract.exe
   ```

---

## Step 3 — Create your `.env` file

This file holds your API keys and settings. It is never uploaded anywhere
and is deliberately excluded from the project's GitHub repository.

1. In the `isa-extractor` folder, find the file called `.env.example`.
2. Make a copy of it in the same folder, and rename the copy to exactly
   `.env` (no `.example` on the end — just a dot and then "env").
3. Open `.env` in Notepad (right-click → **Open with** → **Notepad**).
4. Fill in the lines that apply to you:

   ```
   GEMINI_API_KEY=paste_your_gemini_key_here
   ANTHROPIC_API_KEY=paste_your_claude_key_here
   TESSERACT_CMD=C:\Program Files\Tesseract-OCR\tesseract.exe
   ```

   Leave any line blank if you don't have that key yet — the tool will
   simply grey out that provider in the dropdown rather than fail.

5. Save the file and close Notepad.

**Never share this file or paste its contents anywhere** — anyone with
these keys could run up charges on your account.

---

## Step 4 — Install Ollama (for confidential documents)

Required before you can process any of the 26 `_Conf` documents. Skip this
step for now if you're only working through the non-confidential ones —
you can install it later without needing to redo anything else.

1. Go to **[ollama.com/download](https://ollama.com/download)** and
   download the Windows installer.
2. Run it — it installs quietly in the background and adds a small icon
   to your system tray.
3. Open a **new** terminal window (PowerShell or Command Prompt) and pull
   the default model by typing:
   ```
   ollama pull qwen3:4b
   ```
   This downloads the model — a few gigabytes, so it takes a few minutes
   depending on your internet connection.
4. Leave Ollama running in the background. It starts automatically when
   Windows starts, so after the first time you generally won't need to
   think about this step again.

If you later want the more accurate (but much slower) 14B model instead,
run `ollama pull qwen2.5:14b` and select it from the Model dropdown when
you upload a confidential document.

---

## Step 5 — Import your document list

This is what makes typing a document ID (like `0007`) auto-fill the title,
type, and date. Run it once, and again any time new documents are added
to your Document Log.

1. Open a terminal in the `isa-extractor` folder.
2. Run:
   ```
   .venv\Scripts\python.exe tools\import_doclog.py
   ```
3. It will print a short summary — how many documents were imported, and
   how many are confidential.

If your workbook has moved since the last import, either update the
`ISA_WORKBOOK` line in your `.env` file, or run the command with the path
directly:
```
.venv\Scripts\python.exe tools\import_doclog.py --workbook "C:\path\to\your\workbook.xlsx"
```

---

## Step 6 — Start the tool

This is the two-step routine you'll repeat every time you want to use it.

1. Open a terminal in the `isa-extractor` folder.
2. Run:
   ```
   .venv\Scripts\python.exe app.py
   ```
   You'll see a few lines of text ending in something like
   `Running on http://127.0.0.1:5000`. Leave this terminal window open —
   closing it stops the tool.
3. Open your web browser and go to **http://localhost:5000**

That's it — the page should load with the upload form at the top.

**To stop the tool**, click into that terminal window and press `Ctrl+C`,
or just close the window.

---

## Using it, in brief

1. Type the document's ID (e.g. `0007`) — the title, type and date fill
   in automatically. If a document is confidential, cloud providers grey
   out and only Ollama remains selectable.
2. Choose a provider and model, add any context notes if helpful, and
   attach the PDF.
3. Click **Read & estimate cost**. The tool reads the document and shows
   you what it will cost (or confirms it's free, for Ollama) before
   anything is sent anywhere.
4. Click **Start processing**. Progress shows in the status bar at the
   top — confidential documents run on their own local lane and won't
   block you from starting another cloud document at the same time.
5. Once finished, the rows appear in the table. Drag to select a block of
   cells, press **Ctrl+C**, and paste directly into your Excel workbook.

---

## If something goes wrong

| Message | What it means | What to do |
|---|---|---|
| "API key not found" | The `.env` file is missing that key | Check Step 3 |
| "Ollama is not running" | Ollama isn't started | Check the system tray for the Ollama icon, or reinstall (Step 4) |
| "No readable text came out of this document" | Every page looks scanned and Tesseract isn't installed | Install Tesseract (Step 2) and try again |
| A provider is greyed out in the dropdown | No key configured for it, or (for Ollama) it isn't running | Check `.env`, or check Ollama is running |
| The page won't load at `localhost:5000` | The tool isn't running | Check the terminal window from Step 6 is still open and didn't show an error |
| "This Claude API key needs a workspace ID" | Your key is linked to more than one Anthropic workspace, so it needs telling which one to use | See below |
| A document finishes with far fewer rows than expected, or none at all, from Gemini or Claude | The provider's own servers were briefly overloaded — this is Google or Anthropic's side, not this tool | Just try the same document again; it is usually fine within a few minutes |

If you hit something not covered here, copy the exact message from the
status bar or the terminal and it can be looked into properly.

### Fixing "This Claude API key needs a workspace ID"

Some Anthropic accounts issue API keys tied to your personal identity rather
than to one fixed workspace — if yours does, every Claude call fails with
this message until it's told which workspace to act in.

1. Go to **[console.anthropic.com](https://console.anthropic.com)** and open
   your workspace settings.
2. Find the workspace ID — it starts with `wrkspc_`.
3. Open `.env` and add:
   ```
   ANTHROPIC_WORKSPACE_ID=wrkspc_your_id_here
   ```
4. Save, then restart the tool (Ctrl+C in the terminal, then
   `.venv\Scripts\python.exe app.py` again).

If your key only ever belonged to one workspace, you likely won't see this
error at all — leave the line blank until you do.
