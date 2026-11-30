"""Use these adapters for notifications, restrictions, and status history.

Replace the notification and restriction implementations here when the Person A
and Person D APIs are available.
"""

from datetime import datetime

from django.utils import timezone
from django.utils.translation import gettext as _

from core.models import Item, Member, Notification, Rental, RentalStatus, RoleType, StatusLog


class NotificationType:
    RENTAL_REQUESTED = "rental_requested"
    RENTAL_APPROVED = "rental_approved"
    RENTAL_REJECTED = "rental_rejected"
    APPROVAL_REVOKED = "approval_revoked"
    PICKUP_EXPIRED = "pickup_expired"
    HANDOVER_COMPLETED = "handover_completed"


def notify(
    recipient: Member,
    type: str,
    message: str,
    *,
    rental: Rental | None = None,
    item: Item | None = None,
) -> Notification:
    # TODO: switch to notifications.services.notify (contract A1, notes/external-needs.md).
    return Notification.objects.create(
        recipient=recipient, type=type, message=message, linked_rental=rental, linked_item=item
    )


def notify_managers(
    type: str,
    message: str,
    *,
    rental: Rental | None = None,
    item: Item | None = None,
) -> None:
    # TODO: switch to notifications.services.notify_managers (contract A1).
    manager_ids =Member.objects.filter(role=RoleType.MANAGER, is_active=True).values_list(
        "pk", flat=True
    )
    Notification.objects.bulk_create(
        Notification(
            recipient_id=manager_id,
            type=type,
            message=message,
            linked_rental=rental,
            linked_item=item,
        )
        for manager_id in manager_ids
    )


def restriction_reason(member: Member, *, now: datetime | None = None) -> str | None:
    # TODO: (DONE) switch to returns.services.restriction_reason (contract D1). Does not cover FR-OVD-06.
    from returns.services import restriction_reason as check_restriction
    return check_restriction(member, now=now)


def log_status_change(
    target: Item | Rental,
    previous_status: str | None,
    new_status: str,
    *,
    changed_by: Member | None = None,
    reason: str | None = None,
) -> StatusLog:
    target_type = (
        StatusLog.TargetType.ITEM if isinstance(target, Item) else StatusLog.TargetType.RENTAL
    )
    return StatusLog.objects.create(
        target_type=target_type,
        target_id=target.pk,
        previous_status=previous_status,
        new_status=new_status,
        changed_by=changed_by,
        reason=reason,
    )
