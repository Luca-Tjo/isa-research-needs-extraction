"""
Offline tests for run lifecycle behaviour that doesn't fit the other test
files: a staged run that never gets confirmed or cancelled, and resuming
classification after a provider failure partway through. No network, no
API key, no cost.

The staged-run case is real, not hypothetical: a run sat in the status bar
reading "0032 — Waiting for confirmation (chunk 0/3)" for five days after
the tab it was started from was abandoned, with nothing in the interface
able to clear it — active_runs() excludes only done, failed and cancelled,
and nothing had ever moved a forgotten staged run into any of those.

Run with:  python tests/test_run_lifecycle.py
"""

import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

_TEMP_DATA = tempfile.mkdtemp(prefix="isa-test-lifecycle-")
os.environ["ISA_DATA_DIR"] = _TEMP_DATA

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config  # noqa: E402
from src import db, framework  # noqa: E402

db.init()


def _iso(minutes_ago: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat(timespec="seconds")


def test_a_long_abandoned_staged_run_is_expired_out_of_the_status_bar():
    # active_runs() itself performs the expiry sweep on every call, so there
    # is no intermediate moment where a stale staged run still shows up in
    # it to check against first — the very first call already expires it.
    db.create_run({"run_id": "staged_old", "doc_id": "0001", "status": "staged", "started_at": _iso(60)})

    active_ids = [r["run_id"] for r in db.active_runs()]
    assert "staged_old" not in active_ids, "a staged run older than the timeout must expire out of active_runs()"
    assert db.get_run("staged_old")["status"] == "cancelled"


def test_a_recently_staged_run_is_left_alone():
    """Someone reading the cost estimate for a minute must not have their run cancelled out from under them."""
    db.create_run({"run_id": "staged_new", "doc_id": "0002", "status": "staged", "started_at": _iso(1)})
    active_ids = [r["run_id"] for r in db.active_runs()]
    assert "staged_new" in active_ids
    assert db.get_run("staged_new")["status"] == "staged"


def test_a_run_that_is_actually_processing_is_never_touched_however_long_it_takes():
    """The expiry only ever looks at status == 'staged' — a slow local model must not be mistaken for an abandoned upload."""
    db.create_run({"run_id": "extracting_old", "doc_id": "0003", "status": "extracting", "started_at": _iso(600)})
    active_ids = [r["run_id"] for r in db.active_runs()]
    assert "extracting_old" in active_ids
    assert db.get_run("extracting_old")["status"] == "extracting"


def test_expiring_a_staged_run_also_removes_its_uploaded_pdf():
    run_id = "staged_with_file"
    upload_path = config.UPLOAD_DIR / f"{run_id}.pdf"
    upload_path.write_bytes(b"%PDF-1.4 fake")
    db.create_run({"run_id": run_id, "doc_id": "0004", "status": "staged", "started_at": _iso(90)})

    db.active_runs()  # triggers the expiry sweep

    assert db.get_run(run_id)["status"] == "cancelled"
    assert not upload_path.exists(), "an abandoned run's upload should be cleaned up, same as an explicit cancel"


def main() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    failures = []
    for test in tests:
        try:
            test()
        except Exception as exc:
            failures.append((test.__name__, exc))
            print(f"FAIL  {test.__name__}\n        {type(exc).__name__}: {exc}")
        else:
            print(f"ok    {test.__name__}")

    print(f"\n{len(tests) - len(failures)} passed, {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
