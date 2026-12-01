import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from core.models import Photo, Rental
from core.models.choices import ItemStatus, PhotoKind


@pytest.mark.django_db
class TestItemPhotoView:
    def test_anonymous_redirected_and_member_can_view_registration_photo(
        self, client, member, item
    ):
        photo = item.photos.first()
        url = reverse("items:photo", args=[photo.pk])

        anon_resp = client.get(url)
        assert anon_resp.status_code == 302
        assert "login" in anon_resp.url

        client.force_login(member)
        ok_resp = client.get(url)
        assert ok_resp.status_code == 200

    def test_purged_and_rental_photos_return_404(
        self, client, member, manager, item, png_upload
    ):
        client.force_login(member)
        photo = item.photos.first()
        photo.purged_at = timezone.now()
        photo.save(update_fields=["purged_at"])
        assert client.get(reverse("items:photo", args=[photo.pk])).status_code == 404

        rental = Rental.objects.create(item=item, member=member)
        upload = png_upload("handover.png")
        rental_photo = Photo.objects.create(
            rental=rental,
            kind=PhotoKind.HANDOVER,
            image=upload,
            file_size_bytes=upload.size,
            mime_type="image/png",
            uploaded_by=manager,
        )
        assert client.get(reverse("items:photo", args=[rental_photo.pk])).status_code == 404


@pytest.mark.django_db
class TestItemListView:
    def test_search_filters_and_pagination_preserve_params(self, client, member, make_item):
        for i in range(1, 24):
            make_item(
                unique_number=f"CAM-{i:03d}",
                name=f"Sony Camera {i}",
                item_type="Camera",
                status=ItemStatus.AVAILABLE,
            )
        make_item(
            unique_number="TRI-001",
            name="Carbon Tripod",
            item_type="Tripod",
            status=ItemStatus.UNAVAILABLE,
        )

        client.force_login(member)
        list_url = reverse("items:list")

        # Case-insensitive search by unique number & name
        resp_num = client.get(list_url, {"q": "tri-001"})
        assert "Carbon Tripod" in resp_num.content.decode()
        assert "Sony Camera 1" not in resp_num.content.decode()

        # Invalid status is ignored
        resp_bad = client.get(list_url, {"type": "Tripod", "status": "BOGUS"})
        assert "Carbon Tripod" in resp_bad.content.decode()

        # Combined filters + pagination keep query parameters
        resp_page = client.get(
            list_url, {"q": "sony", "type": "Camera", "status": ItemStatus.AVAILABLE}
        )
        html = resp_page.content.decode()
        assert "page=2" in html
        assert "q=sony" in html
        assert "type=Camera" in html
        assert "status=Available" in html

    def test_htmx_returns_partial_without_base_layout(self, client, member, item):
        client.force_login(member)
        resp = client.get(reverse("items:list"), HTTP_HX_REQUEST="true")
        html = resp.content.decode()
        assert resp.status_code == 200
        assert "<html" not in html.lower()
        assert item.name in html

    def test_constant_query_count_between_5_and_60_items(self, client, member, make_item):
        client.force_login(member)
        list_url = reverse("items:list")

        for i in range(1, 6):
            make_item(unique_number=f"CAM-{i:03d}", name=f"Camera {i}")

        with CaptureQueriesContext(connection) as ctx_5:
            resp_5 = client.get(list_url)
            assert resp_5.status_code == 200

        for i in range(6, 61):
            make_item(unique_number=f"CAM-{i:03d}", name=f"Camera {i}")

        with CaptureQueriesContext(connection) as ctx_60:
            resp_60 = client.get(list_url)
            assert resp_60.status_code == 200

        assert len(ctx_60) <= len(ctx_5)
