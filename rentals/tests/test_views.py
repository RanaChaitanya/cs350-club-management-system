from datetime import datetime, timedelta

import pytest
from django.contrib.messages import ERROR, SUCCESS, get_messages
from django.template import TemplateDoesNotExist
from django.template.loader import render_to_string
from django.urls import NoReverseMatch, reverse
from django.utils import timezone

from core.models import ItemStatus, Rental, RentalStatus
from rentals.services import KST, approve_rental, request_rental

pytestmark = pytest.mark.django_db


def test_anonymous_request_redirects_to_login(client, item):
    url = reverse("rentals:request", args=[item.pk])

    response = client.post(url)

    assert response.url == f"{reverse('accounts:login')}?next={url}"
    assert response.status_code == 302
    assert not Rental.objects.exists()


def test_request_requires_post(client, member, item):
    client.force_login(member)

    response = client.get(reverse("rentals:request", args=[item.pk]))

    assert response.status_code == 405
    assert not Rental.objects.exists()


def test_member_can_request_rental(client, member, item):
    client.force_login(member)

    response = client.post(
        reverse("rentals:request", args=[item.pk]), {"purpose_note": "  Club event  "}
    )

    rental = Rental.objects.get(member=member, item=item)
    assert rental.status == RentalStatus.REQUESTED
    assert rental.purpose_note == "Club event"
    assert response.status_code == 302
    assert response.url == reverse("rentals:my_rentals")
    assert [(msg.level, str(msg)) for msg in get_messages(response.wsgi_request)] == [
        (SUCCESS, f"Your request for {item.name} was sent. A manager will review it.")
    ]


def test_unavailable_item_cannot_be_requested(client, member, make_item):
    item = make_item(status=ItemStatus.UNAVAILABLE)
    client.force_login(member)

    response = client.post(reverse("rentals:request", args=[item.pk]))

    assert not Rental.objects.exists()
    assert response.status_code == 302
    assert response.url == reverse("items:detail", args=[item.pk])
    (message,) = get_messages(response.wsgi_request)
    assert message.level == ERROR
    assert "Choose an available item" in str(message)


def test_request_rejects_overlong_purpose(client, member, item):
    client.force_login(member)

    response = client.post(reverse("rentals:request", args=[item.pk]), {"purpose_note": "x" * 501})

    assert not Rental.objects.exists()
    assert response.status_code == 302
    assert response.url == reverse("items:detail", args=[item.pk])
    (message,) = get_messages(response.wsgi_request)
    assert message.level == ERROR
    assert (
        str(message) == "The purpose note can be at most 500 characters. Shorten it and try again."
    )


def test_request_for_missing_item_returns_404(client, member):
    client.force_login(member)

    response = client.post(reverse("rentals:request", args=[1]))

    assert response.status_code == 404


def test_manager_can_request_rental(client, manager, item):
    client.force_login(manager)

    response = client.post(reverse("rentals:request", args=[item.pk]))

    assert response.status_code == 302
    assert response.url == reverse("rentals:my_rentals")
    assert Rental.objects.get(member=manager, item=item).status == RentalStatus.REQUESTED


def test_member_can_cancel_own_request(client, member, item):
    rental = request_rental(member=member, item_id=item.pk)
    client.force_login(member)

    response = client.post(
        reverse("rentals:cancel", args=[rental.pk]), {"expected_status": RentalStatus.REQUESTED}
    )

    rental.refresh_from_db()
    assert rental.status == RentalStatus.CANCELLED
    assert response.status_code == 302
    assert response.url == reverse("rentals:my_rentals")
    assert [(msg.level, str(msg)) for msg in get_messages(response.wsgi_request)] == [
        (SUCCESS, f"Your request for {item.name} was cancelled.")
    ]


def test_cancelling_approved_request_releases_item(client, member, manager, item):
    rental = request_rental(member=member, item_id=item.pk)
    approve_rental(rental_id=rental.pk, manager=manager)
    client.force_login(member)

    response = client.post(
        reverse("rentals:cancel", args=[rental.pk]), {"expected_status": RentalStatus.APPROVED}
    )

    item.refresh_from_db()
    rental.refresh_from_db()
    assert item.status == ItemStatus.AVAILABLE
    assert rental.status == RentalStatus.CANCELLED
    assert response.status_code == 302
    assert response.url == reverse("rentals:my_rentals")


@pytest.mark.parametrize("payload", [{"expected_status": RentalStatus.REQUESTED}, {}])
def test_cancel_refuses_a_stale_or_missing_confirmation(client, member, manager, item, payload):
    rental = request_rental(member=member, item_id=item.pk)
    client.force_login(member)
    my_rentals = client.get(reverse("rentals:my_rentals"))
    assert b'name="expected_status" value="Requested"' in my_rentals.content
    approve_rental(rental_id=rental.pk, manager=manager)

    response = client.post(reverse("rentals:cancel", args=[rental.pk]), payload)

    rental.refresh_from_db()
    item.refresh_from_db()
    assert rental.status == RentalStatus.APPROVED
    assert item.status == ItemStatus.AWAITING_HANDOVER
    (message,) = get_messages(response.wsgi_request)
    assert message.level == ERROR
    assert "current status is Approved" in str(message)


def test_member_cannot_cancel_another_members_request(client, member, other_member, item):
    rental = request_rental(member=other_member, item_id=item.pk)
    client.force_login(member)

    response = client.post(reverse("rentals:cancel", args=[rental.pk]))

    rental.refresh_from_db()
    assert rental.status == RentalStatus.REQUESTED
    assert response.status_code == 302
    assert response.url == reverse("rentals:my_rentals")
    (message,) = get_messages(response.wsgi_request)
    assert message.level == ERROR
    assert "Refresh the rental list." in str(message)


def test_cancel_requires_post(client, member, item):
    rental = request_rental(member=member, item_id=item.pk)
    client.force_login(member)

    response = client.get(reverse("rentals:cancel", args=[rental.pk]))

    rental.refresh_from_db()
    assert response.status_code == 405
    assert rental.status == RentalStatus.REQUESTED


def test_manager_can_view_my_rentals(client, manager):
    client.force_login(manager)

    response = client.get(reverse("rentals:my_rentals"))

    assert response.status_code == 200
    assert b"You have no active rentals." in response.content
    assert b"No past rentals yet." in response.content
    assert f'href="{reverse("items:list")}">Browse items</a>'.encode() in response.content


def test_anonymous_my_rentals_redirects_to_login(client):
    url = reverse("rentals:my_rentals")

    response = client.get(url)

    assert response.status_code == 302
    assert response.url == f"{reverse('accounts:login')}?next={url}"


def test_my_rentals_splits_own_rentals_newest_first(client, member, other_member, make_item):
    active_statuses = (
        RentalStatus.REQUESTED,
        RentalStatus.APPROVED,
        RentalStatus.ON_LOAN,
        RentalStatus.RETURN_REQUESTED,
    )
    past_statuses = (
        RentalStatus.REJECTED,
        RentalStatus.CANCELLED,
        RentalStatus.APPROVAL_REVOKED,
        RentalStatus.PICKUP_EXPIRED,
        RentalStatus.RETURNED,
        RentalStatus.LOST,
    )
    rentals = {}
    now = timezone.now()
    for index, status in enumerate((*active_statuses, *past_statuses)):
        rental = Rental.objects.create(item=make_item(), member=member, status=status)
        Rental.objects.filter(pk=rental.pk).update(requested_at=now + timedelta(minutes=index))
        rentals[status] = rental
    Rental.objects.create(item=make_item(), member=other_member)
    client.force_login(member)

    response = client.get(reverse("rentals:my_rentals"))

    assert response.status_code == 200
    assert list(response.context["active_rentals"]) == [
        rentals[status] for status in reversed(active_statuses)
    ]
    assert list(response.context["past_rentals"]) == [
        rentals[status] for status in reversed(past_statuses)
    ]


@pytest.mark.parametrize(
    ("days", "text"),
    [
        (2, "2 days left"),
        (1, "1 day left"),
        (0, "Due today"),
        (-1, "1 day overdue"),
        (-2, "2 days overdue"),
    ],
)
def test_my_rentals_shows_on_loan_due_count(client, member, item, monkeypatch, days, text):
    now = datetime(2026, 10, 12, 10, tzinfo=KST)
    monkeypatch.setattr(timezone, "now", lambda: now)
    rental = Rental.objects.create(
        item=item, member=member, status=RentalStatus.ON_LOAN, due_at=now + timedelta(days=days)
    )
    client.force_login(member)

    response = client.get(reverse("rentals:my_rentals"))

    assert response.status_code == 200
    assert text.encode() in response.content
    if days < 0:
        assert f'class="mb-2 text-danger">{text}</p>'.encode() in response.content
    return_url = reverse("returns:request", args=[rental.pk])
    assert f'href="{return_url}">Request return</a>'.encode() in response.content


def test_my_rentals_shows_due_date_without_overdue_for_pending_return(client, member, item):
    due_at = timezone.localtime() - timedelta(days=2)
    Rental.objects.create(
        item=item, member=member, status=RentalStatus.RETURN_REQUESTED, due_at=due_at
    )
    client.force_login(member)

    response = client.get(reverse("rentals:my_rentals"))

    assert response.status_code == 200
    assert f"Due {due_at:%Y-%m-%d %H:%M}".encode() in response.content
    assert b"overdue" not in response.content.lower()
    assert response.context["active_rentals"][0].days_left is None


@pytest.mark.parametrize(
    ("requested_after_due", "text", "danger"),
    [
        (timedelta(days=-1), "Return requested on time", False),
        (timedelta(days=2), "Return requested 2 days late", True),
    ],
)
def test_my_rentals_judges_pending_return_by_request_time(
    client, member, item, requested_after_due, text, danger
):
    due_at = datetime(2026, 10, 12, 23, 59, 59, tzinfo=KST)
    Rental.objects.create(
        item=item,
        member=member,
        status=RentalStatus.RETURN_REQUESTED,
        due_at=due_at,
        return_requested_at=due_at + requested_after_due,
    )
    client.force_login(member)

    response = client.get(reverse("rentals:my_rentals"))

    css = "mb-2 text-danger" if danger else "mb-2"
    assert f'<p class="{css}">{text}</p>'.encode() in response.content
    assert b"overdue" not in response.content.lower()


def test_my_rentals_only_shows_cancel_modal_for_requested_and_approved(client, member, make_item):
    rentals = {
        status: Rental.objects.create(item=make_item(), member=member, status=status)
        for status in RentalStatus.values
    }
    client.force_login(member)

    response = client.get(reverse("rentals:my_rentals"))

    assert response.status_code == 200
    assert response.content.count(b'data-bs-target="#cancel-rental-') == 2
    for status in (RentalStatus.REQUESTED, RentalStatus.APPROVED):
        rental = rentals[status]
        url = reverse("rentals:cancel", args=[rental.pk])
        assert f'data-bs-target="#cancel-rental-{rental.pk}"'.encode() in response.content
        assert f'id="cancel-rental-{rental.pk}"'.encode() in response.content
        assert f'method="post" action="{url}"'.encode() in response.content


def test_my_rentals_renders_without_optional_return_integrations(client, member, item, monkeypatch):
    def reverse_without_cancel(viewname, *args, **kwargs):
        if viewname == "returns:cancel_request":
            raise NoReverseMatch(viewname)
        return reverse(viewname, *args, **kwargs)

    def missing_details(template_name):
        raise TemplateDoesNotExist(template_name)

    monkeypatch.setattr("django.urls.reverse", reverse_without_cancel)
    monkeypatch.setattr("rentals.views.get_template", missing_details)
    Rental.objects.create(item=item, member=member, status=RentalStatus.RETURN_REQUESTED)
    client.force_login(member)

    response = client.get(reverse("rentals:my_rentals"))

    assert response.status_code == 200
    assert response.context["rental_details_template"] is None
    assert b"Return Requested" in response.content
    assert b"Cancel return request" not in response.content


def test_request_component_posts_for_available_item(rf, member, item):
    request = rf.get(reverse("items:detail", args=[item.pk]))
    request.user = member

    html = render_to_string("rentals/request_form.html", {"item": item}, request=request)

    assert f'method="post" action="{reverse("rentals:request", args=[item.pk])}"' in html
    assert 'name="csrfmiddlewaretoken"' in html
    assert 'name="purpose_note"' in html
    assert 'maxlength="500"' in html


def test_request_component_hides_unavailable_item(rf, member, make_item):
    item = make_item(status=ItemStatus.UNAVAILABLE)
    request = rf.get(reverse("items:detail", args=[item.pk]))
    request.user = member

    html = render_to_string("rentals/request_form.html", {"item": item}, request=request)

    assert html.strip() == ""


def test_request_component_hides_from_anonymous_user(client, item):
    request = client.get(reverse("items:detail", args=[item.pk])).wsgi_request

    html = render_to_string("rentals/request_form.html", {"item": item}, request=request)

    assert html.strip() == ""
