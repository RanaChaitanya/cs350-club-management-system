import pytest
from django.urls import reverse

from core.models import Item, Rental
from core.models.choices import ItemStatus, RentalStatus


@pytest.mark.django_db
class TestPermissionsAndManageViews:
    def test_anonymous_redirected_and_member_gets_403_on_manager_urls(
        self, client, member, item
    ):
        get_urls = [
            reverse("items:manage"),
            reverse("items:create"),
            reverse("items:edit", args=[item.pk]),
            reverse("items:label", args=[item.pk]),
        ]
        post_urls = [
            reverse("items:create"),
            reverse("items:edit", args=[item.pk]),
            reverse("items:mark_unavailable", args=[item.pk]),
            reverse("items:mark_available", args=[item.pk]),
        ]

        for url in get_urls:
            resp = client.get(url)
            assert resp.status_code == 302
            assert "login" in resp.url

        for url in post_urls:
            resp = client.post(url, {})
            assert resp.status_code == 302
            assert "login" in resp.url

        client.force_login(member)
        for url in get_urls:
            assert client.get(url).status_code == 403
        for url in post_urls:
            assert client.post(url, {}).status_code == 403

    def test_create_and_edit_flow_with_validation_repopulation(
        self, client, manager, png_upload
    ):
        client.force_login(manager)
        create_url = reverse("items:create")

        # Invalid submit (0 photos) keeps entered text fields and parts rows filled
        bad_resp = client.post(
            create_url,
            {
                "name": "Zoom H6 Recorder",
                "type": "Audio",
                "number_prefix": "AUD",
                "storage_location": "Locker 2",
                "condition_note": "Like new",
                "parts-TOTAL_FORMS": "1",
                "parts-INITIAL_FORMS": "0",
                "parts-MIN_NUM_FORMS": "1",
                "parts-MAX_NUM_FORMS": "1000",
                "parts-0-name": "XY Capsule",
                "parts-0-quantity": "1",
            },
        )
        html = bad_resp.content.decode()
        assert bad_resp.status_code == 200
        assert "Zoom H6 Recorder" in html
        assert "XY Capsule" in html
        assert "Some fields need attention" in html

        # Valid submit creates item and redirects to detail
        ok_resp = client.post(
            create_url,
            {
                "name": "Zoom H6 Recorder",
                "type": "Audio",
                "number_prefix": "AUD",
                "storage_location": "Locker 2",
                "condition_note": "Like new",
                "parts-TOTAL_FORMS": "1",
                "parts-INITIAL_FORMS": "0",
                "parts-MIN_NUM_FORMS": "1",
                "parts-MAX_NUM_FORMS": "1000",
                "parts-0-name": "XY Capsule",
                "parts-0-quantity": "1",
                "photos": [png_upload("h6.png")],
            },
        )
        created = Item.objects.get(unique_number="AUD-001")
        assert ok_resp.status_code == 302
        assert ok_resp.url == reverse("items:detail", args=[created.pk])

    def test_mark_unavailable_reports_pending_requests_and_return_to_available(
        self, client, manager, member, other_member, item
    ):
        Rental.objects.create(item=item, member=member, status=RentalStatus.REQUESTED)
        Rental.objects.create(item=item, member=other_member, status=RentalStatus.REQUESTED)

        client.force_login(manager)
        unavail_resp = client.post(
            reverse("items:mark_unavailable", args=[item.pk]),
            {"reason": "Battery door cracked", "expected_status": ItemStatus.AVAILABLE},
            follow=True,
        )
        item.refresh_from_db()
        assert item.status == ItemStatus.UNAVAILABLE
        assert "2 pending requests exist for this item" in unavail_resp.content.decode()
        assert Rental.objects.filter(item=item, status=RentalStatus.REQUESTED).count() == 2

        avail_resp = client.post(
            reverse("items:mark_available", args=[item.pk]),
            {"note": "Replaced door", "expected_status": ItemStatus.UNAVAILABLE},
            follow=True,
        )
        item.refresh_from_db()
        assert item.status == ItemStatus.AVAILABLE
        assert avail_resp.status_code == 200
