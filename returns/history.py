"""Batch-load history for rentals already authorized by the caller."""

from collections import defaultdict
from core.models import Photo, PhotoKind, RentalStatus, StatusLog, Warning, Item, Rental
from rentals.services import days_late
from django.db.models import Count, F, Q
from django.utils import timezone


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
    ).select_related("changed_by").order_by("changed_at", "pk"):
        logs[log.target_id].append(log)

    for photo in Photo.objects.filter(
        rental_id__in=ids,
        kind__in=[PhotoKind.HANDOVER, PhotoKind.CHECK_IN,],
        purged_at__isnull=True,
    ).order_by("uploaded_at", "pk"):
        photos[photo.rental_id, photo.kind].append(photo)

    for warning in Warning.objects.filter(
        rental_id__in=ids,
    ).select_related("issued_by").order_by("issued_at", "pk"):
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


def search_rental_history(*, start_date=None, end_date=None, status="", member="", item="",):
    rentals = Rental.objects.select_related(
        "item",
        "member",
        "lost_settled_by",
    )

    if start_date:
        rentals = rentals.filter(requested_at__date__gte=start_date,)
    if end_date:
        rentals = rentals.filter(requested_at__date__lte=end_date,)
    if status:
        rentals = rentals.filter(status=status)
    if member:
        rentals = rentals.filter(Q(member__name__icontains=member) | Q(member__user_id__icontains=member))
    if item:
        rentals = rentals.filter(Q(item__name__icontains=item) | Q(item__unique_number__icontains=item))
    return rentals.order_by("-requested_at", "-pk")


def get_item_statistics(*, start_date=None, end_date=None, item="", now=None,):
    now = timezone.now() if now is None else now

    rented = Q(rentals__handed_over_at__isnull=False, rentals__handed_over_at__lte=now,)
    if start_date:
        rented &= Q(rentals__handed_over_at__date__gte=start_date,)
    if end_date:
        rented &= Q(rentals__handed_over_at__date__lte=end_date, )

    overdue = (
        Q(rentals__status=RentalStatus.ON_LOAN, rentals__due_at__lt=now,)
        | Q(rentals__status=RentalStatus.RETURN_REQUESTED, rentals__due_at__lt=now,)
        & (Q(rentals__return_expires_at__lte=now) | Q(rentals__return_expires_at__isnull=True))
        | Q(
            rentals__status=RentalStatus.RETURN_REQUESTED,
            rentals__return_expires_at__gt=now,
            rentals__return_requested_at__gt=F("rentals__due_at"),
        )
        | Q(rentals__status=RentalStatus.RETURNED, rentals__return_requested_at__gt=F("rentals__due_at"),)
        | Q(rentals__status=RentalStatus.LOST, rentals__due_at__lt=now,)
    )

    items = Item.objects.all()
    if item:
        items = items.filter(Q(name__icontains=item) | Q(unique_number__icontains=item))

    return items.annotate(
        rental_count=Count("rentals", filter=rented,),
        overdue_count=Count("rentals", filter=rented & overdue,),
    ).order_by("-rental_count", "name", "pk")