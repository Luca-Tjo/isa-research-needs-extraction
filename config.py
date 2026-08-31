"""
Central settings for the ISA Research Needs Extraction Tool.

Everything that might need changing lives here rather than being scattered
through the code: where files are kept, which models are available, what they
cost, and how big a chunk of a document each one can safely be sent.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

# The project folder — where app.py lives.
PROJECT_DIR = Path(__file__).parent.resolve()

load_dotenv(PROJECT_DIR / ".env")


def _data_dir() -> Path:
    """
    Work out where to keep the database and uploaded PDFs.

    This deliberately defaults to a folder OUTSIDE OneDrive. OneDrive syncs
    files while they are being written, and a database being written to by a
    four-hour extraction run is exactly the case where that corrupts things.
    Set ISA_DATA_DIR in .env to override.
    """
    configured = os.getenv("ISA_DATA_DIR", "").strip()
    if configured:
        return Path(configured).expanduser().resolve()
    return Path.home() / ".isa-extractor"


DATA_DIR = _data_dir()
DB_PATH = DATA_DIR / "extractions.db"
UPLOAD_DIR = DATA_DIR / "uploads"
LOG_DIR = DATA_DIR / "logs"
MALFORMED_DIR = LOG_DIR / "malformed"  # raw replies that would not parse as JSON

for _folder in (DATA_DIR, UPLOAD_DIR, LOG_DIR, MALFORMED_DIR):
    _folder.mkdir(parents=True, exist_ok=True)

# The Excel workbook. Read once to import the document log and build the
# worked examples; never written to.
WORKBOOK_PATH = os.getenv("ISA_WORKBOOK", "").strip()

# --------------------------------------------------------------------------
# Reading PDFs
# --------------------------------------------------------------------------

# A page yielding fewer than this many words is assumed to be a scan, and is
# re-read with OCR.
OCR_WORD_THRESHOLD = 100

# Tesseract is a separate program, not a Python package. If it is not on the
# PATH, put its full path here or in the .env file. Extraction still works
# without it; scanned pages are simply skipped, with a warning.
TESSERACT_CMD = os.getenv("TESSERACT_CMD", "").strip() or None

# Only ever one OCR job at a time. Tesseract is CPU-hungry and is the one part
# of a cloud run that would genuinely slow down a local Ollama run.
OCR_MAX_WORKERS = 1

# --------------------------------------------------------------------------
# Models
# --------------------------------------------------------------------------
# context_window and max_output are in tokens.
# input_cost and output_cost are US dollars per million tokens; 0.0 means the
# model runs on this laptop and costs nothing.
# chunk_pages / chunk_overlap are how much of a document goes in one request.

PROVIDERS = {
    "gemini": {
        "label": "Gemini",
        "env_key": "GEMINI_API_KEY",
        "local": False,
        "models": {
            "gemini-3.7-flash": {
                "label": "Gemini 3.7 Flash — fast, good default",
                "context_window": 1_000_000,
                "max_output": 65_536,
                "input_cost": 0.75,
                "output_cost": 3.75,
            },
            "gemini-3.5-flash-lite": {
                "label": "Gemini 3.5 Flash-Lite — fastest, cheapest",
                "context_window": 1_000_000,
                "max_output": 65_536,
                "input_cost": 0.10,
                "output_cost": 0.40,
            },
        },
        "default_model": "gemini-3.7-flash",
        "chunk_pages": 20,
        "chunk_overlap": 2,
    },
    "claude": {
        "label": "Claude",
        "env_key": "ANTHROPIC_API_KEY",
        "local": False,
        "models": {
            "claude-sonnet-4-6": {
                "label": "Claude Sonnet 4.6 — best on boundary cases",
                "context_window": 1_000_000,
                "max_output": 64_000,
                "input_cost": 3.00,
                "output_cost": 15.00,
            },
            "claude-haiku-4-5": {
                "label": "Claude Haiku 4.5 — quicker and cheaper",
                "context_window": 200_000,
                "max_output": 64_000,
                "input_cost": 1.00,
                "output_cost": 5.00,
            },
        },
        "default_model": "claude-sonnet-4-6",
        "chunk_pages": 20,
        "chunk_overlap": 2,
    },
    "ollama": {
        "label": "Ollama (runs on this laptop)",
        "env_key": None,  # no key needed
        "local": True,
        "models": {
            "qwen3:4b": {
                "label": "Qwen 3 4B — quickest local option",
                "context_window": 32_768,
                "max_output": 8_192,
                "input_cost": 0.0,
                "output_cost": 0.0,
            },
            "qwen2.5:7b": {
                "label": "Qwen 2.5 7B — slower, a little more accurate",
                "context_window": 32_768,
                "max_output": 8_192,
                "input_cost": 0.0,
                "output_cost": 0.0,
            },
            "qwen2.5:14b": {
                "label": "Qwen 2.5 14B — slowest, most accurate",
                "context_window": 32_768,
                "max_output": 8_192,
                "input_cost": 0.0,
                "output_cost": 0.0,
            },
        },
        "default_model": "qwen3:4b",
        # Smaller chunks locally. Not for context reasons — a 32k window fits a
        # 20-page chunk — but because a shorter step means quicker feedback and
        # less work lost if a long run is interrupted.
        "chunk_pages": 10,
        "chunk_overlap": 1,
        "host": os.getenv("OLLAMA_HOST", "http://localhost:11434"),
    },
}

DEFAULT_PROVIDER = "gemini"

# Confidential documents may only be processed by a provider marked local.
CONFIDENTIAL_PROVIDERS = [name for name, p in PROVIDERS.items() if p["local"]]

# --------------------------------------------------------------------------
# Running the work
# --------------------------------------------------------------------------

# Two independent queues. Cloud work is network-bound so several chunks can be
# in flight at once; local work is limited by memory bandwidth, so running two
# at a time would make both slower rather than either faster.
CLOUD_MAX_CONCURRENCY = 6
CLOUD_MIN_CONCURRENCY = 1
LOCAL_MAX_CONCURRENCY = 1

# How many extracted passages are classified in one request.
CLASSIFY_BATCH_SIZE = 10

# Two passages counting as the same one. Compared after whitespace and case are
# normalised, using difflib.SequenceMatcher.
#
# Loosened from the brief's original 0.90 after testing showed that number was
# stricter than it looks: on a typical passage, the second reading of a chunk
# overlap only needs to catch 4 extra words of surrounding text before the
# score drops below 0.90 and a genuine duplicate is missed. Checked 0.85
# against real passages from the coded data before choosing it — even the two
# most similarly-worded distinct passages in document 0007 (both following the
# same "Taxon: based on X data, abundance/diversity vary..." template) only
# reached 0.53, so there is a wide margin before this risks merging two
# genuinely different passages.
DEDUPE_THRESHOLD = 0.85

# How close a quoted passage must be to the source text before it is accepted
# as genuinely verbatim.
VERBATIM_THRESHOLD = 0.95

# A failed request is retried once, then the error is reported and whatever has
# been extracted so far is kept.
MAX_RETRIES = 1

# Rough characters-per-token, used only for the up-front size estimate shown
# before a run. The real count comes from the provider.
CHARS_PER_TOKEN = 4.0
