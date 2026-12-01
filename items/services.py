import mimetypes
import re

from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from core.models import Item, ItemPart, Photo, Rental, StatusLog
from core.models.choices import ItemStatus, PhotoKind, RentalStatus
from core.permissions import user_is_manager
from core.photos import atomic_with_files
from rentals.integrations import log_status_change

ACTIVE_RENTAL_STATUSES = (
    RentalStatus.APPROVED,
    RentalStatus.ON_LOAN,
    RentalStatus.RETURN_REQUESTED,
)

PREFIX_RE = re.compile(r"^[A-Z0-9]{2,6}$")


class ItemActionError(Exception):
    """Domain validation or state-transition error for item operations."""

    def __init__(self, message: str):
        self.message = message
        super().__init__(message)


def _require_manager(actor) -> None:
    if (
        not actor
        or not getattr(actor, "is_active", False)
        or not user_is_manager(actor)
    ):
        raise ItemActionError(_("Only equipment managers can perform this action."))


def _lock_item(item_id: int) -> Item:
    try:
        return Item.objects.select_for_update().get(pk=item_id)
    except Item.DoesNotExist as exc:
        raise ItemActionError(_("The requested item does not exist.")) from exc


def default_prefix(type_name: str) -> str:
    """Return the first 3 alphanumeric characters upper-cased, or 'ITM' if fewer than 2 exist."""
    cleaned = re.sub(r"[^A-Za-z0-9]", "", type_name or "").upper()
    return cleaned[:3] if len(cleaned) >= 2 else "ITM"


def next_unique_number(prefix: str) -> str:
    """Compute the next sequential PREFIX-NNN number without ever reusing gaps."""
    normalized = prefix.strip().upper()
    pattern = re.compile(rf"^{re.escape(normalized)}-(\d+)$")
    existing = Item.objects.filter(
        unique_number__startswith=f"{normalized}-"
    ).values_list("unique_number", flat=True)

    max_num = 0
    for code in existing:
        match = pattern.match(code)
        if match:
            max_num = max(max_num, int(match.group(1)))
    return f"{normalized}-{max_num + 1:03d}"


def has_active_rental(item: Item) -> bool:
    """Return True if the item has an Approved, On Loan, or Return Requested rental."""
    return Rental.objects.filter(item=item, status__in=ACTIVE_RENTAL_STATUSES).exists()


def _detect_mime_type(upload) -> str:
    content_type = getattr(upload, "content_type", "") or ""
    if content_type:
        return content_type
    guessed, _ = mimetypes.guess_type(getattr(upload, "name", ""))
    return guessed or "application/octet-stream"


def _save_registration_photos(*, item: Item, uploads, manager, saved) -> None:
    for upload in uploads:
        photo = Photo(
            item=item,
            kind=PhotoKind.REGISTRATION,
            image=upload,
            file_size_bytes=upload.size,
            mime_type=_detect_mime_type(upload),
            uploaded_by=manager,
        )
        photo.save()
        saved.track(photo.image)


def _validate_parts_list(parts: list[dict]) -> list[dict]:
    if not parts:
        raise ItemActionError(_("At least one part is required."))
    cleaned = []
    seen = set()
    for part in parts:
        part_name = (part.get("name") or "").strip()
        quantity = part.get("quantity")
        if not part_name:
            raise ItemActionError(_("Each part must have a name."))
        if not isinstance(quantity, int) or quantity < 1 or quantity > 999:
            raise ItemActionError(_("Part quantity must be between 1 and 999."))
        key = part_name.lower()
        if key in seen:
            raise ItemActionError(_("Duplicate part names are not allowed."))
        seen.add(key)
        cleaned.append({"name": part_name, "quantity": quantity})
    return cleaned


def register_item(
    *,
    manager,
    name: str,
    type: str,
    storage_location: str = "",
    condition_note: str = "",
    parts: list[dict],
    photos: list,
    number_prefix: str | None = None,
) -> Item:
    """Register a new equipment item with 1-5 photos, parts list, and initial status log."""
    _require_manager(manager)

    clean_name = (name or "").strip()
    clean_type = (type or "").strip()
    if not clean_name:
        raise ItemActionError(_("Item name is required."))
    if not clean_type:
        raise ItemActionError(_("Item type is required."))

    if not photos or len(photos) < 1 or len(photos) > 5:
        raise ItemActionError(_("Upload between 1 and 5 registration photos."))

    cleaned_parts = _validate_parts_list(parts)

    raw_prefix = (number_prefix or "").strip().upper()
    prefix = raw_prefix if raw_prefix else default_prefix(clean_type)
    if not PREFIX_RE.match(prefix):
        raise ItemActionError(
            _("Number prefix must be 2 to 6 letters or digits (for example, CAM).")
        )

    with atomic_with_files() as saved:
        item = None
        for _attempt in range(5):
            unique_number = next_unique_number(prefix)
            try:
                with transaction.atomic():
                    item = Item.objects.create(
                        unique_number=unique_number,
                        name=clean_name,
                        type=clean_type,
                        status=ItemStatus.AVAILABLE,
                        storage_location=(storage_location or "").strip(),
                        condition_note=(condition_note or "").strip(),
                    )
                break
            except IntegrityError:
                item = None

        if item is None:
            raise ItemActionError(
                _("Could not allocate a unique item number. Please try again.")
            )

        ItemPart.objects.bulk_create(
            [
                ItemPart(item=item, name=part["name"], quantity=part["quantity"])
                for part in cleaned_parts
            ]
        )

        _save_registration_photos(item=item, uploads=photos, manager=manager, saved=saved)

        log_status_change(
            target_type=StatusLog.TargetType.ITEM,
            target_id=item.pk,
            previous_status=None,
            new_status=ItemStatus.AVAILABLE,
            changed_by=manager,
            reason="Registered",
        )

    return item


def update_item(
    *,
    item_id: int,
    manager,
    name: str,
    type: str,
    storage_location: str = "",
    condition_note: str = "",
    parts: list[dict],
    new_photos: list | None = None,
    remove_photo_ids: list[int] | None = None,
) -> Item:
    """Update item metadata, parts (when not actively rented), and registration photos."""
    _require_manager(manager)

    clean_name = (name or "").strip()
    clean_type = (type or "").strip()
    if not clean_name:
        raise ItemActionError(_("Item name is required."))
    if not clean_type:
        raise ItemActionError(_("Item type is required."))

    cleaned_parts = _validate_parts_list(parts)
    new_photos = list(new_photos or [])
    remove_ids = set(remove_photo_ids or [])

    with atomic_with_files() as saved:
        item = _lock_item(item_id)

        current_parts = {part.name: part.quantity for part in item.parts.all()}
        submitted_parts = {part["name"]: part["quantity"] for part in cleaned_parts}
        if current_parts != submitted_parts:
            if has_active_rental(item):
                raise ItemActionError(
                    _("The parts list can’t be changed while this item has an active rental.")
                )
            item.parts.all().delete()
            ItemPart.objects.bulk_create(
                [
                    ItemPart(item=item, name=part["name"], quantity=part["quantity"])
                    for part in cleaned_parts
                ]
            )

        active_photos = list(
            Photo.objects.filter(
                item=item,
                kind=PhotoKind.REGISTRATION,
                purged_at__isnull=True,
            )
        )
        active_photo_ids = {photo.pk for photo in active_photos}
        valid_remove_ids = remove_ids & active_photo_ids
        remaining_count = len(active_photo_ids - valid_remove_ids)
        total_after = remaining_count + len(new_photos)
        if total_after < 1 or total_after > 5:
            raise ItemActionError(_("An item must keep between 1 and 5 registration photos."))

        if valid_remove_ids:
            Photo.objects.filter(pk__in=valid_remove_ids).update(purged_at=timezone.now())

        if new_photos:
            _save_registration_photos(
                item=item,
                uploads=new_photos,
                manager=manager,
                saved=saved,
            )

        item.name = clean_name
        item.type = clean_type
        item.storage_location = (storage_location or "").strip()
        item.condition_note = (condition_note or "").strip()
        item.save(
            update_fields=[
                "name",
                "type",
                "storage_location",
                "condition_note",
                "updated_at",
            ]
        )

    return item


def mark_unavailable(
    *,
    item_id: int,
    manager,
    reason: str,
    expected_status: str,
) -> Item:
    """Transition an Available item to Unavailable with a required reason."""
    _require_manager(manager)

    clean_reason = (reason or "").strip()
    if not clean_reason or len(clean_reason) > 500:
        raise ItemActionError(_("Provide a reason between 1 and 500 characters."))

    with transaction.atomic():
        item = _lock_item(item_id)
        if item.status != expected_status:
            raise ItemActionError(
                _("This item is now ‘%(status)s’. Refresh the page and try again.")
                % {"status": item.get_status_display()}
            )
        if item.status != ItemStatus.AVAILABLE:
            raise ItemActionError(
                _("Only available items can be marked unavailable (current status: %(status)s).")
                % {"status": item.get_status_display()}
            )

        previous_status = item.status
        item.status = ItemStatus.UNAVAILABLE
        item.unavailable_reason = clean_reason
        item.save(update_fields=["status", "unavailable_reason", "updated_at"])

        log_status_change(
            target_type=StatusLog.TargetType.ITEM,
            target_id=item.pk,
            previous_status=previous_status,
            new_status=ItemStatus.UNAVAILABLE,
            changed_by=manager,
            reason=clean_reason,
        )

    return item


def mark_available(
    *,
    item_id: int,
    manager,
    expected_status: str,
    note: str = "",
) -> Item:
    """Return an Unavailable item to Available after repair or recovery."""
    _require_manager(manager)

    clean_note = (note or "").strip()
    if len(clean_note) > 400:
        raise ItemActionError(_("The note must be 400 characters or fewer."))

    with transaction.atomic():
        item = _lock_item(item_id)
        if item.status != expected_status:
            raise ItemActionError(
                _("This item is now ‘%(status)s’. Refresh the page and try again.")
                % {"status": item.get_status_display()}
            )
        if item.status != ItemStatus.UNAVAILABLE:
            raise ItemActionError(
                _("Only unavailable items can be returned to available (current status: %(status)s).")
                % {"status": item.get_status_display()}
            )

        previous_status = item.status
        item.status = ItemStatus.AVAILABLE
        item.unavailable_reason = None
        item.save(update_fields=["status", "unavailable_reason", "updated_at"])

        log_reason = (
            f"Repaired or recovered: {clean_note}" if clean_note else "Repaired or recovered"
        )
        log_status_change(
            target_type=StatusLog.TargetType.ITEM,
            target_id=item.pk,
            previous_status=previous_status,
            new_status=ItemStatus.AVAILABLE,
            changed_by=manager,
            reason=log_reason,
        )

    return item
