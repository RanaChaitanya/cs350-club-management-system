from datetime import timedelta

import pytest
from django.conf import settings
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from core.models import Item, Member, Notification, Rental, RoleType
from notifications.services import notify
from rentals.services import request_rental

pytestmark = pytest.mark.django_db


@pytest.fixture
def member():
    return Member.objects.create(user_id="member", name="Borrower")


@pytest.fixture
def other_member():
    return Member.objects.create(user_id="other", name="Other Borrower")


@pytest.fixture
def item():
    return Item.objects.create(unique_number="CAM-001", name="Club camera", type="Camera")


def test_inbox_requires_login_and_shows_empty_state(client, member):
    url = reverse("notifications:inbox")
    assert client.get(url).url == f"{reverse('accounts:login')}?next={url}"
    client.force_login(member)
    assert b"You have no notifications yet." in client.get(url).content


def test_inbox_orders_owned_notifications_and_highlights_unread(client, member, other_member):
    older = notify(member, "test", "Earlier update")
    notify(member, "test", "Newest update")
    notify(other_member, "test", "Private update")
    Notification.objects.filter(pk=older.pk).update(
        created_at=timezone.now() - timedelta(days=1), read_at=timezone.now()
    )
    client.force_login(member)

    response = client.get(reverse("notifications:inbox"))

    assert response.status_code == 200
    assert response.content.index(b"Newest update") < response.content.index(b"Earlier update")
    assert b"Private update" not in response.content
    assert response.content.count(b">Unread</span>") == 1
    assert response.context["unread_notification_count"] == 1
    assert member.notifications.filter(read_at__isnull=True).count() == 1


def test_open_requires_post_and_csrf_then_marks_read_and_opens_the_rental(member, item):
    client = Client(enforce_csrf_checks=True)
    client.force_login(member)
    rental = Rental.objects.create(member=member, item=item)
    notification = notify(member, "test", "Open this rental", rental=rental, item=item)
    url = reverse("notifications:open", args=[notification.pk])

    assert client.get(url).status_code == 405
    assert client.post(url).status_code == 403
    notification.refresh_from_db()
    assert notification.read_at is None

    client.get(reverse("notifications:inbox"))
    csrf_token = client.cookies[settings.CSRF_COOKIE_NAME].value
    response = client.post(url, {"csrfmiddlewaretoken": csrf_token}, follow=True)
    assert response.redirect_chain == [(reverse("rentals:detail", args=[rental.pk]), 302)]
    assert b"CAM-001" in response.content
    assert response.context["unread_notification_count"] == 0
    notification.refresh_from_db()
    assert notification.read_at is not None

    first_read = notification.read_at
    csrf_token = client.cookies[settings.CSRF_COOKIE_NAME].value
    client.post(url, {"csrfmiddlewaretoken": csrf_token})
    notification.refresh_from_db()
    assert notification.read_at == first_read


def test_member_cannot_open_another_users_notification_or_rental(client, member, other_member, item):
    rental = Rental.objects.create(member=other_member, item=item)
    notification = notify(other_member, "test", "Private rental", rental=rental)
    client.force_login(member)

    assert client.post(reverse("notifications:open", args=[notification.pk])).status_code == 404
    assert client.get(reverse("rentals:detail", args=[rental.pk])).status_code == 404
    notification.refresh_from_db()
    assert notification.read_at is None


def test_manager_opens_notification_created_by_real_rental_request(client, member, item):
    manager = Member.objects.create(user_id="manager", name="Manager", role=RoleType.MANAGER)
    rental = request_rental(member=member, item_id=item.pk)
    notification = manager.notifications.get(linked_rental=rental)
    client.force_login(manager)

    assert notification.message.encode() in client.get(reverse("notifications:inbox")).content
    response = client.post(reverse("notifications:open", args=[notification.pk]), follow=True)
    assert response.redirect_chain == [(reverse("rentals:detail", args=[rental.pk]), 302)]
    assert b"Borrower" in response.content
    notification.refresh_from_db()
    assert notification.read_at is not None


@pytest.mark.parametrize("has_item", [True, False])
def test_open_falls_back_to_item_or_inbox(client, member, other_member, item, has_item):
    rental = Rental.objects.create(member=other_member, item=item)
    notification = notify(member, "test", "Update", rental=rental, item=item if has_item else None)
    client.force_login(member)

    response = client.post(reverse("notifications:open", args=[notification.pk]))

    assert response.url == (
        reverse("items:detail", args=[item.pk]) if has_item else reverse("notifications:inbox")
    )
    notification.refresh_from_db()
    assert notification.read_at is not None
