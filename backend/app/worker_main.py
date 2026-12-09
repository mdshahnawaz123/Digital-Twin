"""Platform job queue: a worker process separate from the web server.

    MT_WORKER_MODE=external   (web server: do not run the in-process worker)
    python -m app.worker_main  (one or more of these, on the same or other machines)

Each worker claims jobs atomically (see worker.claim_next_job), beats a heartbeat while a job runs, and every minute
puts back jobs whose worker stopped beating for longer than the lease (MT_JOB_LEASE_S, default 600 s; failed after
3 attempts). Stops cleanly on Ctrl+C / SIGTERM after the current job.
"""
import logging
import signal
import time

from app.config import settings
from app.worker import WORKER_ID, process_next_queued_job, requeue_stale_jobs

logger = logging.getLogger("app.worker_main")
_stop = False


def _ask_stop(*_):
    global _stop
    _stop = True


def run(poll_s: float = 1.0, max_jobs: int = 0) -> int:
    """Run until stopped (or until `max_jobs` jobs were processed, for tests). Returns the number processed."""
    settings.ensure_directories()
    done, last_lease = 0, 0.0
    while not _stop:
        if time.time() - last_lease > 60:
            last_lease = time.time()
            requeue_stale_jobs()
        if process_next_queued_job(WORKER_ID):
            done += 1
            if max_jobs and done >= max_jobs:
                break
        else:
            if max_jobs:
                break
            time.sleep(poll_s)
    return done


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    signal.signal(signal.SIGINT, _ask_stop)
    signal.signal(signal.SIGTERM, _ask_stop)
    logger.info(f"Worker {WORKER_ID} started")
    n = run()
    logger.info(f"Worker {WORKER_ID} stopped after {n} jobs")
