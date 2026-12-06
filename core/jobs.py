import logging

from django.utils import timezone

from core.retention import enforce_retention
from core.scheduler import periodic_job

logger = logging.getLogger(__name__)


@periodic_job(hours=1)
def heartbeat(now):
    logger.info("Scheduler alive at %s", timezone.localtime(now).isoformat(timespec="minutes"))


@periodic_job(hours=1)
def purge_expired_member_data(now):
    contacts, photos = enforce_retention(now=now)
    if contacts or photos:
        logger.info("Retention cleared %s contact numbers and purged %s photos.", contacts, photos)
