"""Call these services for rental state changes and due-date calculations.

Each state change runs in its own transaction and locks the affected rows.
Views should show ``error.message`` when a service raises ``RentalActionError``.
"""

import logging
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import UploadedFile
from django.db import DatabaseError, IntegrityError, transaction
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from PIL import Image

from core.models import (
    ChecklistStage,
    Item,
    ItemStatus,
    Member,
    Photo,
    PhotoKind,
    Rental,
    RentalChecklistResult,
    RentalStatus,
)
from core.photos import MAX_PHOTOS, atomic_with_files, validate_photos
from notifications.services import notify, notify_managers

from . import integrations
from .integrations import (
    NotificationType,
    log_status_change,
    restriction_reason,
)

PICKUP_WINDOW = timedelta(hours=72)
DEFAULT_RENTAL_DAYS = 7
MIN_RENTAL_DAYS = 1
MAX_RENTAL_DAYS = 14
MAX_ACTIVE_RENTALS = 3
ACTIVE_STATUSES = (
    RentalStatus.REQUESTED,
    RentalStatus.APPROVED,
    RentalStatus.ON_LOAN,
    RentalStatus.RETURN_REQUESTED,
)
KST = ZoneInfo("Asia/Seoul")
PARTS_CHANGED_MESSAGE = gettext_lazy(
    "The item's parts list changed while you were on this page. "
    "Reload the page and check the parts again."
)

logger = logging.getLogger(__name__)


class RentalActionError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def compute_due_at(*, handed_over_at: datetime, days: int = DEFAULT_RENTAL_DAYS) -> datetime:
    if (
        isinstance(days, bool)
        or not isinstance(days, int)
        or not MIN_RENTAL_DAYS <= days <= MAX_RENTAL_DAYS
    ):
        raise RentalActionError(
            _(
                "The rental period must be between %(minimum)s and %(maximum)s days. "
                "Enter a whole number in that range."
            )
            % {"minimum": MIN_RENTAL_DAYS, "maximum": MAX_RENTAL_DAYS}
        )

    if timezone.is_naive(handed_over_at):
        handed_over_at = handed_over_at.replace(tzinfo=KST)
    due_date = handed_over_at.astimezone(KST).date() + timedelta(days=days)
    return datetime.combine(due_date, time(23, 59, 59), tzinfo=KST)


def days_until_due(due_at: datetime, *, now: datetime | None = None) -> int:
    """Whole calendar days (KST) from today until the due date; negative = days overdue."""
    now = timezone.now() if now is None else now
    return (due_at.astimezone(KST).date() - now.astimezone(KST).date()).days


def days_late(due_at: datetime, *, requested_at: datetime) -> int:
    """FR-DUE-04: lateness is judged by the return request time. 0 = on time, else KST days late."""
    if requested_at <= due_at:
        return 0
    return max(1, -days_until_due(due_at, now=requested_at))


def _rental_not_found() -> RentalActionError:
    return RentalActionError(_("This rental no longer exists. Refresh the rental list."))


def _lock_rental(rental_id: int) -> tuple[Item, Rental]:
    try:
        item_id = Rental.objects.values_list("item_id", flat=True).get(pk=rental_id)
        item = Item.objects.select_for_update().get(pk=item_id)
        rental = Rental.objects.select_for_update().get(pk=rental_id)
    except (Item.DoesNotExist, Rental.DoesNotExist) as error:
        raise _rental_not_found() from error
    return item, rental


def _change_status(
    target: Item | Rental,
    new_status: str,
    *,
    changed_by: Member | None,
    reason: str | None = None,
    update_fields: tuple[str, ...] = (),
) -> None:
    previous_status = target.status
    target.status = new_status
    if isinstance(target, Item):
        update_fields = (*update_fields, "updated_at")
    target.save(update_fields=("status", *update_fields))
    log_status_change(target, previous_status, new_status, changed_by=changed_by, reason=reason)


def _release_item(item: Item, *, changed_by: Member | None, reason: str | None = None) -> None:
    if item.status != ItemStatus.AWAITING_HANDOVER:
        logger.warning(
            "Item %s is %s after approval ended. Expected Awaiting Handover.", item.pk, item.status
        )
        return
    _change_status(item, ItemStatus.AVAILABLE, changed_by=changed_by, reason=reason)


def _reject_request(rental: Rental, item: Item, *, manager: Member, reason: str) -> None:
    rental.rejection_reason = reason
    _change_status(
        rental,
        RentalStatus.REJECTED,
        changed_by=manager,
        reason=reason,
        update_fields=("rejection_reason",),
    )
    notify(
        rental.member,
        NotificationType.RENTAL_REJECTED,
        _("Your rental request for %(item)s was rejected. Reason: %(reason)s")
        % {"item": item.name, "reason": reason},
        rental=rental,
        item=item,
    )


def request_rental(*, member: Member, item_id: int, purpose_note: str = "") -> Rental:
    with transaction.atomic():
        try:
            item = Item.objects.select_for_update().get(pk=item_id)
        except Item.DoesNotExist as error:
            raise RentalActionError(
                _("This item no longer exists. Go back to the item list and choose another item.")
            ) from error
        if item.status != ItemStatus.AVAILABLE:
            raise RentalActionError(
                _(
                    "This item cannot be requested. Its current status is %(status)s. "
                    "Choose an available item or try again when this item becomes available."
                )
                % {"status": item.status}
            )

        member = Member.objects.select_for_update().get(pk=member.pk)
        if not member.is_active:
            raise RentalActionError(_("Deactivated members cannot request rentals."))
        now = timezone.now()
        restriction = restriction_reason(member, now=now)
        if restriction is not None:
            raise RentalActionError(restriction)

        active_rentals = Rental.objects.filter(member=member, status__in=ACTIVE_STATUSES)
        if active_rentals.filter(item=item).exists():
            raise RentalActionError(
                _("You already have an active request for this item. Open it in My Rentals.")
            )
        if active_rentals.count() >= MAX_ACTIVE_RENTALS:
            raise RentalActionError(
                _(
                    "You can have at most %(limit)s active rentals. "
                    "Cancel a pending request or wait for a rental to close before trying again."
                )
                % {"limit": MAX_ACTIVE_RENTALS}
            )

        rental = Rental.objects.create(
            item=item, member=member, purpose_note=purpose_note.strip() or None
        )
        log_status_change(rental, None, RentalStatus.REQUESTED, changed_by=member)
        notify_managers(
            NotificationType.RENTAL_REQUESTED,
            _("%(member)s requested to rent %(item)s.")
            % {"member": member.name, "item": item.name},
            rental=rental,
            item=item,
        )
        return rental


def approve_rental(*, rental_id: int, manager: Member) -> Rental:
    try:
        with transaction.atomic():
            item, rental = _lock_rental(rental_id)
            if rental.status != RentalStatus.REQUESTED:
                raise RentalActionError(
                    _(
                        "This request can no longer be approved. Its current status is %(status)s. "
                        "Refresh the requests list."
                    )
                    % {"status": rental.status}
                )
            if item.status != ItemStatus.AVAILABLE:
                raise RentalActionError(
                    _(
                        "This request cannot be approved because the item's current status is "
                        "%(status)s. Refresh the requests list."
                    )
                    % {"status": item.status}
                )

            # Synchronize approval with account deactivation. Both lock this member.
            member = Member.objects.select_for_update().get(pk=rental.member_id)
            if not member.is_active:
                raise RentalActionError(_("This requester is deactivated and cannot be approved."))
            now = timezone.now()
            restriction = restriction_reason(member, now=now)
            if restriction is not None:
                raise RentalActionError(
                    _(
                        "The requester is restricted. %(reason)s "
                        "Approve this request after the restriction is lifted or reject it now."
                    )
                    % {"reason": restriction}
                )

            rental.approved_at = now
            rental.approving_manager = manager
            rental.pickup_expires_at = now + PICKUP_WINDOW
            _change_status(
                rental,
                RentalStatus.APPROVED,
                changed_by=manager,
                update_fields=("approved_at", "approving_manager", "pickup_expires_at"),
            )
            _change_status(item, ItemStatus.AWAITING_HANDOVER, changed_by=manager)

            competing_requests = (
                Rental.objects.select_for_update()
                .filter(item=item, status=RentalStatus.REQUESTED)
                .exclude(pk=rental.pk)
                .order_by("requested_at", "pk")
            )
            reason = _("Another request for this item was approved.")
            for competing_request in competing_requests:
                _reject_request(competing_request, item, manager=manager, reason=reason)

            notify(
                rental.member,
                NotificationType.RENTAL_APPROVED,
                _("Your rental request for %(item)s was approved. Pick it up by %(deadline)s.")
                % {
                    "item": item.name,
                    "deadline": timezone.localtime(rental.pickup_expires_at).strftime(
                        "%Y-%m-%d %H:%M"
                    ),
                },
                rental=rental,
                item=item,
            )
            return rental
    except IntegrityError as error:
        raise RentalActionError(
            _("This item has just been approved for another request. Refresh the requests list.")
        ) from error


def reject_rental(*, rental_id: int, manager: Member, reason: str) -> Rental:
    reason = reason.strip()
    if not reason:
        raise RentalActionError(_("Please enter a reason for the rejection, then try again."))

    with transaction.atomic():
        item, rental = _lock_rental(rental_id)
        if rental.status != RentalStatus.REQUESTED:
            raise RentalActionError(
                _(
                    "This request can no longer be rejected. Its current status is %(status)s. "
                    "Refresh the requests list."
                )
                % {"status": rental.status}
            )

        _reject_request(rental, item, manager=manager, reason=reason)
        return rental


def cancel_rental(*, rental_id: int, member: Member, expected_status: str | None) -> Rental:
    with transaction.atomic():
        item, rental = _lock_rental(rental_id)
        if rental.member_id != member.pk:
            raise _rental_not_found()
        if rental.status != expected_status or rental.status not in (
            RentalStatus.REQUESTED, RentalStatus.APPROVED
        ):
            raise RentalActionError(
                _(
                    "Cancellation was not applied. The rental's current status is %(status)s. "
                    "Review it in My Rentals before trying again."
                )
                % {"status": rental.status}
            )

        was_approved = rental.status == RentalStatus.APPROVED
        _change_status(rental, RentalStatus.CANCELLED, changed_by=member)
        if was_approved:
            _release_item(item, changed_by=member)
        return rental


def revoke_approval(*, rental_id: int, manager: Member, reason: str = "") -> Rental:
    with transaction.atomic():
        item, rental = _lock_rental(rental_id)
        if rental.status != RentalStatus.APPROVED:
            raise RentalActionError(
                _(
                    "This approval cannot be revoked. The rental's current status is %(status)s. "
                    "Refresh the requests list."
                )
                % {"status": rental.status}
            )

        reason = reason.strip()
        _change_status(
            rental, RentalStatus.APPROVAL_REVOKED, changed_by=manager, reason=reason or None
        )
        _release_item(item, changed_by=manager, reason=reason or None)
        message = (
            _("Your rental approval for %(item)s was revoked. Reason: %(reason)s")
            % {"item": item.name, "reason": reason}
            if reason
            else _("Your rental approval for %(item)s was revoked.") % {"item": item.name}
        )
        notify(rental.member, NotificationType.APPROVAL_REVOKED, message, rental=rental, item=item)
        return rental


def expire_pickups(*, now: datetime | None = None) -> int:
    """Expire overdue pickups and return the number of approvals revoked."""
    now = timezone.now() if now is None else now
    rental_ids = list(
        Rental.objects.filter(status=RentalStatus.APPROVED, pickup_expires_at__lte=now).values_list(
            "pk", flat=True
        )
    )
    reason = _("No handover within 72 hours of approval.")
    expired = 0
    for rental_id in rental_ids:
        try:
            if _expire_pickup(rental_id, now=now, reason=reason):
                expired += 1
        except Exception:
            logger.exception("Could not expire the pickup of rental %s.", rental_id)
    return expired


def _expire_pickup(rental_id: int, *, now: datetime, reason: str) -> bool:
    with transaction.atomic():
        try:
            item, rental = _lock_rental(rental_id)
        except RentalActionError:
            return False
        if (
            rental.status != RentalStatus.APPROVED
            or rental.pickup_expires_at is None
            or rental.pickup_expires_at > now
        ):
            return False

        _change_status(rental, RentalStatus.PICKUP_EXPIRED, changed_by=None, reason=reason)
        _release_item(item, changed_by=None, reason=reason)
        notify(
            rental.member,
            NotificationType.PICKUP_EXPIRED,
            _("Your pickup deadline for %(item)s passed. Your rental approval expired.")
            % {"item": item.name},
            rental=rental,
            item=item,
        )
        notify_managers(
            NotificationType.PICKUP_EXPIRED,
            _("The pickup deadline for %(member)s's rental of %(item)s passed.")
            % {"member": rental.member.name, "item": item.name},
            rental=rental,
            item=item,
        )
        return True


def handover_blocked_reason(rental: Rental, *, item: Item, now: datetime) -> str | None:
    """Return the reason a rental is ineligible for handover, if any."""
    if rental.status != RentalStatus.APPROVED:
        return _(
            "This rental cannot be handed over. Its current status is %(status)s. "
            "Refresh the requests list."
        ) % {"status": rental.status}
    if item.status != ItemStatus.AWAITING_HANDOVER:
        return _(
            "This rental cannot be handed over because the item's current status is "
            "%(status)s. Refresh the requests list."
        ) % {"status": item.status}
    if rental.pickup_expires_at is None:
        return _("The pickup deadline is missing. Review the approval before recording handover.")
    if now >= rental.pickup_expires_at:
        return _(
            "The pickup window for this rental ended on %(deadline)s. "
            "It will expire automatically; the member can request the item again."
        ) % {"deadline": timezone.localtime(rental.pickup_expires_at).strftime("%Y-%m-%d %H:%M")}
    restriction = integrations.restriction_reason(rental.member, now=now)
    if restriction is not None:
        return _(
            "The member is restricted. %(reason)s "
            "Record the handover after the restriction is lifted, or revoke the approval."
        ) % {"reason": restriction}
    return None


def record_handover(
    *,
    rental_id: int,
    manager: Member,
    photos: list[UploadedFile],
    checklist: dict[int, tuple[bool, str]],
    rental_days: int = DEFAULT_RENTAL_DAYS,
    note: str = "",
) -> Rental:
    compute_due_at(handed_over_at=timezone.now(), days=rental_days)
    try:
        validate_photos(photos, min_count=1, max_count=MAX_PHOTOS)
    except ValidationError as error:
        raise RentalActionError(
            " ".join([*error.messages, _("Add 1 to 5 JPEG, PNG or WebP photos and try again.")])
        ) from error

    try:
        with atomic_with_files() as saved:
            item, rental = _lock_rental(rental_id)
            now = timezone.now()
            blocked_reason = handover_blocked_reason(rental, item=item, now=now)
            if blocked_reason is not None:
                raise RentalActionError(blocked_reason)

            parts = list(item.parts.order_by("name"))
            if checklist.keys() != {part.pk for part in parts}:
                raise RentalActionError(str(PARTS_CHANGED_MESSAGE))

            rental.handed_over_at = now
            rental.handover_manager = manager
            rental.due_at = compute_due_at(handed_over_at=now, days=rental_days)
            _change_status(
                rental,
                RentalStatus.ON_LOAN,
                changed_by=manager,
                reason=note.strip() or None,
                update_fields=("handed_over_at", "handover_manager", "due_at"),
            )
            _change_status(item, ItemStatus.ON_LOAN, changed_by=manager)

            results = []
            for part in parts:
                is_present, part_note = checklist[part.pk]
                results.append(
                    RentalChecklistResult(
                        rental=rental,
                        stage=ChecklistStage.HANDOVER,
                        part_name=part.name,
                        expected_quantity=part.quantity,
                        is_present=is_present,
                        note=part_note.strip() or None,
                    )
                )
            RentalChecklistResult.objects.bulk_create(results)

            for file in photos:
                try:
                    file.seek(0)
                    try:
                        with Image.open(file) as image:
                            mime_type = Image.MIME[image.format]
                    finally:
                        file.seek(0)
                    photo = Photo(
                        rental=rental,
                        kind=PhotoKind.HANDOVER,
                        image=file,
                        file_size_bytes=file.size,
                        mime_type=mime_type,
                        uploaded_by=manager,
                    )
                    photo.image.save(file.name, file, save=False)
                except OSError as error:
                    logger.exception("Could not write handover photo for rental %s.", rental_id)
                    raise RentalActionError(
                        _("Photo upload failed. Select the photos again and retry.")
                    ) from error
                try:
                    photo.save()
                finally:
                    saved.track(photo.image)

            notify(
                rental.member,
                NotificationType.HANDOVER_COMPLETED,
                _("Handover for %(item)s is complete. Return it by %(due)s.")
                % {
                    "item": item.name,
                    "due": timezone.localtime(rental.due_at).strftime("%Y-%m-%d %H:%M"),
                },
                rental=rental,
                item=item,
            )
            return rental
    except DatabaseError as error:
        logger.exception("Could not save handover for rental %s.", rental_id)
        raise RentalActionError(
            _("The handover could not be saved. Select the photos again and retry.")
        ) from error
