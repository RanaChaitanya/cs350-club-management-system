from django.core.paginator import Page, Paginator
from django.db.models import Prefetch, Q
from django.urls import reverse
from django.utils.translation import gettext as _

from core.models import Item, Photo, Rental, StatusLog
from core.models.choices import ItemStatus, PhotoKind, RentalStatus


def filter_items(params, *, per_page: int = 20) -> Page:
    """Return a paginated, query-efficient page of items filtered by q, type, and status."""
    queryset = Item.objects.all()

    q = (params.get("q") or "").strip()
    if q:
        queryset = queryset.filter(Q(name__icontains=q) | Q(unique_number__icontains=q))

    item_type = (params.get("type") or "").strip()
    if item_type:
        queryset = queryset.filter(type=item_type)

    status = (params.get("status") or "").strip()
    if status in ItemStatus.values:
        queryset = queryset.filter(status=status)

    registration_photos_qs = Photo.objects.filter(
        kind=PhotoKind.REGISTRATION,
        purged_at__isnull=True,
    ).order_by("uploaded_at", "pk")

    queryset = queryset.order_by("unique_number").prefetch_related(
        Prefetch("photos", queryset=registration_photos_qs, to_attr="registration_photos")
    )

    paginator = Paginator(queryset, per_page)
    return paginator.get_page(params.get("page"))


def item_types() -> list[str]:
    """Return sorted distinct non-empty item types."""
    types = (
        Item.objects.exclude(type="")
        .values_list("type", flat=True)
        .distinct()
    )
    return sorted(types)


def due_date_for(item: Item):
    """Return due_at if the item is currently On Loan or Awaiting Check-in, else None."""
    if item.status not in (ItemStatus.ON_LOAN, ItemStatus.AWAITING_CHECKIN):
        return None
    return (
        Rental.objects.filter(
            item=item,
            status__in=(RentalStatus.ON_LOAN, RentalStatus.RETURN_REQUESTED),
        )
        .values_list("due_at", flat=True)
        .first()
    )


def _format_item_status(value: str | None) -> str:
    if not value:
        return _("None")
    try:
        return ItemStatus(value).label
    except ValueError:
        return value


def _format_rental_status(value: str | None) -> str:
    if not value:
        return _("None")
    try:
        return RentalStatus(value).label
    except ValueError:
        return value


def build_item_history(item: Item) -> list[dict]:
    """Merge the item's complete status, rental, and photo history oldest first."""
    entries: list[dict] = []

    item_logs = StatusLog.objects.filter(
        target_type=StatusLog.TargetType.ITEM,
        target_id=item.pk,
    ).select_related("changed_by").order_by("pk")

    for log in item_logs:
        if log.previous_status is None:
            label = _("Registered")
        else:
            prev_label = _format_item_status(log.previous_status)
            new_label = _format_item_status(log.new_status)
            label = f"{prev_label} → {new_label}"
        entries.append(
            {
                "when": log.changed_at,
                "label": label,
                "actor": log.changed_by.name if log.changed_by else _("System"),
                "detail": log.reason or "",
                "link": None,
            }
        )

    rentals = {
        rental.pk: rental
        for rental in Rental.objects.filter(item=item).select_related("member")
    }

    if rentals:
        rental_logs = StatusLog.objects.filter(
            target_type=StatusLog.TargetType.RENTAL,
            target_id__in=rentals.keys(),
        ).select_related("changed_by").order_by("pk")

        for log in rental_logs:
            rental = rentals[log.target_id]
            prev_label = _format_rental_status(log.previous_status)
            new_label = _format_rental_status(log.new_status)
            entries.append(
                {
                    "when": log.changed_at,
                    "label": (
                        f"Rental #{rental.pk} ({rental.member.name}): "
                        f"{prev_label} → {new_label}"
                    ),
                    "actor": log.changed_by.name if log.changed_by else _("System"),
                    "detail": log.reason or "",
                    "link": None,
                }
            )

    item_photos = Photo.objects.filter(item=item).select_related("uploaded_by").order_by("pk")
    for photo in item_photos:
        entries.append(
            {
                "when": photo.uploaded_at,
                "label": _("%(kind)s photo uploaded") % {"kind": photo.get_kind_display()},
                "actor": photo.uploaded_by.name if photo.uploaded_by else _("System"),
                "detail": _("Removed") if photo.purged_at else "",
                "link": reverse("items:photo", args=[photo.pk]) if not photo.purged_at else None,
            }
        )

    if rentals:
        rental_photos = Photo.objects.filter(
            rental_id__in=rentals.keys()
        ).select_related("uploaded_by", "rental__member").order_by("pk")

        for photo in rental_photos:
            entries.append(
                {
                    "when": photo.uploaded_at,
                    "label": (
                        f"Rental #{photo.rental_id} ({photo.rental.member.name}): "
                        f"{photo.get_kind_display()} photo"
                    ),
                    "actor": photo.uploaded_by.name if photo.uploaded_by else _("System"),
                    "detail": _("Removed") if photo.purged_at else "",
                    "link": (
                        reverse("rentals:photo", args=[photo.pk])
                        if not photo.purged_at
                        else None
                    ),
                }
            )

    entries.sort(key=lambda entry: entry["when"])
    return entries
