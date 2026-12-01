import logging
from core.scheduler import periodic_job
from . import services

logger = logging.getLogger(__name__)

@periodic_job(minutes=1)
def expire_return_requests(now):
    expired = services.expire_return_requests(now=now)

    if expired:
        logger.info("Expired %s return request(s).", expired,)

@periodic_job(minutes=1)
def process_overdue_notifications(now):
    processed = services.process_overdue_notifications(now=now,)
    if processed:
        logger.info("Processed %s rental notification event(s).", processed,)