"""
Loads the worked examples built by tools/build_examples.py.

Kept as its own small module rather than read directly wherever examples are
needed, so classify.py and app.py both go through one place — and so the file
can be edited by hand (the brief's own instruction: "so I can edit them
without touching the prompt logic") without anything else needing to change.
"""

import json
from pathlib import Path

EXAMPLES_PATH = Path(__file__).parent / "examples.json"


def load_examples() -> list[dict]:
    """
    Read examples.json and return the combined list stage 3 sends to the model.

    Table 1 and Table 2 examples are combined into one list — prompts.py does
    not need to know which table an example came from, only what it looks
    like coded. Returns an empty list, not an error, if the file is missing:
    stage 3 still works with no examples, just with less guidance.
    """
    if not EXAMPLES_PATH.exists():
        return []

    data = json.loads(EXAMPLES_PATH.read_text(encoding="utf-8"))
    return data.get("table1_research_needs", []) + data.get("table2_addressing_research_needs", [])


def known_limitations() -> str:
    """The note on what the example set does not cover, for display or logging."""
    if not EXAMPLES_PATH.exists():
        return "No examples.json found — run tools/build_examples.py."
    data = json.loads(EXAMPLES_PATH.read_text(encoding="utf-8"))
    return data.get("known_limitations", "")
