import logging
from datetime import timedelta, datetime, time
from zoneinfo import ZoneInfo

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, IntegrityError, transaction
from django.utils import timezone
from PIL import Image
from django.db.models import Q
from core.models import Notification

from core.models import (
    Item,
    ItemStatus,
    Member,
    Photo,
    PhotoKind,
    Rental,
    RentalStatus,
    CheckInResult,
    ChecklistStage,
    RentalChecklistResult,
    Warning,
    WarningChannel,
)
from core.photos import atomic_with_files, validate_photos
from notifications.services import notify, notify_managers
from rentals.integrations import log_status_change
from rentals.services import days_late

logger = logging.getLogger(__name__)

RETURN_WINDOW = timedelta(hours=72)
KST = ZoneInfo("Asia/Seoul")

DUE_SOON_NOTIFICATION = "due_soon"
OVERDUE_NOTIFICATION = "overdue"
OVERDUE_REMINDER_NOTIFICATION = "overdue_reminder"
LONG_TERM_OVERDUE_DAYS = 7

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
            f"This rental has changed. Its current status is {rental.status}. Refresh My Rentals and try again."
        )


def _check_status(item, rental, rental_status, item_status):
    if rental.status != rental_status or item.status != item_status:
        raise ReturnActionError(
            f"This action is no longer available. Rental status: {rental.status}. Item status: {item.status}."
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



def _save_photos(rental, member, photos, saved, *, kind=PhotoKind.RETURN_REQUEST,):
    for file in photos:
        file.seek(0)
        try:
            with Image.open(file) as image:
                mime_type = Image.MIME[image.format]
        finally:
            file.seek(0)

        photo = Photo(
            rental=rental,
            kind=kind,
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
            "The return request could not be saved. Refresh My Rentals and try again."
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
            f"Your return request for {item.name} has expired. Please request its return again.",
            rental=rental,
            item=item,
        )

        notify_managers(
            "return_request_expired",
            f"The return request for {item.name} from {member.name} has expired.",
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


def _check_manager(manager):
    if not Member.objects.filter(
        pk=manager.pk,
        role="Manager",
        is_active=True,
    ).exists():
        raise PermissionDenied


def get_check_in_parts(rental):
    return rental.checklist_results.filter(
        stage=ChecklistStage.HANDOVER,
    ).order_by("part_name")


def check_in_blocked_reason(rental, *, now=None):
    now = timezone.now() if now is None else now

    if rental.status == RentalStatus.RETURN_REQUESTED:
        if rental.item.status != ItemStatus.AWAITING_CHECKIN:
            return f"Current item status: {rental.item.status}."

        if (
            rental.return_requested_at is None
            or rental.return_expires_at is None
        ):
            return "The return request has invalid timestamps."

        if rental.return_expires_at <= now:
            return "This return request has expired. Refresh after the expiry job runs."

    elif rental.status == RentalStatus.ON_LOAN:
        if rental.item.status != ItemStatus.ON_LOAN:
            return f"Current item status: {rental.item.status}."

    else:
        return (
            f"This rental cannot be checked in. Current status: {rental.status}."
        )

    if rental.due_at is None or rental.handed_over_at is None:
        return "This rental has incomplete handover information."

    return None


def record_check_in(
    *,
    rental_id,
    manager,
    expected_version,
    photos,
    checklist,
    result,
    note="",
):
    _check_manager(manager)

    note = note.strip()

    if result not in CheckInResult.values:
        raise ReturnActionError("Invalid check-in result.")

    if len(note) > 500:
        raise ReturnActionError(
            "The condition note cannot exceed 500 characters."
        )

    if result == CheckInResult.DAMAGED_OR_MISSING and not note:
        raise ReturnActionError(
            "A reason is required for damaged or missing parts."
        )

    try:
        validate_photos(photos, min_count=1)
    except ValidationError as error:
        raise ReturnActionError(
            " ".join(error.messages)
        ) from error

    try:
        with atomic_with_files() as saved:
            item, rental, member = _lock_rental(rental_id)

            _check_manager(manager)
            _check_version(rental, expected_version)

            now = timezone.now()

            blocked_reason = check_in_blocked_reason(
                rental,
                now=now,
            )

            if blocked_reason:
                raise ReturnActionError(blocked_reason)

            parts = list(get_check_in_parts(rental))

            if set(checklist) != {part.pk for part in parts}:
                raise ReturnActionError(
                    "The parts checklist has changed. Refresh the page and try again."
                )

            if result == CheckInResult.OK and any(
                not checklist[part.pk][0]
                for part in parts
            ):
                raise ReturnActionError(
                    "Missing parts cannot be recorded as OK."
                )

            direct = rental.status == RentalStatus.ON_LOAN

            rental.is_direct_return = direct

            if direct:
                rental.return_requested_at = now
                rental.return_condition_note = None

            rental.return_expires_at = None
            rental.checked_in_at = now
            rental.check_in_manager = manager
            rental.check_in_result = result
            rental.check_in_note = note or None

            results = []

            for part in parts:
                is_present, part_note = checklist[part.pk]
                part_note = part_note.strip()

                if len(part_note) > 200:
                    raise ReturnActionError(
                        "Part notes cannot exceed 200 characters."
                    )

                results.append(
                    RentalChecklistResult(
                        rental=rental,
                        stage=ChecklistStage.CHECK_IN,
                        part_name=part.part_name,
                        expected_quantity=part.expected_quantity,
                        is_present=is_present,
                        note=part_note or None,
                    )
                )

            RentalChecklistResult.objects.bulk_create(results)

            _save_photos(
                rental,
                manager,
                photos,
                saved,
                kind=PhotoKind.CHECK_IN,
            )

            _change_status(
                rental,
                RentalStatus.RETURNED,
                changed_by=manager,
                reason=note or "Check-in completed.",
                update_fields=(
                    "is_direct_return",
                    "return_requested_at",
                    "return_condition_note",
                    "return_expires_at",
                    "checked_in_at",
                    "check_in_manager",
                    "check_in_result",
                    "check_in_note",
                ),
            )

            item.condition_note = note or None

            if result == CheckInResult.OK:
                new_item_status = ItemStatus.AVAILABLE
                item.unavailable_reason = None
            else:
                new_item_status = ItemStatus.UNAVAILABLE
                item.unavailable_reason = note

            _change_status(
                item,
                new_item_status,
                changed_by=manager,
                reason=note or "Check-in completed.",
                update_fields=(
                    "condition_note",
                    "unavailable_reason",
                ),
            )

            late_days = days_late(rental.due_at, requested_at=rental.return_requested_at,)

            timing = (f"{late_days} day(s) late" if late_days else "On time")

            notify(
                member,
                "check_in_completed",
                f"Check-in for {item.name} is complete. Result: {result}. {timing}.",
                rental=rental,
                item=item,
            )

            return rental

    except OSError as error:
        logger.exception("Could not write check-in photo for rental %s.", rental_id)
        raise ReturnActionError("Photo upload failed.") from error

    except DatabaseError as error:
        logger.exception("Could not save check-in for rental %s.", rental_id)
        raise ReturnActionError("Check-in could not be saved.") from error


def reject_return_request(*, rental_id, manager, expected_version, reason,):
    _check_manager(manager)

    reason = reason.strip()
    if not reason:
        raise ReturnActionError("A rejection reason is required.")
    if len(reason) > 500:
        raise ReturnActionError("The rejection reason cannot exceed 500 characters.")

    with transaction.atomic():
        item, rental, member = _lock_rental(rental_id)
        _check_manager(manager)
        _check_version(rental, expected_version)
        _check_status(item, rental, RentalStatus.RETURN_REQUESTED, ItemStatus.AWAITING_CHECKIN,)

        if (rental.return_expires_at is None or rental.return_expires_at <= timezone.now()):
            raise ReturnActionError("This return request has expired.")

        _reset_return(
            item,
            rental,
            changed_by=manager,
            reason=f"Return request rejected: {reason}",
        )

        notify(
            member,
            "return_request_rejected",
            f"Your return request for {item.name} was rejected. Reason: {reason}",
            rental=rental,
            item=item,
        )

        return rental


def get_overdue_rentals(*, now=None):
    now = timezone.now() if now is None else now

    return (
        Rental.objects.filter(
            status=RentalStatus.ON_LOAN,
            due_at__lt=now,
        )
        .select_related("item", "member")
        .order_by("due_at", "pk")
    )


def restriction_reason(member: Member, *, now: datetime | None = None,) -> str | None:
    now = timezone.now() if now is None else now

    overdue = list(
        Rental.objects.filter(member=member, due_at__lt=now,)
        .filter(
            Q(status=RentalStatus.ON_LOAN)
            | Q(
                status=RentalStatus.RETURN_REQUESTED,
                return_expires_at__lte=now,
            )
        )
        .select_related("item")
        .order_by("due_at", "pk")
    )

    lost = list(get_unsettled_lost_rentals().filter(member=member))

    if not overdue and not lost:
        return None

    reasons = []

    for rental in overdue:
        due_at = rental.due_at.astimezone(KST).strftime("%Y-%m-%d %H:%M")

        if rental.status == RentalStatus.RETURN_REQUESTED:
            reasons.append(
                f"{rental.item.name} ({rental.item.unique_number}) has an expired return request. Request its return again after the expired request is cleared."
            )
        else:
            reasons.append(
                f"{rental.item.name} ({rental.item.unique_number}) was due on {due_at}. Request its return to lift this restriction."
            )

    for rental in lost:
        reasons.append(
            f"{rental.item.name} ({rental.item.unique_number}) is lost and unsettled. Contact a manager to settle this rental."
        )
    return "Renting is restricted because " + " ".join(reasons)

def _process_rental_notifications(rental_id, *, now):
    local_now = now.astimezone(KST)
    today = local_now.date()
    today_9am = datetime.combine(today, time(9), tzinfo=KST)
    tomorrow_start = datetime.combine(today + timedelta(days=1), time.min, tzinfo=KST,)

    with transaction.atomic():
        item, rental, member = _lock_rental(rental_id)
        if (rental.status != RentalStatus.ON_LOAN or rental.due_at is None):
            return 0

        due_date = rental.due_at.astimezone(KST).date()
        notifications = Notification.objects.filter(recipient=member, linked_rental=rental,)

        if now > rental.due_at:
            late_days = days_late(rental.due_at, requested_at=now,)

            if not notifications.filter(type=OVERDUE_NOTIFICATION).exists():
                notify(
                    member,
                    OVERDUE_NOTIFICATION,
                    f"Your rental of {item.name} is overdue. Request its return to lift the rental restriction.",
                    rental=rental,
                    item=item,
                )

                notify_managers(
                    OVERDUE_NOTIFICATION,
                    f"{member.name}'s rental of {item.name} is overdue.",
                    rental=rental,
                    item=item,
                )

                return 1

            if local_now < today_9am:
                return 0

            already_notified_today = notifications.filter(
                type__in=[OVERDUE_NOTIFICATION, OVERDUE_REMINDER_NOTIFICATION,],
                created_at__gte=today_9am,
                created_at__lt=tomorrow_start,
            ).exists()

            if already_notified_today:
                return 0

            notify(
                member,
                OVERDUE_REMINDER_NOTIFICATION,
                f"Your rental of {item.name} is {late_days} day(s) overdue. Please request its return.",
                rental=rental,
                item=item,
            )

            return 1

        if (due_date == today + timedelta(days=1) and local_now >= today_9am):
            if notifications.filter(type=DUE_SOON_NOTIFICATION).exists():
                return 0

            notify(
                member,
                DUE_SOON_NOTIFICATION,
                f"Your rental of {item.name} is due tomorrow ({due_date:%Y-%m-%d}).",
                rental=rental,
                item=item,
            )
            return 1

        return 0


def process_overdue_notifications(*, now=None):
    now = timezone.now() if now is None else now

    local_now = now.astimezone(KST)
    today = local_now.date()
    today_9am = datetime.combine(today, time(9), tzinfo=KST)
    tomorrow_start = datetime.combine(today + timedelta(days=1), time.min, tzinfo=KST,)

    tomorrow_end = tomorrow_start + timedelta(days=1)
    candidates = Q(due_at__lt=now)
    if local_now >= today_9am:
        candidates |= Q(due_at__gte=tomorrow_start, due_at__lt=tomorrow_end,)

    rental_ids = list(Rental.objects.filter(candidates,status=RentalStatus.ON_LOAN,).values_list("pk", flat=True))

    processed = 0
    for rental_id in rental_ids:
        try:
            processed += _process_rental_notifications(rental_id, now=now,)
        except Exception:
            logger.exception("Could not process notifications for rental %s.", rental_id,)

    return processed


def overdue_days(rental, *, now=None):
    now = timezone.now() if now is None else now
    if (rental.status != RentalStatus.ON_LOAN or rental.due_at is None):
        return 0

    return days_late(rental.due_at, requested_at=now,)


def is_long_term_overdue(rental, *, now=None):
    return (overdue_days(rental, now=now) >= LONG_TERM_OVERDUE_DAYS)


def get_unsettled_lost_rentals():
    return (Rental.objects.filter(status=RentalStatus.LOST, lost_settled_at__isnull=True,)
        .select_related("item", "member")
        .order_by("due_at", "pk")
    )


def record_warning(*, rental_id, manager, expected_version, channel, note="",):
    _check_manager(manager)
    note = note.strip()

    if channel not in WarningChannel.values:
        raise ReturnActionError("Invalid warning method.")

    if len(note) > 500:
        raise ReturnActionError("The warning note cannot exceed 500 characters.")

    with transaction.atomic():
        item, rental, member = _lock_rental(rental_id)
        _check_manager(manager)
        _check_version(rental, expected_version)
        _check_status(item, rental, RentalStatus.ON_LOAN, ItemStatus.ON_LOAN,)

        if overdue_days(rental) == 0:
            raise ReturnActionError("Warnings can only be recorded for overdue rentals.")

        warning = Warning.objects.create(
            rental=rental,
            recipient=member,
            issued_by=manager,
            channel=channel,
            note=note or None,
        )
        rental.version += 1
        rental.save(update_fields=["version"])
        return warning


def mark_lost(*, rental_id, manager, expected_version, reason, now=None,):
    _check_manager(manager)
    reason = reason.strip()

    if not reason:
        raise ReturnActionError("A reason is required to mark an item as lost.")

    if len(reason) > 500:
        raise ReturnActionError("The reason cannot exceed 500 characters.")

    with transaction.atomic():
        item, rental, member = _lock_rental(rental_id)

        _check_manager(manager)
        _check_version(rental, expected_version)
        _check_status(item, rental, RentalStatus.ON_LOAN, ItemStatus.ON_LOAN,)

        now = timezone.now() if now is None else now

        if not is_long_term_overdue(rental, now=now):
            raise ReturnActionError(
                "An item can only be marked lost when its rental is at least seven days overdue."
            )

        if rental.return_requested_at is not None:
            raise ReturnActionError(
                "This rental has an existing return request."
            )

        item.unavailable_reason = f"Lost: {reason}"

        _change_status(
            rental,
            RentalStatus.LOST,
            changed_by=manager,
            reason=f"Item marked lost: {reason}",
        )

        _change_status(
            item,
            ItemStatus.UNAVAILABLE,
            changed_by=manager,
            reason=f"Item marked lost: {reason}",
            update_fields=("unavailable_reason",),
        )

        return rental


def settle_lost_rental(*, rental_id: int, manager: Member, expected_version: int, note: str, now: datetime | None = None,) -> Rental:
    _check_manager(manager)

    note = note.strip()

    if not note:
        raise ReturnActionError("A settlement note is required.")

    if len(note) > 500:
        raise ReturnActionError("The settlement note cannot exceed 500 characters.")

    with transaction.atomic():
        item, rental, member = _lock_rental(rental_id)
        _check_manager(manager)

        if rental.status != RentalStatus.LOST:
            raise ReturnActionError("Only Lost rentals can be settled.")

        if rental.lost_settled_at is not None:
            if (rental.lost_settled_by_id == manager.pk and rental.lost_settlement_note == note and expected_version == rental.version - 1):
                return rental

            raise ReturnActionError("This lost rental has already been settled.")

        _check_version(rental, expected_version)
        rental.lost_settled_at = (timezone.now() if now is None else now)
        rental.lost_settled_by = manager
        rental.lost_settlement_note = note
        rental.version += 1

        rental.save(update_fields=[
            "lost_settled_at",
            "lost_settled_by",
            "lost_settlement_note",
            "version",
        ])

        return rental
