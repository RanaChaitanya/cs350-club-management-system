import logging
from core.scheduler import periodic_job
from . import services

logger = logging.getLogger(__name__)

@periodic_job(minutes=1)
def expire_return_requests(now):
    expired = services.expire_return_requests(now=now)

    if expired:
        logger.info("Expired %s return request(s).", expired,)