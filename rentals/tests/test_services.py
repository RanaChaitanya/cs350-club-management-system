from datetime import timedelta

import pytest
from django.utils import timezone

from core.models import ItemStatus, Notification, Rental, RentalStatus, RoleType, StatusLog
from rentals.integrations import NotificationType
from rentals.services import (
    RentalActionError,
    approve_rental,
    cancel_rental,
    expire_pickups,
    reject_rental,
    request_rental,
    revoke_approval,
)

pytestmark = pytest.mark.django_db


def assert_log(target, target_type, previous_status, new_status, *, actor, reason=None):
    log = StatusLog.objects.get(target_type=target_type, target_id=target.pk, new_status=new_status)
    assert log.previous_status == previous_status
    assert log.changed_by == actor
    assert log.reason == reason
    assert log.changed_at is not None


def test_request_logs_creation_and_notifies_active_managers(member, manager, item, make_member):
    second_manager = make_member(role=RoleType.MANAGER)
    make_member(role=RoleType.MANAGER, is_active=False)
    make_member()

    rental = request_rental(member=member, item_id=item.pk, purpose_note="  Club session  ")

    assert rental.status == RentalStatus.REQUESTED
    assert rental.member == member
    assert rental.item == item
    assert rental.purpose_note == "Club session"
    assert_log(rental, StatusLog.TargetType.RENTAL, None, RentalStatus.REQUESTED, actor=member)
    notifications = list(Notification.objects.all())
    assert {notification.recipient for notification in notifications} == {manager, second_manager}
    assert len(notifications) == 2
    for notification in notifications:
        assert notification.type == NotificationType.RENTAL_REQUESTED
        assert notification.linked_rental == rental
        assert notification.linked_item == item
        assert member.name in notification.message
        assert item.name in notification.message


def test_request_rejects_unavailable_item(member, make_item):
    item = make_item(status=ItemStatus.UNAVAILABLE)

    with pytest.raises(RentalActionError, match=ItemStatus.UNAVAILABLE):
        request_rental(member=member, item_id=item.pk)

    assert not Rental.objects.exists()


def test_request_rejects_duplicate_active_request(member, item):
    request_rental(member=member, item_id=item.pk)

    with pytest.raises(RentalActionError, match="already have an active request"):
        request_rental(member=member, item_id=item.pk)

    assert Rental.objects.count() == 1


def test_request_counts_active_rentals_only(member, item, make_item):
    for status in (
        RentalStatus.REJECTED,
        RentalStatus.CANCELLED,
        RentalStatus.APPROVAL_REVOKED,
        RentalStatus.PICKUP_EXPIRED,
        RentalStatus.RETURNED,
        RentalStatus.LOST,
    ):
        Rental.objects.create(member=member, item=item, status=status,
            lost_settled_at=(
                timezone.now()
                if status == RentalStatus.LOST
                else None
            ),
        )
    Rental.objects.create(
        member=member,
        item=make_item(status=ItemStatus.AWAITING_HANDOVER),
        status=RentalStatus.APPROVED,
    )
    Rental.objects.create(
        member=member,
        item=make_item(status=ItemStatus.ON_LOAN),
        status=RentalStatus.ON_LOAN,
        due_at=timezone.now() + timedelta(days=1),
    )

    rental = request_rental(member=member, item_id=item.pk, purpose_note="  ")

    assert rental.status == RentalStatus.REQUESTED
    assert rental.purpose_note is None
    with pytest.raises(RentalActionError, match="at most 3 active rentals"):
        request_rental(member=member, item_id=make_item().pk)


def test_request_rejects_overdue_member_with_return_instructions(member, item, make_item):
    overdue_item = make_item(status=ItemStatus.ON_LOAN)
    due_at = timezone.now() - timedelta(days=1)
    Rental.objects.create(
        member=member, item=overdue_item, status=RentalStatus.ON_LOAN, due_at=due_at
    )

    with pytest.raises(RentalActionError) as error:
        request_rental(member=member, item_id=item.pk)

    assert overdue_item.name in error.value.message
    assert overdue_item.unique_number in error.value.message
    assert timezone.localtime(due_at).strftime("%Y-%m-%d %H:%M") in error.value.message
    assert "Request its return" in error.value.message
    assert not Rental.objects.filter(item=item).exists()


def test_request_allows_overdue_rental_with_pending_return(member, item, make_item):
    Rental.objects.create(
        member=member,
        item=make_item(status=ItemStatus.AWAITING_CHECKIN),
        status=RentalStatus.RETURN_REQUESTED,
        due_at=timezone.now() - timedelta(days=1),
    )

    rental = request_rental(member=member, item_id=item.pk)

    assert rental.status == RentalStatus.REQUESTED


def test_approval_rejects_competitors_and_logs_changes(
    member, other_member, manager, item, make_member
):
    rental = request_rental(member=member, item_id=item.pk)
    competing_rentals = [
        request_rental(member=other_member, item_id=item.pk),
        request_rental(member=make_member(), item_id=item.pk),
    ]
    previously_rejected = Rental.objects.create(
        member=member, item=item, status=RentalStatus.REJECTED
    )

    approved = approve_rental(rental_id=rental.pk, manager=manager)

    approved.refresh_from_db()
    item.refresh_from_db()
    assert approved.status == RentalStatus.APPROVED
    assert approved.approving_manager == manager
    assert approved.pickup_expires_at == approved.approved_at + timedelta(hours=72)
    assert item.status == ItemStatus.AWAITING_HANDOVER
    assert_log(
        approved,
        StatusLog.TargetType.RENTAL,
        RentalStatus.REQUESTED,
        RentalStatus.APPROVED,
        actor=manager,
    )
    assert_log(
        item,
        StatusLog.TargetType.ITEM,
        ItemStatus.AVAILABLE,
        ItemStatus.AWAITING_HANDOVER,
        actor=manager,
    )
    approval = Notification.objects.get(
        type=NotificationType.RENTAL_APPROVED, linked_rental=approved
    )
    assert approval.recipient == member
    assert (
        timezone.localtime(approved.pickup_expires_at).strftime("%Y-%m-%d %H:%M")
        in approval.message
    )

    reason = "Another request for this item was approved."
    for competing in competing_rentals:
        competing.refresh_from_db()
        assert competing.status == RentalStatus.REJECTED
        assert competing.rejection_reason == reason
        assert_log(
            competing,
            StatusLog.TargetType.RENTAL,
            RentalStatus.REQUESTED,
            RentalStatus.REJECTED,
            actor=manager,
            reason=reason,
        )
        rejection = Notification.objects.get(
            type=NotificationType.RENTAL_REJECTED, linked_rental=competing
        )
        assert rejection.recipient == competing.member
        assert reason in rejection.message
    assert not Notification.objects.filter(linked_rental=previously_rejected).exists()


@pytest.mark.parametrize("status", [RentalStatus.REJECTED, RentalStatus.CANCELLED])
def test_approval_reports_current_rental_status(member, manager, item, status):
    rental = Rental.objects.create(member=member, item=item, status=status)

    with pytest.raises(RentalActionError, match=status):
        approve_rental(rental_id=rental.pk, manager=manager)


def test_approval_reports_current_item_status(member, manager, make_item):
    item = make_item(status=ItemStatus.UNAVAILABLE)
    rental = Rental.objects.create(member=member, item=item)

    with pytest.raises(RentalActionError, match=ItemStatus.UNAVAILABLE):
        approve_rental(rental_id=rental.pk, manager=manager)


def test_approval_translates_integrity_error_and_rolls_back(member, other_member, manager, item):
    Rental.objects.create(member=other_member, item=item, status=RentalStatus.APPROVED)
    rental = Rental.objects.create(member=member, item=item)

    with pytest.raises(RentalActionError, match="has just been approved for another request"):
        approve_rental(rental_id=rental.pk, manager=manager)

    rental.refresh_from_db()
    item.refresh_from_db()
    assert rental.status == RentalStatus.REQUESTED
    assert rental.approved_at is None
    assert item.status == ItemStatus.AVAILABLE
    assert not StatusLog.objects.exists()
    assert not Notification.objects.exists()


def test_restricted_member_requests_can_be_rejected_or_cancelled(member, manager, item, make_item):
    other_item = make_item()
    to_reject = request_rental(member=member, item_id=item.pk)
    to_cancel = request_rental(member=member, item_id=other_item.pk)
    overdue_item = make_item(status=ItemStatus.ON_LOAN)
    Rental.objects.create(
        member=member,
        item=overdue_item,
        status=RentalStatus.ON_LOAN,
        due_at=timezone.now() - timedelta(days=1),
    )

    for rental in (to_reject, to_cancel):
        with pytest.raises(RentalActionError, match="requester is restricted") as error:
            approve_rental(rental_id=rental.pk, manager=manager)
        assert overdue_item.name in error.value.message
        assert "after the restriction is lifted or reject it now" in error.value.message
        rental.refresh_from_db()
        assert rental.status == RentalStatus.REQUESTED
        assert rental.approved_at is None
        assert rental.item.status == ItemStatus.AVAILABLE
    assert StatusLog.objects.count() == 2
    assert not Notification.objects.exclude(type=NotificationType.RENTAL_REQUESTED).exists()

    assert (
        reject_rental(rental_id=to_reject.pk, manager=manager, reason="Unavailable date").status
        == RentalStatus.REJECTED
    )
    cancelled = cancel_rental(
        rental_id=to_cancel.pk, member=member, expected_status=RentalStatus.REQUESTED
    )
    assert cancelled.status == RentalStatus.CANCELLED


def test_rejection_requires_nonblank_reason(manager):
    with pytest.raises(RentalActionError, match="Please enter a reason"):
        reject_rental(rental_id=0, manager=manager, reason=" \t ")


def test_rejection_stores_reason_and_notifies_member(member, manager, item):
    rental = request_rental(member=member, item_id=item.pk)

    rejected = reject_rental(
        rental_id=rental.pk, manager=manager, reason="  Reserved for training.  "
    )

    rejected.refresh_from_db()
    assert rejected.status == RentalStatus.REJECTED
    assert rejected.rejection_reason == "Reserved for training."
    assert_log(
        rejected,
        StatusLog.TargetType.RENTAL,
        RentalStatus.REQUESTED,
        RentalStatus.REJECTED,
        actor=manager,
        reason=rejected.rejection_reason,
    )
    notification = Notification.objects.get(recipient=member, type=NotificationType.RENTAL_REJECTED)
    assert rejected.rejection_reason in notification.message
    assert notification.linked_rental == rejected


@pytest.mark.parametrize("status", [RentalStatus.REQUESTED, RentalStatus.APPROVED])
def test_cancellation_returns_approved_item_to_available(member, item, status):
    if status == RentalStatus.APPROVED:
        item.status = ItemStatus.AWAITING_HANDOVER
        item.save(update_fields=["status"])
    rental = Rental.objects.create(member=member, item=item, status=status)

    cancelled = cancel_rental(rental_id=rental.pk, member=member, expected_status=status)

    cancelled.refresh_from_db()
    item.refresh_from_db()
    assert cancelled.status == RentalStatus.CANCELLED
    assert item.status == ItemStatus.AVAILABLE
    assert_log(cancelled, StatusLog.TargetType.RENTAL, status, RentalStatus.CANCELLED, actor=member)
    if status == RentalStatus.APPROVED:
        assert_log(
            item,
            StatusLog.TargetType.ITEM,
            ItemStatus.AWAITING_HANDOVER,
            ItemStatus.AVAILABLE,
            actor=member,
        )
    else:
        assert not StatusLog.objects.filter(target_type=StatusLog.TargetType.ITEM).exists()
    assert not Notification.objects.exists()


def test_cancellation_refuses_on_loan_rental(member, make_item):
    item = make_item(status=ItemStatus.ON_LOAN)
    rental = Rental.objects.create(member=member, item=item, status=RentalStatus.ON_LOAN)

    with pytest.raises(RentalActionError, match=RentalStatus.ON_LOAN):
        cancel_rental(rental_id=rental.pk, member=member, expected_status=RentalStatus.APPROVED)


def test_cancellation_hides_another_members_rental(member, other_member, item):
    rental = Rental.objects.create(member=other_member, item=item)

    with pytest.raises(RentalActionError) as foreign:
        cancel_rental(rental_id=rental.pk, member=member, expected_status=RentalStatus.REQUESTED)
    with pytest.raises(RentalActionError) as missing:
        cancel_rental(rental_id=rental.pk + 1, member=member, expected_status=RentalStatus.REQUESTED)

    assert foreign.value.message == missing.value.message
    rental.refresh_from_db()
    assert rental.status == RentalStatus.REQUESTED


@pytest.mark.parametrize("reason", ["Equipment needed for training.", ""])
def test_revocation_releases_item_and_notifies_member(member, manager, make_item, reason):
    item = make_item(status=ItemStatus.AWAITING_HANDOVER)
    rental = Rental.objects.create(member=member, item=item, status=RentalStatus.APPROVED)

    revoked = revoke_approval(rental_id=rental.pk, manager=manager, reason=f"  {reason}  ")

    revoked.refresh_from_db()
    item.refresh_from_db()
    assert revoked.status == RentalStatus.APPROVAL_REVOKED
    assert item.status == ItemStatus.AVAILABLE
    assert_log(
        revoked,
        StatusLog.TargetType.RENTAL,
        RentalStatus.APPROVED,
        RentalStatus.APPROVAL_REVOKED,
        actor=manager,
        reason=reason or None,
    )
    assert_log(
        item,
        StatusLog.TargetType.ITEM,
        ItemStatus.AWAITING_HANDOVER,
        ItemStatus.AVAILABLE,
        actor=manager,
        reason=reason or None,
    )
    notification = Notification.objects.get(
        recipient=member, type=NotificationType.APPROVAL_REVOKED
    )
    assert notification.linked_rental == revoked
    if reason:
        assert reason in notification.message
    else:
        assert "Reason:" not in notification.message


def test_revocation_refuses_non_approved_rental(member, manager, item):
    rental = Rental.objects.create(member=member, item=item)

    with pytest.raises(RentalActionError, match=RentalStatus.REQUESTED):
        revoke_approval(rental_id=rental.pk, manager=manager)


def test_revocation_preserves_unexpected_item_status(member, manager, make_item, caplog):
    item = make_item(status=ItemStatus.UNAVAILABLE)
    rental = Rental.objects.create(member=member, item=item, status=RentalStatus.APPROVED)

    revoke_approval(rental_id=rental.pk, manager=manager)

    item.refresh_from_db()
    assert item.status == ItemStatus.UNAVAILABLE
    assert not StatusLog.objects.filter(target_type=StatusLog.TargetType.ITEM).exists()
    assert "Expected Awaiting Handover" in caplog.text


def test_pickup_expiry_changes_only_due_approvals_and_is_idempotent(
    member, manager, make_item, make_member
):
    second_manager = make_member(role=RoleType.MANAGER)
    make_member(role=RoleType.MANAGER, is_active=False)
    now = timezone.now()
    expired_rentals = [
        Rental.objects.create(
            member=member,
            item=make_item(status=ItemStatus.AWAITING_HANDOVER),
            status=RentalStatus.APPROVED,
            pickup_expires_at=deadline,
        )
        for deadline in (now - timedelta(hours=1), now)
    ]
    future = Rental.objects.create(
        member=member,
        item=make_item(status=ItemStatus.AWAITING_HANDOVER),
        status=RentalStatus.APPROVED,
        pickup_expires_at=now + timedelta(seconds=1),
    )
    cancelled = Rental.objects.create(
        member=member,
        item=make_item(),
        status=RentalStatus.CANCELLED,
        pickup_expires_at=now - timedelta(hours=1),
    )

    assert expire_pickups(now=now) == 2
    assert expire_pickups(now=now) == 0

    reason = "No handover within 72 hours of approval."
    for expired in expired_rentals:
        expired.refresh_from_db()
        assert expired.status == RentalStatus.PICKUP_EXPIRED
        assert expired.item.status == ItemStatus.AVAILABLE
        assert_log(
            expired,
            StatusLog.TargetType.RENTAL,
            RentalStatus.APPROVED,
            RentalStatus.PICKUP_EXPIRED,
            actor=None,
            reason=reason,
        )
        assert_log(
            expired.item,
            StatusLog.TargetType.ITEM,
            ItemStatus.AWAITING_HANDOVER,
            ItemStatus.AVAILABLE,
            actor=None,
            reason=reason,
        )
        notifications = Notification.objects.filter(
            type=NotificationType.PICKUP_EXPIRED, linked_rental=expired, linked_item=expired.item
        )
        assert notifications.count() == 3
        assert set(notifications.values_list("recipient_id", flat=True)) == {
            member.pk,
            manager.pk,
            second_manager.pk,
        }
    future.refresh_from_db()
    cancelled.refresh_from_db()
    assert future.status == RentalStatus.APPROVED
    assert future.item.status == ItemStatus.AWAITING_HANDOVER
    assert cancelled.status == RentalStatus.CANCELLED
    assert Notification.objects.count() == 6
