import logging

from django.utils import timezone

from core.scheduler import periodic_job

logger = logging.getLogger(__name__)


@periodic_job(hours=1)
def heartbeat(now):
    logger.info("Scheduler alive at %s", timezone.localtime(now).isoformat(timespec="minutes"))
