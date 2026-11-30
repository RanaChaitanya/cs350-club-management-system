
"""Batch-load history for rentals already authorized by the caller."""

from collections import defaultdict
from core.models import Photo, PhotoKind, RentalStatus, StatusLog, Warning
from rentals.services import days_late


def attach_rental_history(rentals):
    rentals = list(rentals)
    if not rentals:
        return

    ids = [rental.pk for rental in rentals]
    logs = defaultdict(list)
    photos = defaultdict(list)
    warnings = defaultdict(list)

    for log in StatusLog.objects.filter(
        target_type=StatusLog.TargetType.RENTAL,
        target_id__in=ids,
    ).order_by("changed_at", "pk"):
        logs[log.target_id].append(log)

    for photo in Photo.objects.filter(
        rental_id__in=ids,
        kind__in=[PhotoKind.HANDOVER, PhotoKind.CHECK_IN,],
        purged_at__isnull=True,
    ).order_by("uploaded_at", "pk"):
        photos[photo.rental_id, photo.kind].append(photo)

    for warning in Warning.objects.filter(
        rental_id__in=ids,
    ).order_by("issued_at", "pk"):
        warnings[warning.rental_id].append(warning)

    for rental in rentals:
        rental.history_logs = logs[rental.pk]
        rental.handover_photos = photos[rental.pk, PhotoKind.HANDOVER]
        rental.check_in_photos = photos[rental.pk, PhotoKind.CHECK_IN]
        rental.history_warnings = warnings[rental.pk]

        rental.final_days_late = (
            days_late(rental.due_at, requested_at=rental.return_requested_at)
            if rental.status == RentalStatus.RETURNED
            and rental.due_at
            and rental.return_requested_at
            else None
        )