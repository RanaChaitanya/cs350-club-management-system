import logging
import signal
import threading

from django.core.management.base import BaseCommand
from django.db import close_old_connections
from django.utils import timezone
from django.utils.module_loading import autodiscover_modules

from core import scheduler

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Run periodic jobs registered with @periodic_job (see core/scheduler.py)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--once",
            action="store_true",
            help="Run every registered job once and exit.",
        )
        parser.add_argument(
            "--tick",
            type=int,
            default=60,
            help="Seconds between checks for due jobs (default: 60).",
        )

    def handle(self, *args, once, tick, **options):
        autodiscover_modules("jobs")
        names = ", ".join(job.name for job in scheduler.registry.jobs) or "none"
        logger.info("Registered jobs: %s", names)

        if once:
            scheduler.registry.run_due(timezone.now())
            return

        stop = threading.Event()
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda *_: stop.set())

        logger.info("Scheduler started, checking every %s s", tick)
        while not stop.is_set():
            # A long-running process must drop stale database connections
            # itself; Django only does this automatically around web requests.
            close_old_connections()
            scheduler.registry.run_due(timezone.now())
            stop.wait(tick)
        logger.info("Scheduler stopped")
