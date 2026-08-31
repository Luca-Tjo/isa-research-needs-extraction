"""
The two-lane background job runner.

Local and cloud work run on two separate queues, each driven by its own
background thread, so a confidential document grinding through Ollama
overnight never blocks — or is blocked by — a cloud document Luca is
actively waiting on. Within one cloud document, stage 2's chunk calls fan
out across several threads at once (see pipeline.py), which is what gets a
200-page document down to a couple of minutes; a local document processes
one chunk at a time, since CPU inference does not get faster by asking for
more of it simultaneously — it would just make each one slower.

This module does not know what "processing a run" actually means. app.py
registers that function once at start-up with set_handler(); jobs.py only
owns the queueing and the two worker threads.
"""

import logging
import queue
import threading
from typing import Callable, Optional

from src import db

log = logging.getLogger(__name__)

LANES = ("local", "cloud")


class JobRunner:
    """Two FIFO queues, two worker threads, one shared error-handling path."""

    def __init__(self):
        self._queues: dict[str, "queue.Queue[str]"] = {lane: queue.Queue() for lane in LANES}
        self._handler: Optional[Callable[[str], None]] = None
        self._started = False

    def set_handler(self, fn: Callable[[str], None]) -> None:
        """
        Register the function that actually processes one run.

        fn(run_id) does the real work — reading the PDF, extracting,
        classifying — and is expected to update the run's own status as it
        goes via src.db.update_run(). Registered separately from the queueing
        machinery so this module can be tested without a real pipeline.
        """
        self._handler = fn

    def start(self) -> None:
        """Start the two worker threads. Safe to call more than once."""
        if self._started:
            return
        for lane in LANES:
            thread = threading.Thread(target=self._worker_loop, args=(lane,), daemon=True)
            thread.start()
        self._started = True

    def submit(self, run_id: str, lane: str) -> None:
        """Queue a run for processing on the given lane."""
        if lane not in self._queues:
            raise ValueError(f"Unknown lane: {lane!r}. Expected one of {LANES}.")
        self._queues[lane].put(run_id)

    def queue_depth(self, lane: str) -> int:
        """How many runs are waiting behind the one currently processing."""
        return self._queues[lane].qsize()

    def _worker_loop(self, lane: str) -> None:
        work_queue = self._queues[lane]
        while True:
            run_id = work_queue.get()
            try:
                if self._handler is None:
                    raise RuntimeError("No job handler registered — call set_handler() before start().")
                self._handler(run_id)
            except Exception as exc:
                # A run that fails should not take the worker thread down with
                # it — the next queued run, local or cloud, still has to run.
                log.exception("Run %s failed on the %s lane", run_id, lane)
                db.update_run(run_id, status="failed", error=str(exc))
            finally:
                work_queue.task_done()


# One runner, shared by the whole app — created here rather than in app.py so
# that pipeline.py and app.py can both import the same instance without
# either owning it.
runner = JobRunner()
