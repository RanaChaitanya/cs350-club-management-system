import logging

from core.scheduler import periodic_job

from . import services

logger = logging.getLogger(__name__)


@periodic_job(minutes=5)
def expire_pickups(now):
    """FR-REQ-09: revoke approvals whose 72-hour pickup window has ended."""
    expired = services.expire_pickups(now=now)
    if expired:
        logger.info("Expired %s pickup(s).", expired)
