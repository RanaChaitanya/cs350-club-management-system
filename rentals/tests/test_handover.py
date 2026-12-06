from datetime import UTC, datetime, timedelta
from io import BytesIO

import pytest
from django.contrib.messages import SUCCESS, get_messages
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import OperationalError
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from core.models import (
    ItemPart,
    ItemStatus,
    Notification,
    Photo,
    PhotoKind,
    Rental,
    RentalStatus,
    StatusLog,
)
from rentals import services
from rentals.integrations import NotificationType

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def photo_storage(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


@pytest.fixture
def manager_client(client, manager):
    client.force_login(manager)
    return client


@pytest.fixture
def approved_rental(item, member, manager):
    requested = Rental.objects.create(item=item, member=member)
    return services.approve_rental(rental_id=requested.pk, manager=manager)


@pytest.fixture
def parts(approved_rental):
    item = approved_rental.item
    charger = ItemPart.objects.create(item=item, name="Charger", quantity=1)
    battery = ItemPart.objects.create(item=item, name="Battery", quantity=2)
    return battery, charger


@pytest.fixture
def overdue_rental(approved_rental, make_item):
    return Rental.objects.create(
        member=approved_rental.member,
        item=make_item(status=ItemStatus.ON_LOAN),
        status=RentalStatus.ON_LOAN,
        due_at=timezone.now() - timedelta(days=1),
    )


def make_photo(image_format="JPEG"):
    buffer = BytesIO()
    Image.new("RGB", (12, 8), "purple").save(buffer, format=image_format)
    return SimpleUploadedFile(
        f"condition.{image_format.lower()}", buffer.getvalue(), content_type="text/plain"
    )


def handover_url(rental):
    return reverse("rentals:handover", args=[rental.pk])


def assert_handover_unchanged(
    rental, media_root, *, status=RentalStatus.APPROVED, item_status=ItemStatus.AWAITING_HANDOVER
):
    rental.refresh_from_db()
    assert rental.status == status
    assert rental.item.status == item_status
    assert rental.handed_over_at is None
    assert rental.handover_manager_id is None
    assert rental.due_at is None
    assert not rental.photos.exists()
    assert not rental.checklist_results.exists()
    assert not StatusLog.objects.filter(new_status=RentalStatus.ON_LOAN).exists()
    assert not Notification.objects.filter(type=NotificationType.HANDOVER_COMPLETED).exists()
    assert not any(path.is_file() for path in media_root.rglob("*"))


@pytest.mark.parametrize(("period", "days"), [({}, 7), ({"rental_days": 14}, 14)])
def test_record_handover(approved_rental, manager, parts, period, days):
    battery, charger = parts
    uploads = [make_photo("JPEG"), make_photo("PNG"), make_photo("WEBP")]

    rental = services.record_handover(
        rental_id=approved_rental.pk,
        manager=manager,
        photos=uploads,
        checklist={battery.pk: (True, "  Fully charged  "), charger.pk: (False, "  ")},
        note="  Reviewed at pickup  ",
        **period,
    )

    assert rental.pk == approved_rental.pk
    rental.refresh_from_db()
    assert rental.status == RentalStatus.ON_LOAN
    assert rental.item.status == ItemStatus.ON_LOAN
    assert rental.handed_over_at is not None
    assert rental.handover_manager == manager
    assert rental.due_at == services.compute_due_at(handed_over_at=rental.handed_over_at, days=days)
    assert list(
        rental.checklist_results.order_by("pk").values_list(
            "stage", "part_name", "expected_quantity", "is_present", "note"
        )
    ) == [
        ("Handover", "Battery", 2, True, "Fully charged"),
        ("Handover", "Charger", 1, False, None),
    ]

    photos = list(rental.photos.order_by("pk"))
    assert [photo.mime_type for photo in photos] == ["image/jpeg", "image/png", "image/webp"]
    for photo, upload in zip(photos, uploads, strict=True):
        assert photo.kind == PhotoKind.HANDOVER
        assert photo.uploaded_by == manager
        assert photo.file_size_bytes == upload.size > 0
        upload.seek(0)
        with photo.image.open("rb") as stored:
            assert stored.read() == upload.read()

    rental_log = StatusLog.objects.get(
        target_type=StatusLog.TargetType.RENTAL,
        target_id=rental.pk,
        new_status=RentalStatus.ON_LOAN,
    )
    assert rental_log.previous_status == RentalStatus.APPROVED
    assert rental_log.changed_by == manager
    assert rental_log.reason == "Reviewed at pickup"
    item_log = StatusLog.objects.get(
        target_type=StatusLog.TargetType.ITEM,
        target_id=rental.item_id,
        new_status=ItemStatus.ON_LOAN,
    )
    assert item_log.previous_status == ItemStatus.AWAITING_HANDOVER
    assert item_log.changed_by == manager
    assert item_log.reason is None
    notification = Notification.objects.get(
        recipient=rental.member, type=NotificationType.HANDOVER_COMPLETED, linked_rental=rental
    )
    assert notification.linked_item == rental.item
    assert timezone.localtime(rental.due_at).strftime("%Y-%m-%d %H:%M") in notification.message


@pytest.mark.parametrize("count", [0, 6])
def test_record_handover_requires_one_to_five_photos(approved_rental, manager, tmp_path, count):
    with pytest.raises(services.RentalActionError, match="Add 1 to 5 JPEG, PNG or WebP photos"):
        services.record_handover(
            rental_id=approved_rental.pk,
            manager=manager,
            photos=[make_photo() for _ in range(count)],
            checklist={},
        )

    assert_handover_unchanged(approved_rental, tmp_path)


def test_record_handover_rejects_non_image(approved_rental, manager, tmp_path):
    upload = SimpleUploadedFile("fake.jpg", b"not an image", content_type="image/jpeg")

    with pytest.raises(services.RentalActionError, match="fake.jpg is not a JPEG") as error:
        services.record_handover(
            rental_id=approved_rental.pk, manager=manager, photos=[upload], checklist={}
        )

    assert "Add 1 to 5 JPEG, PNG or WebP photos and try again." in error.value.message
    assert_handover_unchanged(approved_rental, tmp_path)


@pytest.mark.parametrize("days", [0, 15])
def test_record_handover_rejects_invalid_period(approved_rental, manager, tmp_path, days):
    with pytest.raises(services.RentalActionError, match="must be between 1 and 14 days"):
        services.record_handover(
            rental_id=approved_rental.pk,
            manager=manager,
            photos=[make_photo()],
            checklist={},
            rental_days=days,
        )

    assert_handover_unchanged(approved_rental, tmp_path)


@pytest.mark.parametrize(
    ("record", "field", "value", "message"),
    [
        ("rental", "status", RentalStatus.CANCELLED, "current status is Cancelled"),
        ("item", "status", ItemStatus.UNAVAILABLE, "item's current status is Unavailable"),
        ("rental", "pickup_expires_at", None, "The pickup deadline is missing"),
    ],
)
def test_record_handover_checks_current_state(
    approved_rental, manager, tmp_path, record, field, value, message
):
    target = approved_rental if record == "rental" else approved_rental.item
    setattr(target, field, value)
    target.save(update_fields=[field])

    with pytest.raises(services.RentalActionError, match=message):
        services.record_handover(
            rental_id=approved_rental.pk, manager=manager, photos=[make_photo()], checklist={}
        )

    assert_handover_unchanged(
        approved_rental,
        tmp_path,
        status=approved_rental.status,
        item_status=approved_rental.item.status,
    )


def test_record_handover_refuses_at_pickup_deadline(
    approved_rental, manager, tmp_path, monkeypatch
):
    deadline = approved_rental.pickup_expires_at
    monkeypatch.setattr(timezone, "now", lambda: deadline)

    with pytest.raises(services.RentalActionError, match="The pickup window .* ended on") as error:
        services.record_handover(
            rental_id=approved_rental.pk, manager=manager, photos=[make_photo()], checklist={}
        )

    assert timezone.localtime(deadline).strftime("%Y-%m-%d %H:%M") in error.value.message
    assert "the member can request the item again." in error.value.message
    assert_handover_unchanged(approved_rental, tmp_path)


def test_record_handover_refuses_restricted_member(
    approved_rental, manager, tmp_path, overdue_rental
):
    with pytest.raises(services.RentalActionError, match="The member is restricted") as error:
        services.record_handover(
            rental_id=approved_rental.pk, manager=manager, photos=[make_photo()], checklist={}
        )

    assert overdue_rental.item.unique_number in error.value.message
    assert "after the restriction is lifted, or revoke the approval." in error.value.message
    assert_handover_unchanged(approved_rental, tmp_path)


def test_record_handover_rejects_stale_checklist(approved_rental, manager, parts, tmp_path):
    with pytest.raises(services.RentalActionError, match="parts list changed"):
        services.record_handover(
            rental_id=approved_rental.pk,
            manager=manager,
            photos=[make_photo()],
            checklist={parts[0].pk: (True, "")},
        )

    assert_handover_unchanged(approved_rental, tmp_path)


def test_record_handover_rolls_back_files_and_database(
    approved_rental, manager, parts, monkeypatch, tmp_path
):
    def fail_notification(*args, **kwargs):
        assert approved_rental.photos.count() == 2
        assert approved_rental.checklist_results.count() == 2
        assert sum(path.is_file() for path in tmp_path.rglob("*")) == 2
        raise RuntimeError("notification failed")

    monkeypatch.setattr(services, "notify", fail_notification)

    with pytest.raises(RuntimeError, match="notification failed"):
        services.record_handover(
            rental_id=approved_rental.pk,
            manager=manager,
            photos=[make_photo(), make_photo("PNG")],
            checklist={part.pk: (True, "") for part in parts},
        )

    assert_handover_unchanged(approved_rental, tmp_path)


def test_record_handover_cleans_up_file_when_photo_insert_fails(
    approved_rental, manager, monkeypatch, tmp_path
):
    def fail_insert(photo):
        assert photo.image.storage.exists(photo.image.name)
        raise OperationalError("photo row failed")

    monkeypatch.setattr(Photo, "save", fail_insert)

    with pytest.raises(services.RentalActionError, match="handover could not be saved"):
        services.record_handover(
            rental_id=approved_rental.pk, manager=manager, photos=[make_photo()], checklist={}
        )

    assert_handover_unchanged(approved_rental, tmp_path)


@pytest.mark.parametrize("method", ["get", "post"])
def test_handover_requires_manager(client, member, approved_rental, method):
    url = handover_url(approved_rental)
    send = getattr(client, method)

    anonymous = send(url)
    assert anonymous.status_code == 302
    assert anonymous.url == f"{reverse('accounts:login')}?next={url}"

    client.force_login(member)
    assert send(url).status_code == 403


def test_handover_renders_checklist_and_due_choices(
    client, manager, approved_rental, parts, monkeypatch
):
    now = datetime(2026, 11, 24, 16, tzinfo=UTC)
    approved_rental.pickup_expires_at = now + timedelta(hours=1)
    approved_rental.save(update_fields=["pickup_expires_at"])
    monkeypatch.setattr(timezone, "now", lambda: now)
    client.force_login(manager)

    response = client.get(handover_url(approved_rental))

    assert response.status_code == 200
    assert response.context["can_hand_over"]
    assert response.context["parts"] == list(parts)
    assert response.context["default_due_at"] == services.compute_due_at(handed_over_at=now)
    assert response.content.count(b'type="checkbox"') == len(parts)
    for part in parts:
        assert f'name="part_{part.pk}_present"'.encode() in response.content
        assert f'name="part_{part.pk}_note"'.encode() in response.content
    assert "Battery × 2".encode() in response.content
    assert b'data-photo-upload data-min-photos="1"' in response.content
    assert b'id="handover-photos-gallery"' in response.content
    assert b'enctype="multipart/form-data"' in response.content
    assert response.content.count(b"<option ") == 14
    assert b'<option value="7" selected>7 days (due 2026-12-02 23:59)</option>' in response.content


def test_handover_asks_for_confirmation_before_submit(manager_client, approved_rental):
    response = manager_client.get(handover_url(approved_rental))

    form = response.content.split(b"<form", 1)[1].split(b"</form>", 1)[0]
    assert b'data-bs-target="#confirm-handover"' in form
    assert b'id="confirm-handover"' in form
    assert form.count(b'type="submit"') == 1
    assert b"Record handover?" in form


def test_handover_shows_blocked_reason_without_form(manager_client, approved_rental):
    approved_rental.status = RentalStatus.CANCELLED
    approved_rental.save(update_fields=["status"])

    response = manager_client.get(handover_url(approved_rental))

    assert response.status_code == 200
    assert not response.context["can_hand_over"]
    assert b'class="alert alert-warning"' in response.content
    assert b"current status is Cancelled" in response.content
    assert b'enctype="multipart/form-data"' not in response.content
    back_url = reverse("rentals:manage_requests") + "?tab=awaiting"
    assert f'href="{back_url}">Back to requests'.encode() in response.content


def test_handover_post_records_and_redirects(manager_client, approved_rental, parts):
    battery, charger = parts
    url = handover_url(approved_rental)
    page = manager_client.get(url)
    response = manager_client.post(
        url,
        {
            "photos": make_photo(),
            "rental_days": "14",
            "note": "  Reviewed  ",
            "parts_snapshot": page.context["form"]["parts_snapshot"].value(),
            f"part_{battery.pk}_present": "on",
            f"part_{battery.pk}_note": "",
            f"part_{charger.pk}_note": "Missing",
        },
    )

    assert response.status_code == 302
    assert response.url == reverse("rentals:manage_requests") + "?tab=awaiting"
    approved_rental.refresh_from_db()
    assert approved_rental.status == RentalStatus.ON_LOAN
    assert approved_rental.due_at == services.compute_due_at(
        handed_over_at=approved_rental.handed_over_at, days=14
    )
    assert approved_rental.checklist_results.get(part_name=battery.name).is_present
    charger_result = approved_rental.checklist_results.get(part_name=charger.name)
    assert not charger_result.is_present
    assert charger_result.note == "Missing"
    (message,) = get_messages(response.wsgi_request)
    due = timezone.localtime(approved_rental.due_at).strftime("%Y-%m-%d %H:%M")
    assert message.level == SUCCESS
    assert str(message) == f"Handover recorded. {approved_rental.item.name} is due back on {due}."


def test_handover_post_keeps_fields_when_photos_missing(
    manager_client, approved_rental, parts, tmp_path
):
    battery, _charger = parts
    response = manager_client.post(
        handover_url(approved_rental),
        {"rental_days": "7", f"part_{battery.pk}_present": "on", "note": "Checked before pickup"},
    )

    assert response.status_code == 200
    form = response.context["form"]
    assert "photos" in form.errors
    assert form[f"part_{battery.pk}_present"].value() is True
    assert form["note"].value() == "Checked before pickup"
    assert b"Some fields need attention. Re-select the photos and try again." in response.content
    assert form.errors["photos"][0].encode() in response.content
    assert_handover_unchanged(approved_rental, tmp_path)


def test_handover_post_reports_service_error(
    manager_client, approved_rental, parts, overdue_rental, tmp_path
):
    battery, _charger = parts
    response = manager_client.post(
        handover_url(approved_rental),
        {
            "photos": make_photo(),
            "rental_days": "7",
            f"part_{battery.pk}_present": "on",
            f"part_{battery.pk}_note": "Fully charged",
            "note": "Checked before pickup",
        },
    )

    assert response.status_code == 200
    assert b'class="alert alert-danger' in response.content
    assert b"The member is restricted." in response.content
    assert not response.context["can_hand_over"]
    form = response.context["form"]
    assert form.is_valid()
    assert form.checklist()[battery.pk] == (True, "Fully charged")
    assert form["note"].value() == "Checked before pickup"
    assert_handover_unchanged(approved_rental, tmp_path)


def test_handover_post_preserves_checklist_after_storage_error(
    manager_client, approved_rental, parts, monkeypatch, tmp_path
):
    def fail_upload(*args, **kwargs):
        raise OSError("storage unavailable")

    monkeypatch.setattr(Photo._meta.get_field("image").storage, "save", fail_upload)
    battery, _charger = parts
    response = manager_client.post(
        handover_url(approved_rental),
        {
            "photos": make_photo(),
            "rental_days": "7",
            f"part_{battery.pk}_present": "on",
            f"part_{battery.pk}_note": "Fully charged",
            "note": "Checked before pickup",
        },
    )

    assert response.status_code == 200
    assert response.context["can_hand_over"]
    assert b"Photo upload failed. Select the photos again and retry." in response.content
    assert b'enctype="multipart/form-data"' in response.content
    assert b'value="Fully charged"' in response.content
    assert b"Checked before pickup" in response.content
    assert response.context["form"].checklist()[battery.pk] == (True, "Fully charged")
    assert_handover_unchanged(approved_rental, tmp_path)


def test_handover_post_refuses_parts_added_since_get(manager_client, approved_rental, tmp_path):
    url = handover_url(approved_rental)
    page = manager_client.get(url)
    assert b"This item has no registered parts." in page.content
    snapshot = page.context["form"]["parts_snapshot"].value()
    ItemPart.objects.create(item=approved_rental.item, name="Battery", quantity=2)

    response = manager_client.post(
        url, {"photos": make_photo(), "rental_days": "7", "parts_snapshot": snapshot}
    )

    assert response.status_code == 200
    assert b"Reload the page and check the parts again." in response.content
    assert_handover_unchanged(approved_rental, tmp_path)


@pytest.fixture
def handover_photo(approved_rental, manager):
    services.record_handover(
        rental_id=approved_rental.pk, manager=manager, photos=[make_photo()], checklist={}
    )
    return approved_rental.photos.get()


@pytest.mark.parametrize(
    ("viewer", "status"), [("member", 200), ("manager", 200), ("other_member", 404)]
)
@pytest.mark.parametrize("thumbnail", [False, True])
def test_rental_photo_access(client, request, handover_photo, viewer, status, thumbnail):
    client.force_login(request.getfixturevalue(viewer))

    params = {"size": "thumbnail"} if thumbnail else {}
    response = client.get(reverse("rentals:photo", args=[handover_photo.pk]), params)

    assert response.status_code == status
    if status == 200:
        assert response["Cache-Control"] == "private, no-store"
        if thumbnail:
            assert response["Content-Type"] == "image/webp"
        else:
            with handover_photo.image.open("rb") as stored:
                assert b"".join(response.streaming_content) == stored.read()


def test_rental_photo_requires_login_and_get(client, member, handover_photo):
    url = reverse("rentals:photo", args=[handover_photo.pk])

    response = client.get(url)
    assert response.status_code == 302
    assert response.url == f"{reverse('accounts:login')}?next={url}"

    client.force_login(member)
    assert client.post(url).status_code == 405


def test_rental_photo_route_hides_item_photo(manager_client, manager, item):
    upload = make_photo()
    photo = Photo.objects.create(
        item=item,
        kind=PhotoKind.REGISTRATION,
        image=upload,
        file_size_bytes=upload.size,
        mime_type="image/jpeg",
        uploaded_by=manager,
    )

    assert manager_client.get(reverse("rentals:photo", args=[photo.pk])).status_code == 404


def test_my_rentals_links_to_handover_thumbnail(client, member, handover_photo):
    client.force_login(member)
    photo_url = reverse("rentals:photo", args=[handover_photo.pk])

    response = client.get(reverse("rentals:my_rentals"))

    assert response.status_code == 200
    assert b"Handover photos" in response.content
    assert f'<a href="{photo_url}" target="_blank" rel="noopener">'.encode() in response.content
    assert f'<img src="{photo_url}?size=thumbnail" class="img-thumbnail'.encode() in response.content
    assert b'alt="Handover photo 1"' in response.content
