"""
Resume or redo stage 3 for a run whose passages are already stored.

This is the tool pipeline.py's own error message points at when stage 3
fails partway through: "Classification stopped partway through: ... 19
passages were found and saved; re-run classification alone once the
problem is fixed." That message existed before this file did -- a genuine
provider outage (Gemini returning 503 for several minutes straight) ran out
the retry budget and failed a run whose extraction had already succeeded
and cost real money, with nothing to act on the message's own advice.

Two situations this covers:

  Resuming after a failure (the default). Stage 2 is never touched --
  nothing is re-read, nothing is paid for twice. run_classification() is
  already written to pick up only passages still marked unclassified, so
  this just calls it again against the same run_id.

  Coding a run over from scratch, with --fresh. For when framework.py or
  examples.json has changed since the run's own coding, and its OLD coded
  rows need discarding rather than a second, contradictory copy added
  alongside them. Resets every non-Other-Info passage back to unclassified
  and deletes the run's existing research_needs and addressing_research_needs
  rows first, then classifies everything again.

Usage:
    python tools/reclassify.py RUN_ID
    python tools/reclassify.py RUN_ID --fresh
    python tools/reclassify.py RUN_ID --provider claude --model claude-sonnet-4-6

RUN_ID is shown in the interface's run history, or in the error message this
tool exists to answer.
"""

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config
from src import classify, cost, db, examples
from src.pipeline import STAGE3_TARGET_MAX_TOKENS, _output_room
from src.providers import get_provider
from src.providers.base import ProviderError


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("run_id", help="The run to reclassify — from the interface's run history.")
    parser.add_argument(
        "--fresh",
        action="store_true",
        help=(
            "Discard this run's existing coded rows and code every passage again "
            "from scratch, for a framework or examples.json change. Without this, "
            "only passages not yet coded are picked up — the right choice for "
            "resuming after a provider failure."
        ),
    )
    parser.add_argument("--provider", help="Override the provider the run originally used.")
    parser.add_argument("--model", help="Override the model the run originally used.")
    args = parser.parse_args()

    run = db.get_run(args.run_id)
    if run is None:
        print(f"No such run: {args.run_id}", file=sys.stderr)
        return 1

    doc_id = run["doc_id"]
    document = db.get_document(doc_id) or {"doc_id": doc_id, "confidential": 0}
    provider_key = args.provider or run["provider"]
    model_id = args.model or run["model"]
    confidential = bool(document.get("confidential"))

    if provider_key not in config.PROVIDERS:
        print(f"Unknown provider: {provider_key}", file=sys.stderr)
        return 1
    if model_id not in config.PROVIDERS[provider_key]["models"]:
        print(f"'{model_id}' is not a model {config.PROVIDERS[provider_key]['label']} offers.", file=sys.stderr)
        return 1
    if confidential and provider_key not in config.CONFIDENTIAL_PROVIDERS:
        print(
            f"Document {doc_id} is marked confidential and cannot be sent to "
            f"{config.PROVIDERS[provider_key]['label']}. Pick a local provider with --provider.",
            file=sys.stderr,
        )
        return 1

    try:
        provider = get_provider(provider_key, model_id, confidential=confidential)
    except ProviderError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    model_spec = config.PROVIDERS[provider_key]["models"][model_id]

    if args.fresh:
        print("Discarding this run's existing coded rows and starting stage 3 over...")
        db.delete_coded_rows_for_run(args.run_id)
        reset = db.reset_classification(args.run_id)
        print(f"  {reset} passage(s) reset to unclassified.")

    to_code = len(db.passages_to_classify(args.run_id))
    if to_code == 0:
        print("Nothing left to classify — every passage for this run is already coded.")
        return 0
    print(f"{to_code} passage(s) to code, using {config.PROVIDERS[provider_key]['label']} / {model_spec['label']}...")

    # Seeded from what the run has already spent, not zero — a resumed run
    # may already have paid for all of stage 2 and part of stage 3, and the
    # number written back has to be the true total cost of the run, not
    # just of this one additional pass over it.
    usage_totals = {
        "input_tokens": run.get("input_tokens") or 0,
        "output_tokens": run.get("output_tokens") or 0,
        "cached_tokens": run.get("cached_tokens") or 0,
    }

    def record_usage(usage: dict | None) -> None:
        if usage is None:
            return
        usage_totals["input_tokens"] += usage.get("input_tokens", 0)
        usage_totals["output_tokens"] += usage.get("output_tokens", 0)
        usage_totals["cached_tokens"] += usage.get("cached_tokens", 0)
        estimate = cost.actual_cost_from_usage(
            provider_key,
            model_id,
            usage_totals["input_tokens"],
            usage_totals["output_tokens"],
            usage_totals["cached_tokens"],
        )
        db.update_run(
            args.run_id,
            input_tokens=usage_totals["input_tokens"],
            output_tokens=usage_totals["output_tokens"],
            cached_tokens=usage_totals["cached_tokens"],
            actual_cost=round(estimate.total_cost, 6),
        )

    def on_batch_done(done: int, total: int, totals: dict, usage: dict) -> None:
        record_usage(usage)
        print(f"  {done} of {total} passages coded...")

    db.update_run(args.run_id, status="classifying", stage="Coding against the framework", error="")
    try:
        totals = classify.run_classification(
            provider,
            args.run_id,
            examples=examples.load_examples(),
            max_tokens=_output_room(model_spec, STAGE3_TARGET_MAX_TOKENS),
            on_batch_done=on_batch_done,
        )
    except ProviderError as exc:
        db.update_run(
            args.run_id,
            status="failed",
            error=f"Classification stopped partway through again: {exc}. Re-run this tool once the problem is fixed.",
            finished_at=_now(),
        )
        print(f"\nStopped: {exc}", file=sys.stderr)
        print("Whatever was coded before this is saved — run this again once the problem clears.", file=sys.stderr)
        return 1

    rows_written = sum(totals.values())
    total_rows = db.count_rows("research_needs", doc_id) + db.count_rows("addressing_research_needs", doc_id)
    db.update_run(
        args.run_id,
        status="done",
        stage="Done",
        rows_written=rows_written,
        finished_at=_now(),
        message=(
            f"Classification resumed and completed: {totals.get('research_needs', 0)} more research needs, "
            f"{totals.get('addressing_research_needs', 0)} more addressing rows this pass "
            f"({total_rows} total now stored for {doc_id})."
        ),
    )
    print(f"\nDone. {rows_written} row(s) written this pass; {total_rows} total now stored for {doc_id}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
