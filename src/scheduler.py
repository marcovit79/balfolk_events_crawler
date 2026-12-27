#!/usr/bin/env python3
"""APScheduler-based cron runner for executing batch_build.py on a schedule.

Environment variables:
    CRON_EXPRESSION  Standard 5-field cron expression (default: "0 8 * * *" — every day at 08:00)
    RUN_ON_STARTUP   "true"/"1"/"yes" to run once immediately on start (default: "true")

Any CLI arguments passed to this script are forwarded verbatim to batch_build.py.
"""

from __future__ import annotations

import logging
import os
import signal
import subprocess
import sys
from pathlib import Path
from typing import Sequence

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger

DEFAULT_CRON_EXPRESSION = "0 8 * * *"
BATCH_BUILD_SCRIPT = Path(__file__).resolve().parent / "batch_build.py"

logger = logging.getLogger("scheduler")


def _env_truthy(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def run_batch_build(extra_args: Sequence[str]) -> None:
    """Invoke batch_build.py as a subprocess and log non-zero exit codes."""
    cmd = [sys.executable, str(BATCH_BUILD_SCRIPT), *extra_args]
    logger.info("Running: %s", " ".join(cmd))
    result = subprocess.run(cmd, check=False)
    if result.returncode != 0:
        logger.error("batch_build.py exited with code %d", result.returncode)


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    forwarded_args = list(sys.argv[1:] if argv is None else argv)
    cron_expr = (os.environ.get("CRON_EXPRESSION") or DEFAULT_CRON_EXPRESSION).strip()
    run_on_startup = _env_truthy("RUN_ON_STARTUP", default=True)

    try:
        trigger = CronTrigger.from_crontab(cron_expr)
    except ValueError as exc:
        logger.error("Invalid CRON_EXPRESSION %r: %s", cron_expr, exc)
        return 2

    scheduler = BlockingScheduler()
    scheduler.add_job(
        run_batch_build,
        trigger=trigger,
        args=[forwarded_args],
        id="batch_build",
        name="Balfolk events batch build",
        max_instances=1,
        coalesce=True,
    )

    def _shutdown(signum: int, _frame: object) -> None:
        logger.info("Received signal %s; shutting down scheduler...", signum)
        scheduler.shutdown(wait=False)

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)

    logger.info(
        "Scheduler starting with CRON_EXPRESSION=%r (RUN_ON_STARTUP=%s)",
        cron_expr,
        run_on_startup,
    )

    if run_on_startup:
        run_batch_build(forwarded_args)

    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        pass

    logger.info("Scheduler stopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
