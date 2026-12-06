from datetime import UTC, datetime, timedelta

import pytest
from django.core.files.base import ContentFile

from core.models import Item, Member, Photo, PhotoKind, Rental, RentalStatus, StatusLog
from core.retention import enforce_retention

NOW = datetime(2026, 12, 6, tzinfo=UTC)
CUTOFF = NOW.replace(year=2025)


@pytest.fixture
def retention_records(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    item = Item.objects.create(unique_number="RET-001", name="Camera", type="Camera")
    member = Member.objects.create(
        user_id="former", name="Former Member", is_active=False,
        deactivated_at=CUTOFF, contact_number="010-1234-5678",
    )
    rental = Rental.objects.create(
        item=item, member=member, status=RentalStatus.RETURNED, checked_in_at=CUTOFF,
    )
    return item, member, rental


def make_photo(member, kind, **link):
    content = ContentFile(b"photo data", name="photo.jpg")
    return Photo.objects.create(
        kind=kind, uploaded_by=member, image=content, file_size_bytes=content.size,
        mime_type="image/jpeg", **link,
    )


@pytest.mark.django_db
def test_retention_expires_only_eligible_contact_numbers_and_photo_files(retention_records):
    item, member, rental = retention_records
    recent = Member.objects.create(
        user_id="recent", name="Recent Member", is_active=False,
        deactivated_at=CUTOFF + timedelta(seconds=1), contact_number="010-1111-1111",
    )
    active = Member.objects.create(
        user_id="active", name="Active Member", is_active=True,
        deactivated_at=CUTOFF, contact_number="010-2222-2222",
    )
    recent_rental = Rental.objects.create(
        item=item, member=recent, status=RentalStatus.RETURNED,
        checked_in_at=CUTOFF + timedelta(seconds=1),
    )
    log = StatusLog.objects.create(
        target_type=StatusLog.TargetType.RENTAL, target_id=rental.pk, new_status=rental.status,
    )
    expired = [
        make_photo(member, kind, rental=rental) for kind in (PhotoKind.HANDOVER, PhotoKind.CHECK_IN)
    ]
    retained = [
        make_photo(member, PhotoKind.RETURN_REQUEST, rental=rental),
        make_photo(member, PhotoKind.REGISTRATION, item=item),
        make_photo(recent, PhotoKind.CHECK_IN, rental=recent_rental),
    ]

    assert enforce_retention(now=NOW) == (1, 2)
    assert enforce_retention(now=NOW) == (0, 0)
    member.refresh_from_db()
    assert member.contact_number is None
    assert member.name == "Former Member"
    for person in (recent, active):
        person.refresh_from_db()
        assert person.contact_number
    for photo in expired:
        photo.refresh_from_db()
        assert photo.purged_at == NOW
        assert not photo.image.storage.exists(photo.image.name)
    for photo in retained:
        photo.refresh_from_db()
        assert photo.purged_at is None
        assert photo.image.storage.exists(photo.image.name)
    assert Rental.objects.filter(pk=rental.pk).exists()
    assert StatusLog.objects.filter(pk=log.pk).exists()


@pytest.mark.django_db
def test_retention_retries_a_failed_storage_delete(retention_records, monkeypatch):
    _, member, rental = retention_records
    photo = make_photo(member, PhotoKind.HANDOVER, rental=rental)

    def fail_delete(name):
        raise OSError("Media volume is unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(photo.image.storage, "delete", fail_delete)
        assert enforce_retention(now=NOW) == (1, 0)
        photo.refresh_from_db()
        assert photo.purged_at is None
        assert photo.image.storage.exists(photo.image.name)

    assert enforce_retention(now=NOW) == (0, 1)
