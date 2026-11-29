
import logging
from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone
from PIL import Image

from core.models import (
    Item,
    ItemStatus,
    Member,
    Photo,
    PhotoKind,
    Rental,
    RentalStatus,
)
from core.photos import atomic_with_files, validate_photos
from rentals.integrations import (
    log_status_change,
    notify,
    notify_managers,
)

logger = logging.getLogger(__name__)

RETURN_WINDOW = timedelta(hours=72)


class ReturnActionError(Exception):
    pass


def _lock_rental(rental_id):
    try:
        item_id = Rental.objects.values_list("item_id", flat=True).get(pk=rental_id)
        item = Item.objects.select_for_update().get(pk=item_id)
        rental = Rental.objects.select_for_update().get(pk=rental_id)
        member = Member.objects.select_for_update().get(pk=rental.member_id)

    except (Item.DoesNotExist, Rental.DoesNotExist, Member.DoesNotExist) as error:
        raise ReturnActionError("This rental no longer exists.") from error

    return item, rental, member


def _check_owner(rental, member, actor):
    if rental.member_id != actor.pk or not member.is_active:
        raise PermissionDenied


def _check_version(rental, expected_version):
    if rental.version != expected_version:
        raise ReturnActionError(
            f"This rental has changed. Its current status is "
            f"{rental.status}. Refresh My Rentals and try again."
        )


def _check_status(item, rental, rental_status, item_status):
    if rental.status != rental_status or item.status != item_status:
        raise ReturnActionError(
            f"This action is no longer available. "
            f"Rental status: {rental.status}. "
            f"Item status: {item.status}."
        )


def _change_status(target, new_status, *, changed_by=None, reason=None, update_fields=()):
    previous_status = target.status
    target.status = new_status
    fields = ["status", *update_fields]

    if isinstance(target, Item):
        fields.append("updated_at")

    if isinstance(target, Rental):
        target.version += 1
        fields.append("version")

    target.save(update_fields=fields)

    log_status_change(
        target,
        previous_status,
        new_status,
        changed_by=changed_by,
        reason=reason,
    )


def _save_photos(rental, member, photos, saved):
    for file in photos:
        file.seek(0)

        try:
            with Image.open(file) as image:
                mime_type = Image.MIME[image.format]
        finally:
            file.seek(0)

        photo = Photo(
            rental=rental,
            kind=PhotoKind.RETURN_REQUEST,
            file_size_bytes=file.size,
            mime_type=mime_type,
            uploaded_by=member,
        )

        photo.image.save(file.name, file, save=False)
        saved.track(photo.image)
        photo.save()


def request_return(
    *,
    rental_id,
    member,
    expected_version,
    condition_note="",
    photos=(),
):
    condition_note = condition_note.strip()

    if len(condition_note) > 500:
        raise ReturnActionError("The condition note cannot exceed 500 characters.")

    try:
        validate_photos(photos, min_count=0)
    except ValidationError as error:
        raise ReturnActionError(" ".join(error.messages)) from error

    try:
        with atomic_with_files() as saved:
            item, rental, owner = _lock_rental(rental_id)

            _check_owner(rental, owner, member)
            _check_version(rental, expected_version)
            _check_status(
                item,
                rental,
                RentalStatus.ON_LOAN,
                ItemStatus.ON_LOAN,
            )

            now = timezone.now()

            rental.return_requested_at = now
            rental.return_expires_at = now + RETURN_WINDOW
            rental.return_condition_note = condition_note or None

            _change_status(
                rental,
                RentalStatus.RETURN_REQUESTED,
                changed_by=owner,
                reason="Return requested.",
                update_fields=(
                    "return_requested_at",
                    "return_expires_at",
                    "return_condition_note",
                ),
            )

            _change_status(
                item,
                ItemStatus.AWAITING_CHECKIN,
                changed_by=owner,
            )

            _save_photos(rental, owner, photos, saved)

            notify_managers(
                "return_requested",
                f"{owner.name} requested to return {item.name}.",
                rental=rental,
                item=item,
            )

            return rental

    except OSError as error:
        raise ReturnActionError("Photo upload failed. Please try again.") from error

    except IntegrityError as error:
        raise ReturnActionError(
            "The return request could not be saved. "
            "Refresh My Rentals and try again."
        ) from error


def _reset_return(item, rental, *, changed_by=None, reason):
    rental.return_requested_at = None
    rental.return_expires_at = None
    rental.return_condition_note = None

    _change_status(
        rental,
        RentalStatus.ON_LOAN,
        changed_by=changed_by,
        reason=reason,
        update_fields=(
            "return_requested_at",
            "return_expires_at",
            "return_condition_note",
        ),
    )

    _change_status(
        item,
        ItemStatus.ON_LOAN,
        changed_by=changed_by,
        reason=reason,
    )


def cancel_return_request(
    *,
    rental_id,
    member,
    expected_version,
):
    with transaction.atomic():
        item, rental, owner = _lock_rental(rental_id)

        _check_owner(rental, owner, member)
        _check_version(rental, expected_version)
        _check_status(
            item,
            rental,
            RentalStatus.RETURN_REQUESTED,
            ItemStatus.AWAITING_CHECKIN,
        )

        _reset_return(
            item,
            rental,
            changed_by=owner,
            reason="Return request cancelled by member.",
        )

        return rental


def _expire_return_request(rental_id, *, now):
    with transaction.atomic():
        item, rental, member = _lock_rental(rental_id)

        if (
            rental.status != RentalStatus.RETURN_REQUESTED
            or rental.return_expires_at is None
            or rental.return_expires_at > now
        ):
            return False

        _check_status(
            item,
            rental,
            RentalStatus.RETURN_REQUESTED,
            ItemStatus.AWAITING_CHECKIN,
        )

        _reset_return(
            item,
            rental,
            reason="Return request expired after 72 hours.",
        )

        notify(
            member,
            "return_request_expired",
            f"Your return request for {item.name} has expired. "
            "Please request its return again.",
            rental=rental,
            item=item,
        )

        notify_managers(
            "return_request_expired",
            f"The return request for {item.name} "
            f"from {member.name} has expired.",
            rental=rental,
            item=item,
        )

        return True


def expire_return_requests(*, now=None):
    now = timezone.now() if now is None else now

    rental_ids = list(
        Rental.objects.filter(
            status=RentalStatus.RETURN_REQUESTED,
            return_expires_at__lte=now,
        ).values_list("pk", flat=True)
    )

    expired = 0

    for rental_id in rental_ids:
        try:
            if _expire_return_request(rental_id, now=now):
                expired += 1
        except Exception:
            logger.exception(
                "Could not expire return request %s.",
                rental_id,
            )

    return expired