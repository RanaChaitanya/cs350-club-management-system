"""Rental event types, restriction checks, and status history."""

from datetime import datetime

from core.models import Item, Member, Rental, StatusLog


class NotificationType:
    RENTAL_REQUESTED = "rental_requested"
    RENTAL_APPROVED = "rental_approved"
    RENTAL_REJECTED = "rental_rejected"
    APPROVAL_REVOKED = "approval_revoked"
    PICKUP_EXPIRED = "pickup_expired"
    HANDOVER_COMPLETED = "handover_completed"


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
