from datetime import datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from django.utils import timezone

from core.models import (
    Item,
    ItemStatus,
    Member,
    Notification,
    Rental,
    RentalStatus,
    RoleType,
)
from rentals import integrations
from rentals.services import request_rental, RentalActionError
from returns import services, jobs

pytestmark = pytest.mark.django_db

KST = ZoneInfo("Asia/Seoul")


def at(day, hour=0, minute=0, second=0):
    return datetime(
        2026, 12, day, hour, minute, second,
        tzinfo=KST,
    )


@pytest.fixture
def clock(monkeypatch):
    def set_time(value):
        monkeypatch.setattr(
            timezone, "now", lambda: value
        )
        return value

    set_time(at(1, 8, 59))
    return set_time


@pytest.fixture
def member(settings):
    settings.PASSWORD_HASHERS = [
        "django.contrib.auth.hashers.MD5PasswordHasher"
    ]

    return Member.objects.create_user(
        user_id="overdue-member",
        name="Test Member",
        password="test-password",
    )


@pytest.fixture
def manager():
    return Member.objects.create_user(
        user_id="overdue-manager",
        name="Test Manager",
        password="test-password",
        role=RoleType.MANAGER,
    )


@pytest.fixture
def make_rental(member, clock):
    def create(due_at=None):
        if due_at is None:
            due_at = at(2, 23, 59, 59)

        item = Item.objects.create(
            unique_number=f"TEST-{uuid4().hex[:8]}",
            name="Test Camera",
            type="Equipment",
            status=ItemStatus.ON_LOAN,
        )

        return Rental.objects.create(
            item=item,
            member=member,
            status=RentalStatus.ON_LOAN,
            handed_over_at=due_at - timedelta(days=7),
            due_at=due_at,
        )

    return create


@pytest.fixture
def rental(make_rental):
    return make_rental()


def notifications(rental, notification_type):
    return Notification.objects.filter(
        linked_rental=rental,
        type=notification_type,
    )


def submit_return(rental):
    services.request_return(
        rental_id=rental.pk,
        member=rental.member,
        expected_version=rental.version,
    )

    rental.refresh_from_db()


def test_due_soon_notification(rental, clock):
    clock(at(1, 8, 59, 59))

    assert services.process_overdue_notifications() == 0

    clock(at(1, 9))

    assert services.process_overdue_notifications() == 1

    assert notifications(rental, "due_soon").filter(
        recipient=rental.member,
    ).count() == 1

    clock(at(1, 10))

    assert services.process_overdue_notifications() == 0
    assert notifications(rental, "due_soon").count() == 1


def test_due_soon_not_sent_on_due_date(rental, clock):
    clock(at(2, 9))

    services.process_overdue_notifications()

    assert not notifications(
        rental, "due_soon"
    ).exists()


def test_initial_overdue_notification(
    rental, manager, clock,
):
    inactive_manager = Member.objects.create_user(
        user_id="inactive-manager",
        name="Inactive Manager",
        password="test-password",
        role=RoleType.MANAGER,
        is_active=False,
    )

    clock(rental.due_at)

    assert services.process_overdue_notifications() == 0

    clock(at(3))

    assert services.process_overdue_notifications() == 1

    records = notifications(rental, "overdue")

    assert records.count() == 2
    assert records.filter(recipient=rental.member).exists()
    assert records.filter(recipient=manager).exists()
    assert not records.filter(
        recipient=inactive_manager
    ).exists()

    assert services.process_overdue_notifications() == 0

    rental.refresh_from_db()

    assert rental.status == RentalStatus.ON_LOAN
    assert rental.item.status == ItemStatus.ON_LOAN


def test_daily_overdue_reminders(
    rental, manager, clock,
):
    clock(at(3))
    services.process_overdue_notifications()

    clock(at(3, 8, 59))

    assert services.process_overdue_notifications() == 0

    clock(at(3, 9))

    assert services.process_overdue_notifications() == 1

    assert notifications(
        rental, "overdue_reminder"
    ).count() == 1

    clock(at(3, 10))

    assert services.process_overdue_notifications() == 0

    clock(at(4, 9))

    assert services.process_overdue_notifications() == 1

    reminders = notifications(
        rental, "overdue_reminder"
    )

    assert reminders.count() == 2
    assert reminders.filter(recipient=manager).count() == 0


def test_scheduler_catches_up_after_9am(
    rental, clock,
):
    clock(at(3, 12))

    assert services.process_overdue_notifications() == 1
    assert services.process_overdue_notifications() == 0

    assert notifications(rental, "overdue").count() == 1

    assert not notifications(
        rental, "overdue_reminder"
    ).exists()

    clock(at(4, 9))

    assert services.process_overdue_notifications() == 1

    assert notifications(
        rental, "overdue_reminder"
    ).count() == 1


def test_reminders_stop_and_resume(rental, clock):
    clock(at(3))
    services.process_overdue_notifications()

    clock(at(3, 1))
    submit_return(rental)

    clock(at(3, 9))

    assert services.process_overdue_notifications() == 0

    services.cancel_return_request(
        rental_id=rental.pk,
        member=rental.member,
        expected_version=rental.version,
    )

    assert services.process_overdue_notifications() == 1

    assert notifications(
        rental, "overdue_reminder"
    ).count() == 1

    assert services.process_overdue_notifications() == 0


def test_restriction_boundary(rental, clock):
    clock(rental.due_at)

    assert services.restriction_reason(
        rental.member
    ) is None

    clock(at(3))

    assert services.restriction_reason(
        rental.member
    ) is not None

    assert services.get_overdue_rentals().filter(
        pk=rental.pk
    ).exists()


def test_multiple_overdue_rentals(
    rental, make_rental, clock,
):
    other = make_rental()

    clock(at(3))

    assert services.restriction_reason(
        rental.member
    ) is not None

    submit_return(rental)

    assert services.restriction_reason(
        rental.member
    ) is not None

    submit_return(other)

    assert services.restriction_reason(
        rental.member
    ) is None


@pytest.mark.parametrize(
    "action", ["cancel", "reject", "expire"]
)
def test_restriction_reapplies(
    rental, manager, clock, action,
):
    clock(at(3))

    assert services.restriction_reason(
        rental.member
    ) is not None

    submit_return(rental)

    assert services.restriction_reason(
        rental.member
    ) is None

    if action == "cancel":
        services.cancel_return_request(
            rental_id=rental.pk,
            member=rental.member,
            expected_version=rental.version,
        )

    elif action == "reject":
        services.reject_return_request(
            rental_id=rental.pk,
            manager=manager,
            expected_version=rental.version,
            reason="Item was not returned.",
        )

    else:
        clock(rental.return_expires_at)
        assert services.expire_return_requests() == 1

    rental.refresh_from_db()

    assert rental.status == RentalStatus.ON_LOAN

    assert services.restriction_reason(
        rental.member
    ) is not None


def test_restricted_member_cannot_request_equipment(
    rental, clock,
):
    clock(at(3))

    item = Item.objects.create(
        unique_number="AVAILABLE-TEST",
        name="Test Tripod",
        type="Equipment",
        status=ItemStatus.AVAILABLE,
    )

    with pytest.raises(
        RentalActionError,
        match="Renting is restricted",
    ):
        request_rental(
            member=rental.member,
            item_id=item.pk,
        )

    assert not Rental.objects.filter(item=item).exists()

    submit_return(rental)

    new_rental = request_rental(
        member=rental.member,
        item_id=item.pk,
    )

    assert new_rental.status == RentalStatus.REQUESTED


def test_restriction_adapter(rental, clock):
    clock(at(3))

    assert integrations.restriction_reason(
        rental.member
    ) == services.restriction_reason(
        rental.member
    )


def test_overdue_job(rental, clock):
    now = clock(at(3))

    jobs.process_overdue_notifications(now)

    assert notifications(
        rental, "overdue"
    ).filter(recipient=rental.member).exists()


def test_expired_return_restricts_before_scheduler(rental, clock,):
    clock(at(3))
    submit_return(rental)
    deadline = rental.return_expires_at
    clock(deadline - timedelta(seconds=1))
    assert services.restriction_reason(rental.member) is None
    clock(deadline)
    rental.refresh_from_db()

    assert rental.status == RentalStatus.RETURN_REQUESTED
    assert services.restriction_reason(rental.member) is not None
    assert services.expire_return_requests() == 1
    rental.refresh_from_db()
    assert rental.status == RentalStatus.ON_LOAN
    assert services.restriction_reason(rental.member) is not None


def test_expired_return_blocks_new_rental(rental, clock,):
    clock(at(3))
    submit_return(rental)
    clock(rental.return_expires_at)

    item = Item.objects.create(
        unique_number="EXPIRY-GAP-TEST",
        name="Test Tripod",
        type="Equipment",
        status=ItemStatus.AVAILABLE,
    )

    with pytest.raises(RentalActionError,match="Renting is restricted",):
        request_rental(member=rental.member, item_id=item.pk,)

    assert not Rental.objects.filter(item=item).exists()
    rental.refresh_from_db()
    assert rental.status == RentalStatus.RETURN_REQUESTED


def test_expired_return_not_restricted_before_due_date(make_rental, clock,):
    rental = make_rental(due_at=at(10, 23, 59, 59),)
    clock(at(3))
    submit_return(rental)
    clock(rental.return_expires_at)

    assert services.restriction_reason(rental.member) is None
    assert services.expire_return_requests() == 1
    rental.refresh_from_db()
    assert rental.status == RentalStatus.ON_LOAN
    assert services.restriction_reason(rental.member) is None