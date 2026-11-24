from datetime import UTC, datetime, timedelta

import pytest
from django.contrib.messages import ERROR, SUCCESS, get_messages
from django.urls import reverse
from django.utils import timezone

from core.models import ItemStatus, Rental, RentalStatus, StatusLog
from rentals import services, views

pytestmark = pytest.mark.django_db


@pytest.fixture
def manager_client(client, manager):
    client.force_login(manager)
    return client


@pytest.fixture
def rental(item, member):
    return Rental.objects.create(item=item, member=member)


@pytest.mark.parametrize("action", ["manage_requests", "approve", "reject", "revoke"])
def test_manage_requires_manager(client, member, rental, action):
    if action == "manage_requests":
        url = reverse("rentals:manage_requests")
        send = client.get
    else:
        url = reverse(f"rentals:{action}", args=[rental.pk])
        send = client.post

    anonymous = send(url)
    assert anonymous.status_code == 302
    assert anonymous.url == f"{reverse('accounts:login')}?next={url}"

    client.force_login(member)
    assert send(url).status_code == 403
    rental.refresh_from_db()
    assert rental.status == RentalStatus.REQUESTED


@pytest.mark.parametrize("action", ["approve", "reject", "revoke"])
def test_manage_actions_require_post(manager_client, rental, action):
    response = manager_client.get(reverse(f"rentals:{action}", args=[rental.pk]))

    assert response.status_code == 405


def test_pending_groups_follow_request_order(manager_client, item, make_item, member, other_member):
    other_item = make_item()
    now = timezone.now()
    later = Rental.objects.create(item=item, member=member, purpose_note="Club event")
    earliest = Rental.objects.create(item=other_item, member=member)
    first = Rental.objects.create(item=item, member=other_member)
    same_time = Rental.objects.create(item=other_item, member=other_member)
    Rental.objects.filter(pk__in=[earliest.pk, same_time.pk]).update(requested_at=now)
    Rental.objects.filter(pk=first.pk).update(requested_at=now + timedelta(minutes=1))
    Rental.objects.filter(pk=later.pk).update(requested_at=now + timedelta(minutes=2))
    Rental.objects.create(item=make_item(), member=member, status=RentalStatus.APPROVED)

    response = manager_client.get(reverse("rentals:manage_requests"))

    assert response.status_code == 200
    assert response.context["tab"] == "pending"
    assert response.context["pending_count"] == 4
    assert response.context["awaiting_count"] == 1
    groups = response.context["pending_groups"]
    assert [group["item"] for group in groups] == [other_item, item]
    assert [group["requests"] for group in groups] == [[earliest, same_time], [first, later]]
    assert [[r.queue_position for r in group["requests"]] for group in groups] == [[1, 2], [1, 2]]
    assert b'aria-current="page">Pending requests (4)' in response.content
    assert b"Awaiting handover (1)" in response.content
    assert b"Club event" in response.content
    assert f'data-bs-target="#approve-rental-{first.pk}"'.encode() in response.content
    assert b"The other requests for this item will be rejected automatically." in response.content


def test_pending_unknown_tab_falls_back(manager_client):
    response = manager_client.get(reverse("rentals:manage_requests"), {"tab": "unknown"})

    assert response.context["tab"] == "pending"
    assert response.context["pending_groups"] == []
    assert b"No pending requests." in response.content


def test_restriction_blocks_approval_and_still_allows_rejection(manager_client, rental, make_item):
    overdue_item = make_item(status=ItemStatus.ON_LOAN)
    Rental.objects.create(
        item=overdue_item,
        member=rental.member,
        status=RentalStatus.ON_LOAN,
        due_at=timezone.now() - timedelta(days=1),
    )
    response = manager_client.get(reverse("rentals:manage_requests"))

    displayed_rental = response.context["pending_groups"][0]["requests"][0]
    assert displayed_rental.restriction == displayed_rental.approve_blocked_reason
    assert f"Renting is restricted because {overdue_item.name}" in displayed_rental.restriction
    assert (
        b'<button type="button" class="btn btn-primary" disabled>Approve</button>'
        in response.content
    )
    assert displayed_rental.restriction.encode() in response.content
    assert f'data-bs-target="#reject-rental-{rental.pk}"'.encode() in response.content
    assert b'maxlength="500" class="form-control" required' in response.content

    approve_response = manager_client.post(reverse("rentals:approve", args=[rental.pk]))

    (message,) = get_messages(approve_response.wsgi_request)
    assert message.level == ERROR
    assert "The requester is restricted." in str(message)
    rental.refresh_from_db()
    assert rental.status == RentalStatus.REQUESTED
    assert rental.item.status == ItemStatus.AVAILABLE

    manager_client.post(reverse("rentals:reject", args=[rental.pk]), {"reason": "Unavailable soon"})

    rental.refresh_from_db()
    assert rental.status == RentalStatus.REJECTED


def test_pending_unavailable_item_blocks_approval(manager_client, rental):
    rental.item.status = ItemStatus.UNAVAILABLE
    rental.item.save(update_fields=["status"])

    response = manager_client.get(reverse("rentals:manage_requests"))

    displayed_rental = response.context["pending_groups"][0]["requests"][0]
    assert displayed_rental.restriction is None
    assert displayed_rental.approve_blocked_reason == (
        "This item is Unavailable. It cannot be approved until it is available again."
    )


def test_approve_rejects_competing_request(manager_client, rental, other_member):
    competing = Rental.objects.create(item=rental.item, member=other_member)

    response = manager_client.post(reverse("rentals:approve", args=[rental.pk]))

    rental.refresh_from_db()
    competing.refresh_from_db()
    assert rental.status == RentalStatus.APPROVED
    assert rental.item.status == ItemStatus.AWAITING_HANDOVER
    assert competing.status == RentalStatus.REJECTED
    assert response.status_code == 302
    assert response.url == reverse("rentals:manage_requests") + "?tab=pending"
    (message,) = get_messages(response.wsgi_request)
    assert message.level == SUCCESS
    assert "Other requests for this item were rejected automatically." in str(message)


def test_single_request_approval_then_stale_approval(manager_client, rental):
    url = reverse("rentals:approve", args=[rental.pk])
    page = manager_client.get(reverse("rentals:manage_requests"))
    assert f'<form method="post" action="{url}">'.encode() in page.content
    assert b'data-bs-target="#approve-rental-' not in page.content

    first = manager_client.post(url, follow=True)
    assert b"Other requests for this item were rejected automatically." not in first.content
    assert b"Approved " in first.content

    second = manager_client.post(url)
    (message,) = get_messages(second.wsgi_request)
    assert message.level == ERROR
    assert "Its current status is Approved." in str(message)


@pytest.mark.parametrize("reason", ["", "  ", "x" * 501])
def test_rejection_requires_valid_reason(manager_client, rental, reason):
    response = manager_client.post(reverse("rentals:reject", args=[rental.pk]), {"reason": reason})

    rental.refresh_from_db()
    assert rental.status == RentalStatus.REQUESTED
    assert rental.rejection_reason is None
    assert response.url == reverse("rentals:manage_requests") + "?tab=pending"
    (message,) = get_messages(response.wsgi_request)
    assert message.level == ERROR
    assert str(message) == "Enter a reason for the rejection (up to 500 characters) and try again."


def test_reject_stores_reason(manager_client, rental):
    response = manager_client.post(
        reverse("rentals:reject", args=[rental.pk]), {"reason": "  Reserved for a club event  "}
    )

    rental.refresh_from_db()
    assert rental.status == RentalStatus.REJECTED
    assert rental.rejection_reason == "Reserved for a club event"
    assert response.status_code == 302
    assert response.url == reverse("rentals:manage_requests") + "?tab=pending"
    (message,) = get_messages(response.wsgi_request)
    assert message.level == SUCCESS


@pytest.mark.parametrize("reason", [None, "  Reserved for a club event  "])
def test_revoke_releases_item(manager_client, manager, rental, reason):
    services.approve_rental(rental_id=rental.pk, manager=manager)
    data = {} if reason is None else {"reason": reason}

    response = manager_client.post(reverse("rentals:revoke", args=[rental.pk]), data)

    rental.refresh_from_db()
    assert rental.status == RentalStatus.APPROVAL_REVOKED
    assert rental.item.status == ItemStatus.AVAILABLE
    assert response.status_code == 302
    assert response.url == reverse("rentals:manage_requests") + "?tab=awaiting"
    log = StatusLog.objects.get(
        target_type=StatusLog.TargetType.RENTAL,
        target_id=rental.pk,
        new_status=RentalStatus.APPROVAL_REVOKED,
    )
    assert log.reason == (reason.strip() if reason is not None else None)
    (message,) = get_messages(response.wsgi_request)
    assert message.level == SUCCESS


def test_revoke_rejects_overlong_reason(manager_client, manager, rental):
    services.approve_rental(rental_id=rental.pk, manager=manager)

    response = manager_client.post(
        reverse("rentals:revoke", args=[rental.pk]), {"reason": "x" * 501}
    )

    rental.refresh_from_db()
    assert rental.status == RentalStatus.APPROVED
    assert rental.item.status == ItemStatus.AWAITING_HANDOVER
    assert response.url == reverse("rentals:manage_requests") + "?tab=awaiting"
    (message,) = get_messages(response.wsgi_request)
    assert message.level == ERROR
    assert "Enter up to 500 characters" in str(message)


def test_revoke_rejects_non_approved_rental(manager_client, rental):
    response = manager_client.post(reverse("rentals:revoke", args=[rental.pk]))

    rental.refresh_from_db()
    assert rental.status == RentalStatus.REQUESTED
    assert response.url == reverse("rentals:manage_requests") + "?tab=awaiting"
    (message,) = get_messages(response.wsgi_request)
    assert message.level == ERROR
    assert "current status is Requested" in str(message)


def test_awaiting_uses_pickup_deadline_order_and_time_left(
    manager_client, manager, rental, make_item, monkeypatch
):
    now = datetime(2026, 11, 24, 2, tzinfo=UTC)
    monkeypatch.setattr(views.timezone, "now", lambda: now)
    approvals = [
        Rental.objects.create(
            item=make_item(status=ItemStatus.AWAITING_HANDOVER),
            member=rental.member,
            status=RentalStatus.APPROVED,
            approving_manager=manager,
            approved_at=now + remaining - services.PICKUP_WINDOW,
            pickup_expires_at=now + remaining,
        )
        for remaining in [
            timedelta(hours=24),
            timedelta(hours=2, minutes=35, seconds=59),
            timedelta(seconds=-1),
            timedelta(hours=2, minutes=35, seconds=59),
            timedelta(0),
        ]
    ]

    response = manager_client.get(reverse("rentals:manage_requests"), {"tab": "awaiting"})

    assert response.status_code == 200
    assert response.context["tab"] == "awaiting"
    assert response.context["pending_count"] == 1
    assert response.context["awaiting_count"] == 5
    rentals = list(response.context["awaiting_rentals"])
    assert rentals == [approvals[i] for i in [2, 4, 1, 3, 0]]
    assert [
        (r.pickup_hours_left, r.pickup_minutes_left, r.pickup_overdue, r.pickup_soon)
        for r in rentals
    ] == [
        (0, 0, True, True),
        (0, 0, True, True),
        (2, 35, False, True),
        (2, 35, False, True),
        (24, 0, False, False),
    ]
    assert b'aria-current="page">Awaiting handover (5)' in response.content
    assert b"Pickup window ended. The approval will expire automatically." in response.content
    assert b'class="mb-0 text-danger">2 h 35 min left</p>' in response.content
    assert b'class="mb-0">24 h 0 min left</p>' in response.content
    handover_url = reverse("rentals:handover", args=[approvals[0].pk])
    assert f'href="{handover_url}">Record handover</a>'.encode() in response.content
    assert b'maxlength="500" class="form-control"></textarea>' in response.content


def test_awaiting_handles_missing_deadline(manager_client, rental):
    rental.status = RentalStatus.APPROVED
    rental.save(update_fields=["status"])

    response = manager_client.get(reverse("rentals:manage_requests"), {"tab": "awaiting"})

    assert response.status_code == 200
    assert list(response.context["awaiting_rentals"]) == [rental]
    assert b"The pickup deadline is missing." in response.content


def test_awaiting_empty_state(manager_client):
    response = manager_client.get(reverse("rentals:manage_requests"), {"tab": "awaiting"})

    assert b"No approved rentals are waiting for handover." in response.content
