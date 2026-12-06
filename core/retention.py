"""Apply the club's one-year retention rules without removing its rental history."""

import logging
from calendar import monthrange

from django.db import transaction
from django.utils import timezone

from core.models import Member, Photo, PhotoKind, RentalStatus

logger = logging.getLogger(__name__)


def enforce_retention(*, now=None):
    now = timezone.now() if now is None else now
    local_now = timezone.localtime(now, timezone.get_default_timezone())
    prior_year = local_now.year - 1
    cutoff = local_now.replace(
        year=prior_year, day=min(local_now.day, monthrange(prior_year, local_now.month)[1])
    )
    contacts = Member.objects.filter(
        is_active=False, deactivated_at__lte=cutoff, contact_number__isnull=False
    ).update(contact_number=None)

    expired_photos = Photo.objects.filter(
        rental__status=RentalStatus.RETURNED,
        rental__checked_in_at__lte=cutoff,
        kind__in=(PhotoKind.HANDOVER, PhotoKind.CHECK_IN),
        purged_at__isnull=True,
    )
    purged = 0
    for photo_id in expired_photos.order_by("pk").values_list("pk", flat=True).iterator():
        try:
            with transaction.atomic():
                photo = (
                    Photo.objects.select_for_update()
                    .filter(pk=photo_id, purged_at__isnull=True)
                    .first()
                )
                if photo is None:
                    continue
                # Delete the file first so a storage failure stays eligible for retry.
                photo.image.storage.delete(photo.image.name)
                photo.purged_at = now
                photo.save(update_fields=["purged_at"])
        except OSError:
            logger.exception("Could not purge expired photo %s. Retention will retry it.", photo_id)
        else:
            purged += 1

    return contacts, purged
