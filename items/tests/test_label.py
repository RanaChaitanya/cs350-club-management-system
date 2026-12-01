import pytest
from django.urls import reverse

from core.models import Rental
from core.models.choices import RentalStatus


@pytest.mark.django_db
class TestItemLabelView:
    def test_anonymous_redirected_to_login_with_next(self, client, item):
        url = reverse("items:label", args=[item.pk])
        response = client.get(url)
        assert response.status_code == 302
        assert reverse("accounts:login") in response.url
        assert "next=" in response.url

    def test_member_forbidden_and_manager_succeeds(
        self, client, member, manager, item
    ):
        url = reverse("items:label", args=[item.pk])

        client.force_login(member)
        assert client.get(url).status_code == 403

        client.force_login(manager)
        assert client.get(url).status_code == 200

    def test_label_contains_svg_and_absolute_detail_url(
        self, client, manager, item
    ):
        client.force_login(manager)
        response = client.get(reverse("items:label", args=[item.pk]))
        html = response.content.decode()

        detail_url = response.wsgi_request.build_absolute_uri(
            reverse("items:detail", args=[item.pk])
        )
        assert "<svg" in html
        assert detail_url in html
        assert item.unique_number in html
        assert item.name in html

    def test_label_contains_no_member_data(
        self, client, manager, member, item
    ):
        Rental.objects.create(item=item, member=member, status=RentalStatus.REQUESTED)
        client.force_login(manager)
        html = client.get(reverse("items:label", args=[item.pk])).content.decode()

        assert member.name not in html
        assert member.user_id not in html
