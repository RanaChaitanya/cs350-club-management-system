from datetime import datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from django.urls import reverse
from django.utils import timezone

from core.models import (
    CheckInResult,
    Item,
    ItemStatus,
    Member,
    Rental,
    RentalStatus,
    RoleType,
    StatusLog,
    Warning,
    WarningChannel,
)
from returns.history import get_item_statistics

pytestmark = pytest.mark.django_db

KST = ZoneInfo("Asia/Seoul")

NOW = datetime(
    2026, 12, 10, 12, 0,
    tzinfo=KST,
)


@pytest.fixture(autouse=True)
def configure_tests(settings, monkeypatch):
    settings.PASSWORD_HASHERS = [
        "django.contrib.auth.hashers.MD5PasswordHasher"
    ]

    monkeypatch.setattr(
        timezone,
        "now",
        lambda: NOW,
    )


@pytest.fixture
def manager():
    return Member.objects.create_user(
        user_id="history-manager",
        name="History Manager",
        password="test-password",
        role=RoleType.MANAGER,
    )


@pytest.fixture
def member():
    return Member.objects.create_user(
        user_id="member-alpha",
        name="Alpha Member",
        password="test-password",
    )


@pytest.fixture
def other_member():
    return Member.objects.create_user(
        user_id="member-beta",
        name="Beta Member",
        password="test-password",
    )


def make_item(name="Test Camera", number=None):
    return Item.objects.create(
        unique_number=number or f"H-{uuid4().hex[:10]}",
        name=name,
        type="Equipment",
        status=ItemStatus.AVAILABLE,
    )


def make_rental(
    member,
    item,
    *,
    status=RentalStatus.RETURNED,
    requested_at=None,
    handed_over_at=None,
    due_at=None,
    return_requested_at=None,
    return_expires_at=None,
    checked_in_at=None,
):
    rental = Rental.objects.create(
        member=member,
        item=item,
        status=status,
        handed_over_at=handed_over_at,
        due_at=due_at,
        return_requested_at=return_requested_at,
        return_expires_at=return_expires_at,
        checked_in_at=checked_in_at,
        check_in_result=(
            CheckInResult.OK
            if status == RentalStatus.RETURNED
            else None
        ),
    )

    if requested_at is not None:
        Rental.objects.filter(
            pk=rental.pk,
        ).update(
            requested_at=requested_at,
        )

        rental.refresh_from_db()

    return rental


def test_manager_can_view_all_rentals(
    client, manager, member, other_member,
):
    first = make_rental(
        member,
        make_item("Camera"),
    )

    second = make_rental(
        other_member,
        make_item("Tripod"),
    )

    client.force_login(manager)

    response = client.get(
        reverse("returns:history")
    )

    assert response.status_code == 200

    assert {
        rental.pk
        for rental in response.context["rental_page"]
    } == {first.pk, second.pk}

    assert b"Alpha Member" in response.content
    assert b"Beta Member" in response.content


def test_member_cannot_access_manager_history(
    client, member,
):
    client.force_login(member)

    response = client.get(
        reverse("returns:history")
    )

    assert response.status_code == 403


def test_anonymous_cannot_access_history(client):
    response = client.get(
        reverse("returns:history")
    )

    assert response.status_code == 302


def test_filter_by_status(
    client, manager, member,
):
    returned = make_rental(
        member,
        make_item(),
    )

    make_rental(
        member,
        make_item(),
        status=RentalStatus.LOST,
    )

    client.force_login(manager)

    response = client.get(
        reverse("returns:history"),
        {"status": RentalStatus.RETURNED},
    )

    assert list(
        response.context["rental_page"]
    ) == [returned]


@pytest.mark.parametrize(
    "search",
    ["Alpha Member", "member-alpha"],
)
def test_filter_by_member(
    client, manager, member, other_member, search,
):
    matching = make_rental(
        member,
        make_item(),
    )

    make_rental(
        other_member,
        make_item(),
    )

    client.force_login(manager)

    response = client.get(
        reverse("returns:history"),
        {"member": search},
    )

    assert list(
        response.context["rental_page"]
    ) == [matching]


@pytest.mark.parametrize(
    "search",
    ["Camera", "CAM-001"],
)
def test_filter_by_item(
    client, manager, member, search,
):
    matching = make_rental(
        member,
        make_item("Camera", "CAM-001"),
    )

    make_rental(
        member,
        make_item("Tripod", "TRI-001"),
    )

    client.force_login(manager)

    response = client.get(
        reverse("returns:history"),
        {"item": search},
    )

    assert list(
        response.context["rental_page"]
    ) == [matching]


def test_period_filter_is_inclusive(
    client, manager, member,
):
    before = datetime(
        2026, 11, 30, 23, 59, 59,
        tzinfo=KST,
    )

    start = datetime(
        2026, 12, 1, 0, 0,
        tzinfo=KST,
    )

    end = datetime(
        2026, 12, 5, 23, 59, 59,
        tzinfo=KST,
    )

    after = datetime(
        2026, 12, 6, 0, 0,
        tzinfo=KST,
    )

    for value in (before, after):
        make_rental(
            member,
            make_item(),
            requested_at=value,
        )

    first = make_rental(
        member,
        make_item(),
        requested_at=start,
    )

    last = make_rental(
        member,
        make_item(),
        requested_at=end,
    )

    client.force_login(manager)

    response = client.get(
        reverse("returns:history"),
        {
            "start_date": "2026-12-01",
            "end_date": "2026-12-05",
        },
    )

    assert list(
        response.context["rental_page"]
    ) == [last, first]


def test_combined_filters(
    client, manager, member, other_member,
):
    camera = make_item("Camera")

    matching = make_rental(
        member,
        camera,
        requested_at=NOW - timedelta(days=2),
    )

    make_rental(
        other_member,
        camera,
    )

    make_rental(
        member,
        camera,
        status=RentalStatus.LOST,
    )

    make_rental(
        member,
        make_item("Tripod"),
    )

    client.force_login(manager)

    response = client.get(
        reverse("returns:history"),
        {
            "member": "alpha",
            "item": "Camera",
            "status": RentalStatus.RETURNED,
            "start_date": "2026-12-01",
            "end_date": "2026-12-10",
        },
    )

    assert list(
        response.context["rental_page"]
    ) == [matching]


def test_invalid_date_range(
    client, manager, member,
):
    make_rental(member, make_item())

    client.force_login(manager)

    response = client.get(
        reverse("returns:history"),
        {
            "start_date": "2026-12-10",
            "end_date": "2026-12-01",
        },
    )

    assert response.status_code == 200
    assert "end_date" in response.context["filter_form"].errors
    assert len(response.context["rental_page"]) == 0


def test_invalid_status_filter(client, manager):
    client.force_login(manager)

    response = client.get(
        reverse("returns:history"),
        {"status": "Invalid"},
    )

    assert response.status_code == 200
    assert "status" in response.context["filter_form"].errors


def test_history_pagination(
    client, manager, member,
):
    rentals = [
        make_rental(member, make_item())
        for _ in range(12)
    ]

    client.force_login(manager)

    url = reverse("returns:history")

    first = client.get(
        url,
        {"status": RentalStatus.RETURNED},
    )

    second = client.get(
        url,
        {
            "status": RentalStatus.RETURNED,
            "page": 2,
        },
    )

    assert len(first.context["rental_page"]) == 10
    assert len(second.context["rental_page"]) == 2

    assert {
        rental.pk
        for rental in [
            *first.context["rental_page"],
            *second.context["rental_page"],
        ]
    } == {
        rental.pk
        for rental in rentals
    }

    html = first.content.decode()

    assert "status=Returned&amp;page=2" in html


def test_manager_can_view_audit_records(
    client, manager, member,
):
    rental = make_rental(
        member,
        make_item(),
    )

    StatusLog.objects.create(
        target_type=StatusLog.TargetType.RENTAL,
        target_id=rental.pk,
        previous_status=RentalStatus.ON_LOAN,
        new_status=RentalStatus.RETURNED,
        changed_by=manager,
        reason="Inspection completed.",
    )

    Warning.objects.create(
        rental=rental,
        recipient=member,
        issued_by=manager,
        channel=WarningChannel.PHONE,
        note="Historical warning",
    )

    client.force_login(manager)

    response = client.get(
        reverse("returns:history")
    )

    html = " ".join(
        response.content.decode().split()
    )

    assert "Inspection completed." in html
    assert "Historical warning" in html
    assert "Changed by: History Manager" in html
    assert "Recorded by: History Manager" in html
    assert "On Loan → Returned" in html


def test_statistics_exclude_unfulfilled_requests(member):
    camera = make_item()
    unused = make_item("Unused item")

    for status in (
        RentalStatus.REQUESTED,
        RentalStatus.REJECTED,
        RentalStatus.CANCELLED,
        RentalStatus.PICKUP_EXPIRED,
    ):
        make_rental(
            member,
            camera,
            status=status,
        )

    make_rental(
        member,
        camera,
        handed_over_at=NOW - timedelta(days=10),
        due_at=NOW - timedelta(days=3),
        return_requested_at=NOW - timedelta(days=4),
        checked_in_at=NOW,
    )

    statistics = {
        item.pk: item
        for item in get_item_statistics(now=NOW)
    }

    assert statistics[camera.pk].rental_count == 1
    assert statistics[camera.pk].overdue_count == 0

    assert statistics[unused.pk].rental_count == 0
    assert statistics[unused.pk].overdue_count == 0


def test_statistics_use_return_request_time(member):
    camera = make_item()

    handover = NOW - timedelta(days=10)
    due = NOW - timedelta(days=3)

    make_rental(
        member,
        camera,
        handed_over_at=handover,
        due_at=due,
        return_requested_at=due - timedelta(days=1),
        checked_in_at=NOW,
    )

    make_rental(
        member,
        camera,
        handed_over_at=handover,
        due_at=due,
        return_requested_at=due + timedelta(days=1),
        checked_in_at=NOW,
    )

    item = get_item_statistics(now=NOW).get(
        pk=camera.pk,
    )

    assert item.rental_count == 2
    assert item.overdue_count == 1


@pytest.mark.parametrize(
    "status,days_until_due,expected",
    [
        (RentalStatus.ON_LOAN, 2, 0),
        (RentalStatus.ON_LOAN, -2, 1),
        (RentalStatus.LOST, -8, 1),
    ],
)
def test_statistics_count_active_and_lost_overdue(
    member, status, days_until_due, expected,
):
    camera = make_item()

    make_rental(
        member,
        camera,
        status=status,
        handed_over_at=NOW - timedelta(days=20),
        due_at=NOW + timedelta(days=days_until_due),
    )

    item = get_item_statistics(now=NOW).get(
        pk=camera.pk,
    )

    assert item.rental_count == 1
    assert item.overdue_count == expected


@pytest.mark.parametrize(
    "request_offset,expiry_offset,expected",
    [
        (-1, 1, 0),
        (1, 1, 1),
        (-2, 0, 1),
    ],
)
def test_statistics_handle_pending_return_requests(
    member, request_offset, expiry_offset, expected,
):
    camera = make_item()
    due = NOW - timedelta(days=1)

    make_rental(
        member,
        camera,
        status=RentalStatus.RETURN_REQUESTED,
        handed_over_at=NOW - timedelta(days=10),
        due_at=due,
        return_requested_at=due + timedelta(
            hours=request_offset,
        ),
        return_expires_at=NOW + timedelta(
            hours=expiry_offset,
        ),
    )

    item = get_item_statistics(now=NOW).get(
        pk=camera.pk,
    )

    assert item.overdue_count == expected


def test_statistics_period_uses_handover_date(member):
    camera = make_item()

    make_rental(
        member,
        camera,
        requested_at=NOW - timedelta(days=20),
        handed_over_at=NOW - timedelta(days=5),
    )

    make_rental(
        member,
        camera,
        requested_at=NOW - timedelta(days=30),
        handed_over_at=NOW - timedelta(days=20),
    )

    item = get_item_statistics(
        start_date=datetime(2026, 12, 1).date(),
        end_date=datetime(2026, 12, 10).date(),
        now=NOW,
    ).get(pk=camera.pk)

    assert item.rental_count == 1


def test_statistics_use_one_aggregate_query(
    member, django_assert_num_queries,
):
    for index in range(10):
        make_rental(
            member,
            make_item(f"Equipment {index}"),
            handed_over_at=NOW - timedelta(days=3),
        )

    with django_assert_num_queries(1):
        statistics = list(
            get_item_statistics(now=NOW)
        )

        assert len(statistics) == 10

        for item in statistics:
            assert item.rental_count == 1
            assert item.overdue_count == 0


def test_statistics_pagination_is_independent(
    client, manager, member,
):
    for index in range(22):
        make_item(f"Item {index:02}")

    make_rental(
        member,
        Item.objects.first(),
    )

    client.force_login(manager)

    url = reverse("returns:history")

    first = client.get(url)

    second = client.get(
        url,
        {"stats_page": 2},
    )

    assert len(
        first.context["statistics_page"]
    ) == 20

    assert len(
        second.context["statistics_page"]
    ) == 2

    assert list(
        first.context["rental_page"]
    ) == list(
        second.context["rental_page"]
    )